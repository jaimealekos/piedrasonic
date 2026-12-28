"""Descarga rápida de una franja de catch-up HLS, sin reproducirla.

Antes de esto, la app grababa el catch-up reproduciéndolo con VLC a velocidad
1x: una hora de programa costaba una hora de reloj. Los paneles Xtream sirven
esas franjas como HLS con segmentos TS, así que se pueden pedir directamente y
en paralelo. Este módulo lo hace con la stdlib, en el hilo que lo llama (nunca
en el de Tk), y deja el fichero montado en orden aunque los segmentos lleguen
desordenados.

Por qué se parece tanto a `xtream.py`: los paneles de este proyecto usan
certificados que no validan, Cloudflare deja cookies entre la playlist y los
segmentos, y el User-Agent de VLC es el que pasa. El opener propio reúne las
tres cosas.
"""
import http.cookiejar
import os
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

HILOS_POR_DEFECTO = 4

# 2 MB es de sobra para una playlist; evita que un cuerpo enorme (o un flujo
# que no termina) se coma la memoria antes de saber qué es.
_TOPE_PLAYLIST = 2 * 1024 * 1024
_TROZO = 64 * 1024

# Un segmento se reintenta dos veces ante red o 5xx. Un 4xx no: si el servidor
# dice que no, insistir solo retrasa el error.
_REINTENTOS = 2
_ESPERA_REINTENTO = 0.3

# Una maestra puede encadenar otra maestra, pero no sin fin.
_SALTOS_MAESTRO = 3

# Cada cuánto despierta el hilo llamante a mirar si el segmento que toca ya
# está, o si hay que cancelar o se agotó max_s. Con un read atascado, este es
# el retardo máximo en notar una cancelación.
_ESPERA_VUELTA = 0.5

# Igual que en xtream.py: estos paneles usan certificados que no validan y el
# vídeo de VLC se sirve igual, así que aquí tampoco se valida.
_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE

# La URL de catch-up lleva usuario y contraseña en la ruta. Ningún mensaje de
# error debe escupirlos: se tapan en cualquier texto que vaya a ver el usuario.
_RE_TIMESHIFT = re.compile(r"(/timeshift/)[^/?#]+/[^/?#]+")
_RE_QUERY = re.compile(r"(?i)([?&](?:username|password)=)[^&\s]+")


class DescargaError(Exception):
    pass


def _sanea(texto):
    """Tapa las credenciales de la URL de timeshift en un mensaje de error."""
    texto = _RE_TIMESHIFT.sub(r"\1<usuario>/<clave>", str(texto))
    return _RE_QUERY.sub(r"\1<oculto>", texto)


def _error(texto):
    return DescargaError(_sanea(texto))


def _hilos_validos(hilos):
    """Entre 1 y 8: más no ayuda al origen y menos desaprovecha la ventana."""
    try:
        n = int(hilos)
    except (TypeError, ValueError):
        n = HILOS_POR_DEFECTO
    return max(1, min(8, n))


def _borra(ruta, critico=False):
    """Borra `ruta`; con `critico` un fallo real se convierte en DescargaError.

    En la limpieza tras un error se llama sin `critico`: borrar el .part no
    debe tapar el error original, pero tampoco se silencia del todo.
    """
    try:
        os.remove(ruta)
    except FileNotFoundError:
        pass
    except OSError as e:
        if critico:
            raise _error(f"no se pudo preparar el fichero de descarga: {e}")
        print(f"descarga: no se pudo borrar {ruta}: {e}", file=sys.stderr)


def _cierra(resp):
    if resp is None:
        return
    try:
        resp.close()
    except Exception:
        pass


def _tipo(resp):
    try:
        return (resp.headers.get("Content-Type") or "").lower()
    except Exception:
        return ""


def _sin_bom(datos):
    """Un BOM delante de #EXTM3U haría creer que la playlist es otra cosa."""
    if datos.startswith(b"\xef\xbb\xbf"):
        return datos[3:]
    return datos


def _parece_json_html(cabeza, tipo):
    if "json" in tipo or "html" in tipo:
        return True
    return cabeza[:1] in (b"{", b"<")


def _es_ts(cabeza, tipo):
    """Solo se acepta como flujo directo lo que de verdad es MPEG-TS.

    Los paneles devuelven a veces un 200 con texto plano o un cuerpo vacío
    cuando algo va mal; guardarlo como .ts dejaría una grabación "terminada"
    que no se reproduce y nadie sabría por qué.
    """
    if cabeza[:1] == b"\x47":
        return True
    return "video/mp2t" in tipo


