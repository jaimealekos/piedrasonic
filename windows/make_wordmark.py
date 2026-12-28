"""Genera el letrero animado del README: docs/assets/wordmark*.svg.

    python make_wordmark.py

Parte de `marcas/titulo.svg` y repite con @keyframes la escena de
`marcas/titulo.js`: la carta de ajuste se cierra en un punto, la piedra cae, sus
ondas la vuelven a dibujar y llenan el nombre de nieve; la nieve se aplasta en
una raya y vuelve al altavoz. GitHub enseña el SVG como una imagen, sin guiones
ni puntero: por eso la escena va sola, una vez en cada ciclo.
"""
import math
import os
import random
import re

APP = os.path.dirname(os.path.abspath(__file__))
SALIDA = os.path.join(os.path.dirname(APP), "docs", "assets")

ANCHO = 7344.3
LETRAS_X = 1091.3                   # donde acaba la tele y empieza el nombre
EJE_Y = -264                        # la raya en la que se recoge la nieve
CX, CY = 122, 106                   # centro del tubo, en unidades de la tele
CICLO = 12.0                        # s entre pasada y pasada
GOLPE = .86                         # s: la piedra toca la pantalla
RECOGE = 2.9                        # s: la nieve empieza a aplastarse
APLASTADA = RECOGE + .34
RECOGIDA = RECOGE + .78
FIN = RECOGE + 1.2
GRANO = 20                          # alto del grano de nieve
COLUMNAS, FILAS = 56, 46            # tamaño de la tesela de nieve
CUADROS = 15                        # cuadros de nieve por segundo

MODOS = {
    "wordmark.svg": dict(gris="#5b6675", tubo="#e3efff", carta="#0a6cf0", vivo="#0a7bff",
                         luz="#ffffff", nieve=("#0b3f8c", "#0a6cf0", "#5ba6ff", "#b9d8ff")),
    "wordmark-dark.svg": dict(gris="#8f95a3", tubo="#03152b", carta="#2f9bff", vivo="#1f93ff",
                              luz="#d6ebff", nieve=("#0a2f5e", "#0f62c4", "#3ba1ff", "#d6ebff")),
}
RANURAS = (26, 52, 78, 112, 134)


def fotogramas(nombre, pasos):
    """Un @keyframes con [(segundo, declaraciones)]; en reposo, el primero."""
    pasos = [(0, pasos[0][1])] + list(pasos) + [(CICLO, pasos[-1][1])]
    vistos = {}
    for t, regla in pasos:
        vistos["%.3f%%" % (100 * t / CICLO)] = regla
    return "@keyframes piedrasonic-%s{%s}" % (
        nombre, "".join("%s{%s}" % par for par in vistos.items()))


def tesela(azar):
    """La nieve: por cada tono, un trazo con sus granos."""
    trazos = ["", "", "", ""]
    for f in range(FILAS):
        c = 0
        while c < COLUMNAS:
            largo = 1
            while azar.random() < .35 and c + largo < COLUMNAS:
                largo += 1
            tono = min(3, int(azar.random() * 4))
            trazos[tono] += "M%d %dh%dv1h-%dz" % (c, f, largo, largo)
            c += largo
    return trazos


def borde(azar):
    """Lo que tapa y destapa la nieve: macizo, y deshecho en granos al final."""
    trazo = "M-8000 0h8000v%dh-8000z" % FILAS
    for c in range(28):
        for f in range(FILAS):
            if azar.random() > (c + .5) / 28:
                trazo += "M%d %dh1.4v1h-1.4z" % (c, f)
    return trazo


