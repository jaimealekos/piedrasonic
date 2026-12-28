"""Dónde viven los datos y qué hay dentro de `config.json`.

Responsabilidad
    Resolver la carpeta de datos (`--datos`, o `./datos` junto al programa),
    cargar y guardar la configuración, y dar los valores por defecto. Guardado
    ATÓMICO siempre: fichero temporal al lado y `os.replace`, que un corte de luz
    a mitad de escritura no deje un JSON roto y al usuario sin cuenta.

Qué guarda `config.json`
    admin       usuario, sal, iteraciones y hash PBKDF2 (ver `seguridad`)
    panel       url del servidor Xtream, usuario, contraseña EN CLARO,
                user_agent y formato de salida preferido ('m3u8')
    carpeta_grabaciones     por defecto, la del programa
    max_conexiones          1
    margen_antes_s / margen_despues_s   0
    epg_horas               6
    puerto                  8901
    cookie_dias             365
    cookie_segura           false
    webhook_url             "" (avisos por HTTP al empezar y terminar)

Trampas
    * El fichero se crea con permisos 0600 y se recomprueba en cada guardado. La
      contraseña del panel está ahí en claro y no hay alternativa: hace falta el
      original para reconstruir la URL en cada reconexión.
    * Un `config.json` con BOM tumbaba al reproductor. Se lee con
      `encoding='utf-8-sig'`.
    * Las claves desconocidas de `config.json` se ignoran, para que una
      configuración antigua no impida arrancar.
    * Si la carpeta de datos no se puede escribir, se falla A LA VISTA al
      arrancar, no en silencio a la primera grabación. Se comprueba escribiendo:
      `os.access` miente.

No le toca
    Validar la cuenta contra el panel (eso es de `xtream`) ni pintar nada.
"""

import json
import os
import stat
import threading
from pathlib import Path


# Valores que se usan cuando el fichero no existe o falta alguna clave.
DEFECTOS = {
    "admin": None,                 # dict con usuario, sal, iteraciones, hash
    "panel": {
        "url": "",
        "usuario": "",
        "contrasena": "",
        "user_agent": "VLC/3.0.20 LibVLC/3.0.20",
        "formato": "m3u8",
    },
    "carpeta_grabaciones": None,   # None = junto al programa
    "max_conexiones": 1,
    "margen_antes_s": 0,
    "margen_despues_s": 0,
    "epg_horas": 6,
    "puerto": 8901,
    "cookie_dias": 365,
    "cookie_segura": False,
    "webhook_url": "",             # avisos al empezar y terminar; vacío = apagado
}


