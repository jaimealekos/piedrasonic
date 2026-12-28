"""Cliente del protocolo Xtream Codes.

SE COPIA TAL CUAL de `piedrasonic/xtream.py` (biblioteca estándar pura, sin
dependencias) y se le añade lo que aquí hace falta y allí no:

    get_simple_data_table(stream_id)   la programación completa de un canal
    xmltv()                            devuelve el cuerpo XMLTV descomprimido

Lo que ya se sabe de estos paneles, y no hay que volver a descubrir (está
medido):
    * No respetan HTTP: contestan 512 con el JSON bueno en el cuerpo, 404 vacío
      cuando el usuario no existe y texto plano con un 200 cuando la contraseña
      no vale. Se mira SIEMPRE el cuerpo, nunca el código.
    * `auth` llega como 1, "1", 0 o "0" según el día.
    * Cloudflare corta el vídeo en `.ts` crudo y redirige a un dominio que
      resuelve a 127.0.0.1. Por eso el formato por defecto es `m3u8` y por eso
      existe `formato_que_funciona()`, que sondea antes de dar una URL por buena.
    * Sin User-Agent, 403.
    * `start` y `end` del EPG vienen en la hora local del servidor y sin zona:
      son inútiles. Se usan `start_timestamp` y `stop_timestamp`, época UTC.
    * Título y descripción del EPG vienen en base64.

`xmltv.php` puede pesar decenas de MB: se procesa según llega, nunca entero en
memoria.
"""
from datetime import datetime, timedelta
import urllib.request
import urllib.parse
import urllib.error
import codecs
import gzip
import json
import ssl
import base64
import threading
import time
import zlib

_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE

UA_POR_DEFECTO = "VLC/3.0.20 LibVLC/3.0.20"
CF_ABUSO = "cloudflare-terms-of-service-abuse"
SALIDA_POR_DEFECTO = "m3u8"


class XtreamError(Exception):
    pass


class CuentaRechazada(XtreamError):
    """El servidor contesta bien, con su JSON, y dice que la cuenta no vale."""


