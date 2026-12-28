"""El servidor y el enrutador.

Responsabilidad
    `ThreadingHTTPServer` de la biblioteca estándar (un hilo por petición, que
    son pocas y cortas), una tabla de rutas, y el trabajo común a todas: leer la
    cookie de sesión, comprobar el testigo CSRF en cada POST, decidir si hay que
    mandar a `/entrar` o a `/crear-cuenta`, y servir los estáticos.

Trampas
    * Escucha en 0.0.0.0 por defecto, porque se entra desde otra máquina de la
      red. Se dice en el README, y hay `--host` para cerrarlo.
    * Nada de estado en variables de módulo: el servidor recibe el resto de
      piezas ya construidas (config, catálogo, tareas, planificador) y las pasa a
      los manejadores.
    * Las peticiones lentas —refrescar el catálogo, pedir el EPG— no se hacen
      dentro del manejador: se lanzan a un hilo y la página dice «actualizando».
    * Al apagar (SIGTERM de systemd o de Docker), se cierra el servidor y se avisa
      al planificador para que cierre las grabaciones en curso como es debido, no
      matando el ffmpeg de cualquier manera.
    * `FlujoDescarga` reenvía una descarga catch-up al navegador: cabeceras en
      el primer `write` y cuerpo por el socket con `send()` cancelable (chunked
      si la petición es HTTP/1.1).
"""

import html
import json
import mimetypes
import os
import re
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from psr.descarga import DescargaError
from psr.web.rutas import ManejadoresRutas


def _disposicion_cabecera(nombre, tipo="attachment"):
    """Content-Disposition con el nombre en ASCII y en UTF-8."""
    ascii_seguro = re.sub(r'[\x00-\x1f\x7f\\"]', "_",
                          nombre.encode("ascii", "replace").decode("ascii"))
    cita = urllib.parse.quote(nombre, safe="")
    return '%s; filename="%s"; filename*=UTF-8\'\'%s' % (
        tipo, ascii_seguro, cita)


class FlujoDescarga:
    """Salida para reenviar una descarga catch-up al navegador.

    Las cabeceras se mandan en el primer `write`, no antes: si falla la
    cuenta, el panel o la lista, la ruta todavía puede contestar con una
    página. La escritura va por el socket con esperas cortas para que una
    descarga en pausa se pueda cancelar desde la web.
    """

    def __init__(self, req, nombre, cancelado):
        self.req = req
        self.nombre = nombre
        self.cancelado = cancelado
        self.iniciado = False
        self._chunked = req.request_version == "HTTP/1.1"

    def _cabeceras(self):
        req = self.req
        # Antes de mandar nada: si el navegador ya no está, no hay a quién
        # contestarle con una página de error.
        self.iniciado = True
        if self._chunked:
            req.protocol_version = "HTTP/1.1"
        req.close_connection = True
        req.send_response(200)
        req.send_header("Content-Type", "video/mp2t")
        req.send_header("Content-Disposition",
                        _disposicion_cabecera(self.nombre))
        req.send_header("Cache-Control", "no-store")
        if self._chunked:
            req.send_header("Transfer-Encoding", "chunked")
        req.send_header("Connection", "close")
        req._enviar_cookies_pendientes()
        req.end_headers()
        req.wfile.flush()

    def _manda(self, datos):
        sock = self.req.connection
        sock.settimeout(0.5)
        vista = memoryview(datos)
        enviado = 0
        while enviado < len(vista):
            if self.cancelado():
                raise DescargaError("descarga cancelada")
            try:
                n = sock.send(vista[enviado:])
            except TimeoutError:
                continue
            if n == 0:
                raise ConnectionError("el navegador cerró la conexión")
            enviado += n

    def write(self, datos):
        if not self.iniciado:
            self._cabeceras()
        if not datos:
            return
        if self._chunked:
            self._manda(b"%x\r\n" % len(datos))
        self._manda(datos)
        if self._chunked:
            self._manda(b"\r\n")

    def terminar(self):
        if not self.iniciado:
            self._cabeceras()
        if self._chunked:
            self._manda(b"0\r\n\r\n")