def _abridor():
    """Opener con cookies y TLS relajado, como el de xtream.py.

    Cloudflare puede dejar una cookie al servir la playlist y pedirla luego en
    los segmentos; sin CookieJar la descarga fallaría a medias.
    """
    cookies = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(cookies),
        urllib.request.HTTPSHandler(context=_SSL),
    )


def _peticion(url, user_agent):
    return urllib.request.Request(url, headers={
        "User-Agent": user_agent,
        "Accept": "*/*",
        # Sin esto un servidor puede comprimir la playlist y el flujo; el
        # opener no descomprime y los bytes crudos no empezarían por #EXTM3U.
        "Accept-Encoding": "identity",
    })


def _largo_declarado(resp):
    """Content-Length si es el largo del cuerpo que se lee; si no, None.

    No lo es si va comprimido, ni si llega por trozos: ahí manda cada trozo.
    """
    if getattr(resp, "chunked", False):
        return None
    try:
        enc = (resp.headers.get("Content-Encoding") or "").strip().lower()
        if enc and enc != "identity":
            return None
        valor = resp.headers.get("Content-Length")
    except Exception:
        return None
    if valor is None:
        return None
    try:
        return max(0, int(valor))
    except (TypeError, ValueError):
        return None


def _incompleta(resp, leidos):
    largo = _largo_declarado(resp)
    return largo is not None and leidos < largo


def _abre(abridor, url, user_agent, timeout):
    """Abre la URL y devuelve (respuesta, cabeza, url final, tipo, código, corto).

    La respuesta se queda abierta: si el cuerpo no es una playlist puede ser un
    flujo TS directo y hay que seguir leyéndolo. `cabeza` es lo ya leído hasta
    el tope de playlist. `corto` indica que el cuerpo anunciado por
    Content-Length no llegó entero.
    """
    try:
        resp = abridor.open(_peticion(url, user_agent), timeout=timeout)
    except urllib.error.HTTPError as e:
        resp = e
    except urllib.error.URLError as e:
        raise _error(f"no se pudo conectar con {url}: {e.reason}")
    except Exception as e:
        raise _error(f"no se pudo conectar con {url}: {type(e).__name__}: {e}")
    try:
        cabeza = resp.read(_TOPE_PLAYLIST)
    except Exception as e:
        _cierra(resp)
        raise _error(f"se cortó la respuesta de {url}: {type(e).__name__}: {e}")
    codigo = (getattr(resp, "status", None)
              or getattr(resp, "code", None) or 200)
    # Una página de error cortada sigue siendo un error: no se repite.
    corto = (codigo < 400 and len(cabeza) < _TOPE_PLAYLIST
             and _incompleta(resp, len(cabeza)))
    return (resp, _sin_bom(cabeza), resp.geturl(), _tipo(resp), codigo, corto)


def _trae_playlist(abridor, url, user_agent, timeout, cancelado, max_s, t0):
    """Pide una playlist de variante y devuelve (texto, url final).

    Si el cuerpo llega cortado según Content-Length se reintenta como un
    segmento; un 4xx o un cuerpo que no es HLS no.
    """
    intento = 0
    while True:
        _comprueba(cancelado, max_s, t0)
        resp, cabeza, url_final, tipo, codigo, corto = _abre(
            abridor, url, user_agent, timeout)
        if corto:
            _cierra(resp)
            if intento < _REINTENTOS:
                intento += 1
                time.sleep(_ESPERA_REINTENTO)
                continue
            raise _error(f"se cortó la respuesta de {url}")
        _cierra(resp)
        if not cabeza.startswith(b"#EXTM3U"):
            raise _error(f"respuesta no HLS (HTTP {codigo})")
        return cabeza.decode("utf-8", "replace"), url_final


def _es_maestra(texto):
    return any(l.strip().startswith("#EXT-X-STREAM-INF")
               for l in texto.splitlines())


def _primera_variante(texto):
    """La primera variante de una maestra: la línea siguiente no comentada."""
    lineas = texto.splitlines()
    for i, linea in enumerate(lineas):
        if linea.strip().startswith("#EXT-X-STREAM-INF"):
            for siguiente in lineas[i + 1:]:
                siguiente = siguiente.strip()
                if siguiente and not siguiente.startswith("#"):
                    return siguiente
    return None


