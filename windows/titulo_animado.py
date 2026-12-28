"""La animación del título: nieve viva en la tele y salida al salir el ratón.

Es la versión Tk de `marcas/titulo.js`. El dibujo quieto es un CTkLabel con
`marcas/titulo.png`; al entrar el ratón en la tele se pone encima una etiqueta
normal de Tk con la tele animada (fotogramas de la lámina `titulo.webp`) y la
nieve que cae dentro de las letras. Mientras el puntero sigue en la tele, la
nieve dura y responde al ratón; al salir, la salida se lleva todo y vuelve el
dibujo quieto. Todo va en el hilo de Tk con `after()`; aquí no se abre ningún
hilo y no se repite ninguna constante de `titulo.json`.
"""
import json
import math
import os
import random
import sys
import time
import tkinter as tk

from PIL import Image, ImageChops, ImageTk

import registro

# SystemParametersInfoW: ¿están activadas las animaciones de la interfaz?
SPI_GETCLIENTAREAANIMATION = 0x1042
_RUTA_MARCAS = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "marcas")
_MEDIDAS_DEFECTO = None
PASADA = 4.0                       # s de una pasada sin ratón, con su salida


def reloj():
    """Segundos del reloj monótono; se sustituye en las pruebas."""
    return time.perf_counter()


def _medidas_por_defecto():
    """Las medidas de `marcas/titulo.json`, para las funciones sueltas."""
    global _MEDIDAS_DEFECTO
    if _MEDIDAS_DEFECTO is None:
        ruta = os.path.join(_RUTA_MARCAS, "titulo.json")
        with open(ruta, encoding="utf-8") as fh:
            _MEDIDAS_DEFECTO = json.load(fh)["medidas"]
    return _MEDIDAS_DEFECTO


def posicion_puntero():
    """(x, y) del puntero en píxeles de pantalla; se sustituye en las pruebas."""
    raiz = tk._default_root
    if raiz is None:
        return 0, 0
    return raiz.winfo_pointerxy()


def animaciones_activadas():
    """¿Windows tiene activadas las animaciones de la interfaz?

    Fuera de Windows se dan por activadas. Si la consulta falla, también: es
    mejor intentar la animación que dejar el título muerto por una duda.
    """
    if not sys.platform.startswith("win"):
        return True
    try:
        import ctypes
        valor = ctypes.c_int(0)
        ok = ctypes.windll.user32.SystemParametersInfoW(
            SPI_GETCLIENTAREAANIMATION, 0, ctypes.byref(valor), 0)
        return bool(valor.value) if ok else True
    except Exception:
        return True


# ---- trozos de titulo.js que se replican ------------------------------

def fija(v, a=0.0, b=1.0):
    return min(b, max(a, v))


def suave(a, b, v):
    v = fija((v - a) / (b - a))
    return v * v * (3.0 - 2.0 * v)


class Senal:
    """Lo que el ratón ha ido haciendo en la tele, para llevarlo a la nieve."""

    def __init__(self, medidas=None):
        self._m = medidas or _medidas_por_defecto()
        self.altura = self.meta = 0.5      # 0 arriba, 1 abajo
        self.energia = 0.0                 # 0 quieto, 1 agitado
        self.rastro = []                   # [t, altura, energia], lo último delante

    def mueve(self, altura, tramo):
        """El ratón está a `altura` y se ha movido `tramo` (1 = la tele)."""
        self.meta = fija(altura)
        self.energia = fija(self.energia + tramo * 1.5)

    def avanza(self, t):
        dt = t - self.rastro[0][0] if self.rastro else 0.0
        self.altura += (self.meta - self.altura) * (1.0 - math.exp(-dt / 0.07))
        self.energia *= math.exp(-dt / 0.45)
        self.rastro.insert(0, (t, self.altura, self.energia))
        retardo = self._m["RETARDO"]
        while len(self.rastro) > 2 and self.rastro[-2][0] < t - retardo:
            self.rastro.pop()

    def muestras(self):
        """[(altura, energia)] en cada punto del nombre; lejos llega lo de antes."""
        n = int(self._m["MUESTRAS"])
        retardo = self._m["RETARDO"]
        if not self.rastro:
            return [(self.altura, self.energia) for _ in range(n)]
        salida = []
        k = 0
        base = self.rastro[0][0]
        divisor = (n - 1) if n > 1 else 1
        for i in range(n):
            t = base - retardo * i / divisor
            while k < len(self.rastro) - 1 and self.rastro[k][0] > t:
                k += 1
            salida.append((self.rastro[k][1], self.rastro[k][2]))
        return salida


