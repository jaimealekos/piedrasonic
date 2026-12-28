"""Prueba de medidas: las barras del reproductor con la escala de Windows y la
ventana que se guardó en otro PC.

    python pruebas\\geometria.py

1. **Las barras.** Tenían el alto fijo y CustomTkinter agranda los botones con
   la escala: al 125 %, al poner un canal con catch-up la segunda fila no cabía
   y los controles salían cortados por abajo.
2. **La ventana.** Una `window_geometry` traída de un PC con otra resolución o
   escala abría la ventana medio fuera de la pantalla.

No hace falta ni servidor ni vídeo.
"""
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import customtkinter as ctk                        # noqa: E402
import iptv_player as app                          # noqa: E402
from player import VlcPlayer                       # noqa: E402

mal = []


def comprueba(que, cond):
    print("   %-56s %s" % (que, "bien" if cond else "MAL"))
    if not cond:
        mal.append(que)


def barras():
    print("\n=== las barras, a varias escalas ===")
    root = ctk.CTk()
    root.geometry("900x500+-4000+-4000")       # fuera de pantalla
    pl = VlcPlayer(root, request_fullscreen=lambda: None)
    pl.pack(fill="both", expand=True)
    ctk.CTkButton(pl.actions, text="-1h", height=28).pack(side="left")
    for esc in (1.0, 1.25, 1.5, 1.75, 2.0):
        ctk.set_widget_scaling(esc)
        for con_archivo in (False, True, False):
            pl.enable_actions(con_archivo)
            root.update()
            *_, arriba, abajo = pl._geom()
            cabe = (abajo >= pl.bottom.inner.winfo_reqheight()
                    and arriba >= pl.top.inner.winfo_reqheight())
            comprueba("al %d %%, %s catch-up" % (
                esc * 100, "con" if con_archivo else "sin"), cabe)
    ctk.set_widget_scaling(1.0)
    pl.release()
    root.destroy()


def ventana():
    print("\n=== la ventana guardada en otro PC ===")
    pantalla = (0, 0, 2880, 1704)              # 2880x1800 menos la barra
    titulo = 56
    casos = [
        ("la que ya cabe no se toca",
         (1800, 1120, 100, 50), pantalla, (1800, 1120, 100, 50)),
        ("mayor que la pantalla y con la mitad fuera",
         (3000, 1120, 1485, 202), pantalla, (2880, 1120, 0, 202)),
        ("cortada por abajo",
         (1800, 1120, 100, 1500), pantalla, (1800, 1120, 100, 528)),
        ("con la barra de título por encima del borde",
         (1800, 1120, 100, -300), pantalla, (1800, 1120, 100, 0)),
        ("en un monitor a la izquierda se queda en él",
         (1200, 700, -1800, 40), (-1920, 0, 0, 1040), (1200, 700, -1800, 40)),
    ]
    for que, antes, area, despues in casos:
        comprueba(que, app.encaja(antes, area, titulo) == despues)


def geometria_guardada():
    """Lo mismo, con la geometría como la guarda la aplicación: ancho y alto
    lógicos, x e y en píxeles."""
    print("\n=== de la geometría guardada a la que se pone ===")

    class Ventana(app.LiveApp):
        def __init__(self):                    # sin levantar la aplicación
            pass

        def _area_trabajo(self, g, esc):
            return 0, 0, 2880, 1704

    v = Ventana()
    original = ctk.ScalingTracker.get_window_scaling
    casos = [
        ("al 175 %, traída de una pantalla mayor", 1.75,
         "1714x640+1485+202", "1645x640+-14+202"),
        ("la que cabe sale igual, sin redondeos", 1.25,
         "1041x641+100+50", "1041x641+100+50"),
        ("pegada a la izquierda se queda donde está", 1.0,
         "1200x700+-8+0", "1200x700+-8+0"),
        ("sin posición, la elige el sistema", 1.0, "2335x975", "2335x975"),
    ]
    try:
        for que, esc, antes, despues in casos:
            ctk.ScalingTracker.get_window_scaling = lambda _v, e=esc: e
            comprueba(que, v._geometria_visible(antes) == despues)
    finally:
        ctk.ScalingTracker.get_window_scaling = original


def main():
    barras()
    ventana()
    geometria_guardada()
    print("\n--- %s" % ("BIEN" if not mal else "MAL: " + "; ".join(mal)))
    return 0 if not mal else 1


if __name__ == "__main__":
    sys.exit(main())
