"""Configuración, cuenta, descargas y caché cuando algo sale mal.

    python pruebas\\datos_robustos.py

Sin ventana y sin más red que un servidor propio en 127.0.0.1. Todo se escribe
en una carpeta temporal: nunca se toca el config.json de verdad.
"""
import json
import os
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass

import cache_catchup                            # noqa: E402
import catchup                                  # noqa: E402
import descarga                                 # noqa: E402
import settings                                 # noqa: E402
import xtream                                   # noqa: E402

SEGMENTO = b"\x47" + b"\0" * 187
MAL = []


def comprueba(nombre, condicion, detalle=""):
    print("   %s: %s" % (nombre, "bien" if condicion else "MAL %s" % detalle))
    if not condicion:
        MAL.append(nombre)


def error_de(fn, tipo):
    """El texto del error de `tipo` que lanza `fn`, o None si no lo lanza."""
    try:
        fn()
    except tipo as e:
        return str(e)
    return None


def lee(ruta):
    with open(ruta, encoding="utf-8") as f:
        return f.read()


def configuracion(tmp):
    ruta = os.path.join(tmp, "config.json")
    with mock.patch.object(settings, "CONFIG_PATH", ruta):
        settings.save_config({"server": "http://uno"})
        with mock.patch("settings.json.dump", side_effect=ValueError("corte")):
            error_de(lambda: settings.save_config({"server": "http://dos"}), ValueError)
        comprueba("1a: un guardado a medias no estropea el fichero",
                  json.loads(lee(ruta))["server"] == "http://uno")
        os.remove(ruta)
        comprueba("1b: sin fichero no hay nada que apartar",
                  settings.load_config()["server"] == ""
                  and settings.CONFIG_APARTADA is None and not os.listdir(tmp),
                  os.listdir(tmp))
        for caso, texto in (("truncado", '{"server": "ht'), ("no es un objeto", "[1]")):
            with open(ruta, "w", encoding="utf-8") as f:
                f.write(texto)
            cfg = settings.load_config()
            apartada = settings.CONFIG_APARTADA
            comprueba("1c: %s, se aparta entero" % caso,
                      cfg["server"] == "" and apartada and not os.path.exists(ruta)
                      and lee(apartada) == texto, apartada)
        os.mkdir(ruta)                 # abrirlo da OSError, como sin permiso
        comprueba("1d: si no se puede leer, lo dice y no lo aparta",
                  error_de(settings.load_config, OSError) and os.path.isdir(ruta))


def carpetas(tmp):
    junto, casa = os.path.join(tmp, "app"), os.path.join(tmp, "local")
    os.mkdir(junto)
    exe = os.path.join(junto, "piedrasonic.exe")
    with mock.patch.object(sys, "frozen", True, create=True), \
            mock.patch.object(sys, "executable", exe), \
            mock.patch.dict(os.environ, {"LOCALAPPDATA": casa}):
        datos = settings._data_dir()
        comprueba("2a: recién descargado, los datos van a LOCALAPPDATA",
                  datos == os.path.join(casa, "piedrasonic") and os.path.isdir(datos), datos)
        with mock.patch.object(settings, "DATA_DIR", datos), \
                mock.patch.object(settings, "_carpeta_videos", lambda: tmp):
            graba = settings._record_dir()
            comprueba("2b: y graba en Vídeos, sin crear la carpeta todavía",
                      graba == os.path.join(tmp, "Piedrasonic")
                      and not os.path.exists(graba), graba)
        open(os.path.join(junto, "config.json"), "w").close()
        comprueba("2c: con config.json al lado, modo portátil", settings._data_dir() == junto)
        with mock.patch.object(settings, "DATA_DIR", junto):
            comprueba("2d: y graba junto al programa", settings._record_dir() == junto)
    with mock.patch("settings.os.path.expanduser", side_effect=AssertionError("respaldo")):
        videos = settings._carpeta_videos()
    comprueba("2e: Windows dice cuál es la carpeta Vídeos", os.path.isdir(videos), videos)


def cuenta():
    c = xtream.XtreamClient("http://panel", "ana@x/y", "cl#ve?")
    caducada = {"user_info": {"auth": 1, "status": "Expired"}}
    with mock.patch.object(c, "_api", return_value=caducada):
        veces = [error_de(c.login, xtream.XtreamError) for _ in range(2)]
    comprueba("3a: una cuenta caducada falla también la segunda vez", all(veces), veces)
    queja = error_de(lambda: c._traduce("<p>ana@x/y cl#ve? cl%23ve%3F</p>", "x"),
                     xtream.XtreamError) or ""
    comprueba("3b: el error no enseña usuario ni contraseña",
              queja and not any(s in queja for s in ("ana@x", "cl#ve", "cl%23ve")), queja)
    for nombre, url in (("directo", c.live_url(7)),
                        ("timeshift", c.timeshift_url(7, "2026-01-01:10-00", 60)),
                        ("php", c.catchup_url(7, "2026-01-01:10-00", 60))):
        comprueba("4: la URL de %s codifica la cuenta" % nombre,
                  "ana%40x%2Fy" in url and "cl%23ve%3F" in url, url)
    vistos = []
    real = urllib.request.build_opener

    def espia(*manejadores):
        vistos.extend(m for m in manejadores if isinstance(m, urllib.request.HTTPSHandler))
        return real(*manejadores)
    with mock.patch("xtream.urllib.request.build_opener", espia):
        c._sonda_directo("http://127.0.0.1:9/x.ts")
    comprueba("5: la sonda usa el mismo contexto TLS",
              vistos and isinstance(xtream._SSL, ssl.SSLContext)
              and vistos[0]._context is xtream._SSL)