class Config:
    """Carga y guarda `config.json` de forma atómica."""

    def __init__(self, ruta_datos):
        self._lock = threading.Lock()
        self.datos = Path(ruta_datos)
        self.datos.mkdir(parents=True, exist_ok=True)

        # Si no se puede escribir, fallamos a la vista y ahora.
        self._comprobar_escritura(self.datos)

        self.config_path = self.datos / "config.json"
        self.tareas_path = self.datos / "tareas.json"
        self.sesiones_path = self.datos / "sesiones.json"
        self.canales_path = self.datos / "canales.json"
        self.epg_path = self.datos / "epg.db"
        self.registro_path = self.datos / "registro.log"
        self.salud_path = self.datos / "salud.json"
        self.favoritos_path = self.datos / "favoritos.json"
        self.logos_dir = self.datos / "logos"
        self.player_dir = self.datos / "player"  # caché de vídeos preparados para el reproductor

        self._cfg = None
        self.cargar()

        self.grabaciones_dir = self.datos
        self.aplicar_carpeta_grabaciones()

    def aplicar_carpeta_grabaciones(self):
        """Recalcula dónde caen las grabaciones.

        Se llama al arrancar y cada vez que se guardan las opciones: si la
        carpeta nueva solo valiese tras reiniciar, el usuario la cambiaría y
        seguiría grabando en la vieja sin que nada se lo dijera. Si la carpeta
        configurada no sirve, se sigue con la de datos y se deja anotado.
        """
        self.aviso_grabaciones = None
        cg = self.get("carpeta_grabaciones")
        if not cg:
            self.grabaciones_dir = self.datos
            return self.grabaciones_dir
        destino = Path(cg)
        try:
            destino.mkdir(parents=True, exist_ok=True)
            self._comprobar_escritura(destino)
        except OSError as e:
            # No se aborta el arranque: en un NAS la carpeta puede ser un
            # recurso compartido que hoy no está montado, y más vale grabar en
            # la carpeta de datos que no grabar. Pero se deja dicho.
            self.aviso_grabaciones = (
                f"no se puede escribir en la carpeta de grabaciones ({cg}): {e}. "
                f"Se graba en {self.datos}")
            self.grabaciones_dir = self.datos
            return self.grabaciones_dir
        self.grabaciones_dir = destino
        return self.grabaciones_dir

    @staticmethod
    def _comprobar_escritura(carpeta):
        """Comprueba que se puede escribir creando y borrando un fichero temporal."""
        prueba = Path(carpeta) / ".escritura.tmp"
        try:
            prueba.write_bytes(b"")
            prueba.unlink()
        except OSError as e:
            raise OSError(f"no se puede escribir en {carpeta}: {e}") from e

    def cargar(self):
        """Lee config.json, mezcla con defectos y normaliza rutas."""
        cfg = dict(DEFECTOS)
        if self.config_path.exists():
            try:
                raw = self.config_path.read_text(encoding="utf-8-sig")
                if raw.strip():
                    leidos = json.loads(raw)
                    if not isinstance(leidos, dict):
                        raise ValueError("se esperaba un objeto")
                    if not isinstance(leidos.get("panel") or {}, dict):
                        raise ValueError("«panel» tiene que ser un objeto")
                    for clave in DEFECTOS:
                        if clave in leidos:
                            cfg[clave] = leidos[clave]
            except (json.JSONDecodeError, OSError, ValueError) as e:
                raise ValueError(f"config.json está roto: {e}") from e

        # Asegurar subdiccionarios completos.
        if cfg.get("panel"):
            panel_defecto = dict(DEFECTOS["panel"])
            panel_defecto.update(cfg["panel"])
            cfg["panel"] = panel_defecto
        else:
            cfg["panel"] = dict(DEFECTOS["panel"])

        self._cfg = cfg
        return cfg

    def guardar(self):
        """Escribe el fichero de forma atómica y con permisos restrictivos."""
        with self._lock:
            tmp = self.config_path.with_suffix(".tmp")
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            texto = json.dumps(self._cfg, ensure_ascii=False, indent=2, sort_keys=True)
            tmp.write_text(texto + "\n", encoding="utf-8")
            try:
                os.chmod(tmp, stat.S_IRUSR | stat.S_IWUSR)  # 0600
            except OSError:
                pass
            os.replace(tmp, self.config_path)
            try:
                os.chmod(self.config_path, stat.S_IRUSR | stat.S_IWUSR)
            except OSError:
                pass

    def get(self, clave, default=None):
        return self._cfg.get(clave, default)

    def set(self, clave, valor):
        self._cfg[clave] = valor

    def tiene_cuenta_admin(self):
        admin = self._cfg.get("admin")
        return bool(admin and admin.get("usuario") and admin.get("hash"))

    def datos_panel(self):
        """Devuelve los datos para construir un XtreamClient."""
        p = self._cfg.get("panel", {})
        return {
            "url": p.get("url", "").rstrip("/"),
            "usuario": p.get("usuario", ""),
            "contrasena": p.get("contrasena", ""),
            "user_agent": p.get("user_agent") or DEFECTOS["panel"]["user_agent"],
            "formato": p.get("formato") or DEFECTOS["panel"]["formato"],
        }

    def __getitem__(self, clave):
        return self._cfg[clave]
