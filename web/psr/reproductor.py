"""Recomprimir en segundo plano un MP4 reproducible por el navegador.

Responsabilidad
    Convertir una grabación original (MPEG-TS, MKV o MP4) en un MP4 H.264 +
    AAC con `faststart`, en dos calidades (baja y media), en una caché dentro
    de `datos/player/`. Expone una sola preparación activa, cola, progreso,
    evicción de caché y errores explícitos. El original no se toca nunca.

Trampas
    * El MP4 se escribe en `<destino>.part` y se renombra con `os.replace`
      solo al terminar; un corte deja un `.part` que se borra al arrancar.
    * `estado()` devuelve siempre un dict nuevo: el hilo trabajador sigue
      mutando el trabajo mientras la web lo lee. La clave de caché está
      formada por `(clave, calidad)`: la misma grabación en dos calidades son
      dos trabajos distintos.
    * La evicción usa `MAX_CACHE_BYTES` leído del global del módulo en el
      momento, para que las pruebas puedan bajarlo.
"""

import hashlib
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path


EXTENSIONES = (".ts", ".mkv", ".mp4")
MAX_CACHE_BYTES = 8 * 1024 ** 3
MARGEN_DISCO_BYTES = 64 * 1024 * 1024

CALIDADES = ("baja", "media")
CALIDAD_DEFECTO = "baja"

PERFILES = {
    "baja": {
        "prefijo": "v2",
        "altura_max": 720,
        "preset": "ultrafast",
        "video_bitrate": "900k",
        "video_maxrate": "1100k",
        "video_bufsize": "2200k",
        "audio_bitrate": "96k",
    },
    "media": {
        "prefijo": "media-v1",
        "altura_max": 1080,
        "preset": "superfast",
        "video_bitrate": "2500k",
        "video_maxrate": "3000k",
        "video_bufsize": "6000k",
        "audio_bitrate": "128k",
    },
}
VERSION_CACHE = PERFILES[CALIDAD_DEFECTO]["prefijo"]  # "v2"

_PREFIJOS_CACHE = tuple(PERFILES[c]["prefijo"] + "-" for c in CALIDADES)

_TIMEOUT_SONDA = 30
_MAX_DETALLE_SONDA = 200
_MAX_ULTIMO_ERROR = 300
_MAX_MENSAJE = 300

_RE_DURACION = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_RE_VIDEO = re.compile(
    r"Stream\s+#\d+:\d+[^:\n]*:\s*Video:\s*([A-Za-z0-9_]+)", re.IGNORECASE)
_RE_AUDIO = re.compile(
    r"Stream\s+#\d+:\d+[^:\n]*:\s*Audio:\s*([A-Za-z0-9_]+)", re.IGNORECASE)

_PREFIJOS_IGNORADOS = (
    "frame=", "fps=", "stream_", "bitrate=", "total_size=", "out_time",
    "dup_frames=", "drop_frames=", "speed=", "progress=", "packet=",
)


def _validar_calidad(calidad):
    if calidad not in CALIDADES:
        raise ValueError(
            f"calidad desconocida: {calidad} (baja o media)")


def _es_cache_actual(nombre):
    return any(nombre.startswith(prefijo) for prefijo in _PREFIJOS_CACHE)


def es_reproducible(nombre):
    """True si el nombre acaba en una extensión que se puede preparar."""
    return Path(str(nombre)).suffix.lower() in EXTENSIONES


def clave_cache(ruta_origen):
    """Clave estable de caché para un origen existente (24 hex)."""
    p = Path(ruta_origen).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"no existe el fichero: {ruta_origen}")
    st = p.stat()
    texto = f"{p}|{st.st_size}|{st.st_mtime_ns}"
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:24]


def ruta_cache(directorio, clave, calidad=CALIDAD_DEFECTO):
    """Ruta del MP4 de caché para una clave y calidad."""
    _validar_calidad(calidad)
    prefijo = PERFILES[calidad]["prefijo"]
    return Path(directorio) / f"{prefijo}-{clave}.mp4"