def tabla_luz(muestras, t, filas):
    """Luz de la señal: imagen "L" con una columna por muestra del nombre.

    Es `luzDe` de titulo.js; la columna 0 es el principio del nombre y la
    última, el final.
    """
    n = len(muestras)
    datos = bytearray(n * filas)
    for i, (altura, energia) in enumerate(muestras):
        x = i / max(1, n - 1)
        centro = (0.14 + 0.72 * altura
                  + 0.09 * math.sin(2 * math.pi * (1.5 * x - 0.7 * t))
                  + 0.17 * energia
                  * math.sin(2 * math.pi * (6.0 * x - 4.0 * t)))
        ancho = 0.12 + 0.07 * energia
        fuerza = 0.6 + 0.4 * energia
        for f in range(filas):
            y = (f + 0.5) / filas
            luz = fuerza * math.exp(-(((y - centro) / ancho) ** 2))
            datos[f * n + i] = int(round(255.0 * fija(luz)))
    return Image.frombytes("L", (n, filas), bytes(datos))


def franja(t, s, ancho, medidas=None):
    """Hasta dónde llega la nieve, su alto y lo que brilla de más."""
    m = medidas or _medidas_por_defecto()
    llega = (m["INICIO_LETRAS"]
             + (t - (s if s is not None else 0.0) - m["GOLPE"]
                - m["SALIDA"]) * m["VELOCIDAD"])
    lleno = min(llega, ancho + m["DESHILACHADO"])
    if s is None:
        return {"hasta": lleno, "alto": 1.0, "brillo": 0.0}
    recoge = fija((s - m["APLASTA"] * 0.8)
                  / (m["RECOGE"] - m["APLASTA"] * 0.8)) ** 2
    return {
        "hasta": m["INICIO_LETRAS"]
        + (min(lleno, ancho + m["DESHILACHADO"]) - m["INICIO_LETRAS"])
        * (1.0 - recoge),
        "alto": 1.0 - 0.92 * suave(0.0, m["APLASTA"], s),
        "brillo": suave(0.08, m["APLASTA"], s),
    }


def _canales(color):
    c = color.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


# ---- el reproductor ----------------------------------------------------

