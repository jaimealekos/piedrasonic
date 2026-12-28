"""La salud del panel: quién contesta, cuándo y con qué cuenta.

Responsabilidad
    Guardar en `datos/salud.json` lo último que se supo del panel —cuándo se
    trajo la lista, cuándo el EPG, el último fallo con su hora y el estado de la
    cuenta— y dar el bloque `panel` de `/estado`, que es la fuente única para
    «qué está pasando».

Quién lo alimenta
    `catalogo.refrescar` (éxito/fallo de la lista), `epg.refrescar_xmltv` y
    `epg.asegurar` (éxito/fallo del EPG), y el planificador con un login al
    arrancar y cada 6 horas para tener la cuenta fresca (cuesta 0,2 s, medido).

Trampas
    * `bloqueo_judicial` se reconoce por la palabra «judicial» en el último
      fallo: es el texto que suelta `xtream.py` cuando contesta el operador, no
      el panel. Solo vale 30 minutos: el bloqueo dura lo que dura el partido y
      un aviso viejo asustaría sin motivo.
    * `exp_date` llega como cadena de época, y algunos paneles la mandan vacía
      o nula: `caduca_ts` es entonces `null`, no cero (cero sería 1970, y
      «caducó en 1970» no es verdad).
    * Escritura atómica con lock, como en `tareas.py`: esto lo escribe un hilo
      mientras la web lee.
"""

import json
import threading
import time
from pathlib import Path


_BLOQUEO_JUDICIAL_MIN_S = 30 * 60


def cuenta_desde_user_info(user_info):
    """El bloque `cuenta` de /estado, de la respuesta de `XtreamClient.login()`."""
    ui = user_info or {}

    def entero(clave):
        try:
            return int(ui.get(clave))
        except (TypeError, ValueError):
            return None

    return {
        "caduca_ts": entero("exp_date"),
        "max_conexiones": entero("max_connections"),
        "activas": entero("active_cons"),
        "estado": str(ui.get("status") or ""),
        "comprobada_ts": time.time(),
    }


DEFECTOS = {
    "ultimo_exito_ts": 0,
    "ultimo_error": None,
    "ultimo_error_ts": None,
    "ultimo_error_que": None,
    "lista_ts": 0,
    "epg_ts": 0,
    "cuenta": None,
}


class Salud:
    def __init__(self, ruta, log):
        self.ruta = Path(ruta)
        self.log = log
        self._lock = threading.Lock()
        self._datos = dict(DEFECTOS)
        self._cargar()

    def _cargar(self):
        if not self.ruta.exists():
            return
        try:
            with self.ruta.open("r", encoding="utf-8") as f:
                datos = json.load(f)
            if isinstance(datos, dict):
                self._datos.update(datos)
        except (json.JSONDecodeError, OSError) as e:
            self.log.warning("no se pudo cargar salud.json: %s", e)

    def _guardar(self):
        tmp = self.ruta.with_suffix(".tmp")
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(self._datos, f, ensure_ascii=False, indent=2)
            f.write("\n")
        # Como en `tareas.py`: en Windows el antivirus sostiene un instante el
        # fichero recién escrito y el renombrado da «acceso denegado».
        for intento in range(4):
            try:
                tmp.replace(self.ruta)
                return
            except OSError:
                if intento == 3:
                    raise
                time.sleep(0.15 * (intento + 1))

    # ---- qué pasó ------------------------------------------------------
    def exito(self, que, info=None):
        """Anota que algo salió bien. `que` es 'lista', 'epg' o 'cuenta'.

        Nunca lanza: esto lo llaman el grabador de la lista y el EPG desde
        dentro de sus propios `except`, y anotar buena salud no puede tumbar a
        quien solo quería contar lo que pasó.
        """
        ahora = time.time()
        try:
            with self._lock:
                self._datos["ultimo_exito_ts"] = ahora
                if que == "lista":
                    self._datos["lista_ts"] = ahora
                elif que == "epg":
                    self._datos["epg_ts"] = ahora
                elif que == "cuenta":
                    self._datos["cuenta"] = cuenta_desde_user_info(info)
                self._guardar()
        except OSError as e:
            self.log.warning("no se pudo anotar el éxito en salud.json: %s", e)

    def fallo(self, que, excepcion):
        """Anota un fallo con su texto y su hora: /estado lo enseña tal cual."""
        try:
            with self._lock:
                self._datos["ultimo_error"] = str(excepcion)
                self._datos["ultimo_error_ts"] = time.time()
                self._datos["ultimo_error_que"] = que
                self._guardar()
        except OSError as e:
            self.log.warning("no se pudo anotar el fallo en salud.json: %s", e)

    # ---- para /estado ---------------------------------------------------
    def resumen(self):
        """El bloque `panel` de /estado. Los recuentos vivos (canales,
        programas) los añade la ruta desde el catálogo y el EPG."""
        with self._lock:
            d = dict(self._datos)
        error = d.get("ultimo_error") or ""
        error_ts = d.get("ultimo_error_ts") or 0
        bloqueo = ("judicial" in error
                   and (time.time() - error_ts) < _BLOQUEO_JUDICIAL_MIN_S)
        return {
            "lista_ts": d.get("lista_ts", 0),
            "lista_canales": None,
            "epg_ts": d.get("epg_ts", 0),
            "epg_programas": None,
            "ultimo_exito_ts": d.get("ultimo_exito_ts", 0),
            "ultimo_error": d.get("ultimo_error"),
            "ultimo_error_ts": d.get("ultimo_error_ts"),
            "bloqueo_judicial": bloqueo,
            "cuenta": d.get("cuenta"),
        }
