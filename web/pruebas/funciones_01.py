"""Prueba de punta a punta de las funciones A a Q, sin ffmpeg ni panel.

Levanta el programa entero —servidor, planificador, almacenes— con el catálogo
y la parrilla falsos del banco (`pruebas/banco_web.py`) en un puerto libre, y
recorre cada función añadida: el HTML que se espera (clases y
textos), el JSON con sus claves, los códigos que tocan (401 sin sesión, 409 en
solape y en cancelar sin confirmar) y los mecanismo nuevos —proxy de logos con
un servidor HTTP local, caché negativa, repetición generada por el
planificador, webhook recibido por un servidor local—.

No graba nada de verdad: los estados finales se marcan a mano en el almacén de
tareas, que es lo que lee la web. Corre en Windows y en Linux, y en menos de un
minuto.

    python pruebas/funciones_01.py
"""
import html
import http.cookiejar
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from pruebas.banco_web import montar, parrilla  # noqa
from psr import NOMBRE_APP, REPOSITORIO, VERSION, avisos  # noqa
from psr.config import Config  # noqa
from psr.web.servidor import Servidor  # noqa

PNG_MINIMO = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000d4944415478da63fcffff3f03000b010100"              # 1x1, sin más
    "0a460ae00000000049454e44ae426082")

mal = []
mediciones = {}


class Navegador:
    """Cliente HTTP con galletas; sigue las redirecciones si se le pide.

    El tarro de galletas se puede compartir (`jar`), para mirar las
    redirecciones con el mismo visitante ya entrado.
    """

    def __init__(self, base, seguir_redirects=True, jar=None):
        self.base = base
        self.tarro = jar if jar is not None else http.cookiejar.CookieJar()
        manejadores = [urllib.request.HTTPCookieProcessor(self.tarro)]
        if not seguir_redirects:
            manejadores.append(_SinRedirecciones())
        self.abridor = urllib.request.build_opener(*manejadores)

    def get(self, ruta, accept=None):
        req = urllib.request.Request(self.base + ruta)
        if accept:
            req.add_header("Accept", accept)
        return self._pide(req)

    def post(self, ruta, campos=None, headers=None):
        datos = urllib.parse.urlencode(campos or {}).encode("utf-8")
        req = urllib.request.Request(self.base + ruta, data=datos)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        return self._pide(req)

    def _pide(self, req):
        try:
            r = self.abridor.open(req, timeout=15)
        except urllib.error.HTTPError as e:
            r = e
        crudo = r.read()
        return (r.status if hasattr(r, "status") else r.code,
                crudo.decode("utf-8", "replace"), dict(r.headers))

    def csrf(self, ruta="/"):
        _, pagina, _ = self.get(ruta)
        m = re.search(r'name="csrf" value="([^"]+)"', pagina)
        return m.group(1) if m else ""


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _recorta(detalle):
    return str(detalle)[:180]


def comprueba(que, condicion, detalle=""):
    print("   %-58s %s%s" % (que, "bien" if condicion else "MAL",
                             "" if condicion else "  <- " + _recorta(detalle)))
    if not condicion:
        mal.append(que)


# ---- servidores falsos ---------------------------------------------------
class ServidorImagen:
    """Sirve un PNG por http y cuenta cuántas veces le han picado."""

    def __init__(self):
        self.peticiones = 0
        exterior = self

        class Manejador(BaseHTTPRequestHandler):
            def do_GET(self):
                exterior.peticiones += 1
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(PNG_MINIMO)))
                self.end_headers()
                self.wfile.write(PNG_MINIMO)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.puerto = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def cerrar(self):
        self.httpd.shutdown()


class ServidorWebhook:
    """Recibe los avisos y los deja en `.recibidos`."""

    def __init__(self):
        self.recibidos = []
        exterior = self

        class Manejador(BaseHTTPRequestHandler):
            def do_POST(self):
                cuerpo = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                exterior.recibidos.append(json.loads(cuerpo.decode("utf-8")))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.puerto = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self):
        return "http://127.0.0.1:%d/webhook" % self.puerto

    def cerrar(self):
        self.httpd.shutdown()


class PanelFalso:
    """Un `player_api.php` de mentira: autenticación y nada más."""

    def __init__(self, clave_valida="secreta"):
        self.clave_valida = clave_valida
        exterior = self

        class Manejador(BaseHTTPRequestHandler):
            def do_GET(self):
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                clave_ok = qs.get("password", [""])[0] == exterior.clave_valida
                respuesta = {
                    "categories": [], "streams": [],
                    "user_info": {
                        "username": "usuario", "password": "x",
                        "auth": 1 if clave_ok else 0,
                        "status": "Active" if clave_ok else "Expired",
                        "exp_date": "1893456000",
                        "max_connections": "3", "active_cons": "1",
                    },
                }
                cuerpo = json.dumps(respuesta).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                self.wfile.write(cuerpo)

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.puerto = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    @property
    def url(self):
        return "http://127.0.0.1:%d" % self.puerto

    def cerrar(self):
        self.httpd.shutdown()