def reglas():
    """Las animaciones: (clase, fotogramas, suavizado)."""
    s = "transform:"
    r = []
    r.append(("carta", [(0, s + "scaleY(1);opacity:1"), (.14, s + "scaleY(.86);opacity:1"),
                        (.26, s + "scaleY(.015);opacity:1"), (.27, s + "scaleY(.015);opacity:0"),
                        (.85, s + "scaleY(1);opacity:0"), (GOLPE, s + "scaleY(1);opacity:1")]))
    r.append(("abre", [(0, s + "scale(1)"), (.5, s + "scale(1)"), (.501, s + "scale(0)"),
                       (GOLPE, s + "scale(0)"), (GOLPE + .45, s + "scale(1)")]))
    r.append(("raya", [(0, s + "scaleX(1);opacity:0"), (.1, s + "scaleX(1);opacity:0"),
                       (.26, s + "scaleX(1);opacity:1"), (.33, s + "scaleX(.78);opacity:1"),
                       (.4, s + "scaleX(.065);opacity:1"), (.401, s + "scaleX(.065);opacity:0")]))
    vuelo = [(0, s + "translateY(0);opacity:0"), (.399, s + "translateY(0);opacity:0"),
             (.4, s + "translateY(0);opacity:1"), (.45, s + "translateY(5px);opacity:1")]
    for i in range(1, 13):
        v = i / 12
        vuelo.append((.47 + (GOLPE - .47) * v,
                      s + "translateY(%.1fpx);opacity:1" % (-232 * v * (1 - v))))
    r.append(("piedra", vuelo + [(GOLPE + .01, s + "translateY(0);opacity:0")]))
    for i, (retraso, fuerza) in enumerate(((0, 1), (.17, .62), (.36, .34), (1.35, .5))):
        t = GOLPE + retraso
        r.append(("onda%d" % i, [(0, s + "scale(0);opacity:0"), (t, s + "scale(0);opacity:0"),
                                 (t + .01, s + "scale(.02);opacity:%s" % fuerza),
                                 (t + .46, s + "scale(1);opacity:0")]))
    r.append(("vuelta", [(0, s + "scale(1);opacity:0"), (RECOGIDA - .1, s + "scale(1);opacity:0"),
                         (RECOGIDA + .15, s + "scale(.55);opacity:.9"),
                         (FIN - .02, s + "scale(.02);opacity:.6"), (FIN, s + "scale(.02);opacity:0")]))
    r.append(("destello", [(0, "opacity:0"), (GOLPE - .01, "opacity:0"), (GOLPE, "opacity:.55"),
                           (GOLPE + .35, "opacity:0"), (FIN - .25, "opacity:0"),
                           (FIN - .14, "opacity:.3"), (FIN, "opacity:0")]))
    caja = [(0, s + "scaleY(1)"), (GOLPE, s + "scaleY(1)")]
    for i in range(1, 13):
        u = i * .03
        caja.append((GOLPE + u, s + "scaleY(%.4f)" % (
            1 - .04 * max(0, math.exp(-7 * u) * math.sin(26 * u)))))
    r.append(("caja", caja + [(GOLPE + .5, s + "scaleY(1)")]))
    for i in range(len(RANURAS)):
        orden = abs(i - 2)
        t, v = GOLPE + .165 + orden * .03, RECOGIDA - .1 + (2 - orden) * .03
        r.append(("ranura%d" % i, [
            (0, "opacity:0"), (t - .05, "opacity:0"), (t + .04, "opacity:1"),
            (t + .55, "opacity:.35"), (t + 1.32, "opacity:.2"), (t + 1.4, "opacity:.7"),
            (t + 1.8, "opacity:.25"), (APLASTADA, "opacity:0"), (v - .12, "opacity:0"),
            (v + .04, "opacity:1"), (v + .3, "opacity:0")]))
    largo = (ANCHO - LETRAS_X) / GRANO + 2
    inicio = GOLPE + .3
    r.append(("borde", [(0, s + "translateX(-30px)"), (inicio, s + "translateX(-30px)"),
                        (inicio + .95, s + "translateX(%.0fpx)" % largo)]))
    r.append(("recoge", [(0, s + "scale(1,1);opacity:0"), (inicio - .01, s + "scale(1,1);opacity:0"),
                         (inicio, s + "scale(1,1);opacity:1"), (RECOGE, s + "scale(1,1);opacity:1"),
                         (RECOGE + .17, s + "scale(1,.5);opacity:1"),
                         (APLASTADA, s + "scale(1,.07);opacity:1"),
                         (APLASTADA + .22, s + "scale(.72,.07);opacity:1"),
                         (RECOGIDA, s + "scale(0,.07);opacity:1"),
                         (RECOGIDA + .01, s + "scale(0,.07);opacity:0")]))
    r.append(("senal", [(0, s + "translateX(0)"), (inicio, s + "translateX(0)"),
                        (RECOGIDA, s + "translateX(-2400px)")]))
    return r


def baile(azar):
    """La nieve cambia de sitio a saltos: el mismo dibujo parece otro."""
    inicio = GOLPE + .3
    n = int((RECOGIDA - inicio) * CUADROS)
    pasos = [(0, "transform:translate(0,0)")]
    pasos += [(inicio + i / CUADROS, "transform:translate(%dpx,%dpx)" % (
        -azar.randrange(COLUMNAS), -azar.randrange(FILAS))) for i in range(n)]
    return pasos