def parsear_sonda(texto):
    """Extrae duración, vídeo y audio de la salida de `ffmpeg -i`."""
    m = _RE_DURACION.search(texto)
    if not m:
        raise ValueError("no se pudo leer la duración del vídeo")
    duracion = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))

    v = _RE_VIDEO.search(texto)
    if not v:
        raise ValueError("el fichero no tiene pista de vídeo")
    a = _RE_AUDIO.search(texto)
    return {
        "duracion_s": duracion,
        "video": v.group(1).lower(),
        "audio": a.group(1).lower() if a else None,
    }


def comando_preparacion(ffmpeg, origen, destino, sonda,
                        calidad=CALIDAD_DEFECTO):
    """Lista de argumentos para recomprimir el MP4 en la calidad elegida."""
    _validar_calidad(calidad)
    perfil = PERFILES[calidad]
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-nostdin", "-loglevel", "error",
        "-i", str(origen), "-map", "0:v:0?", "-map", "0:a:0?",
        "-vf", f"scale=-2:'min({perfil['altura_max']},ih)'",
        "-c:v", "libx264", "-preset", perfil["preset"],
        "-b:v", perfil["video_bitrate"], "-maxrate", perfil["video_maxrate"],
        "-bufsize", perfil["video_bufsize"], "-pix_fmt", "yuv420p",
    ]
    if sonda.get("audio") is None:
        cmd += ["-an"]
    else:
        cmd += ["-c:a", "aac", "-b:a", perfil["audio_bitrate"], "-ac", "2"]

    cmd += ["-movflags", "+faststart", "-f", "mp4", "-progress", "pipe:1",
            "-nostats", str(destino)]
    return cmd


def _recortar(texto, limite):
    texto = str(texto).replace("\r", " ").replace("\n", " ").strip()
    return texto[:limite]


def _mb(valor):
    return "%.1f" % (valor / (1024 * 1024))


