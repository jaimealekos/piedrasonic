"""Prueba de punta a punta de la sección web de catch-up.

Sin red exterior: un panel Xtream falso local sirve el login, las playlists HLS
y los cuatro segmentos TS. Monta el servidor web de verdad sobre una carpeta de
pruebas y recorre selector, cuadrante, descarga, progreso, cancelación y error.

    python3 pruebas/catchup_web.py
"""

import http.client
import http.cookiejar
import json
import os
import re
import shutil
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from psr import catchup  # noqa
from psr.catalogo import Catalogo  # noqa
from psr.catchup_descargas import GestorDescargas  # noqa
from psr.config import Config  # noqa
from psr.registro import configurar  # noqa
from psr.seguridad import Sesiones, hashear_contrasena  # noqa
from psr.tareas import AlmacenTareas  # noqa
from psr.web.servidor import Servidor  # noqa

USUARIO = "jefe"
CLAVE = "una-clave-larga-de-prueba"
BASE = os.path.join(AQUI, "grabado", "catchup_web")
DATOS = os.path.join(BASE, "datos")
GRABACIONES = os.path.join(BASE, "grabaciones")

mal = []


def comprueba(que, condicion, detalle=""):
    print("   %-62s %s%s" % (que, "bien" if condicion else "MAL",
                             "" if condicion else "  <- " + str(detalle)[:200]))
    if not condicion:
        mal.append(que)


def trozo_segmento(n, tamano=20000):
    relleno = bytes([n & 0xFF]) * max(0, tamano - 2)
    return bytes([0x47, n & 0xFF]) + relleno


def esperado_hls(n=4, tamano=20000):
    return b"".join(trozo_segmento(i, tamano) for i in range(n))


class _ServidorHTTP(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, formato, *args):
        pass

    def _contesta(self, codigo, cuerpo, tipo="application/json"):
        if isinstance(cuerpo, str):
            cuerpo = cuerpo.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        try:
            self.wfile.write(cuerpo)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        panel = self.server.panel
        parsed = urllib.parse.urlparse(self.path)
        ruta = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        if ruta == "/player_api.php":
            if (qs.get("username", [""])[0] != panel.usuario
                    or qs.get("password", [""])[0] != panel.clave):
                return self._contesta(403, {"error": "no autorizado"})
            dt = datetime.now()
            ts = time.time()
            datos = {
                "user_info": {
                    "username": panel.usuario,
                    "auth": 1,
                    "status": "Active",
                },
                "server_info": {
                    "timezone": "UTC",
                    "time_now": (dt - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S"),
                    "timestamp_now": int(ts),
                },
            }
            return self._contesta(200, json.dumps(datos))

        if ruta.startswith("/timeshift/"):
            partes = ruta.strip("/").split("/")
            if len(partes) != 6:
                return self._contesta(404, {"error": "no existe"})
            _, u, p, dur, inicio, archivo = partes
            u = urllib.parse.unquote(u)
            p = urllib.parse.unquote(p)
            if u != panel.usuario or p != panel.clave:
                return self._contesta(404, {"error": "no existe"})
            if archivo.endswith(".m3u8"):
                stream = archivo[:-5]
                with panel.lock:
                    panel.peticiones.append({
                        "path": ruta, "usuario": u, "clave": p,
                        "dur": dur, "inicio": inicio, "stream": stream,
                    })
                if stream == "104":
                    return self._contesta(404, json.dumps({"error": "no existe"}))
                lineas = ["#EXTM3U", "#EXT-X-VERSION:3",
                          "#EXT-X-TARGETDURATION:2", "#EXT-X-MEDIA-SEQUENCE:0"]
                for i in range(panel.n_segmentos):
                    lineas.append("#EXTINF:2.000,")
                    lineas.append("seg%d.ts" % i)
                lineas.append("#EXT-X-ENDLIST")
                return self._contesta(200, "\n".join(lineas) + "\n",
                                      "application/vnd.apple.mpegurl")
            m = re.match(r"^seg(\d+)\.ts$", archivo)
            if m:
                n = int(m.group(1))
                if (panel.fallo_segmento is not None
                        and n == panel.fallo_segmento):
                    if panel.demora_fallo:
                        time.sleep(panel.demora_fallo)
                    return self._contesta(404,
                                          json.dumps({"error": "no existe"}))
                demora = panel.demora
                if demora:
                    time.sleep(demora)
                return self._contesta(
                    200, trozo_segmento(n, panel.tamano_segmento),
                    "video/mp2t")

        return self._contesta(404, {"error": "no existe"})


class PanelFalso:
    def __init__(self):
        self.usuario = "usuario_secreto"
        self.clave = "clave_secreta"
        self.demora = 0.0
        self.n_segmentos = 4
        self.tamano_segmento = 20000
        self.fallo_segmento = None
        self.demora_fallo = 0.0
        self.peticiones = []
        self.segmentos = []
        self.lock = threading.Lock()
        self.httpd = _ServidorHTTP(("127.0.0.1", 0), _Handler)
        self.httpd.panel = self
        self.url = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        self.hilo = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.hilo.start()

    def reinicia(self):
        self.demora = 0.0
        self.n_segmentos = 4
        self.tamano_segmento = 20000
        self.fallo_segmento = None
        self.demora_fallo = 0.0

    def parar(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Navegador:
    def __init__(self, base):
        self.base = base
        self.galletas = http.cookiejar.CookieJar()
        self.abridor = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.galletas),
            _SinRedirecciones())

    def cookie_header(self):
        return "; ".join(
            "%s=%s" % (c.name, urllib.parse.quote(c.value, safe=""))
            for c in self.galletas)

    def pide(self, ruta, campos=None, json_=False, raw=False):
        datos = (urllib.parse.urlencode(campos).encode("utf-8")
                 if campos is not None else None)
        req = urllib.request.Request(self.base + ruta, data=datos)
        if json_:
            req.add_header("Accept", "application/json")
        try:
            r = self.abridor.open(req, timeout=20)
        except urllib.error.HTTPError as e:
            r = e
        codigo = r.status if hasattr(r, "status") else r.code
        self.cabeceras = r.headers
        cuerpo = r.read()
        if raw:
            return codigo, r.headers.get("Location", ""), cuerpo
        return codigo, r.headers.get("Location", ""), cuerpo.decode("utf-8", "replace")