def _segmentos(texto, base):
    """URIs de los segmentos, resueltos contra la URL final de la playlist."""
    urls = []
    for linea in texto.splitlines():
        l = linea.strip()
        if not l:
            continue
        if l.startswith("#"):
            if l.startswith("#EXT-X-MAP"):
                raise _error("el archivo es fMP4; este descargador solo une TS")
            # Los paneles no son constantes con los espacios: `METHOD = AES-128`
            # y `method=aes-128` significan lo mismo que la forma canónica.
            compacto = l.upper().replace(" ", "")
            if l.startswith("#EXT-X-KEY") and "METHOD=AES-128" in compacto:
                raise _error("el archivo viene cifrado (AES-128); "
                             "no se puede descargar por partes")
            continue
        urls.append(urllib.parse.urljoin(base, l))
    return urls


def _cancelado(cancelado):
    if cancelado is None:
        return False
    if callable(cancelado):
        return bool(cancelado())
    if hasattr(cancelado, "is_set"):
        return bool(cancelado.is_set())
    return bool(cancelado)


def _comprueba(cancelado, max_s, t0):
    if _cancelado(cancelado):
        raise _error("descarga cancelada")
    if max_s is not None and time.monotonic() - t0 > max_s:
        raise _error("tiempo máximo superado")


def _espera_reintento(parar):
    if parar.wait(_ESPERA_REINTENTO):
        raise _error("descarga cancelada")


def _baja_segmento(abridor, url, indice, user_agent, timeout,
                   cancelado, max_s, t0, parar):
    """Un segmento con sus reintentos. Devuelve los bytes, validados como TS."""
    intento = 0
    while True:
        if parar.is_set():
            raise _error("descarga cancelada")
        _comprueba(cancelado, max_s, t0)
        try:
            resp = abridor.open(_peticion(url, user_agent), timeout=timeout)
        except urllib.error.HTTPError as e:
            _cierra(e)
            if 500 <= e.code < 600 and intento < _REINTENTOS:
                intento += 1
                _espera_reintento(parar)
                continue
            raise _error(f"falló el segmento {indice + 1}: HTTP {e.code}")
        except urllib.error.URLError as e:
            if intento < _REINTENTOS:
                intento += 1
                _espera_reintento(parar)
                continue
            raise _error(f"falló el segmento {indice + 1}: {e.reason}")
        except Exception as e:
            if intento < _REINTENTOS:
                intento += 1
                _espera_reintento(parar)
                continue
            raise _error(f"falló el segmento {indice + 1}: "
                         f"{type(e).__name__}: {e}")
        try:
            datos = resp.read()
            if _incompleta(resp, len(datos)):
                raise _error(f"se cortó el segmento {indice + 1}")
        except Exception as e:
            if intento < _REINTENTOS:
                intento += 1
                _espera_reintento(parar)
                continue
            if isinstance(e, DescargaError):
                raise
            raise _error(f"falló el segmento {indice + 1}: "
                         f"{type(e).__name__}: {e}")
        finally:
            _cierra(resp)
        # Contenido inválido no se reintenta: el servidor ya dijo que sí.
        if datos[:1] != b"\x47":
            raise _error(f"el segmento {indice + 1} no es TS")
        return datos


