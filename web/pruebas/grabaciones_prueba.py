"""Prueba del explorador de grabaciones: `psr.grabaciones` y sus rutas web.

Sin red ni ffmpeg: una carpeta temporal con ficheros de mentira y el servidor
de verdad en 127.0.0.1. Comprueba:

    listar     los tres órdenes en las dos direcciones, valores desconocidos,
               subcarpetas, .srt como chapa y .srt huérfano como fila
    resolver   `..`, rutas absolutas y enlaces simbólicos que escapan
    borrar     quita el .ts y su .srt; rechaza el .part y lo que sale
    borrar_todas  quita lo terminado (con .srt y subcarpetas), deja los .part,
               sigue con los fallos y sube el OSError de una raíz ilegible
    web        la página, el orden, descargar y borrar (400 / 409 / 404 / 200),
               sin testigo CSRF (400) y la confirmación sin JavaScript;
               «borrar todas» con su aviso y sus recuentos

Uso:
    python pruebas\\grabaciones_prueba.py
"""
import http.cookiejar
import json
import os
import pathlib
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from psr import grabaciones  # noqa
from psr.config import Config  # noqa
from psr.registro import configurar  # noqa
from psr.seguridad import Sesiones, hashear_contrasena  # noqa
from psr.tareas import AlmacenTareas  # noqa
from psr.web import vistas  # noqa
from psr.web.servidor import Servidor  # noqa

USUARIO = "jefe"
CLAVE = "una-clave-larga-de-prueba"
HACE_UN_DIA = 86400

mal = []


def comprueba(que, condicion, detalle=""):
    print("   %-58s %s%s" % (que, "bien" if condicion else "MAL",
                             "" if condicion else "  <- " + detalle))
    if not condicion:
        mal.append(que)


def crea(carpeta, ruta, tamano, hace_s):
    """Un fichero de `tamano` bytes con la fecha de hace `hace_s` segundos."""
    camino = os.path.join(carpeta, *ruta.split("/"))
    os.makedirs(os.path.dirname(camino), exist_ok=True)
    with open(camino, "wb") as f:
        f.write(b"x" * tamano)
    ts = time.time() - hace_s
    os.utime(camino, (ts, ts))
    return camino


def monta(carpeta):
    """Tres vídeos, uno con .srt, otro en subcarpeta, un .part y un .srt suelto."""
    crea(carpeta, "b-partido.ts", 3000, 3 * HACE_UN_DIA)
    crea(carpeta, "b-partido.srt", 10, 3 * HACE_UN_DIA)
    crea(carpeta, "a-noticias.mkv", 1000, 1 * HACE_UN_DIA)
    crea(carpeta, "serie/c-capitulo.mp4", 2000, 2 * HACE_UN_DIA)
    crea(carpeta, "d-vivo.part", 500, 10)
    crea(carpeta, "e-suelto.srt", 5, 5 * HACE_UN_DIA)
    crea(carpeta, "notas.txt", 7, 1)


def nombres(filas):
    return [f["nombre"] for f in filas]