def saca_csrf(html):
    m = re.search(r'name="csrf" content="([^"]+)"', html)
    return m.group(1) if m else ""


def estado(nav):
    _, _, cuerpo = nav.pide("/estado", json_=True)
    return json.loads(cuerpo).get("catchup") or {}


def espera_estado(nav, condicion, timeout=10.0):
    fin = time.monotonic() + timeout
    c = {}
    while time.monotonic() < fin:
        c = estado(nav)
        if condicion(c):
            return c
        time.sleep(0.05)
    return c


def arranca(deps):
    servidor = Servidor("127.0.0.1", 0, deps)
    threading.Thread(target=servidor.arrancar, daemon=True).start()
    fin = time.monotonic() + 5
    while servidor._httpd is None and time.monotonic() < fin:
        time.sleep(0.05)
    return servidor, "http://127.0.0.1:%d" % servidor._httpd.server_address[1]


def host_puerto(base):
    u = urllib.parse.urlparse(base)
    return u.hostname, u.port


def peticion_navegador_cruda(base, cookie, campos, version="HTTP/1.1"):
    """Abre un POST de descarga al navegador y NO lee la respuesta."""
    host, puerto = host_puerto(base)
    cuerpo = urllib.parse.urlencode(campos).encode("utf-8")
    cabeceras = (
        "POST /catchup/descargar %s\r\n"
        "Host: %s:%d\r\n"
        "Cookie: %s\r\n"
        "Content-Type: application/x-www-form-urlencoded\r\n"
        "Content-Length: %d\r\n"
        "Connection: close\r\n"
        "\r\n" % (version, host, puerto, cookie, len(cuerpo))).encode("ascii")
    sock = socket.create_connection((host, puerto), timeout=10)
    sock.sendall(cabeceras + cuerpo)
    return sock


def monta(panel):
    if os.path.exists(BASE):
        shutil.rmtree(BASE)
    os.makedirs(GRABACIONES, exist_ok=True)
    cfg = Config(DATOS)
    log = configurar(cfg.registro_path)
    log.setLevel("ERROR")
    cfg.set("admin", {"usuario": USUARIO, **hashear_contrasena(CLAVE)})
    cfg.set("panel", {
        "url": panel.url,
        "usuario": panel.usuario,
        "contrasena": panel.clave,
        "user_agent": "UA-prueba",
        "formato": "m3u8",
    })
    cfg.set("carpeta_grabaciones", GRABACIONES)
    cfg.aplicar_carpeta_grabaciones()
    cfg.guardar()
    sesiones = Sesiones(cfg.sesiones_path, duracion_dias=cfg.get("cookie_dias", 365))
    catalogo = Catalogo(cfg, log)
    canales = [
        {"stream_id": 101, "name": "Canal con archivo", "category_name": "TEST",
         "tv_archive": "1", "tv_archive_duration": "3"},
        {"stream_id": 102, "name": "Canal sin archivo", "category_name": "TEST",
         "tv_archive": "0"},
        {"stream_id": 104, "name": "Canal roto", "category_name": "OTRO",
         "tv_archive": "1", "tv_archive_duration": "5"},
    ]
    catalogo._indexar(canales)
    catalogo._guardar(canales)
    tareas = AlmacenTareas(cfg.tareas_path, log, cfg)
    deps = {
        "config": cfg, "sesiones": sesiones, "catalogo": catalogo,
        "tareas": tareas, "descargas": GestorDescargas(cfg, log), "log": log,
    }
    return cfg, deps, log


def celda_de(dia, hora):
    return catchup.hora_celda(datetime(dia.year, dia.month, dia.day, hora))


