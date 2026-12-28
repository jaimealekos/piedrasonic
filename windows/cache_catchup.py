"""Caché progresiva de catch-up: un TS local que crece mientras se reproduce.

Un trozo de un minuto ronda los 46 MB y se descarga en ~2 s, pero un programa
de una hora no se puede esperar entero antes de empezar a verlo. Este módulo
baja el primer trozo, lo deja en un único cache.ts y lanza el reproductor; el
hilo de trabajo va pidiendo los siguientes solo cuando la reproducción se
acerca, de modo que el desfase nunca crece más de dos trozos. VLC reproduce el
fichero mientras crece porque se abre en modo append y se cierra tras cada
trozo.

No toca Tk ni hace red por su cuenta: la URL la construye el llamante con
`url_de` y la descarga se delega en `descarga.descarga_hls` (o en el
descargador inyectado en las pruebas).
"""
import ctypes
import math
import os
import re
import shutil
import tempfile
import threading
import time
from ctypes import wintypes
from datetime import timedelta

from descarga import descarga_hls

# Prefijo reconocible para distinguir y limpiar los restos. Le sigue el PID del
# programa que creó la carpeta: así se sabe si su dueño sigue abierto.
_PREFIJO_DIR = "piedrasonic-catchup-"
_CON_PID = re.compile(re.escape(_PREFIJO_DIR) + r"(\d+)-")

# Las carpetas de versiones anteriores no llevan PID: solo se borran si nadie
# las toca desde hace un día.
_HUERFANA_SIN_PID_S = 24 * 3600

# El buffer se mide en minutos de contenido; fuera de este rango no tiene
# sentido (menos de 1 no cubre ni un trozo, más de 30 adelanta demasiado).
_BUFFER_MIN = 1
_BUFFER_MAX = 30
_BUFFER_DEFECTO = 5

# Una vuelta del bucle que vigila el buffer: suficientemente corta para
# reaccionar a `avance` o a una cancelación sin quemar CPU.
_ESPERA_BUFFER = 0.2

# Tope de tiempo para descargar un trozo: 30 minutos de mínimo, y para los
# trozos largos 4 veces el tiempo real de contenido (240 s por minuto) más
# 10 minutos de margen, por si el servidor va lento.
_MAX_S_MINIMO = 1800
_MAX_S_POR_MINUTO = 240
_MAX_S_MARGEN = 600


def _sanea_buffer(valor):
    """Convierte `buffer_min` en un entero de 1 a 30; si no se puede, 5."""
    try:
        n = int(valor)
    except (TypeError, ValueError):
        n = _BUFFER_DEFECTO
    return max(_BUFFER_MIN, min(_BUFFER_MAX, n))


def _borra(ruta):
    """Borra un temporal; si ya no existe no es un problema."""
    try:
        os.remove(ruta)
    except FileNotFoundError:
        pass


def _proceso_vivo(pid):
    """Si hay un proceso con ese PID. Nunca con os.kill: en Windows lo mata."""
    consulta = 0x1000                 # PROCESS_QUERY_LIMITED_INFORMATION
    sigue_activo = 259                # STILL_ACTIVE
    acceso_denegado = 5
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL,
                                     wintypes.DWORD]
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE,
                                            ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    proceso = kernel32.OpenProcess(consulta, False, pid)
    if not proceso:
        return ctypes.get_last_error() == acceso_denegado
    try:
        codigo = wintypes.DWORD()
        if not kernel32.GetExitCodeProcess(proceso, ctypes.byref(codigo)):
            return True               # ante la duda, no se borra lo suyo
        return codigo.value == sigue_activo
    finally:
        kernel32.CloseHandle(proceso)


def limpia_huerfanas():
    """Borra las cachés que dejó un programa que ya no está abierto.

    Devuelve las carpetas borradas. No sigue enlaces ni toca las de otra
    ventana viva. Lo que no se deja borrar se queda para la próxima vez.
    """
    borradas = []
    with os.scandir(tempfile.gettempdir()) as entradas:
        for e in entradas:
            if not e.name.startswith(_PREFIJO_DIR):
                continue
            try:
                if e.is_symlink() or e.is_junction() or not e.is_dir():
                    continue
                con_pid = _CON_PID.match(e.name)
                if con_pid:
                    usada = _proceso_vivo(int(con_pid.group(1)))
                else:
                    ultimo = max([os.stat(e.path).st_mtime]
                                 + [f.stat().st_mtime for f in os.scandir(e.path)])
                    usada = time.time() - ultimo < _HUERFANA_SIN_PID_S
                if usada:
                    continue
                shutil.rmtree(e.path)
            except OSError:
                continue
            borradas.append(e.path)
    return borradas