def prueba_listar(carpeta):
    print("\n--- listar")
    filas = grabaciones.listar(carpeta)
    comprueba("por defecto: fecha descendente",
              nombres(filas) == ["d-vivo.part", "a-noticias.mkv", "c-capitulo.mp4",
                                 "b-partido.ts", "e-suelto.srt"], str(nombres(filas)))
    comprueba("ignora lo que no es vídeo", "notas.txt" not in nombres(filas))
    comprueba("fecha ascendente", nombres(grabaciones.listar(carpeta, "fecha", "asc"))[0]
              == "e-suelto.srt")
    comprueba("nombre ascendente", nombres(grabaciones.listar(carpeta, "nombre", "asc"))
              == ["a-noticias.mkv", "b-partido.ts", "c-capitulo.mp4", "d-vivo.part",
                  "e-suelto.srt"])
    comprueba("nombre descendente", nombres(grabaciones.listar(carpeta, "nombre", "desc"))[0]
              == "e-suelto.srt")
    comprueba("tamaño descendente", nombres(grabaciones.listar(carpeta, "tamano", "desc"))[0]
              == "b-partido.ts")
    comprueba("tamaño ascendente", nombres(grabaciones.listar(carpeta, "tamano", "asc"))[0]
              == "e-suelto.srt")
    comprueba("valores desconocidos: fecha descendente",
              nombres(grabaciones.listar(carpeta, "color", "arriba")) == nombres(filas))
    por_nombre = {f["nombre"]: f for f in filas}
    comprueba("el .srt va de chapa de su vídeo, sin fila propia",
              por_nombre["b-partido.ts"]["srt"] and "b-partido.srt" not in por_nombre)
    comprueba("un .srt sin vídeo sí tiene fila", "e-suelto.srt" in por_nombre)
    comprueba("el .part se marca en curso",
              por_nombre["d-vivo.part"]["en_curso"] and not por_nombre["b-partido.ts"]["en_curso"])
    comprueba("recorre subcarpetas, con ruta relativa y barras normales",
              por_nombre["c-capitulo.mp4"]["ruta_relativa"] == "serie/c-capitulo.mp4")
    comprueba("trae bytes y mtime", por_nombre["b-partido.ts"]["bytes"] == 3000
              and por_nombre["b-partido.ts"]["mtime"] > 0)
    comprueba("uso: suma los bytes", grabaciones.uso(filas) == 3000 + 1000 + 2000 + 500 + 5,
              str(grabaciones.uso(filas)))
    try:
        grabaciones.listar(os.path.join(carpeta, "no-existe"))
        comprueba("una carpeta que no existe da OSError", False)
    except OSError:
        comprueba("una carpeta que no existe da OSError", True)
    vacia = tempfile.mkdtemp(prefix="psr-vacia-")
    try:
        comprueba("carpeta vacía: lista vacía", grabaciones.listar(vacia) == [])
    finally:
        shutil.rmtree(vacia, ignore_errors=True)


def prueba_listar_tolerante(carpeta):
    print("\n--- listar sin fallar por un fichero o una subcarpeta")
    original_fila = grabaciones._fila
    original_walk = grabaciones.os.walk

    def fila_que_falla(base, ruta):
        if ruta.name == "a-noticias.mkv":
            raise FileNotFoundError("renombrado al acabar")
        return original_fila(base, ruta)

    def walk_con_subcarpeta_ilegible(base, onerror=None):
        onerror(PermissionError(13, "sin permiso", os.path.join(str(base), "privada")))
        return original_walk(base, onerror=onerror)

    def walk_con_raiz_ilegible(base, onerror=None):
        onerror(PermissionError(13, "sin permiso", str(base)))
        return iter(())

    try:
        grabaciones._fila = fila_que_falla
        filas = grabaciones.listar(carpeta)
        comprueba("un fichero que desaparece se salta y el resto sale",
                  "a-noticias.mkv" not in nombres(filas) and "b-partido.ts" in nombres(filas),
                  str(nombres(filas)))
        grabaciones._fila = original_fila
        grabaciones.os.walk = walk_con_subcarpeta_ilegible
        comprueba("una subcarpeta sin permiso se salta",
                  "b-partido.ts" in nombres(grabaciones.listar(carpeta)))
        grabaciones.os.walk = walk_con_raiz_ilegible
        try:
            grabaciones.listar(carpeta)
            comprueba("la carpeta raíz ilegible sí da OSError", False)
        except OSError:
            comprueba("la carpeta raíz ilegible sí da OSError", True)
    finally:
        grabaciones._fila = original_fila
        grabaciones.os.walk = original_walk


