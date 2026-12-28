"""Grabar un canal a un fichero, aunque el canal se caiga.

Es el corazón del programa. Las decisiones de abajo están medidas contra
canales y ffmpeg reales: varias de las alternativas obvias ya se probaron y
no funcionan.
"""

import os
import queue
import re
import subprocess
import threading
import time
from pathlib import Path


# Plan de espera entre reconexiones: 2, 2, 5, 5, 10, 10, 15, 15...
_ESPERAS = [2, 2, 5, 5, 10, 10]

# Segundos sin recibir un byte tras los que se da el canal por callado y se
# vuelve a conectar. Tiene que ser mayor que lo que tarda ffmpeg en sondear la
# entrada (medido: 5,0 s) para no cortar una conexión que solo está arrancando.
_SIN_DATOS_S = 20

# Trozos de 64 kB que caben en la cola antes de frenar al lector: 4 MB, que a la
# tasa de un canal de television son unos pocos segundos de holgura.
_COLA_TROZOS = 64

# Salto minimo hacia delante al reanudar, en segundos. Los sellos de tiempo no
# pueden repetirse ni ir hacia atras, o el demultiplexor se pierde.
_SALTO_MINIMO_S = 1.0

# A partir de cuantos segundos un salto en la linea de tiempo se considera un
# hueco digno de rotular en el .srt.
_HUECO_MINIMO_S = 2.0

# Intentos seguidos sin recibir un solo byte tras los que se da por hecho que
# el canal no va a arrancar por las buenas. Al llegar aqui se llama una vez a
# `_sin_conexion_persistente`.
_INTENTOS_SIN_CONEXION = 3


def _a_segundos(texto):
    """'00:01:23.45' -> 83.45. Devuelve 0 si ffmpeg dice 'N/A'."""
    try:
        h, m, seg = texto.strip().split(":")
        return int(h) * 3600 + int(m) * 60 + float(seg)
    except (ValueError, AttributeError):
        return 0.0