class Preparador:
    """Gestor de preparaciones: una activa, cola y caché de MP4."""

    def __init__(self, directorio, log, ffmpeg_bin=None):
        self.directorio = Path(directorio)
        self.log = log
        self._ffmpeg = ffmpeg_bin or "ffmpeg"
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._activo = None
        self._pendientes = []
        self._errores = {}
        self._proceso = None
        self._parando = False

        if self.directorio.is_dir():
            restos = []
            try:
                restos.extend(self.directorio.glob("*.part"))
            except OSError as e:
                self.log.warning("reproductor: no se pudo mirar %s: %s",
                                 self.directorio, e)
            try:
                for p in self.directorio.glob("*.mp4"):
                    if not _es_cache_actual(p.name):
                        restos.append(p)
            except OSError as e:
                self.log.warning("reproductor: no se pudo mirar %s: %s",
                                 self.directorio, e)
            for resto in restos:
                try:
                    resto.unlink()
                except FileNotFoundError:
                    pass
                except OSError as e:
                    self.log.warning("reproductor: no se pudo borrar %s: %s",
                                     resto, e)

    @staticmethod
    def _validar(ruta_origen):
        p = Path(ruta_origen).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"no existe el fichero: {ruta_origen}")
        if not es_reproducible(p.name):
            raise ValueError(
                f"ese fichero no es un vídeo reproducible: {p.name}")
        return p

    @staticmethod
    def _snapshot(trabajo):
        return {
            "clave": trabajo["clave"],
            "estado": trabajo["estado"],
            "progreso": int(trabajo["progreso"]),
            "error": None,
        }

    def _estado_bajo_lock(self, clave, final, calidad):
        if final.is_file():
            return {"clave": clave, "estado": "listo", "progreso": 100,
                    "error": None}
        if (self._activo is not None
                and self._activo["clave"] == clave
                and self._activo["calidad"] == calidad):
            return self._snapshot(self._activo)
        if any(t["clave"] == clave and t["calidad"] == calidad
               for t in self._pendientes):
            return {"clave": clave, "estado": "encolado", "progreso": 0,
                    "error": None}
        if (clave, calidad) in self._errores:
            return {"clave": clave, "estado": "error", "progreso": 0,
                    "error": self._errores[(clave, calidad)]}
        return {"clave": clave, "estado": "sin_preparar", "progreso": 0,
                "error": None}

    def estado(self, ruta_origen, calidad=CALIDAD_DEFECTO):
        _validar_calidad(calidad)
        p = self._validar(ruta_origen)
        clave = clave_cache(p)
        final = ruta_cache(self.directorio, clave, calidad)
        with self._lock:
            return self._estado_bajo_lock(clave, final, calidad)

    def preparar(self, ruta_origen, calidad=CALIDAD_DEFECTO):
        _validar_calidad(calidad)
        p = self._validar(ruta_origen)
        nombre = p.name
        clave = clave_cache(p)
        final = ruta_cache(self.directorio, clave, calidad)
        self.directorio.mkdir(parents=True, exist_ok=True)

        arrancar = None
        with self._lock:
            if final.is_file():
                return {"clave": clave, "estado": "listo", "progreso": 100,
                        "error": None}
            if (self._activo is not None
                    and self._activo["clave"] == clave
                    and self._activo["calidad"] == calidad):
                return self._snapshot(self._activo)
            for t in self._pendientes:
                if t["clave"] == clave and t["calidad"] == calidad:
                    return self._snapshot(t)

            self._errores.pop((clave, calidad), None)
            trabajo = {
                "clave": clave,
                "calidad": calidad,
                "origen": str(p),
                "nombre": nombre,
                "destino": str(final),
                "part": str(final) + ".part",
                "estado": "preparando",
                "progreso": 0,
            }
            if self._activo is None:
                self._activo = trabajo
                arrancar = trabajo
                resultado = self._snapshot(trabajo)
            else:
                trabajo["estado"] = "encolado"
                self._pendientes.append(trabajo)
                resultado = self._snapshot(trabajo)

        if arrancar is not None:
            threading.Thread(target=self._trabaja, args=(arrancar,),
                             daemon=True).start()
        return resultado

    def listo(self, ruta_origen, calidad=CALIDAD_DEFECTO):
        _validar_calidad(calidad)
        clave = clave_cache(ruta_origen)
        final = ruta_cache(self.directorio, clave, calidad)
        return final if final.is_file() else None

    def esperar(self, ruta_origen, timeout=None, calidad=CALIDAD_DEFECTO):
        _validar_calidad(calidad)
        p = self._validar(ruta_origen)
        clave = clave_cache(p)
        final = ruta_cache(self.directorio, clave, calidad)
        limite = None if timeout is None else time.monotonic() + timeout
        with self._cond:
            while True:
                est = self._estado_bajo_lock(clave, final, calidad)
                if est["estado"] not in ("preparando", "encolado"):
                    return est
                if limite is None:
                    self._cond.wait()
                else:
                    restante = limite - time.monotonic()
                    if restante <= 0:
                        return est
                    self._cond.wait(restante)

    def parar(self):
        with self._cond:
            self._parando = True
            self._pendientes.clear()
            self._cond.notify_all()
            proc = self._proceso
        if proc is not None:
            try:
                proc.terminate()
            except OSError:
                pass

    def _trabaja(self, trabajo):
        try:
            while trabajo is not None:
                error = None
                try:
                    self._preparar(trabajo)
                except Exception as e:
                    error = _recortar(str(e) or type(e).__name__, _MAX_MENSAJE)
                    self._limpiar_part(trabajo)
                    self.log.warning("reproductor: no se pudo preparar %s: %s",
                                     trabajo["nombre"], error)
                trabajo = self._terminar(trabajo, error)
        except Exception as e:
            mensaje = _recortar(str(e) or type(e).__name__, _MAX_MENSAJE)
            try:
                self.log.warning("reproductor: fallo interno del hilo: %s",
                                 mensaje)
            except Exception:
                pass
            clave = None
            if isinstance(trabajo, dict):
                clave = (trabajo.get("clave"),
                         trabajo.get("calidad", CALIDAD_DEFECTO))
            with self._cond:
                if clave is not None:
                    self._errores[clave] = mensaje
                self._activo = None
                self._proceso = None
                self._cond.notify_all()

    def _limpiar_part(self, trabajo):
        try:
            Path(trabajo["part"]).unlink(missing_ok=True)
        except OSError as e:
            self.log.warning("reproductor: no se pudo borrar %s: %s",
                             trabajo["part"], e)

    def _terminar(self, trabajo, error):
        clave_error = (trabajo["clave"], trabajo["calidad"])
        with self._cond:
            if error is None:
                self._errores.pop(clave_error, None)
            else:
                self._errores[clave_error] = error
            if self._parando:
                self._activo = None
                self._pendientes.clear()
                self._cond.notify_all()
                return None
            if self._pendientes:
                siguiente = self._pendientes.pop(0)
                siguiente["estado"] = "preparando"
                siguiente["progreso"] = 0
                self._activo = siguiente
                self._cond.notify_all()
                return siguiente
            self._activo = None
            self._cond.notify_all()
            return None

    def _limpiar_cache(self, conservar, tamano_nuevo):
        conservar = Path(conservar)
        try:
            conservar_res = conservar.resolve()
        except OSError:
            conservar_res = conservar

        entradas = []
        try:
            for prefijo in _PREFIJOS_CACHE:
                entradas.extend(self.directorio.glob(f"{prefijo}*.mp4"))
        except OSError as e:
            self.log.warning("reproductor: no se pudo mirar la caché %s: %s",
                             self.directorio, e)
            return

        total = 0
        candidatos = []
        for p in entradas:
            try:
                st = p.stat()
            except FileNotFoundError:
                continue
            except OSError as e:
                self.log.warning("reproductor: no se pudo mirar %s: %s", p, e)
                continue
            total += st.st_size
            try:
                igual = p.resolve() == conservar_res
            except OSError:
                igual = p == conservar
            if not igual:
                candidatos.append((st.st_mtime, p, st.st_size))

        candidatos.sort(key=lambda x: x[0])
        while total + tamano_nuevo > MAX_CACHE_BYTES and candidatos:
            _, p, tamano = candidatos.pop(0)
            try:
                p.unlink()
            except FileNotFoundError:
                total -= tamano
            except OSError as e:
                self.log.warning("reproductor: no se pudo borrar de la caché "
                                 "%s: %s", p, e)
            else:
                total -= tamano

    @staticmethod
    def _segundos_us(texto):
        try:
            return int(texto.strip()) / 1_000_000
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _segundos_tiempo(texto):
        texto = texto.strip()
        if texto == "N/A":
            return None
        try:
            h, m, s = texto.split(":")
            return int(h) * 3600 + int(m) * 60 + float(s)
        except (ValueError, AttributeError):
            return None

    def _actualizar_progreso(self, trabajo, seg, duracion):
        if duracion <= 0:
            return
        pct = min(99, int(seg * 100 / duracion))
        with self._lock:
            if self._activo is trabajo:
                trabajo["progreso"] = max(trabajo["progreso"], pct)

    def _preparar(self, trabajo):
        origen = trabajo["origen"]
        part = trabajo["part"]
        destino = trabajo["destino"]
        nombre = trabajo["nombre"]
        calidad = trabajo["calidad"]

        self._preparar_temporal(origen, part, destino)
        sonda = self._sondear(origen, nombre, calidad)
        self._ejecutar_ffmpeg(trabajo, sonda)
        self._cerrar_resultado(trabajo)

    def _preparar_temporal(self, origen, part, destino):
        # 1. Directorio y resto temporal de un intento anterior.
        self.directorio.mkdir(parents=True, exist_ok=True)
        try:
            Path(part).unlink(missing_ok=True)
        except OSError as e:
            raise RuntimeError(
                f"no se pudo preparar el fichero temporal: {e}") from e

        # 2. Evicción previa y espacio en disco.
        tamano_origen = Path(origen).stat().st_size
        self._limpiar_cache(conservar=destino, tamano_nuevo=tamano_origen)
        libre = shutil.disk_usage(self.directorio).free
        necesario = tamano_origen + MARGEN_DISCO_BYTES
        if libre < necesario:
            raise RuntimeError(
                "no hay espacio suficiente para preparar el vídeo: quedan "
                "%s MB y se necesitan unos %s MB"
                % (_mb(libre), _mb(necesario)))

    def _sondear(self, origen, nombre, calidad):
        # 3. Sonda con `ffmpeg -i`.
        try:
            res = subprocess.run(
                [self._ffmpeg, "-hide_banner", "-i", origen],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace", timeout=_TIMEOUT_SONDA)
        except FileNotFoundError as e:
            raise RuntimeError(f"ffmpeg no está disponible: {e}") from e
        except Exception as e:
            detalle = f"{type(e).__name__}: {e}"
            raise RuntimeError(_recortar(
                f"no se pudo sondear el vídeo: {detalle}",
                _MAX_DETALLE_SONDA)) from e
        try:
            sonda = parsear_sonda(res.stdout or "")
        except ValueError as e:
            raise RuntimeError(f"no se pudo leer el vídeo: {e}") from e
        self.log.info("reproductor: preparando %s (%s)", nombre, calidad)
        return sonda

    def _lanzar_ffmpeg(self, trabajo, sonda):
        origen = trabajo["origen"]
        part = trabajo["part"]
        calidad = trabajo["calidad"]
        with self._lock:
            if self._parando:
                raise RuntimeError("preparación cancelada")
        cmd = comando_preparacion(self._ffmpeg, origen, part, sonda, calidad)
        try:
            proc = subprocess.Popen(
                cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, errors="replace",
                bufsize=1)
        except FileNotFoundError as e:
            raise RuntimeError(f"ffmpeg no está disponible: {e}") from e
        except Exception as e:
            raise RuntimeError(_recortar(
                f"no se pudo lanzar ffmpeg: {type(e).__name__}: {e}",
                _MAX_MENSAJE)) from e
        with self._cond:
            self._proceso = proc
            parando = self._parando
        if parando:
            try:
                proc.terminate()
            except OSError:
                pass
        return proc

    def _segundos_de_linea(self, texto):
        if texto.startswith("out_time_us=") or texto.startswith("out_time_ms="):
            return self._segundos_us(texto.split("=", 1)[1])
        if texto.startswith("out_time="):
            return self._segundos_tiempo(texto.split("=", 1)[1])
        return None

    def _ejecutar_ffmpeg(self, trabajo, sonda):
        # 4. ffmpeg de preparación leyendo `-progress pipe:1`.
        proc = self._lanzar_ffmpeg(trabajo, sonda)
        duracion = sonda.get("duracion_s") or 0
        ultimo_error = ""
        try:
            for linea in proc.stdout:
                texto = (linea or "").strip()
                if not texto:
                    continue
                seg = self._segundos_de_linea(texto)
                if seg is not None:
                    self._actualizar_progreso(trabajo, seg, duracion)
                elif not texto.startswith(_PREFIJOS_IGNORADOS):
                    ultimo_error = _recortar(texto, _MAX_ULTIMO_ERROR)
        except Exception:
            try:
                proc.terminate()
            except OSError:
                pass
            raise
        finally:
            try:
                rc = proc.wait()
            finally:
                try:
                    if proc.stdout is not None:
                        proc.stdout.close()
                except OSError:
                    pass
                with self._lock:
                    if self._proceso is proc:
                        self._proceso = None

        if self._parando:
            raise RuntimeError("preparación cancelada")
        if rc != 0:
            raise RuntimeError("ffmpeg falló (código %d): %s"
                               % (rc, ultimo_error or "sin detalle"))

    def _cerrar_resultado(self, trabajo):
        part = trabajo["part"]
        destino = trabajo["destino"]
        nombre = trabajo["nombre"]
        calidad = trabajo["calidad"]

        # 5. Comprobar el resultado y renombrar de forma atómica.
        part_path = Path(part)
        try:
            valido = part_path.is_file() and part_path.stat().st_size > 0
        except OSError:
            valido = False
        if not valido:
            raise RuntimeError("ffmpeg no generó el vídeo")
        try:
            os.replace(part, destino)
        except OSError as e:
            raise RuntimeError(
                f"no se pudo terminar el vídeo preparado: {e}") from e

        # 6. Evicción final.
        self._limpiar_cache(conservar=destino, tamano_nuevo=0)

        # 7. Listo.
        self.log.info("reproductor: vídeo preparado: %s (%s)", nombre, calidad)