def prueba_resolver_y_borrar(carpeta):
    print("\n--- resolver y borrar")
    for ruta in ("../fuera.ts", "serie/../../fuera.ts", "/etc/passwd", "C:/Windows/x.ts",
                 "\\\\servidor\\x.ts", "C:x.ts", "c:\\x.ts", "", "serie/.."):
        try:
            grabaciones.resolver(carpeta, ruta)
            comprueba("rechaza «%s»" % ruta, False)
        except ValueError:
            comprueba("rechaza «%s»" % ruta, True)
    esperada = os.path.realpath(os.path.join(carpeta, "serie", "c-capitulo.mp4"))
    comprueba("acepta una ruta de subcarpeta",
              str(grabaciones.resolver(carpeta, "serie/c-capitulo.mp4")) == esperada)

    fuera = tempfile.mkdtemp(prefix="psr-fuera-")
    try:
        ajeno = crea(fuera, "ajeno.ts", 10, 10)
        try:
            os.symlink(fuera, os.path.join(carpeta, "enlace"), target_is_directory=True)
            hay_enlace = True
        except (OSError, NotImplementedError):
            hay_enlace = False      # Windows sin permiso de enlaces simbólicos
        if hay_enlace:
            try:
                grabaciones.resolver(carpeta, "enlace/ajeno.ts")
                comprueba("rechaza un enlace simbólico que escapa", False)
            except ValueError:
                comprueba("rechaza un enlace simbólico que escapa", True)
            comprueba("y no lo lista", "ajeno.ts" not in nombres(grabaciones.listar(carpeta)))
            os.unlink(os.path.join(carpeta, "enlace"))
        else:
            print("   (sin permiso para enlaces simbólicos: caso omitido)")
        try:
            grabaciones.borrar(carpeta, "../" + os.path.basename(fuera) + "/ajeno.ts")
            comprueba("borrar fuera de la carpeta se rechaza", False)
        except ValueError:
            comprueba("borrar fuera de la carpeta se rechaza", os.path.exists(ajeno))
    finally:
        shutil.rmtree(fuera, ignore_errors=True)

    try:
        grabaciones.borrar(carpeta, "d-vivo.part")
        comprueba("el .part no se borra", False)
    except grabaciones.GrabacionEnCurso:
        comprueba("el .part no se borra", os.path.exists(os.path.join(carpeta, "d-vivo.part")))
    try:
        grabaciones.borrar(carpeta, "no-existe.ts")
        comprueba("borrar lo que no existe da FileNotFoundError", False)
    except FileNotFoundError:
        comprueba("borrar lo que no existe da FileNotFoundError", True)
    quitadas = grabaciones.borrar(carpeta, "b-partido.ts")
    comprueba("borrar quita el .ts y su .srt",
              quitadas == ["b-partido.ts", "b-partido.srt"]
              and not os.path.exists(os.path.join(carpeta, "b-partido.ts"))
              and not os.path.exists(os.path.join(carpeta, "b-partido.srt")), str(quitadas))
    quitadas = grabaciones.borrar(carpeta, "e-suelto.srt")
    comprueba("un .srt suelto se borra solo", quitadas == ["e-suelto.srt"], str(quitadas))
    quitadas = grabaciones.borrar(carpeta, "serie/c-capitulo.mp4")
    comprueba("sin .srt borra solo el vídeo", quitadas == ["serie/c-capitulo.mp4"], str(quitadas))


def prueba_borrar_todas():
    print("\n--- borrar_todas")
    base = tempfile.mkdtemp(prefix="psr-borrar-todas-")
    try:
        crea(base, "uno.ts", 3000, 20)
        crea(base, "uno.srt", 10, 20)
        crea(base, "serie/capitulo.mp4", 2000, 10)
        crea(base, "suelto.srt", 5, 30)
        crea(base, "en-marcha.part", 500, 1)
        crea(base, "notas.txt", 7, 1)
        resultado = grabaciones.borrar_todas(base)
        comprueba("quita vídeos, sus .srt, .srt huérfanos y subcarpetas",
                  resultado["borradas"] == 3
                  and sorted(resultado["quitadas"]) == ["serie/capitulo.mp4", "suelto.srt",
                                                        "uno.srt", "uno.ts"]
                  and not os.path.exists(os.path.join(base, "uno.ts"))
                  and not os.path.exists(os.path.join(base, "uno.srt"))
                  and not os.path.exists(os.path.join(base, "serie", "capitulo.mp4"))
                  and not os.path.exists(os.path.join(base, "suelto.srt")),
                  str(resultado))
        comprueba("deja el .part, lo cuenta y no lo toca",
                  resultado["en_curso"] == 1
                  and os.path.exists(os.path.join(base, "en-marcha.part")))
        comprueba("sin fallos y sin tocar lo que no es vídeo",
                  resultado["fallos"] == [] and os.path.exists(os.path.join(base, "notas.txt")))
    finally:
        shutil.rmtree(base, ignore_errors=True)

    base = tempfile.mkdtemp(prefix="psr-borrar-todas-fallo-")
    unlink_original = pathlib.Path.unlink

    def unlink_que_falla(self, *args, **kwargs):
        if self.name == "a-falla.ts":
            raise PermissionError(13, "sin permiso", str(self))
        return unlink_original(self, *args, **kwargs)

    try:
        crea(base, "a-falla.ts", 100, 10)
        crea(base, "b-sigue.ts", 100, 10)
        pathlib.Path.unlink = unlink_que_falla
        resultado = grabaciones.borrar_todas(base)
        comprueba("un unlink que falla queda en fallos y los demás se borran",
                  resultado["borradas"] == 1
                  and [f[0] for f in resultado["fallos"]] == ["a-falla.ts"]
                  and "sin permiso" in resultado["fallos"][0][1]
                  and os.path.exists(os.path.join(base, "a-falla.ts"))
                  and not os.path.exists(os.path.join(base, "b-sigue.ts")),
                  str(resultado))
    finally:
        pathlib.Path.unlink = unlink_original
        shutil.rmtree(base, ignore_errors=True)

    base = tempfile.mkdtemp(prefix="psr-borrar-todas-valueerror-")
    borrar_original = grabaciones.borrar

    def borrar_que_falla(directorio, ruta_relativa):
        if ruta_relativa == "a-rara.ts":
            raise ValueError("la ruta debe ser relativa a la carpeta de grabaciones: c:x.ts")
        return borrar_original(directorio, ruta_relativa)

    try:
        crea(base, "a-rara.ts", 100, 10)
        crea(base, "b-buena.ts", 100, 10)
        grabaciones.borrar = borrar_que_falla
        resultado = grabaciones.borrar_todas(base)
        comprueba("un ValueError de borrar queda en fallos y los demás se borran",
                  resultado["borradas"] == 1
                  and [f[0] for f in resultado["fallos"]] == ["a-rara.ts"]
                  and "c:x.ts" in resultado["fallos"][0][1]
                  and os.path.exists(os.path.join(base, "a-rara.ts"))
                  and not os.path.exists(os.path.join(base, "b-buena.ts")),
                  str(resultado))
    finally:
        grabaciones.borrar = borrar_original
        shutil.rmtree(base, ignore_errors=True)

    try:
        grabaciones.borrar_todas(os.path.join(tempfile.gettempdir(), "psr-no-existe-nunca"))
        comprueba("una raíz ilegible sube OSError", False)
    except OSError:
        comprueba("una raíz ilegible sube OSError", True)


