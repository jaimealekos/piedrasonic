"""Prueba de «parar» y «cancelar» una grabación en curso, contra el canal falso.

Levanta el programa de verdad —servidor, planificador y almacén— y graba con
ffmpeg del canal falso (sin red). Comprueba:

    parar      la grabación termina, la tarea acaba `hecha`, el .ts existe,
               `parada_ts` queda guardado y `fin_ts` no se toca
    cancelar   se borran el .part/.ts y el .srt, y la tarea acaba `cancelada`
               sin generar la siguiente de su serie
    rechazos   parar sin confirmar (409), sin testigo CSRF (400) y una tarea
               que no está grabando (409)
    posterior  `finalizar` de una tarea cancelada borra sus ficheros sin
               renombrar ni mover (sin ffmpeg)

Uso:
    python pruebas\\parar_cancelar.py
"""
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

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from pruebas.canal_falso import CanalFalso, haz_fuente  # noqa
from psr import posterior  # noqa
from psr.catalogo import Catalogo  # noqa
from psr.config import Config  # noqa
from psr.epg import EPG  # noqa
from psr.favoritos import Favoritos  # noqa
from psr.logos import Logos  # noqa
from psr.planificador import Planificador  # noqa
from psr.registro import configurar  # noqa
from psr.salud import Salud  # noqa
from psr.seguridad import Sesiones, hashear_contrasena  # noqa
from psr.tareas import AlmacenTareas  # noqa
from psr.web.servidor import Servidor  # noqa

USUARIO = "jefe"
CLAVE = "una-clave-larga-de-prueba"
VENTANA_S = 300           # lo que dura cada tarea si nadie la para
ESPERA_S = 60             # tope de espera a cualquier cambio

mal = []


def comprueba(que, condicion, detalle=""):
    print("   %-58s %s%s" % (que, "bien" if condicion else "MAL",
                             "" if condicion else "  <- " + detalle))
    if not condicion:
        mal.append(que)


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Navegador:
    """Cliente HTTP con galletas; las redirecciones se miran, no se siguen."""

    def __init__(self, base):
        self.base = base
        self.abridor = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            _SinRedirecciones())

    def pide(self, ruta, campos=None, json_=False):
        datos = urllib.parse.urlencode(campos).encode("utf-8") if campos is not None else None
        req = urllib.request.Request(self.base + ruta, data=datos)
        if json_:
            req.add_header("Accept", "application/json")
        try:
            r = self.abridor.open(req, timeout=20)
        except urllib.error.HTTPError as e:
            r = e
        return r.status if hasattr(r, "status") else r.code, r.read().decode("utf-8", "replace")


def espera(condicion, tope=ESPERA_S):
    fin = time.monotonic() + tope
    while time.monotonic() < fin:
        valor = condicion()
        if valor:
            return valor
        time.sleep(0.4)
    return condicion()


def ficheros_en(carpeta):
    return sorted(f for f in os.listdir(carpeta) if not os.path.isdir(os.path.join(carpeta, f)))


def tarea_grabando(tareas, carpeta, titulo, repetir=None):
    """Crea una tarea ya empezada y espera a que haya imagen en el disco."""
    ahora = time.time()
    t = tareas.crear(123, "Canal de pruebas", "TEST", titulo, ahora - 1,
                     ahora + VENTANA_S, repetir=repetir)
    tareas.actualizar(t["id"], fichero=os.path.join(carpeta, t["id"] + ".part"))
    grabando = espera(lambda: tareas.obtener(t["id"])["estado"] == "grabando")
    con_bytes = espera(lambda: any(
        os.path.getsize(os.path.join(carpeta, f)) > 0 for f in ficheros_en(carpeta)))
    return t["id"], grabando and con_bytes


