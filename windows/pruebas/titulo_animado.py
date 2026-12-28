"""La animación del título: nieve viva en la tele y salida al sacar el ratón.

    python pruebas\\titulo_animado.py

Sin red y con la ventana fuera de pantalla. El ratón no se mueve de verdad: se
sustituye `titulo_animado.posicion_puntero` por una posición de mentira. Los
ficheros son los reales de `marcas/`. Se comprueba:

1. entrar en la tele arranca; pasar por las letras no;
2. con el puntero dentro sigue en marcha pasada la entrada y la nieve cambia;
3. al salir acaba en SALE s (también si se sale antes de SALIDA_MINIMA);
4. volver a entrar durante la salida termina y vuelve a empezar;
5. mover el ratón sube la energía y quieto decae; la luz sigue la altura;
6. hay nieve en las letras y nunca fuera de ellas;
7. primer cuadro y último de la salida casi iguales al dibujo quieto;
8. cambio de ancho/medida, destruir a mitad, animaciones desactivadas,
   ocultar, ficheros que faltan o están rotos y ventana atascada;
9. a 720 px de ancho, componer un cuadro tarda de media menos de 12 ms.
"""
import json
import math
import os
import shutil
import sys
import tempfile
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import tkinter as tk                                    # noqa: E402
import customtkinter as ctk                             # noqa: E402
from PIL import Image, ImageChops, ImageStat            # noqa: E402

import titulo_animado as ta                             # noqa: E402

MARCAS = os.path.join(RAIZ, "marcas")
FONDO = "#0b0b0d"
with open(os.path.join(MARCAS, "titulo.json"), encoding="utf-8") as _fh:
    META = json.load(_fh)
M = META["medidas"]
FRACCION_TELE = M["INICIO_LETRAS"] / META["ancho"]
ALTO_720 = round(720 * M["ALTO"] / META["ancho"])
MAL = []


def comprueba(que, cond):
    print("   %-58s %s" % (que, "bien" if cond else "MAL"))
    if not cond:
        MAL.append(que)


def corre(raiz, seg):
    fin = time.time() + seg
    while time.time() < fin:
        raiz.update()
        time.sleep(0.008)


def espera(raiz, cond, seg=2.0):
    fin = time.time() + seg
    while time.time() < fin:
        raiz.update()
        if cond():
            return True
        time.sleep(0.008)
    return False


def medida_720():
    return (720, ALTO_720)


class Puntero:
    """Posición del puntero que ve el módulo, sin tocar el ratón de verdad."""

    def __init__(self):
        self.pos = (0, 0)

    def _pon(self, quieto, rel_x, rel_y):
        self.pos = (quieto.winfo_rootx() + int(rel_x),
                    quieto.winfo_rooty() + int(rel_y))

    def tele(self, quieto, altura=0.5, ancho=720, alto=None):
        self._pon(quieto, ancho * FRACCION_TELE * 0.5,
                  (alto or ALTO_720) * altura)

    def letras(self, quieto, ancho=720, alto=None):
        self._pon(quieto, ancho * FRACCION_TELE + 12,
                  (alto or ALTO_720) * 0.5)

    def fuera(self, quieto, ancho=720):
        self._pon(quieto, ancho + 100, 10)


def nuevo(contenedor):
    marco = ctk.CTkFrame(contenedor, fg_color=FONDO)
    marco.pack(fill="both", expand=True)
    quieto = ctk.CTkLabel(marco, text="", width=120, height=30)
    quieto.pack(anchor="w", padx=16, pady=16)
    contenedor.update()
    return marco, quieto


def dispara(widget, secuencia):
    if isinstance(widget, ctk.CTkLabel):
        widget._label.event_generate(secuencia)
        widget._canvas.event_generate(secuencia)
    else:
        widget.event_generate(secuencia)


def entra(quieto):
    dispara(quieto, "<Enter>")
    dispara(quieto, "<Motion>")


def sal(quieto):
    dispara(quieto, "<Leave>")
    dispara(quieto, "<Motion>")


def encima(marco):
    for w in marco.winfo_children():
        if isinstance(w, tk.Label) and w.cget("image"):
            return w
    return None


