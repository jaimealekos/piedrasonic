"""Los canales marcados con estrella.

Responsabilidad
    Guardar en `datos/favoritos.json` la lista de `stream_id` que el usuario
    marcó, y responder tres preguntas: cuáles son, si uno lo está, y alternar
    la marca. Los favoritos salen los primeros en la lista de canales y en la
    API, en el orden que les daba el panel.

Trampas
    * Solo se guardan ids: los nombres cambian con cada refresco de la lista y
      un id viejo simplemente no aparece, que es lo que debe pasar si el canal
      deja de existir.
    * Lock y escritura atómica, como en `tareas.py`: esto lo escribe un botón
      de la web mientras otro hilo lo lee.
"""

import json
import threading
import time
from pathlib import Path


class Favoritos:
    def __init__(self, ruta):
        self.ruta = Path(ruta)
        self._lock = threading.Lock()
        self._ids = []
        self._cargar()

    def _cargar(self):
        if not self.ruta.exists():
            return
        try:
            with self.ruta.open("r", encoding="utf-8") as f:
                datos = json.load(f)
            ids = datos.get("canales", []) if isinstance(datos, dict) else []
            self._ids = [int(c) for c in ids]
        except (json.JSONDecodeError, OSError, TypeError, ValueError):
            self._ids = []

    def _guardar(self):
        tmp = self.ruta.with_suffix(".tmp")
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8") as f:
            json.dump({"canales": self._ids}, f, ensure_ascii=False, indent=2)
            f.write("\n")
        # Reintento corto, como en `tareas.py`: en Windows un antivirus que
        # esté escaneando el fichero recién escrito hace fallar el renombrado
        # un instante, y sería un robo perder la estrella por eso.
        for intento in range(4):
            try:
                tmp.replace(self.ruta)
                return
            except OSError:
                if intento == 3:
                    raise
                time.sleep(0.15 * (intento + 1))

    def ids(self):
        """Los canales favoritos, en el orden en que se marcaron."""
        with self._lock:
            return list(self._ids)

    def es(self, canal_id):
        with self._lock:
            return int(canal_id) in self._ids

    def alternar(self, canal_id):
        """Pone o quita la marca. Devuelve el estado nuevo (True = favorito)."""
        canal_id = int(canal_id)
        with self._lock:
            if canal_id in self._ids:
                self._ids.remove(canal_id)
                nuevo = False
            else:
                self._ids.append(canal_id)
                nuevo = True
            self._guardar()
        return nuevo