class _NoSigasRedirecciones(urllib.request.HTTPRedirectHandler):
    """Deja que las redirecciones lleguen como HTTPError, para poder leerlas."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _TrozosJSON:
    """Va sacando objetos completos de un array JSON que llega a pedazos."""

    def __init__(self):
        self._buf = ""
        self._i = 0
        self._ini = None
        self._prof = 0
        self._cadena = False
        self._escapa = False

    def come(self, texto):
        self._buf += texto
        buf = self._buf
        n = len(buf)
        i = self._i
        objetos = []
        while i < n:
            ch = buf[i]
            if self._cadena:
                if self._escapa:
                    self._escapa = False
                elif ch == "\\":
                    self._escapa = True
                elif ch == '"':
                    self._cadena = False
            elif ch == '"':
                self._cadena = True
            elif ch == "{":
                if self._prof == 0:
                    self._ini = i
                self._prof += 1
            elif ch == "}":
                if self._prof > 0:
                    self._prof -= 1
                    if self._prof == 0 and self._ini is not None:
                        objetos.append(buf[self._ini:i + 1])
                        self._ini = None
            i += 1
        if self._ini is None:
            self._buf = ""
            self._i = 0
        else:
            self._buf = buf[self._ini:]
            self._i = n - self._ini
            self._ini = 0
        return objetos


class _FlujoXMLTV:
    """El cuerpo del XMLTV, descomprimido, leído con plazo y con tope."""

    def __init__(self, respuesta, encoding, limite_s=None, limite_bytes=None):
        self._r = respuesta
        self._fin = (time.monotonic() + limite_s) if limite_s else None
        self._tope = limite_bytes
        self._leidos = 0
        self.cortado = False
        if "gzip" in encoding:
            self._desc = zlib.decompressobj(16 + zlib.MAX_WBITS)
        elif "deflate" in encoding:
            self._desc = zlib.decompressobj(-zlib.MAX_WBITS)
        else:
            self._desc = None

    def read(self, n=65536):
        while True:
            if self._fin is not None and time.monotonic() > self._fin:
                self.cortado = True
                return b""
            if self._tope is not None and self._leidos >= self._tope:
                self.cortado = True
                return b""
            try:
                pedazo = self._r.read(n)
            except Exception:
                return b""
            if not pedazo:
                if self._desc is not None:
                    resto = self._desc.flush()
                    self._desc = None
                    if resto:
                        return resto
                return b""
            self._leidos += len(pedazo)
            if self._desc is not None:
                try:
                    pedazo = self._desc.decompress(pedazo)
                except zlib.error:
                    self._desc = None
            if pedazo:
                return pedazo

    def close(self):
        try:
            self._r.close()
        except Exception:
            pass


class XtreamClient:
    def __init__(self, server, username, password,
                 user_agent=UA_POR_DEFECTO, output=SALIDA_POR_DEFECTO, timeout=25):
        self.server = server.rstrip("/")
        self.username = username
        self.password = password
        self.user_agent = user_agent or UA_POR_DEFECTO
        self.output = output
        self.timeout = timeout
        self.info = None

    # ---- HTTP ----------------------------------------------------------
    @staticmethod
    def _descomprime(raw, enc):
        if "gzip" in enc:
            try:
                return gzip.decompress(raw)
            except (OSError, EOFError, zlib.error):
                return raw
        if "deflate" in enc:
            try:
                return zlib.decompress(raw, -zlib.MAX_WBITS)
            except zlib.error:
                return raw
        return raw

    @staticmethod
    def _cuerpo(resp, raw):
        return XtreamClient._descomprime(
            raw, (resp.headers.get("Content-Encoding") or "").lower())

    def _url(self, action=None, **params):
        q = {"username": self.username, "password": self.password}
        if action:
            q["action"] = action
        q.update({k: v for k, v in params.items() if v is not None})
        return f"{self.server}/player_api.php?" + urllib.parse.urlencode(q)

    def _url_xmltv(self):
        return f"{self.server}/xmltv.php?username={self.username}&password={self.password}"

    def _abrir(self, url):
        req = urllib.request.Request(url, headers={
            "User-Agent": self.user_agent,
            "Accept": "application/json, text/plain, */*",
            "Accept-Encoding": "gzip, deflate",
        })
        try:
            r = urllib.request.urlopen(req, timeout=self.timeout, context=_SSL)
        except urllib.error.HTTPError as e:
            r = e
        except urllib.error.URLError as e:
            raise XtreamError(f"no se pudo conectar: {e.reason}")
        except Exception as e:
            raise XtreamError(f"{type(e).__name__}: {e}")
        codigo = getattr(r, "code", None) or getattr(r, "status", None) or 200
        return r, (r.headers.get("Content-Encoding") or "").lower(), codigo

    @staticmethod
    def _sin_cuerpo(codigo):
        if codigo == 404:
            return XtreamError(
                "el servidor no reconoce esta cuenta (HTTP 404 sin respuesta): "
                "comprueba usuario y contrasena")
        return XtreamError(f"el servidor respondio HTTP {codigo} sin contenido")

    def _open(self, url):
        """Lee una respuesta de la API entera, con plazo.

        El plazo es el mismo `timeout`, pero para TODA la respuesta y no para
        cada lectura suelta, que es la diferencia entre cortar y no cortar: el
        CDN que hay delante de estos paneles a veces acepta la conexión y se
        pone a gotear bytes sin acabar nunca. Cada lectura llega a tiempo, así
        que el plazo del socket no salta jamás, y el programa se queda ahí
        colgado —medido: un refresco de la lista parado más de diez minutos, sin
        una línea en el log—. Estas respuestas son pequeñas y llegan al
        instante cuando el panel está sano; la lista de canales, que sí es
        grande, se pide por otro camino (`live_streams_goteo`).
        """
        r, enc, codigo = self._abrir(url)
        limite = time.monotonic() + max(10, self.timeout)
        trozos = []
        try:
            while True:
                if time.monotonic() > limite:
                    raise XtreamError(
                        f"el servidor no acabo de contestar en {max(10, self.timeout)} s")
                # `read1` y no `read`: `read` no vuelve hasta tener los 65536
                # bytes o el final, así que con el goteo de un byte cada poco
                # nunca se llegaba a mirar el reloj y el plazo no servía de nada.
                pedazo = r.read1(65536) if hasattr(r, "read1") else r.read(1)
                if not pedazo:
                    break
                trozos.append(pedazo)
            raw = self._descomprime(b"".join(trozos), enc)
        except XtreamError:
            raise
        except Exception as e:
            raise XtreamError(f"se corto la respuesta: {type(e).__name__}: {e}")
        finally:
            try:
                r.close()
            except Exception:
                pass
        if raw.strip():
            return raw
        if not 200 <= codigo < 300:
            raise self._sin_cuerpo(codigo)
        return raw

    @staticmethod
    def _traduce(texto, action):
        if not texto.strip():
            return []
        try:
            return json.loads(texto)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            # De una sola línea: cuando el CDN se pone delante contesta con una
            # página HTML entera, y sin esto el log se llenaba de etiquetas.
            trozo = " ".join(texto[:400].split())[:160]
            # Para reconocer qué página es se mira más lejos que el resumen: la
            # del bloqueo judicial trae medio kilobyte de estilos antes de decir
            # nada.
            entero = texto[:4000].lower()
            bajo = trozo.lower()
            # El bloqueo judicial de IPs en España: no contesta el panel, sino
            # el operador, con una página que explica la sentencia. Sin esto,
            # el log decía «respuesta no-JSON» y parecía culpa del panel o del
            # grabador. Suele levantarse solo cuando acaba el partido.
            if ("bloqueado en cumplimiento" in entero or "juzgado de lo mercantil" in entero
                    or "laliga.com/noticias/nota-informativa" in entero):
                raise XtreamError(
                    "tu operador está bloqueando la IP de este servidor por orden "
                    "judicial (el bloqueo de LaLiga). No es cosa del panel ni del "
                    "grabador, y suele levantarse al acabar el partido")
            if "invalid" in bajo or "auth" in bajo or "not found" in bajo:
                raise XtreamError(f"el servidor rechaza la cuenta: {trozo}")
            raise XtreamError(f"respuesta no-JSON de {action or 'login'}: {trozo}")

    def _api(self, action=None, **params):
        raw = self._open(self._url(action, **params))
        return self._traduce(raw.decode("utf-8", "replace"), action)

    # ---- auth ----------------------------------------------------------
    def login(self):
        self.info = self._api()
        ui = self.info.get("user_info", {}) if isinstance(self.info, dict) else {}
        if not ui:
            raise XtreamError("el servidor no ha devuelto datos de la cuenta")
        if str(ui.get("auth", "")).strip().lower() in ("0", "", "false", "none"):
            raise CuentaRechazada("usuario o contrasena incorrectos")
        estado = str(ui.get("status") or "Active").strip()
        if estado.lower() != "active":
            raise CuentaRechazada(f"la cuenta no esta activa (el panel dice: {estado})")
        return self.info

    # ---- hora del servidor ---------------------------------------------
    def desfase_servidor(self):
        """Diferencia server_local - local del PC, de server_info.

        server_info trae `time_now` (hora local del panel) y `timestamp_now`
        (instante Unix). La diferencia entre esa hora y la local del PC en ese
        instante es el desfase; se redondea a minutos. Sin datos validos: 0.
        """
        if not isinstance(self.info, dict):
            return timedelta(0)
        si = self.info.get("server_info")
        if not isinstance(si, dict):
            return timedelta(0)
        texto = si.get("time_now")
        ts = si.get("timestamp_now")
        if not texto or ts is None:
            return timedelta(0)
        hora_srv = None
        for formato in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M",
                        "%Y-%m-%dT%H:%M:%S"):
            try:
                hora_srv = datetime.strptime(texto, formato)
                break
            except (TypeError, ValueError):
                continue
        if hora_srv is None:
            return timedelta(0)
        try:
            local = datetime.fromtimestamp(int(float(ts)))
        except (TypeError, ValueError, OSError, OverflowError):
            return timedelta(0)
        minutos = round((hora_srv - local).total_seconds() / 60)
        return timedelta(minutes=minutos)

    def a_hora_servidor(self, momento):
        """Hora local del PC -> hora local del panel."""
        return momento + self.desfase_servidor()

    def a_hora_servidor_texto(self, texto):
        """Igual, para 'YYYY-MM-DD:HH-MM'."""
        m = datetime.strptime(texto, "%Y-%m-%d:%H-%M")
        return self.a_hora_servidor(m).strftime("%Y-%m-%d:%H-%M")

    # ---- catalogos -----------------------------------------------------
    def live_categories(self):
        return self._api("get_live_categories") or []

    def live_streams(self, category_id=None):
        return self._api("get_live_streams", category_id=category_id) or []

    def live_streams_goteo(self, category_id=None, on_lote=None, corta=None):
        r, enc, codigo = self._abrir(self._url("get_live_streams",
                                               category_id=category_id))
        if "gzip" in enc:
            desc = zlib.decompressobj(16 + zlib.MAX_WBITS)
        elif "deflate" in enc:
            desc = zlib.decompressobj(-zlib.MAX_WBITS)
        else:
            desc = None
        aletras = codecs.getincrementaldecoder("utf-8")("replace")
        trozos = _TrozosJSON()
        partes = []
        try:
            while True:
                if corta is not None and corta():
                    raise XtreamError("descarga cancelada")
                try:
                    pedazo = (r.read1(16384) if hasattr(r, "read1")
                              else r.read(4096))
                except Exception as e:
                    raise XtreamError(
                        f"se corto la respuesta: {type(e).__name__}: {e}")
                if not pedazo:
                    break
                if desc is not None:
                    try:
                        pedazo = desc.decompress(pedazo)
                    except zlib.error:
                        desc = None
                texto = aletras.decode(pedazo)
                if not texto:
                    continue
                partes.append(texto)
                if on_lote is None:
                    continue
                lote = []
                for crudo in trozos.come(texto):
                    try:
                        d = json.loads(crudo)
                    except ValueError:
                        continue
                    if isinstance(d, dict) and d.get("stream_id") is not None:
                        lote.append(d)
                if lote:
                    on_lote(lote)
        finally:
            try:
                r.close()
            except Exception:
                pass
        partes.append(aletras.decode(b"", True))
        entero = "".join(partes)
        if not entero.strip() and not 200 <= codigo < 300:
            raise self._sin_cuerpo(codigo)
        return self._traduce(entero, "get_live_streams") or []

    def catalog(self):
        """Autentica y trae categorías y canales a la vez."""
        tareas = {}
        for nombre, fn in (("login", self.login),
                           ("categorias", self.live_categories),
                           ("canales", self.live_streams)):
            caja = {}

            def corre(fn=fn, caja=caja):
                try:
                    caja["v"] = fn()
                except Exception as e:
                    caja["e"] = e

            hilo = threading.Thread(target=corre, daemon=True)
            hilo.start()
            tareas[nombre] = (hilo, caja)

        for hilo, _ in tareas.values():
            hilo.join(self.timeout + 5)

        for nombre in ("login", "categorias", "canales"):
            _, caja = tareas[nombre]
            if "e" in caja:
                raise caja["e"]
            if "v" not in caja:
                raise XtreamError(f"el servidor no respondio a tiempo ({nombre})")
        return tareas["categorias"][1]["v"], tareas["canales"][1]["v"]

    # ---- formato de directo -------------------------------------------
    def _sonda_directo(self, url):
        sin_saltos = urllib.request.build_opener(_NoSigasRedirecciones)
        for _ in range(5):
            req = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
            try:
                r = sin_saltos.open(req, timeout=min(self.timeout, 12))
                cabeza = r.read(1024)
                r.close()
            except urllib.error.HTTPError as e:
                destino = e.headers.get("Location") if e.headers else None
                if e.code in (301, 302, 303, 307, 308) and destino:
                    if CF_ABUSO in destino:
                        return False, ("el CDN (Cloudflare) esta bloqueando el video "
                                       "en este formato")
                    url = urllib.parse.urljoin(url, destino)
                    continue
                return False, f"el servidor respondio HTTP {e.code}"
            except Exception as e:
                return False, f"{type(e).__name__}: {str(e)[:60]}"
            if cabeza.startswith(b"#EXTM3U"):
                return True, "lista HLS"
            if cabeza[:1] == b"\x47":
                return True, "flujo MPEG-TS"
            return False, "la respuesta no es ni HLS ni MPEG-TS"
        return False, "demasiadas redirecciones"

    def formato_que_funciona(self, stream_id, candidatos=None):
        orden = list(candidatos or ([self.output] if self.output else []))
        for ext in ("m3u8", "ts"):
            if ext not in orden:
                orden.append(ext)
        motivo = "sin probar"
        for ext in orden:
            sirve, motivo = self._sonda_directo(self.live_url(stream_id, ext))
            if sirve:
                return ext, motivo
        return None, motivo

    # ---- EPG -----------------------------------------------------------
    def short_epg(self, stream_id, limit=6):
        data = self._api("get_short_epg", stream_id=stream_id, limit=limit) or {}
        out = []
        for e in data.get("epg_listings", []):
            out.append({
                "title": _b64(e.get("title", "")),
                "desc": _b64(e.get("description", "")),
                "start": e.get("start", ""),
                "end": e.get("end", ""),
            })
        return out

    def get_simple_data_table(self, stream_id):
        """Programación completa de un canal, con épocas UTC."""
        data = self._api("get_simple_data_table", stream_id=stream_id) or {}
        out = []
        for e in data.get("epg_listings", []):
            inicio = e.get("start_timestamp")
            fin = e.get("stop_timestamp")
            if not inicio or not fin:
                continue
            try:
                inicio = int(inicio)
                fin = int(fin)
            except (TypeError, ValueError):
                continue
            out.append({
                "titulo": _b64(e.get("title", "")),
                "descripcion": _b64(e.get("description", "")),
                "inicio_ts": inicio,
                "fin_ts": fin,
            })
        return out

    def xmltv_flujo(self, limite_s=None, limite_bytes=None):
        """Abre `xmltv.php` y devuelve algo con `.read(n)` que va soltando el
        XML descomprimido según llega.

        A trozos y no de una pieza porque este fichero es el más grande que
        sirve un panel y el más lento: medido contra un panel real,
        gotea a unos 3 kB/s —170 kB en el primer minuto—, así que bajarlo entero
        antes de mirarlo puede llevar horas. Con el flujo, lo que llega se va
        guardando, y cuando se acaba el plazo se para y se queda lo que haya.

        `limite_s` es el plazo en segundos y `limite_bytes` el tope de tamaño;
        al pasarse, `read` devuelve vacío, o sea que quien lea lo verá como el
        final del fichero.
        """
        r, enc, codigo = self._abrir(self._url_xmltv())
        return _FlujoXMLTV(r, enc, limite_s, limite_bytes)

    # ---- URLs de reproduccion -----------------------------------------
    def live_url(self, stream_id, ext=None):
        ext = ext or self.output
        return f"{self.server}/live/{self.username}/{self.password}/{stream_id}.{ext}"

    def timeshift_url(self, stream_id, start, duration_min, ext=None):
        ext = ext or self.output
        u = urllib.parse.quote(str(self.username), safe="")
        c = urllib.parse.quote(str(self.password), safe="")
        return (f"{self.server}/timeshift/{u}/{c}/"
                f"{int(duration_min)}/{start}/{stream_id}.{ext}")

    def catchup_url(self, stream_id, start, duration_min):
        query = urllib.parse.urlencode({
            "username": self.username,
            "password": self.password,
            "stream": stream_id,
            "start": start,
            "duration": duration_min,
        })
        return f"{self.server}/streaming/timeshift.php?{query}"

    # ---- export M3U ----------------------------------------------------
    def build_m3u(self, streams, categories_map):
        lines = ["#EXTM3U"]
        for s in streams:
            sid = s.get("stream_id")
            name = s.get("name", str(sid))
            logo = s.get("stream_icon", "") or ""
            grp = categories_map.get(str(s.get("category_id")), "")
            epg = s.get("epg_channel_id", "") or ""
            lines.append(
                f'#EXTINF:-1 tvg-id="{epg}" tvg-logo="{logo}" group-title="{grp}",{name}')
            lines.append(self.live_url(sid))
        return "\n".join(lines) + "\n"


def _b64(s):
    if not s:
        return ""
    try:
        return base64.b64decode(s).decode("utf-8", "ignore")
    except Exception:
        return s
