"""Prueba de la grabación con cortes contra el grabador real.

Levanta un canal falso, crea una tarea y la deja grabar mientras el servidor se
corta y vuelve. Al final mide el fichero resultante.

Escenarios:
    cortes      el servidor cuelga dos veces            -> un fichero, dos huecos
    atasco      el flujo se calla                       -> un fichero, un hueco
    formato     vuelve con otros códecs                 -> dos ficheros, sanos
    sencilla    sin cortes                              -> un fichero

Uso:
    python pruebas\\graba_con_cortes.py [sencilla|cortes|atasco|formato]
"""
import json
import os
import subprocess
import sys
import threading
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from pruebas.canal_falso import CanalFalso, haz_fuente, haz_fuente_otra  # noqa
from psr.config import Config  # noqa
from psr.registro import configurar  # noqa
from psr.tareas import AlmacenTareas  # noqa
from psr.planificador import Planificador  # noqa
from psr.catalogo import Catalogo  # noqa
from psr.epg import EPG  # noqa


def di(t0, msg):
    print("  [%5.1f s] %s" % (time.monotonic() - t0, msg), flush=True)


def mide(path):
    fmt = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-of", "json", path],
        capture_output=True, text=True).stdout or "{}").get("format", {})
    ts = [float(x) for x in subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "packet=pts_time", "-of", "csv=p=0", path],
        capture_output=True, text=True).stdout.replace(",", " ").split()]
    saltos = [(ts[i - 1], ts[i]) for i in range(1, len(ts))
              if ts[i] - ts[i - 1] > 0.5 or ts[i] - ts[i - 1] < -0.1]
    quejas = len([l for l in subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-f", "null", "-"],
        capture_output=True, text=True).stderr.splitlines() if l.strip()])
    return {
        "bytes": int(fmt.get("size", 0) or 0),
        "dura": float(fmt.get("duration", 0) or 0),
        "pts": (ts[0], ts[-1]) if ts else (0, 0),
        "saltos": saltos,
        "quejas": quejas,
    }


def cuenta(m, mal, tope_quejas=50):
    print("      %d bytes · dura %.1f s · sellos de tiempo de %.1f a %.1f · %d quejas"
          % (m["bytes"], m["dura"], m["pts"][0], m["pts"][1], m["quejas"]))
    for a, b in m["saltos"]:
        print("      hueco: de %.1f a %.1f s  (%+.1f)" % (a, b, b - a))
    if m["pts"][1] < m["pts"][0]:
        mal.append("los sellos de tiempo van hacia atrás")
    if any(b < a for a, b in m["saltos"]):
        mal.append("hay un salto hacia atrás en los sellos de tiempo")
    if m["quejas"] > tope_quejas:
        mal.append("%d quejas del decodificador (tope %d)" % (m["quejas"], tope_quejas))


def espera_tarea(tareas, tid, timeout=60):
    fin = time.monotonic() + timeout
    while time.monotonic() < fin:
        t = tareas.obtener(tid)
        if t["estado"] in ("hecha", "parcial", "fallida"):
            return t
        time.sleep(0.5)
    return tareas.obtener(tid)


def monta_escenario(esc, canal):
    t0 = time.monotonic()
    if esc == "cortes":
        def reloj():
            while time.monotonic() - t0 < 3:
                time.sleep(0.2)
            di(t0, "CORTE 1")
            canal.cortar()
            time.sleep(2)
            di(t0, "vuelve")
            canal.seguir()
            time.sleep(4)
            di(t0, "CORTE 2")
            canal.cortar()
            time.sleep(2)
            di(t0, "vuelve")
            canal.seguir()
        return reloj
    if esc == "atasco":
        # El atasco llega con la grabación ya en marcha (10 s), no recién
        # arrancada: así el fichero tiene contenido a los dos lados y el hueco
        # se puede medir. Si el canal se calla mientras ffmpeg todavía está
        # sondeando la entrada, no llega a escribirse nada antes del corte y no
        # hay hueco que ver, solo un fichero que empieza más tarde.
        def reloj():
            time.sleep(10)
            di(t0, "ATASCO (25 s)")
            canal.atascar()
            time.sleep(25)
            di(t0, "vuelve")
            canal.seguir()
        return reloj
    if esc == "tarde":
        # El canal no responde al principio. No es un corte: es que la
        # grabación no ha empezado. Veinte segundos dan para tres o cuatro
        # intentos, que es lo que hace falta para ver el aviso de «no conecta».
        canal.cortar()

        def reloj():
            time.sleep(20)
            di(t0, "el canal por fin responde")
            canal.seguir()
        return reloj
    if esc == "formato":
        otra = haz_fuente_otra()

        def reloj():
            time.sleep(3)
            di(t0, "CORTE")
            canal.cortar()
            time.sleep(1)
            di(t0, "cambio de códecs")
            canal.cambiar_formato(otra)
            time.sleep(1)
            di(t0, "vuelve con otros códecs")
            canal.seguir()
        return reloj
    return lambda: None


