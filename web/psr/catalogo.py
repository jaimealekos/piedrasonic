"""La lista de canales, con caché en disco.

Responsabilidad
    Pedir categorías y canales al panel, guardarlos en `datos/canales.json` con
    su fecha, y servirlos ya indexados: por id, por grupo y por nombre
    normalizado (sin tildes y en minúsculas) para el buscador.

Trampas
    * La lista tarda ~28 s y son ~1.700 canales. Se sirve SIEMPRE la caché si la
      hay, y el refresco va por detrás. Que la web no espere nunca al panel.
    * Los nombres vienen del servidor: son texto ajeno y se escapan al pintar.
    * El id del canal es lo único estable. Una tarea guarda el id y además el
      nombre, para poder decir de qué canal era aunque desaparezca de la lista.
"""

import json
import threading
import time
import unicodedata
from pathlib import Path

from psr.xtream import XtreamClient, XtreamError


# Cuantas veces se intenta traer la lista antes de rendirse, y cuanto se espera
# entre intentos.
_INTENTOS = 3
_ESPERA_REINTENTO = 60

# Plazo para toda la lista. Existe porque el panel no siempre falla de golpe:
# hay ratos en que se queda goteando y una descarga puede tirarse horas sin dar
# un error, dejando el hilo colgado. Medido en bueno: la lista entera tarda unos
# 40 s.
_PLAZO_LISTA_S = 180

# Cuánto vale la lista guardada antes de volver a pedirla al arrancar. Los
# canales no cambian de un día para otro, y cada petición de estas son 1.755
# canales y más de medio minuto de trabajo para el panel: pedirla en cada
# reinicio es maltratarlo, y estos paneles responden a eso poniéndose bordes.
_FRESCURA_S = 12 * 3600


def _sin_tildes(s):
    """Pasa a minúsculas, quita tildes y recorta."""
    s = str(s).lower().strip()
    return "".join(
        c for c in unicodedata.normalize("NFD", s)
        if unicodedata.category(c) != "Mn"
    )


