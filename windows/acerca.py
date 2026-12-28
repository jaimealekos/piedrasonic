"""«Acerca de»: qué versión es, quién la ha hecho y dónde está su código.

La abre el título de la ventana. La marca hace de retícula: debajo, la franja de
la carta de ajuste de su tele; los rótulos caen bajo la tele y los datos, bajo
las letras. Al abrirse da una pasada de la animación del título.
"""
import os
import tkinter as tk
import webbrowser

import customtkinter as ctk
from PIL import Image

import theme
from theme import C, font
from titulo_animado import TituloAnimado

VERSION = "1.0.0"
REPOSITORIO = "https://github.com/jaimealekos/piedrasonic"

ANCHO_MARCA = 640                 # sin escalar, como todo lo de CustomTkinter
AIRE = 40                         # margen alrededor de la marca
ALTO_CARTA = 18
# Los de la pantalla de la tele, de noche (`marcas/titulo.svg`).
COLOR_CARTA = "#2f9bff"
TONOS_CARTA = ((.95, .78, .6, .44, .3, .16), (.12, .28, .46, .64, .82, 1))


def carta_ajuste(ancho, alto, fondo):
    """La franja: seis tonos que bajan y, debajo, seis que suben."""
    img = Image.new("RGB", (ancho, alto), fondo)
    filas = ((0, round(alto * 7 / 12)), (round(alto * 8 / 12), alto))
    for (arriba, abajo), tonos in zip(filas, TONOS_CARTA):
        for i, tono in enumerate(tonos):
            img.paste(theme.mezcla(fondo, COLOR_CARTA, tono),
                      (round(ancho * i / len(tonos)), arriba,
                       round(ancho * (i + 1) / len(tonos)), abajo))
    return img


def _pon_marca(win, marcas, escala):
    """El título en grande, animado; devuelve (animación, ancho de su tele)."""
    with Image.open(os.path.join(marcas, "titulo.png")) as img:
        img.load()
    alto = round(ANCHO_MARCA * img.height / img.width)
    titulo = ctk.CTkLabel(win, text="", image=ctk.CTkImage(
        img, size=(ANCHO_MARCA, alto)))
    titulo.pack(padx=AIRE, pady=(AIRE, 0))
    animado = TituloAnimado(
        titulo, marcas, C["surface"],
        lambda: (round(ANCHO_MARCA * escala), round(alto * escala)))
    return animado, round(ANCHO_MARCA * animado.fraccion_tele())


def _pon_datos(win, nombre, tele, escala):
    datos = ctk.CTkFrame(win, fg_color="transparent")
    datos.pack(fill=tk.X, padx=AIRE, pady=(0, AIRE))
    # `columnconfigure` es de Tk y va en píxeles; CustomTkinter no lo escala.
    datos.columnconfigure(0, minsize=round(tele * escala))
    datos.columnconfigure(1, weight=1)

    def pon(fila, texto, letra, color, arriba=0, columna=1):
        rotulo = ctk.CTkLabel(datos, text=texto, font=letra, text_color=color,
                              height=22, anchor="w")
        rotulo.grid(row=fila, column=columna, sticky="nw", pady=(arriba, 0))
        return rotulo

    pon(0, "%s %s" % (nombre, VERSION), font(13, "bold"), C["text"])
    pon(1, "Créditos", font(12), C["muted"], 20, columna=0)
    pon(1, "Jaime Alekos Miralles", font(13, "bold"), C["text"], 20)
    pon(2, "Idea, diseño y dirección", font(13), C["text"])
    pon(3, "Código", font(12), C["muted"], 20, columna=0)
    enlace = pon(3, REPOSITORIO, font(13), C["accent_hi"], 20)
    enlace.configure(cursor="hand2")
    enlace.bind("<Button-1>", lambda _e: webbrowser.open(REPOSITORIO))


def abre(parent, marcas, icono=None):
    """Abre la ventana centrada sobre `parent` y la devuelve.

    `marcas` es la carpeta del dibujo del título. El nombre sale del título de
    `parent`, que es distinto en cada versión del programa.
    """
    nombre = parent.title()
    win = ctk.CTkToplevel(parent)
    win.attributes("-alpha", 0.0)          # no se enseña hasta estar montada
    win.title("Acerca de " + nombre)
    win.configure(fg_color=C["surface"])
    win.resizable(False, False)
    win.transient(parent)

    escala = ctk.ScalingTracker.get_widget_scaling(win)
    animado, tele = _pon_marca(win, marcas, escala)
    franja = carta_ajuste(round(ANCHO_MARCA * escala), round(ALTO_CARTA * escala),
                          C["surface"])
    ctk.CTkLabel(win, text="", height=ALTO_CARTA, image=ctk.CTkImage(
        franja, size=(ANCHO_MARCA, ALTO_CARTA))).pack(padx=AIRE, pady=(24, 20))
    _pon_datos(win, nombre, tele, escala)

    win.update_idletasks()
    ancho, alto = win.winfo_reqwidth(), win.winfo_reqheight()
    x = parent.winfo_x() + (parent.winfo_width() - ancho) // 2
    y = parent.winfo_y() + (parent.winfo_height() - alto) // 2
    # Solo la posición: el tamaño lo piden los datos.
    win.geometry("+%d+%d" % (x, max(0, y)))

    def cierra(_e=None):
        win.destroy()
        parent.focus_set()

    def ensena():
        if not win.winfo_exists():
            return
        if icono:
            win.iconbitmap(icono)
        win.attributes("-alpha", 1.0)
        win.grab_set()
        win.focus_set()
        animado.pasada()

    win.bind("<Escape>", cierra)
    win.protocol("WM_DELETE_WINDOW", cierra)
    # CustomTkinter pone su propio icono y su barra oscura a los 200 ms.
    win.after(250, ensena)
    return win
