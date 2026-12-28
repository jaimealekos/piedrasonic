"""Las tareas: modelo, almacén y validación.

Responsabilidad
    Leer y escribir `datos/tareas.json` (atómico, con `threading.Lock`), crear,
    editar, borrar y cambiar de estado. Y decir si una tarea se solapa con otra.

La tarea y sus campos
    id, canal_id, canal_nombre, grupo, titulo,
    inicio_ts, fin_ts        <- la verdad, en época UTC
    mover_a                  <- None = carpeta por defecto
    margen_antes_s, margen_despues_s  <- None = el global de Opciones
    repetir, serie_id, siguiente_id   <- series: cómo se desplaza, qué la agrupa
                                         y cuál es su siguiente instancia
    estado, fichero, ficheros, bytes, cortes, intentos, error,
    empezo_ts, termino_ts    <- cuándo arrancó DE VERDAD y cuándo cerró
    primer_byte_ts           <- cuándo llegó la primera imagen (None = nunca llegó)
    intentos_arranque        <- cuántos intentos costó que llegara
    creada_ts, actualizada_ts

    pendiente -> grabando -> hecha | parcial | fallida
    pendiente -> cancelada
    grabando  -> cancelada     (se borra lo grabado)

    cerrando_ts              <- cuándo empezó el cierre (renombrar, mover): desde
                                ahí ya no se puede parar ni cancelar
    parada_ts                <- si se paró a mano una grabación en curso. La
                                tarea acaba `hecha` y `fin_ts` no se toca: las
                                series calculan la siguiente con inicio y fin.

Validación
    fin > inicio; duración razonable (se avisa si pasa de 6 h, no se impide); el
    canal existe; si hay `mover_a`, que la carpeta exista y se pueda escribir,
    comprobado ESCRIBIENDO.

Trampas
    * Nada de guardar la hora como texto local: el cambio de hora desplaza la
      grabación de la madrugada. Época UTC, y se pinta en local.
    * Un solape con `max_conexiones` a 1 significa que las dos grabaciones se
      tiran: se avisa al guardar, y el planificador lo respeta en ejecución.
    * JSON y no base de datos a propósito: son decenas de tareas y se leen con un
      editor cuando algo va mal.
    * Editar una tarea que ya está grabando cambia solo lo que se puede cambiar
      en caliente (la hora de fin y el destino); el canal, no.
"""

import json
import secrets
import statistics
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path


ESTADOS = {"pendiente", "grabando", "hecha", "parcial", "fallida", "cancelada"}
ESTADOS_FINALES = {"hecha", "parcial", "fallida", "cancelada"}
REPETICIONES = ("diaria", "semanal", "laborables")
MENSAJE_CERRANDO = ("La grabación ya está terminando y cerrando sus ficheros: "
                    "espera a que acabe, no se puede parar ni cancelar.")


def _nuevo_id(inicio_ts):
    """Genera un identificador legible a partir de la hora de inicio."""
    dt = datetime.utcfromtimestamp(inicio_ts)
    return f"t-{dt:%Y%m%d-%H%M}-{secrets.token_hex(2)}"