class Grabacion(threading.Thread):
    """Hilo dueño de una grabación: ffmpeg, fichero y reconexiones."""

    def __init__(self, tarea, url, fichero_salida, config, log, on_finalizar):
        super().__init__(daemon=True)
        self.tarea = tarea
        self.url = url
        self.fichero_salida = fichero_salida
        self.config = config
        self.log = log
        self.on_finalizar = on_finalizar
        self._evento_parar = threading.Event()
        self._ffmpeg = None
        self._archivo = None
        self._archivo_lock = threading.Lock()
        self._inicio = time.monotonic()
        self._firma_actual = {}     # {video: (codec, res), audio: (codec,)}
        self._firma_ciclo = {}
        self._cortes = []
        # Dónde acaba lo que ya está escrito, en la línea de tiempo DEL FICHERO
        # (no en el reloj de pared: ver `_offset_para_este_ciclo`).
        self._fin_linea = 0.0
        # El panel puede servir segmentos HLS sin extensión («…_000000128?token=»)
        # y ffmpeg ≥ 7.1 los rechaza con un «Invalid data found» que no dice por
        # qué (visto con 8.1.3: ni un byte en una hora). Cuando ffmpeg lo dice
        # en stderr, los siguientes intentos llevan `-extension_picky 0`.
        self._hls_sin_extension = False
        self._offset_ciclo = 0.0
        self._time_ciclo = 0.0      # último `out_time` que ha dicho ffmpeg
        self._intentos = 0
        self._bytes = 0
        self._terminada = False
        # Cuándo llegó el PRIMER byte, y cuántos intentos costó. Mientras esto
        # sea `None` la grabación no ha empezado de verdad: hay conexión o no
        # la hay, pero no hay vídeo del que puedan faltar trozos. La diferencia
        # importa en tres sitios —la línea de tiempo, los cortes y lo que se le
        # cuenta al usuario— y antes no se hacía en ninguno.
        self._primer_byte_ts = None
        self._intentos_arranque = 0
        # Intentos seguidos que no han traído un solo byte. Se pone a cero en
        # cuanto llega uno.
        self._intentos_secos = 0
        self._avisado_sin_conexion = False
        self._user_agent = config.datos_panel().get("user_agent", "VLC/3.0.20 LibVLC/3.0.20")

    def parar(self):
        """Pide el cierre ordenado de la grabación."""
        self._evento_parar.set()
        self._matar_ffmpeg()

    def _fin_efectivo(self):
        """Hasta cuándo hay que grabar, con el margen de cortesía incluido.

        Se lee de `self.tarea` en cada vuelta y no se guarda en una variable
        porque el diccionario es el MISMO que tiene el almacén: así, editar la
        hora de fin de una tarea que ya está grabando surte efecto en caliente.
        """
        # El margen propio de la tarea manda sobre el global de Opciones; `None`
        # en la tarea es «vale el global». Sin esto, un margen por tarea mayor
        # que el global se quedaba en el planificador y el grabador cerraba
        # antes por su cuenta.
        margen = 0
        try:
            propio = self.tarea.get("margen_despues_s")
            margen = max(0, int(propio if propio is not None
                                else self.config.get("margen_despues_s", 0)))
        except (TypeError, ValueError):
            margen = 0
        return self.tarea.get("fin_ts", 0) + margen

    def run(self):
        try:
            self._archivo = open(self.fichero_salida, "ab")
            self.log.info("tarea %s: fichero abierto %s", self.tarea["id"], self.fichero_salida)

            while not self._evento_parar.is_set():
                if time.time() >= self._fin_efectivo():
                    break

                ok = self._ciclo_ffmpeg()
                if ok is True:
                    break
                if ok is False and self._evento_parar.is_set():
                    break

                self._intentos += 1
                self.tarea["intentos"] = self._intentos
                espera = _ESPERAS[min(self._intentos - 1, len(_ESPERAS) - 1)]
                if espera >= 10 and self._intentos > len(_ESPERAS):
                    espera = 15
                self.log.info("tarea %s: reconexión %d, esperando %d s",
                              self.tarea["id"], self._intentos, espera)
                self._evento_parar.wait(espera)

        except Exception as e:
            self.log.exception("tarea %s: error grave en el grabador", self.tarea["id"])
            self.tarea = {**self.tarea, "error": str(e)}
        finally:
            self._cerrar_archivo()
            self._terminada = True
            self.tarea = {**self.tarea, **self.datos_actuales()}
            self.on_finalizar(self.tarea, self.fichero_salida)

    def _offset_para_este_ciclo(self):
        """Desde qué segundo escribe ffmpeg lo que venga ahora.

        Es el número que hace que un fichero con cortes se vea del tirón, así
        que conviene entender de dónde sale. La regla es: **nunca por detrás de
        lo ya escrito**. Los sellos de tiempo tienen que subir siempre; si el
        tramo nuevo empieza antes de donde acabó el anterior, el reproductor se
        pierde en el empalme.

        Se toma el mayor de dos candidatos:

        * el final de lo ya escrito más un segundo, y
        * los segundos de reloj desde que empezó la grabación.

        El segundo es el que interesa cuando ha habido un corte de verdad: deja
        el hueco del tamaño que duró, como en el reproductor. El primero existe
        por el HLS, y no es un detalle menor: el canal se sirve en trozos de 10
        s y ffmpeg se baja de golpe toda la ventana disponible —medido contra
        este panel: 20 s de vídeo por cada segundo de reloj—, así que a los 10
        s de reloj el fichero puede llevar ya 60 s de programa. Usando solo el
        reloj, el tramo siguiente se escribiría ENCIMA, con sellos de tiempo
        hacia atrás.
        """
        pared = time.monotonic() - self._inicio
        return max(self._fin_linea + _SALTO_MINIMO_S, pared) if self._fin_linea else max(0.0, pared)

    def _anotar_hueco(self, desde, hasta):
        """Apunta un salto de la línea de tiempo, que es lo que se verá como
        hueco al reproducir y lo que rotula el `.srt`.

        Solo cuenta como hueco lo que pasa **después de que haya llegado
        vídeo**: un corte es la señal que se va habiendo llegado antes. Los
        reintentos de un canal que todavía no ha soltado un byte no dejan
        ningún agujero en el fichero, porque no hay fichero que agujerear.
        Contarlos era lo que llenaba el log de «huecos» de 15 s —el tiempo de
        espera entre reintentos, ni más ni menos— en una grabación que no
        había empezado.
        """
        if self._primer_byte_ts is None:
            return
        if hasta - desde < _HUECO_MINIMO_S:
            return
        self._cortes.append({"inicio_s": desde, "fin_s": hasta})
        # El diccionario de la tarea es el que enseña `/estado`: apuntando aquí
        # los cortes se ven mientras la grabación está en marcha, no solo al
        # terminar.
        self.tarea["cortes"] = list(self._cortes)
        self.log.info("tarea %s: hueco de %.1f s (del segundo %.1f al %.1f)",
                      self.tarea["id"], hasta - desde, desde, hasta)

    def _apuntar_primer_byte(self):
        """El canal ha soltado su primer byte: aquí empieza la grabación.

        La línea de tiempo arranca AHORA, no cuando empezó la tarea. Si el
        canal ha tardado veinticinco minutos en dar señal, el fichero no puede
        empezar con veinticinco minutos de vacío por delante: eso es lo que
        pasaba, porque el desplazamiento salía del reloj de pared desde el
        primer intento.
        """
        self._primer_byte_ts = time.time()
        self._intentos_arranque = self._intentos
        self._inicio = time.monotonic()
        self.tarea["primer_byte_ts"] = self._primer_byte_ts
        self.tarea["intentos_arranque"] = self._intentos_arranque
        if self._intentos:
            self.log.info("tarea %s: primera señal tras %d intento(s), %.0f s "
                          "desde que empezó la tarea",
                          self.tarea["id"], self._intentos,
                          self._primer_byte_ts - self.tarea.get("empezo_ts",
                                                                self._primer_byte_ts))

    def _sin_conexion_persistente(self):
        """Tres intentos seguidos sin un solo byte: el canal no arranca.

        Solo lo dice una vez en el log, para que se distinga de un canal que va
        y viene: la diferencia entre «no conecta» y «se corta» no se ve en una
        lista de reconexiones a secas.
        """
        if not self._avisado_sin_conexion:
            self._avisado_sin_conexion = True
            self.log.warning("tarea %s: %d intentos seguidos sin recibir nada del canal; "
                             "no es un corte, es que no conecta",
                             self.tarea["id"], self._intentos_secos)

    def _ciclo_ffmpeg(self):
        """Lanza ffmpeg una vez. Devuelve True si la tarea acabó, False si hay que reconectar."""
        self._firma_ciclo = {}
        self._time_ciclo = 0.0
        # Mientras el canal no haya soltado un byte, el reloj de la línea de
        # tiempo no corre: se rearma en cada intento. Si no, un canal que tarda
        # media hora en dar señal produce un fichero que empieza con media hora
        # de vacío —el desplazamiento salía del reloj de pared desde el primer
        # intento— y ese hueco no se puede quitar luego.
        if self._primer_byte_ts is None:
            self._inicio = time.monotonic()
        bytes_al_empezar = self._bytes
        offset = self._offset_para_este_ciclo()
        if self._fin_linea:
            self._anotar_hueco(self._fin_linea, offset)
        self._offset_ciclo = offset
        args = [
            "ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "info",
            # `-progress` es como ffmpeg dice por dónde va sin el ruido de las
            # líneas de estado: hace falta para saber dónde acaba lo escrito.
            "-nostats", "-progress", "pipe:2",
            "-user_agent", self._user_agent,
            "-rw_timeout", "15000000",
        ]
        if self._hls_sin_extension:
            # Solo tras verlo: la opción es del demuxer HLS, y si la URL `.m3u8`
            # trae MPEG-TS crudo ffmpeg no arranca («Option not found»).
            args += ["-extension_picky", "0"]
        args += [
            "-i", self.url,
            "-map", "0:v:0", "-map", "0:a:0", "-sn", "-dn",
            "-c", "copy",
            "-f", "mpegts", "-mpegts_flags", "+resend_headers",
            "-mpegts_service_id", "1", "-mpegts_start_pid", "256",
            "-mpegts_pmt_start_pid", "4096",
            "-muxdelay", "0", "-muxpreload", "0",
            "-output_ts_offset", "%.3f" % max(0.0, offset),
            "pipe:1",
        ]

        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP

        try:
            self._ffmpeg = subprocess.Popen(
                args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs)
        except FileNotFoundError:
            self.log.error("ffmpeg no encontrado en el PATH")
            self._evento_parar.set()
            return False

        stderr_hilo = threading.Thread(target=self._leer_stderr, daemon=True)
        stderr_hilo.start()
        # Antes de escribir un solo byte hay que saber con qué códecs vuelve el
        # canal: si han cambiado, esos bytes van a un fichero nuevo. Medido con
        # ffmpeg 9 contra el canal falso: la ficha del stream tarda 5,0 s en
        # salir por stderr, o sea que los 5 s de espera que había antes se
        # quedaban justo cortos y el cambio de códecs pasaba desapercibido.
        # El volcado se lee en su propio hilo. Leer aquí mismo con
        # `stdout.read()` era lo natural, pero bloquea hasta que hay bytes: si
        # el canal se queda CALLADO —el socket sigue abierto y no llega vídeo—
        # el grabador se quedaba ahí parado, sin apuntar el corte, sin
        # reconectar y sin parar a su hora. Con la cola se puede esperar con
        # reloj en mano.
        #
        # El lector arranca ANTES de esperar la firma, y con él el reloj del
        # silencio: un canal que se queda mudo justo mientras ffmpeg sondea la
        # entrada tardaba en detectarse la espera de la firma MÁS el plazo del
        # vigilante. Lo que llega mientras tanto se queda en la cola, sin
        # escribirse, hasta saber con qué códecs viene.
        cola = queue.Queue(maxsize=_COLA_TROZOS)
        lector = threading.Thread(target=self._bombear_stdout,
                                  args=(self._ffmpeg, cola), daemon=True)
        lector.start()
        ultimo_dato = time.monotonic()

        self._esperar_firma(timeout=20)
        self._evaluar_firma_al_inicio()
        try:
            while True:
                if time.time() >= self._fin_efectivo():
                    self._matar_ffmpeg()
                    return True

                try:
                    chunk = cola.get(timeout=1.0)
                except queue.Empty:
                    chunk = b""

                if chunk is None:          # ffmpeg cerró la salida: se acabó
                    return False

                if chunk:
                    if self._primer_byte_ts is None:
                        self._apuntar_primer_byte()
                    ultimo_dato = time.monotonic()
                    with self._archivo_lock:
                        if self._archivo:
                            self._archivo.write(chunk)
                    self._bytes += len(chunk)
                    # El diccionario de la tarea es el del almacén: apuntando
                    # aquí el tamaño, la página de tareas y /estado lo enseñan
                    # mientras la grabación está en marcha, no solo al final.
                    self.tarea["bytes"] = self._bytes
                    continue

                # Sin bytes. Puede ser que ffmpeg haya muerto, o que el canal se
                # haya quedado callado. Que no lleguen durante unos segundos es
                # NORMAL en HLS: el canal viaja en trozos de diez segundos y
                # entre trozo y trozo no hay nada que escribir. Por eso aquí no
                # se apunta ningún corte; los huecos se sacan de la línea de
                # tiempo, en `_anotar_hueco`.
                if self._ffmpeg is None or self._ffmpeg.poll() is not None:
                    return False

                if time.monotonic() - ultimo_dato > _SIN_DATOS_S:
                    # Corte callado: ffmpeg vivo y sin soltar un byte. No se
                    # espera más, porque puede estarse así hasta el fin de la
                    # tarea; se corta por lo sano y se vuelve a conectar.
                    self.log.warning("tarea %s: %d s sin recibir nada, se reconecta",
                                     self.tarea["id"], _SIN_DATOS_S)
                    return False

        except Exception as e:
            self.log.warning("tarea %s: error leyendo ffmpeg: %s", self.tarea["id"], e)
            return False
        finally:
            self._matar_ffmpeg()
            lector.join(timeout=2)
            stderr_hilo.join(timeout=2)   # al salir ya se ha leído el último out_time
            self._aplicar_firma_ciclo()
            fin = self._offset_ciclo + self._time_ciclo
            # Un intento que no escribió nada no mueve el final: si lo moviera,
            # cada reintento de un canal que no arranca sumaría `_SALTO_MINIMO_S`
            # y el fichero empezaría con un segundo de vacío por intento.
            if self._bytes > bytes_al_empezar and fin > self._fin_linea:
                self._fin_linea = fin
            # Un ciclo que no ha traído un solo byte no es un corte: es que no
            # hay conexión. Se cuentan seguidos, y al tercero se avisa por el
            # punto donde entrará el arreglo alternativo.
            if self._bytes > bytes_al_empezar:
                self._intentos_secos = 0
                self._avisado_sin_conexion = False
            else:
                self._intentos_secos += 1
                if self._intentos_secos >= _INTENTOS_SIN_CONEXION:
                    self._sin_conexion_persistente()

    @staticmethod
    def _bombear_stdout(proceso, cola):
        """Pasa el volcado de ffmpeg a la cola. `None` avisa de que se acabó."""
        try:
            while True:
                trozo = proceso.stdout.read(65536)
                if not trozo:
                    break
                cola.put(trozo)
        except Exception:
            pass
        finally:
            try:
                cola.put(None, timeout=5)
            except Exception:
                pass

    def _esperar_firma(self, timeout=20):
        """Espera a que stderr muestre la firma del stream.

        ffmpeg no imprime la ficha del stream hasta que termina de sondear la
        entrada: medido, 5,0 s con este canal. Por eso se espera de sobra. Se
        sale antes por dos motivos: porque ya está la firma, o porque ffmpeg se
        ha muerto —ahí no va a llegar nunca y el que manda es el bucle de
        reconexión—.
        """
        fin = time.monotonic() + timeout
        while time.monotonic() < fin:
            if self._firma_ciclo.get("video"):
                return
            if self._evento_parar.is_set():
                return
            proceso = self._ffmpeg
            if proceso is None or proceso.poll() is not None:
                return
            time.sleep(0.05)
        self.log.warning("tarea %s: ffmpeg no dijo con qué códecs viene en %d s",
                         self.tarea["id"], timeout)

    def _leer_stderr(self):
        """Lee stderr: la firma de códecs, por dónde va ffmpeg y las quejas.

        Se parte por `\r` además de por `\n` porque ffmpeg escribe el avance
        pisando la misma línea; con `readline` a secas, todo eso llegaba junto
        y tarde.
        """
        salida = self._ffmpeg.stderr if self._ffmpeg else None
        if salida is None:
            return
        resto = b""
        try:
            while True:
                trozo = salida.read1(4096) if hasattr(salida, "read1") else salida.read(1)
                if not trozo:
                    break
                resto += trozo
                partes = re.split(b"[\r\n]", resto)
                resto = partes.pop()
                for cruda in partes:
                    self._linea_stderr(cruda.decode("utf-8", "replace").strip())
            if resto:
                self._linea_stderr(resto.decode("utf-8", "replace").strip())
        except Exception:
            pass

    def _linea_stderr(self, texto):
        if not texto:
            return
        if texto.startswith("out_time="):
            self._time_ciclo = max(self._time_ciclo, _a_segundos(texto[9:]))
            return
        if "Stream #0" in texto:
            self._procesar_firma(texto)
            return
        if "allowed_segment_extensions" in texto and not self._hls_sin_extension:
            self._hls_sin_extension = True
            self.log.warning("tarea %s: los segmentos HLS no llevan extensión; "
                             "se reintenta aceptándolos", self.tarea["id"])
            return
        bajo = texto.lower()
        if any(p in bajo for p in ("error", "failed", "cannot")):
            if self.url not in texto:
                self.log.warning("ffmpeg: %s", texto[:200])

    def _procesar_firma(self, linea):
        """Extrae la firma del códec de stderr."""
        m = re.search(r"Stream\s+#0:\d+.*Video:\s+(\w+)", linea)
        if m:
            codec = m.group(1)
            # La resolución aparece como " 1920x1080 [SAR..."; ignoramos 0x100 de los PIDs.
            res = re.search(r"\s(\d+)x(\d+)\s", linea)
            self._firma_ciclo["video"] = (codec, f"{res.group(1)}x{res.group(2)}" if res else "")
            return

        m = re.search(r"Stream\s+#0:\d+.*Audio:\s+(\w+)", linea)
        if m:
            self._firma_ciclo["audio"] = (m.group(1),)

    def _evaluar_firma_al_inicio(self):
        """Compara la firma recién obtenida con la anterior y cambia de fichero si cambió."""
        if not self._firma_ciclo:
            return
        if self._firma_actual and (
                self._firma_ciclo.get("video") != self._firma_actual.get("video") or
                self._firma_ciclo.get("audio") != self._firma_actual.get("audio")):
            self.log.warning("tarea %s: cambio de códecs %s -> %s",
                             self.tarea["id"], self._firma_actual, self._firma_ciclo)
            self._cambiar_fichero()
        self._firma_actual = dict(self._firma_ciclo)

    def _aplicar_firma_ciclo(self):
        """Al terminar un ciclo, conserva la firma para el siguiente."""
        if self._firma_ciclo:
            self._firma_actual = dict(self._firma_ciclo)

    def _cambiar_fichero(self):
        """Cierra el fichero actual y abre uno nuevo."""
        with self._archivo_lock:
            try:
                if self._archivo:
                    self._archivo.flush()
                    self._archivo.close()
            except Exception:
                pass

            self.tarea.setdefault("ficheros", []).append(self.fichero_salida)
            self.log.info("tarea %s: fichero cerrado por cambio de códecs, anterior: %s",
                          self.tarea["id"], self.fichero_salida)

            base = Path(self.fichero_salida).with_suffix("")
            i = 2
            while True:
                nuevo = Path(f"{base} ({i}).part")
                if not nuevo.exists():
                    break
                i += 1
            self.fichero_salida = str(nuevo)
            self._archivo = open(self.fichero_salida, "ab")
            self.log.info("tarea %s: nuevo fichero %s", self.tarea["id"], self.fichero_salida)

    def _matar_ffmpeg(self):
        if self._ffmpeg is None:
            return
        try:
            if os.name == "nt":
                self._ffmpeg.send_signal(subprocess.CTRL_BREAK_EVENT)
            else:
                self._ffmpeg.terminate()
        except Exception:
            pass
        try:
            self._ffmpeg.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                self._ffmpeg.kill()
                self._ffmpeg.wait(timeout=2)
            except Exception:
                pass
        self._ffmpeg = None

    def _cerrar_archivo(self):
        with self._archivo_lock:
            if self._archivo:
                try:
                    self._archivo.flush()
                    self._archivo.close()
                except Exception:
                    pass
                self._archivo = None

    def datos_actuales(self):
        """Devuelve el estado actual para que el planificador lo guarde."""
        return {
            "bytes": self._bytes,
            "cortes": list(self._cortes),
            "intentos": self._intentos,
            "fichero": self.fichero_salida,
            "ficheros": list(self.tarea.get("ficheros", [])),
            # Cuándo llegó la primera imagen y cuánto costó: sin esto, una
            # grabación que tardó media hora en arrancar y otra que entró a la
            # primera se cuentan igual.
            "primer_byte_ts": self._primer_byte_ts,
            "intentos_arranque": self._intentos_arranque,
        }

    def terminada(self):
        return self._terminada