def prueba_posterior(log):
    print("\n--- posterior.finalizar de una cancelada")
    carpeta = tempfile.mkdtemp(prefix="psr-cancelada-")
    try:
        part = os.path.join(carpeta, "t-1.part")
        srt = os.path.join(carpeta, "t-1.srt")
        for ruta in (part, srt):
            with open(ruta, "wb") as f:
                f.write(b"x" * 100)
        tarea = {"id": "t-1", "estado": "cancelada", "canal_nombre": "C", "titulo": "T",
                 "inicio_ts": time.time(), "fichero": part, "ficheros": [], "bytes": 100}
        nueva, estado = posterior.finalizar(tarea, log, carpeta)
        comprueba("devuelve el estado «cancelada»", estado == "cancelada", estado)
        comprueba("borra el .part y el .srt", ficheros_en(carpeta) == [], str(ficheros_en(carpeta)))
        comprueba("y no deja ficheros anotados", not nueva["ficheros"] and not nueva["fichero"],
                  str(nueva))
        sin_nada = {**tarea, "fichero": os.path.join(carpeta, "no-existe.part")}
        _, estado = posterior.finalizar(sin_nada, log, carpeta)
        comprueba("sin ficheros en disco tampoco falla", estado == "cancelada", estado)
        fuera = tempfile.mkdtemp(prefix="psr-fuera-")
        try:
            ajeno = os.path.join(fuera, "ajeno.part")
            with open(ajeno, "wb") as f:
                f.write(b"x")
            nueva, estado = posterior.finalizar({**tarea, "fichero": ajeno}, log, carpeta)
            comprueba("fuera de la carpeta de grabaciones no borra",
                      os.path.exists(ajeno) and estado == "cancelada", str(ficheros_en(fuera)))
            comprueba("y lo anota en error y en ficheros",
                      bool(nueva["error"]) and nueva["ficheros"] == [ajeno], str(nueva))
        finally:
            shutil.rmtree(fuera, ignore_errors=True)
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)


def tarea_con_restos(tareas, carpeta, titulo, **campos):
    """Una tarea como la dejaría una caída: con su .part (con bytes) en disco."""
    # Inicio distinto para cada una: dos idénticas se funden en una sola.
    inicio = time.time() + 7200 + 600 * len(tareas.listar())
    t = tareas.crear(123, "Canal de pruebas", "TEST", titulo, inicio, inicio + 600)
    part = os.path.join(carpeta, t["id"] + ".part")
    with open(part, "wb") as f:
        f.write(b"x" * 1000)
    tareas.actualizar(t["id"], fichero=part, **campos)
    return t["id"]


def prueba_cierre_y_recuperacion(nav, csrf, tareas, plan, carpeta):
    print("\n--- cerrando")
    tid = tarea_con_restos(tareas, carpeta, "Cerrando", estado="grabando")
    tareas.iniciar_cierre(tid)
    codigo, cuerpo = nav.pide(f"/tarea/{tid}/parar", {"csrf": csrf, "confirmar": "1"}, json_=True)
    comprueba("parar mientras cierra se rechaza (409)", codigo == 409 and "terminando" in cuerpo,
              "%s %s" % (codigo, cuerpo))
    codigo, cuerpo = nav.pide(f"/tarea/{tid}/borrar", {"csrf": csrf, "confirmar": "1"}, json_=True)
    comprueba("cancelar mientras cierra se rechaza (409)", codigo == 409 and "terminando" in cuerpo,
              "%s %s" % (codigo, cuerpo))
    t = tareas.obtener(tid)
    comprueba("sigue grabando, sin parada_ts y con su fichero",
              t["estado"] == "grabando" and not t.get("parada_ts") and os.path.exists(t["fichero"]),
              str(t["estado"]))
    codigo, html = nav.pide("/tareas")
    comprueba("la lista no ofrece Parar ni Cancelar a esa tarea",
              'action="/tarea/%s/parar"' % tid not in html and 'action="/tarea/%s/borrar"' % tid not in html
              and "Cerrando la grabación" in html, str(codigo))
    tareas.actualizar(tid, estado="hecha")
    os.unlink(tareas.obtener(tid)["fichero"])

    print("\n--- recuperación tras una caída")
    sub = os.path.join(carpeta, "recuperar")
    os.makedirs(sub)
    t_parada = tarea_con_restos(tareas, sub, "Parada y caída", estado="grabando",
                                parada_ts=time.time() - 5)
    t_cerrando = tarea_con_restos(tareas, sub, "Cerrando y caída", estado="grabando",
                                  cerrando_ts=time.time() - 5)
    t_cancelada = tarea_con_restos(tareas, sub, "Cancelada y caída", estado="cancelada")
    plan._recuperar()
    for tid, que in ((t_parada, "parada a mano"), (t_cerrando, "cerrando")):
        t = tareas.obtener(tid)
        comprueba("%s: se cierra como hecha, no se retoma" % que, t["estado"] == "hecha", t["estado"])
        comprueba("%s: no crea un «(2).part»" % que,
                  not any("(2)" in f for f in os.listdir(sub)), str(os.listdir(sub)))
        comprueba("%s: su fichero queda renombrado y existe" % que,
                  t["fichero"].endswith(".ts") and os.path.exists(t["fichero"]), str(t["fichero"]))
    t = tareas.obtener(t_cancelada)
    comprueba("cancelada con restos: sigue cancelada", t["estado"] == "cancelada", t["estado"])
    comprueba("y sus restos se borran del disco",
              not any(f.endswith(".part") for f in os.listdir(sub)) and not t["fichero"],
              str(os.listdir(sub)))


