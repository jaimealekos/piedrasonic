"""El bucle que mira el reloj.

Responsabilidad
    Despertarse cada 5 s y decidir: arrancar las tareas que empiezan, parar las
    que acaban, y no pasarse de `max_conexiones` (1 por defecto: estas cuentas
    suelen permitir una sola conexión simultánea).

Al arrancar, recuperar
    Una tarea que quedó en `grabando` de una ejecución anterior no está grabando
    nada. Si su ventana sigue abierta, se retoma lo que queda y acabará
    `parcial`; si ya pasó, se cierra según lo que haya en disco. Un corte de luz
    no puede dejar tareas fantasma.

Trampas
    * Se compara contra `time.time()` (época UTC), nunca contra horas locales.
    * Una tarea creada con la hora ya empezada se graba desde ya, con lo que
      quede, y acaba `parcial`. No se descarta en silencio.
    * Si no hay hueco de conexión, la tarea espera y entra en cuanto lo haya, con
      el motivo escrito. Nunca dos ffmpeg si el límite es 1.
    * El bucle no puede morirse por una excepción de una tarea: cada decisión va
      protegida y el fallo se anota en esa tarea, no tumba el planificador.
    * Se despierta con `threading.Event.wait(5)`, para poder cortarlo al salir
      sin esperar los 5 s.
"""

import threading
import time
from pathlib import Path

from psr import avisos, posterior
from psr.grabador import Grabacion
from psr.xtream import XtreamClient


# El login de control de la cuenta: barato (0,2 s medidos) y da el bloque
# `cuenta` de /estado —caducidad, conexiones— sin esperar a que nadie lo pida.
_INTERVALO_CUENTA_S = 6 * 3600


