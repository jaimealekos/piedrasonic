"""La caché de catch-up en la aplicación y el ajuste de minutos de buffer.

    python pruebas\\catchup_cache.py

Sin red: se sustituye el gestor de caché de verdad por un doble y se para el
reproductor. Se comprueba que reproducir un catch-up (botones y clic en el
cuadrante) arranca la caché con el inicio y el buffer correctos, que el
latido espera al primer trozo, avisa del progreso, reproduce el fichero local
al estar listo, cae al directo si la caché falla, se cancela al cambiar de
canal, y que el ajuste de minutos de buffer se guarda saneado.
"""
import json
import os
import shutil
import sys
import tempfile
import time
from datetime import datetime as _dt, timedelta as _td

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

MAL = []


def comprueba(que, cond):
    print("   %-58s %s" % (que, "bien" if cond else "MAL"))
    if not cond:
        MAL.append(que)


def corre(a, seg):
    fin = time.time() + seg
    while time.time() < fin:
        a.update()
        time.sleep(0.05)


def main():
    import settings
    tmp = tempfile.mkdtemp(prefix="piedrasonic-cache-pruebas-")
    settings.CONFIG_PATH = os.path.join(tmp, "config.json")
    settings.save_config({
        "server": "http://127.0.0.1:9", "username": "u", "password": "p",
        "load_on_start": False, "muted": True,
        "catchup_buffer_min": 3})
    import iptv_player as app
    app.CACHE_PATH = os.path.join(tmp, "cache.json")
    app.APP_DIR = tmp

    otro = os.path.join(tmp, "sin_clave.json")
    json.dump({"server": "x", "username": "u", "password": "p"},
              open(otro, "w", encoding="utf-8"))
    settings.CONFIG_PATH = otro
    comprueba("sin clave en config.json, el buffer por defecto es 5 min",
              settings.load_config().get("catchup_buffer_min") == 5)
    settings.CONFIG_PATH = os.path.join(tmp, "config.json")

    FIJOS = _dt(2026, 12, 17, 10, 0, 30)

    class _FijoDatetime(_dt):
        @classmethod
        def now(cls, tz=None):
            return FIJOS

    class FakeCache:
        instancias = []

        def __init__(self, url_de, inicio, fin, buffer_min, **kw):
            self.url_de = url_de
            self.inicio = inicio
            self.fin = fin
            self.buffer_min = buffer_min
            self.kw = kw
            self._ruta = os.path.join(tmp, "cache_%d.ts"
                                      % len(FakeCache.instancias))
            with open(self._ruta, "wb") as f:
                f.write(b"TS")
            self._listo = False
            self._error = None
            self._prog = 0.0
            self._terminado = False
            self.avances = []
            self.cancelado = False
            FakeCache.instancias.append(self)

        def arranca(self):
            return self._ruta

        def ruta(self):
            return self._ruta

        def estado(self):
            return {"listo": self._listo, "terminado": self._terminado,
                    "error": self._error, "descargado": 0.0, "total": 60.0,
                    "pos": 0.0, "buffer_ahead": 0.0, "trozo": 0,
                    "trozos": 1, "progreso": self._prog,
                    "ruta": self._ruta}

        def avance(self, segundos):
            self.avances.append(segundos)

        def cancela(self):
            self.cancelado = True

    orig_cache = app.cache_catchup.CacheCatchup
    app.cache_catchup.CacheCatchup = FakeCache
    a = app.LiveApp()
    a.geometry("900x600+-4000+-4000")
    a.update()
    a.current_stream = {"stream_id": 101, "name": "Canal",
                        "tv_archive": "1", "tv_archive_duration": "5"}
    a.client.info = {"server_info": {
        "time_now": "2026-12-17 08:00:22",
        "timestamp_now": _dt(2026, 12, 17, 9, 0, 22).timestamp()}}
    app.datetime = _FijoDatetime

    stops, ocultas, avisos, plays = [], [], [], []
    a.player.stop = lambda: stops.append(1)
    a.player.oculta_placeholder = lambda: ocultas.append(1)
    a.player.aviso = lambda texto, ms=0: avisos.append((texto, ms))
    a.player.play = lambda url, title="", live=True: plays.append(
        (url, title, live))

    print("\n=== el ajuste de buffer en Ajustes")
    a.open_settings()
    a.update()
    comprueba("el campo de buffer existe y trae el valor guardado",
              hasattr(a, "op_buffer") and a.op_buffer.get() == "3")
    for texto, esperado in (("7", 7), ("99", 30), ("0", 1), ("abc", 5),
                            ("3", 3)):
        a.op_buffer.delete(0, "end")
        a.op_buffer.insert(0, texto)
        a._opciones_buffer()
        guardado = json.load(open(settings.CONFIG_PATH,
                                  encoding="utf-8")).get("catchup_buffer_min")
        comprueba("buffer %r -> %d (campo y config)" % (texto, esperado),
                  a._buffer_catchup() == esperado and guardado == esperado
                  and a.op_buffer.get() == str(esperado))

    print("\n=== play_catchup con caché")
    FakeCache.instancias.clear()
    avisos.clear()
    plays.clear()
    stops.clear()
    ocultas.clear()
    a.play_catchup(30)
    comprueba("se crea una caché con inicio 09:30, fin ahora y buffer 3",
              len(FakeCache.instancias) == 1
              and FakeCache.instancias[0].inicio == _dt(2026, 12, 17, 9, 30)
              and FakeCache.instancias[0].fin == FIJOS
              and FakeCache.instancias[0].buffer_min == 3)
    fc = FakeCache.instancias[0]
    comprueba("se para el vídeo, se oculta el placeholder y se avisa",
              bool(stops) and bool(ocultas)
              and any("Preparando catch-up" in t for t, _ in avisos))
    url = fc.url_de(fc.inicio, 5)
    esperada = a.client.timeshift_url(
        101, (fc.inicio - _td(hours=1)).strftime("%Y-%m-%d:%H-%M"), 5)
    comprueba("la URL del trozo usa la hora del panel (desfase -1 h)",
              url == esperada)
    fc._prog = 0.45
    corre(a, 0.8)
    comprueba("el latido lleva el progreso del primer trozo al aviso",
              any("45 %" in t for t, _ in avisos))
    comprueba("sin listo todavía no se reproduce", not plays)
    fc._listo = True
    corre(a, 0.9)
    comprueba("al estar listo se reproduce el cache.ts local (VOD)",
              bool(plays) and plays[-1][0] == fc.ruta()
              and plays[-1][2] is False
              and "catch-up -30m" in plays[-1][1])
    comprueba("el latido pasa la posición de reproducción a la caché",
              bool(fc.avances) and all(x >= 0 for x in fc.avances))
    comprueba("al empezar a reproducir se quita el aviso de preparación",
              any(t == "" for t, _ in avisos))

    # Error después de listo: se avisa, se cancela y se suelta la caché.
    fc._error = "se cortó"
    corre(a, 0.8)
    comprueba("error tras listo: aviso, cancelación y caché suelta",
              any("se cortó" in t for t, _ in avisos)
              and fc.cancelado and a._cache is None)
    viejo = os.path.join(tmp, "viejo.ts")
    open(viejo, "wb").write(b"x")
    a._cache_viejas.append(viejo)
    corre(a, 0.8)
    comprueba("el latido borra los cache.ts viejos",
              not os.path.exists(viejo))

    print("\n=== fallo de la caché: respaldo directo")
    FakeCache.instancias.clear()
    avisos.clear()
    plays.clear()
    a.play_catchup(30)
    fc2 = FakeCache.instancias[0]
    fc2._error = "sin archivo"
    corre(a, 0.9)
    esperada_dir = a.client.timeshift_url(
        101, (fc2.inicio - _td(hours=1)).strftime("%Y-%m-%d:%H-%M"),
        30 + app.MARGEN_CATCHUP)
    comprueba("el fallo antes de listo reproduce el catch-up directo",
              bool(plays) and plays[-1][0] == esperada_dir
              and plays[-1][2] is False)
    comprueba("se avisa del fallo, se cancela la caché y se suelta",
              any("Sin caché" in t for t, _ in avisos)
              and fc2.cancelado and a._cache is None)

    print("\n=== menos de un minuto: directo sin caché")
    FakeCache.instancias.clear()
    plays.clear()
    a.play_catchup(0)
    esperada_cero = a.client.timeshift_url(
        101, (FIJOS.replace(second=0, microsecond=0)
              - _td(hours=1)).strftime("%Y-%m-%d:%H-%M"),
        1 + app.MARGEN_CATCHUP)
    comprueba("una franja menor que 1 min va al directo sin crear caché",
              not FakeCache.instancias and bool(plays)
              and plays[-1][0] == esperada_cero
              and plays[-1][2] is False and a._cache is None)

    print("\n=== si arranca la caché falla: respaldo directo")

    class _FallaCache:
        def __init__(self, *args, **kwargs):
            pass

        def arranca(self):
            raise OSError("sin temporal")

        def ruta(self):
            return None

        def cancela(self):
            pass

    avisos.clear()
    plays.clear()
    app.cache_catchup.CacheCatchup = _FallaCache
    try:
        a.play_catchup(30)
    finally:
        app.cache_catchup.CacheCatchup = FakeCache
    esperada_falla = a.client.timeshift_url(
        101, (FIJOS.replace(second=0, microsecond=0)
              - _td(minutes=30, hours=1)).strftime("%Y-%m-%d:%H-%M"),
        30 + app.MARGEN_CATCHUP)
    comprueba("si arranca falla se avisa y se reproduce directo",
              any("Sin caché" in t for t, _ in avisos)
              and bool(plays) and plays[-1][0] == esperada_falla
              and plays[-1][2] is False and a._cache is None)

    print("\n=== clic en el cuadrante con caché")
    FakeCache.instancias.clear()
    plays.clear()
    a._catch_s = a.current_stream
    momento = _dt(2026, 12, 17, 9, 0)
    a._catch_reproduce(momento)
    fc3 = FakeCache.instancias[0]
    comprueba("el clic arranca la caché desde la hora elegida",
              fc3.inicio == momento
              and "catch-up" in (a._cache_titulo or "")
              and "09:00" in (a._cache_titulo or ""))
    fc3._listo = True
    corre(a, 0.9)
    comprueba("al estar listo reproduce el fichero local",
              bool(plays) and plays[-1][0] == fc3.ruta()
              and plays[-1][2] is False)

    print("\n=== cambiar de canal cancela la caché")
    plays.clear()
    a.play_current()
    comprueba("play_current cancela la caché y pone el directo",
              fc3.cancelado and bool(plays) and plays[-1][2] is True
              and plays[-1][0] == a.client.live_url(101))

    print("\n=== descargar para la caché")
    FakeCache.instancias.clear()
    plays.clear()
    a.play_catchup(30)
    fc5 = FakeCache.instancias[0]
    hls = []
    orig_hls = app.descarga.descarga_hls

    def falso_hls(url, destino, user_agent=None, on_progreso=None,
                  cancelado=None, max_s=None):
        hls.append((url, destino, max_s))
        return {"destino": destino, "segmentos": 1, "bytes": 1,
                "segundos": 0.0}

    try:
        app.descarga.descarga_hls = falso_hls
        a._descarga_arranca("http://127.0.0.1:1/pl.m3u8",
                            os.path.join(tmp, "desc.ts"), 1)
        corre(a, 1.0)
    finally:
        app.descarga.descarga_hls = orig_hls
    comprueba("descargar para la caché y lanza la descarga",
              fc5.cancelado and a._cache is None and bool(hls)
              and hls[0][0] == "http://127.0.0.1:1/pl.m3u8")

    print("\n=== cerrar la aplicación cancela y limpia")
    FakeCache.instancias.clear()
    a.play_catchup(30)
    fc6 = FakeCache.instancias[0]
    ruta6 = fc6.ruta()
    app.datetime = _dt
    a._on_close()
    comprueba("_on_close cancela la caché y borra su fichero",
              fc6.cancelado and not os.path.exists(ruta6))

    a.client.info = None
    app.cache_catchup.CacheCatchup = orig_cache
    for fc in FakeCache.instancias:
        try:
            os.remove(fc.ruta())
        except OSError:
            pass
    shutil.rmtree(tmp, ignore_errors=True)
    print("\n--- %s" % ("BIEN" if not MAL else "MAL: " + "; ".join(MAL)))
    return 0 if not MAL else 1


if __name__ == "__main__":
    sys.exit(main())