def _baja_segmentos(abridor, urls, destino, part, on_progreso,
                    cancelado, max_s, t0, user_agent, timeout, hilos):
    total = len(urls)
    n_hilos = min(hilos, total)
    bytes_total = 0
    bytes_hilo = [0] * n_hilos
    arranque_hilo = [0.0] * n_hilos
    n_descargados = [0]

    # Pool propio de hilos daemon en vez de ThreadPoolExecutor: éste espera a
    # sus hilos al salir, y un `read()` de 20 s bloqueado impediría cerrar la
    # app. Los daemon pueden terminar su read en segundo plano y morir con el
    # proceso. El que escribe el fichero es siempre el hilo llamante.
    parar = threading.Event()
    cond = threading.Condition()
    resultados = {}
    estado = {"error": None}
    siguiente = [0]
    escrito = [0]
    ventana = 2 * n_hilos

    def snapshot(hechos):
        """Estado que recibe on_progreso; solo lo llama el hilo llamante."""
        ahora = time.monotonic()
        seg = max(0.001, ahora - t0)
        with cond:
            por_hilo = list(bytes_hilo)
            arranques = list(arranque_hilo)
            n = n_descargados[0]
        bajados = sum(por_hilo)
        velocidad = bajados / seg
        media = bajados / n if n else 0.0
        restantes = max(0, total - hechos)
        eta = (restantes * media / velocidad
               if velocidad > 0 and media > 0 else None)
        # La velocidad de cada hilo se mide desde que ese hilo arrancó, no
        # desde el principio (la playlist y el primer TLS no son suyos).
        velocidades = [b / max(0.001, ahora - (a or t0))
                       for b, a in zip(por_hilo, arranques)]
        return {
            "hechos": hechos,
            "total": total,
            "bytes": bajados,
            "segundos": seg,
            "hilos": n_hilos,
            "hilos_bytes": por_hilo,
            "hilos_vel": velocidades,
            "velocidad": velocidad,
            "eta_s": eta,
        }

    def trabajador(wid):
        with cond:
            arranque_hilo[wid] = time.monotonic()
        while not parar.is_set():
            with cond:
                while True:
                    if parar.is_set():
                        return
                    i = siguiente[0]
                    if i >= total:
                        return
                    # No se adelanta más de 2*n_hilos segmentos al que se está
                    # escribiendo: sin esto el trabajador guarda la franja
                    # entera en memoria mientras el hilo llamante escribe.
                    if i <= escrito[0] + ventana:
                        siguiente[0] += 1
                        break
                    cond.wait(_ESPERA_VUELTA)
            try:
                datos = _baja_segmento(abridor, urls[i], i, user_agent,
                                       timeout, cancelado, max_s, t0, parar)
            except BaseException as e:
                if not isinstance(e, DescargaError):
                    e = _error(f"falló el segmento {i + 1}: "
                               f"{type(e).__name__}: {e}")
                with cond:
                    if estado["error"] is None:
                        estado["error"] = e
                    resultados[i] = ("error", e)
                    parar.set()
                    cond.notify_all()
                return
            with cond:
                bytes_hilo[wid] += len(datos)
                n_descargados[0] += 1
                resultados[i] = ("ok", datos)
                cond.notify_all()

    if on_progreso is not None:
        on_progreso(snapshot(0))
        ultimo_informe = time.monotonic()
    else:
        ultimo_informe = t0

    for wid in range(n_hilos):
        threading.Thread(target=trabajador, args=(wid,),
                         daemon=True).start()

    try:
        try:
            f = open(part, "wb")
        except OSError as e:
            raise _error(f"no se pudo crear el fichero de descarga: {e}")
        with f:
            # Ventana: `hilos` trabajadores van cogiendo índices por delante,
            # pero aquí se escribe en orden estricto. Un TS concatenado en otro
            # orden no se reproduce.
            for i in range(total):
                while True:
                    # Cada vuelta mira cancelado y max_s: una cancelación a
                    # mitad responde en <= _ESPERA_VUELTA aunque un segmento
                    # esté atascado en read.
                    _comprueba(cancelado, max_s, t0)
                    with cond:
                        if estado["error"] is not None:
                            raise estado["error"]
                        if i in resultados:
                            clase, valor = resultados.pop(i)
                            break
                        if parar.is_set():
                            raise _error("descarga cancelada")
                        cond.wait(_ESPERA_VUELTA)
                    # Mientras se espera, informa de cómo van los hilos: sin
                    # esto la velocidad solo se vería al escribir cada bloque.
                    if (on_progreso is not None
                            and time.monotonic() - ultimo_informe
                            >= _ESPERA_VUELTA):
                        on_progreso(snapshot(i))
                        ultimo_informe = time.monotonic()
                if clase == "error":
                    parar.set()
                    raise valor
                _comprueba(cancelado, max_s, t0)
                f.write(valor)
                bytes_total += len(valor)
                with cond:
                    escrito[0] = i + 1
                    cond.notify_all()
                if on_progreso is not None:
                    on_progreso(snapshot(i + 1))
                    ultimo_informe = time.monotonic()
        try:
            os.replace(part, destino)
        except OSError as e:
            raise _error(f"no se pudo terminar el fichero de descarga: {e}")
    finally:
        with cond:
            parar.set()
            cond.notify_all()
    return {"destino": destino, "segmentos": total, "bytes": bytes_total,
            "segundos": time.monotonic() - t0}


