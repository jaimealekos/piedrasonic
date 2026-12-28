"""Los logos de canal, por proxy y con caché en disco.

Responsabilidad
    El navegador no debe hablar con el CDN del panel: el logo lo sirve este
    programa, cacheado en `datos/logos/`. La ruta `/logo/<canal_id>` pregunta
    aquí y obtiene (bytes, tipo de contenido) o nada.

Trampas
    * **Caché negativa.** Si un logo falló, no se reintenta en 24 h. Un panel
      con los logos rotos y sin este freno recibe 1.755 peticiones cada vez que
      alguien abre la lista de canales.
    * **Solo http/https.** El `stream_icon` es texto del panel, y `urllib` sabe
      abrir también `file://`: sin esta comprobación una lista maliciosa
      dejaría leer ficheros del servidor por una imagen.
    * **Tope de 512 kB y Content-Type `image/` por delante.** Un logo que no
      es un logo (o que es un fichero de gigabytes) no entra en el disco.
    * Un `Semaphore(4)`: nunca más de cuatro bajadas a la vez contra el CDN,
      que estos paneles responden mal cuando se les aprieta.
    * Nada guardado en memoria entre peticiones: se mira el disco cada vez. Es
      barato, no hay cache que invalidar y sobrevive al reinicio del contenedor.
"""

import json
import threading
import time
import urllib.request
from pathlib import Path


_VIGENCIA_OK_S = 7 * 24 * 3600       # un logo bajado bien vale una semana
_VIGENCIA_FALLO_S = 24 * 3600        # y uno roto no se vuelve a intentar en un día
_TOPE_BYTES = 512 * 1024
_PLAZO_S = 5


class Logos:
    def __init__(self, carpeta, config, log):
        self.carpeta = Path(carpeta)
        self.config = config
        self.log = log
        self._sem = threading.Semaphore(4)
        try:
            self.carpeta.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self.log.warning("no se pudo crear la carpeta de logos: %s", e)

    # ---- caché ----------------------------------------------------------
    def _ruta_img(self, canal_id):
        return self.carpeta / ("%d.img" % canal_id)

    def _ruta_meta(self, canal_id):
        return self.carpeta / ("%d.json" % canal_id)

    def _leer_meta(self, canal_id):
        try:
            with self._ruta_meta(canal_id).open("r", encoding="utf-8") as f:
                datos = json.load(f)
            return datos if isinstance(datos, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def _escribir_meta(self, canal_id, meta):
        """Escritura atómica, como en todos los ficheros de datos."""
        ruta = self._ruta_meta(canal_id)
        tmp = ruta.with_suffix(".tmp")
        try:
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(meta, f, ensure_ascii=False)
                f.write("\n")
            tmp.replace(ruta)
        except OSError as e:
            self.log.warning("no se pudo escribir la caché de logos: %s", e)

    # ---- lo que pide la ruta ---------------------------------------------
    def obtener(self, canal):
        """(bytes, content-type) del logo de este canal, o None si no hay."""
        cid = int(canal.get("stream_id") or 0)
        url = (canal.get("stream_icon") or "").strip()
        if not cid or not url:
            return None
        if not url.lower().startswith(("http://", "https://")):
            self.log.info("logo %s: URL descartada por no ser http: %s", cid, url[:80])
            return None

        ahora = time.time()
        meta = self._leer_meta(cid)
        img = self._ruta_img(cid)
        if meta and img.exists():
            bajado = meta.get("bajado_ts", 0)
            if bajado and ahora - bajado < _VIGENCIA_OK_S:
                try:
                    return img.read_bytes(), (meta.get("tipo") or "application/octet-stream")
                except OSError:
                    pass                 # se fue el fichero: se vuelve a bajar
        if meta and (ahora - meta.get("fallo_ts", 0)) < _VIGENCIA_FALLO_S:
            return None                  # caché negativa: todavía no insistes

        with self._sem:
            return self._bajar(cid, url)

    def _bajar(self, canal_id, url):
        try:
            ua = self.config.datos_panel().get("user_agent") or "piedrasonic-web"
            req = urllib.request.Request(url, headers={"User-Agent": ua})
            with urllib.request.urlopen(req, timeout=_PLAZO_S) as r:
                tipo = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if not tipo.startswith("image/"):
                    raise ValueError("no es una imagen (%s)" % (tipo or "sin tipo"))
                # Uno de más sobre el tope: si pasa, no es un logo y fuera.
                datos = r.read(_TOPE_BYTES + 1)
            if len(datos) > _TOPE_BYTES:
                raise ValueError("pasa de %d kB" % (_TOPE_BYTES // 1024))
            img = self._ruta_img(canal_id)
            tmp = img.with_suffix(".tmp")
            tmp.write_bytes(datos)
            tmp.replace(img)
            self._escribir_meta(canal_id, {"tipo": tipo, "bajado_ts": time.time(),
                                           "fallo_ts": 0})
            return datos, tipo
        except Exception as e:
            self.log.info("logo %s: no se pudo bajar: %s", canal_id, e)
            self._escribir_meta(canal_id, {"tipo": None, "bajado_ts": 0,
                                           "fallo_ts": time.time()})
            return None