def prueba_resumen_borrar_todas():
    print("\n--- resumen de borrar todas")
    fila = {"nombre": "uno.ts", "bytes": 1024 ** 3, "mtime": 0,
            "srt": False, "en_curso": False}
    _, detalle = vistas._resumen_borrar_todas([fila])
    comprueba("sin .srt, una sola: «Se borra del disco.»",
              detalle == "Se borra del disco.", detalle)
    _, detalle = vistas._resumen_borrar_todas([dict(fila, srt=True)])
    comprueba("con .srt, una sola: «con su .srt»",
              detalle == "Se borra del disco con su .srt.", detalle)
    dos = [fila, dict(fila, nombre="dos.mp4")]
    _, detalle = vistas._resumen_borrar_todas(dos)
    comprueba("sin .srt, varias: «Se borran del disco.»",
              detalle == "Se borran del disco.", detalle)
    _, detalle = vistas._resumen_borrar_todas([dict(dos[0], srt=True), dos[1]])
    comprueba("con .srt, varias: «con sus .srt»",
              detalle == "Se borran del disco con sus .srt.", detalle)


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Navegador:
    """Cliente HTTP con galletas; las redirecciones se miran, no se siguen."""

    def __init__(self, base):
        self.base = base
        self.abridor = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            _SinRedirecciones())

    def pide(self, ruta, campos=None, json_=False):
        """(código, cabecera Location, cuerpo)."""
        datos = urllib.parse.urlencode(campos).encode("utf-8") if campos is not None else None
        req = urllib.request.Request(self.base + ruta, data=datos)
        if json_:
            req.add_header("Accept", "application/json")
        try:
            r = self.abridor.open(req, timeout=20)
        except urllib.error.HTTPError as e:
            r = e
        codigo = r.status if hasattr(r, "status") else r.code
        self.cabeceras = r.headers
        return codigo, r.headers.get("Location", ""), r.read().decode("utf-8", "replace")