def imagen_en_etiqueta(marco):
    """El último cuadro compuesto, copiado del PhotoImage de la etiqueta."""
    et = encima(marco)
    if et is None:
        return None
    nombre = et.cget("image")
    ancho = int(et.winfo_toplevel().tk.call("image", "width", nombre))
    alto = int(et.winfo_toplevel().tk.call("image", "height", nombre))
    img = Image.new("RGB", (ancho, alto))
    datos = []
    for y in range(alto):
        for x in range(ancho):
            v = et.winfo_toplevel().tk.call(nombre, "get", x, y)
            if isinstance(v, str):
                datos.append(tuple(int(c) for c in v.split()))
            else:
                datos.append(tuple(int(c) for c in v))
    img.putdata(datos)
    return img


def diff_media(a, b):
    st = ImageStat.Stat(ImageChops.difference(a.convert("RGB"),
                                             b.convert("RGB")))
    return sum(st.mean) / 3.0


def quieto_de(ancho, alto):
    with Image.open(os.path.join(MARCAS, "titulo.png")) as im:
        png = im.convert("RGBA").resize((ancho, alto), Image.LANCZOS)
    img = Image.new("RGB", (ancho, alto), FONDO)
    img.paste(png, (0, 0), png)
    return img


def mascara_letras(ancho, alto):
    with Image.open(os.path.join(MARCAS, "titulo.png")) as im:
        alfa = im.convert("RGBA").resize((ancho, alto), Image.LANCZOS) \
            .getchannel("A")
    fin = math.ceil(ancho * FRACCION_TELE)
    alfa.paste(0, (0, 0, fin, alto))
    return alfa


def arranca(raiz, puntero, medida=medida_720, carpeta=MARCAS):
    marco, quieto = nuevo(raiz)
    an = ta.TituloAnimado(quieto, carpeta, FONDO, medida)
    puntero.tele(quieto, ancho=medida()[0], alto=medida()[1])
    entra(quieto)
    raiz.update()
    return an, marco, quieto


def muestras_quietas(altura=0.5, energia=0.0):
    return [(altura, energia)] * int(M["MUESTRAS"])


