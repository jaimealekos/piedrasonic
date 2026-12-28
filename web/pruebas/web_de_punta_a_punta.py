"""Prueba de la web entera, hablándole por HTTP como haría un navegador.

Levanta el programa de verdad —servidor, planificador y almacén— contra un
canal falso, y recorre el camino completo: crear la cuenta la primera vez,
entrar, guardar las opciones, ver la lista de canales, abrir la ficha de uno,
crear una tarea y verla grabar.

Los formularios se mandan como los manda un navegador. Eso importa: los campos
`<input type="date">` envían la fecha en `aaaa-mm-dd` pase lo que pase, y con
el programa esperando `dd/mm/aaaa` no se podía crear ni una tarea desde el
navegador, aunque por HTTP a mano funcionase.

Uso:
    python pruebas\\web_de_punta_a_punta.py
"""
import http.cookiejar
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from pruebas.canal_falso import CanalFalso, haz_fuente  # noqa
from psr.catalogo import Catalogo  # noqa
from psr.config import Config  # noqa
from psr.epg import EPG  # noqa
from psr.favoritos import Favoritos  # noqa
from psr.logos import Logos  # noqa
from psr.planificador import Planificador  # noqa
from psr.registro import configurar  # noqa
from psr.salud import Salud  # noqa
from psr.seguridad import Sesiones  # noqa
from psr.tareas import AlmacenTareas  # noqa
from psr.web.servidor import Servidor  # noqa


USUARIO = "jefe"
CLAVE = "una-clave-larga-de-prueba"