def prueba_web(nav, csrf, carpeta, tareas):
    print("\n--- web")
    codigo, _, html = nav.pide("/grabaciones")
    comprueba("la página sale (200) con su título", codigo == 200 and "<h1>Grabaciones</h1>" in html,
              str(codigo))
    comprueba("y la navegación tiene Grabaciones entre Tareas y Opciones",
              html.index('href="/tareas"') < html.index('href="/grabaciones"')
              < html.index('href="/opciones"'))
    comprueba("enseña ocupado y diálogo de borrar",
              "En grabaciones:" in html and 'id="dialogo-borrar-grabacion"' in html)
    comprueba("el .part sale como «Grabando» y sin acciones",
              "Grabando</span>" in html and html.count("Borrar d-vivo") == 0)
    comprueba("el .srt va como chapa", '>.srt</span>' in html)
    primero = lambda t: html.index(t)  # noqa: E731
    comprueba("por defecto, fecha descendente",
              primero("d-vivo.part") < primero("a-noticias.mkv") < primero("b-partido.ts"))
    _, _, html = nav.pide("/grabaciones?orden=nombre&dir=desc")
    comprueba("?orden=nombre&dir=desc ordena y marca el activo",
              html.index("e-suelto.srt") < html.index("a-noticias.mkv")
              and 'aria-current="true"' in html and "Ordenado de la Z a la A" in html)
    _, _, html = nav.pide("/grabaciones?orden=tamano&dir=asc")
    comprueba("?orden=tamano&dir=asc ordena por tamaño",
              html.index("e-suelto.srt") < html.index("b-partido.ts"))
    codigo, _, html = nav.pide("/grabaciones?orden=<script>&dir=zzz")
    comprueba("valores raros: página normal y nada sin escapar", codigo == 200 and "<script>" not in html)

    crea(carpeta, "raro & 'x'.ts", 100, 5)
    _, _, html = nav.pide("/grabaciones")
    comprueba("los nombres se escapan con html.escape",
              "raro &amp; &#x27;x&#x27;.ts" in html and "raro & 'x'" not in html)
    comprueba("y en las URLs se codifican con quote", "f=raro%20%26%20%27x%27.ts" in html)
    os.unlink(os.path.join(carpeta, "raro & 'x'.ts"))

    print("\n--- web: descargar")
    codigo, _, cuerpo = nav.pide("/grabaciones/descargar?f=b-partido.ts")
    comprueba("descarga un fichero", codigo == 200 and len(cuerpo) == 3000, str(codigo))
    codigo, _, cuerpo = nav.pide("/grabaciones/descargar?f=serie%2Fc-capitulo.mp4")
    comprueba("y uno de una subcarpeta", codigo == 200 and len(cuerpo) == 2000, str(codigo))
    for f in ("../fuera.ts", "/etc/passwd", "serie/../../x.ts", ""):
        codigo, _, _ = nav.pide("/grabaciones/descargar?f=" + urllib.parse.quote(f, safe=""))
        comprueba("descargar «%s» se rechaza (400)" % f, codigo == 400, str(codigo))
    codigo, _, _ = nav.pide("/grabaciones/descargar?f=d-vivo.part")
    comprueba("descargar un .part da 409", codigo == 409, str(codigo))
    codigo, _, _ = nav.pide("/grabaciones/descargar?f=no-existe.ts")
    comprueba("descargar lo que no existe da 404", codigo == 404, str(codigo))

    nombre_raro = "Canción ñandú 'x'.ts"
    crea(carpeta, nombre_raro, 50, 5)
    codigo, _, _ = nav.pide("/grabaciones/descargar?f=" + urllib.parse.quote(nombre_raro, safe=""))
    cd = nav.cabeceras.get("Content-Disposition", "")
    comprueba("Content-Disposition con nombre no ASCII: reserva con «?» y forma UTF-8",
              codigo == 200 and 'filename="Canci?n ?and? \'x\'.ts"' in cd
              and "filename*=UTF-8''Canci%C3%B3n" in cd, cd)
    comprueba("el .ts se sirve como video/mp2t", nav.cabeceras.get("Content-Type") == "video/mp2t")
    os.unlink(os.path.join(carpeta, nombre_raro))
    nav.pide("/grabaciones/descargar?f=a-noticias.mkv")
    comprueba("el .mkv no se sirve como video/mp2t",
              nav.cabeceras.get("Content-Type") != "video/mp2t", str(nav.cabeceras.get("Content-Type")))

    print("\n--- web: borrar")
    ruta = os.path.join(carpeta, "b-partido.ts")
    codigo, _, _ = nav.pide("/grabaciones/borrar", {"f": "b-partido.ts", "confirmar": "1"})
    comprueba("sin testigo CSRF da 400 y no borra", codigo == 400 and os.path.exists(ruta), str(codigo))
    for f in ("../fuera.ts", "/etc/passwd"):
        codigo, _, _ = nav.pide("/grabaciones/borrar", {"csrf": csrf, "f": f, "confirmar": "1"})
        comprueba("borrar «%s» se rechaza (400)" % f, codigo == 400, str(codigo))
    codigo, _, _ = nav.pide("/grabaciones/borrar",
                            {"csrf": csrf, "f": "d-vivo.part", "confirmar": "1"})
    comprueba("borrar un .part da 409 y no lo borra",
              codigo == 409 and os.path.exists(os.path.join(carpeta, "d-vivo.part")), str(codigo))
    codigo, _, cuerpo = nav.pide("/grabaciones/borrar", {"csrf": csrf, "f": "b-partido.ts"},
                                 json_=True)
    comprueba("sin confirmar, JSON da 409 y no borra",
              codigo == 409 and json.loads(cuerpo).get("confirmar") is True
              and os.path.exists(ruta), str(codigo))
    codigo, _, html = nav.pide("/grabaciones/borrar", {"csrf": csrf, "f": "b-partido.ts"})
    comprueba("sin confirmar, la página de confirmación sin JS",
              codigo == 200 and 'name="confirmar"' in html and "Sí, borrar" in html
              and "junto con su .srt" in html and os.path.exists(ruta), str(codigo))
    codigo, destino, _ = nav.pide(
        "/grabaciones/borrar",
        {"csrf": csrf, "f": "b-partido.ts", "confirmar": "1", "orden": "nombre", "dir": "asc"})
    comprueba("confirmado, redirige a /grabaciones conservando el orden",
              codigo == 302 and destino.startswith("/grabaciones?orden=nombre&dir=asc"),
              "%s %s" % (codigo, destino))
    comprueba("y quita el .ts y el .srt",
              not os.path.exists(ruta) and not os.path.exists(os.path.join(carpeta, "b-partido.srt")))
    _, _, html = nav.pide(destino)
    comprueba("la página enseña «Borrada: …»", "Borrada: b-partido.ts" in html)
    codigo, _, cuerpo = nav.pide("/grabaciones/borrar",
                                 {"csrf": csrf, "f": "a-noticias.mkv", "confirmar": "1"},
                                 json_=True)
    comprueba("en JSON devuelve lo borrado",
              codigo == 200 and json.loads(cuerpo).get("borradas") == ["a-noticias.mkv"],
              "%s %s" % (codigo, cuerpo))
    codigo, _, _ = nav.pide("/grabaciones/borrar",
                            {"csrf": csrf, "f": "a-noticias.mkv", "confirmar": "1"}, json_=True)
    comprueba("borrar lo que ya no está da 404", codigo == 404, str(codigo))
    _, _, html = nav.pide("/grabaciones?borrada=a-noticias.mkv")
    comprueba("«Borrada: …» sale si el fichero ya no está", "Borrada: a-noticias.mkv" in html)
    _, _, html = nav.pide("/grabaciones?borrada=d-vivo.part")
    comprueba("y no sale si el fichero sigue ahí", "Borrada:" not in html)

    print("\n--- web: descargar una tarea cuyo fichero se borró")
    ruta_tarea = crea(carpeta, "de-tarea.ts", 80, 5)
    ahora = time.time()
    t = tareas.crear(1, "Canal", "G", "Titulo", ahora - 100, ahora - 50)
    tareas.actualizar(t["id"], estado="hecha", fichero=ruta_tarea)
    codigo, _, _ = nav.pide("/descargar/" + t["id"])
    comprueba("con su fichero, la tarea se descarga", codigo == 200, str(codigo))
    nav.pide("/grabaciones/borrar", {"csrf": csrf, "f": "de-tarea.ts", "confirmar": "1"})
    codigo, _, _ = nav.pide("/descargar/" + t["id"])
    comprueba("borrado el fichero, descargar la tarea da 404 limpio", codigo == 404, str(codigo))