class Origen:
    """Servidor que anuncia más bytes de los que da, las veces que se le diga."""

    def __init__(self, segmentos=0, cortes=None):
        self.cortes = dict(cortes or {})        # ruta -> veces que corta
        self.pedidos = []
        origen = self

        class Manejador(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                origen.pedidos.append(self.path)
                if self.path.endswith(".m3u8"):
                    cuerpo = "#EXTM3U\n#EXT-X-TARGETDURATION:2\n" + "".join(
                        "#EXTINF:2,\n/s%d.ts\n" % i for i in range(segmentos))
                    cuerpo = (cuerpo + "#EXT-X-ENDLIST\n").encode()
                else:
                    cuerpo = SEGMENTO * (30000 if self.path == "/largo.ts" else 50)
                self.send_response(200)
                self.send_header("Content-Length", str(len(cuerpo)))
                self.send_header("Content-Type", "video/mp2t" if self.path.endswith(".ts")
                                 else "application/vnd.apple.mpegurl")
                self.end_headers()
                if origen.cortes.get(self.path, 0) > 0:
                    origen.cortes[self.path] -= 1
                    cuerpo = cuerpo[:len(cuerpo) // 2]
                self.wfile.write(cuerpo)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def url(self, ruta):
        return "http://127.0.0.1:%d%s" % (self.srv.server_address[1], ruta)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
        self.srv.server_close()


def descargas(tmp):
    destino = os.path.join(tmp, "franja.ts")
    with Origen(6, {"/s2.ts": 1, "/l.m3u8": 1}) as o:
        descarga.descarga_hls(o.url("/l.m3u8"), destino)
        comprueba("6a: lista y segmento cortados se vuelven a pedir",
                  os.path.getsize(destino) == 6 * 50 * 188
                  and o.pedidos.count("/s2.ts") == 2 and o.pedidos.count("/l.m3u8") == 2,
                  o.pedidos)
    os.remove(destino)
    with Origen(3, {"/s1.ts": 99}) as o:
        falla = error_de(lambda: descarga.descarga_hls(o.url("/l.m3u8"), destino),
                         descarga.DescargaError)
        comprueba("6b: si sigue cortado, falla y no deja fichero",
                  falla and not os.path.exists(destino), falla)
    # El largo pasa del tope de la primera lectura: lo vigila otro control.
    with Origen(cortes={"/directo.ts": 99, "/largo.ts": 99}) as o:
        for ruta in ("/directo.ts", "/largo.ts"):
            falla = error_de(lambda: descarga.descarga_hls(o.url(ruta), destino),
                             descarga.DescargaError)
            comprueba("6c: %s cortado no se da por bueno" % ruta,
                      falla and not os.path.exists(destino), falla)

    # El segmento 0 se atasca: los demás no pueden bajarse la franja entera.
    suelta, pedidos, hilos = threading.Event(), [], 4
    real = descarga._baja_segmento

    def lento(abridor, url, indice, *resto):
        pedidos.append(indice)
        if indice == 0:
            suelta.wait(10)
        return real(abridor, url, indice, *resto)
    with Origen(60) as o, mock.patch.object(descarga, "_baja_segmento", lento):
        t = threading.Thread(target=descarga.descarga_hls, daemon=True,
                             args=(o.url("/l.m3u8"), destino), kwargs={"hilos": hilos})
        t.start()
        time.sleep(2)
        adelanto = max(pedidos)
        suelta.set()
        t.join(20)
        comprueba("6d: se adelantan 2 x hilos, ni uno más",
                  adelanto == 2 * hilos, adelanto)
        comprueba("6e: y al soltarse baja entera",
                  os.path.isfile(destino) and os.path.getsize(destino) == 60 * 50 * 188)


def huerfanas(tmp):
    muerto = subprocess.Popen([sys.executable, "-c", "pass"],
                              creationflags=subprocess.CREATE_NO_WINDOW)
    muerto.wait()
    base = os.path.join(tmp, "temporal")
    os.mkdir(base)
    ayer = time.time() - 25 * 3600

    def carpeta(nombre, cuando=None):
        ruta = os.path.join(base, nombre)
        os.mkdir(ruta)
        fichero = os.path.join(ruta, "cache.ts")
        open(fichero, "wb").close()
        if cuando:
            os.utime(fichero, (cuando, cuando))
            os.utime(ruta, (cuando, cuando))
        return ruta
    pre = "piedrasonic-catchup-"
    fuera = [carpeta("%s%d-a" % (pre, muerto.pid)), carpeta(pre + "vieja", ayer)]
    quedan = [carpeta("%s%d-b" % (pre, os.getpid())), carpeta(pre + "nueva"),
              carpeta("otra-cosa", ayer)]
    with mock.patch.object(tempfile, "gettempdir", lambda: base):
        cache_catchup.limpia_huerfanas()
    comprueba("7a: borra las de un programa cerrado", not any(map(os.path.exists, fuera)))
    comprueba("7b: respeta las vivas, las recientes y lo ajeno",
              all(map(os.path.exists, quedan)))


def main():
    with tempfile.TemporaryDirectory(prefix="piedrasonic-prueba-") as tmp:
        configuracion(tmp)
        carpetas(tmp)
        cuenta()
        descargas(tmp)
        huerfanas(tmp)
    dt = catchup.desde_texto("29/02 10:30", [date(2028, 2, 29)])
    comprueba("8: el 29 de febrero vale", (dt.year, dt.month, dt.day) == (2028, 2, 29))
    print("   MAL: %d" % len(MAL) if MAL else "   BIEN: datos robustos")
    return 1 if MAL else 0


if __name__ == "__main__":
    sys.exit(main())
