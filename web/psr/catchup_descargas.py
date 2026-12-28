"""Descarga en segundo plano de una franja de catch-up.

Responsabilidad
    Una sola descarga a la vez: recibe el canal y la franja ya validados por
    la web, habla con el panel mediante `XtreamClient`, baja los segmentos con
    `psr.descarga` y expone progreso, cancelación y resultado. Hay dos modos:
    guardar en el servidor (`iniciar`, en segundo plano) o reenviar los
    segmentos al navegador sin tocarlos en disco (`transmitir`, en el hilo que
    llama). No es interfaz ni sabe de HTTP.

Trampas
    * `estado()` devuelve siempre copias: el hilo trabajador sigue mutando el
      trabajo mientras la web lo lee.
    * La URL de timeshift lleva usuario y contraseña en la ruta: no se guarda
      en el trabajo, no se escribe en el log y los errores pasan por
      `descarga.sanear`.
    * El trabajo no se guarda en disco; si el proceso muere, el `.part` lo
      limpia `descarga_hls` la próxima vez que se descargue al mismo destino.
"""

import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

from . import catchup, descarga
from .descarga import DescargaError, descarga_hls
from .xtream import XtreamClient


HILOS = 4
ESPERA_MAX_BASE_S = 1800
FACTOR_TIEMPO_MAX = 240
MARGEN_TIEMPO_MAX_S = 600


class DescargaEnCurso(ValueError):
    pass


def tiempo_maximo(minutos):
    """Tope de segundos para descargar una franja de `minutos` minutos."""
    return max(ESPERA_MAX_BASE_S,
               int(minutos) * FACTOR_TIEMPO_MAX + MARGEN_TIEMPO_MAX_S)


def _copia(trabajo):
    """Copia profunda de un trabajo, listas de progreso incluidas."""
    if trabajo is None:
        return None
    copia = dict(trabajo)
    progreso = dict(trabajo.get("progreso") or {})
    progreso["hilos_bytes"] = list(progreso.get("hilos_bytes") or [])
    progreso["hilos_vel"] = list(progreso.get("hilos_vel") or [])
    copia["progreso"] = progreso
    return copia


def _progreso_inicial():
    return {
        "hechos": 0,
        "total": 0,
        "bytes": 0,
        "segundos": 0.0,
        "hilos": 0,
        "hilos_bytes": [],
        "hilos_vel": [],
        "velocidad": 0.0,
        "eta_s": None,
    }