def corre():
    panel = PanelFalso()
    servidor = None
    servidor_sin = None
    try:
        cfg, deps, log = monta(panel)
        servidor, base = arranca(deps)
        nav = Navegador(base)
        nav.pide("/entrar", {"usuario": USUARIO, "clave": CLAVE})
        codigo, _, html = nav.pide("/catchup")
        csrf = saca_csrf(html)
        comprueba("entrar y sacar testigo CSRF", codigo == 200 and bool(csrf), str(codigo))

        hoy = datetime.now()
        ayer = hoy.date() - timedelta(days=1)
        antier = hoy.date() - timedelta(days=2)
        cell10 = celda_de(ayer, 10)
        cell11 = celda_de(ayer, 11)
        cell9 = celda_de(ayer, 9)
        cell7 = celda_de(ayer, 7)
        cell8 = celda_de(ayer, 8)

        # 1. Página sin canal
        print("\n--- 1. página Catch-up y selector")
        comprueba("GET /catchup da 200 con su título",
                  codigo == 200 and "<h1>Catch-up</h1>" in html, str(codigo))
        comprueba("la barra tiene el enlace a /catchup",
                  'href="/catchup"' in html)
        comprueba("selector con 101 y 104, sin 102",
                  'value="101"' in html and 'value="104"' in html
                  and 'value="102"' not in html)
        comprueba("sin canal no hay tabla .cuadrante",
                  '<table class="cuadrante' not in html)
        comprueba("selector agrupado y con opción seleccionada después",
                  '<optgroup label="OTRO">' in html and '<optgroup label="TEST">' in html)

        # 2. Cuadrante
        print("\n--- 2. cuadrante del canal 101")
        codigo, _, html = nav.pide("/catchup?canal=101")
        comprueba("GET /catchup?canal=101 da 200 con cuadrante",
                  codigo == 200 and '<table class="cuadrante' in html, str(codigo))
        columnas = len(re.findall(r'<th scope="col"', html))
        filas = len(re.findall(r'<th scope="row">', html))
        comprueba("3 columnas de día y 24 filas de hora",
                  columnas == 3 and filas == 24, "%s/%s" % (columnas, filas))
        comprueba("la tabla lleva el ancho mínimo según los días (--dias:3)",
                  '<table class="cuadrante" style="--dias:3">' in html)
        comprueba("hay celdas disponibles y la de ayer a las 10 está",
                  'name="celda"' in html and 'value="%s"' % cell10 in html)
        if datetime.now().hour < 23:
            futura = celda_de(hoy.date(), 23)
            comprueba("una hora futura de hoy no es celda",
                      'value="%s"' % futura not in html, futura)
        fuera = celda_de(hoy.date() - timedelta(days=3), 10)
        comprueba("una hora fuera de la ventana no aparece",
                  'value="%s"' % fuera not in html, fuera)

        # 3. Clics en celdas
        print("\n--- 3. selección de franja con clics")
        codigo, _, html = nav.pide("/catchup?canal=101&celda=" +
                                   urllib.parse.quote(cell10))
        comprueba("primer clic: ini con esa celda y resumen con Inicio",
                  codigo == 200 and ('name="ini" value="%s"' % cell10) in html
                  and "<dt>Inicio</dt>" in html and "Pincha la hora final" in html,
                  str(codigo))
        codigo, _, html = nav.pide(
            "/catchup?canal=101&ini=%s&celda=%s"
            % (urllib.parse.quote(cell10), urllib.parse.quote(cell11)))
        comprueba("segundo clic: ini y fin, resumen con Fin y duración 2 h",
                  ('name="fin" value="%s"' % cell11) in html
                  and "<dt>Inicio</dt>" in html and "<dt>Fin</dt>" in html and "<dd>2\u00a0h</dd>" in html,
                  html[html.find("data-catchup-resumen"):][:300])
        comprueba("formulario de descarga con canal_id=101, ini y fin",
                  'name="canal_id" value="101"' in html
                  and ('name="ini" value="%s"' % cell10) in html
                  and ('name="fin" value="%s"' % cell11) in html)
        codigo, _, html = nav.pide(
            "/catchup?canal=101&ini=%s&celda=%s"
            % (urllib.parse.quote(cell10), urllib.parse.quote(cell10)))
        resumen = html[html.find("data-catchup-resumen"):]
        resumen = resumen[:resumen.find("</dl>")]
        comprueba("la misma celda dos veces: ini == fin, 1 h e Inicio y fin",
                  codigo == 200
                  and ('name="ini" value="%s"' % cell10) in html
                  and ('name="fin" value="%s"' % cell10) in html
                  and "Inicio y fin" in html and "<dd>1\u00a0h</dd>" in html
                  and "<dt>Inicio</dt>" in resumen and "<dt>Fin</dt>" in resumen,
                  resumen)
        codigo, _, html = nav.pide(
            "/catchup?canal=101&ini=%s&celda=%s"
            % (urllib.parse.quote(cell8), urllib.parse.quote(cell7)))
        resumen = html[html.find("data-catchup-resumen"):]
        resumen = resumen[:resumen.find("</dl>")]
        comprueba("clic al revés se ordena en el resumen",
                  resumen.find("07:00") >= 0
                  and resumen.find("07:00") < resumen.find("08:00"), resumen)
        inicios = re.findall(r'<input type="hidden" name="ini" value="([^"]*)"', html)
        fines = re.findall(r'<input type="hidden" name="fin" value="([^"]*)"', html)
        comprueba("clic al revés ordena los campos ocultos ini/fin",
                  inicios == [cell7, cell7] and fines == [cell8, cell8],
                  "ini=%s fin=%s" % (inicios, fines))
        marca_form = html.find('<form method="post" action="/catchup/descargar"')
        form_desc = html[marca_form:html.find("</form>", marca_form)]
        ini_form = re.search(r'name="ini" value="([^"]*)"', form_desc)
        fin_form = re.search(r'name="fin" value="([^"]*)"', form_desc)
        codigo, destino, _ = nav.pide(
            "/catchup/descargar",
            {"csrf": csrf, "canal_id": "101",
             "ini": ini_form.group(1) if ini_form else "",
             "fin": fin_form.group(1) if fin_form else ""})
        qs_reves = urllib.parse.parse_qs(urllib.parse.urlparse(destino).query)
        comprueba("el POST del formulario descarga la franja ordenada",
                  codigo == 302 and qs_reves.get("ini") == [cell7]
                  and qs_reves.get("fin") == [cell8],
                  "%s %s" % (codigo, qs_reves))
        c = espera_estado(
            nav, lambda x: x.get("en_curso") is None
            and (x.get("ultima") or {}).get("estado") == "terminada")
        ini7 = datetime(ayer.year, ayer.month, ayer.day, 7)
        fin8 = datetime(ayer.year, ayer.month, ayer.day, 8)
        nombre_reves = catchup.nombre_fichero("Canal con archivo", ini7, fin8)
        comprueba("y deja el fichero de esa franja ordenada",
                  c.get("en_curso") is None
                  and (c.get("ultima") or {}).get("estado") == "terminada"
                  and os.path.isfile(os.path.join(GRABACIONES, nombre_reves)),
                  "%s %s" % (nombre_reves, str(c)[:160]))
        codigo, _, html = nav.pide(
            "/catchup?canal=101&ini=%s&fin=%s&celda=%s"
            % (urllib.parse.quote(cell10), urllib.parse.quote(cell11),
               urllib.parse.quote(cell9)))
        resumen = html[html.find("data-catchup-resumen"):]
        resumen = resumen[:resumen.find("</dl>")]
        comprueba("tercer clic reinicia ini y quita fin",
                  "<dt>Inicio</dt>" in resumen and "Pincha la hora final" in resumen
                  and "09:00" in resumen and "Elige inicio y fin" in html, resumen)

        # 4. Errores de POST
        print("\n--- 4. errores de descargar")
        codigo, _, _ = nav.pide("/catchup/descargar",
                                {"canal_id": "101", "ini": cell10, "fin": cell11})
        comprueba("sin CSRF da 400", codigo == 400, str(codigo))
        comprueba("y no inicia nada",
                  estado(nav).get("en_curso") is None, str(estado(nav)))
        codigo, _, html = nav.pide("/catchup/descargar",
                                   {"csrf": csrf, "canal_id": "102",
                                    "ini": cell10, "fin": cell11})
        comprueba("canal sin archivo da 400 con aviso",
                  codigo == 400 and "no tiene archivo" in html,
                  "%s %s" % (codigo, html[:120]))
        manana = celda_de(hoy.date() + timedelta(days=1), 10)
        codigo, _, html = nav.pide("/catchup/descargar",
                                   {"csrf": csrf, "canal_id": "101",
                                    "ini": manana, "fin": manana})
        comprueba("hora futura da 400", codigo == 400, str(codigo))
        codigo, _, html = nav.pide("/catchup/descargar",
                                   {"csrf": csrf, "canal_id": "101",
                                    "ini": "basura", "fin": "basura"})
        comprueba("formato inválido da 400", codigo == 400, str(codigo))
        codigo, _, cuerpo = nav.pide("/catchup/descargar",
                                     {"csrf": csrf, "canal_id": "102",
                                      "ini": cell10, "fin": cell11}, json_=True)
        datos = json.loads(cuerpo)
        comprueba("en JSON el error es {\"error\": ...} con su código",
                  codigo == 400 and "no tiene archivo" in datos.get("error", ""),
                  "%s %s" % (codigo, cuerpo[:120]))

        # 5. Descarga HTML completa
        print("\n--- 5. descarga completa")
        panel.demora = 0.4
        codigo, destino, _ = nav.pide("/catchup/descargar",
                                      {"csrf": csrf, "canal_id": "101",
                                       "ini": cell10, "fin": cell11})
        comprueba("POST HTML redirige a /catchup con canal, ini y fin",
                  codigo == 302 and destino.startswith("/catchup?"), "%s %s" % (codigo, destino))
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(destino).query)
        comprueba("la redirección lleva las horas en punto",
                  qs.get("canal") == ["101"] and qs.get("ini") == [cell10]
                  and qs.get("fin") == [cell11], str(qs))
        c = estado(nav)
        en_curso = c.get("en_curso") or {}
        comprueba("GET /estado muestra catchup.en_curso con canal, minutos y progreso",
                  en_curso.get("canal_id") == 101 and en_curso.get("minutos") == 120
                  and isinstance(en_curso.get("progreso"), dict),
                  str(en_curso)[:250])
        c = espera_estado(
            nav, lambda x: x.get("en_curso") is None
            and (x.get("ultima") or {}).get("estado") == "terminada")
        comprueba("la descarga termina bien",
                  c.get("en_curso") is None
                  and (c.get("ultima") or {}).get("estado") == "terminada",
                  str(c)[:250])
        inicio_local = datetime(ayer.year, ayer.month, ayer.day, 10)
        fin_local = inicio_local + timedelta(hours=1)
        nombre = catchup.nombre_fichero("Canal con archivo", inicio_local, fin_local)
        ruta = os.path.join(GRABACIONES, nombre)
        comprueba("el .ts existe con el nombre esperado",
                  os.path.isfile(ruta), nombre)
        if os.path.isfile(ruta):
            with open(ruta, "rb") as f:
                contenido = f.read()
            comprueba("el contenido es la concatenación exacta de los 4 segmentos",
                      contenido == esperado_hls(),
                      "%d bytes" % len(contenido))
        esperada_srv = (inicio_local - timedelta(hours=1)).strftime("%Y-%m-%d:%H-%M")
        with panel.lock:
            peticiones = list(panel.peticiones)
        path_esperado = ("/timeshift/%s/%s/120/%s/101.m3u8"
                         % (panel.usuario, panel.clave, esperada_srv))
        comprueba("el panel recibió la URL timeshift con desfase -1 h",
                  any(p["path"] == path_esperado for p in peticiones),
                  "%s en %s" % (path_esperado, [p["path"] for p in peticiones]))
        comprueba("con duration=120 y stream=101",
                  any(p["dur"] == "120" and p["stream"] == "101"
                      for p in peticiones))

        codigo, _, html = nav.pide("/catchup")
        comprueba("la página tras terminar muestra Descarga terminada y el nombre",
                  "Descarga terminada" in html and nombre in html,
                  str(codigo))
        q_nombre = urllib.parse.quote(nombre)
        comprueba("el resultado ofrece las tres opciones en orden",
                  ('href="/grabaciones/descargar?f=%s" download>'
                   '1 · Descargar original</a>' % q_nombre) in html
                  and ('href="/grabaciones/ver?f=%s&amp;calidad=baja">'
                       '2 · Comprimir a baja calidad</a>' % q_nombre) in html
                  and ('href="/grabaciones/ver?f=%s&amp;calidad=media">'
                       '3 · Comprimir a media calidad</a>' % q_nombre) in html
                  and html.index("1 · Descargar original")
                  < html.index("2 · Comprimir a baja calidad")
                  < html.index("3 · Comprimir a media calidad")
                  < html.index("Ver en Grabaciones"),
                  html[html.find("Descarga terminada"):][:600])
        m = re.search(r'href="(/grabaciones/descargar\?f=[^"]+)"', html)
        comprueba("y el enlace de descarga del resultado",
                  bool(m), html[html.find("Descarga terminada"):][:300])
        if m:
            enlace = m.group(1).replace("&amp;", "&")
            codigo_d, _, cuerpo_d = nav.pide(enlace, raw=True)
            comprueba("el enlace devuelve el mismo contenido",
                      codigo_d == 200 and cuerpo_d == esperado_hls(),
                      str(codigo_d))
        _, _, html = nav.pide("/grabaciones")
        comprueba("/grabaciones lista el fichero", nombre in html)
        _, _, html = nav.pide("/catchup?canal=101&ini=%s&fin=%s"
                              % (urllib.parse.quote(cell10), urllib.parse.quote(cell11)))
        comprueba("con la selección en la URL el cuadrante la renderiza",
                  "<dt>Inicio</dt>" in html and "<dt>Fin</dt>" in html
                  and ('name="ini" value="%s"' % cell10) in html
                  and ('name="fin" value="%s"' % cell11) in html)

        # JSON de éxito
        cell12 = celda_de(ayer, 12)
        cell13 = celda_de(ayer, 13)
        codigo, _, cuerpo = nav.pide("/catchup/descargar",
                                     {"csrf": csrf, "canal_id": "101",
                                      "ini": cell12, "fin": cell13}, json_=True)
        datos = json.loads(cuerpo)
        snap = datos.get("descarga") or {}
        comprueba("POST JSON contesta ok y snapshot",
                  codigo == 200 and datos.get("ok") is True
                  and snap.get("inicio") == cell12 and snap.get("fin") == cell13
                  and snap.get("minutos") == 120 and str(snap.get("nombre", "")).endswith(".ts")
                  and snap.get("estado") in ("preparando", "descargando"),
                  "%s %s" % (codigo, cuerpo[:250]))
        c = espera_estado(
            nav, lambda x: x.get("en_curso") is None
            and (x.get("ultima") or {}).get("estado") == "terminada"
            and (x.get("ultima") or {}).get("nombre") == snap.get("nombre"))
        comprueba("la descarga JSON también termina bien",
                  (c.get("ultima") or {}).get("estado") == "terminada"
                  and (c.get("ultima") or {}).get("nombre") == snap.get("nombre"),
                  str(c)[:250])

        # 6. Segunda descarga y cancelación
        print("\n--- 6. segunda descarga y cancelación")
        cell14 = celda_de(ayer, 14)
        cell15 = celda_de(ayer, 15)
        panel.demora = 0.4
        codigo, _, cuerpo = nav.pide("/catchup/descargar",
                                     {"csrf": csrf, "canal_id": "101",
                                      "ini": cell14, "fin": cell15}, json_=True)
        comprueba("primera descarga de la pareja iniciada",
                  codigo == 200 and json.loads(cuerpo).get("ok") is True,
                  "%s %s" % (codigo, cuerpo[:120]))
        codigo, _, cuerpo = nav.pide("/catchup/descargar",
                                     {"csrf": csrf, "canal_id": "101",
                                      "ini": cell14, "fin": cell15}, json_=True)
        comprueba("segunda en JSON da 409 con error",
                  codigo == 409 and "error" in json.loads(cuerpo),
                  "%s %s" % (codigo, cuerpo[:120]))
        codigo, _, html = nav.pide("/catchup/descargar",
                                   {"csrf": csrf, "canal_id": "101",
                                    "ini": cell14, "fin": cell15})
        comprueba("segunda en HTML da 409 con aviso",
                  codigo == 409 and "alerta" in html and "curso" in html,
                  "%s" % codigo)
        codigo, _, cuerpo = nav.pide("/catchup/cancelar", {"csrf": csrf}, json_=True)
        datos_cancelar = json.loads(cuerpo)
        comprueba("POST cancelar en JSON contesta ok y cancelada true",
                  codigo == 200
                  and datos_cancelar.get("ok") is True
                  and datos_cancelar.get("cancelada") is True,
                  "%s %s" % (codigo, datos_cancelar))
        codigo, loc, _ = nav.pide("/catchup/cancelar", {"csrf": csrf})
        comprueba("POST cancelar con CSRF redirige (302)",
                  codigo == 302 and loc.startswith("/catchup"), "%s %s" % (codigo, loc))
        c = espera_estado(
            nav, lambda x: x.get("en_curso") is None
            and (x.get("ultima") or {}).get("estado") == "cancelada")
        comprueba("la descarga queda cancelada",
                  c.get("en_curso") is None
                  and (c.get("ultima") or {}).get("estado") == "cancelada",
                  str(c)[:250])
        ini14 = datetime(ayer.year, ayer.month, ayer.day, 14)
        fin15 = datetime(ayer.year, ayer.month, ayer.day, 15)
        nombre_cancelada = catchup.nombre_fichero("Canal con archivo", ini14, fin15)
        ruta_cancelada = os.path.join(GRABACIONES, nombre_cancelada)
        comprueba("el .ts y el .part de la cancelada no existen",
                  not os.path.exists(ruta_cancelada)
                  and not os.path.exists(ruta_cancelada + ".part"),
                  nombre_cancelada)
        comprueba("la descarga anterior sigue ahí",
                  os.path.isfile(ruta), nombre)
        _, _, html = nav.pide("/catchup")
        comprueba("la página muestra Descarga cancelada",
                  "Descarga cancelada" in html)

        # 7. Error del panel con credenciales
        print("\n--- 7. error del panel (canal roto)")
        cell16 = celda_de(ayer, 16)
        cell17 = celda_de(ayer, 17)
        panel.demora = 0.0
        codigo, _, _ = nav.pide("/catchup/descargar",
                                {"csrf": csrf, "canal_id": "104",
                                 "ini": cell16, "fin": cell17})
        comprueba("se inicia la descarga del canal roto",
                  codigo == 302, str(codigo))
        c = espera_estado(
            nav, lambda x: x.get("en_curso") is None
            and (x.get("ultima") or {}).get("estado") == "fallida")
        ultima = c.get("ultima") or {}
        error = ultima.get("error") or ""
        comprueba("la descarga falla con no HLS y 404",
                  ultima.get("estado") == "fallida"
                  and "no HLS" in error and "404" in error, error)
        comprueba("el error no lleva credenciales",
                  panel.usuario not in error and panel.clave not in error, error)
        _, _, html = nav.pide("/catchup")
        comprueba("la página del resultado muestra el fallo sin credenciales",
                  "La descarga falló" in html and "no HLS" in html
                  and panel.usuario not in html and panel.clave not in html,
                  html[html.find("catchup-resultado"):][:250])
        ini16 = datetime(ayer.year, ayer.month, ayer.day, 16)
        fin17 = datetime(ayer.year, ayer.month, ayer.day, 17)
        nombre_roto = catchup.nombre_fichero("Canal roto", ini16, fin17)
        ruta_roto = os.path.join(GRABACIONES, nombre_roto)
        comprueba("no queda destino ni .part del canal roto",
                  not os.path.exists(ruta_roto)
                  and not os.path.exists(ruta_roto + ".part"),
                  nombre_roto)

        # 8. /estado, sin sesión y sin gestor
        print("\n--- 8. estado, sesión y gestor ausente")
        _, _, cuerpo = nav.pide("/estado", json_=True)
        datos = json.loads(cuerpo)
        comprueba("/estado trae catchup con en_curso y ultima",
                  "catchup" in datos
                  and "en_curso" in datos["catchup"]
                  and "ultima" in datos["catchup"], str(datos.get("catchup"))[:150])
        anonimo = Navegador(base)
        codigo, loc, _ = anonimo.pide("/catchup")
        comprueba("sin sesión /catchup redirige a /entrar",
                  codigo == 302 and loc == "/entrar", "%s %s" % (codigo, loc))

        deps_sin = dict(deps)
        deps_sin.pop("descargas", None)
        servidor_sin, base_sin = arranca(deps_sin)
        nav_sin = Navegador(base_sin)
        nav_sin.pide("/entrar", {"usuario": USUARIO, "clave": CLAVE})
        codigo, _, html = nav_sin.pide("/catchup")
        csrf_sin = saca_csrf(html)
        comprueba("sin gestor, GET /catchup da 200 y estado vacío",
                  codigo == 200 and "<h1>Catch-up</h1>" in html
                  and "data-dl-activa" not in html and bool(csrf_sin),
                  str(codigo))
        codigo, _, cuerpo = nav_sin.pide(
            "/catchup/descargar",
            {"csrf": csrf_sin, "canal_id": "101", "ini": cell10, "fin": cell11},
            json_=True)
        comprueba("sin gestor, descargar da 503",
                  codigo == 503 and "no está disponible" in cuerpo,
                  "%s %s" % (codigo, cuerpo[:120]))

        # 9. botones de destino (criterio 10)
        print("\n--- 9. botones de destino")
        _, _, html = nav.pide(
            "/catchup?canal=101&ini=%s&fin=%s"
            % (urllib.parse.quote(cell10), urllib.parse.quote(cell11)))
        marca_form = html.find('<form method="post" action="/catchup/descargar"')
        form_desc = html[marca_form:html.find("</form>", marca_form)]
        btn_srv = ('<button type="submit" name="destino" value="servidor" '
                   'class="primario">Descargar al servidor</button>')
        btn_nav = ('<button type="submit" name="destino" value="navegador" '
                   'class="primario">Descargar en este equipo</button>')
        comprueba("10a: dos botones primarios, servidor antes que navegador",
                  btn_srv in form_desc and btn_nav in form_desc
                  and form_desc.index(btn_srv) < form_desc.index(btn_nav),
                  form_desc[form_desc.find("catchup-destinos"):][:350])
        comprueba("10b: contenedor catchup-destinos y ayuda nueva",
                  'class="catchup-destinos"' in form_desc
                  and "«Al servidor» lo guarda en Grabaciones" in form_desc
                  and "«En este equipo» lo descarga tu navegador" in form_desc,
                  form_desc[form_desc.find("catchup-destinos"):][:500])
        for ruta_sin in ("/catchup?canal=101",
                         "/catchup?canal=101&ini=%s"
                         % urllib.parse.quote(cell10)):
            _, _, html = nav.pide(ruta_sin)
            comprueba("10c: sin franja no hay boton de destino (%s)" % ruta_sin,
                      'name="destino"' not in html
                      and "Elige inicio y fin" in html,
                      html[:120])

        # 10. destino no válido y por defecto (criterio 9)
        print("\n--- 10. destino de descarga")
        codigo, _, html = nav.pide(
            "/catchup/descargar",
            {"csrf": csrf, "canal_id": "101", "ini": cell10, "fin": cell11,
             "destino": "otro"})
        comprueba("9a: destino no valido da 400 con su mensaje",
                  codigo == 400 and "destino de descarga no válido" in html,
                  "%s %s" % (codigo, html[:150]))
        codigo, _, cuerpo = nav.pide(
            "/catchup/descargar",
            {"csrf": csrf, "canal_id": "101", "ini": cell10, "fin": cell11,
             "destino": "otro"}, json_=True)
        comprueba("9b: destino no valido en JSON da 400",
                  codigo == 400
                  and "destino de descarga no válido"
                  in json.loads(cuerpo).get("error", ""),
                  "%s %s" % (codigo, cuerpo[:150]))
        cell_a8 = celda_de(antier, 8)
        cell_a9 = celda_de(antier, 9)
        panel.reinicia()
        codigo, _, cuerpo = nav.pide(
            "/catchup/descargar",
            {"csrf": csrf, "canal_id": "101", "ini": cell_a8, "fin": cell_a9},
            json_=True)
        datos = json.loads(cuerpo)
        snap = datos.get("descarga") or {}
        comprueba("9c: sin destino va al servidor como siempre",
                  codigo == 200 and snap.get("modo") == "servidor"
                  and snap.get("destino") is not None
                  and snap.get("estado") in ("preparando", "descargando"),
                  "%s %s" % (codigo, cuerpo[:200]))
        espera_estado(
            nav, lambda x: x.get("en_curso") is None
            and (x.get("ultima") or {}).get("nombre") == snap.get("nombre"))
        comprueba("9d: el fichero del destino por defecto se crea",
                  snap.get("nombre") and os.path.isfile(
                      os.path.join(GRABACIONES, snap["nombre"])),
                  snap.get("nombre"))

        # 11. descarga al navegador completa (criterio 3)
        print("\n--- 11. descarga al navegador completa")
        panel.reinicia()
        cell_n10 = celda_de(antier, 10)
        cell_n11 = celda_de(antier, 11)
        antes = set(os.listdir(GRABACIONES))
        codigo, _, cuerpo = nav.pide(
            "/catchup/descargar",
            {"csrf": csrf, "canal_id": "101", "ini": cell_n10,
             "fin": cell_n11, "destino": "navegador"}, raw=True)
        cab = nav.cabeceras
        ini_n = datetime(antier.year, antier.month, antier.day, 10)
        fin_n = datetime(antier.year, antier.month, antier.day, 11)
        nombre_n = catchup.nombre_fichero("Canal con archivo", ini_n, fin_n)
        cd = cab.get("Content-Disposition") or ""
        comprueba("3a: POST navegador da 200 y cuerpo identico a segmentos",
                  codigo == 200 and cuerpo == esperado_hls(),
                  "%s %d bytes" % (codigo, len(cuerpo)))
        comprueba("3b: cabeceras de la descarga",
                  cab.get("Content-Type") == "video/mp2t"
                  and cd.startswith("attachment;")
                  and ('filename="%s"' % nombre_n) in cd
                  and "filename*=UTF-8''" in cd
                  and urllib.parse.quote(nombre_n, safe="") in cd
                  and cab.get("Cache-Control") == "no-store"
                  and cab.get("Connection") == "close"
                  and cab.get("Content-Length") is None
                  and cab.get("Transfer-Encoding") == "chunked",
                  str(cab))
        comprueba("3c: nada nuevo en Grabaciones",
                  set(os.listdir(GRABACIONES)) == antes,
                  set(os.listdir(GRABACIONES)) - antes)
        est = estado(nav)
        ult_n = est.get("ultima") or {}
        comprueba("3d: ultima.modo es navegador y terminada",
                  est.get("en_curso") is None
                  and ult_n.get("modo") == "navegador"
                  and ult_n.get("estado") == "terminada"
                  and ult_n.get("nombre") == nombre_n
                  and ult_n.get("destino") is None,
                  est)
        crudo = peticion_navegador_cruda(
            base, nav.cookie_header(),
            {"csrf": csrf, "canal_id": "101", "ini": cell_n10,
             "fin": cell_n11, "destino": "navegador"}, version="HTTP/1.0")
        with crudo, crudo.makefile("rb") as f:
            cabecera, _, resto = f.read().partition(b"\r\n\r\n")
        comprueba("3f: a un cliente HTTP/1.0 le llega el cuerpo en bruto",
                  b"Transfer-Encoding" not in cabecera
                  and resto == esperado_hls(), cabecera)
        _, _, html = nav.pide("/catchup")
        comprueba("3e: resultado en navegador sin enlaces a Grabaciones",
                  "Descarga enviada a tu navegador" in html
                  and nombre_n in html
                  and "/grabaciones/descargar?f=" not in html,
                  html[html.find("catchup-resultado"):][:250])

        # 12. fallo del panel antes del primer byte (criterio 5)
        print("\n--- 12. fallo del panel antes del primer byte")
        panel.reinicia()
        cell_f12 = celda_de(antier, 12)
        cell_f13 = celda_de(antier, 13)
        codigo, _, html = nav.pide(
            "/catchup/descargar",
            {"csrf": csrf, "canal_id": "104", "ini": cell_f12,
             "fin": cell_f13, "destino": "navegador"})
        cab = nav.cabeceras
        comprueba("5a: fallo del panel da 502 HTML sin Content-Disposition",
                  codigo == 502
                  and cab.get("Content-Disposition") is None
                  and "<h1>Catch-up</h1>" in html,
                  "%s %s" % (codigo, cab.get("Content-Disposition")))
        comprueba("5b: La descarga fallo una sola vez y sin credenciales",
                  html.count("La descarga falló") == 1
                  and panel.usuario not in html
                  and panel.clave not in html,
                  "veces=%d" % html.count("La descarga falló"))
        comprueba("5c: conserva canal y franja",
                  'name="canal_id" value="104"' in html
                  and ('name="ini" value="%s"' % cell_f12) in html
                  and ('name="fin" value="%s"' % cell_f13) in html,
                  html[:120])
        codigo, _, cuerpo = nav.pide(
            "/catchup/descargar",
            {"csrf": csrf, "canal_id": "104", "ini": cell_f12,
             "fin": cell_f13, "destino": "navegador"}, json_=True)
        datos = json.loads(cuerpo)
        comprueba("5d: en JSON el fallo previo da 502 y error",
                  codigo == 502 and "error" in datos
                  and panel.usuario not in cuerpo and panel.clave not in cuerpo,
                  "%s %s" % (codigo, cuerpo[:150]))

        # 13. fallo a mitad de la entrega (criterio 6)
        print("\n--- 13. fallo a mitad de la entrega")
        panel.reinicia()
        panel.n_segmentos = 8
        panel.fallo_segmento = 2
        panel.demora_fallo = 0.5
        cell_m14 = celda_de(antier, 14)
        cell_m15 = celda_de(antier, 15)
        host, puerto = host_puerto(base)
        conn = http.client.HTTPConnection(host, puerto, timeout=10)
        cuerpo_post = urllib.parse.urlencode({
            "csrf": csrf, "canal_id": "101", "ini": cell_m14,
            "fin": cell_m15, "destino": "navegador"})
        conn.request("POST", "/catchup/descargar", cuerpo_post, {
            "Cookie": nav.cookie_header(),
            "Content-Type": "application/x-www-form-urlencoded",
        })
        resp = conn.getresponse()
        estado_resp = resp.status
        try:
            resp.read()
            incompleta = False
        except http.client.IncompleteRead:
            incompleta = True
        resp.close()
        conn.close()
        comprueba("6a: cliente HTTP/1.1 recibe IncompleteRead",
                  estado_resp == 200 and incompleta,
                  "status=%s incompleta=%s" % (estado_resp, incompleta))
        c_idle = espera_estado(
            nav, lambda x: x.get("en_curso") is None, timeout=5)
        comprueba("6b: el hueco queda libre tras el fallo a mitad",
                  c_idle.get("en_curso") is None, str(c_idle)[:150])
        panel.reinicia()

        # 14. el cliente cierra a medias (criterio 7)
        print("\n--- 14. cliente cierra a medias")
        panel.reinicia()
        panel.n_segmentos = 80
        panel.tamano_segmento = 262144
        cell_c16 = celda_de(antier, 16)
        cell_c17 = celda_de(antier, 17)
        sock = peticion_navegador_cruda(
            base, nav.cookie_header(),
            {"csrf": csrf, "canal_id": "101", "ini": cell_c16,
             "fin": cell_c17, "destino": "navegador"})
        try:
            c_cer = espera_estado(
                nav,
                lambda x: (x.get("en_curso") or {}).get("modo") == "navegador"
                and (x.get("en_curso") or {}).get("entregando") is True,
                timeout=5)
            comprueba("7a: la entrega arranca antes de cerrar",
                      (c_cer.get("en_curso") or {}).get("entregando") is True,
                      str(c_cer)[:180])
        finally:
            sock.close()
        c_cer = espera_estado(
            nav, lambda x: x.get("en_curso") is None, timeout=8)
        ult_cer = c_cer.get("ultima") or {}
        comprueba("7b: cerrar a medias acaba cancelada",
                  ult_cer.get("estado") == "cancelada"
                  and ult_cer.get("error") is None,
                  str(ult_cer)[:200])
        comprueba("7c: el hueco queda libre",
                  c_cer.get("en_curso") is None, str(c_cer)[:150])
        panel.reinicia()

        # 15. cliente que no lee y se cancela desde la web (criterio 8)
        print("\n--- 15. cliente que no lee y cancelar desde la web")
        panel.reinicia()
        panel.n_segmentos = 120
        panel.tamano_segmento = 262144
        cell_l18 = celda_de(antier, 18)
        cell_l19 = celda_de(antier, 19)
        sock = peticion_navegador_cruda(
            base, nav.cookie_header(),
            {"csrf": csrf, "canal_id": "101", "ini": cell_l18,
             "fin": cell_l19, "destino": "navegador"})
        try:
            c_le = espera_estado(
                nav,
                lambda x: (x.get("en_curso") or {}).get("entregando") is True,
                timeout=5)
            comprueba("8a: la salida arranca con cliente que no lee",
                      (c_le.get("en_curso") or {}).get("entregando") is True,
                      str(c_le)[:180])
            time.sleep(0.5)
            c_le = espera_estado(
                nav, lambda x: x.get("en_curso") is not None, timeout=1)
            comprueba("8b: sigue activa con salida mayor que los buffers",
                      c_le.get("en_curso") is not None, str(c_le)[:150])
            t_cancel = time.monotonic()
            codigo, _, cuerpo = nav.pide(
                "/catchup/cancelar", {"csrf": csrf}, json_=True)
            datos_cancelar = json.loads(cuerpo)
            comprueba("8c: cancelar desde la web contesta ok",
                      codigo == 200
                      and datos_cancelar.get("cancelada") is True,
                      "%s %s" % (codigo, cuerpo[:150]))
            c_le = espera_estado(
                nav,
                lambda x: x.get("en_curso") is None
                and (x.get("ultima") or {}).get("estado") == "cancelada",
                timeout=4.5)
            dt_cancel = time.monotonic() - t_cancel
            ult_le = c_le.get("ultima") or {}
            comprueba("8d: acaba cancelada en menos de 5 s",
                      c_le.get("en_curso") is None
                      and ult_le.get("estado") == "cancelada"
                      and dt_cancel < 5.0,
                      "%.2f s %s" % (dt_cancel, str(ult_le)[:150]))
            comprueba("8e: el hueco queda libre",
                      c_le.get("en_curso") is None, str(c_le)[:150])
        finally:
            sock.close()
            panel.reinicia()

        # 16. otra descarga durante la entrega da 409 (criterio 4)
        print("\n--- 16. otra descarga durante la entrega")
        panel.reinicia()
        panel.n_segmentos = 80
        panel.tamano_segmento = 262144
        cell_d20 = celda_de(antier, 20)
        cell_d21 = celda_de(antier, 21)
        sock = peticion_navegador_cruda(
            base, nav.cookie_header(),
            {"csrf": csrf, "canal_id": "101", "ini": cell_d20,
             "fin": cell_d21, "destino": "navegador"})
        try:
            c_en = espera_estado(
                nav,
                lambda x: (x.get("en_curso") or {}).get("modo") == "navegador"
                and (x.get("en_curso") or {}).get("entregando") is True,
                timeout=5)
            comprueba("4a: entrega al navegador activa",
                      (c_en.get("en_curso") or {}).get("entregando") is True,
                      str(c_en)[:180])
            _, _, html = nav.pide(
                "/catchup?canal=101&ini=%s&fin=%s"
                % (urllib.parse.quote(cell_d20),
                   urllib.parse.quote(cell_d21)))
            comprueba("4b: tarjeta activa en modo navegador y boton unico",
                      "Descargando en tu navegador" in html
                      and 'name="destino"' not in html
                      and "Descarga en curso" in html,
                      html[html.find("catchup-descarga"):][:200])
            cell_s22 = celda_de(antier, 22)
            cell_s23 = celda_de(antier, 23)
            codigo, _, cuerpo = nav.pide(
                "/catchup/descargar",
                {"csrf": csrf, "canal_id": "101", "ini": cell_s22,
                 "fin": cell_s23, "destino": "servidor"}, json_=True)
            comprueba("4c: otra descarga al servidor da 409",
                      codigo == 409 and "error" in json.loads(cuerpo),
                      "%s %s" % (codigo, cuerpo[:150]))
            codigo, _, cuerpo = nav.pide(
                "/catchup/descargar",
                {"csrf": csrf, "canal_id": "101", "ini": cell_s22,
                 "fin": cell_s23, "destino": "navegador"}, json_=True)
            comprueba("4d: otra descarga al navegador da 409",
                      codigo == 409 and "error" in json.loads(cuerpo),
                      "%s %s" % (codigo, cuerpo[:150]))
            codigo, _, cuerpo = nav.pide(
                "/catchup/cancelar", {"csrf": csrf}, json_=True)
            comprueba("4e: cancelada la entrega, el hueco se libera",
                      codigo == 200
                      and json.loads(cuerpo).get("cancelada") is True,
                      "%s %s" % (codigo, cuerpo[:150]))
            c_fin = espera_estado(
                nav, lambda x: x.get("en_curso") is None, timeout=5)
            comprueba("4f: hueco libre despues de cancelar",
                      c_fin.get("en_curso") is None, str(c_fin)[:150])
        finally:
            sock.close()
            panel.reinicia()
    finally:
        if servidor:
            servidor.parar()
        if servidor_sin:
            servidor_sin.parar()
        panel.parar()

    if mal:
        print("\n   MAL: %d comprobaciones" % len(mal))
        return False
    print("\n   BIEN: catchup-web")
    return True


if __name__ == "__main__":
    sys.exit(0 if corre() else 1)