def compone(colores):
    azar = random.Random(7)
    with open(os.path.join(APP, "marcas", "titulo.svg"), encoding="utf-8") as f:
        original = f.read()
    letras = re.search(r'<path class="letras" d="([^"]+)"', original).group(1)
    tubo = re.search(r'id="tv-Piedrasonic-tubo"><path d="([^"]+)"', original).group(1)
    tele = original[original.index("</defs>") + 7:original.index("</svg><path class=")]
    fondo, resto = tele.split("</g>\n<path fill-rule", 1)
    fondo = fondo[fondo.index(">") + 1:]
    base, carta = fondo.split("/>", 1)
    for viejo, nuevo in (("tv-Piedrasonic-", "piedrasonic-"),
                         ("var(--titulo-carta,#2f9bff)", colores["carta"])):
        carta = carta.replace(viejo, nuevo)
    # El hueco del disco se ve del color del tubo.
    carta = carta.replace("var(--titulo-tubo,#03152b)", colores["tubo"])
    resto = "<path fill-rule" + re.sub(r'<circle class="piloto"[^>]*/>', "", resto)

    estilo, clases = "", []
    for clase, pasos in reglas():
        estilo += fotogramas(clase, pasos)
        clases.append(clase)
    estilo += fotogramas("baile", baile(azar))
    comun = ("%.0fs linear var(--wordmark-start,1000ms) var(--wordmark-repeat,infinite) both"
             % CICLO)
    estilo += "".join(".piedrasonic-%s{animation:piedrasonic-%s %s}" % (c, c, comun)
                      for c in clases)
    estilo += (".piedrasonic-baile{animation:piedrasonic-baile %s;"
               "animation-timing-function:step-end}" % comun)
    centro = ["carta", "abre", "raya", "vuelta"] + ["onda%d" % i for i in range(4)]
    estilo += "%s{transform-origin:%dpx %dpx}" % (
        ",".join(".piedrasonic-" + c for c in centro), CX, CY)
    estilo += ".piedrasonic-caja{transform-origin:165px 228px}"
    estilo += ".piedrasonic-recoge{transform-origin:%.1fpx %dpx}" % (LETRAS_X, EJE_Y)
    estilo += ("@media (prefers-reduced-motion:reduce){[class^=piedrasonic-]"
               "{animation:none}}")

    oculto = 'opacity="0"'
    ondas = "".join(
        '<circle class="piedrasonic-%s" %s cx="%d" cy="%d" r="150" fill="none" '
        'stroke="%s" stroke-width="7"/>' % (c, oculto, CX, CY, colores["vivo"])
        for c in ["onda0", "onda1", "onda2", "onda3", "vuelta"])
    ranuras = "".join(
        '<rect class="piedrasonic-ranura%d" %s x="252" y="%d" width="54" height="12" '
        'rx="2" fill="%s"/>' % (i, oculto, y, colores["vivo"]) for i, y in enumerate(RANURAS))
    nieve = "".join('<path d="%s" fill="%s"/>' % (d, tono)
                    for d, tono in zip(tesela(azar), colores["nieve"]))
    onda = "M0 380" + "".join("q300 %d 600 0" % (-420 if i % 2 else 420) for i in range(16))
    escala = "translate(%.1f -739) scale(%d)" % (LETRAS_X, GRANO)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 -1000 {ANCHO} 1300" width="{ANCHO}" height="1300" role="img" aria-label="Piedrasonic">
<style>{estilo}</style>
<defs>
<clipPath id="piedrasonic-tubo"><path d="{tubo}"/></clipPath>
<clipPath id="piedrasonic-disco"><circle cx="{CX}" cy="{CY}" r="66"/></clipPath>
<clipPath id="piedrasonic-circulo"><circle class="piedrasonic-abre" cx="{CX}" cy="{CY}" r="170"/></clipPath>
<clipPath id="piedrasonic-letras"><path d="{letras}"/></clipPath>
<clipPath id="piedrasonic-frente"><path class="piedrasonic-borde" d="{borde(azar)}"/></clipPath>
<pattern id="piedrasonic-nieve" width="{COLUMNAS}" height="{FILAS}" patternUnits="userSpaceOnUse">{nieve}</pattern>
</defs>
<svg x="0" y="-1000" width="{LETRAS_X}" height="1300" viewBox="0 -78.922 330 393.103" overflow="visible">
<g class="piedrasonic-caja">
<g clip-path="url(#piedrasonic-tubo)">
<path d="M0 0h240v210h-240z" fill="{colores['tubo']}"/>
<g clip-path="url(#piedrasonic-circulo)"><g class="piedrasonic-carta" fill="{colores['carta']}">{carta}</g></g>
<ellipse class="piedrasonic-raya" {oculto} cx="{CX}" cy="{CY}" rx="100" ry="5" fill="{colores['vivo']}"/>
<circle class="piedrasonic-piedra" {oculto} cx="{CX}" cy="{CY}" r="7.5" fill="{colores['vivo']}"/>
{ondas}
<path class="piedrasonic-destello" {oculto} d="M0 0h240v210h-240z" fill="{colores['luz']}"/>
</g>
<g fill="{colores['gris']}">{resto}</g>
{ranuras}
</g>
</svg>
<path d="{letras}" fill="{colores['gris']}"/>
<g clip-path="url(#piedrasonic-letras)"><g class="piedrasonic-recoge" {oculto}>
<g transform="{escala}"><g clip-path="url(#piedrasonic-frente)">
<path class="piedrasonic-baile" d="M0 0h{COLUMNAS * 8}v{FILAS * 2}h-{COLUMNAS * 8}z" fill="url(#piedrasonic-nieve)"/>
<g transform="scale({1 / GRANO})"><path class="piedrasonic-senal" d="{onda}" fill="none" stroke="{colores['luz']}" stroke-width="150" opacity=".42"/></g>
</g></g>
</g></g>
</svg>
"""


def main():
    os.makedirs(SALIDA, exist_ok=True)
    for nombre, colores in MODOS.items():
        ruta = os.path.join(SALIDA, nombre)
        with open(ruta, "w", encoding="utf-8", newline="\n") as f:
            f.write(compone(colores))
        print("%s  %d KB" % (os.path.relpath(ruta, APP), os.path.getsize(ruta) // 1024))


if __name__ == "__main__":
    main()
