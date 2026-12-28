"""Lo que pasa cuando la grabación termina.

Por orden
    1. Cerrar el fichero y comprobarlo. 0 bytes -> borrar y `fallida`.
    2. Escribir el .srt si hubo cortes.
    3. Si la tarea pedía mover: `shutil.move`, con copia + fsync + borrado como
       respaldo cuando el destino está en otro sistema de ficheros, que en un NAS
       es lo normal. Se mueve también el .srt.
    4. Si mover falla, LA GRABACIÓN NO SE PIERDE: se queda donde estaba y la
       tarea acaba `hecha` con el aviso escrito.

Cancelada
    Una tarea `cancelada` (cancelar una grabación en curso) no sigue ese orden:
    se borra del disco todo lo grabado, con su .srt, y se devuelve `cancelada`
    sin renombrar ni mover nada.

Nombre del fichero
    «Canal - Título - 20260901-2100.ts», sin los caracteres que Windows y SMB no
    aceptan (/ \\ : * ? \" < > |), sin caracteres de control, recortado a 120, y
    con « (2)» si ya existiera.
"""

import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path


CARACTERES_INVALIDOS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def _nombre_limpio(canal, titulo, inicio_ts, sufijo=""):
    # Hora LOCAL de la máquina, que es la que el usuario tecleó y la que espera
    # ver en el nombre del fichero. Con `utcfromtimestamp` una grabación de las
    # 21:00 en España salía llamándose «-1900» y no había forma de encontrarla.
    dt = datetime.fromtimestamp(inicio_ts)
    base = f"{canal} - {titulo} - {dt:%Y%m%d-%H%M}".strip(" -")
    if sufijo:
        base = f"{base} ({sufijo})"
    base = CARACTERES_INVALIDOS.sub("", base)
    base = base[:120].strip()
    return base + ".ts"


def _unico(directorio, nombre):
    p = Path(directorio) / nombre
    if not p.exists():
        return p
    raiz = Path(nombre).stem
    ext = Path(nombre).suffix
    i = 2
    while True:
        candidato = Path(directorio) / f"{raiz} ({i}){ext}"
        if not candidato.exists():
            return candidato
        i += 1


def _srt(cortes):
    """Genera el contenido del subtítulo con los huecos."""
    lineas = []
    for i, c in enumerate(cortes, 1):
        inicio = _fmt_srt(c.get("inicio_s", 0))
        fin = _fmt_srt(c.get("fin_s", 0))
        lineas.append(f"{i}\n{inicio} --> {fin}\nCORTE · sin señal\n")
    return "\n".join(lineas)


