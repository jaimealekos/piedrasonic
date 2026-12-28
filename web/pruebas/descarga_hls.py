"""El descargador de catch-up HLS contra un origen falso, sin red exterior.

    python3 pruebas/descarga_hls.py

Copia adaptada de `piedrasonic-win/pruebas/descarga_hls.py`.
Se comprueba lo que hace valioso al módulo: que pide los segmentos en paralelo
pero los escribe EN ORDEN, que resuelve los URI relativos, que un TS directo
también cae, y que los fallos, la cancelación, el cifrado, el fMP4, los rangos
de bytes y el tope de tiempo no dejan un fichero a medias ni escupen las
credenciales de la URL.
"""
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass

from psr.descarga import (DescargaError, VENTANA_POR_HILO,    # noqa: E402
                          descarga_hls)

SEGMENTOS = 8
LADO = 40000
RETARDO = 0.15
RETARDO_LENTO = 2.0


class OrigenFalso:
    """Servidor local con master, relativas, TS directo y casos de error."""

    def __init__(self):
        origen = self
        self.activos = 0
        self.maximo = 0
        self.peticiones = {}
        self._lock = threading.Lock()

        class Manejador(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                ruta = self.path.split("?")[0]
                with origen._lock:
                    origen.activos += 1
                    if origen.activos > origen.maximo:
                        origen.maximo = origen.activos
                try:
                    origen._atiende(self, ruta)
                finally:
                    with origen._lock:
                        origen.activos -= 1

        self._srv = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
        self._srv.daemon_threads = True
        self.puerto = self._srv.server_address[1]
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()

    def base(self):
        return "http://127.0.0.1:%d" % self.puerto

    def reinicia_maximo(self):
        with self._lock:
            self.maximo = 0

    def cuenta(self, ruta):
        with self._lock:
            self.peticiones[ruta] = self.peticiones.get(ruta, 0) + 1
            return self.peticiones[ruta]

    def peticiones_de(self, ruta):
        with self._lock:
            return self.peticiones.get(ruta, 0)

    def _atiende(self, h, ruta):
        nombre = ruta.rsplit("/", 1)[-1]
        if ruta == "/master.m3u8":
            self._texto(h, "#EXTM3U\n"
                           "#EXT-X-STREAM-INF:BANDWIDTH=1000000\n"
                           "master/pl.m3u8\n")
        elif ruta in ("/master/pl.m3u8", "/directa/pl.m3u8"):
            self._texto(h, self._playlist(["seg%d.ts" % i
                                           for i in range(SEGMENTOS)]))
        elif ruta == "/reintento/pl.m3u8":
            self._texto(h, self._playlist(["seg%d.ts" % i for i in range(4)]))
        elif ruta == "/fmp4/pl.m3u8":
            self._texto(h, "#EXTM3U\n"
                           '#EXT-X-MAP:URI="init.mp4"\n'
                           "#EXTINF:2.000,\nseg0.ts\n")
        elif ruta == "/byterange/pl.m3u8":
            self._texto(h, "#EXTM3U\n"
                           "#EXT-X-BYTERANGE:1000@0\n"
                           "#EXTINF:2.000,\nseg0.ts\n")
        elif ruta == "/m4s/pl.m3u8":
            self._texto(h, self._playlist(["seg0.m4s?token=abc"]))
        elif ruta == "/lento/pl.m3u8":
            self._texto(h, self._playlist(["seg0.ts"]))
        elif ruta == "/ventana/pl.m3u8":
            self._texto(h, self._playlist(["seg%d.ts" % i for i in range(60)]))
        elif ruta.startswith("/ventana/") and self._es_segmento(nombre):
            self.cuenta(ruta)
            self._bytes(h, trozo(self._indice(nombre)), "video/mp2t")
        elif ruta == "/htmlseg/pl.m3u8":
            self._texto(h, self._playlist(["seg0.ts"]))
        elif ruta == "/texto.m3u8":
            self._bytes(h, b"esto no es una playlist ni un TS", "text/plain")
        elif ruta.startswith("/timeshift/") and ruta.endswith(".m3u8"):
            self._bytes(h, b'{"error": "no existe"}', "application/json",
                        codigo=404)
        elif ruta == "/cifrada/pl.m3u8":
            self._texto(h, "#EXTM3U\n"
                           "#EXT-X-KEY: METHOD = AES-128, URI = \"clave.bin\"\n"
                           "#EXTINF:2.000,\nseg0.ts\n")
        elif ruta == "/directo.ts":
            self._bytes(h, bytes([0x47]) + b"\x00" * 188 * 10, "video/mp2t")
        elif ruta.startswith("/reintento/") and self._es_segmento(nombre):
            idx = self._indice(nombre)
            if idx == 3 and self.cuenta(ruta) <= 2:
                self._bytes(h, b"aun no", "text/plain", codigo=503)
                return
            self._bytes(h, trozo(idx), "video/mp2t")
        elif ruta.startswith("/lento/") and self._es_segmento(nombre):
            time.sleep(RETARDO_LENTO)
            self._bytes(h, trozo(0), "video/mp2t")
        elif ruta.startswith("/htmlseg/") and self._es_segmento(nombre):
            self._bytes(h, b"<html>no es TS</html>", "text/html")
        elif self._es_segmento(nombre):
            time.sleep(RETARDO)
            self._bytes(h, trozo(self._indice(nombre)), "video/mp2t")
        else:
            self._bytes(h, b"no", "text/plain", codigo=404)

    @staticmethod
    def _playlist(segmentos):
        lineas = ["#EXTM3U", "#EXT-X-VERSION:3", "#EXT-X-TARGETDURATION:2"]
        for s in segmentos:
            lineas += ["#EXTINF:2.000,", s]
        return "\n".join(lineas) + "\n"

    @staticmethod
    def _es_segmento(nombre):
        return nombre.startswith("seg") and nombre.endswith(".ts")

    @staticmethod
    def _indice(nombre):
        return int(nombre[3:-3])

    @staticmethod
    def _texto(h, texto):
        OrigenFalso._bytes(h, texto.encode("utf-8"),
                           "application/vnd.apple.mpegurl")

    @staticmethod
    def _bytes(h, cuerpo, tipo, codigo=200):
        h.send_response(codigo)
        h.send_header("Content-Type", tipo)
        h.send_header("Content-Length", str(len(cuerpo)))
        h.end_headers()
        try:
            h.wfile.write(cuerpo)
            h.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def cerrar(self):
        self._srv.shutdown()
        self._srv.server_close()


def puerto_cerrado():
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def comprueba(mal, nombre, condicion, detalle=""):
    if condicion:
        print("   %s: bien" % nombre)
    else:
        print("   %s: MAL %s" % (nombre, detalle))
        mal.append(nombre)


def trozo(i):
    """TS reconocible: primer byte de sincronismo y el índice detrás."""
    return bytes([0x47]) + bytes([i]) * (LADO - 1)


def esperado():
    return b"".join(trozo(i) for i in range(SEGMENTOS))


def captura_error(fn):
    """Ejecuta `fn` y devuelve (mensaje, excepción o None)."""
    try:
        fn()
    except DescargaError as e:
        return str(e), e
    except Exception as e:
        return "tipo inesperado: %s" % type(e).__name__, e
    return "", None


def sin_ficheros(destino):
    return (not os.path.exists(destino)
            and not os.path.exists(destino + ".part"))


def main():
    mal = []
    origen = OrigenFalso()
    tmp = tempfile.mkdtemp(prefix="descarga_hls_")
    base = origen.base()
    try:
        print("=== a) maestro, 8 segmentos en paralelo y en orden ===")
        destino = os.path.join(tmp, "a.ts")
        vistos = []
        origen.reinicia_maximo()
        t0 = time.monotonic()
        r = descarga_hls(base + "/master.m3u8", destino,
                         on_progreso=lambda estado: vistos.append(dict(estado)),
                         hilos=4)
        dt = time.monotonic() - t0
        with open(destino, "rb") as f:
            datos = f.read()
        comprueba(mal, "contenido exacto y en orden", datos == esperado(),
                  "el fichero no es la concatenacion esperada")
        comprueba(mal, "bytes devueltos", r["bytes"] == len(datos),
                  "%r != %d" % (r["bytes"], len(datos)))
        comprueba(mal, "8 segmentos", r["segmentos"] == SEGMENTOS,
                  str(r["segmentos"]))
        primero, ultimo = vistos[0], vistos[-1]
        comprueba(mal, "primer estado: hechos 0 de 8",
                  primero["hechos"] == 0 and primero["total"] == SEGMENTOS,
                  str(primero))
        comprueba(mal, "primer estado: sin bytes, velocidad ni eta",
                  primero["bytes"] == 0 and primero["velocidad"] == 0
                  and primero["eta_s"] is None, str(primero))
        comprueba(mal, "primer estado: 4 hilos",
                  primero["hilos"] == 4
                  and len(primero["hilos_bytes"]) == 4
                  and len(primero["hilos_vel"]) == 4, str(primero))
        comprueba(mal, "ultimo estado: hechos 8 y bytes del fichero",
                  ultimo["hechos"] == SEGMENTOS
                  and ultimo["bytes"] == len(datos)
                  and sum(ultimo["hilos_bytes"]) == ultimo["bytes"],
                  str(ultimo))
        comprueba(mal, "ultimo estado: velocidad y 4 hilos",
                  ultimo["velocidad"] > 0
                  and len(ultimo["hilos_bytes"]) == 4, str(ultimo))
        comprueba(mal, "estado intermedio con velocidad por hilo",
                  any(e["velocidad"] > 0
                      and any(v > 0 for v in e["hilos_vel"])
                      for e in vistos[1:]),
                  "no se informo de velocidad durante la descarga")
        comprueba(mal, "peticiones simultaneas >= 2", origen.maximo >= 2,
                  "maximo visto %d" % origen.maximo)
        comprueba(mal, "mas rapido que en serie (%.2f s < 0,95 s)" % dt,
                  dt < 0.95, "tardo %.2f s" % dt)

        print("\n=== b) playlist relativa directa, sin maestro ===")
        destino_b = os.path.join(tmp, "b.ts")
        rb = descarga_hls(base + "/directa/pl.m3u8", destino_b, hilos=2)
        with open(destino_b, "rb") as f:
            datos_b = f.read()
        comprueba(mal, "contenido de la playlist directa",
                  datos_b == esperado() and rb["segmentos"] == SEGMENTOS,
                  "contenido o numero de segmentos")

        print("\n=== c) flujo TS directo ===")
        destino_c = os.path.join(tmp, "c.ts")
        vistos_c = []
        rc = descarga_hls(base + "/directo.ts", destino_c,
                          on_progreso=lambda estado: vistos_c.append(dict(estado)))
        with open(destino_c, "rb") as f:
            datos_c = f.read()
        comprueba(mal, "empieza por 0x47 y es un solo segmento",
                  datos_c[:1] == b"\x47" and rc["segmentos"] == 1,
                  "no es el TS esperado")
        comprueba(mal, "progreso: total 1 y 1 hilo",
                  vistos_c and all(e["total"] == 1 and e["hilos"] == 1
                                   for e in vistos_c)
                  and vistos_c[0]["hechos"] == 0
                  and vistos_c[-1]["hechos"] == 1, str(vistos_c))

        print("\n=== c2) TS directo que no puede crear el .part ===")
        destino_c2 = os.path.join(tmp, "no-existe", "c2.ts")
        mensaje_c2, _ = captura_error(
            lambda: descarga_hls(base + "/directo.ts", destino_c2))
        comprueba(mal, "error al crear el fichero de descarga",
                  "no se pudo crear el fichero de descarga" in mensaje_c2
                  and "tipo inesperado" not in mensaje_c2, mensaje_c2)

        print("\n=== d) 404 con cuerpo JSON ===")
        destino_d = os.path.join(tmp, "d.ts")
        mensaje_d, _ = captura_error(
            lambda: descarga_hls(base + "/timeshift/usuario_secreto/"
                                 "clave_secreta/60/2026-01-01:00-00/1000.m3u8",
                                 destino_d))
        comprueba(mal, "error de respuesta no HLS con codigo",
                  "no HLS" in mensaje_d and "404" in mensaje_d, mensaje_d)
        comprueba(mal, "sin destino ni .part", sin_ficheros(destino_d),
                  "quedo algun fichero")
        comprueba(mal, "no escupe las credenciales",
                  "usuario_secreto" not in mensaje_d
                  and "clave_secreta" not in mensaje_d, mensaje_d)

        print("\n=== e) cancelacion tras el primer segmento ===")
        destino_e = os.path.join(tmp, "e.ts")
        evento = threading.Event()

        def prog(estado):
            if estado["hechos"] == 1 and estado["total"] == SEGMENTOS:
                evento.set()

        mensaje_e, _ = captura_error(
            lambda: descarga_hls(base + "/master.m3u8", destino_e,
                                 on_progreso=prog, cancelado=evento, hilos=2))
        comprueba(mal, "error de cancelacion",
                  "cancelada" in mensaje_e, mensaje_e)
        comprueba(mal, "sin .part ni destino final", sin_ficheros(destino_e),
                  "quedo algun fichero")

        print("\n=== f) playlist cifrada AES-128 (con espacios) ===")
        destino_f = os.path.join(tmp, "f.ts")
        mensaje_f, _ = captura_error(
            lambda: descarga_hls(base + "/cifrada/pl.m3u8", destino_f))
        comprueba(mal, "menciona AES-128", "AES-128" in mensaje_f, mensaje_f)
        comprueba(mal, "sin ficheros escritos", sin_ficheros(destino_f),
                  "quedo algun fichero")

        print("\n=== g) fallo de red sin filtrar credenciales ===")
        destino_g = os.path.join(tmp, "g.ts")
        url_g = ("http://127.0.0.1:%d/timeshift/usuario_secreto/"
                 "clave_secreta/60/2026-01-01:00-00/1000.m3u8"
                 % puerto_cerrado())
        mensaje_g, _ = captura_error(lambda: descarga_hls(url_g, destino_g))
        comprueba(mal, "error de conexion sanea usuario y clave",
                  "no se pudo conectar" in mensaje_g
                  and "tipo inesperado" not in mensaje_g
                  and "usuario_secreto" not in mensaje_g
                  and "clave_secreta" not in mensaje_g, mensaje_g)
        comprueba(mal, "error de conexion sin ficheros",
                  sin_ficheros(destino_g), "quedo algun fichero")

        print("\n=== h) reintento ante 503 en dos peticiones ===")
        destino_h = os.path.join(tmp, "h.ts")
        rh = descarga_hls(base + "/reintento/pl.m3u8", destino_h, hilos=2)
        with open(destino_h, "rb") as f:
            datos_h = f.read()
        comprueba(mal, "acaba bien tras los 503",
                  datos_h == b"".join(trozo(i) for i in range(4))
                  and rh["segmentos"] == 4, "contenido o segmentos")
        comprueba(mal, "3 peticiones del segmento 3",
                  origen.peticiones_de("/reintento/seg3.ts") == 3,
                  "fueron %d" % origen.peticiones_de("/reintento/seg3.ts"))

        print("\n=== i) fMP4 con #EXT-X-MAP ===")
        destino_i = os.path.join(tmp, "i.ts")
        mensaje_i, _ = captura_error(
            lambda: descarga_hls(base + "/fmp4/pl.m3u8", destino_i))
        comprueba(mal, "menciona fMP4", "fMP4" in mensaje_i, mensaje_i)
        comprueba(mal, "sin ficheros escritos", sin_ficheros(destino_i),
                  "quedo algun fichero")

        print("\n=== j) max_s con segmento lento ===")
        destino_j = os.path.join(tmp, "j.ts")
        t0 = time.monotonic()
        mensaje_j, _ = captura_error(
            lambda: descarga_hls(base + "/lento/pl.m3u8", destino_j,
                                 max_s=0.3, timeout=5.0))
        dt_j = time.monotonic() - t0
        comprueba(mal, "tiempo maximo superado (%.2f s)" % dt_j,
                  "tiempo máximo superado" in mensaje_j, mensaje_j)
        comprueba(mal, "responde en menos de 1,5 s", dt_j < 1.5,
                  "tardo %.2f s" % dt_j)
        comprueba(mal, "sin ficheros", sin_ficheros(destino_j),
                  "quedo algun fichero")

        print("\n=== k) cancelacion con segmento lento ===")
        destino_k = os.path.join(tmp, "k.ts")
        evento_k = threading.Event()
        temporizador = threading.Timer(0.2, evento_k.set)
        temporizador.start()
        t0 = time.monotonic()
        mensaje_k, _ = captura_error(
            lambda: descarga_hls(base + "/lento/pl.m3u8", destino_k,
                                 cancelado=evento_k, timeout=5.0))
        dt_k = time.monotonic() - t0
        temporizador.cancel()
        comprueba(mal, "cancelada sin esperar al read (%.2f s)" % dt_k,
                  "cancelada" in mensaje_k, mensaje_k)
        comprueba(mal, "responde en menos de 1,5 s", dt_k < 1.5,
                  "tardo %.2f s" % dt_k)
        comprueba(mal, "sin ficheros", sin_ficheros(destino_k),
                  "quedo algun fichero")

        print("\n=== l) 200 con texto no TS en la URL principal ===")
        destino_l = os.path.join(tmp, "l.ts")
        mensaje_l, _ = captura_error(
            lambda: descarga_hls(base + "/texto.m3u8", destino_l))
        comprueba(mal, "error de respuesta no HLS",
                  "no HLS" in mensaje_l and "200" in mensaje_l, mensaje_l)
        comprueba(mal, "sin ficheros", sin_ficheros(destino_l),
                  "quedo algun fichero")

        print("\n=== m) segmento que responde 200 con HTML ===")
        destino_m = os.path.join(tmp, "m.ts")
        mensaje_m, _ = captura_error(
            lambda: descarga_hls(base + "/htmlseg/pl.m3u8", destino_m))
        comprueba(mal, "dice que el segmento no es TS",
                  "no es TS" in mensaje_m, mensaje_m)
        comprueba(mal, "sin ficheros", sin_ficheros(destino_m),
                  "quedo algun fichero")

        print("\n=== n) #EXT-X-BYTERANGE ===")
        destino_n = os.path.join(tmp, "n.ts")
        mensaje_n, _ = captura_error(
            lambda: descarga_hls(base + "/byterange/pl.m3u8", destino_n))
        comprueba(mal, "error legible sobre rangos de bytes",
                  "BYTERANGE" in mensaje_n or "rangos de bytes" in mensaje_n,
                  mensaje_n)
        comprueba(mal, "sin ficheros", sin_ficheros(destino_n),
                  "quedo algun fichero")

        print("\n=== o) segmento .m4s ===")
        destino_o = os.path.join(tmp, "o.ts")
        mensaje_o, _ = captura_error(
            lambda: descarga_hls(base + "/m4s/pl.m3u8", destino_o))
        comprueba(mal, "error de fMP4", "fMP4" in mensaje_o, mensaje_o)
        comprueba(mal, "sin ficheros", sin_ficheros(destino_o),
                  "quedo algun fichero")

        print("\n=== p) salida: bytes exactos, en orden y sin ficheros ===")
        class Colectora:
            def __init__(self):
                self.trozos = []
            def write(self, datos):
                self.trozos.append(bytes(datos))

        destino_p = os.path.join(tmp, "p.ts")
        antes = set(os.listdir(tmp))
        salida_p = Colectora()
        rp = descarga_hls(base + "/master.m3u8", destino_p,
                          salida=salida_p, hilos=4)
        comprueba(mal, "salida: bytes exactos y en orden",
                  b"".join(salida_p.trozos) == esperado()
                  and salida_p.trozos == [trozo(i) for i in range(SEGMENTOS)],
                  "los trozos no son la concatenacion esperada")
        comprueba(mal, "salida: resultado con bytes y destino tal cual",
                  rp["bytes"] == len(esperado())
                  and rp["destino"] == destino_p, str(rp))
        comprueba(mal, "salida: ningun fichero creado",
                  sin_ficheros(destino_p)
                  and set(os.listdir(tmp)) == antes,
                  "aparecio algun fichero")

        salida_directo = Colectora()
        rd = descarga_hls(base + "/directo.ts", None, salida=salida_directo)
        esperado_directo = bytes([0x47]) + b"\x00" * 188 * 10
        comprueba(mal, "salida en TS directo y destino None",
                  b"".join(salida_directo.trozos) == esperado_directo
                  and rd["destino"] is None, str(rd))

        class FallaSalida(Exception):
            pass

        class SalidaQueFalla:
            def write(self, datos):
                raise FallaSalida("produzco fallo")

        destino_p2 = os.path.join(tmp, "p2.ts")
        try:
            descarga_hls(base + "/directa/pl.m3u8", destino_p2,
                         salida=SalidaQueFalla())
            propagada = False
        except FallaSalida as e:
            propagada = str(e) == "produzco fallo"
        comprueba(mal, "salida: la excepcion de write se propaga sin envolver",
                  propagada)
        comprueba(mal, "salida: sin ficheros tras el fallo",
                  sin_ficheros(destino_p2), "quedo algun fichero")

        print("\n=== q) ventana: una salida bloqueada no desborda peticiones ===")
        class SalidaBloqueada:
            def __init__(self):
                self.entro = threading.Event()
                self.soltar = threading.Event()
            def write(self, datos):
                self.entro.set()
                self.soltar.wait(5)

        salida_q = SalidaBloqueada()
        cancelado_q = threading.Event()
        cierre_q = []

        def corre_ventana():
            try:
                descarga_hls(base + "/ventana/pl.m3u8", None,
                             salida=salida_q, cancelado=cancelado_q, hilos=4)
            except BaseException as e:
                cierre_q.append(e)

        hilo_q = threading.Thread(target=corre_ventana, daemon=True)
        hilo_q.start()
        try:
            salida_q.entro.wait(2)
            time.sleep(0.5)
            peticiones = sum(
                origen.peticiones_de("/ventana/seg%d.ts" % i)
                for i in range(60))
            limite = VENTANA_POR_HILO * 4
            comprueba(mal, "peticiones <= ventana (%d <= %d)"
                      % (peticiones, limite),
                      peticiones <= limite,
                      "se pidieron %d segmentos con la salida bloqueada"
                      % peticiones)
        finally:
            cancelado_q.set()
            salida_q.soltar.set()
            hilo_q.join(3)
        comprueba(mal, "el hilo de la ventana termina", not hilo_q.is_alive())
    finally:
        origen.cerrar()
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n--- %s" % ("BIEN" if not mal else "MAL: " + "; ".join(mal)))
    return 0 if not mal else 1


if __name__ == "__main__":
    sys.exit(main())