class Catalogo:
    def __init__(self, config, log, salud=None):
        self.config = config
        self.log = log
        # `salud` anota en /estado lo que se sabe del panel: si la lista
        # llegó, cuándo, y por qué dejó de llegar. Es opcional para que las
        # pruebas puedan montar un catálogo sin más cacharros.
        self._salud = salud
        self._lock = threading.Lock()
        self._canales = []
        self._actualizado_ts = 0
        self._por_id = {}
        self._por_grupo = {}
        self._orden_grupos = []
        self._refrescando = False
        # Cómo va el refresco, para poder enseñarlo mientras pasa. La lista
        # llega a goteo y tarda más de 30 s: sin esto, lo único que se
        # podía decir al usuario era «recarga en un rato».
        self._refresco_empezado_ts = 0.0
        self._refresco_terminado_ts = 0.0
        self._refresco_traidos = 0
        self._refresco_error = ""
        # Para poder cortar la espera entre reintentos al apagar el programa.
        self._evento_parar = threading.Event()
        self._cargar()

    # ---- acceso --------------------------------------------------------
    def canales(self):
        with self._lock:
            return list(self._canales)

    def canal_por_id(self, canal_id):
        with self._lock:
            return self._por_id.get(int(canal_id))

    @staticmethod
    def nombre_normalizado(nombre):
        return _sin_tildes(nombre)

    def grupos(self):
        """Los grupos EN EL ORDEN DEL SERVIDOR, que no es el alfabético.

        El panel ordena sus categorías a propósito —lo suyo primero, los de
        relleno al final— y así es como el usuario las conoce de otros
        reproductores. Ordenarlas por nombre, como se hacía antes, dejaba
        «Adultos +18» de segundo y lo de siempre perdido en medio.
        """
        with self._lock:
            orden = list(self._orden_grupos)
            tiene = set(self._por_grupo.keys())
        vistos = set()
        salida = []
        for g in orden:                     # primero, el orden del panel
            if g in tiene and g not in vistos:
                salida.append(g)
                vistos.add(g)
        for g in self._por_grupo:           # y lo que aparezca y no viniera
            if g and g not in vistos:
                salida.append(g)
                vistos.add(g)
        return salida

    def parar(self):
        """Corta la espera entre reintentos: se llama al apagar."""
        self._evento_parar.set()

    # ---- persistencia --------------------------------------------------
    def _cargar(self):
        ruta = self.config.canales_path
        if not ruta.exists():
            return
        try:
            with ruta.open("r", encoding="utf-8") as f:
                datos = json.load(f)
            canales = datos.get("canales", [])
            self._actualizado_ts = datos.get("actualizado_ts", 0)
            self._indexar(canales, datos.get("grupos") or [])
            self.log.info("catálogo cargado: %d canales", len(canales))
        except (json.JSONDecodeError, OSError) as e:
            self.log.warning("no se pudo cargar canales.json: %s", e)

    def _guardar(self, canales, orden_grupos=None):
        ruta = self.config.canales_path
        tmp = ruta.with_suffix(".tmp")
        datos = {
            "actualizado_ts": time.time(),
            # El orden de los grupos se guarda: es el del panel, y perderlo al
            # reiniciar sería volver a ordenarlos por nombre.
            "grupos": list(orden_grupos if orden_grupos is not None else self._orden_grupos),
            "canales": canales,
        }
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
            f.write("\n")
        tmp.replace(ruta)
        self._actualizado_ts = datos["actualizado_ts"]

    def _indexar(self, canales, orden_grupos=None):
        por_id = {}
        por_grupo = {}
        for c in canales:
            cid = c.get("stream_id")
            if cid is not None:
                por_id[int(cid)] = c
            g = c.get("category_name", c.get("grupo", ""))
            por_grupo.setdefault(g, []).append(c)
        with self._lock:
            self._canales = canales
            self._por_id = por_id
            self._por_grupo = por_grupo
            if orden_grupos:
                self._orden_grupos = list(orden_grupos)
            elif not self._orden_grupos:
                self._orden_grupos = list(por_grupo.keys())

    # ---- refresco ------------------------------------------------------
    def fecha_lista(self):
        """Época de la lista guardada, o 0 si no hay ninguna."""
        return self._actualizado_ts or 0

    def refresco(self):
        """Cómo va la petición de la lista, para poder enseñarlo mientras pasa.

        La lista llega a goteo y tarda más de medio minuto, así que hay
        progreso de verdad que contar: cuántos canales llevan indexados y de
        cuántos grupos. `traidos` es el recuento de la vez anterior y sirve de
        referencia para la barra; la primera vez no hay ninguna y vale 0, que
        es lo honesto.

        `terminado_ts` no se borra al acabar: es lo que permite a la página
        darse cuenta de que el refresco que estaba mirando ya ha terminado.
        """
        with self._lock:
            return {
                "en_marcha": bool(self._refrescando),
                "canales": len(self._canales),
                "grupos": len(self._orden_grupos),
                "referencia": self._refresco_traidos,
                "empezado_ts": self._refresco_empezado_ts or None,
                "terminado_ts": self._refresco_terminado_ts or None,
                "error": self._refresco_error or None,
            }

    def antiguedad(self):
        """Segundos desde la última lista buena, o None si no hay ninguna."""
        if not self._actualizado_ts:
            return None
        return max(0, time.time() - self._actualizado_ts)

    def refrescar(self, cliente=None, forzar=False):
        """Pide la lista al panel y la guarda. Si falla, solo lo anota.

        Va **a goteo**, no de una pieza: el panel manda la lista con
        `Transfer-Encoding: chunked` y la va soltando según la genera, así que
        los canales se indexan según llegan y la web los enseña sin esperar al
        último. Medido contra un panel real: la lista
        entera tarda más de 30 segundos, y pidiéndola de golpe —como se hacía
        antes, con `catalog()`— el cliente se rendía por plazo cumplido y la
        lista se quedaba vacía sin más explicación que una línea en el log.
        """
        if self._refrescando:
            return
        vieja = self.antiguedad()
        if not forzar and vieja is not None and vieja < _FRESCURA_S:
            self.log.info("la lista guardada es de hace %d h; no se vuelve a pedir",
                          int(vieja // 3600))
            return
        self._refrescando = True
        with self._lock:
            self._refresco_empezado_ts = time.time()
            self._refresco_terminado_ts = 0.0
            # De cuántos venimos: es la única referencia para saber si el goteo
            # va por la mitad o casi acabando, porque el panel no dice cuántos
            # canales va a mandar. La primera vez no hay referencia y la barra
            # se queda sin saber cuánto falta, que es la verdad.
            self._refresco_traidos = len(self._canales)
            self._refresco_error = ""

        def trabajo():
            # Se reintenta: estos paneles fallan a ratos —el CDN se pone delante
            # y contesta una página HTML en vez de JSON— y con un solo intento
            # el programa se quedaba con la lista de la vez anterior hasta el
            # siguiente arranque.
            for intento in range(1, _INTENTOS + 1):
                if self._probar(cliente, intento):
                    break
            self._refrescando = False
            with self._lock:
                self._refresco_terminado_ts = time.time()

        threading.Thread(target=trabajo, daemon=True).start()

    def _probar(self, cliente, intento):
        """Un intento de traerse la lista. Devuelve si salió bien."""
        # La de antes, para poder volver a ella: el goteo va indexando lo que
        # llega, así que a mitad de descarga la lista en memoria está a medias.
        anteriores = self.canales()
        try:
            cli = cliente
            if cli is None:
                p = self.config.datos_panel()
                if not p["url"] or not p["usuario"] or not p["contrasena"]:
                    return True                  # sin cuenta no hay nada que pedir
                # Plazo largo: aquí no espera nadie, esto va por detrás.
                cli = XtreamClient(p["url"], p["usuario"], p["contrasena"],
                                   user_agent=p["user_agent"], output=p["formato"],
                                   timeout=60)
            cli.login()
            categorias = cli.live_categories()
            mapa_cat = {str(c.get("category_id")): c.get("category_name", "")
                        for c in categorias}
            # `live_categories` viene ya ordenado por el panel, y ese orden es el
            # que se enseña: es como el usuario conoce sus grupos.
            orden = [c.get("category_name", "") for c in categorias]

            reunidos = []

            def on_lote(lote):
                for c in lote:
                    self._adornar(c, mapa_cat)
                reunidos.extend(lote)
                self._indexar(list(reunidos), orden)

            limite = time.monotonic() + _PLAZO_LISTA_S

            def corta():
                return time.monotonic() > limite or self._evento_parar.is_set()

            try:
                canales = cli.live_streams_goteo(on_lote=on_lote, corta=corta)
            except XtreamError as e:
                if self._evento_parar.is_set():
                    return True                  # nos estamos apagando
                self._salud_fallo(e)
                # Se acabó el plazo con la lista a medias. Lo que llegó ya está
                # indexado y se puede usar, pero solo se guarda si es MÁS de lo
                # que había: una lista truncada que pise a una completa deja al
                # usuario sin canales que sí existen.
                if len(reunidos) > len(anteriores):
                    self._guardar(reunidos, orden)
                    self.log.warning("el panel iba tan lento que la lista llegó a medias: "
                                     "%d canales en %d s. Se guarda lo que hay.",
                                     len(reunidos), _PLAZO_LISTA_S)
                    return True
                self.log.warning("el panel iba tan lento que la lista llegó a medias "
                                 "(%d canales en %d s); se sigue con la de antes, "
                                 "que tiene %d", len(reunidos), _PLAZO_LISTA_S,
                                 len(anteriores))
                self._indexar(anteriores)      # deshacer el indexado a medias
                return False

            for c in canales:
                self._adornar(c, mapa_cat)
            self._indexar(canales, orden)
            self._guardar(canales, orden)
            self.log.info("catálogo refrescado: %d canales en %d grupos",
                          len(canales), len(mapa_cat))
            if self._salud:
                self._salud.exito("lista", {"canales": len(canales)})
            return True
        except Exception as e:
            # Si el goteo trajo algo antes de fallar, eso ya está indexado y se
            # puede usar; solo se queda sin guardar en disco.
            if intento < _INTENTOS:
                self.log.warning("fallo al refrescar el catálogo (intento %d): %s; "
                                 "se reintenta en %d s", intento, e, _ESPERA_REINTENTO)
                self._evento_parar.wait(_ESPERA_REINTENTO)
            else:
                self._salud_fallo(e)
                self.log.warning("fallo al refrescar el catálogo: %s. "
                                 "Se sigue con la lista guardada.", e)
            return False

    def _salud_fallo(self, error):
        # También se guarda aquí para poder decírselo a quien esté mirando la
        # página: si la lista no llega, el aviso de «pidiendo…» tiene que
        # convertirse en el motivo, no quedarse girando para siempre.
        with self._lock:
            self._refresco_error = str(error)[:200]
        if self._salud:
            self._salud.fallo("lista", error)

    @staticmethod
    def _adornar(canal, mapa_cat):
        """Añade al canal lo que la web necesita: grupo y nombres para buscar."""
        canal["category_name"] = mapa_cat.get(str(canal.get("category_id")), "")
        canal["grupo_normalizado"] = _sin_tildes(canal.get("category_name", ""))
        canal["nombre_normalizado"] = _sin_tildes(canal.get("name", ""))
