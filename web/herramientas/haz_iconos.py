"""Genera los PNG de la PWA (192 y 512) con la misma tele que `icono.svg`.

Los navegadores instalan la aplicación con un PNG, no con el SVG, así que
hacen falta los dos. Se dibujan con Pillow —que NO es dependencia del
programa: esto se ejecuta una vez a mano y los PNG se commitean— con la
misma geometría que el SVG, en una caja de 256 escalada.

    python herramientas/haz_iconos.py
"""
import os

from PIL import Image, ImageDraw

AQUI = os.path.dirname(os.path.abspath(__file__))
DESTINO = os.path.join(os.path.dirname(AQUI), "psr", "web", "estatico")

CREAM = (226, 208, 170, 255)
CREAM_D = (169, 150, 112, 255)
SCREEN = (10, 12, 14, 255)
DARK = (40, 34, 30, 255)
RED = (223, 78, 68, 255)
KNOB = (74, 66, 60, 255)
BARS = [(236, 236, 236), (232, 220, 60), (48, 200, 214), (62, 190, 92),
        (200, 72, 180), (210, 60, 60), (52, 82, 202)]
GREYS = [(20, 20, 20), (70, 70, 70), (120, 120, 120), (170, 170, 170),
         (210, 210, 210), (240, 240, 240)]


def dibuja(tamano, ss=4):
    """La tele en `tamano` píxeles, dibujada a `ss` aumentos y reducida.

    Los iconos de PWA se recortan a un círculo o a un cuadrado redondeado en
    Android ("maskable"): por eso el fondo es el negro de la aplicación y la
    tele va al 80 % de la caja, para que no le corten las antenas.
    """
    S = 256 * ss
    img = Image.new("RGBA", (S, S), (11, 11, 13, 255))
    d = ImageDraw.Draw(img)

    def s(v):
        # 80 % centrado: la zona segura de un icono enmascarable.
        return int(round((v * 0.8 + 25.6) * ss))

    # Antenas.
    for fin in ((74, 20), (196, 26)):
        d.line([(s(130), s(92)), (s(fin[0]), s(fin[1]))], fill=DARK, width=s(9) - s(0))
        d.ellipse([s(fin[0] - 9), s(fin[1] - 9), s(fin[0] + 9), s(fin[1] + 9)], fill=DARK)
    d.ellipse([s(130 - 4), s(92 - 4), s(130 + 4), s(92 + 4)], fill=DARK)

    # Cuerpo y bisel.
    d.rounded_rectangle([s(24), s(84), s(232), s(224)], radius=s(26) - s(0),
                        fill=CREAM, outline=CREAM_D, width=max(1, s(4) - s(0)))
    d.rounded_rectangle([s(42), s(100), s(186), s(208)], radius=s(18) - s(0), fill=DARK)

    # Pantalla: carta de ajuste recortada a las esquinas redondas.
    x0, y0, x1, y1 = s(50), s(108), s(178), s(200)
    pantalla = Image.new("RGBA", (x1 - x0, y1 - y0), SCREEN)
    pd = ImageDraw.Draw(pantalla)
    w, h = pantalla.size
    banda = int(h * 61 / 92)
    bw = w / len(BARS)
    for i, c in enumerate(BARS):
        pd.rectangle([int(i * bw), 0, int((i + 1) * bw), banda], fill=c + (255,))
    gw = w / len(GREYS)
    for i, c in enumerate(GREYS):
        pd.rectangle([int(i * gw), banda, int((i + 1) * gw), h], fill=c + (255,))
    cx, cy, r = w // 2, banda // 2, int(banda * 0.41)
    pd.ellipse([cx - r, cy - r, cx + r, cy + r], outline=(245, 245, 245, 230),
               width=max(1, int(2.5 * ss * 0.8)))
    pd.line([(cx - r, cy), (cx + r, cy)], fill=(245, 245, 245, 115), width=max(1, ss))
    pd.line([(cx, cy - r), (cx, cy + r)], fill=(245, 245, 245, 115), width=max(1, ss))
    for yy in range(0, h, int(8 * ss * 0.8)):
        pd.line([(0, yy), (w, yy)], fill=(0, 0, 0, 46), width=max(1, ss // 2))
    mascara = Image.new("L", pantalla.size, 0)
    ImageDraw.Draw(mascara).rounded_rectangle([0, 0, w - 1, h - 1],
                                              radius=s(12) - s(0), fill=255)
    img.paste(pantalla, (x0, y0), mascara)

    # Diales, rejilla y piloto.
    for cy in (127, 159):
        d.ellipse([s(198), s(cy - 11), s(220), s(cy + 11)], fill=KNOB,
                  outline=DARK, width=max(1, s(2) - s(0)))
    for gy in range(120, 172, 8):
        d.line([(s(223), s(gy)), (s(227), s(gy))], fill=CREAM_D, width=max(1, s(3) - s(0)))
    d.ellipse([s(209 - 4.5), s(190 - 4.5), s(209 + 4.5), s(190 + 4.5)], fill=RED)

    # Patas.
    d.line([(s(70), s(224)), (s(58), s(240))], fill=DARK, width=s(8) - s(0))
    d.line([(s(186), s(224)), (s(198), s(240))], fill=DARK, width=s(8) - s(0))

    return img.resize((tamano, tamano), Image.LANCZOS)


if __name__ == "__main__":
    for t in (192, 512):
        ruta = os.path.join(DESTINO, "icono-%d.png" % t)
        dibuja(t).save(ruta)
        print("escrito", ruta)