def corre(esc):
    print("\n=== %s ===" % esc, flush=True)
    base = os.path.join(AQUI, "grabado", esc)
    os.makedirs(base, exist_ok=True)
    for f in os.listdir(base):
        camino = os.path.join(base, f)
        if os.path.isfile(camino):
            os.remove(camino)

    datos = os.path.join(base, "datos")
    cfg = Config(datos)
    log = configurar(cfg.registro_path)
    log.setLevel("WARNING")  # en la prueba, menos ruido

    tareas = AlmacenTareas(cfg.tareas_path, log, cfg)
    catalogo = Catalogo(cfg, log)
    epg = EPG(cfg, log, catalogo=catalogo)
    plan = Planificador(cfg, tareas, catalogo, log)

    canal = CanalFalso(puerto=0, di=lambda m: di(time.monotonic(), m))
    if esc == "formato":
        haz_fuente_otra()

    # Configurar el panel con la URL del canal falso.
    cfg.set("panel", {
        "url": f"http://127.0.0.1:{canal.puerto}",
        "usuario": canal.usuario,
        "contrasena": canal.clave,
        "user_agent": "VLC/3.0.20 LibVLC/3.0.20",
        "formato": "m3u8"
    })
    cfg.guardar()

    ahora = time.time()
    duracion_tarea = 55 if esc == "atasco" else (45 if esc == "tarde" else 18)
    t = tareas.crear(123, "Canal de pruebas", "TEST", "Prueba", ahora - 1, ahora + duracion_tarea)
    tareas.actualizar(t["id"], fichero=os.path.join(base, t["id"] + ".part"))

    hilo_escenario = threading.Thread(target=monta_escenario(esc, canal))
    hilo_escenario.daemon = True

    plan.start()
    hilo_escenario.start()

    t2 = espera_tarea(tareas, t["id"], timeout=80)
    plan.parar()
    plan.join(timeout=15)
    canal.cerrar()
    hilo_escenario.join(timeout=2)

    # Veredicto
    mal = []
    ficheros = sorted([f for f in os.listdir(base) if f.endswith(".ts")])
    print("   ficheros: %s" % (", ".join(ficheros) or "ninguno"))
    esperados = {"sencilla": (1, 0), "cortes": (1, 2), "atasco": (1, 1),
                 "formato": (2, None), "tarde": (1, 0)}
    quiere_f, quiere_h = esperados[esc]
    if len(ficheros) != quiere_f:
        mal.append("esperaba %d fichero(s) y hay %d" % (quiere_f, len(ficheros)))
    for i, f in enumerate(ficheros):
        m = mide(os.path.join(base, f))
        cuenta(m, mal, 1000 if (esc == "formato" and i == 0) else 50)
        if quiere_h is not None and len(ficheros) == 1 and len(m["saltos"]) != quiere_h:
            mal.append("esperaba %d hueco(s) y hay %d" % (quiere_h, len(m["saltos"])))
    if canal.max_abiertas > 1:
        mal.append("hubo %d conexiones abiertas a la vez" % canal.max_abiertas)

    print("   estado: %s · bytes: %s · intentos: %s" % (
        t2["estado"], t2.get("bytes"), t2.get("intentos")))

    if esc == "tarde":
        # Lo que se comprueba aquí es que un arranque tardío NO se cuenta como
        # cortes y que el fichero empieza en cero: pintar veinte segundos de
        # vacío al principio era el fallo de verdad, porque no se puede quitar
        # después.
        print("   primer_byte_ts: %s · intentos_arranque: %s · cortes: %d" % (
            t2.get("primer_byte_ts"), t2.get("intentos_arranque"),
            len(t2.get("cortes") or [])))
        if not t2.get("primer_byte_ts"):
            mal.append("no apuntó cuándo llegó la primera imagen")
        if not t2.get("intentos_arranque"):
            mal.append("no apuntó cuántos intentos costó arrancar")
        if t2.get("cortes"):
            mal.append("apuntó %d corte(s) de un canal que solo tardó en arrancar"
                       % len(t2["cortes"]))
        if ficheros:
            m = mide(os.path.join(base, ficheros[0]))
            inicio = m["pts"][0]
            if inicio > 5:
                mal.append("el fichero empieza en el segundo %.1f: se ha colado "
                           "la espera dentro de la grabación" % inicio)
            else:
                print("   el fichero empieza en %.1f s (bien: sin la espera)" % inicio)

    if mal:
        print("   MAL:")
        for m in mal:
            print("      - %s" % m)
        return False
    print("   BIEN")
    return True


if __name__ == "__main__":
    haz_fuente()
    cuales = sys.argv[1:] or ["sencilla", "cortes", "atasco", "formato", "tarde"]
    resultados = {c: corre(c) for c in cuales}
    print("\n--- resumen")
    for c, ok in resultados.items():
        print("   %-10s %s" % (c, "bien" if ok else "MAL"))
    sys.exit(0 if all(resultados.values()) else 1)
