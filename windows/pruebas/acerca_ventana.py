"""El clic en el título abre «Acerca de» sin mover nada de la ventana.

    python pruebas\\acerca_ventana.py [carpeta para una captura]

Con el programa de verdad, sin cuenta y fuera de la pantalla: el clic abre una
sola ventana aunque se insista, da una pasada de la animación que termina sola,
y Escape la cierra. Con una carpeta, guarda ahí la foto de la ventana.
"""
import os
import re
import shutil
import sys
import tempfile
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

PIEZAS = ("titulo", "cat_col", "ch_col", "vid_col")
MAL = []


def comprueba(que, cond):
    print("   %-56s %s" % (que, "bien" if cond else "MAL"))
    if not cond:
        MAL.append(que)


def corre(a, seg, cond=lambda: False):
    fin = time.time() + seg
    while time.time() < fin and not cond():
        a.update()
        time.sleep(0.01)


def sitios(a):
    return [(w.winfo_x(), w.winfo_y(), w.winfo_width(), w.winfo_height())
            for w in (getattr(a, p) for p in PIEZAS)]


def foto(win, ruta):
    """PrintWindow: vale aunque la ventana esté fuera de la pantalla."""
    import ctypes
    from PIL import Image
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    for f in (u.GetDC, g.CreateCompatibleDC, g.CreateCompatibleBitmap):
        f.restype = ctypes.c_void_p
    hwnd = ctypes.c_void_p(win.winfo_id())
    an, al = win.winfo_width(), win.winfo_height()
    dc = ctypes.c_void_p(u.GetDC(None))
    mem = ctypes.c_void_p(g.CreateCompatibleDC(dc))
    bmp = ctypes.c_void_p(g.CreateCompatibleBitmap(dc, an, al))
    g.SelectObject(mem, bmp)
    u.PrintWindow(hwnd, mem, 2)
    cab = (ctypes.c_uint32 * 10)(40, an, (-al) & 0xffffffff, 1 | 32 << 16)
    buf = ctypes.create_string_buffer(an * al * 4)
    g.GetDIBits(mem, bmp, 0, al, buf, cab, 0)
    g.DeleteObject(bmp)
    g.DeleteDC(mem)
    u.ReleaseDC(None, dc)
    Image.frombuffer("RGB", (an, al), buf, "raw", "BGRX", 0, 1).save(ruta)


def main():
    import settings
    tmp = tempfile.mkdtemp(prefix="piedrasonic-acerca-")
    settings.CONFIG_PATH = os.path.join(tmp, "config.json")
    import iptv_player as app
    app.APP_DIR = tmp
    app.CACHE_PATH = os.path.join(tmp, "cache.json")
    app.LiveApp._autoplay = lambda self: None
    app.LiveApp._geometria_visible = lambda self, g: "1500x800+-6000+300"
    # Sin servidor al que llegar: aquí no se carga ninguna lista.
    settings.save_config({"server": "http://127.0.0.1:9", "username": "u",
                          "password": "p", "load_on_start": False})
    import titulo_animado
    titulo_animado.posicion_puntero = lambda: (-1, -1)     # el ratón, lejos
    titulo_animado.animaciones_activadas = lambda: True

    a = app.LiveApp()
    fallos = []
    a.report_callback_exception = lambda t, v, _tb: fallos.append("%s: %s" % (t.__name__, v))
    corre(a, 0.5)
    antes = sitios(a)

    a.titulo_lbl._label.event_generate("<Button-1>", x=20, y=10)
    corre(a, 3, lambda: a._acerca is not None and
          float(a._acerca.attributes("-alpha")) == 1.0)
    win = a._acerca
    comprueba("el clic en el título abre la ventana",
              win is not None and win.winfo_viewable())
    if win is not None:
        comprueba("lleva el nombre del programa", a.title() in win.title())
        hueco = (win.winfo_rootx() - a.winfo_rootx(),
                 a.winfo_rootx() + a.winfo_width()
                 - win.winfo_rootx() - win.winfo_width())
        comprueba("queda centrada", abs(hueco[0] - hueco[1]) <= 2)
        tam = win.winfo_width(), win.winfo_height()
        a.abre_acerca()
        comprueba("insistir no abre otra", a._acerca is win)
        corre(a, 2)
        if len(sys.argv) > 1:
            foto(win, os.path.join(sys.argv[1], "acerca_viva.png"))
        corre(a, 3.5)
        if len(sys.argv) > 1:
            foto(win, os.path.join(sys.argv[1], "acerca_quieta.png"))
        comprueba("no cambia de tamaño con la animación",
                  tam == (win.winfo_width(), win.winfo_height()))
        if win.focus_displayof() is not None:
            win.event_generate("<Escape>")
        else:
            # Tk tira las teclas si otra aplicación tiene el foco, y no se le va
            # a quitar: se llama a lo que hay enlazado a Escape.
            win.tk.eval(re.sub(r"%\S", "0", win.bind("<Escape>")))
        corre(a, 0.3)
        comprueba("Escape la cierra", not win.winfo_exists())
    comprueba("la ventana principal no se mueve", sitios(a) == antes)
    comprueba("sin errores de Tk %s" % "; ".join(fallos), not fallos)

    a._on_close()
    shutil.rmtree(tmp, ignore_errors=True)
    print("\n--- " + ("MAL: " + "; ".join(MAL) if MAL else "BIEN"))
    return 1 if MAL else 0


if __name__ == "__main__":
    sys.exit(main())