def prueba_web_borrar_todas(nav, csrf, carpeta, cfg):
    print("\n--- web: borrar todas")

    def vaciar():
        for nombre in os.listdir(carpeta):
            ruta = os.path.join(carpeta, nombre)
            shutil.rmtree(ruta) if os.path.isdir(ruta) else os.unlink(ruta)

    # Estado propio: no depende de lo que haya dejado `prueba_web`.
    vaciar()
    crea(carpeta, "propia.ts", 100, 5)
    crea(carpeta, "propio.part", 20, 1)
    _, _, html = nav.pide("/grabaciones")
    comprueba("con grabaciones terminadas sale el botón y su diálogo",
              'action="/grabaciones/borrar-todas"' in html
              and 'id="dialogo-borrar-todas"' in html
              and "Borrar todas</button>" in html)

    vaciar()
    _, _, html = nav.pide("/grabaciones")
    comprueba("con la carpeta vacía no sale el botón",
              'action="/grabaciones/borrar-todas"' not in html)
    solo_part = crea(carpeta, "solo.part", 40, 1)
    _, _, html = nav.pide("/grabaciones")
    comprueba("con solo .part tampoco sale", 'action="/grabaciones/borrar-todas"' not in html)

    ruta_uno = crea(carpeta, "uno.ts", 2000, 20)
    crea(carpeta, "uno.srt", 10, 20)
    ruta_dos = crea(carpeta, "dos.mp4", 1000, 10)
    _, _, html = nav.pide("/grabaciones")
    comprueba("el formulario resume las dos que se borrarían",
              'data-titulo="las 2 grabaciones (0.0\u00a0MB)"' in html
              and "Se borran del disco con sus .srt." in html
              and "La que sigue grabándose no se toca." in html, html)

    codigo, _, _ = nav.pide("/grabaciones/borrar-todas",
                            {"orden": "nombre", "dir": "asc"})
    comprueba("sin CSRF da 400 y no borra", codigo == 400 and os.path.exists(ruta_uno),
              str(codigo))
    codigo, _, cuerpo = nav.pide("/grabaciones/borrar-todas",
                                 {"csrf": csrf, "orden": "nombre", "dir": "asc"}, json_=True)
    comprueba("sin confirmar, JSON da 409 y no borra",
              codigo == 409 and json.loads(cuerpo).get("confirmar") is True
              and os.path.exists(ruta_uno), "%s %s" % (codigo, cuerpo))
    codigo, _, html = nav.pide("/grabaciones/borrar-todas",
                               {"csrf": csrf, "orden": "nombre", "dir": "asc"})
    comprueba("sin confirmar, HTML pide confirmación y no borra",
              codigo == 200 and "Sí, borrar todas" in html and "No, conservarlas" in html
              and os.path.exists(ruta_uno), str(codigo))

    codigo, destino, _ = nav.pide(
        "/grabaciones/borrar-todas",
        {"csrf": csrf, "confirmar": "1", "orden": "nombre", "dir": "asc"})
    comprueba("confirmado, redirige con borradas y en_curso",
              codigo == 302 and "borradas=2" in destino and "en_curso=1" in destino,
              "%s %s" % (codigo, destino))
    comprueba("borra lo terminado y sus .srt, y deja el .part",
              not os.path.exists(ruta_uno) and not os.path.exists(ruta_dos)
              and not os.path.exists(os.path.join(carpeta, "uno.srt"))
              and os.path.exists(solo_part))
    _, _, html = nav.pide(destino)
    comprueba("la página muestra el aviso con lo que sigue grabándose",
              "Borradas 2 grabaciones." in html
              and "1 sigue grabándose y no se ha tocado." in html)
    codigo, _, html = nav.pide("/grabaciones?borradas=abc&en_curso=xyz")
    comprueba("borradas=abc no rompe la página ni inventa aviso",
              codigo == 200 and "Borrada" not in html, str(codigo))
    _, _, html = nav.pide("/grabaciones?borradas=1&en_curso=0")
    comprueba("aviso en singular: «Borrada 1 grabación.»",
              "Borrada 1 grabación." in html)
    _, _, html = nav.pide("/grabaciones?borradas=0&en_curso=2")
    comprueba("borradas=0 no da aviso", "Borrada" not in html)
    _, _, html = nav.pide("/grabaciones?borradas=3&en_curso=2")
    comprueba("plural: «2 siguen grabándose y no se han tocado.»",
              "Borradas 3 grabaciones." in html
              and "2 siguen grabándose y no se han tocado." in html)

    codigo, destino, _ = nav.pide("/grabaciones/borrar-todas",
                                  {"csrf": csrf, "orden": "nombre", "dir": "desc"})
    comprueba("sin confirmar y nada borrable, redirige a /grabaciones",
              codigo == 302 and destino.startswith("/grabaciones?")
              and "orden=nombre" in destino and "dir=desc" in destino,
              "%s %s" % (codigo, destino))

    crea(carpeta, "sub/a-mala.ts", 100, 5)
    crea(carpeta, "b-buena.ts", 100, 5)
    borrar_original = grabaciones.borrar

    def borrar_que_falla(directorio, ruta_relativa):
        if ruta_relativa == "sub/a-mala.ts":
            raise OSError("no se deja borrar")
        return borrar_original(directorio, ruta_relativa)

    try:
        grabaciones.borrar = borrar_que_falla
        codigo, _, html = nav.pide("/grabaciones/borrar-todas",
                                   {"csrf": csrf, "confirmar": "1"})
    finally:
        grabaciones.borrar = borrar_original
    comprueba("con fallos, la alerta nombra el fichero, no la ruta",
              codigo == 200 and "Borradas 1." in html
              and "No se pudieron borrar 1; la primera, a-mala.ts:" in html
              and "sub/a-mala.ts:" not in html
              and os.path.exists(os.path.join(carpeta, "sub", "a-mala.ts"))
              and not os.path.exists(os.path.join(carpeta, "b-buena.ts")), str(codigo))

    original = cfg.grabaciones_dir
    cfg.grabaciones_dir = os.path.join(carpeta, "no-existe")
    try:
        codigo, _, cuerpo = nav.pide("/grabaciones/borrar-todas",
                                     {"csrf": csrf, "confirmar": "1"}, json_=True)
        comprueba("raíz ilegible en JSON da 500 y un error",
                  codigo == 500 and "error" in json.loads(cuerpo), str(codigo))
        codigo, _, html = nav.pide("/grabaciones/borrar-todas",
                                   {"csrf": csrf, "confirmar": "1"})
        comprueba("raíz ilegible en HTML da la página con su alerta",
                  codigo == 200 and "No se puede leer la carpeta de grabaciones" in html,
                  str(codigo))
    finally:
        cfg.grabaciones_dir = original