class TituloAnimado:
    """Reproduce la animación del título en la tele al entrar el ratón.

    `quieto` es el CTkLabel que enseña el PNG; `carpeta`, la carpeta con
    `titulo.png`, `titulo.webp` y `titulo.json`; `fondo`, el color de fondo de
    la ventana, y `medida`, una función que devuelve (ancho, alto) en píxeles
    de pantalla del dibujo quieto. `al_pulsar`, si se da, se llama al hacer clic
    en el título, esté quieto o animado.
    """

    def __init__(self, quieto, carpeta, fondo, medida, al_pulsar=None):
        self._quieto = quieto
        self._carpeta = carpeta
        self._fondo = fondo
        self._medida = medida
        self._al_pulsar = al_pulsar
        self._minimo = 0.0              # s que dura aunque no haya ratón
        self._etiqueta = None
        self._foto = None
        self._after = None
        self._corriendo = False
        self._dentro = False
        self._t0 = 0.0
        self._t = 0.0
        self._s = None
        self._s0 = 0.0
        self._senal = None
        self._ultimo_puntero = None
        # El fichero no se mira hasta el primer uso: al montar la ventana el
        # cuaderno aún no está abierto y el aviso se perdería.
        self._roto = False
        self._meta = None
        self._medidas = None
        self._lamina = None
        self._base = None
        self._mascara = None
        self._medida_arranque = None
        self._cuadro_tele_actual = None
        self._cuadro_salida_previo = None
        self._ultimo_tele = None
        self._azar_cache = None
        for evento in ("<Enter>", "<Motion>", "<Leave>"):
            quieto.bind(evento, self._evento, add="+")
        quieto.bind("<Destroy>", self._al_destruir, add="+")
        if al_pulsar:
            quieto.bind("<Button-1>", self._pulsa, add="+")
            quieto.configure(cursor="hand2")

    def _pulsa(self, _evento=None):
        self._al_pulsar()

    def fraccion_tele(self):
        """Qué parte del ancho del título ocupa la tele (0 si falta el dibujo)."""
        return self._frac_tele if self._carga_meta() else 0.0

    def pasada(self):
        """Una vez entera sin que haya ratón: entra, se asienta y se va."""
        if self._carga_meta():
            self._arranca(PASADA - self._medidas["SALE"])

    def _falla(self, motivo):
        """Apunta el fallo en el cuaderno y deja el título quieto para siempre."""
        registro.apunta("titulo", resultado="fallo",
                        detalle="animación no disponible: %s" % motivo)
        self._roto = True
        self.detener()

    def _carga_meta(self):
        if self._meta is not None:
            return True
        try:
            with open(os.path.join(self._carpeta, "titulo.json"),
                      encoding="utf-8") as fh:
                meta = json.load(fh)
            medidas = meta["medidas"]
            ancho = float(meta["ancho"])
            if ancho <= 0:
                raise ValueError("titulo.json dice que el título mide %s"
                                 % ancho)
            # Todas las claves que se usan, comprobadas de una vez.
            for clave in ("GOLPE", "SALIDA", "VELOCIDAD", "ENTRADA", "LATIDO",
                          "SALE", "APLASTA", "RECOGE", "DESHILACHADO",
                          "NIEVE_POR_SEGUNDO", "RETARDO", "MUESTRAS", "EJE",
                          "GRANO", "ALTO", "INICIO_LETRAS", "SALIDA_MINIMA"):
                float(medidas[clave])
            fps = float(meta["fps"])
            if fps <= 0:
                raise ValueError("titulo.json dice que fps es %s" % fps)
            for clave in ("entrada", "latido", "salida"):
                if int(meta["cuadros"][clave]) < 1:
                    raise ValueError("titulo.json no tiene cuadros de %s"
                                     % clave)
            for clave in ("columnas", "ancho", "alto"):
                if int(meta["lamina"][clave]) < 1:
                    raise ValueError("titulo.json no tiene lámina: %s" % clave)
            tonos = [_canales(c) for c in meta["nieve"]]
            if not tonos:
                raise ValueError("titulo.json no trae tonos de nieve")
            self._meta = meta
            self._medidas = medidas
            self._ancho_dib = ancho
            self._ancho_tele = float(meta["ancho_tele"])
            self._fps = fps
            self._cuadros = {k: int(meta["cuadros"][k])
                             for k in ("entrada", "latido", "salida")}
            self._lam = {k: int(meta["lamina"][k])
                         for k in ("columnas", "ancho", "alto")}
            self._total = (self._cuadros["entrada"] + self._cuadros["latido"]
                           + self._cuadros["salida"])
            self._tonos = tonos
            self._frac_tele = float(medidas["INICIO_LETRAS"]) / ancho
            return True
        except Exception as e:
            self._falla(e)
            return False

    # -- eventos del ratón ---------------------------------------------
    def _evento(self, _e=None):
        """Mira dónde está el puntero de verdad, no lo que diga el evento.

        Poner o quitar la etiqueta de encima hace que Tk mande <Leave>/<Enter>
        al quieto sin que el ratón se haya movido. Por eso `dentro` sale
        siempre de la posición real y solo se arranca al pasar de fuera a
        dentro.
        """
        if self._roto:
            return
        try:
            dentro = self._en_tele()
        except tk.TclError:                 # la ventana se está cerrando
            return
        except Exception as e:              # noqa: BLE001
            if not self._roto:
                self._falla(e)
            return
        if dentro and not self._dentro:
            self._dentro = True
            self._arranca()
        else:
            self._dentro = dentro

    def _lee_puntero(self, ancho, alto):
        """(x, y, dentro) relativos al título, con la posición real del puntero."""
        x, y = posicion_puntero()
        x -= self._quieto.winfo_rootx()
        y -= self._quieto.winfo_rooty()
        dentro = (0 <= x < ancho * self._frac_tele
                  and 0 <= y < alto)
        return x, y, dentro

    def _en_tele(self):
        """¿El puntero está en la parte de la tele del dibujo?"""
        if not self._carga_meta():
            return False
        ancho, alto = self._medida()
        x, y, dentro = self._lee_puntero(int(ancho), int(alto))
        return dentro

    def _al_destruir(self, _evento=None):
        # Con CTkLabel el <Destroy> llega desde su etiqueta o su lienzo interno.
        self.detener()

    # -- preparación ----------------------------------------------------
    def _prepara(self, png):
        """Calcula base y máscara a la medida y valida la lámina."""
        ancho, alto = self._medida()
        ancho, alto = int(ancho), int(alto)
        if ancho < 1 or alto < 1:
            raise ValueError("la medida del título es %s x %s"
                             % (ancho, alto))
        self._medida_arranque = (ancho, alto)
        quieto_img = png.resize((ancho, alto), Image.LANCZOS)
        base = Image.new("RGB", (ancho, alto), self._fondo)
        base.paste(quieto_img, (0, 0), quieto_img)
        fin_tele = int(math.ceil(ancho * self._frac_tele))
        fin_tele = max(0, min(ancho, fin_tele))
        if fin_tele:
            base.paste(Image.new("RGB", (fin_tele, alto), self._fondo),
                       (0, 0))
        mascara = quieto_img.getchannel("A").copy()
        if fin_tele:
            mascara.paste(0, (0, 0, fin_tele, alto))

        lam = self._lam
        total = self._total
        filas = int(math.ceil(total / float(lam["columnas"])))
        if (self._lamina.width < lam["columnas"] * lam["ancho"]
                or self._lamina.height < filas * lam["alto"]):
            raise ValueError("la lámina mide %sx%s y titulo.json pide %sx%s"
                             % (self._lamina.width, self._lamina.height,
                                lam["columnas"] * lam["ancho"],
                                filas * lam["alto"]))
        objetivo = ancho * self._ancho_tele / self._ancho_dib
        self._dest_w = min(ancho, max(1, int(math.ceil(objetivo))))
        self._dest_h = alto
        self._base = base
        self._mascara = mascara

    def _cuadro_tele(self, indice):
        """Un fotograma de la lámina escalado para no bailar frente al quieto."""
        if self._lamina is None:
            raise RuntimeError("no hay lámina cargada")
        indice = max(0, min(int(indice), self._total - 1))
        lam = self._lam
        cols = lam["columnas"]
        cw, ch = lam["ancho"], lam["alto"]
        x = (indice % cols) * cw
        y = (indice // cols) * ch
        if x + cw > self._lamina.width or y + ch > self._lamina.height:
            raise ValueError("el fotograma %s se sale de la lámina" % indice)
        celda = self._lamina.crop((x, y, x + cw, y + ch))
        # Caja de origen proporcional al destino, sin salirse del fotograma.
        bw, bh = float(cw), float(ch)
        destino_rel = self._dest_w / float(self._dest_h)
        if destino_rel >= cw / float(ch):
            bh = min(bh, cw / destino_rel)
        else:
            bw = min(bw, ch * destino_rel)
        bx = (cw - bw) / 2.0
        by = (ch - bh) / 2.0
        return celda.resize(
            (self._dest_w, self._dest_h), Image.LANCZOS,
            box=(bx, by, bx + bw, by + bh))

    def _indice_tele(self, t, s):
        """Qué fotograma de la lámina toca para este t y esta salida (o None)."""
        ent = self._cuadros["entrada"]
        lat = self._cuadros["latido"]
        sal = self._cuadros["salida"]
        if s is None:
            n = int(t * self._fps)
            if n < ent:
                idx = n
            else:
                idx = ent + (n - ent) % lat
        else:
            idx = ent + lat + int(s * self._fps)
        return max(0, min(idx, self._total - 1))

    # -- la nieve -------------------------------------------------------

    def _azar(self, t, columnas, filas):
        """Tres capas de azar (grano, arrastre, alfa), fijas en cada tic."""
        seed = int(math.floor(t * self._medidas["NIEVE_POR_SEGUNDO"]))
        clave = (seed, columnas, filas)
        if self._azar_cache is None or self._azar_cache[0] != clave:
            n = columnas * filas
            datos = random.Random(seed).randbytes(3 * n)
            self._azar_cache = (clave, [
                Image.frombytes("L", (columnas, filas), datos[k * n:(k + 1) * n])
                for k in range(3)])
        return self._azar_cache[1]

    @staticmethod
    def _arrastra(grano, azar):
        """El haz arrastra: a veces el grano sigue siendo el de al lado."""
        guarda = azar.point([255 if v <= 89 else 0 for v in range(256)])
        for _ in range(3):
            corrido = grano.copy()
            corrido.paste(grano, (1, 0))
            grano = Image.composite(corrido, grano, guarda)
        return grano

    def _presencia(self, azar, fr, borde, largo_g):
        """Dónde hay grano: se deshace por el final y, al aplastarse, por
        arriba y por abajo."""
        columnas, filas = azar.size
        margen = fr["hasta"] - self._medidas["INICIO_LETRAS"]
        cae = bytes(int(round(255.0 * suave(0.0, borde, margen - c * largo_g)))
                    for c in range(columnas))
        if fr["alto"] == 1.0:
            alto = bytes([255] * filas)
        else:
            eje, medio = self._medidas["EJE"], fr["alto"] * 0.56
            alto = bytes(int(round(255.0 * (1.0 - suave(
                0.75, 1.1, abs((f + 0.5) / filas - eje) / medio))))
                for f in range(filas))
        umbral = ImageChops.multiply(
            Image.frombytes("L", (columnas, 1), cae).resize(azar.size),
            Image.frombytes("L", (1, filas), alto).resize(azar.size))
        return ImageChops.subtract(umbral, azar).point([0] + [255] * 255)

    def _color_nieve(self, grano, t, muestras, brillo, columnas_nombre):
        """El tono de cada grano: su azar más la luz de la señal."""
        columnas, filas = grano.size
        # La luz se reparte por el nombre entero aunque la nieve no lo llene.
        luz = tabla_luz(muestras, t, min(24, filas)).resize(
            (max(columnas, columnas_nombre), filas), Image.BICUBIC).crop(
                (0, 0, columnas, filas))
        luz = ImageChops.lighter(luz, Image.new(
            "L", grano.size, int(round(255.0 * fija(brillo)))))
        valor = ImageChops.add(
            grano.point([int(round(v * 0.72)) for v in range(256)]),
            luz.point([int(round(v * 0.62)) for v in range(256)]))
        n = len(self._tonos)
        tonos = [self._tonos[min(n - 1, v * n // 255)] for v in range(256)]
        return Image.merge("RGB", [valor.point([tono[k] for tono in tonos])
                                   for k in range(3)])

    def _nieve(self, cuadro, t, s, muestras):
        """Pinta la nieve de este instante dentro de las letras de `cuadro`."""
        m = self._medidas
        inicio = m["INICIO_LETRAS"]
        fr = franja(t, s, self._ancho_dib, m)
        fin = min(self._ancho_dib, fr["hasta"])
        if fin <= inicio or (s is not None and s >= m["RECOGE"]):
            return
        W, H = self._medida_arranque
        unidad = W / self._ancho_dib
        alto_g = max(float(m["GRANO"]), 1.0 / unidad)
        largo_g = alto_g * 1.3
        columnas = int(math.ceil((fin - inicio) / largo_g))
        filas = int(math.ceil(m["ALTO"] / alto_g))
        borde = m["DESHILACHADO"] * (1.0 if s is None else 0.35)

        azar_grano, azar_arrastre, azar_alfa = self._azar(t, columnas, filas)
        color = self._color_nieve(
            self._arrastra(azar_grano, azar_arrastre), t, muestras,
            fr["brillo"], int(math.ceil((self._ancho_dib - inicio) / largo_g)))
        presencia = self._presencia(azar_alfa, fr, borde, largo_g)

        medida = (max(1, int(round(columnas * largo_g * unidad))),
                  max(1, int(round(filas * alto_g * H / m["ALTO"]))))
        x0 = int(round(inicio * unidad))
        caja = (0, 0, min(W - x0, medida[0]), min(H, medida[1]))
        if caja[2] <= 0:
            return
        color = color.resize(medida, Image.NEAREST).crop(caja)
        presencia = presencia.resize(medida, Image.NEAREST).crop(caja)
        letras = self._mascara.crop((x0, 0, x0 + caja[2], caja[3]))
        cuadro.paste(color, (x0, 0), ImageChops.multiply(presencia, letras))

    # -- reproducción ---------------------------------------------------
    def _arranca(self, minimo=0.0):
        """`minimo`: segundos que dura aunque el puntero no esté en la tele."""
        if self._roto or self._corriendo:
            return
        if not animaciones_activadas() or not self._esta_visible():
            return
        if not self._carga_meta():
            return
        try:
            ruta_png = os.path.join(self._carpeta, "titulo.png")
            ruta_webp = os.path.join(self._carpeta, "titulo.webp")
            with Image.open(ruta_png) as im:
                im.load()
                png = im.convert("RGBA")
            lamina = Image.open(ruta_webp)
            lamina.load()
            lamina = lamina.convert("RGBA")
            self._lamina = lamina
            self._prepara(png)
            self._corriendo = True
            self._minimo = max(minimo, self._medidas["SALIDA_MINIMA"])
            self._t0 = reloj()
            self._t = 0.0
            self._s = None
            self._s0 = 0.0
            self._senal = Senal(self._medidas)
            self._ultimo_puntero = None
            self._cuadro_tele_actual = None
            self._cuadro_salida_previo = None
            self._ultimo_tele = None
            self._azar_cache = None
            self._crea_etiqueta()
            ancho, alto = self._medida_arranque
            self._actualiza_senal(0.0, ancho, alto)
            self._pinta(0)
        except Exception as e:              # noqa: BLE001
            self._falla(e)
            return
        self._programa()

    def _crea_etiqueta(self):
        quieto = self._quieto
        ancho, alto = quieto.winfo_width(), quieto.winfo_height()
        if ancho <= 1 or alto <= 1:
            ancho, alto = self._medida()
        etiqueta = tk.Label(quieto.master, bd=0, highlightthickness=0, padx=0,
                            pady=0, bg=self._fondo)
        etiqueta.place(x=quieto.winfo_x(), y=quieto.winfo_y(),
                       width=ancho, height=alto)
        for evento in ("<Enter>", "<Motion>", "<Leave>"):
            etiqueta.bind(evento, self._evento, add="+")
        if self._al_pulsar:
            etiqueta.bind("<Button-1>", self._pulsa)
            etiqueta.configure(cursor="hand2")
        self._etiqueta = etiqueta

    def _actualiza_senal(self, t, ancho, alto):
        if not self._corriendo:
            return
        try:
            x, y, dentro = self._lee_puntero(ancho, alto)
        except tk.TclError:
            return
        if dentro:
            altura = fija(y / float(alto))
            if self._ultimo_puntero is not None:
                dx = x - self._ultimo_puntero[0]
                dy = y - self._ultimo_puntero[1]
                ancho_tele = max(1.0, ancho * self._frac_tele)
                tramo = math.hypot(dx, dy) / ancho_tele
            else:
                tramo = 0.0
            self._senal.mueve(altura, tramo)
            self._ultimo_puntero = (x, y)
        else:
            self._ultimo_puntero = None
        self._senal.avanza(t)

    def _componer(self, t, s, muestras, indice=None):
        """Compone el cuadro RGB de un instante sin tocar Tk."""
        if self._base is None or self._lamina is None:
            raise RuntimeError("la animación no está preparada")
        cuadro = self._base.copy()
        if indice is None:
            indice = self._indice_tele(t, s)
        tele = self._cuadro_tele(indice)
        if (s is not None and s < 0.12
                and self._cuadro_salida_previo is not None):
            alfa = fija(s / 0.12)
            if alfa < 1.0:
                tele = Image.blend(self._cuadro_salida_previo, tele, alfa)
        cuadro.paste(tele, (0, 0), tele)
        self._ultimo_tele = tele
        self._nieve(cuadro, t, s, muestras)
        return cuadro

    def _pinta(self, indice):
        """Pinta un cuadro en la única PhotoImage de esta reproducción."""
        if self._etiqueta is None:
            return
        muestras = self._senal.muestras()
        cuadro = self._componer(self._t, self._s, muestras, indice)
        self._cuadro_tele_actual = self._ultimo_tele
        if self._foto is None:
            self._foto = ImageTk.PhotoImage(cuadro)
            self._etiqueta.configure(image=self._foto)
        else:
            self._foto.paste(cuadro)

    def _programa(self):
        if not self._corriendo:
            return
        ahora = reloj()
        fps = self._fps
        transcurrido = ahora - self._t0
        siguiente = (math.floor(transcurrido * fps) + 1) / fps
        falta = self._t0 + siguiente - ahora
        ms = max(1, int(round(falta * 1000)))
        try:
            self._after = self._quieto.after(ms, self._tic)
        except tk.TclError:
            self.detener()

    def _tic(self):
        self._after = None
        if not self._corriendo:
            return
        try:
            if not self._esta_visible():
                self.detener()
                return
            ancho, alto = self._medida()
            ancho, alto = int(ancho), int(alto)
            if (ancho, alto) != self._medida_arranque:
                self.detener()
                return
            x, y, dentro = self._lee_puntero(ancho, alto)
        except tk.TclError:
            self.detener()
            return
        except Exception as e:              # noqa: BLE001
            self._falla(e)
            return
        self._dentro = dentro
        ahora = reloj()
        m = self._medidas
        if self._s is not None:
            s = ahora - self._s0
            if s >= m["SALE"]:
                if dentro:
                    # Vuelve a empezar otra entrada desde cero.
                    self._t0 = ahora
                    self._minimo = m["SALIDA_MINIMA"]
                    self._s = None
                    self._s0 = 0.0
                    self._senal = Senal(self._medidas)
                    self._ultimo_puntero = None
                    self._cuadro_tele_actual = None
                    self._cuadro_salida_previo = None
                    self._ultimo_tele = None
                    self._azar_cache = None
                else:
                    self.detener()
                    return
            else:
                self._s = s
        else:
            t = ahora - self._t0
            if (not dentro) and t >= self._minimo:
                self._s0 = ahora
                self._s = 0.0
                self._cuadro_salida_previo = self._cuadro_tele_actual

        self._t = ahora - self._t0
        if self._s is not None:
            self._s = ahora - self._s0
        try:
            self._actualiza_senal(self._t, ancho, alto)
            self._pinta(self._indice_tele(self._t, self._s))
        except Exception as e:              # noqa: BLE001
            self._falla(e)
            return
        self._programa()

    def _esta_visible(self):
        try:
            return bool(self._quieto.winfo_exists()
                        and self._quieto.winfo_viewable())
        except tk.TclError:
            return False

    def detener(self):
        """Quita la etiqueta y cancela el `after` en curso. Se puede repetir."""
        self._corriendo = False
        after, self._after = self._after, None
        if after is not None:
            try:
                self._quieto.after_cancel(after)
            except tk.TclError:             # la ventana ya no existe
                pass
        etiqueta, self._etiqueta = self._etiqueta, None
        if etiqueta is not None:
            try:
                etiqueta.destroy()
            except tk.TclError:             # la ventana ya no existe
                pass
        self._lamina = None
        self._base = None
        self._mascara = None
        self._foto = None
        self._dentro = False
        self._t = 0.0
        self._s = None
        self._cuadro_tele_actual = None
        self._cuadro_salida_previo = None
        self._ultimo_tele = None
        self._azar_cache = None