def _flujo_directo(resp, cabeza, destino, part, on_progreso,
                   cancelado, max_s, t0):
    """Copia un TS que llega como respuesta directa, sin playlist."""

    def estado(hechos, bajados):
        seg = max(0.001, time.monotonic() - t0)
        velocidad = bajados / seg
        return {
            "hechos": hechos,
            "total": 1,
            "bytes": bajados,
            "segundos": seg,
            "hilos": 1,
            "hilos_bytes": [bajados],
            "hilos_vel": [velocidad],
            "velocidad": velocidad,
            "eta_s": 0 if hechos >= 1 else None,
        }

    total = 0
    declarado = _largo_declarado(resp)
    if on_progreso is not None:
        on_progreso(estado(0, 0))
    try:
        with open(part, "wb") as f:
            trozo = cabeza
            while trozo:
                _comprueba(cancelado, max_s, t0)
                f.write(trozo)
                total += len(trozo)
                try:
                    trozo = resp.read(_TROZO)
                except Exception as e:
                    raise _error(f"se cortó la descarga: "
                                 f"{type(e).__name__}: {e}")
            if declarado is not None and total < declarado:
                raise _error(f"se cortó la descarga: llegaron {total} de "
                             f"{declarado} bytes")
        os.replace(part, destino)
    finally:
        _cierra(resp)
    if on_progreso is not None:
        on_progreso(estado(1, total))
    return {"destino": destino, "segmentos": 1, "bytes": total,
            "segundos": time.monotonic() - t0}


def descarga_hls(url, destino, user_agent="VLC/3.0.20 LibVLC/3.0.20",
                 on_progreso=None, cancelado=None, timeout=20.0, max_s=None,
                 hilos=HILOS_POR_DEFECTO):
    """Descarga una URL HLS (o un TS directo) a `destino`.

    `on_progreso(estado)` se llama desde este mismo hilo, que nunca es el de
    Tk. `estado` es un dict con "hechos" y "total" (segmentos escritos y de la
    lista), "bytes" descargados por los trabajadores, "segundos" desde el
    inicio, "hilos" (trabajadores reales) con "hilos_bytes" e "hilos_vel" por
    cada uno, "velocidad" total en B/s y "eta_s" restante (None si no se sabe).
    `cancelado` puede ser un threading.Event o una función; `max_s` pone un
    tope de segundos totales. Devuelve
    {"destino", "segmentos", "bytes", "segundos"}.

    El fichero final solo se toca en el rename de `destino + ".part"` al
    terminar: ante cualquier fallo o cancelación se borra el temporal y el
    destino queda como estaba.
    """
    hilos = _hilos_validos(hilos)
    t0 = time.monotonic()
    part = destino + ".part"
    _borra(part, critico=True)
    abridor = _abridor()
    resp = None
    try:
        intento = 0
        while True:
            _comprueba(cancelado, max_s, t0)
            resp, cabeza, url_final, tipo, codigo, corto = _abre(
                abridor, url, user_agent, timeout)
            if not corto:
                break
            _cierra(resp)
            resp = None
            if _es_ts(cabeza, tipo):
                raise _error(f"se cortó la descarga de {url}")
            if intento < _REINTENTOS:
                intento += 1
                time.sleep(_ESPERA_REINTENTO)
                continue
            raise _error(f"se cortó la respuesta de {url}")
        if not cabeza.startswith(b"#EXTM3U"):
            if _parece_json_html(cabeza, tipo):
                raise _error(f"respuesta no HLS (HTTP {codigo})")
            if codigo >= 400:
                raise _error(f"el servidor respondió HTTP {codigo}")
            if not _es_ts(cabeza, tipo):
                raise _error(f"respuesta no HLS (HTTP {codigo})")
            return _flujo_directo(resp, cabeza, destino, part, on_progreso,
                                  cancelado, max_s, t0)
        texto = cabeza.decode("utf-8", "replace")
        _cierra(resp)
        resp = None

        saltos = 0
        while _es_maestra(texto):
            if saltos >= _SALTOS_MAESTRO:
                raise _error("demasiados saltos de lista maestra")
            variante = _primera_variante(texto)
            if not variante:
                raise _error("la lista maestra no tiene variantes")
            saltos += 1
            texto, url_final = _trae_playlist(
                abridor, urllib.parse.urljoin(url_final, variante),
                user_agent, timeout, cancelado, max_s, t0)

        urls = _segmentos(texto, url_final)
        if not urls:
            raise _error("la lista de segmentos está vacía")
        return _baja_segmentos(abridor, urls, destino, part, on_progreso,
                               cancelado, max_s, t0, user_agent, timeout,
                               hilos)
    except BaseException:
        _borra(part)
        raise
    finally:
        _cierra(resp)
