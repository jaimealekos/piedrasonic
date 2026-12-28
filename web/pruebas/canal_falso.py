"""Canal de televisión falso que se cae a voluntad, adaptado para el grabador.

Sirve un `.ts` en directo por HTTP en la ruta que espera el panel:

    /live/<usuario>/<clave>/<stream_id>.<ext>

El reloj corre solo, así que si el cliente se reconecta no vuelve al principio.
Sabe caerse de dos maneras:

- **colgando la conexión** (`cortar()`);
- **quedándose callado** (`atascar()`), mandando solo paquetes nulos.

Uso:

    from pruebas.canal_falso import CanalFalso
    canal = CanalFalso('/ruta/a/fuente.ts')
    print(canal.url)       # http://127.0.0.1:PUERTO/live/u/p/123.m3u8
    canal.cortar()
    canal.seguir()
    canal.atascar()
    canal.cerrar()
"""
import argparse
import json
import os
import subprocess
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AQUI = os.path.dirname(os.path.abspath(__file__))
FUENTE = os.path.join(AQUI, "fuente.ts")
FUENTE_OTRA = os.path.join(AQUI, "fuente-otra.ts")
DURACION = 120.0
RELLENO = bytes([0x47, 0x1F, 0xFF, 0x10]) + bytes([0xFF]) * 184


def haz_fuente_otra(path=FUENTE_OTRA, segundos=DURACION):
    if os.path.exists(path):
        return path
    print("fabricando %s con ffmpeg (una sola vez)…" % os.path.basename(path))
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "testsrc=size=720x576:rate=25:duration=%d" % segundos,
         "-f", "lavfi", "-i", "sine=frequency=880:duration=%d" % segundos,
         "-c:v", "mpeg2video", "-b:v", "1200k", "-g", "15",
         "-c:a", "ac3", "-b:a", "128k", "-f", "mpegts", path], check=True)
    return path


def haz_fuente(path=FUENTE, segundos=DURACION):
    if os.path.exists(path):
        return path
    print("fabricando %s con ffmpeg (una sola vez)…" % os.path.basename(path))
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=%d" % segundos,
         "-f", "lavfi", "-i", "sine=frequency=440:duration=%d" % segundos,
         "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
         "-g", "25", "-b:v", "800k", "-c:a", "mp2", "-b:a", "128k",
         "-f", "mpegts", path], check=True)
    return path