def _fmt_srt(segundos):
    """Formatea segundos a HH:MM:SS,mmm."""
    h = int(segundos // 3600)
    m = int((segundos % 3600) // 60)
    s = segundos % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace(".", ",")


def _mover_seguro(origen, destino):
    """Mueve un fichero. Devuelve None si fue bien, o el motivo del fallo.

    `shutil.move` ya copia y borra cuando el destino está en otro sistema de
    ficheros, que en un NAS es lo normal. Lo que se añade aquí es el `fsync`:
    una grabación de horas que se queda en la caché del sistema y no llega al
    disco antes de un apagón es una grabación perdida.
    """
    try:
        shutil.move(str(origen), str(destino))
    except OSError as e:
        return f"no se pudo mover {origen} a {destino}: {e}"
    try:
        fd = os.open(str(destino), os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass                       # sin fsync se sigue: el fichero ya está ahí
    return None


def _dentro_de(ruta, carpetas):
    """Si `ruta` cuelga de alguna de las carpetas permitidas."""
    real = Path(ruta).resolve()
    return any(real.is_relative_to(Path(c).resolve()) for c in carpetas if c)


def _descartar(tarea, ficheros, log, grabaciones_dir):
    """Borra lo grabado de una tarea cancelada. Devuelve (tarea, «cancelada»).

    Solo se borra dentro de la carpeta de grabaciones o del destino de la
    tarea. Lo que no se pueda borrar queda anotado en `ficheros` y en `error`.
    """
    permitidas = [grabaciones_dir, tarea.get("mover_a")]
    quedan, errores = [], []
    for f in ficheros:
        for ruta in (f, str(Path(f).with_suffix(".srt"))):
            if not (ruta and os.path.isfile(ruta)):
                continue
            if not _dentro_de(ruta, permitidas):
                errores.append(f"no se borró {ruta}: está fuera de la carpeta de grabaciones")
                quedan.append(ruta)
                continue
            try:
                os.unlink(ruta)
                log.info("tarea %s: cancelada, borrado %s", tarea["id"], ruta)
            except OSError as e:
                errores.append(f"no se pudo borrar {ruta}: {e}")
                quedan.append(ruta)
    for e in errores:
        log.warning("tarea %s: cancelada, %s", tarea["id"], e)
    return {**tarea, "estado": "cancelada", "fichero": quedan[-1] if quedan else None,
            "ficheros": quedan, "bytes": 0 if not quedan else tarea.get("bytes", 0),
            "error": "; ".join(errores) or None}, "cancelada"


def finalizar(tarea, log, grabaciones_dir=None):
    """Cierra la grabación, escribe el .srt y mueve si hace falta.

    `grabaciones_dir` limita dónde puede borrar una tarea cancelada.
    Devuelve (tarea_actualizada, estado_final).
    """
    ficheros = list(tarea.get("ficheros", []))
    ultimo = tarea.get("fichero")
    if ultimo and ultimo not in ficheros:
        ficheros.append(ultimo)

    if tarea.get("estado") == "cancelada":
        return _descartar(tarea, ficheros, log, grabaciones_dir)

    if not ficheros:
        log.warning("tarea %s: no hay fichero de grabación", tarea["id"])
        return {**tarea, "estado": "fallida", "error": "no hay fichero"}, "fallida"

    # 1. Comprobar tamaño y quitar los vacíos.
    validos = []
    for f in ficheros:
        if f and os.path.exists(f) and os.path.getsize(f) > 0:
            validos.append(f)
        else:
            if f and os.path.exists(f):
                try:
                    os.unlink(f)
                except OSError:
                    pass
            log.warning("tarea %s: fichero de 0 bytes descartado: %s", tarea["id"], f)

    if not validos:
        log.warning("tarea %s: todos los ficheros eran de 0 bytes", tarea["id"])
        return {**tarea, "estado": "fallida", "error": "fichero de 0 bytes"}, "fallida"

    # 2. Renombrar todos los ficheros válidos.
    renombrados = []
    for i, f in enumerate(validos):
        directorio = Path(f).parent
        sufijo = str(i + 1) if len(validos) > 1 else ""
        nombre_final = _nombre_limpio(
            tarea.get("canal_nombre", "Canal"),
            tarea.get("titulo", ""),
            tarea.get("inicio_ts", time.time()),
            sufijo=sufijo,
        )
        destino_local = _unico(directorio, nombre_final)
        try:
            shutil.move(str(f), str(destino_local))
            renombrados.append(str(destino_local))
        except OSError as e:
            log.warning("no se pudo renombrar %s: %s", f, e)
            renombrados.append(f)

    # 3. Escribir .srt para el último fichero si hubo cortes.
    if tarea.get("cortes") and renombrados:
        srt_path = str(Path(renombrados[-1]).with_suffix(".srt"))
        try:
            with open(srt_path, "w", encoding="utf-8") as f:
                f.write(_srt(tarea["cortes"]))
        except OSError as e:
            log.warning("no se pudo escribir el srt de %s: %s", tarea["id"], e)

    # 4. Mover a carpeta destino si se pidió.
    error_mover = None
    mover_a = tarea.get("mover_a")
    if mover_a:
        movidos = []
        for f in renombrados:
            destino = _unico(mover_a, Path(f).name)
            err = _mover_seguro(f, destino)
            if err:
                # La grabación NO se pierde: se queda donde estaba y se apunta
                # el motivo, que es lo que verá el usuario en la lista.
                error_mover = err
                log.warning("%s", err)
                movidos.append(f)
                continue
            # Mover también el srt si existe.
            srt_origen = str(Path(f).with_suffix(".srt"))
            if os.path.exists(srt_origen):
                srt_destino = str(Path(destino).with_suffix(".srt"))
                _mover_seguro(srt_origen, srt_destino)
            # La tarea tiene que quedarse con la ruta NUEVA: si guarda la vieja,
            # la lista enseña una ruta que ya no existe.
            movidos.append(str(destino))
        renombrados = movidos

    estado_final = "hecha" if not error_mover else "parcial"
    tarea_actualizada = {
        **tarea,
        "estado": estado_final,
        "fichero": renombrados[-1] if renombrados else None,
        "ficheros": renombrados,
        "error": error_mover,
    }
    return tarea_actualizada, estado_final