def main():
    orig_pos = ta.posicion_puntero
    orig_anim = ta.animaciones_activadas
    orig_apunta = ta.registro.apunta
    puntero = Puntero()
    ta.posicion_puntero = lambda: puntero.pos
    ta.animaciones_activadas = lambda: True
    raiz = ctk.CTk()
    ctk.set_widget_scaling(1.0)
    raiz.geometry("420x140+-4000+-4000")
    try:
        # 1. entrar en la tele arranca; pasar por las letras no
        print("\n=== 1. entrar en la tele arranca; pasar por las letras no")
        marco, quieto = nuevo(raiz)
        an = ta.TituloAnimado(quieto, MARCAS, FONDO, medida_720)
        puntero.letras(quieto)
        entra(quieto)
        raiz.update()
        corre(raiz, 0.12)
        comprueba("por las letras no aparece la etiqueta",
                  encima(marco) is None)
        puntero.tele(quieto)
        entra(quieto)
        raiz.update()
        et = encima(marco)
        comprueba("al entrar en la tele aparece la etiqueta de encima",
                  et is not None)
        if et is not None:
            comprueba("es hermana de quieto y está justo encima",
                      (et.master is quieto.master
                       and et.winfo_x() == quieto.winfo_x()
                       and et.winfo_y() == quieto.winfo_y()
                       and et.winfo_width() == quieto.winfo_width()
                       and et.winfo_height() == quieto.winfo_height()))
        an.detener()
        marco.destroy()
        raiz.update()

        # 2. con el puntero dentro sigue en marcha pasada la entrada;
        #    la nieve cambia entre cuadros
        print("\n=== 2. sigue dentro pasada la entrada y la nieve cambia")
        an, marco, quieto = arranca(raiz, puntero)
        comprueba("la animación empieza", encima(marco) is not None)
        espera(raiz, lambda: an._t >= 1.6, 2.2)
        ancho, alto = 720, ALTO_720
        m = muestras_quietas(0.5)
        a = an._componer(2.00, None, m)
        b = an._componer(2.04, None, m)
        letras = mascara_letras(ancho, alto)
        caja = letras.getbbox()
        cambios = 0
        if caja:
            da = a.crop(caja)
            db = b.crop(caja)
            d = ImageChops.difference(da, db).convert("L")
            cambios = sum(d.histogram()[9:])
        comprueba("la nieve cambia entre dos cuadros", cambios > 20)
        corre(raiz, 1.65)
        comprueba("sigue en marcha pasada la entrada (t > %.1f)"
                  % M["ENTRADA"], an._t > M["ENTRADA"] and
                  encima(marco) is not None)
        an.detener()
        marco.destroy()
        raiz.update()

        # 3a. al salir acaba en SALE s y quita la etiqueta
        print("\n=== 3. al salir acaba en SALE s y quita la etiqueta")
        an, marco, quieto = arranca(raiz, puntero)
        corre(raiz, M["SALIDA_MINIMA"] + 0.12)
        puntero.fuera(quieto)
        sal(quieto)
        t_sal = time.perf_counter()
        acabo = espera(raiz, lambda: encima(marco) is None, 2.0)
        dura = time.perf_counter() - t_sal
        comprueba("al salir acaba quitando la etiqueta", acabo)
        comprueba("tarda SALE s (±0,3): %.2f" % dura,
                  abs(dura - M["SALE"]) <= 0.3)
        marco.destroy()
        raiz.update()

        # 3b. si sale antes de SALIDA_MINIMA, espera a ella y también acaba
        print("\n=== 3b. si sale antes de SALIDA_MINIMA espera y acaba")
        an, marco, quieto = arranca(raiz, puntero)
        puntero.fuera(quieto)
        sal(quieto)
        t_sal = time.perf_counter()
        acabo = espera(raiz, lambda: encima(marco) is None, 3.6)
        dura = time.perf_counter() - t_sal
        esperado = M["SALIDA_MINIMA"] + M["SALE"]
        comprueba("sale pronto y también acaba", acabo)
        comprueba("respeta SALIDA_MINIMA + SALE: %.2f (esperado %.2f)"
                  % (dura, esperado),
                  abs(dura - esperado) <= 0.35)
        marco.destroy()
        raiz.update()

        # 4. volver a entrar durante la salida: termina y vuelve a empezar
        print("\n=== 4. volver a entrar durante la salida vuelve a empezar")
        an, marco, quieto = arranca(raiz, puntero)
        corre(raiz, M["SALIDA_MINIMA"] + 0.12)
        puntero.fuera(quieto)
        sal(quieto)
        t_sal = time.perf_counter()
        corre(raiz, 0.25)
        comprueba("durante la salida no la corta volver a entrar",
                  encima(marco) is not None)
        puntero.tele(quieto)
        entra(quieto)
        raiz.update()
        comprueba("entrar durante la salida no la corta en el acto",
                  encima(marco) is not None)
        espera(raiz, lambda: time.perf_counter() - t_sal >= M["SALE"] + 0.25,
               2.0)
        raiz.update()
        comprueba("al acabar la salida sigue puesta y ha vuelto a empezar",
                  encima(marco) is not None and an._t < 0.6)
        an.detener()
        marco.destroy()
        raiz.update()

        # 5. señal: mover sube la energía, quieto decae; luz arriba/abajo
        print("\n=== 5. señal y luz de la nieve")
        s = ta.Senal()
        s.avanza(0.0)
        s.mueve(0.5, 0.1)
        s.avanza(0.1)
        e0 = s.energia
        s.mueve(0.5, 0.5)
        s.avanza(0.2)
        e1 = s.energia
        comprueba("mover el ratón sube la energía", e1 > e0)
        s.avanza(0.4)          # 0,2 s más tarde, sin mover
        e2 = s.energia
        comprueba("quieto, la energía decae", e2 < e1)
        comprueba("la energía queda entre 0 y 1", 0.0 <= e2 <= 1.0)

        def luz_media(altura, y0, y1):
            tabla = ta.tabla_luz(muestras_quietas(altura), 0.3, 20)
            mitad = tabla.crop((0, int(20 * y0), tabla.width, int(20 * y1)))
            return ImageStat.Stat(mitad).mean[0]

        comprueba("con el puntero arriba la luz está arriba",
                  luz_media(0.1, 0, 0.5) > luz_media(0.1, 0.5, 1))
        comprueba("con el puntero abajo la luz está abajo",
                  luz_media(0.9, 0.5, 1) > luz_media(0.9, 0, 0.5))
        an, marco, quieto = arranca(raiz, puntero)
        ancho, alto = 720, ALTO_720
        m_arriba = muestras_quietas(0.1)
        m_abajo = muestras_quietas(0.9)
        im_arriba = an._componer(2.2, None, m_arriba)
        im_abajo = an._componer(2.2, None, m_abajo)
        letras = mascara_letras(ancho, alto).load()
        c = META["nieve"][-1].lstrip("#")
        tonos = {tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))}
        mitad = alto // 2

        def claros(img, desde, hasta):
            n = 0
            for y in range(desde, hasta):
                for x in range(ancho):
                    if letras[x, y] > 200 and img.getpixel((x, y)) in tonos:
                        n += 1
            return n

        ca = claros(im_arriba, 0, mitad) + claros(im_abajo, mitad, alto)
        arriba_a = claros(im_arriba, 0, mitad)
        arriba_b = claros(im_arriba, mitad, alto)
        abajo_a = claros(im_abajo, 0, mitad)
        abajo_b = claros(im_abajo, mitad, alto)
        comprueba("la nieve existe y su luz sigue la altura del puntero",
                  ca > 50 and arriba_a > arriba_b and abajo_b > abajo_a)
        an.detener()
        marco.destroy()
        raiz.update()

        # 5b. con la animación en marcha, el puntero llega a la señal
        print("\n=== 5b. el puntero mueve la señal de la animación")
        an, marco, quieto = arranca(raiz, puntero)
        corre(raiz, 0.2)
        comprueba("quieto no hay energía", an._senal.energia < 0.01)
        puntero.tele(quieto, altura=0.95)
        espera(raiz, lambda: an._senal.energia > 0.05, 0.5)
        comprueba("mover el puntero agita la señal", an._senal.energia > 0.05)
        corre(raiz, 0.4)
        comprueba("y la señal baja con él", an._senal.altura > 0.8)
        # La luz va por sitio del nombre: igual con la nieve a medias o llena.
        grano = Image.new("L", (100, 20), 0)
        m = [(i / (int(M["MUESTRAS"]) - 1), 0.0)
             for i in range(int(M["MUESTRAS"]))]
        lleno = an._color_nieve(grano, 1.0, m, 0.0, 100)
        medio = an._color_nieve(grano.crop((0, 0, 40, 20)), 1.0, m, 0.0, 100)
        comprueba("con la nieve a medias la señal no se comprime",
                  diff_media(medio, lleno.crop((0, 0, 40, 20))) == 0)
        an.detener()
        marco.destroy()
        raiz.update()

        # 6. hay nieve en las letras y nunca fuera de ellas
        print("\n=== 6. nieve en las letras y nunca fuera de ellas")
        an, marco, quieto = arranca(raiz, puntero)
        ancho, alto = 720, ALTO_720
        m = muestras_quietas(0.5)
        t = 2.2
        compuesto = an._componer(t, None, m)
        indice = an._indice_tele(t, None)
        tele = an._cuadro_tele(indice)
        ref = an._base.copy()
        ref.paste(tele, (0, 0), tele)
        dif = ImageChops.difference(compuesto, ref).convert("L")
        letras = mascara_letras(ancho, alto).load()
        dentro = fuera = 0
        for y in range(alto):
            for x in range(ancho):
                if dif.getpixel((x, y)) > 4:
                    if letras[x, y] > 0:
                        dentro += 1
                    else:
                        fuera += 1
        comprueba("hay nieve dentro de las letras", dentro > 100)
        comprueba("no hay nieve fuera de las letras (hueco, fondo, tele)",
                  fuera == 0)
        an.detener()
        marco.destroy()
        raiz.update()

        # 7. primer cuadro y último de la salida casi iguales al quieto
        print("\n=== 7. primer cuadro y último de la salida como el quieto")
        an, marco, quieto = arranca(raiz, puntero)
        ancho, alto = 720, ALTO_720
        q = quieto_de(ancho, alto)
        m = muestras_quietas(0.5)
        primero = an._componer(0.0, None, m)
        d1 = diff_media(primero, q)
        comprueba("primer cuadro casi igual al quieto (%.2f < 2)" % d1,
                  d1 < 2.0)
        ultimo = an._componer(M["ENTRADA"], M["SALE"] - 0.001, m)
        d2 = diff_media(ultimo, q)
        comprueba("último de la salida casi igual al quieto (%.2f < 2)" % d2,
                  d2 < 2.0)
        an.detener()
        marco.destroy()
        raiz.update()

        # 8. lo que ya se probaba y sigue valiendo
        print("\n=== 8. cambio de medida, destruir, sin animaciones, ocultar")
        # 8a. cambio de medida (por su cuenta y por _ajusta_titulo)
        medida = [137, 17]
        marco, quieto = nuevo(raiz)
        an = ta.TituloAnimado(quieto, MARCAS, FONDO, lambda: tuple(medida))
        puntero.tele(quieto, ancho=137, alto=17)
        entra(quieto)
        raiz.update()
        comprueba("antes del cambio está en marcha", encima(marco) is not None)
        medida[:] = [220, 27]
        corre(raiz, 0.2)
        comprueba("al cambiar la medida se quita la etiqueta",
                  encima(marco) is None)
        an.detener()
        marco.destroy()
        raiz.update()

        import iptv_player as app
        marco, quieto = nuevo(raiz)
        an = ta.TituloAnimado(quieto, MARCAS, FONDO, medida_720)
        class _Ajuste(app.LiveApp):
            def __init__(self, marco, anim):
                self.titulo = marco
                self.img_titulo = ctk.CTkImage(
                    Image.new("RGBA", (2400, 292), (0, 0, 0, 0)),
                    size=(1, 1))
                self._titulo_animado = anim

            def _escala(self):
                return 1.0

        puntero.tele(quieto)
        entra(quieto)
        raiz.update()
        doble = _Ajuste(marco, an)
        app.LiveApp._ajusta_titulo(doble)
        raiz.update()
        comprueba("_ajusta_titulo quita la etiqueta al cambiar el ancho",
                  encima(marco) is None)
        comprueba("y el dibujo quieto toma el ancho nuevo",
                  doble.img_titulo.cget("size")[0]
                  == round(marco.winfo_width()))
        an.detener()
        marco.destroy()
        raiz.update()

        # 8b. destruir la ventana a mitad
        print("\n=== 8b. destruir la ventana a mitad")
        top = tk.Toplevel(raiz)
        top.geometry("420x140+-4000+-4000")
        errores = []
        raiz.report_callback_exception = lambda *a: errores.append(a)
        marco, quieto = nuevo(top)
        an = ta.TituloAnimado(quieto, MARCAS, FONDO, medida_720)
        puntero.tele(quieto)
        entra(quieto)
        raiz.update()
        comprueba("la animación está en marcha", encima(marco) is not None)
        try:
            top.destroy()
            raiz.update()
            fallo = None
        except Exception as e:                          # noqa: BLE001
            fallo = e
        comprueba("destruir a mitad no lanza nada", fallo is None)
        comprueba("se para sola: sin excepciones ni after colgando",
                  not errores and an._etiqueta is None and an._after is None)
        try:
            an.detener()
            late = None
        except Exception as e:                          # noqa: BLE001
            late = e
        comprueba("detener después sigue siendo inofensivo", late is None)
        raiz.report_callback_exception = lambda *a: None

        # 8c. con las animaciones desactivadas no arranca
        print("\n=== 8c. con las animaciones desactivadas no arranca")
        ta.animaciones_activadas = lambda: False
        try:
            marco, quieto = nuevo(raiz)
            an = ta.TituloAnimado(quieto, MARCAS, FONDO, medida_720)
            puntero.tele(quieto)
            entra(quieto)
            raiz.update()
            corre(raiz, 0.15)
            comprueba("no aparece la etiqueta", encima(marco) is None)
            an.detener()
            marco.destroy()
            raiz.update()
        finally:
            ta.animaciones_activadas = lambda: True

        # 8d. si se oculta el título, se para
        print("\n=== 8d. si el título se oculta se para")
        an, marco, quieto = arranca(raiz, puntero)
        marco.pack_forget()
        corre(raiz, 0.2)
        comprueba("se quita la etiqueta y no queda after pendiente",
                  encima(marco) is None and an._after is None)
        marco.destroy()
        raiz.update()

        # 8e. con la ventana atascada se saltan cuadros
        print("\n=== 8e. con la ventana atascada se saltan cuadros")
        marco, quieto = nuevo(raiz)
        an = ta.TituloAnimado(quieto, MARCAS, FONDO, medida_720)
        pintados = []
        original = an._pinta
        an._pinta = lambda i: (pintados.append(i), original(i))
        puntero.tele(quieto)
        entra(quieto)
        raiz.update()
        inicio = time.perf_counter()
        while time.perf_counter() - inicio < 0.8:
            time.sleep(0.12)
            raiz.update()
        dura = time.perf_counter() - inicio
        comprueba("con la ventana atascada se pinta menos de 30 fps",
                  2 <= len(pintados) < int(dura * 20))
        comprueba("y la animación sigue viva con el puntero dentro",
                  encima(marco) is not None)
        an.detener()
        marco.destroy()
        raiz.update()

        # 8f. ficheros que faltan o están rotos
        print("\n=== 8f. ficheros que faltan o están rotos")
        tmp = tempfile.mkdtemp(prefix="piedrasonic-titulo-")
        try:
            avisos = []
            ta.registro.apunta = lambda *a, **k: avisos.append((a, k))
            casos = []
            # sin titulo.json
            d1 = os.path.join(tmp, "sin_json")
            os.makedirs(d1)
            shutil.copy(os.path.join(MARCAS, "titulo.png"),
                        os.path.join(d1, "titulo.png"))
            casos.append(("falta titulo.json", d1))
            # json roto
            d2 = os.path.join(tmp, "json_roto")
            os.makedirs(d2)
            with open(os.path.join(d2, "titulo.json"), "w",
                      encoding="utf-8") as fh:
                fh.write("{esto no es json")
            casos.append(("json roto", d2))
            # sin titulo.webp
            d3 = os.path.join(tmp, "sin_webp")
            os.makedirs(d3)
            for nombre in ("titulo.json", "titulo.png"):
                shutil.copy(os.path.join(MARCAS, nombre),
                            os.path.join(d3, nombre))
            casos.append(("falta titulo.webp", d3))
            # webp roto
            d4 = os.path.join(tmp, "webp_roto")
            os.makedirs(d4)
            for nombre in ("titulo.json", "titulo.png"):
                shutil.copy(os.path.join(MARCAS, nombre),
                            os.path.join(d4, nombre))
            with open(os.path.join(d4, "titulo.webp"), "w",
                      encoding="utf-8") as fh:
                fh.write("esto no es un WebP")
            casos.append(("webp roto", d4))
            for nombre, carpeta in casos:
                antes = len(avisos)
                m, q = nuevo(raiz)
                a = ta.TituloAnimado(q, carpeta, FONDO, medida_720)
                puntero.tele(q)
                entra(q)
                raiz.update()
                comprueba("%s: no arranca y lo apunta" % nombre,
                          encima(m) is None and len(avisos) > antes)
                # no se reintenta al volver a entrar
                puntero.fuera(q)
                sal(q)
                puntero.tele(q)
                entra(q)
                raiz.update()
                comprueba("%s: no se reintenta" % nombre,
                          len(avisos) == antes + 1)
                a.detener()
                m.destroy()
                raiz.update()
        finally:
            ta.registro.apunta = orig_apunta
            shutil.rmtree(tmp, ignore_errors=True)

        # 9. rendimiento a 720 px
        print("\n=== 9. rendimiento a 720 px")
        an, marco, quieto = arranca(raiz, puntero)
        m = muestras_quietas(0.5)
        for i in range(2):
            an._componer(2.0 + i / 30.0, None, m)
        cuadros = 30
        t0 = time.perf_counter()
        for i in range(cuadros):
            an._componer(2.0 + i / 30.0, None, m)
        ms = (time.perf_counter() - t0) * 1000.0 / cuadros
        print("   ms medios por cuadro a 720 px: %.2f" % ms)
        comprueba("componer un cuadro a 720 px tarda menos de 12 ms de media",
                  ms < 12.0)
        an.detener()
        marco.destroy()
        raiz.update()
    finally:
        ta.posicion_puntero = orig_pos
        ta.animaciones_activadas = orig_anim
        ta.registro.apunta = orig_apunta
        try:
            raiz.destroy()
        except Exception:
            pass

    print("\n--- %s" % ("BIEN" if not MAL else "MAL: " + "; ".join(MAL)))
    return 0 if not MAL else 1


if __name__ == "__main__":
    sys.exit(main())
