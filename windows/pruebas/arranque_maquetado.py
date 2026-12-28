"""La ventana sale ya maquetada y no se mueve mientras carga la lista.

    python pruebas\\arranque_maquetado.py

Al arrancar se veía la ventana en blanco, el título encogiendo y, con cada
texto de «Cargando la lista…», la columna de canales ensanchándose y empujando
el título y el vídeo. Aquí se apunta cada cambio de sitio o de tamaño de las
piezas grandes desde que se crea la ventana hasta que la lista está entera, y
no puede haber ninguno. Con un panel Xtream falso y fuera de la pantalla.
"""
import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from interfaz import PanelFalso                     # noqa: E402

PIEZAS = ("titulo", "cat_col", "ch_col", "vid_col", "sync_lbl", "_zona_prog",
          "_tw", "cat_holder")
# Más larga que la columna: el aviso real de una lista incompleta.
AVISO_LARGO = "⚠  Lista incompleta · 1778 canales · falló una, otra y otra más"
MAL = []


def comprueba(que, cond):
    print("   %-56s %s" % (que, "bien" if cond else "MAL"))
    if not cond:
        MAL.append(que)


def sitio(w):
    return w.winfo_x(), w.winfo_y(), w.winfo_width(), w.winfo_height()


def corre(a, seg, cond=lambda: False):
    fin = time.time() + seg
    while time.time() < fin and not cond():
        a.update()
        time.sleep(0.01)


def main():
    import settings
    tmp = tempfile.mkdtemp(prefix="piedrasonic-maqueta-")
    settings.CONFIG_PATH = os.path.join(tmp, "config.json")
    import iptv_player as app
    app.APP_DIR = tmp
    app.CACHE_PATH = os.path.join(tmp, "cache.json")
    app.LiveApp._autoplay = lambda self: None          # aquí no se ve vídeo
    app.LiveApp._geometria_visible = lambda self, g: "1500x620+-6000+300"

    srv = ThreadingHTTPServer(("127.0.0.1", 0), PanelFalso)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    settings.save_config({
        "server": "http://127.0.0.1:%d" % srv.server_address[1],
        "username": "u", "password": "p", "load_on_start": True})

    a = app.LiveApp()
    antes = {p: sitio(getattr(a, p)) for p in PIEZAS}
    ventana = a.winfo_width(), a.winfo_height()
    movidas = []

    def apunta(_e, pieza):
        ahora = sitio(getattr(a, pieza))
        if ahora != antes[pieza]:
            movidas.append((pieza, antes[pieza], ahora))

    for p in PIEZAS:
        getattr(a, p).bind("<Configure>", lambda e, p=p: apunta(e, p), add="+")

    print("\n=== carga entera de la lista ===")
    corre(a, 15, lambda: a.by_id and not a._loading)
    corre(a, 1.2)          # aquí llegaba el cambio de tamaño de la ventana
    comprueba("la lista ha cargado", bool(a.by_id))
    for m in movidas:
        print("      %s: %s -> %s" % m)
    comprueba("ninguna pieza se ha movido", not movidas)
    comprueba("la ventana no ha cambiado de tamaño",
              (a.winfo_width(), a.winfo_height()) == ventana)

    print("\n=== un aviso que no cabe en una línea ===")
    a._sync(AVISO_LARGO, "warn")
    corre(a, 0.3)
    comprueba("la columna no se ensancha", sitio(a.ch_col) == antes["ch_col"])
    comprueba("el vídeo no se mueve", sitio(a.vid_col) == antes["vid_col"])

    print("\n=== la barra de carga se retira aunque la ventana no se vea ===")
    a._progreso(0.0)
    a.withdraw()
    a.update()
    a._progreso(None)
    comprueba("no queda colocada", not a.prog.winfo_manager())

    a._on_close()
    srv.shutdown()
    shutil.rmtree(tmp, ignore_errors=True)
    print("\n--- " + ("MAL: " + "; ".join(MAL) if MAL else "BIEN"))
    return 1 if MAL else 0


if __name__ == "__main__":
    sys.exit(main())