class GestorDescargas:
    def __init__(self, config, log, cliente=None, descargador=None):
        self.config = config
        self.log = log
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._activa = None
        self._ultima = None
        self._cancelar = None
        self._cliente = cliente or XtreamClient
        self._descargador = descargador or descarga_hls

    def estado(self):
        with self._lock:
            return {
                "en_curso": _copia(self._activa),
                "ultima": _copia(self._ultima),
            }

    def _reservar(self, canal, inicio, fin, inicio_texto, minutos, modo):
        if not isinstance(canal, dict):
            raise ValueError("el canal debe ser un diccionario")
        if canal.get("stream_id") in (None, ""):
            raise ValueError("el canal debe tener stream_id")
        if not isinstance(inicio, datetime) or not isinstance(fin, datetime):
            raise ValueError("inicio y fin deben ser fechas (datetime)")

        with self._lock:
            if self._activa is not None:
                raise DescargaEnCurso("ya hay una descarga de catch-up en curso")

            canal_nombre = canal.get("name") or str(canal["stream_id"])
            if modo == "servidor":
                directorio = Path(self.config.grabaciones_dir)
                directorio.mkdir(parents=True, exist_ok=True)
                destino = catchup.ruta_destino(
                    self.config.grabaciones_dir, canal_nombre, inicio, fin)
                nombre = destino.name
                destino_valor = str(destino)
            else:
                nombre = catchup.nombre_fichero(canal_nombre, inicio, fin)
                destino_valor = None

            trabajo = {
                "id": secrets.token_hex(4),
                "estado": "preparando",
                "canal_id": canal["stream_id"],
                "canal_nombre": canal_nombre,
                "inicio": inicio_texto,
                "fin": fin.strftime("%Y-%m-%d:%H-%M"),
                "minutos": minutos,
                "nombre": nombre,
                "destino": destino_valor,
                "modo": modo,
                "entregando": False,
                "progreso": _progreso_inicial(),
                "bytes": 0,
                "segmentos": 0,
                "segundos": None,
                "error": None,
                "iniciado_ts": time.time(),
                "terminado_ts": None,
            }
            self._activa = trabajo
            self._ultima = None
            evento = threading.Event()
            self._cancelar = evento
            return trabajo, evento

    def iniciar(self, canal, inicio, fin, inicio_texto, minutos):
        trabajo, evento = self._reservar(
            canal, inicio, fin, inicio_texto, minutos, "servidor")
        threading.Thread(target=self._ejecutar, args=(trabajo, evento),
                         daemon=True).start()
        return _copia(trabajo)

    def cancelar(self):
        with self._lock:
            if self._activa is None:
                return False
            self._cancelar.set()
            if self._activa["estado"] in ("preparando", "descargando"):
                self._activa["estado"] = "cancelando"
            self.log.info("catch-up: cancelando descarga [%s] de %s",
                           self._activa.get("modo", "servidor"),
                           self._activa["nombre"])
            return True

    def esperar(self, timeout=None):
        with self._cond:
            if timeout is not None:
                limite = time.monotonic() + timeout
                while self._activa is not None:
                    restante = limite - time.monotonic()
                    if restante <= 0:
                        break
                    self._cond.wait(restante)
            else:
                while self._activa is not None:
                    self._cond.wait()
            return _copia(self._ultima)

    def transmitir(self, canal, inicio, fin, inicio_texto, minutos, abrir_salida):
        """Baja la franja y la reenvía en el hilo que llama, sin tocar disco."""
        trabajo, evento = self._reservar(
            canal, inicio, fin, inicio_texto, minutos, "navegador")
        resultado = self._ejecutar(trabajo, evento, abrir_salida=abrir_salida)
        return _copia(resultado)

    def _ejecutar(self, trabajo, cancelar, abrir_salida=None):
        nombre = trabajo["nombre"]
        modo = trabajo["modo"]
        resultado = None
        salida = None
        try:
            if cancelar.is_set():
                raise DescargaError("descarga cancelada")

            p = self.config.datos_panel()
            if not p.get("url") or not p.get("usuario") or not p.get("contrasena"):
                raise DescargaError(
                    "falta configurar la cuenta del panel IPTV en Opciones")

            cli = self._cliente(p["url"], p["usuario"], p["contrasena"],
                                user_agent=p["user_agent"], output=p["formato"],
                                timeout=20)
            cli.login()

            if cancelar.is_set():
                raise DescargaError("descarga cancelada")

            inicio_srv = cli.a_hora_servidor_texto(trabajo["inicio"])
            url = cli.timeshift_url(trabajo["canal_id"], inicio_srv,
                                    trabajo["minutos"])

            if abrir_salida is not None:
                salida = abrir_salida(nombre, cancelar.is_set)

            def on_progreso(est):
                with self._lock:
                    if self._activa is trabajo:
                        trabajo["progreso"] = {
                            **est,
                            "hilos_bytes": list(est.get("hilos_bytes") or []),
                            "hilos_vel": list(est.get("hilos_vel") or []),
                        }
                        if trabajo["estado"] == "preparando":
                            trabajo["estado"] = "descargando"
                        if salida is not None and salida.iniciado:
                            trabajo["entregando"] = True

            if salida is not None:
                res = self._descargador(
                    url, trabajo["destino"], user_agent=p["user_agent"],
                    on_progreso=on_progreso, cancelado=cancelar.is_set,
                    max_s=None, hilos=HILOS, salida=salida)
                salida.terminar()
            else:
                res = self._descargador(
                    url, trabajo["destino"], user_agent=p["user_agent"],
                    on_progreso=on_progreso, cancelado=cancelar,
                    max_s=tiempo_maximo(trabajo["minutos"]), hilos=HILOS)

            resultado = _copia(trabajo)
            resultado.update({
                "estado": "terminada",
                "bytes": int(res.get("bytes", 0)),
                "segmentos": int(res.get("segmentos", 0)),
                "segundos": float(res.get("segundos", 0.0)),
                "error": None,
                "terminado_ts": time.time(),
            })
            self.log.info(
                "catch-up: descarga terminada [%s]: %s (%d bytes, %d segmentos)",
                modo, nombre, resultado["bytes"], resultado["segmentos"])
        except Exception as e:
            mensaje = descarga.sanear(str(e) or type(e).__name__)
            es_cancelada = "cancelada" in mensaje.lower()
            if (isinstance(e, ConnectionError) and salida is not None
                    and salida.iniciado):
                es_cancelada = True
            resultado = _copia(trabajo)
            resultado.update({
                "estado": "cancelada" if es_cancelada else "fallida",
                "error": None if es_cancelada else mensaje,
                "terminado_ts": time.time(),
            })
            if es_cancelada:
                self.log.info("catch-up: descarga cancelada [%s]: %s",
                              modo, nombre)
            else:
                self.log.warning("catch-up: descarga fallida [%s]: %s: %s",
                                 modo, nombre, mensaje)
        finally:
            with self._cond:
                if self._activa is trabajo:
                    self._ultima = resultado
                    self._activa = None
                    self._cancelar = None
                    self._cond.notify_all()
        return resultado