class Navegador:
    """Un cliente HTTP con galletas, que es todo lo que hace falta."""

    def __init__(self, base):
        self.base = base
        self.tarro = http.cookiejar.CookieJar()
        self.abridor = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.tarro),
            _SinRedirecciones())

    def get(self, ruta):
        return self._pide(urllib.request.Request(self.base + ruta))

    def get_con_rango(self, ruta, rango):
        req = urllib.request.Request(self.base + ruta)
        req.add_header("Range", rango)
        return self._pide(req)

    def post(self, ruta, campos):
        datos = urllib.parse.urlencode(campos).encode("utf-8")
        return self._pide(urllib.request.Request(self.base + ruta, data=datos))

    def _pide(self, req):
        try:
            r = self.abridor.open(req, timeout=20)
        except urllib.error.HTTPError as e:
            r = e
        crudo = r.read()
        cuerpo = crudo.decode("utf-8", "surrogateescape")
        return r.status if hasattr(r, "status") else r.code, cuerpo, r.headers

    def galleta(self, nombre):
        for c in self.tarro:
            if c.name == nombre:
                return c.value
        return None


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    """Las redirecciones se miran, no se siguen: forman parte de lo que se prueba."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def csrf_de(html):
    m = re.search(r'name="csrf" value="([^"]+)"', html)
    return m.group(1) if m else None


def queja_de(html):
    """El texto del aviso rojo, que es lo que hay que leer cuando algo falla."""
    m = re.search(r'<p class="alerta[^"]*">(.*?)</p>', html, re.S)
    return m.group(1).strip() if m else html[:160]


def corre():
    base_dir = os.path.join(AQUI, "grabado", "web")
    shutil.rmtree(base_dir, ignore_errors=True)
    os.makedirs(base_dir, exist_ok=True)

    canal = CanalFalso(puerto=0, di=lambda m: None)
    cfg = Config(os.path.join(base_dir, "datos"))
    log = configurar(cfg.registro_path)
    log.setLevel("WARNING")

    sesiones = Sesiones(cfg.sesiones_path, duracion_dias=cfg.get("cookie_dias", 365))
    salud = Salud(cfg.salud_path, log)
    catalogo = Catalogo(cfg, log, salud=salud)
    epg = EPG(cfg, log, catalogo=catalogo, salud=salud)
    tareas = AlmacenTareas(cfg.tareas_path, log, cfg)
    plan = Planificador(cfg, tareas, catalogo, log, salud=salud)
    plan.start()

    # El catálogo, a mano: aquí no se prueba el panel, se prueba la web.
    catalogo._indexar([{
        "stream_id": canal.stream_id,
        "name": "Canal de pruebas",
        "category_id": "1",
        "category_name": "TEST",
        "nombre_normalizado": "canal de pruebas",
        "epg_channel_id": "",
    }])

    servidor = Servidor("127.0.0.1", 0, {
        "config": cfg, "sesiones": sesiones, "catalogo": catalogo, "epg": epg,
        "tareas": tareas, "planificador": plan, "salud": salud,
        "favoritos": Favoritos(cfg.favoritos_path),
        "logos": Logos(cfg.logos_dir, cfg, log), "log": log,
    })
    hilo = threading.Thread(target=servidor.arrancar, daemon=True)
    hilo.start()
    for _ in range(100):                      # esperar a que abra el puerto
        if servidor._httpd is not None:
            break
        time.sleep(0.05)
    puerto = servidor._httpd.server_address[1]
    nav = Navegador(f"http://127.0.0.1:{puerto}")

    mal = []

    def comprueba(que, condicion, detalle=""):
        print("   %-52s %s%s" % (que, "bien" if condicion else "MAL",
                                 "" if condicion else "  <- " + detalle))
        if not condicion:
            mal.append(que)

    print("\n=== web de punta a punta ===")

    # 1. La primera vez, todo lleva a crear la cuenta.
    codigo, html, _ = nav.get("/")
    comprueba("sin cuenta, la portada pide crear una",
              codigo == 200 and "Crear cuenta" in html, html[:120])

    codigo, html, _ = nav.post("/crear-cuenta", {
        "usuario": USUARIO, "clave": CLAVE, "clave2": CLAVE})
    comprueba("crear la cuenta deja la sesión abierta",
              codigo == 302 and nav.galleta("sesion") is not None, str(codigo))

    codigo, html, _ = nav.get("/")
    comprueba("ya dentro, se ve la lista de canales",
              codigo == 200 and "Canal de pruebas" in html, html[:120])

    # 2. Un desconocido no entra.
    otro = Navegador(f"http://127.0.0.1:{puerto}")
    codigo, html, _ = otro.get("/tareas")
    comprueba("sin galleta, a la puerta", codigo == 302, str(codigo))
    codigo, html, _ = otro.post("/entrar", {"usuario": USUARIO, "clave": "otra"})
    comprueba("con la contraseña mala, no entra",
              codigo == 200 and "incorrect" in html.lower(), str(codigo))
    codigo, html, _ = otro.post("/entrar", {"usuario": USUARIO, "clave": CLAVE})
    comprueba("con la buena, entra", codigo == 302, str(codigo))

    # 3. Opciones: la cuenta del panel y la carpeta de grabaciones.
    codigo, html, _ = nav.get("/opciones")
    csrf = csrf_de(html)
    grabaciones = os.path.join(base_dir, "grabaciones")
    os.makedirs(grabaciones, exist_ok=True)
    codigo, html, _ = nav.post("/opciones", {
        "csrf": csrf,
        "admin_usuario": USUARIO,
        "admin_clave": "", "admin_clave2": "",
        "panel_url": f"http://127.0.0.1:{canal.puerto}",
        "panel_usuario": canal.usuario,
        "panel_contrasena": canal.clave,
        "panel_user_agent": "VLC/3.0.20 LibVLC/3.0.20",
        "carpeta_grabaciones": grabaciones,
        "max_conexiones": "1",
        "margen_antes_s": "0", "margen_despues_s": "0",
        "puerto": "8901",
    })
    comprueba("las opciones se guardan", codigo == 200 and "guardadas" in html, html[:200])
    comprueba("y la carpeta nueva vale ya, sin reiniciar",
              str(cfg.grabaciones_dir) == grabaciones, str(cfg.grabaciones_dir))

    # 4. Un POST sin el testigo CSRF se rechaza.
    codigo, _, _ = nav.post("/opciones", {"admin_usuario": USUARIO})
    comprueba("un formulario sin testigo CSRF se rechaza", codigo == 400, str(codigo))

    # 5. La ficha del canal y la tarea, con las fechas como las manda el navegador.
    codigo, html, _ = nav.get(f"/canal/{canal.stream_id}")
    csrf = csrf_de(html)
    comprueba("la ficha del canal trae el formulario",
              codigo == 200 and "Añadir tarea" in html, html[:200])

    # El fin, un minuto justo por delante: los formularios solo tienen minutos,
    # así que con doce segundos de diferencia caían los dos en el mismo minuto y
    # la tarea se rechazaba —con razón— por no durar nada.
    #
    # Y si el minuto está a punto de acabarse, se espera al siguiente: si no, la
    # ventana de la tarea se queda en cuatro segundos y la prueba falla una de
    # cada diez veces por pura carrera con el reloj.
    if 60 - (time.time() % 60) < 20:
        time.sleep(60 - (time.time() % 60) + 1)
    ahora = time.time()
    ini = time.localtime(ahora)
    fin = time.localtime(ahora + 60)
    codigo, html, _ = nav.post("/tareas/nueva", {
        "csrf": csrf,
        "canal_id": str(canal.stream_id),
        "canal_nombre": "Canal de pruebas",
        "grupo": "TEST",
        "titulo": "Programa de prueba",
        "fecha_inicio": time.strftime("%Y-%m-%d", ini),   # como manda <input type=date>
        "hora_inicio": time.strftime("%H:%M", ini),
        "fecha_fin": time.strftime("%Y-%m-%d", fin),
        "hora_fin": time.strftime("%H:%M", fin),
    })
    comprueba("la tarea se crea con las fechas del navegador",
              codigo == 302 and len(tareas.listar()) == 1, queja_de(html))

    if not tareas.listar():
        return terminar(mal, plan, servidor, canal)

    tarea = tareas.listar()[0]

    # 6. El planificador la coge y se ve grabando.
    grabando = False
    for _ in range(60):
        if tareas.obtener(tarea["id"])["estado"] == "grabando":
            grabando = True
            break
        time.sleep(0.5)
    comprueba("el planificador la arranca", grabando,
              tareas.obtener(tarea["id"])["estado"])

    codigo, html, _ = nav.get("/tareas")
    comprueba("la lista de tareas la enseña",
              codigo == 200 and "Programa de prueba" in html, html[:200])

    codigo, cuerpo, _ = nav.get("/estado")
    datos = json.loads(cuerpo) if cuerpo.startswith("{") else {}
    comprueba("/estado dice lo que está grabando",
              bool(datos.get("grabando")), cuerpo[:200])

    # 7. Que termine y deje un fichero de verdad en la carpeta configurada.
    fin_espera = time.monotonic() + 150
    estado = None
    while time.monotonic() < fin_espera:
        estado = tareas.obtener(tarea["id"])["estado"]
        if estado in ("hecha", "parcial", "fallida"):
            break
        time.sleep(0.5)
    comprueba("la tarea termina bien", estado == "hecha", str(estado))

    ficheros = [f for f in os.listdir(grabaciones) if f.endswith(".ts")]
    comprueba("y deja el .ts en la carpeta elegida", len(ficheros) == 1, str(ficheros))
    if ficheros:
        tam = os.path.getsize(os.path.join(grabaciones, ficheros[0]))
        comprueba("con contenido dentro", tam > 100_000, "%d bytes" % tam)
        comprueba("y con el nombre del canal y del programa",
                  ficheros[0].startswith("Canal de pruebas - Programa de prueba"),
                  ficheros[0])

    # 8. Bajarse la grabación desde la lista de tareas.
    codigo, html, _ = nav.get("/tareas")
    # El título es un `<a class="titulo descarga" href="/descargar/...">`: la
    # clase va delante del href, así que se busca el href y ya está.
    enlace = re.search(r'href="(/descargar/[^"]+)"', html)
    comprueba("el título de la tarea terminada lleva a la descarga",
              bool(enlace), html[:200])
    if enlace:
        codigo, cuerpo, cabeceras = nav.get(enlace.group(1))
        en_disco = os.path.getsize(os.path.join(grabaciones, ficheros[0]))
        comprueba("la descarga trae el fichero entero",
                  codigo == 200 and len(cuerpo.encode("utf-8", "surrogateescape")) == en_disco,
                  "%s · %d bytes de %d" % (codigo, len(cuerpo), en_disco))
        comprueba("y con el nombre de la grabación en la cabecera",
                  "attachment" in (cabeceras.get("Content-Disposition") or ""),
                  str(cabeceras.get("Content-Disposition"))[:80])

        # Reanudar: si no se puede pedir un trozo, una descarga de varios GB que
        # se corta hay que empezarla de cero.
        codigo, trozo, cabeceras = nav.get_con_rango(enlace.group(1), "bytes=0-99")
        comprueba("se puede pedir un trozo (descarga reanudable)",
                  codigo == 206 and cabeceras.get("Content-Range", "").endswith("/%d" % en_disco),
                  "%s · %s" % (codigo, cabeceras.get("Content-Range")))

    # 9. Borrar la tarea del historial.
    codigo, html, _ = nav.get("/tareas")
    csrf = csrf_de(html)
    codigo, _, _ = nav.post(f"/tarea/{tarea['id']}/borrar", {"csrf": csrf})
    comprueba("la tarea se puede borrar",
              codigo == 302 and not tareas.listar(), str(codigo))

    return terminar(mal, plan, servidor, canal)


def terminar(mal, plan, servidor, canal):
    plan.parar()
    plan.join(timeout=10)
    servidor.parar()
    canal.cerrar()
    if mal:
        print("\n   MAL: %d comprobaciones" % len(mal))
        return False
    print("\n   BIEN: todo el recorrido")
    return True


if __name__ == "__main__":
    haz_fuente()
    sys.exit(0 if corre() else 1)
