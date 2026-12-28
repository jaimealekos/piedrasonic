"""El explorador de lo grabado: listar, localizar y borrar ficheros de vídeo.

Lógica pura, sin HTTP. Trabaja siempre sobre la carpeta de grabaciones y sus
subcarpetas, y cualquier ruta que le llega de fuera es una `ruta_relativa` con
barras normales (`partido/final.ts`): jamás una ruta absoluta.

    listar(directorio, orden, dir)   una fila por vídeo; el .srt va de chapa
    normalizar_orden(orden, dir)     el orden pedido, con lo raro vuelto al defecto
    resolver(directorio, ruta)       ruta relativa a ruta absoluta segura
    detalle(directorio, ruta)        la fila de un solo fichero (con su `ruta` absoluta)
    borrar(directorio, ruta)         quita el vídeo y su .srt
    borrar_todas(directorio)         quita todo lo terminado, salvo los `.part`
    uso(filas)                       bytes que ocupan

Trampas
    * `ruta_relativa` viene del navegador: `..`, rutas absolutas y enlaces
      simbólicos que salen de la carpeta se rechazan con `ValueError`.
    * Un fichero que desaparece o no se deja leer mientras se lista (un `.part`
      renombrado al acabar, una subcarpeta sin permiso) se salta; solo falla
      `listar` si no se puede leer la carpeta raíz.
    * Un `.part` es una grabación en curso: ni se borra ni se descarga.
    * El .srt no tiene fila propia salvo que no quede su vídeo.
"""

import os
import re
from pathlib import Path

EXTENSIONES_VIDEO = (".ts", ".part", ".mkv", ".mp4")
EXTENSION_SUBTITULOS = ".srt"
EXTENSION_EN_CURSO = ".part"

ORDENES = ("nombre", "fecha", "tamano")
DIRECCIONES = ("asc", "desc")
ORDEN_DEFECTO = "fecha"
DIR_DEFECTO = "desc"


class GrabacionEnCurso(ValueError):
    """Se pidió borrar o descargar un `.part`: sigue grabándose."""


_UNIDAD_WINDOWS = re.compile(r"^[A-Za-z]:")


def normalizar_orden(orden, dir):
    """(orden, dir) válidos: lo desconocido vuelve a fecha descendente."""
    if orden not in ORDENES:
        orden = ORDEN_DEFECTO
    if dir not in DIRECCIONES:
        dir = DIR_DEFECTO
    return orden, dir


def resolver(directorio, ruta_relativa):
    """La ruta absoluta de `ruta_relativa`, o `ValueError` si sale de `directorio`."""
    texto = str(ruta_relativa or "")
    if not texto or "\x00" in texto:
        raise ValueError("falta la ruta del fichero")
    candidata = Path(texto)
    if (candidata.is_absolute() or candidata.drive or _UNIDAD_WINDOWS.match(texto) or texto.startswith(("/", "\\"))
            or ".." in texto.replace("\\", "/").split("/")):
        raise ValueError("la ruta debe ser relativa a la carpeta de grabaciones: %s" % texto)
    base = Path(directorio).resolve()
    destino = (base / candidata).resolve()
    if not destino.is_relative_to(base) or destino == base:
        raise ValueError("la ruta sale de la carpeta de grabaciones: %s" % texto)
    return destino


def _subtitulos_de(ruta):
    """El .srt que acompaña a un vídeo (mismo nombre, otra extensión)."""
    return ruta.with_suffix(EXTENSION_SUBTITULOS)


def _fila(base, ruta):
    """El diccionario de un fichero. `ruta` ya es absoluta y está dentro de `base`."""
    info = ruta.stat()
    return {
        "nombre": ruta.name,
        "ruta_relativa": ruta.relative_to(base).as_posix(),
        "bytes": info.st_size,
        "mtime": info.st_mtime,
        "srt": ruta.suffix.lower() != EXTENSION_SUBTITULOS and _subtitulos_de(ruta).is_file(),
        "en_curso": ruta.suffix.lower() == EXTENSION_EN_CURSO,
    }


def _tiene_video(ruta):
    """Si junto a un .srt queda algún vídeo con su nombre."""
    return any(ruta.with_suffix(ext).is_file() for ext in EXTENSIONES_VIDEO)


