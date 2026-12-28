"""Tokens efímeros para abrir un canal en directo en un reproductor externo.

Mantiene en memoria (bajo cerrojo) los tokens emitidos con su canal, nombre y
caducidad, sin red, sin disco y sin exponer las credenciales del panel.
"""

import secrets
import threading
import time

VIDA_TOKEN_S = 12 * 3600


class ServicioDirecto:
    def __init__(self, reloj=time.time, vida_s=VIDA_TOKEN_S):
        self._reloj = reloj
        self._vida_s = int(vida_s)
        self._lock = threading.Lock()
        self._tokens = {}

    def token(self, canal_id, nombre=""):
        """Emitir un token nuevo para un canal, purgando antes los caducados."""
        with self._lock:
            ahora = self._reloj()
            caducados = [t for t, datos in self._tokens.items()
                         if datos["expira_ts"] <= ahora]
            for t in caducados:
                del self._tokens[t]
            canal_id = int(canal_id)
            nombre = str(nombre or "")
            while True:
                nuevo = secrets.token_urlsafe(18)
                if nuevo not in self._tokens:
                    break
            self._tokens[nuevo] = {
                "canal_id": canal_id,
                "nombre": nombre,
                "expira_ts": int(ahora) + self._vida_s,
            }
            return nuevo

    def resolver(self, token):
        """Datos del token si sigue vigente; si no existe o caducó, None."""
        if not token:
            return None
        with self._lock:
            try:
                datos = self._tokens.get(token)
            except TypeError:
                return None
            if datos is None:
                return None
            if datos["expira_ts"] <= self._reloj():
                del self._tokens[token]
                return None
            return dict(datos)