def corre():
    base_dir = os.path.join(AQUI, "grabado", "parar_cancelar")
    shutil.rmtree(base_dir, ignore_errors=True)
    carpeta = os.path.join(base_dir, "grabaciones")
    os.makedirs(carpeta)

    haz_fuente()
    canal = CanalFalso(puerto=0, di=lambda m: None)
    cfg = Config(os.path.join(base_dir, "datos"))
    log = configurar(cfg.registro_path)
    log.setLevel("WARNING")
    cfg.set("panel", {"url": f"http://127.0.0.1:{canal.puerto}", "usuario": canal.usuario,
                      "contrasena": canal.clave, "user_agent": "VLC/3.0.20 LibVLC/3.0.20",
                      "formato": "m3u8"})
    cfg.set("carpeta_grabaciones", carpeta)
    cfg.aplicar_carpeta_grabaciones()
    cfg.set("admin", {"usuario": USUARIO, **hashear_contrasena(CLAVE)})
    cfg.guardar()

    salud = Salud(cfg.salud_path, log)
    catalogo = Catalogo(cfg, log, salud=salud)
    epg = EPG(cfg, log, catalogo=catalogo, salud=salud)
    tareas = AlmacenTareas(cfg.tareas_path, log, cfg)
    plan = Planificador(cfg, tareas, catalogo, log, salud=salud)
    sesiones = Sesiones(cfg.sesiones_path, duracion_dias=cfg.get("cookie_dias", 365))
    servidor = Servidor("127.0.0.1", 0, {
        "config": cfg, "sesiones": sesiones, "catalogo": catalogo, "epg": epg,
        "tareas": tareas, "planificador": plan, "salud": salud,
        "favoritos": Favoritos(cfg.favoritos_path),
        "logos": Logos(cfg.logos_dir, cfg, log), "log": log})
    threading.Thread(target=servidor.arrancar, daemon=True).start()
    espera(lambda: servidor._httpd is not None, 5)
    nav = Navegador(f"http://127.0.0.1:{servidor._httpd.server_address[1]}")
    plan.start()

    def entrar():
        codigo, _ = nav.pide("/entrar", {"usuario": USUARIO, "clave": CLAVE})
        codigo, html = nav.pide("/opciones")
        return re.search(r'name="csrf" value="([^"]+)"', html).group(1)

    try:
        print("\n=== parar y cancelar ===")
        csrf = entrar()
        prueba_posterior(log)
        prueba_cierre_y_recuperacion(nav, csrf, tareas, plan, carpeta)

        print("\n--- rechazos")
        pendiente = tareas.crear(123, "Canal de pruebas", "TEST", "Futura",
                                 time.time() + 7200, time.time() + 7500)
        codigo, cuerpo = nav.pide(f"/tarea/{pendiente['id']}/parar",
                                  {"csrf": csrf, "confirmar": "1"}, json_=True)
        comprueba("parar una pendiente se rechaza (409)", codigo == 409, "%s %s" % (codigo, cuerpo))
        comprueba("y no apunta parada_ts", not tareas.obtener(pendiente["id"]).get("parada_ts"))
        codigo, _ = nav.pide(f"/tarea/{pendiente['id']}/parar", {"confirmar": "1"})
        comprueba("sin testigo CSRF se rechaza (400)", codigo == 400, str(codigo))
        codigo, _ = nav.pide("/tarea/no-existe/parar", {"csrf": csrf, "confirmar": "1"}, json_=True)
        comprueba("una tarea que no existe da 404", codigo == 404, str(codigo))
        tareas.borrar(pendiente["id"])

        print("\n--- parar")
        tid, grabando = tarea_grabando(tareas, carpeta, "Para parar")
        comprueba("la tarea está grabando con imagen en el disco", grabando,
                  str(tareas.obtener(tid)["estado"]))
        fin_antes = tareas.obtener(tid)["fin_ts"]

        codigo, cuerpo = nav.pide(f"/tarea/{tid}/parar", {"csrf": csrf}, json_=True)
        comprueba("sin confirmar pide confirmación (409 en JSON)",
                  codigo == 409 and json.loads(cuerpo).get("confirmar") is True, "%s" % codigo)
        codigo, html = nav.pide(f"/tarea/{tid}/parar", {"csrf": csrf})
        comprueba("sin JSON sale la página de confirmación",
                  codigo == 200 and 'name="confirmar"' in html and "Sí, parar" in html, str(codigo))
        comprueba("y la grabación sigue en marcha", tareas.obtener(tid)["estado"] == "grabando")

        codigo, html = nav.pide("/tareas")
        comprueba("la lista ofrece Parar con su diálogo",
                  'action="/tarea/%s/parar"' % tid in html and 'id="dialogo-parar"' in html
                  and 'id="dialogo-cancelar"' in html, str(codigo))

        codigo, cuerpo = nav.pide(f"/tarea/{tid}/parar", {"csrf": csrf, "confirmar": "1"}, json_=True)
        comprueba("confirmada, se acepta", codigo == 200 and json.loads(cuerpo).get("parada") == tid,
                  "%s %s" % (codigo, cuerpo))
        final = espera(lambda: tareas.obtener(tid)["estado"] in ("hecha", "parcial", "fallida", "cancelada")
                       and tareas.obtener(tid)["estado"])
        comprueba("la tarea acaba «hecha»", final == "hecha", str(final))
        t = tareas.obtener(tid)
        comprueba("guarda parada_ts", bool(t.get("parada_ts")), str(t.get("parada_ts")))
        comprueba("no toca fin_ts", t["fin_ts"] == fin_antes, "%s != %s" % (t["fin_ts"], fin_antes))
        ts = [f for f in ficheros_en(carpeta) if f.endswith(".ts")]
        comprueba("el .ts existe, con nombre final y contenido",
                  len(ts) == 1 and os.path.getsize(os.path.join(carpeta, ts[0])) > 0, str(ts))
        comprueba("y no queda ningún .part", not [f for f in ficheros_en(carpeta) if f.endswith(".part")])
        codigo, html = nav.pide(f"/tarea/{tid}/detalle")
        comprueba("el detalle dice «Parada a mano a las»",
                  "Parada a mano" in html and "a las " in html, str(codigo))
        codigo, _ = nav.pide(f"/tarea/{tid}/parar", {"csrf": csrf, "confirmar": "1"}, json_=True)
        comprueba("parar una ya hecha se rechaza (409)", codigo == 409, str(codigo))
        for f in ficheros_en(carpeta):
            os.unlink(os.path.join(carpeta, f))

        print("\n--- cancelar")
        tid, grabando = tarea_grabando(tareas, carpeta, "Para cancelar", repetir="diaria")
        comprueba("la tarea está grabando con imagen en el disco", grabando,
                  str(tareas.obtener(tid)["estado"]))
        codigo, html = nav.pide("/tareas")
        comprueba("Cancelar avisa de que termina la serie", "y termina la serie" in html, str(codigo))
        srt = os.path.splitext(tareas.obtener(tid)["fichero"])[0] + ".srt"
        with open(srt, "w", encoding="utf-8") as f:
            f.write("1\n")
        antes = len(tareas.listar())
        codigo, cuerpo = nav.pide(f"/tarea/{tid}/borrar", {"csrf": csrf}, json_=True)
        comprueba("sin confirmar pide confirmación (409)", codigo == 409, str(codigo))
        codigo, html = nav.pide(f"/tarea/{tid}/borrar", {"csrf": csrf})
        comprueba("sin JSON la página avisa de que se borra lo grabado",
                  "se borra del disco" in html, str(codigo))
        codigo, cuerpo = nav.pide(f"/tarea/{tid}/borrar", {"csrf": csrf, "confirmar": "1"}, json_=True)
        comprueba("confirmada, se acepta", codigo == 200, "%s %s" % (codigo, cuerpo))
        final = espera(lambda: tareas.obtener(tid)["estado"] != "grabando"
                       and tareas.obtener(tid)["estado"])
        comprueba("la tarea acaba «cancelada»", final == "cancelada", str(final))
        vacia = espera(lambda: not ficheros_en(carpeta), 15)
        comprueba("no queda ningún .part, .ts ni .srt en el disco", vacia, str(ficheros_en(carpeta)))
        time.sleep(6)                       # un par de vueltas del planificador
        t = tareas.obtener(tid)
        comprueba("sigue «cancelada» (no se reescribe a hecha)", t["estado"] == "cancelada",
                  t["estado"])
        comprueba("y no genera la siguiente de la serie",
                  not t.get("siguiente_id") and len(tareas.listar()) == antes,
                  "%s · %d tareas" % (t.get("siguiente_id"), len(tareas.listar())))
    finally:
        plan.parar()
        plan.join(timeout=15)
        servidor.parar()
        canal.cerrar()

    if mal:
        print("\n   MAL: %d comprobaciones" % len(mal))
        return False
    print("\n   BIEN: parar y cancelar")
    return True


if __name__ == "__main__":
    sys.exit(0 if corre() else 1)