def _ficheros_listables(base):
    """Los ficheros que merecen fila: vídeos y .srt huérfanos, ya dentro de `base`."""
    def fallo(error):
        # Solo la raíz es un error de verdad; una subcarpeta ilegible se salta.
        if Path(error.filename) == base:
            raise error

    for carpeta, _subcarpetas, nombres in os.walk(base, onerror=fallo):
        for nombre in nombres:
            ruta = Path(carpeta) / nombre
            sufijo = ruta.suffix.lower()
            es_video = sufijo in EXTENSIONES_VIDEO
            if not es_video and not (sufijo == EXTENSION_SUBTITULOS and not _tiene_video(ruta)):
                continue
            try:
                if not ruta.resolve().is_relative_to(base):
                    continue        # enlace simbólico que sale de la carpeta
            except OSError:
                continue
            yield ruta


def listar(directorio, orden=ORDEN_DEFECTO, dir=DIR_DEFECTO):
    """Las grabaciones de `directorio` y sus subcarpetas, ordenadas.

    `orden` ∈ nombre|fecha|tamano y `dir` ∈ asc|desc; lo desconocido vuelve a
    fecha descendente. Si la carpeta no se puede leer, lanza `OSError` con el
    motivo: la página lo enseña tal cual.
    """
    orden, dir = normalizar_orden(orden, dir)
    base = Path(directorio).resolve()
    if not base.is_dir():
        raise FileNotFoundError("la carpeta no existe o no es una carpeta: %s" % directorio)
    filas = []
    for ruta in _ficheros_listables(base):
        try:
            filas.append(_fila(base, ruta))
        except (FileNotFoundError, PermissionError):
            continue                # desapareció o no se deja leer entre medias
    clave = {"nombre": lambda f: (f["nombre"].casefold(), f["ruta_relativa"]),
             "fecha": lambda f: (f["mtime"], f["ruta_relativa"]),
             "tamano": lambda f: (f["bytes"], f["ruta_relativa"])}[orden]
    filas.sort(key=clave, reverse=(dir == "desc"))
    return filas


def uso(filas):
    """Los bytes que ocupan las filas de `listar`."""
    return sum(f["bytes"] for f in filas)


def detalle(directorio, ruta_relativa):
    """La fila de un fichero concreto. `FileNotFoundError` si ya no está."""
    ruta = resolver(directorio, ruta_relativa)
    if not ruta.is_file():
        raise FileNotFoundError("el fichero ya no está: %s" % ruta_relativa)
    return {**_fila(Path(directorio).resolve(), ruta), "ruta": ruta}


def borrar(directorio, ruta_relativa):
    """Borra un vídeo y su .srt. Devuelve las rutas relativas que quitó.

    Rechaza lo que sale de la carpeta (`ValueError`) y los `.part`
    (`GrabacionEnCurso`). Un fallo del sistema de ficheros sube como `OSError`.
    """
    ruta = resolver(directorio, ruta_relativa)
    if ruta.suffix.lower() == EXTENSION_EN_CURSO:
        raise GrabacionEnCurso(
            "%s sigue grabándose: páralo o cancélalo desde Tareas" % ruta.name)
    if not ruta.is_file():
        raise FileNotFoundError("el fichero ya no está: %s" % ruta_relativa)
    base = Path(directorio).resolve()
    por_borrar = [ruta]
    if ruta.suffix.lower() in EXTENSIONES_VIDEO and _subtitulos_de(ruta).is_file():
        por_borrar.append(_subtitulos_de(ruta))
    for fichero in por_borrar:
        fichero.unlink()
    return [f.relative_to(base).as_posix() for f in por_borrar]


def borrar_todas(directorio):
    """Borra todo lo terminado de `directorio`, sin tocar los `.part`.

    Devuelve los recuentos y las rutas quitadas, más un fallo por fichero que
    no se dejó borrar: `{"borradas", "quitadas", "en_curso", "fallos"}`. Una
    fila que ya no está se salta sin contarla; si la carpeta raíz no se puede
    leer, sube el `OSError` de `listar`.
    """
    borradas = 0
    quitadas = []
    en_curso = 0
    fallos = []
    for fila in listar(directorio):
        if fila["en_curso"]:
            en_curso += 1
            continue
        try:
            quitadas.extend(borrar(directorio, fila["ruta_relativa"]))
            borradas += 1
        except FileNotFoundError:
            continue
        except (ValueError, OSError) as e:
            # Un nombre que `resolver` no acepta también es un fallo de la fila.
            fallos.append((fila["ruta_relativa"], str(e)))
    return {"borradas": borradas, "quitadas": quitadas,
            "en_curso": en_curso, "fallos": fallos}
