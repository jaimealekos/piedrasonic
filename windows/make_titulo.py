"""Genera lo que Windows necesita del título: imágenes y medidas, en marcas/.

- `titulo.png`: el título quieto, con fondo transparente y ancho de sobra.
- `titulo.webp`: una lámina con los fotogramas de la tele sola, por filas:
  entrada, latido (se repite sin costura) y salida. Lámina y no WebP animado:
  este funde los fotogramas iguales y no deja saltar a uno cualquiera.
- `titulo.json`: cómo está puesta la lámina, cuántos fotogramas tiene cada parte, y las medidas y colores
  con que `titulo_animado.py` hace la nieve de las letras.

Tk no pinta SVG ni sabe animarlo, así que lo dibuja Edge sin ventana con
`marcas/titulo.js`: solo hace falta al cambiar el título, no para ejecutar ni
compilar.

    python make_titulo.py
"""
import base64
import io
import json
import os
import re
import subprocess
import sys
import tempfile

from PIL import Image

APP = os.path.dirname(os.path.abspath(__file__))
MARCAS = os.path.join(APP, "marcas")
EDGE = os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                    "Microsoft", "Edge", "Application", "msedge.exe")
ANCHO = 2400             # px del PNG
ALTO_TELE = 160          # px de los fotogramas
PROPORCION_TELE = 1.5    # la tele y un poco del hueco que la separa del nombre
COLUMNAS = 16            # fotogramas por fila de la lámina
FPS = 30
CALIDAD = 90             # WebP
COLOR = {"gris": "#8f95a3", "tubo": "#03152b", "carta": "#2f9bff",
         "vivo": "#1f93ff",
         "nieve": ["#0a2f5e", "#0f62c4", "#3ba1ff", "#d6ebff"]}

PAGINA = """<!DOCTYPE html><meta charset="utf-8">%(svg)s
<script>%(motor)s</script><script>
const svg = document.querySelector('svg'), caja = svg.viewBox.baseVal;
const titulo = { letras: new Path2D(svg.querySelector('.letras').getAttribute('d')),
                 ancho: caja.width };
const M = TituloAnimado.medidas, color = %(color)s;
const saca = (dibujo, ancho, alto, momento) => {
  const lienzo = document.createElement('canvas');
  lienzo.width = ancho; lienzo.height = alto;
  TituloAnimado.dibuja(lienzo, dibujo, momento, color);
  return lienzo.toDataURL('image/png').split(',')[1];
};
const alto = %(alto_tele)d, ancho = alto * %(proporcion)s;
const tele = { letras: null, ancho: M.ALTO * %(proporcion)s };
const salida = [];
const parte = (dura, momento) => {
  const cuantos = Math.round(dura * %(fps)d);
  for (let i = 0; i < cuantos; i++) salida.push(saca(tele, ancho, alto, momento(i / %(fps)d)));
  return cuantos;
};
const quieto = new TituloAnimado.Senal();
quieto.avanza(0);
salida.push(saca(titulo, %(ancho)d, Math.round(%(ancho)d * caja.height / caja.width),
  { t: 0, muestras: quieto.muestras() }));
const cuadros = {
  entrada: parte(M.ENTRADA, t => ({ t })),
  latido: parte(M.LATIDO, t => ({ t: M.ENTRADA + t })),
  salida: parte(M.SALE, s => ({ t: M.ENTRADA - .001, s }))
};
salida.push(btoa(JSON.stringify({ fps: %(fps)d, cuadros, ancho: caja.width,
  ancho_tele: tele.ancho, nieve: color.nieve, medidas: M })));
document.body.innerHTML = '<pre>' + salida.join(' ') + '</pre>';
</script>"""


def _lee(nombre):
    with open(os.path.join(MARCAS, nombre), encoding="utf-8") as fh:
        return fh.read()


def _dibuja():
    """Lo que saca la página: la imagen quieta, los fotogramas y las medidas."""
    html = PAGINA % {"svg": _lee("titulo.svg"), "motor": _lee("titulo.js"),
                     "color": json.dumps(COLOR), "ancho": ANCHO,
                     "alto_tele": ALTO_TELE, "proporcion": PROPORCION_TELE,
                     "fps": FPS}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        pagina = os.path.join(tmp, "titulo.html")
        with open(pagina, "w", encoding="utf-8") as fh:
            fh.write(html)
        dom = subprocess.run(
            [EDGE, "--headless", "--disable-gpu", "--dump-dom",
             f"--user-data-dir={os.path.join(tmp, 'perfil')}",
             "file:///" + pagina.replace("\\", "/")],
            check=True, timeout=60, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL).stdout.decode("ascii", "ignore")
    hallado = re.search(r"<pre>([\w+/= ]+)</pre>", dom)
    if not hallado:
        raise RuntimeError("Edge no ha dibujado el título: abre la página de "
                           "make_titulo.py en un navegador y mira su consola.")
    *imagenes, medidas = map(base64.b64decode, hallado[1].split())
    quieta, *cuadros = (Image.open(io.BytesIO(b)) for b in imagenes)
    return quieta, cuadros, json.loads(medidas)


def main():
    quieta, cuadros, medidas = _dibuja()
    quieta.save(os.path.join(MARCAS, "titulo.png"), optimize=True)
    ancho, alto = cuadros[0].size
    filas = -(-len(cuadros) // COLUMNAS)
    lamina = Image.new("RGBA", (ancho * COLUMNAS, alto * filas))
    for i, cuadro in enumerate(cuadros):
        lamina.paste(cuadro, (i % COLUMNAS * ancho, i // COLUMNAS * alto))
    ruta_lamina = os.path.join(MARCAS, "titulo.webp")
    lamina.save(ruta_lamina, quality=CALIDAD, method=6)
    medidas["lamina"] = {"columnas": COLUMNAS, "ancho": ancho, "alto": alto}
    with open(os.path.join(MARCAS, "titulo.json"), "w", encoding="utf-8",
              newline="\n") as fh:
        json.dump(medidas, fh, indent=2)
        fh.write("\n")
    print(f"título generado: {quieta.width}x{quieta.height} y {len(cuadros)} "
          f"fotogramas ({os.path.getsize(ruta_lamina) // 1024} KB)")


if __name__ == "__main__":
    sys.exit(main())