class CacheCatchup:
    """Descarga progresiva de una franja de catch-up a un único TS local."""

    def __init__(self, url_de, inicio, fin, buffer_min, *,
                 user_agent="VLC/3.0.20 LibVLC/3.0.20", descargador=None,
                 espera=None):
        # La franja se alinea al minuto porque el catch-up del servidor se
        # sirve por minutos enteros y el primer trozo debe empezar en uno.
        inicio = inicio.replace(second=0, microsecond=0)
        if fin <= inicio:
            raise ValueError("la franja no tiene duración")
        total = (fin - inicio).total_seconds()
        buffer_min = _sanea_buffer(buffer_min)
        trozo_sec = float(buffer_min * 60)
        self._url_de = url_de
        self._inicio = inicio
        self._total = float(total)
        self._trozo_sec = trozo_sec
        self._trozos = max(1, int(math.ceil(total / trozo_sec)))
        self._user_agent = user_agent
        self._descargador = (descargador if descargador is not None
                             else descarga_hls)
        self._espera = espera

        self._lock = threading.Lock()
        self._cancelado = threading.Event()
        self._dir = None
        self._ruta = None
        self._hilo = None

        # Estado observable; se actualiza siempre bajo `_lock`.
        self._listo = False
        self._terminado = False
        self._error = None
        self._descargado = 0.0
        self._pos = 0.0
        self._trozo = 0
        self._progreso = 0.0

    def arranca(self):
        """Crea el cache.ts, lanza el hilo de trabajo y devuelve su ruta.

        Es idempotente: llamarlo otra vez devuelve la misma ruta sin relanzar
        la descarga.
        """
        with self._lock:
            if self._ruta is not None:
                return self._ruta
            directorio = tempfile.mkdtemp(
                prefix="%s%d-" % (_PREFIJO_DIR, os.getpid()))
            ruta = os.path.join(directorio, "cache.ts")
            try:
                with open(ruta, "wb"):
                    pass
            except OSError:
                try:
                    shutil.rmtree(directorio)
                except OSError:
                    pass
                raise
            self._dir = directorio
            self._ruta = ruta
            hilo = threading.Thread(target=self._trabaja,
                                    name="cache-catchup", daemon=True)
            self._hilo = hilo
            hilo.start()
            return ruta

    def ruta(self):
        """Ruta del cache.ts, o None si todavía no se ha arrancado."""
        with self._lock:
            return self._ruta

    def estado(self):
        """Instantánea coherente del progreso de la descarga."""
        with self._lock:
            descargado = self._descargado
            pos = self._pos
            return {
                "listo": self._listo,
                "terminado": self._terminado,
                "error": self._error,
                "descargado": descargado,
                "total": self._total,
                "pos": pos,
                "buffer_ahead": max(0.0, descargado - pos),
                "trozo": self._trozo,
                "trozos": self._trozos,
                "progreso": self._progreso,
                "ruta": self._ruta or "",
            }

    def avance(self, segundos):
        """Fija la posición de reproducción (segundos desde el inicio)."""
        pos = max(0.0, float(segundos))
        with self._lock:
            self._pos = pos

    def cancela(self):
        """Pide parar la descarga; no espera al hilo de trabajo."""
        self._cancelado.set()

    def _on_progreso(self, datos):
        """Guarda el avance 0..1 del trozo actual que informa el descargador."""
        try:
            hechos = float(datos.get("hechos") or 0)
            total = float(datos.get("total") or 0)
        except (AttributeError, TypeError, ValueError):
            return
        progreso = hechos / total if total > 0 else 0.0
        progreso = max(0.0, min(1.0, progreso))
        with self._lock:
            self._progreso = progreso

    def _espera_buffer(self):
        """Bloquea hasta que el buffer por delante baja de un trozo.

        Se llama solo antes de los trozos posteriores al primero: el primero
        se baja siempre para que haya algo que reproducir. Devuelve False si
        entretanto se canceló.
        """
        while True:
            if self._cancelado.is_set():
                return False
            with self._lock:
                adelantado = self._descargado - self._pos
            if adelantado < self._trozo_sec:
                return True
            # event.wait despierta antes si llega `cancela`, y el bucle vuelve
            # a mirar la posición cada 0,2 s.
            self._cancelado.wait(_ESPERA_BUFFER)

    def _trabaja(self):
        cache_path = self._ruta
        chunk_path = None
        cache_f = None
        try:
            if self._espera is not None:
                self._espera()
            for i in range(self._trozos):
                if self._cancelado.is_set():
                    return
                if i > 0 and not self._espera_buffer():
                    return
                empieza = self._inicio + timedelta(seconds=i * self._trozo_sec)
                seg_i = min(self._trozo_sec,
                            self._total - i * self._trozo_sec)
                minutos = max(1, int(math.ceil(seg_i / 60.0)))
                url = self._url_de(empieza, minutos)
                with self._lock:
                    self._trozo = i
                    self._progreso = 0.0
                chunk_path = os.path.join(self._dir, "trozo_%d.ts" % i)
                max_s = max(_MAX_S_MINIMO,
                            minutos * _MAX_S_POR_MINUTO + _MAX_S_MARGEN)
                self._descargador(
                    url, chunk_path,
                    user_agent=self._user_agent,
                    on_progreso=self._on_progreso,
                    cancelado=self._cancelado,
                    max_s=max_s,
                )
                if self._cancelado.is_set():
                    return
                cache_f = open(cache_path, "ab")
                try:
                    with open(chunk_path, "rb") as origen:
                        shutil.copyfileobj(origen, cache_f)
                finally:
                    cache_f.close()
                    cache_f = None
                _borra(chunk_path)
                chunk_path = None
                with self._lock:
                    self._descargado += seg_i
                    if i == 0:
                        self._listo = True
        except Exception as e:
            # Si la excepción es la respuesta a una cancelación, no es un
            # fallo: el descargador suele lanzar "descarga cancelada".
            if not self._cancelado.is_set():
                with self._lock:
                    self._error = str(e) or type(e).__name__
        finally:
            try:
                if cache_f is not None:
                    cache_f.close()
                if chunk_path is not None:
                    _borra(chunk_path)
            finally:
                with self._lock:
                    self._terminado = True