class Planificador(threading.Thread):
    def __init__(self, config, tareas, catalogo, log, salud=None):
        super().__init__(daemon=True)
        self.config = config
        self.tareas = tareas
        self.catalogo = catalogo
        self.log = log
        self.salud = salud
        self._evento_parar = threading.Event()
        self._activas = {}  # tarea_id -> Grabacion
        self._lock = threading.Lock()
        self._ultima_cuenta_ts = 0.0

    def run(self):
        self._recuperar()
        while not self._evento_parar.is_set():
            try:
                self._ciclo()
            except Exception as e:
                self.log.exception("error en el planificador: %s", e)
            self._evento_parar.wait(5)
        self._parar_todas()

    def parar(self):
        self._evento_parar.set()

    def tareas_en_curso(self):
        with self._lock:
            return [g.tarea for g in self._activas.values()]

    def _comprobar_cuenta(self):
        """Un login de control, al arrancar y cada 6 horas.

        En un hilo aparte: el cliente espera hasta 25 s si el panel no
        contesta, y ese tiempo no puede salir del bucle que arranca y para
        grabaciones cada 5 s.
        """
        p = self.config.datos_panel()
        if not p["url"] or not p["usuario"] or not p["contrasena"]:
            return                          # sin cuenta no hay nada que comprobar
        self._ultima_cuenta_ts = time.time()

        def trabajo():
            try:
                info = XtreamClient(p["url"], p["usuario"], p["contrasena"],
                                    user_agent=p["user_agent"], output=p["formato"]).login()
                self.salud.exito("cuenta", (info or {}).get("user_info"))
            except Exception as e:
                self.salud.fallo("cuenta", e)

        threading.Thread(target=trabajo, daemon=True).start()

    def _margenes(self):
        """Cortesía antes y después de la hora, en segundos. Por defecto, 0."""
        def entero(clave):
            try:
                return max(0, int(self.config.get(clave, 0)))
            except (TypeError, ValueError):
                return 0
        return entero("margen_antes_s"), entero("margen_despues_s")

    def _margen(self, tarea, clave, valor_global):
        """El margen de la tarea, o el global si la tarea no puso ninguno.

        `None` en la tarea es «vale el de Opciones»; un cero es un cero pedido
        a propósito, y la diferencia se nota al grabar un partido que acaba en
        la prórroga.
        """
        valor = tarea.get(clave)
        if valor is None:
            return valor_global
        try:
            return max(0, int(valor))
        except (TypeError, ValueError):
            return valor_global

    def _ciclo(self):
        ahora = time.time()
        max_con = max(1, int(self.config.get("max_conexiones", 1)))
        margen_antes, margen_despues = self._margenes()

        if self.salud and ahora - self._ultima_cuenta_ts >= _INTERVALO_CUENTA_S:
            self._comprobar_cuenta()

        # Parar las que ya toca.
        for tid, grab in list(self._activas.items()):
            despues = self._margen(grab.tarea, "margen_despues_s", margen_despues)
            if (grab.tarea.get("fin_ts", 0) + despues <= ahora
                    or grab.tarea.get("estado") == "cancelada"
                    or grab.tarea.get("parada_ts")):
                self.log.info("planificador: parando tarea %s", tid)
                grab.parar()

        # Limpiar las que terminaron solas.
        terminadas = []
        with self._lock:
            for tid, grab in list(self._activas.items()):
                if grab.terminada():
                    terminadas.append(tid)
            for tid in terminadas:
                del self._activas[tid]

        # Cerrar las que se quedaron atrás. Una tarea cuya ventana entera pasó
        # sin que el programa estuviera en marcha —la máquina apagada, por ejemplo—
        # se quedaba «pendiente» para siempre, ocupando sitio en la lista de
        # programadas y sin decir que no se grabó.
        for t in self.tareas.activas():
            despues = self._margen(t, "margen_despues_s", margen_despues)
            if (t.get("estado") == "pendiente"
                    and t.get("fin_ts", 0) + despues <= ahora
                    and t.get("id") not in self._activas):
                self.log.warning("tarea %s: se pasó la hora sin grabarla", t["id"])
                cerrada = self.tareas.actualizar(
                    t["id"], estado="fallida",
                    error="pasó la hora sin que el grabador estuviera en marcha")
                # También se avisa de esta: es justo la que uno no ve venir.
                avisos.avisar(self.config, self.log, "grabacion_terminada",
                              cerrada or t)

        # Series de repetición: después de cerrar las atrasadas, porque una
        # tarea que quedó `pendiente` por el apagón tiene que pasar a `fallida`
        # antes de generar su siguiente. Y cada decisión protegida: un fallo
        # generando una serie no puede tumbar el ciclo.
        for t in self.tareas.listar():
            if (not t.get("repetir") or t.get("siguiente_id")
                    or t.get("estado") not in ("hecha", "parcial", "fallida")):
                continue
            try:
                nueva = self.tareas.siguiente_de_la_serie(t)
                if nueva:
                    self.tareas.actualizar(t["id"], siguiente_id=nueva["id"])
                    self.log.info("serie %s: generada la siguiente instancia %s",
                                  t["id"], nueva["id"])
            except Exception as e:
                self.log.warning("no se pudo generar la siguiente de %s: %s",
                                 t["id"], e)

        # Las que aún pueden grabarse: pendientes, sin arrancar y con la ventana
        # abierta. Cada una con su arranque real (inicio menos su margen previo).
        proximas = []
        for t in self.tareas.activas():
            antes = self._margen(t, "margen_antes_s", margen_antes)
            despues = self._margen(t, "margen_despues_s", margen_despues)
            if (t.get("estado") == "pendiente"
                    and t.get("fin_ts", 0) + despues > ahora
                    and t.get("id") not in self._activas):
                proximas.append((t, t.get("inicio_ts", 0) - antes))

        # Arrancar las que empiezan.
        if len(self._activas) < max_con:
            candidatas = [t for t, arranque in proximas if arranque <= ahora]
            candidatas.sort(key=lambda t: t.get("inicio_ts", 0))
            for t in candidatas:
                if len(self._activas) >= max_con:
                    break
                self._arrancar(t)

    def _arrancar(self, tarea):
        url = self._url_canal(tarea.get("canal_id"))
        if not url:
            self.tareas.actualizar(
                tarea["id"], estado="fallida",
                error="no hay cuenta del panel configurada")
            return

        # `empezo_ts` es la hora de verdad en que arrancó, no la programada:
        # si la máquina estuvo apagada, lo que se grabó empieza aquí, y el detalle
        # de la tarea saca de este campo las horas absolutas de los cortes.
        self.tareas.actualizar(tarea["id"], estado="grabando", intentos=0,
                               error=None, empezo_ts=time.time())
        tarea_actual = self.tareas.obtener(tarea["id"])
        fichero = tarea_actual.get("fichero") or str(
            (self.config.grabaciones_dir / f"{tarea_actual['id']}.part").resolve())

        def al_finalizar(t, _archivo):
            # Desde aquí no se puede parar ni cancelar. Lo que el usuario ya
            # hubiera decidido (cancelar) se lee del almacén, no de la copia.
            en_almacen = self.tareas.iniciar_cierre(t["id"]) or t
            if en_almacen.get("estado") == "cancelada":
                t = {**t, "estado": "cancelada"}
            t_actualizada, estado = posterior.finalizar(
                t, self.log, self.config.grabaciones_dir)
            guardada = self.tareas.actualizar(
                t_actualizada["id"],
                estado=estado,
                termino_ts=time.time(),
                fichero=t_actualizada.get("fichero"),
                ficheros=t_actualizada.get("ficheros", []),
                bytes=t_actualizada.get("bytes", 0),
                cortes=t_actualizada.get("cortes", []),
                intentos=t_actualizada.get("intentos", 0),
                primer_byte_ts=t_actualizada.get("primer_byte_ts"),
                intentos_arranque=t_actualizada.get("intentos_arranque", 0),
                error=t_actualizada.get("error"),
            )
            # El aviso de cierre lleva el estado final de verdad, no el que
            # traía la copia en memoria del grabador.
            avisos.avisar(self.config, self.log, "grabacion_terminada",
                          guardada or t_actualizada)
            with self._lock:
                self._activas.pop(t_actualizada["id"], None)

        grab = Grabacion(tarea_actual, url, fichero, self.config, self.log,
                         al_finalizar)
        with self._lock:
            self._activas[tarea_actual["id"]] = grab
        grab.start()
        self.log.info("tarea %s: grabación arrancada en %s", tarea_actual["id"], url)
        avisos.avisar(self.config, self.log, "grabacion_empezada", tarea_actual)

    def _url_canal(self, canal_id):
        p = self.config.datos_panel()
        if not p["url"] or not p["usuario"] or not p["contrasena"]:
            return None
        cliente = XtreamClient(p["url"], p["usuario"], p["contrasena"],
                               user_agent=p["user_agent"], output=p["formato"])
        return cliente.live_url(canal_id)

    def _recuperar(self):
        """Cierra o retoma las tareas que quedaron en grabando."""
        ahora = time.time()
        for t in self.tareas.tareas_a_recuperar():
            # Parada a mano o ya cerrando: la ventana cuenta como cerrada aunque
            # `fin_ts` quede por delante; retomar grabaría un «(2).part» que
            # nadie pidió. Y una cancelada solo necesita que se borren sus restos.
            if (t.get("fin_ts", 0) <= ahora or t.get("parada_ts")
                    or t.get("cerrando_ts") or t.get("estado") == "cancelada"):
                self.log.info("tarea %s: ventana ya cerrada, finalizando recuperación", t["id"])
                t_actualizada, estado = posterior.finalizar(
                    t, self.log, self.config.grabaciones_dir)
                self.tareas.actualizar(
                    t_actualizada["id"],
                    estado=estado,
                    termino_ts=ahora,
                    fichero=t_actualizada.get("fichero"),
                    ficheros=t_actualizada.get("ficheros", []),
                    bytes=t_actualizada.get("bytes", 0),
                    cortes=t_actualizada.get("cortes", []),
                    error=t_actualizada.get("error"),
                )
            else:
                self.log.info("tarea %s: retomando grabación (acabará parcial)", t["id"])
                campos = {"estado": "pendiente", "error": "retomada tras un cierre inesperado"}
                # Lo que ya se grabó se cierra y se queda como está. Seguir
                # añadiendo al mismo fichero rompería la línea de tiempo: el
                # tramo nuevo empezaría otra vez en cero y el reproductor lo
                # leería como fin de fichero (medido en el reproductor: un .ts
                # con dos tramos pegados se acaba en el empalme). Dentro de una
                # misma ejecución esto no pasa porque el desplazamiento lo lleva
                # el propio grabador, pero aquí el programa se murió y con él la
                # cuenta.
                anterior = t.get("fichero")
                if anterior and Path(anterior).exists() and Path(anterior).stat().st_size > 0:
                    ficheros = list(t.get("ficheros") or [])
                    if anterior not in ficheros:
                        ficheros.append(anterior)
                    campos["ficheros"] = ficheros
                    campos["fichero"] = str(Path(anterior).with_suffix("")) + " (2).part"
                    self.log.info("tarea %s: lo grabado sigue en %s; lo que queda va a %s",
                                  t["id"], anterior, campos["fichero"])
                self.tareas.actualizar(t["id"], **campos)

    def _parar_todas(self):
        with self._lock:
            for grab in self._activas.values():
                grab.parar()
        for grab in list(self._activas.values()):
            grab.join(timeout=10)
        self._activas.clear()
