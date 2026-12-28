"""Entrar en el programa: contraseña, sesiones y CSRF.

Responsabilidad
    * Hash de la contraseña de administración:
      `hashlib.pbkdf2_hmac('sha256', clave, sal, 200_000)`, sal de 16 bytes.
      PBKDF2 y no scrypt porque está en cualquier Python compilado.
      Comparación con `hmac.compare_digest`.
    * Sesiones: testigo `secrets.token_urlsafe(32)` guardado en
      `datos/sesiones.json` con su caducidad. La cookie lleva solo el testigo:
      HttpOnly, SameSite=Lax, Path=/, Max-Age de `cookie_dias`, y Secure solo si
      `cookie_segura` (o sea, si hay TLS delante).
    * Un testigo CSRF por sesión, que va en todos los formularios y se compara
      con `hmac.compare_digest`.
    * Freno a la fuerza bruta: retardo creciente por IP y bloqueo temporal tras
      varios fallos seguidos.

Trampas
    * Mientras no exista cuenta de administración, TODO redirige a
      `/crear-cuenta`. Es el único momento en que se puede crear, y hay que
      cerrarlo en cuanto exista una: si no, cualquiera de la red se hace admin.
    * Las sesiones caducadas se limpian al arrancar y de vez en cuando; el
      fichero no puede crecer sin fin.
    * Cambiar la contraseña cierra todas las sesiones, también la del que la
      cambia: tiene que volver a entrar con la nueva.
"""

import hashlib
import hmac
import json
import secrets
import threading
import time
from pathlib import Path


ITERACIONES = 200_000
SAL_BYTES = 16
TOKEN_BYTES = 32


def hashear_contrasena(clave):
    """Devuelve un dict listo para guardar en config.json."""
    sal = secrets.token_bytes(SAL_BYTES)
    hs = hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), sal, ITERACIONES)
    return {
        "sal": sal.hex(),
        "iteraciones": ITERACIONES,
        "hash": hs.hex(),
    }


def verificar_contrasena(clave, admin_cfg):
    """Comprueba una contraseña contra el hash almacenado."""
    if not admin_cfg:
        return False
    try:
        sal = bytes.fromhex(admin_cfg.get("sal", ""))
        iteraciones = int(admin_cfg.get("iteraciones", ITERACIONES))
        hash_almacenado = admin_cfg.get("hash", "")
    except (ValueError, TypeError):
        return False
    if not sal or not hash_almacenado:
        return False
    hs = hashlib.pbkdf2_hmac("sha256", clave.encode("utf-8"), sal, iteraciones)
    return hmac.compare_digest(hs.hex(), hash_almacenado)


class Sesiones:
    """Cookies de sesión guardadas en disco."""

    def __init__(self, ruta, duracion_dias=365):
        self.ruta = Path(ruta)
        self.duracion_s = max(1, duracion_dias) * 24 * 3600
        self._lock = threading.Lock()
        self._sesiones = {}
        self.cargar()
        self.limpiar()

    def cargar(self):
        if not self.ruta.exists():
            self._sesiones = {}
            return
        try:
            with self.ruta.open("r", encoding="utf-8") as f:
                self._sesiones = json.load(f)
        except (json.JSONDecodeError, OSError):
            self._sesiones = {}

    def guardar(self):
        tmp = self.ruta.with_suffix(".tmp")
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(self._sesiones, f, ensure_ascii=False, indent=2)
            f.write("\n")
        tmp.replace(self.ruta)

    def crear(self, usuario):
        """Crea una sesión y devuelve su testigo."""
        token = secrets.token_urlsafe(TOKEN_BYTES)
        csrf = secrets.token_urlsafe(TOKEN_BYTES)
        ahora = time.time()
        with self._lock:
            self._sesiones[token] = {
                "usuario": usuario,
                "creada": ahora,
                "caduca": ahora + self.duracion_s,
                "csrf": csrf,
            }
            self.guardar()
        return token

    def obtener(self, token):
        """Devuelve la sesión o None si no existe o caducó."""
        if not token:
            return None
        with self._lock:
            s = self._sesiones.get(token)
            if not s:
                return None
            if time.time() > s.get("caduca", 0):
                self._sesiones.pop(token, None)
                return None
            return dict(s)

    def renovar(self, token):
        """Renueva la caducidad de una sesión viva."""
        with self._lock:
            s = self._sesiones.get(token)
            if s and time.time() <= s.get("caduca", 0):
                s["caduca"] = time.time() + self.duracion_s
                self.guardar()

    def eliminar(self, token):
        with self._lock:
            if token in self._sesiones:
                del self._sesiones[token]
                self.guardar()

    def limpiar(self):
        """Borra sesiones caducadas."""
        ahora = time.time()
        with self._lock:
            antes = len(self._sesiones)
            self._sesiones = {
                t: s for t, s in self._sesiones.items()
                if s.get("caduca", 0) > ahora
            }
            if len(self._sesiones) != antes:
                self.guardar()

    def csrf(self, token):
        """Devuelve el testigo CSRF de una sesión."""
        s = self.obtener(token)
        return s.get("csrf") if s else None

    def invalidar_todas(self):
        """Al cambiar la contraseña, cierra todas las sesiones."""
        with self._lock:
            self._sesiones = {}
            self.guardar()


class FuerzaBruta:
    """Retrasos crecientes tras intentos fallidos de login."""

    def __init__(self, max_fallos=5, ventana_s=300):
        self.max_fallos = max_fallos
        self.ventana_s = ventana_s
        self._lock = threading.Lock()
        self._intentos = {}  # ip -> [timestamps]

    def _limpiar_ip(self, ip, ahora):
        limite = ahora - self.ventana_s
        self._intentos[ip] = [t for t in self._intentos.get(ip, []) if t > limite]

    def estado(self, ip):
        """Devuelve (permitido, segundos_de_espera). No bloquea."""
        ahora = time.time()
        with self._lock:
            self._limpiar_ip(ip, ahora)
            fallos = len(self._intentos.get(ip, []))
        if fallos >= self.max_fallos:
            espera = min(2 ** (fallos - self.max_fallos), 300)
            return False, espera
        return True, 0

    def fallo(self, ip):
        ahora = time.time()
        with self._lock:
            self._limpiar_ip(ip, ahora)
            self._intentos.setdefault(ip, []).append(ahora)

    def exito(self, ip):
        with self._lock:
            self._intentos.pop(ip, None)


def csrf_token(sesiones, token_sesion):
    """Devuelve el testigo CSRF de la sesión activa."""
    return sesiones.csrf(token_sesion)


def verificar_csrf(sesiones, token_sesion, token_csrf):
    """Comprueba que el token CSRF pertenece a la sesión."""
    esperado = sesiones.csrf(token_sesion)
    if not esperado or not token_csrf:
        return False
    return hmac.compare_digest(esperado, token_csrf)