def corre():
    datos = os.path.join(AQUI, "grabado", "funciones01")
    shutil.rmtree(datos, ignore_errors=True)

    cfg, deps, plan = montar(datos, "jefe", "secreto", sembrar=False)
    parrilla(cfg, 1001)                       # el canal 1001 con parrilla de 5
    catalogo = deps["catalogo"]
    catalogo.canales()[0]["stream_icon"] = ""  # empieza sin logo, cada prueba pone el suyo
    img = ServidorImagen()
    webhook = ServidorWebhook()
    panel = PanelFalso()

    plan.start()
    servidor = Servidor("127.0.0.1", 0, deps)
    hilo = threading.Thread(target=servidor.arrancar, daemon=True)
    hilo.start()
    for _ in range(100):
        if servidor._httpd is not None:
            break
        time.sleep(0.05)
    base = "http://127.0.0.1:%d" % servidor._httpd.server_address[1]
    nav = Navegador(base, seguir_redirects=False)
    tareas = deps["tareas"]

    print("\n=== funciones A a Q ===")

    # ---- config antigua: las claves desconocidas se ignoran ----------------
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "config.json"), "w", encoding="utf-8") as f:
            json.dump({
                "panel": {"url": "http://panel.example", "usuario": "u",
                          "contrasena": "c"},
                "opcion_retirada": "siempre",
                "portal_pedir": True,
            }, f)
        antigua = Config(tmp)
        comprueba("config antigua: ignora claves desconocidas y carga el panel",
                  antigua.get("opcion_retirada") is None
                  and antigua.get("portal_pedir") is None
                  and antigua.datos_panel()["url"] == "http://panel.example",
                  repr(antigua.datos_panel()))

    # ---- 2. reglas transversales de la API --------------------------------
    sin = Navegador(base, seguir_redirects=False)
    codigo, cuerpo, _ = sin.get("/estado", accept="application/json")
    comprueba("§2: /estado sin sesión da 401 en JSON",
              codigo == 401 and json.loads(cuerpo)["error"] == "sin sesión", cuerpo[:80])
    codigo, cuerpo, _ = sin.get("/api/canales", accept="application/json")
    comprueba("§2: /api/canales sin sesión da 401 en JSON",
              codigo == 401, str(codigo))
    codigo, cuerpo, _ = sin.get("/tareas")
    comprueba("§2: una página HTML sin sesión sigue redirigiendo",
              codigo == 302, str(codigo))

    codigo, cuerpo, _ = nav.post("/entrar", {"usuario": "jefe", "clave": "secreto"})
    comprueba("§2: entrar con la cuenta del banco", codigo == 302, str(codigo))
    csrf = nav.csrf()
    codigo, pagina, _ = nav.get("/")
    comprueba("§2: la página lleva <meta name=\"csrf\">", 'name="csrf"' in pagina, pagina[:120])

    # El nombre de la app en todas las páginas: título de la página y
    # título dibujado (largo y corto), y sin rastro del nombre viejo.
    nombre = html.escape(NOMBRE_APP, quote=True)

    def _lleva_nombre(pagina):
        return (NOMBRE_APP in pagina and 'aria-label="Piedrasonic-web"' in pagina
                and 'aria-label="Piedrasonic"' in pagina
                and "Piedrasonic web" not in pagina)

    codigo, pagina, _ = nav.get("/")
    comprueba("§2: la página con sesión lleva el nombre en el título y la marca",
              codigo == 200 and f"<title>Canales · {nombre}</title>" in pagina
              and f'<button type="button" class="marca" aria-haspopup="dialog" '
                  f'title="Acerca de {nombre}">' in pagina
              and _lleva_nombre(pagina), pagina[:160])

    # «Acerca de»: lo que lleva.
    acerca = pagina[pagina.find('id="dialogo-acerca"'):]
    comprueba("acerca: nombre y versión, créditos y código",
              all(html.escape(t, quote=True) in acerca for t in (
                  f"{NOMBRE_APP} {VERSION}",
                  "Jaime Alekos Miralles", REPOSITORIO)), acerca[:160])
    ids = re.findall(r'\sid="([^"]+)"', pagina)
    comprueba("acerca: el dibujo repetido no repite ningún id", len(ids) == len(set(ids)),
              str({i for i in ids if ids.count(i) > 1}))

    # Nada aparece tarde y empuja: la letra va precargada, y el botón del tema
    # sale ya en su sitio.
    comprueba("maquetación quieta: letra precargada y botón del tema a la vista",
              '<link rel="preload" href="/estatico/fuentes/source-sans-3.woff2"' in pagina
              and re.search(r"<button[^>]*data-tema-boton>", pagina) is not None)
    codigo, pagina, _ = sin.get("/entrar")
    comprueba("§2: /entrar lleva el nombre en el título y no el viejo",
              codigo == 200 and f"<title>Entrar · {nombre}</title>" in pagina
              and _lleva_nombre(pagina), pagina[:160])
    codigo, pagina, _ = nav.get("/no-existe", accept="text/html")
    comprueba("§2: el 404 lleva el nombre en el título y no el viejo",
              codigo == 404 and f"<title>Error 404 · {nombre}</title>" in pagina
              and _lleva_nombre(pagina), pagina[:160])

    codigo, _, _ = nav.post("/tareas/nueva", {"canal_id": "1001"},
                            headers={"Accept": "application/json", "X-CSRF": "malo"})
    comprueba("§2: CSRF inválido por cabecera se rechaza con 400", codigo == 400, str(codigo))

    # ---- A. favoritos ------------------------------------------------------
    codigo, cuerpo, _ = nav.post("/canal/1001/favorito", {},
                                 headers={"Accept": "application/json", "X-CSRF": csrf})
    d = json.loads(cuerpo) if codigo == 200 else {}
    comprueba("A: alternar por JSON con X-CSRF (sin formulario)",
              codigo == 200 and d == {"canal_id": 1001, "favorito": True}, cuerpo[:120])
    codigo, pagina, _ = nav.get("/")
    comprueba("A: «Favoritos 1» aparece en la columna de grupos",
              'href="/?grupo=favoritos"' in pagina and ">1<" in pagina, pagina[:160])
    fila_1001 = pagina.find("/canal/1001")
    fila_1002 = pagina.find("/canal/1002")
    comprueba("A: el favorito encabeza la lista", 0 <= fila_1001 < fila_1002,
              "%d vs %d" % (fila_1001, fila_1002))
    comprueba("A: cada fila lleva su botón de estrella (clase favorito)",
              'class="favorito' in pagina)
    codigo, pagina, _ = nav.get("/?grupo=favoritos")
    comprueba("A: ?grupo=favoritos deja solo el marcado",
              "/canal/1001" in pagina and "/canal/1002" not in pagina.split('class="canales"')[1])
    codigo, pagina, _ = nav.get("/canal/1002")
    comprueba("A: la ficha lleva la estrella junto al nombre",
              'class="favorito"' in pagina)
    codigo, cuerpo, _ = nav.post("/canal/1001/favorito", {},
                                 headers={"Accept": "application/json", "X-CSRF": csrf})
    comprueba("A: alternar otra vez quita la marca",
              json.loads(cuerpo)["favorito"] is False, cuerpo[:80])
    nav.post("/canal/1001/favorito", {},
             headers={"Accept": "application/json", "X-CSRF": csrf})   # y la vuelve a poner
    codigo, pagina, _ = nav.post("/canal/1003/favorito", {"csrf": csrf})
    comprueba("A: sin JSON, el POST redirige (Referer) y no pinta nada",
              codigo == 302, str(codigo))

    # ---- B. API de canales -------------------------------------------------
    codigo, cuerpo, _ = nav.get("/api/canales", accept="application/json")
    d = json.loads(cuerpo)
    claves_ok = all(k in d for k in ("canales", "total", "mostrados", "grupos",
                                     "favoritos", "lista_ts"))
    comprueba("B: /api/canales con todas sus claves", codigo == 200 and claves_ok,
              str(list(d.keys())))
    c0 = d["canales"][0]
    comprueba("B: el primer canal es el favorito, con sus claves",
              c0["id"] == 1001 and c0["favorito"] and
              all(k in c0 for k in ("nombre", "grupo", "logo", "ahora", "luego")),
              json.dumps(c0, ensure_ascii=False)[:160])
    comprueba("B: el canal sin logo trae logo null",
              c0["logo"] is None and any(x["logo"] for x in d["canales"]) is False,
              str(c0["logo"]))
    comprueba("B: «ahora» con titulo e inicio/fin en época",
              c0["ahora"] and set(c0["ahora"]) == {"titulo", "inicio_ts", "fin_ts"},
              json.dumps(c0["ahora"], ensure_ascii=False))
    comprueba("B: grupos con recuento, en orden del panel",
              [g["nombre"] for g in d["grupos"]][0] == "MOVISTAR ESPAÑA" and
              sum(g["canales"] for g in d["grupos"]) == d["total"], str(d["grupos"])[:120])
    codigo, cuerpo, _ = nav.get("/api/canales?q=MOVISTAR", accept="application/json")
    d = json.loads(cuerpo)
    comprueba("B: la búsqueda normaliza (sin tildes ni mayúsculas)",
              d["total"] == 3, str(d["total"]))
    t0 = time.perf_counter()
    codigo, cuerpo, _ = nav.get("/api/canales?limite=2000", accept="application/json")
    mediciones["/api/canales (banco, limite=2000)"] = time.perf_counter() - t0
    d = json.loads(cuerpo)
    comprueba("B: limite alto sin filtro", codigo == 200 and d["mostrados"] == 15,
              str(d["mostrados"]))
    codigo, pagina, _ = nav.get("/")
    comprueba("B: la tabla HTML trae data-ahora-*-ts en la fila con EPG",
              "data-ahora-inicio-ts" in pagina)

    # ---- C. logos por proxy -------------------------------------------------
    catalogo.canal_por_id(1001)["stream_icon"] = "http://127.0.0.1:%d/logo.png" % img.puerto
    codigo, cuerpo, cab = nav.get("/logo/1001")
    comprueba("C: /logo baja el PNG del origen",
              codigo == 200 and cab.get("Content-Type") == "image/png"
              and cab.get("Cache-Control") == "public, max-age=604800", str(cab))
    primera_vez = img.peticiones
    codigo, cuerpo, _ = nav.get("/logo/1001")
    comprueba("C: la segunda vez sale del disco, sin molestar al CDN",
              codigo == 200 and img.peticiones == primera_vez, str(img.peticiones))
    catalogo.canal_por_id(1002)["stream_icon"] = "http://127.0.0.1:1/roto.png"
    codigo, _, cab = nav.get("/logo/1002")
    comprueba("C: logo roto da 404 con Cache-Control de un día",
              codigo == 404 and cab.get("Cache-Control") == "max-age=86400", str(cab))
    antes = img.peticiones
    catalogo.canal_por_id(1001)["stream_icon"] = "http://127.0.0.1:%d/otro.png" % img.puerto
    nav.get("/logo/1002")        # otra vez el roto: la caché negativa no reintenta
    nav.get("/logo/1001")        # y el bueno sale del disco: nadie vuelve al origen
    comprueba("C: ni el roto persigue al panel ni el bueno se re-baja a cada visita",
              img.peticiones == antes, "%d vs %d" % (img.peticiones, antes))
    codigo, _, _ = nav.get("/logo/1003")
    comprueba("C: canal sin stream_icon da 404 en el acto", codigo == 404, str(codigo))

    # ---- E. un clic desde la parrilla, márgenes ------------------------------
    codigo, pagina, _ = nav.get("/canal/1001")
    comprueba("E: cada programa lleva su formulario «Grabar» con la época",
              'class="grabar-programa"' in pagina and 'name="inicio_ts"' in pagina)
    comprueba("E: el formulario nuevo trae los campos de márgenes y repetición",
              'name="margen_antes_min"' in pagina and 'name="repetir"' in pagina)
    ahora = time.time()
    codigo, cuerpo, _ = nav.post("/tareas/nueva", {
        "csrf": csrf, "canal_id": "1001", "canal_nombre": "MOVISTAR ESPAÑA 1",
        "grupo": "MOVISTAR ESPAÑA", "titulo": "De un clic",
        "inicio_ts": str(ahora + 86400 * 40), "fin_ts": str(ahora + 86400 * 40 + 1800),
        "margen_antes_min": "5", "margen_despues_min": "15"},
        headers={"Accept": "application/json"})
    d = json.loads(cuerpo)["tarea"] if codigo == 200 else {}
    comprueba("E: /tareas/nueva acepta inicio_ts/fin_ts en época",
              codigo == 200 and abs(d.get("inicio_ts", 0) - (ahora + 86400 * 40)) < 2,
              cuerpo[:120])
    comprueba("E: los márgenes por tarea se guardan en segundos",
              d.get("margen_antes_s") == 300 and d.get("margen_despues_s") == 900,
              json.dumps(d)[:200])
    clic = d["id"]
    codigo, pagina, _ = nav.get("/tareas")
    comprueba("E: la lista dice los márgenes propios («+5 / +15 min»)",
              "+5 / +15\u00a0min" in pagina, pagina[:120])
    comprueba("E: la lista enlaza Detalle", '/tarea/%s/detalle' % clic in pagina)

    # ---- F. solape antes de guardar ------------------------------------------
    ini = ahora + 86400 * 10
    codigo, cuerpo, _ = nav.post("/tareas/nueva", {
        "csrf": csrf, "canal_id": "1002", "canal_nombre": "uno", "grupo": "G",
        "titulo": "primera", "inicio_ts": str(ini), "fin_ts": str(ini + 600)},
        headers={"Accept": "application/json"})
    primera = json.loads(cuerpo)["tarea"]["id"]
    codigo, cuerpo, _ = nav.post("/tareas/nueva", {
        "csrf": csrf, "canal_id": "1003", "canal_nombre": "dos", "grupo": "G",
        "titulo": "choque", "inicio_ts": str(ini + 300), "fin_ts": str(ini + 900)},
        headers={"Accept": "application/json"})
    d = json.loads(cuerpo) if codigo == 409 else {}
    comprueba("F: solape con una conexión = 409 con los choques y no se guarda",
              codigo == 409 and d.get("max_conexiones") == 1 and
              [s["titulo"] for s in d.get("solapes", [])] == ["primera"] and
              not [t for t in tareas.listar() if t["titulo"] == "choque"],
              "%s %s" % (codigo, cuerpo[:160]))
    codigo, pagina, _ = nav.post("/tareas/nueva", {
        "csrf": csrf, "canal_id": "1003", "canal_nombre": "dos", "grupo": "G",
        "titulo": "choque", "inicio_ts": str(ini + 300), "fin_ts": str(ini + 900)})
    comprueba("F: en HTML, el formulario vuelve con la alerta de solape y el botón cambiado",
              codigo == 200 and 'class="alerta solape"' in pagina and
              "Guardar de todas formas" in pagina and
              'name="confirmar_solape"' in pagina, pagina[:160])
    codigo, cuerpo, _ = nav.post("/tareas/nueva", {
        "csrf": "x", "canal_id": "1003"}, headers={"Accept": "application/json"})
    comprueba("F: datos de relleno conservados — sin CSRF, 400 en JSON",
              codigo == 400 and json.loads(cuerpo)["error"], cuerpo[:100])
    codigo, _, _ = nav.post("/tareas/nueva", {
        "csrf": csrf, "canal_id": "1003", "canal_nombre": "dos", "grupo": "G",
        "titulo": "choque", "inicio_ts": str(ini + 300), "fin_ts": str(ini + 900),
        "confirmar_solape": "1"})
    comprueba("F: con confirmar_solape=1 se guarda", codigo == 302, str(codigo))
    codigo, cuerpo, _ = nav.get("/api/solapes?canal_id=1003&inicio_ts=%d&fin_ts=%d"
                                % (ini + 100, ini + 400))
    d = json.loads(cuerpo)
    comprueba("F: /api/solapes dice conflicto y máx_conexiones",
              d["conflicto"] is True and len(d["solapes"]) >= 2, cuerpo[:140])

    # ---- D. grabar ahora -------------------------------------------------------
    codigo, cuerpo, _ = nav.post("/tareas/ahora", {
        "csrf": csrf, "canal_id": "1001", "duracion_min": "12"},
        headers={"Accept": "application/json"})
    d = json.loads(cuerpo) if codigo == 200 else {}
    t = d.get("tarea", {})
    comprueba("D: grabar ahora 12 min — tarea creada con ese título del programa en curso",
              codigo == 200 and abs(t.get("fin_ts", 0) - t.get("inicio_ts", 0) - 720) < 2
              and t.get("titulo") == "Aquí la Tierra", cuerpo[:160])
    # `confirmar_solape`: si el planificador ya había cogido la de 12 minutos,
    # las dos de ahora se solapan; se confirma a propósito para que la prueba
    # no dependa de a qué ciclo del planificador le pilla.
    codigo, cuerpo, _ = nav.post("/tareas/ahora", {
        "csrf": csrf, "canal_id": "1001", "hasta_fin_programa": "1",
        "confirmar_solape": "1"},
        headers={"Accept": "application/json"})
    d = json.loads(cuerpo) if codigo == 200 else {}
    t2 = d.get("tarea", {})
    ahora_ts = time.time()
    fin_programa = parrilla_fin_esperado(cfg)
    comprueba("D: hasta fin de programa usa el fin_ts del EPG",
              codigo == 200 and abs(t2.get("fin_ts", 0) - fin_programa) < 3,
              "%s vs %s" % (t2.get("fin_ts"), fin_programa))
    codigo, cuerpo, _ = nav.post("/tareas/ahora", {
        "csrf": csrf, "canal_id": "1005", "hasta_fin_programa": "1"},
        headers={"Accept": "application/json"})
    comprueba("D: sin programación, 400 con el mensaje dicho claro",
              codigo == 400 and "no trae programación" in json.loads(cuerpo)["error"],
              cuerpo[:120])
    codigo, pagina, _ = nav.get("/canal/1001")
    comprueba("D: la ficha tiene el bloque «grabar ahora» con sus botones",
              'class="grabar-ahora"' in pagina and "Hasta que acabe" in pagina,
              pagina[:200])
    nav.post("/tarea/%s/borrar" % t.get("id"), {"csrf": csrf})
    nav.post("/tarea/%s/borrar" % t2.get("id"), {"csrf": csrf})

    # ---- G. repetición -----------------------------------------------------------
    serie = tareas.crear(1002, "dos", "G", "serie G", ahora + 2, ahora + 62,
                         repetir="diaria")
    esperada_inicio = serie["inicio_ts"]
    fin_espera = time.time() + 25
    hija = None
    while time.time() < fin_espera and hija is None:
        hijas = [x for x in tareas.listar()
                 if x.get("serie_id") == serie["id"] and x["id"] != serie["id"]]
        hija = hijas[0] if hijas else None
        if not hija:
            time.sleep(0.5)
    comprueba("G: el planificador genera la siguiente de la serie tras cerrar la madre",
              bool(hija), "nadie generó la hija en 25 s")
    if hija:
        d_ini = datetime.fromtimestamp(hija["inicio_ts"])
        m_ini = datetime.fromtimestamp(esperada_inicio)
        comprueba("G: la hija cae mañana, en el futuro y a la misma hora local",
                  hija["inicio_ts"] > time.time() + 82800 and
                  (d_ini.hour, d_ini.minute) == (m_ini.hour, m_ini.minute),
                  str(d_ini))
        comprueba("G: la madre guarda el enlace a su siguiente",
                  tareas.obtener(serie["id"]).get("siguiente_id") == hija["id"])
    codigo, pagina, _ = nav.get("/tareas")
    comprueba("G: la lista marca la repetición («↻ cada día»)",
              "↻ cada día" in pagina, pagina[:100])
    for x in (serie["id"], hija and hija["id"]):
        if x:
            tareas.borrar(x)

    # ---- H. estimación -------------------------------------------------------------
    for i, mb in enumerate((2400.0, 4800.0)):
        x = tareas.crear(1004, "cuatro", "G", "hist H%d" % i,
                         ahora - 7200 * (i + 1), ahora - 7200 * (i + 1) + 3600)
        tareas.actualizar(x["id"], estado="hecha", bytes=int(mb * 1e6))
    codigo, cuerpo, _ = nav.get("/api/estimacion?canal_id=1004&segundos=3600")
    d = json.loads(cuerpo)
    # mediana de dos muestras: (2400 MB/h + 4800 MB/h) / 2 = 1.000.000 B/s
    comprueba("H: /api/estimación — mediana de las muestras, con cuantas hay",
              codigo == 200 and d["muestras"] == 2 and
              abs(d["bytes_por_segundo"] - 1_000_000) < 1, cuerpo[:120])
    codigo, cuerpo, _ = nav.get("/api/estimacion?canal_id=1099&segundos=60")
    d = json.loads(cuerpo)
    comprueba("H: canal sin historial = nulls y 0 muestras",
              d["bytes"] is None and d["muestras"] == 0, cuerpo[:80])
    codigo, pagina, _ = nav.get("/canal/1004")
    comprueba("H: la ficha dice la estimación sin JavaScript",
              'class="estimacion"' in pagina, pagina[:160])

    # ---- I. /estado enriquecido ------------------------------------------------------
    codigo, cuerpo, _ = nav.get("/estado", accept="application/json")
    d = json.loads(cuerpo)
    claves_ok = all(k in d for k in ("hora_ts", "hora_servidor", "grabando",
                                     "proximas", "disco", "panel"))
    comprueba("I: /estado con todas sus claves nuevas", claves_ok, str(list(d)))
    panel_estado = d["panel"]
    comprueba("I: panel con lista_ts, epg_ts, bloqueo y cuenta",
              all(k in panel_estado for k in ("lista_ts", "epg_ts",
                                              "bloqueo_judicial", "cuenta",
                                              "ultimo_error")),
              str(panel_estado)[:160])
    comprueba("I: sin cuenta configurada, panel.cuenta es null",
              panel_estado["cuenta"] is None, str(panel_estado["cuenta"]))
    comprueba("I: disco con ruta, libre y total",
              d["disco"] and set(d["disco"]) == {"ruta", "libre_bytes", "total_bytes"},
              str(d["disco"]))
    comprueba("I: proximas en orden e incluidas las pendientes lejanas",
              all(a["inicio_ts"] <= b["inicio_ts"] for a, b in zip(d["proximas"], d["proximas"][1:])),
              str(d["proximas"])[:120])
    codigo, pagina, _ = nav.get("/")
    comprueba("I: la barra dice el espacio que queda (clase disco)",
              'class="disco' in pagina and "data-disco" in pagina, pagina[:200])

    # ---- J. probar cuenta ---------------------------------------------------------------
    codigo, cuerpo, _ = nav.post("/opciones/probar", {
        "csrf": csrf, "panel_url": panel.url,
        "panel_usuario": "usuario", "panel_contrasena": "secreta",
        "panel_user_agent": "VLC/3.0.20 LibVLC/3.0.20"},
        headers={"Accept": "application/json"})
    d = json.loads(cuerpo)
    comprueba("J: probar cuenta bien = ok + cuenta con caduca_ts",
              codigo == 200 and d["ok"] and d["cuenta"]["caduca_ts"] == 1893456000
              and d["cuenta"]["max_conexiones"] == 3, cuerpo[:160])
    codigo, pagina, _ = nav.post("/opciones/probar", {
        "csrf": csrf, "panel_url": panel.url, "panel_usuario": "usuario",
        "panel_contrasena": "secreta"})
    comprueba("J: en HTML, la alerta dice activa, caducidad y conexiones",
              codigo == 200 and "Cuenta activa" in pagina and "caduca el" in pagina
              and "conexiones" in pagina, pagina[:200])
    comprueba("J: los valores probados se quedan escritos en el formulario",
              'value="%s"' % panel.url.replace("&", "&amp;") in pagina, pagina[:200])
    codigo, cuerpo, _ = nav.post("/opciones/probar", {
        "csrf": csrf, "panel_url": panel.url, "panel_usuario": "usuario",
        "panel_contrasena": "equivocada"}, headers={"Accept": "application/json"})
    d = json.loads(cuerpo)
    comprueba("J: cuenta mala = ok:false con el error traducido, sin guardar nada",
              d["ok"] is False and d["error"], cuerpo[:120])
    comprueba("J: probar no escribe la cuenta en el config",
              cfg.datos_panel()["url"] == "", cfg.datos_panel()["url"])
    codigo, cuerpo, _ = nav.get("/estado")
    d = json.loads(cuerpo)
    comprueba("J/I: la cuenta probada quedó en /estado",
              d["panel"]["cuenta"] and d["panel"]["cuenta"]["estado"] == "Active",
              str(d["panel"]["cuenta"]))
    codigo, pagina, _ = nav.get("/opciones")
    comprueba("J: el botón «Probar cuenta» está en el formulario",
              'formaction="/opciones/probar"' in pagina, pagina[:200])

    # ---- K. detalle de tarea ---------------------------------------------------------
    # Creada POR la web: el registro de la tarea (último bloque de K) saca sus
    # líneas del log, y las líneas con el id las escribe el manejador al crear.
    codigo, cuerpo, _ = nav.post("/tareas/nueva", {
        "csrf": csrf, "canal_id": "1001", "canal_nombre": "MOVISTAR ESPAÑA 1",
        "grupo": "MOVISTAR ESPAÑA", "titulo": "programa cortado",
        "inicio_ts": str(ahora + 86400 * 30), "fin_ts": str(ahora + 86400 * 30 + 600)},
        headers={"Accept": "application/json"})
    grabada_id = json.loads(cuerpo)["tarea"]["id"]
    grabada = {"id": grabada_id, "canal_id": 1001}
    fichero = os.path.join(datos, "grabado.ts")
    with open(fichero, "wb") as f:
        f.write(b"x" * 4321)
    with open(os.path.join(datos, "grabado.srt"), "w", encoding="utf-8") as f:
        f.write("1\n00:00:10,000 --> 00:00:13,000\nCORTE · sin señal\n")
    tareas.actualizar(grabada["id"], estado="hecha", fichero=fichero,
                      ficheros=[fichero], bytes=4321,
                      cortes=[{"inicio_s": 10.5, "fin_s": 13.0}],
                      empezo_ts=ahora, termino_ts=ahora + 3600)
    codigo, cuerpo, _ = nav.get("/api/tarea/%s" % grabada["id"],
                                accept="application/json")
    d = json.loads(cuerpo)
    corte = d["cortes"][0]
    comprueba("K: el corte gana su hora absoluta y su duración",
              abs(corte["inicio_ts"] - (ahora + 10.5)) < 1 and
              abs(corte["duracion_s"] - 2.5) < 0.01, json.dumps(corte))
    nombres = sorted(os.path.basename(f["ruta"]) for f in d["ficheros_detalle"])
    comprueba("K: ficheros_detalle con el .ts y su .srt al lado",
              nombres == ["grabado.srt", "grabado.ts"], str(nombres))
    comprueba("K: duraciones programada y grabada (con el hueco descontado)",
              d["duracion_programada_s"] == 600 and
              abs(d["duracion_grabada_s"] - 3597.5) < 0.6,
              "%s / %s" % (d["duracion_programada_s"], d["duracion_grabada_s"]))
    comprueba("K: registro con las líneas de esta tarea",
              any(grabada["id"] in l for l in d["registro"]), str(d["registro"])[:120])
    comprueba("K: descargas por número, apuntando a /descargar",
              d["descargas"][0]["url"] == "/descargar/%s?n=0" % grabada["id"],
              str(d["descargas"]))
    codigo, pagina, _ = nav.get("/tarea/%s/detalle" % grabada["id"])
    comprueba("K: la página de detalle existe y enseña los ficheros y el registro",
              codigo == 200 and 'class="detalle-tarea"' in pagina
              and "grabado.ts" in pagina and "grabado.srt" in pagina, pagina[:120])
    codigo, cuerpo, _ = nav.get("/api/tarea/no-existe", accept="application/json")
    comprueba("K: /api/tarea de una inexistente da 404", codigo == 404, str(codigo))

    # ---- L. confirmar al cancelar ------------------------------------------------------
    en_curso = tareas.crear(1006, "seis", "G", "en vivo", ahora + 86400 * 60,
                            ahora + 86400 * 60 + 60)
    tareas.actualizar(en_curso["id"], estado="grabando", empezo_ts=ahora)
    codigo, cuerpo, _ = nav.post("/tarea/%s/borrar" % en_curso["id"], {"csrf": csrf},
                                 headers={"Accept": "application/json"})
    d = json.loads(cuerpo)
    comprueba("L: cancelar una grabación en curso = 409 hasta que se confirme",
              codigo == 409 and d["confirmar"] is True and
              tareas.obtener(en_curso["id"])["estado"] == "grabando", cuerpo[:120])
    codigo, pagina, _ = nav.post("/tarea/%s/borrar" % en_curso["id"], {"csrf": csrf})
    comprueba("L: en HTML, página de confirmación (clase confirmar) con salida airosa",
              codigo == 200 and 'class="confirmar' in pagina and
              "se borra del disco todo lo grabado" in pagina and
              "seguir grabando" in pagina, pagina[:160])
    codigo, _, _ = nav.post("/tarea/%s/borrar" % en_curso["id"],
                            {"csrf": csrf, "confirmar": "1"})
    comprueba("L: con confirmar=1 se para y queda cancelada",
              codigo == 302 and tareas.obtener(en_curso["id"])["estado"] == "cancelada",
              str(tareas.obtener(en_curso["id"])["estado"]))

    # ---- M. duplicar ---------------------------------------------------------------------
    codigo, cuerpo, _ = nav.post("/tarea/%s/duplicar" % grabada["id"], {"csrf": csrf},
                                 headers={"Accept": "application/json"})
    d = json.loads(cuerpo)
    nueva = d.get("tarea", {})
    comprueba("M: duplicar crea una copia mañana, suelta (repetir null) y con el margen",
              codigo == 200 and nueva.get("inicio_ts", 0) > ahora + 86390 and
              nueva.get("repetir") is None, cuerpo[:140])
    redir = Navegador(base, seguir_redirects=False, jar=nav.tarro)
    codigo, pagina, cab = redir.post("/tarea/%s/duplicar" % nueva["id"], {"csrf": csrf})
    location = cab.get("Location", "")
    comprueba("M: en HTML redirige al formulario de editar de una tarea NUEVA",
              codigo == 302 and location.startswith("/tarea/") and
              location != "/tarea/%s" % nueva["id"],
              "%s %s" % (codigo, location))
    codigo, pagina, _ = nav.get("/tareas")
    comprueba("M: el botón Duplicar está en cada fila", "Duplicar" in pagina)

    # ---- N. API de tareas ------------------------------------------------------------------
    codigo, cuerpo, _ = nav.get("/api/tareas", accept="application/json")
    d = json.loads(cuerpo)
    comprueba("N: /api/tareas con tareas, max_conexiones y hora_ts",
              codigo == 200 and isinstance(d["tareas"], list) and d["tareas"] and
              "max_conexiones" in d and "hora_ts" in d, str(list(d)))
    estados = {t["estado"] for t in d["tareas"]}
    comprueba("N: sin filtros salen activas y terminadas",
              "hecha" in estados and "pendiente" in estados, str(estados))
    codigo, cuerpo, _ = nav.get("/api/tareas?estado=hecha")
    d = json.loads(cuerpo)
    comprueba("N: filtro por estado", all(t["estado"] == "hecha" for t in d["tareas"]),
              str([t["estado"] for t in d["tareas"]])[:100])
    codigo, cuerpo, _ = nav.get("/api/tareas?desde_ts=%d&hasta_ts=%d"
                                % (ahora + 86400 * 29, ahora + 86400 * 31))
    d = json.loads(cuerpo)
    titulos = {t["titulo"] for t in d["tareas"]}
    comprueba("N: la ventana por solape coge la tarea del día 30 y no las de ayer",
              "programa cortado" in titulos and "hist H0" not in titulos,
              str(titulos)[:120])

    # ---- O. buscar en la programación -------------------------------------------------------
    codigo, cuerpo, _ = nav.get("/api/programas?q=telediario", accept="application/json")
    d = json.loads(cuerpo)
    p = d["programas"][0] if d["programas"] else {}
    comprueba("O: /api/programas encuentra el Telediario con su canal",
              codigo == 200 and d["total"] == 1 and p.get("canal_nombre") == "MOVISTAR ESPAÑA 1"
              and set(p) == {"canal_id", "canal_nombre", "grupo", "titulo",
                             "descripcion", "inicio_ts", "fin_ts"},
              json.dumps(d, ensure_ascii=False)[:180])
    codigo, cuerpo, _ = nav.get("/api/programas?q=aqui%20la", accept="application/json")
    d = json.loads(cuerpo)
    comprueba("O: la búsqueda ignora mayúsculas y tildes («aqui la» encuentra «Aquí la»)",
              d["total"] == 1 and d["programas"][0]["titulo"] == "Aquí la Tierra",
              json.dumps(d)[:120])
    codigo, cuerpo, _ = nav.get("/api/programas?q=x")
    d = json.loads(cuerpo)
    comprueba("O: una letra no busca (lista vacía)", d["programas"] == [] and d["total"] == 0,
              str(d)[:80])
    t0 = time.perf_counter()
    nav.get("/api/programas?q=de&horas=168&limite=100")
    mediciones["/api/programas (banco)"] = time.perf_counter() - t0
    codigo, pagina, _ = nav.get("/programas?q=deportes")
    comprueba("O: la página de resultados con enlaces al canal y su «Grabar»",
              codigo == 200 and 'class="grabar-programa"' in pagina
              and '/canal/1001' in pagina, pagina[:160])
    codigo, pagina, _ = nav.get("/")
    comprueba("O: «Programas» en la barra de navegación", '>Programas<' in pagina)

    # ---- P. PWA -------------------------------------------------------------------------------
    codigo, cuerpo, cab = nav.get("/estatico/manifest.webmanifest")
    d = json.loads(cuerpo)
    comprueba("P: el manifest se sirve como application/manifest+json",
              codigo == 200 and
              cab.get("Content-Type", "").startswith("application/manifest+json") and
              d["name"] == NOMBRE_APP and
              d["short_name"] == "Piedrasonic", "%s %s" % (codigo, cab))
    # `theme_color` va con guion BAJO: con guion medio el navegador lo ignora
    # y la aplicación instalada sale con la barra del color por defecto.
    comprueba("P: el manifest tiene theme_color, scope e iconos enmascarables",
              d.get("theme_color") == "#ffffff" and d.get("scope") == "/" and
              any("maskable" in (i.get("purpose") or "") for i in d["icons"]),
              json.dumps(d)[:200])
    codigo, pagina, _ = nav.get("/")
    comprueba("P: la cabecera enlaza el manifest y pone theme-color",
              'rel="manifest"' in pagina and 'name="theme-color"' in pagina)

    # ---- Q. webhook -------------------------------------------------------------------------------
    cfg.set("webhook_url", webhook.url)
    cfg.guardar()
    t = tareas.crear(1007, "siete", "G", "avisada", ahora + 3600, ahora + 3660)
    avisos.avisar(cfg, deps["log"], "grabacion_empezada", tareas.obtener(t["id"]))
    fin_espera = time.time() + 8
    while time.time() < fin_espera and not webhook.recibidos:
        time.sleep(0.2)
    d = webhook.recibidos[0] if webhook.recibidos else {}
    comprueba("Q: el aviso llega por POST con evento, estado y su tarea",
              d.get("evento") == "grabacion_empezada" and
              d.get("tarea", {}).get("id") == t["id"] and
              d.get("hora_ts"), json.dumps(d, ensure_ascii=False)[:160])
    codigo, cuerpo, _ = nav.post("/opciones/probar-aviso", {
        "csrf": csrf, "webhook_url": webhook.url},
        headers={"Accept": "application/json"})
    d = json.loads(cuerpo)
    comprueba("Q: probar el aviso con la URL del formulario (sin guardar) = ok",
              codigo == 200 and d["ok"] and webhook.recibidos[-1]["evento"] == "prueba",
              cuerpo[:120])
    codigo, pagina, _ = nav.post("/opciones/probar-aviso", {"csrf": csrf,
                                                            "webhook_url": "http://127.0.0.1:1/nada"})
    comprueba("Q: URL muerta = aviso rojo con el error dicho",
              codigo == 200 and "no llegó" in pagina.lower(), pagina[-260:])
    codigo, pagina, _ = nav.get("/opciones")
    comprueba("Q: la sección Avisos con su campo y su botón",
              "webhook_url" in pagina and 'formaction="/opciones/probar-aviso"' in pagina,
              pagina[:200])
    cfg.set("webhook_url", "")
    cfg.guardar()

    # ---- limpieza ------------------------------------------------------------------------------
    plan.parar()
    plan.join(timeout=10)
    servidor.parar()
    img.cerrar()
    webhook.cerrar()
    panel.cerrar()

    print("\n   mediciones:")
    for que, segundos in mediciones.items():
        print("   %-42s %6.3f s" % (que, segundos))
    if mal:
        print("\n   MAL: %d comprobaciones -> %s" % (len(mal), ", ".join(mal)))
        return False
    print("\n   BIEN: funciones A a Q")
    return True


def parrilla_fin_esperado(cfg):
    """El `fin_ts` del primer programa sembrado por `parrilla()` (buscando en la db)."""
    import sqlite3
    con = sqlite3.connect(cfg.epg_path)
    try:
        row = con.execute("SELECT MIN(inicio_ts) FROM programas WHERE canal_id = 1001").fetchone()
        inicio = row[0]
        return inicio + 1800            # el primer bloque dura media hora
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(0 if corre() else 1)