def corre():
    base_dir = tempfile.mkdtemp(prefix="psr-grabaciones-")
    carpeta = os.path.join(base_dir, "grabaciones")
    os.makedirs(carpeta)
    servidor = None
    try:
        monta(carpeta)
        prueba_listar(carpeta)
        prueba_listar_tolerante(carpeta)
        prueba_resolver_y_borrar(carpeta)
        prueba_borrar_todas()
        prueba_resumen_borrar_todas()
        for f in os.listdir(carpeta):
            ruta = os.path.join(carpeta, f)
            shutil.rmtree(ruta) if os.path.isdir(ruta) else os.unlink(ruta)
        monta(carpeta)

        cfg = Config(os.path.join(base_dir, "datos"))
        log = configurar(cfg.registro_path)
        log.setLevel("ERROR")
        cfg.set("carpeta_grabaciones", carpeta)
        cfg.aplicar_carpeta_grabaciones()
        cfg.set("admin", {"usuario": USUARIO, **hashear_contrasena(CLAVE)})
        cfg.guardar()
        sesiones = Sesiones(cfg.sesiones_path, duracion_dias=cfg.get("cookie_dias", 365))
        tareas = AlmacenTareas(cfg.tareas_path, log, cfg)
        servidor = Servidor("127.0.0.1", 0, {"config": cfg, "sesiones": sesiones, "log": log,
                                              "tareas": tareas})
        threading.Thread(target=servidor.arrancar, daemon=True).start()
        fin = time.monotonic() + 5
        while servidor._httpd is None and time.monotonic() < fin:
            time.sleep(0.1)
        nav = Navegador(f"http://127.0.0.1:{servidor._httpd.server_address[1]}")
        nav.pide("/entrar", {"usuario": USUARIO, "clave": CLAVE})
        _, _, html = nav.pide("/grabaciones")
        csrf = re.search(r'name="csrf" content="([^"]+)"', html).group(1)

        print("\n=== grabaciones ===")
        prueba_web(nav, csrf, carpeta, tareas)
        prueba_web_borrar_todas(nav, csrf, carpeta, cfg)
    finally:
        if servidor:
            servidor.parar()
        shutil.rmtree(base_dir, ignore_errors=True)

    if mal:
        print("\n   MAL: %d comprobaciones" % len(mal))
        return False
    print("\n   BIEN: grabaciones")
    return True


if __name__ == "__main__":
    sys.exit(0 if corre() else 1)