class AlmacenTareas:
    def __init__(self, ruta, log, config):
        self.ruta = Path(ruta)
        self.log = log
        self.config = config
        self._lock = threading.Lock()
        self._tareas = {}
        self._cargar()

    # ---- persistencia --------------------------------------------------
    def _cargar(self):
        if not self.ruta.exists():
            self._tareas = {}
            return
        try:
            with self.ruta.open("r", encoding="utf-8") as f:
                datos = json.load(f)
            self._tareas = {t["id"]: t for t in datos.get("tareas", []) if t.get("id")}
            self.log.info("tareas cargadas: %d", len(self._tareas))
        except (json.JSONDecodeError, OSError) as e:
            self.log.error("tareas.json está roto: %s", e)
            self._tareas = {}

    def _guardar(self):
        tmp = self.ruta.with_suffix(".tmp")
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        lista = sorted(self._tareas.values(), key=lambda t: t.get("inicio_ts", 0))
        with tmp.open("w", encoding="utf-8") as f:
            json.dump({"tareas": lista}, f, ensure_ascii=False, indent=2)
            f.write("\n")
        # En Windows (y en un recurso de red) el renombrado puede dar «acceso
        # denegado» un instante: el antivirus abre cada fichero recién escrito
        # para escanearlo, y mientras lo tiene no le dejan ser pisado. Esperar
        # unas décimas y reintentar es más honesto que perder tareas de memoria;
        # en Linux, que es donde suele correr el programa, el primer intento pasa siempre.
        for intento in range(4):
            try:
                tmp.replace(self.ruta)
                return
            except PermissionError:
                if intento == 3:
                    raise
                time.sleep(0.15 * (intento + 1))

    # ---- acceso --------------------------------------------------------
    def listar(self):
        with self._lock:
            return sorted(self._tareas.values(), key=lambda t: t.get("inicio_ts", 0), reverse=True)

    def obtener(self, tid):
        with self._lock:
            return self._tareas.get(tid)

    def activas(self):
        """Tareas que el planificador debe vigilar (pendientes o en curso)."""
        with self._lock:
            return [t for t in self._tareas.values()
                    if t.get("estado") in ("pendiente", "grabando")]

    def finalizadas(self):
        with self._lock:
            return [t for t in self._tareas.values()
                    if t.get("estado") in ESTADOS_FINALES]

    # ---- creación y modificación ---------------------------------------
    def crear(self, canal_id, canal_nombre, grupo, titulo, inicio_ts, fin_ts, mover_a=None,
              margen_antes_s=None, margen_despues_s=None, repetir=None, serie_id=None):
        if fin_ts <= inicio_ts:
            raise ValueError("La hora de fin debe ser posterior a la de inicio.")
        if fin_ts - inicio_ts > 6 * 3600:
            self.log.warning("tarea de más de 6 h: %s", titulo)
        if repetir is not None and repetir not in REPETICIONES:
            repetir = None

        ahora = time.time()
        tid = _nuevo_id(inicio_ts)
        fichero = str((self.config.grabaciones_dir / f"{tid}.part").resolve())
        tarea = {
            "id": tid,
            "canal_id": int(canal_id),
            "canal_nombre": str(canal_nombre or ""),
            "grupo": str(grupo or ""),
            "titulo": str(titulo or ""),
            "inicio_ts": float(inicio_ts),
            "fin_ts": float(fin_ts),
            "mover_a": mover_a,
            # Cortesía propia antes y después de la hora. `None` significa «usa
            # la global de Opciones», y esa diferencia importa: un hueco puesto
            # a mano no es lo mismo que ningún hueco.
            "margen_antes_s": margen_antes_s,
            "margen_despues_s": margen_despues_s,
            # Serie: `repetir` dice cómo se desplaza, `serie_id` agrupa a las
            # hermanas (el id de la primera) y `siguiente_id` apunta a la que ya
            # se generó —mientras sea nula es la que hay que generar—.
            "repetir": repetir,
            "serie_id": serie_id,
            "siguiente_id": None,
            "estado": "pendiente",
            "fichero": fichero,
            "ficheros": [],
            "bytes": 0,
            "cortes": [],
            "intentos": 0,
            "error": None,
            "empezo_ts": None,
            "termino_ts": None,
            # Cuándo llegó la PRIMERA imagen, y cuántos intentos costó. Un
            # canal que tarda media hora en dar señal y otro que entra a la
            # primera no son lo mismo, y sin esto se contaban igual.
            "primer_byte_ts": None,
            "intentos_arranque": 0,
            "creada_ts": ahora,
            "actualizada_ts": ahora,
        }

        # Idéntica a una que ya está puesta: no se duplica. Pasa más de lo que
        # parece —el navegador se queda sin red al enviar, no sabes si llegó y
        # le das otra vez— y con `max_conexiones` a 1 la segunda copia se
        # pelearía con la primera por la única conexión que da la cuenta.
        gemela = self.repetida(tarea)
        if gemela:
            self.log.info("la tarea %s ya estaba puesta; no se duplica", gemela["id"])
            return gemela

        # Aviso de solape (no se impide).
        solapes = self._buscar_solapes(tarea)
        if solapes:
            self.log.warning("la tarea %s se solapa con %s", tarea["id"], [s["id"] for s in solapes])

        with self._lock:
            self._tareas[tarea["id"]] = tarea
            self._guardar()
        return tarea

    def editar(self, tid, campos):
        with self._lock:
            t = self._tareas.get(tid)
            if not t:
                raise ValueError("Tarea no encontrada")

            if t.get("estado") == "grabando":
                # En caliente solo se puede cambiar fin y destino.
                permitidos = {"fin_ts", "mover_a", "titulo"}
            elif t.get("estado") == "pendiente":
                permitidos = {"titulo", "inicio_ts", "fin_ts", "mover_a",
                              "margen_antes_s", "margen_despues_s", "repetir"}
            else:
                raise ValueError("No se puede editar una tarea que ya terminó")

            for k, v in campos.items():
                if k in permitidos:
                    t[k] = v

            if "repetir" in campos:
                v = campos["repetir"] or None
                if v is not None and v not in REPETICIONES:
                    raise ValueError("Tipo de repetición desconocido.")
                t["repetir"] = v

            if t["fin_ts"] <= t["inicio_ts"]:
                raise ValueError("La hora de fin debe ser posterior a la de inicio.")

            t["actualizada_ts"] = time.time()
            self._guardar()
            return dict(t)

    def borrar(self, tid):
        with self._lock:
            t = self._tareas.get(tid)
            if not t:
                return
            if t.get("estado") == "pendiente":
                del self._tareas[tid]
                self._guardar()
                self.log.info("tarea %s borrada", tid)
            elif t.get("estado") == "grabando":
                if t.get("cerrando_ts"):
                    raise ValueError(MENSAJE_CERRANDO)
                t["estado"] = "cancelada"
                t["actualizada_ts"] = time.time()
                self._guardar()
                self.log.info("tarea %s marcada como cancelada", tid)
            else:
                del self._tareas[tid]
                self._guardar()
                self.log.info("tarea %s borrada del historial", tid)

    def parar(self, tid):
        """Pide parar ya una grabación en curso y conservar lo grabado.

        Solo apunta `parada_ts`: el planificador lo ve en su siguiente vuelta,
        para el grabador y la tarea cierra por el camino de siempre.
        """
        with self._lock:
            t = self._tareas.get(tid)
            if not t:
                raise ValueError("Tarea no encontrada")
            if t.get("estado") != "grabando":
                raise ValueError("Solo se puede parar una tarea que está grabando.")
            if t.get("cerrando_ts"):
                raise ValueError(MENSAJE_CERRANDO)
            t["parada_ts"] = time.time()
            t["actualizada_ts"] = t["parada_ts"]
            self._guardar()
            self.log.info("tarea %s: parada a mano", tid)
            return dict(t)

    def iniciar_cierre(self, tid):
        """Marca que la grabación ya cierra y devuelve la tarea tal como está.

        Es el punto sin vuelta atrás: tras esto, parar y cancelar se rechazan,
        y lo que el usuario alcanzó a decidir antes (`cancelada`) viaja en la
        copia devuelta, sin carreras con la web.
        """
        with self._lock:
            t = self._tareas.get(tid)
            if not t:
                return None
            t["cerrando_ts"] = time.time()
            t["actualizada_ts"] = t["cerrando_ts"]
            self._guardar()
            return dict(t)

    def actualizar(self, tid, **campos):
        """Cambia campos de una tarea (usado por planificador y grabador)."""
        with self._lock:
            t = self._tareas.get(tid)
            if not t:
                return None
            for k, v in campos.items():
                t[k] = v
            t["actualizada_ts"] = time.time()
            self._guardar()
            return dict(t)

    def repetida(self, tarea):
        """La tarea ya puesta que es la misma que esta, si la hay.

        Misma es: mismo canal y mismos segundos de principio y de fin, y que
        siga viva (pendiente o grabando). No se mira el título: lo que no se
        puede grabar dos veces es el mismo trozo del mismo canal.
        """
        for t in self._tareas.values():
            if t.get("estado") in ESTADOS_FINALES:
                continue
            if t.get("id") == tarea.get("id"):
                continue
            if (int(t.get("canal_id", -1)) == int(tarea["canal_id"])
                    and abs(t.get("inicio_ts", 0) - tarea["inicio_ts"]) < 1
                    and abs(t.get("fin_ts", 0) - tarea["fin_ts"]) < 1):
                return t
        return None

    # ---- solapes -------------------------------------------------------
    def _buscar_solapes(self, tarea, excluir_id=None):
        excluir_id = excluir_id or tarea.get("id")
        solapes = []
        for t in self._tareas.values():
            if t.get("id") == excluir_id:
                continue
            if t.get("estado") in ESTADOS_FINALES:
                continue
            if t["inicio_ts"] < tarea["fin_ts"] and tarea["inicio_ts"] < t["fin_ts"]:
                solapes.append(t)
        return solapes

    def solapes(self, tarea, excluir_id=None):
        """Las tareas activas que se solapan con esta.

        Público porque la web tiene que avisar ANTES de guardar, no solo
        escribirlo en el log después.
        """
        with self._lock:
            return self._buscar_solapes(tarea, excluir_id)

    def hay_solape(self, tarea):
        with self._lock:
            return bool(self._buscar_solapes(tarea))

    # ---- estimación desde el historial -----------------------------------
    def caudal_del_canal(self, canal_id):
        """(mediana de bytes/segundo, muestras grabadas) de este canal.

        Vale lo que el canal trajo de verdad, no lo que promete: unos salen
        dando 4 MB por minuto y otros 1. Si hay terminadas buenas (`hecha`) se
        usan solo esas —a una `parcial` le puede haber cruzado un corte y el
        ratio saldría falseado—; si no hay más remedio, las parciales. Las 20
        muestras más recientes, porque un canal cambia con los años y lo que
        era verdad en 2024 no pesa tanto como lo de anteayer.
        """
        canal_id = int(canal_id)
        with self._lock:
            todas = list(self._tareas.values())
        con_bytes = [t for t in todas
                     if int(t.get("canal_id") or -1) == canal_id
                     and t.get("estado") in ("hecha", "parcial")
                     and t.get("bytes")
                     and t.get("fin_ts", 0) > t.get("inicio_ts", 0)]
        muestras = [t for t in con_bytes if t.get("estado") == "hecha"] or con_bytes
        muestras.sort(key=lambda t: t.get("termino_ts") or t.get("actualizada_ts") or 0,
                      reverse=True)
        ratios = [t["bytes"] / (t["fin_ts"] - t["inicio_ts"]) for t in muestras[:20]]
        if not ratios:
            return None, 0
        return statistics.median(ratios), len(ratios)

    # ---- series ---------------------------------------------------------
    def siguiente_de_la_serie(self, tarea):
        """Crea la siguiente instancia de una serie que ya terminó.

        Solo hay una pendiente a la vez: la siguiente nace cuando la de antes
        cierra, y por eso se guarda `siguiente_id` en la madre —una tarea con
        `siguiente_id` ya no genera nada más, la cadena está en marcha—.

        El desplazamiento se hace EN HORA LOCAL: «cada día» significa a la misma
        hora de siempre, no `+86400 s`. Sumando segundos, la reposición de las
        21:00 se habría corrido a las 20:00 o a las 22:00 en cuanto cambiara la
        hora en el calendario.

        Si la fecha desplazada ya pasó —la máquina estuvo apagada una semana— no se
        echa de menos cada capítulo perdido: se sigue desplazando hasta caer en
        el futuro y de ahí en adelante se cumple como si nunca se hubieran
        apagado las luces.
        """
        repetir = tarea.get("repetir")
        if not repetir or repetir not in REPETICIONES:
            return None
        if tarea.get("siguiente_id"):
            return None
        if tarea.get("estado") not in ("hecha", "parcial", "fallida"):
            return None

        dias = {"diaria": 1, "semanal": 7, "laborables": 1}[repetir]
        ahora = time.time()
        ini = datetime.fromtimestamp(tarea["inicio_ts"])
        fin = datetime.fromtimestamp(tarea["fin_ts"])
        while True:
            ini += timedelta(days=dias)
            fin += timedelta(days=dias)
            if repetir == "laborables":
                # 5 es sábado y 6 domingo: se saltan de día en día, que el
                # reloj de pared no se mueva.
                while ini.weekday() >= 5:
                    ini += timedelta(days=1)
                    fin += timedelta(days=1)
            if ini.timestamp() > ahora:
                break

        nueva = self.crear(
            canal_id=tarea.get("canal_id"),
            canal_nombre=tarea.get("canal_nombre", ""),
            grupo=tarea.get("grupo", ""),
            titulo=tarea.get("titulo", ""),
            inicio_ts=ini.timestamp(),
            fin_ts=fin.timestamp(),
            mover_a=tarea.get("mover_a"),
            margen_antes_s=tarea.get("margen_antes_s"),
            margen_despues_s=tarea.get("margen_despues_s"),
            repetir=repetir,
            serie_id=tarea.get("serie_id") or tarea.get("id"),
        )
        return nueva

    # ---- recuperación --------------------------------------------------
    def tareas_a_recuperar(self):
        """Tareas que quedaron en 'grabando' de una ejecución anterior, y las
        canceladas cuyo grabador cayó antes de borrar lo grabado."""
        with self._lock:
            return [dict(t) for t in self._tareas.values()
                    if t.get("estado") == "grabando"
                    or (t.get("estado") == "cancelada" and self._restos_en_disco(t))]

    @staticmethod
    def _restos_en_disco(t):
        rutas = list(t.get("ficheros") or []) + [t.get("fichero")]
        return any(r and Path(r).is_file() for r in rutas)