class CanalFalso:
    def __init__(self, fuente=None, duracion=DURACION, puerto=0,
                 usuario="u", clave="p", stream_id=123, di=print):
        self.datos = open(fuente or haz_fuente(), "rb").read()
        self.rate = len(self.datos) / duracion
        self.di = di
        self.t0 = time.monotonic()
        self._cortar = False
        self._atascar = False
        self._lock = threading.Lock()
        self.conexiones = 0
        self.abiertas = 0
        self.max_abiertas = 0
        self.solapes = []
        self.usuario = usuario
        self.clave = clave
        self.stream_id = stream_id
        canal = self

        class Manejador(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith("/player_api.php"):
                    canal._api(self)
                elif self.path.startswith(f"/live/{canal.usuario}/{canal.clave}/"):
                    canal._sirve(self)
                else:
                    self.send_error(404)

        self._srv = ThreadingHTTPServer(("127.0.0.1", puerto), Manejador)
        self._srv.daemon_threads = True
        self.puerto = self._srv.server_address[1]
        self.url = f"http://127.0.0.1:{self.puerto}/live/{usuario}/{clave}/{stream_id}.m3u8"
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()

    def cortar(self):
        self._cortar = True

    def seguir(self):
        self._cortar = False
        self._atascar = False

    def atascar(self):
        self._atascar = True

    def cambiar_formato(self, fuente, duracion=DURACION):
        self.datos = open(fuente, "rb").read()
        self.rate = len(self.datos) / duracion

    def cerrar(self):
        self._srv.shutdown()
        self._srv.server_close()

    def _api(self, h):
        """Respuesta mínima a `/player_api.php` para que `login()` valide la cuenta.

        Solo contesta al login (sin `action`): un `user_info` con `auth` 1 y
        `status` Active cuando el usuario y la contraseña son los suyos, y lo
        contrario cuando no. Cualquier otra llamada a la API —`action=...`— no
        se sirve: 404, como antes.
        """
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(h.path).query)
        if "action" in qs:
            h.send_error(404)
            return
        entra = (qs.get("username", [""])[0] == self.usuario
                 and qs.get("password", [""])[0] == self.clave)
        respuesta = {"user_info": {
            "username": self.usuario,
            "auth": 1 if entra else 0,
            "status": "Active" if entra else "Disabled",
            "exp_date": "1893456000",
            "max_connections": "1",
            "active_cons": "0",
        }}
        cuerpo = json.dumps(respuesta).encode("utf-8")
        h.send_response(200)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(cuerpo)))
        h.end_headers()
        h.wfile.write(cuerpo)

    def _sirve(self, h):
        with self._lock:
            self.conexiones += 1
            self.abiertas += 1
            self.max_abiertas = max(self.max_abiertas, self.abiertas)
            idx = self.conexiones
            if self.abiertas > 1:
                self.solapes.append(idx)
        self._log("conexión %d abierta (%d a la vez)%s"
                  % (idx, self.abiertas, "  <-- ¡SOLAPE!" if self.abiertas > 1 else ""))
        h.send_response(200)
        h.send_header("Content-Type", "video/mp2t")
        h.send_header("Connection", "close")
        h.close_connection = True
        h.end_headers()
        base, env = time.monotonic() - self.t0, 0
        atascado = False
        desde = int(base * self.rate) // 188 * 188
        try:
            while True:
                if self._cortar:
                    self._log("CORTE: se cuelga la conexión %d tras %.1f s"
                              % (idx, time.monotonic() - self.t0 - base))
                    return
                if self._atascar:
                    # Corte callado, que es el peor: el socket sigue abierto y
                    # el servidor sigue mandando, pero solo paquetes NULOS, sin
                    # vídeo dentro. Así ffmpeg no ve un fallo de red —su
                    # `rw_timeout` no salta, porque datos llegan— y el que tiene
                    # que darse cuenta es el grabador, viendo que ffmpeg no
                    # suelta nada. Mandar nada en absoluto, como se hacía antes,
                    # no valía: además de no ser el caso realista, este servidor
                    # no llegaba a enterarse de que el cliente se había ido
                    # (solo lo nota al escribir) y la prueba se inventaba
                    # conexiones solapadas que no existían.
                    h.wfile.write(RELLENO * 20)
                    atascado = True
                    time.sleep(0.2)
                    continue
                if atascado:
                    # Al volver, la television no manda lo que te perdiste: se
                    # sigue por donde va el directo. Sin esto, el servidor
                    # soltaba de golpe todo el atrasado y el hueco desaparecia
                    # del fichero, con lo que la prueba no probaba nada.
                    env = int((time.monotonic() - self.t0 - base) * self.rate)
                    atascado = False
                quiere = int((time.monotonic() - self.t0 - base) * self.rate)
                while env < quiere:
                    pos = (desde + env) % len(self.datos)
                    n = min(188 * 70, len(self.datos) - pos, quiere - env)
                    h.wfile.write(self.datos[pos:pos + n])
                    env += n
                time.sleep(0.02)
        except OSError:
            self._log("conexión %d: el cliente se fue tras %.1f s"
                      % (idx, time.monotonic() - self.t0 - base))
        finally:
            with self._lock:
                self.abiertas -= 1

    def _log(self, msg):
        if self.di:
            self.di("  [servidor] %s" % msg)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cortes", type=float, default=0,
                    help="segundos que dura cada conexión antes de que se le cuelgue")
    ap.add_argument("--vida", type=float, default=300)
    a = ap.parse_args()
    canal = CanalFalso()
    print("sirviendo %s   (Ctrl+C para parar)" % canal.url)
    fin = time.monotonic() + a.vida
    try:
        while time.monotonic() < fin:
            time.sleep(a.cortes if a.cortes else 1.0)
            if a.cortes:
                canal.cortar()
                time.sleep(1.0)
                canal.seguir()
    except KeyboardInterrupt:
        pass
    canal.cerrar()
