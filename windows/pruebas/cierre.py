"""Cerrar el programa no puede colgarse, ni estropear lo que se esta grabando.

    python pruebas\\cierre.py            # todos los casos
    python pruebas\\cierre.py grabando   # solo uno

VLC pinta en una ventana hija de la nuestra y su `stop()` espera a que la
atendamos: llamado desde el hilo de Tk se quedaban esperando el uno al otro y
la ventana se congelaba. Se cierra viendo un canal, grabando, y en mitad de una
reconexion. Hace falta `ffmpeg`/`ffprobe` en el PATH.
"""
import os
import sys
import tempfile
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import customtkinter as ctk                        # noqa: E402
from canal_falso import CanalFalso, haz_fuente     # noqa: E402
from graba_con_cortes import mide                  # noqa: E402
from player import VlcPlayer, VLC_OK, VLC_ERR      # noqa: E402

CASOS = ("viendo", "grabando", "reconectando")


def deja_correr(root, segundos, hasta=None):
    fin = time.monotonic() + segundos
    while time.monotonic() < fin and not (hasta and hasta()):
        root.update()
        time.sleep(0.05)


def corre(caso):
    mal = []
    # el apostrofo va a proposito: la cadena de salida de VLC usa comillas simples
    with tempfile.TemporaryDirectory(prefix="piedrasonic-l'cierre-") as dest:
        canal = CanalFalso(di=lambda m: None)
        root = ctk.CTk()
        root.geometry("640x400+-4000+-4000")
        pl = VlcPlayer(root, record_dir=dest, network_caching=1000)
        pl.pack(fill="both", expand=True)
        root.update()
        pl.play(canal.url, "Canal de pruebas", True)
        deja_correr(root, 20, lambda: pl.mp.get_time() > 1000)
        if not pl.mp.get_time() > 1000:
            mal.append("el canal no llegó a sonar")
        if caso == "grabando":
            pl.toggle_record()
            deja_correr(root, 12)
        elif caso == "reconectando":
            canal.cortar()
            deja_correr(root, 15, lambda: bool(pl._recon_at))
        ini = time.monotonic()
        suelto = pl.release()
        tarda = time.monotonic() - ini
        print("   %s: VLC suelto=%s en %.2f s" % (caso, suelto, tarda))
        if not suelto:
            mal.append("VLC no soltó al cerrar")
        root.destroy()
        canal.cerrar()
        ficheros = [f for f in os.listdir(dest) if f.endswith(".ts")]
        if caso == "grabando":
            m = mide(os.path.join(dest, ficheros[0])) if ficheros else {"dura": 0, "quejas": 0}
            print("   grabado: %.1f s, %d quejas" % (m["dura"], m["quejas"]))
            if m["dura"] < 5 or m["quejas"] > 50:
                mal.append("la grabación no quedó entera")
        elif ficheros:
            mal.append("quedó un fichero sin haber grabado")
    return mal


if __name__ == "__main__":
    if not VLC_OK:
        sys.exit("no se puede cargar VLC: %s" % VLC_ERR)
    haz_fuente()
    mal = []
    for caso in sys.argv[1:] or CASOS:
        mal += ["%s: %s" % (caso, m) for m in corre(caso)]
    for m in mal:
        print("MAL: " + m)
    print("BIEN: cierre" if not mal else "FALLA: cierre")
    os._exit(1 if mal else 0)