class ServidorWeb(BaseHTTPRequestHandler):
    """Manejador HTTP con enrutador y dependencias inyectadas."""

    # HTTP/1.0 fuerza el cierre de la conexión tras cada respuesta. Evita que
    # clientes reutilicen un socket que queda medio colgado en Windows cuando
    # solo se envía Content-Length sin chunked encoding.
    protocol_version = "HTTP/1.0"

    def __init__(self, request, client_address, server, deps, rutas):
        self.deps = deps
        # Los manejadores se comparten entre peticiones: construir unos nuevos
        # en cada una borraba la cuenta de intentos fallidos de entrada, o sea
        # que el freno a la fuerza bruta no frenaba nada.
        self.rutas = rutas
        self._cookies_pendientes = []
        super().__init__(request, client_address, server)

    def log_message(self, formato, *args):
        deps = getattr(self, "deps", None)
        if deps and deps.get("log"):
            deps["log"].info("%s - %s" % (self.address_string(), formato % args))

    # ---- utilidades HTTP ---------------------------------------------
    def _cookie(self, nombre):
        cabecera = self.headers.get("Cookie", "")
        for parte in cabecera.split(";"):
            parte = parte.strip()
            if "=" in parte:
                k, v = parte.split("=", 1)
                if k == nombre:
                    return urllib.parse.unquote(v)
        return None

    def _set_cookie(self, nombre, valor, max_age, segura=False, http_only=True):
        partes = [f"{nombre}={urllib.parse.quote(valor, safe='')}; Path=/; Max-Age={max_age}"]
        if http_only:
            partes.append("HttpOnly")
        partes.append("SameSite=Lax")
        if segura:
            partes.append("Secure")
        self._cookies_pendientes.append("; ".join(partes))

    def _borrar_cookie(self, nombre):
        self._cookies_pendientes.append(f"{nombre}=; Path=/; Max-Age=0; HttpOnly")

    def _enviar_cookies_pendientes(self):
        for c in self._cookies_pendientes:
            self.send_header("Set-Cookie", c)
        self._cookies_pendientes.clear()

    def _sesion_actual(self):
        token = self._cookie("sesion")
        sesiones = self.deps.get("sesiones")
        if not token or not sesiones:
            return None, None
        return token, sesiones.obtener(token)

    def _redirigir(self, destino, codigo=302):
        self.close_connection = True
        self.send_response(codigo)
        self.send_header("Location", destino)
        self.send_header("Connection", "close")
        self._enviar_cookies_pendientes()
        self.end_headers()
        self.wfile.flush()

    def _enviar_html(self, contenido, codigo=200):
        raw = contenido.encode("utf-8")
        self.close_connection = True
        self.send_response(codigo)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self._enviar_cookies_pendientes()
        self.end_headers()
        self.wfile.write(raw)
        self.wfile.flush()

    def _enviar_json(self, datos, codigo=200):
        raw = json.dumps(datos, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.close_connection = True
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self._enviar_cookies_pendientes()
        self.end_headers()
        self.wfile.write(raw)
        self.wfile.flush()

    def _enviar_texto(self, texto, tipo="text/plain", codigo=200):
        raw = texto.encode("utf-8")
        self.close_connection = True
        self.send_response(codigo)
        self.send_header("Content-Type", f"{tipo}; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self._enviar_cookies_pendientes()
        self.end_headers()
        self.wfile.write(raw)
        self.wfile.flush()

    def _enviar_playlist(self, texto, nombre):
        """Manda una lista `.m3u` para descargar, sin caché y con su nombre."""
        raw = texto.encode("utf-8")
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "audio/x-mpegurl; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Disposition",
                         _disposicion_cabecera(nombre))
        self.send_header("Connection", "close")
        self._enviar_cookies_pendientes()
        self.end_headers()
        self.wfile.write(raw)
        self.wfile.flush()

    def _enviar_descarga(self, datos, tipo, nombre):
        """Manda unos datos binarios como descarga con su tipo y sin caché."""
        ascii_seguro = re.sub(r'[\x00-\x1f\x7f\\"]', "_",
                              nombre.encode("ascii", "replace").decode("ascii"))
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self._enviar_cookies_pendientes()
        self.send_header("Content-Disposition",
                         'attachment; filename="%s"' % ascii_seguro)
        self.end_headers()
        self.wfile.write(datos)
        self.wfile.flush()

    def _enviar_bytes(self, datos, tipo, codigo=200, cache=None):
        """Cuerpo binario con su tipo y su `Cache-Control`: lo que necesita el
        proxy de logos, donde un 404 sin cabecera haría reintentar al navegador
        en cada lienzo de la página."""
        self.close_connection = True
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(datos)))
        if cache:
            self.send_header("Cache-Control", cache)
        self.send_header("Connection", "close")
        self._enviar_cookies_pendientes()
        self.end_headers()
        if datos:
            self.wfile.write(datos)
        self.wfile.flush()

    def _enviar_error(self, codigo, mensaje=None):
        msg = mensaje or f"Error {codigo}"
        # A un navegador se le contesta con la misma piel que al resto de la
        # web: una página de texto plano en medio de la aplicación parece que
        # algo se ha roto por debajo, aunque solo sea una dirección mal
        # escrita. A un programa (o a un `fetch`) se le sigue dando texto.
        tipo = "text/plain; charset=utf-8"
        if "text/html" in (self.headers.get("Accept") or ""):
            from psr.web import vistas
            hay_sesion = bool(self._sesion_actual()[1])
            msg = vistas.error(codigo, mensaje, usuario=hay_sesion)
            tipo = "text/html; charset=utf-8"
        raw = msg.encode("utf-8")
        self.close_connection = True
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self._enviar_cookies_pendientes()
        self.end_headers()
        self.wfile.write(raw)
        self.wfile.flush()

    @staticmethod
    def _tipo_de_video(nombre):
        """El MIME por extensión; `.ts` es MPEG-TS, no TypeScript."""
        if nombre.lower().endswith(".ts"):
            return "video/mp2t"
        return mimetypes.guess_type(nombre)[0] or "application/octet-stream"

    def _enviar_fichero(self, camino, nombre=None, inline=False):
        """Manda un fichero para descargar, a trozos y admitiendo reanudar.

        A trozos porque una grabación de un partido son varios GB y no caben en
        memoria; y con `Range` porque una descarga de ese tamaño se corta antes
        o después, y sin poder reanudarla habría que empezar de cero.
        """
        nombre = nombre or os.path.basename(camino)
        try:
            total = os.path.getsize(camino)
        except OSError:
            return self._enviar_error(404, "el fichero ya no está en su sitio")

        desde, hasta = 0, total - 1
        parcial = False
        rango = self.headers.get("Range", "")
        m = re.match(r"bytes=(\d*)-(\d*)$", rango.strip()) if rango else None
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                desde = int(m.group(1))
                if m.group(2):
                    hasta = min(int(m.group(2)), total - 1)
            else:                                  # bytes=-N: los últimos N
                desde = max(0, total - int(m.group(2)))
            if desde > hasta or desde >= total:
                self.close_connection = True
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % total)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            parcial = True

        cuantos = hasta - desde + 1
        # El nombre lleva tildes y espacios: se manda en las dos formas que
        # entienden los navegadores, la de toda la vida y la de UTF-8.
        self.close_connection = True
        self.send_response(206 if parcial else 200)
        self.send_header("Content-Type", self._tipo_de_video(nombre))
        self.send_header("Content-Length", str(cuantos))
        self.send_header("Accept-Ranges", "bytes")
        if parcial:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (desde, hasta, total))
        disposicion = "inline" if inline else "attachment"
        self.send_header("Content-Disposition",
                         _disposicion_cabecera(nombre, disposicion))
        self.send_header("Connection", "close")
        self._enviar_cookies_pendientes()
        self.end_headers()

        try:
            with open(camino, "rb") as f:
                f.seek(desde)
                quedan = cuantos
                while quedan > 0:
                    trozo = f.read(min(262144, quedan))
                    if not trozo:
                        break
                    self.wfile.write(trozo)
                    quedan -= len(trozo)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            # El navegador ha cerrado la descarga a medias. Es normal y no es
            # un error del programa: no se ensucia el log con una traza.
            pass

    def _leer_post(self):
        longitud = self.headers.get("Content-Length")
        if not longitud:
            return {}
        datos = self.rfile.read(int(longitud)).decode("utf-8", "replace")
        return urllib.parse.parse_qs(datos, keep_blank_values=True)

    def _campos(self, post):
        return {k: v[0] if len(v) == 1 else v for k, v in post.items()}

    def _comprobar_csrf(self, token_sesion, post):
        csrf = self._campos(post).get("csrf", "")
        if not csrf:
            # Un `fetch()` con POST no lleva formulario: el testigo viene
            # entonces en la cabecera X-CSRF, que el navegador toma del
            # `<meta name="csrf">` de la página.
            csrf = self.headers.get("X-CSRF", "")
        sesiones = self.deps.get("sesiones")
        from psr.seguridad import verificar_csrf
        if not verificar_csrf(sesiones, token_sesion, csrf):
            self.deps.get("log").warning("CSRF inválido desde %s", self.client_address[0])
            return False
        return True

    # ---- enrutador -----------------------------------------------------
    def _enrutar(self, metodo):
        ruta = urllib.parse.urlparse(self.path).path
        token_sesion, sesion = self._sesion_actual()

        # El navegador pide el icono en cada página. Sin ruta propia acababa
        # redirigido a /entrar: una petición de más por página, y ruido en el
        # log. Se contesta sin contenido y sin mirar la sesión.
        if ruta == "/favicon.ico":
            self.close_connection = True
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "max-age=86400")
            self.send_header("Connection", "close")
            self.end_headers()
            return

        config = self.deps.get("config")
        if not config.tiene_cuenta_admin() and not ruta.startswith("/estatico/"):
            if ruta == "/crear-cuenta" and metodo == "POST":
                return self.rutas.crear_cuenta_post(self, token_sesion)
            return self.rutas.crear_cuenta_get(self)

        if (not sesion and ruta not in ("/entrar", "/crear-cuenta")
                and not ruta.startswith("/estatico/")
                and not ruta.startswith("/ver/")):
            # Las rutas de datos —`/api/*` y `/estado`— contestan 401 en JSON en
            # vez de redirigir a `/entrar`: quien las llama es JavaScript, y una
            # redirección a un formulario de login no se puede leer.
            if ruta.startswith("/api/") or ruta == "/estado":
                return self._enviar_json({"error": "sin sesión"}, 401)
            return self._redirigir("/entrar")

        if ruta.startswith("/estatico/"):
            return self.rutas.estatico(self, ruta)

        tabla = [
            ("GET", r"^/$", self.rutas.inicio),
            ("GET", r"^/api/canales$", self.rutas.api_canales),
            ("GET", r"^/api/programas$", self.rutas.api_programas),
            ("GET", r"^/programas$", self.rutas.programas),
            ("GET", r"^/logo/(\d+)$", self.rutas.logo),
            ("GET", r"^/entrar$", self.rutas.entrar_get),
            ("POST", r"^/entrar$", self.rutas.entrar_post),
            ("POST", r"^/salir$", self.rutas.salir),
            ("GET", r"^/canal/(\d+)$", self.rutas.canal_ficha),
            ("POST", r"^/canal/(\d+)/favorito$", self.rutas.canal_favorito),
            ("POST", r"^/canales/refrescar$", self.rutas.canales_refrescar),
            ("POST", r"^/tareas/nueva$", self.rutas.tarea_nueva),
            ("POST", r"^/tareas/ahora$", self.rutas.tarea_ahora),
            ("GET", r"^/api/solapes$", self.rutas.api_solapes),
            ("GET", r"^/api/estimacion$", self.rutas.api_estimacion),
            ("GET", r"^/api/tareas$", self.rutas.api_tareas),
            ("GET", r"^/api/tarea/([^/]+)$", self.rutas.api_tarea),
            ("GET", r"^/tarea/([^/]+)/detalle$", self.rutas.tarea_detalle),
            ("GET", r"^/tareas$", self.rutas.lista_tareas),
            ("GET", r"^/tarea/([^/]+)$", self.rutas.tarea_editar_get),
            ("POST", r"^/tarea/([^/]+)$", self.rutas.tarea_editar_post),
            ("POST", r"^/tarea/([^/]+)/borrar$", self.rutas.tarea_borrar),
            ("POST", r"^/tarea/([^/]+)/parar$", self.rutas.tarea_parar),
            ("POST", r"^/tarea/([^/]+)/duplicar$", self.rutas.tarea_duplicar),
            ("GET", r"^/opciones$", self.rutas.opciones_get),
            ("POST", r"^/opciones$", self.rutas.opciones_post),
            ("POST", r"^/opciones/probar$", self.rutas.opciones_probar),
            ("POST", r"^/opciones/probar-aviso$", self.rutas.opciones_probar_aviso),
            ("GET", r"^/estado$", self.rutas.estado),
            ("GET", r"^/carpetas$", self.rutas.carpetas),
            ("GET", r"^/descargar/([^/]+)$", self.rutas.descargar),
            ("GET", r"^/ver/([A-Za-z0-9_-]+)\.m3u$", self.rutas.directo_m3u),
            ("GET", r"^/ver/([A-Za-z0-9_-]+)$", self.rutas.directo_redirigir),
            ("GET", r"^/vlc/asociar\.reg$", self.rutas.asociar_vlc_reg),
            ("GET", r"^/grabaciones$", self.rutas.grabaciones_pagina),
            ("GET", r"^/grabaciones/descargar$", self.rutas.grabaciones_descargar),
            ("POST", r"^/grabaciones/borrar$", self.rutas.grabaciones_borrar),
            ("POST", r"^/grabaciones/borrar-todas$", self.rutas.grabaciones_borrar_todas),
            ("GET", r"^/grabaciones/ver$", self.rutas.grabaciones_ver),
            ("GET", r"^/grabaciones/stream$", self.rutas.grabaciones_stream),
            ("GET", r"^/api/player$", self.rutas.api_player),
            ("GET", r"^/catchup$", self.rutas.catchup_get),
            ("POST", r"^/catchup/descargar$", self.rutas.catchup_descargar),
            ("POST", r"^/catchup/cancelar$", self.rutas.catchup_cancelar),
        ]

        for m, patron, manejador in tabla:
            if m != metodo:
                continue
            coincidencia = re.match(patron, ruta)
            if coincidencia:
                return manejador(self, token_sesion, sesion, *coincidencia.groups())

        self._enviar_error(404)

    def do_GET(self):
        return self._enrutar("GET")

    def do_POST(self):
        return self._enrutar("POST")


class Servidor:
    """Envoltorio que arranca y para el ThreadingHTTPServer."""

    def __init__(self, host, puerto, deps):
        self.host = host
        self.puerto = puerto
        self.deps = deps
        self.rutas = ManejadoresRutas(deps)
        self._httpd = None

    def arrancar(self):
        self._httpd = ThreadingHTTPServer(
            (self.host, self.puerto),
            lambda *args: ServidorWeb(*args, deps=self.deps, rutas=self.rutas),
        )
        self.deps.get("log").info("web escuchando en %s:%d", self.host, self.puerto)
        self._httpd.serve_forever()

    def parar(self):
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
