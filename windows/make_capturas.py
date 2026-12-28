"""Genera las capturas de Windows del README (docs/screenshots) con canales inventados.

    python make_capturas.py video.mp4

Levanta un panel Xtream de mentira —categorías, canales, guía y vídeo sacado del
fichero que se le da—, abre la ventana de verdad contra él, la lleva a cada
estado y la fotografía. Así las capturas no enseñan ni la cuenta de nadie ni
canales reales.

Todo pasa fuera de la pantalla: la ventana se coloca a la derecha del último
monitor y se le pide su dibujo a Windows (PrintWindow), con las barras del vídeo
compuestas encima, porque son ventanas aparte y translúcidas.

El vídeo de las publicadas es «Earth from Orbit 2014», de la NASA (dominio
público, GSFC_20150420_Orbit_m11858_2014). Necesita ffmpeg en el PATH y un VLC
de 64 bits allí donde lo busca el programa (vendor\\vlc, PIEDRASONIC_VLC_DIR o
el instalado). Solo Windows.
"""
import base64
import ctypes
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from ctypes import wintypes
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PIL import Image

APP = os.path.dirname(os.path.abspath(__file__))
SALIDA = os.path.join(os.path.dirname(APP), "docs", "screenshots")
TAMANO = (1760, 780)                # la ventana de las capturas
USUARIO, CLAVE = "demo", "demo"
TROZO = 2                           # segundos de cada trozo HLS
TROZOS = 15                         # trozos de cada vídeo: 30 s que se repiten
DIRECTO_MIN = 10                    # lo que dura la lista de un directo
ESPERA_VIDEO = 25                   # segundos que se le dan a VLC para arrancar

# (id, nombre, canales); cada canal es (id, nombre, tiene catch-up).
CATEGORIAS = [
    ("1", "Noticias", [(101, "Actualidad 24", False), (102, "Mundo Hoy", True),
                       (103, "Economía Directo", False),
                       (104, "Tiempo y Tráfico", False),
                       (105, "Noticias Locales", False)]),
    ("2", "Deportes", [(201, "Pista Central", True), (202, "Motor y Ruedas", False),
                       (203, "Fútbol Base", False), (204, "Tenis Directo", False),
                       (205, "Aventura", False)]),
    ("3", "Cine", [(301, "Butaca Uno", False), (302, "Cine Clásico", False),
                   (303, "Sala Estreno", False), (304, "Cine Negro", False)]),
    ("4", "Series", [(401, "Serie Total", False), (402, "Maratón", False),
                     (403, "Comedia", False), (404, "Misterio", False)]),
    ("5", "Documentales", [(501, "Planeta Azul", False),
                           (502, "Naturaleza Viva", False),
                           (503, "Historia Abierta", True),
                           (504, "Ciencia a Fondo", False),
                           (505, "Grandes Viajes", False),
                           (506, "Mar y Montaña", False),
                           (507, "Arte y Museos", False),
                           (508, "Vida Salvaje", False)]),
    ("6", "Música", [(601, "Ritmo 80", False), (602, "Acústico", False),
                     (603, "Clásica", False), (604, "Jazz Club", False)]),
    ("7", "Infantil", [(701, "Dibujos", False), (702, "Pequeñecos", False),
                       (703, "Cuentos", False)]),
]
TOTAL = sum(len(canales) for _, _, canales in CATEGORIAS)

# Lo que echa cada canal, para la guía: el primero es el de ahora.
GUIA = {
    501: ("La Tierra de noche", "Volcanes de Islandia", "El arrecife",
          "Desiertos vivos", "La ruta de las ballenas", "Glaciares"),
    102: ("Resumen de la mañana", "Informativo de mediodía", "El tiempo",
          "Crónica internacional", "Debate", "Última hora"),
    503: ("El Sáhara verde", "Ciudades perdidas", "La ruta de la seda",
          "Navegantes", "El siglo de las luces", "Archivo abierto"),
}
GUIA_OTROS = ("Programa en emisión", "A continuación")

# nombre: (segundo en que empieza el trozo del vídeo, segundos que dura)
VIDEOS = {"noche": (175.5, 7), "nubes": (52.5, 4)}
VIDEO_DE = {503: "nubes"}           # los demás canales echan el primero

FAVORITOS = ["102", "104", "501", "503", "505", "201", "202", "302", "304", "604"]
GRUPOS = [{"name": "Para cada día", "channels": ["102", "104"]},
          {"name": "Documentales", "channels": ["501", "503", "505"]},
          {"name": "Fin de semana", "channels": ["201", "202"]},
          {"name": "Noche de cine", "channels": ["302", "304"]}]

_U = ctypes.windll.user32
_G = ctypes.windll.gdi32
_GA_ROOT = 2
_PW_CLIENTE_ENTERO = 3              # PW_CLIENTONLY | PW_RENDERFULLCONTENT
_SM_XVIRTUALSCREEN, _SM_CXVIRTUALSCREEN = 76, 78


# ---- el vídeo -------------------------------------------------------------
def haz_videos(origen, carpeta):
    """Cada entrada de VIDEOS, frenada hasta llenar los trozos y en HLS. La
    pista de audio es silencio: VLC la abre como la de un canal, pero no suena
    nada mientras se hacen fotos."""
    total = TROZO * TROZOS
    for nombre, (inicio, dura) in VIDEOS.items():
        d = os.path.join(carpeta, nombre)
        os.makedirs(d)
        fps_trozo = str(25 * TROZO)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y",
             "-ss", str(inicio), "-t", str(dura), "-i", origen,
             "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
             "-map", "0:v", "-map", "1:a",
             "-vf", f"setpts=PTS*{total / dura:.4f},fps=25", "-t", str(total),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
             "-pix_fmt", "yuv420p", "-g", fps_trozo, "-keyint_min", fps_trozo,
             "-sc_threshold", "0", "-c:a", "aac", "-b:a", "64k",
             "-f", "hls", "-hls_time", str(TROZO), "-hls_list_size", "0",
             "-hls_segment_filename", os.path.join(d, "%d.ts"),
             os.path.join(d, "ffmpeg.m3u8")],
            check=True)


def lista_hls(video, minutos):
    """Lista HLS de `minutos` que repite en bucle los trozos de `video`.

    Se da como grabación cerrada (#EXT-X-ENDLIST) también para los directos:
    VLC la pone desde el principio y no se queda esperando trozos nuevos, que
    este panel no fabrica."""
    lineas = ["#EXTM3U", "#EXT-X-VERSION:3", f"#EXT-X-TARGETDURATION:{TROZO}",
              "#EXT-X-MEDIA-SEQUENCE:0", "#EXT-X-PLAYLIST-TYPE:VOD"]
    for i in range(int(minutos * 60 / TROZO)):
        if i and i % TROZOS == 0:
            lineas.append("#EXT-X-DISCONTINUITY")
        lineas += [f"#EXTINF:{TROZO:.3f},", f"/hls/{video}/{i % TROZOS}.ts"]
    lineas.append("#EXT-X-ENDLIST")
    return "\n".join(lineas) + "\n"


# ---- el panel -------------------------------------------------------------
def guia(sid):
    inicio = datetime.now().replace(minute=0, second=0, microsecond=0)
    fmt = "%Y-%m-%d %H:%M:%S"
    return [{"title": base64.b64encode(t.encode()).decode(), "description": "",
             "start": (inicio + timedelta(hours=i)).strftime(fmt),
             "end": (inicio + timedelta(hours=i + 1)).strftime(fmt)}
            for i, t in enumerate(GUIA.get(sid, GUIA_OTROS))]


def api(q):
    """La respuesta de player_api.php a la acción que se pida."""
    accion = q.get("action")
    if not accion:
        return {"user_info": {"username": USUARIO, "auth": 1, "status": "Active"},
                "server_info": {}}
    if accion == "get_live_categories":
        return [{"category_id": cid, "category_name": nombre, "parent_id": 0}
                for cid, nombre, _ in CATEGORIAS]
    if accion == "get_live_streams":
        pedida = q.get("category_id")
        return [{"num": sid, "name": nombre, "stream_type": "live",
                 "stream_id": sid, "stream_icon": "", "epg_channel_id": "",
                 "category_id": cid, "tv_archive": int(archivo),
                 "tv_archive_duration": 7 if archivo else 0}
                for cid, _, canales in CATEGORIAS if pedida in (None, "", cid)
                for sid, nombre, archivo in canales]
    if accion == "get_short_epg":
        return {"epg_listings": guia(int(q.get("stream_id", 0)))}
    return []


class Panel(BaseHTTPRequestHandler):
    """Lo justo de un panel Xtream: cuenta, categorías, canales, guía y vídeo."""

    protocol_version = "HTTP/1.1"
    videos = None                   # carpeta de los trozos; la pone main()

    def log_message(self, *a):
        pass

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        partes = url.path.strip("/").split("/")
        if partes[-1] == "player_api.php":
            q = dict(urllib.parse.parse_qsl(url.query))
            return self._manda(json.dumps(api(q)).encode(), "application/json")
        if partes[0] in ("live", "timeshift"):
            # /live/u/p/ID.m3u8 y /timeshift/u/p/MINUTOS/INICIO/ID.m3u8
            sid = int(partes[-1].split(".")[0])
            minutos = DIRECTO_MIN if partes[0] == "live" else int(partes[3])
            cuerpo = lista_hls(VIDEO_DE.get(sid, "noche"), minutos)
            return self._manda(cuerpo.encode(), "application/vnd.apple.mpegurl")
        if partes[0] == "hls" and len(partes) == 3:
            ruta = os.path.join(self.videos, partes[1], partes[2])
            if os.path.isfile(ruta):
                with open(ruta, "rb") as f:
                    return self._manda(f.read(), "video/mp2t")
        self._manda(b"", "text/plain", 404)

    def _manda(self, cuerpo, tipo, codigo=200):
        try:
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            # VLC cuelga a medio trozo al cambiar de canal: es lo normal.
            pass


# ---- la ventana -----------------------------------------------------------
def prepara_app(datos):
    """Importa el programa con todos sus ficheros de datos en `datos`."""
    import settings
    settings.DATA_DIR = settings.APP_DIR = datos
    settings.CONFIG_PATH = os.path.join(datos, "config.json")
    import iptv_player as app
    app.APP_DIR = datos
    app.CACHE_PATH = os.path.join(datos, "cache.json")
    return settings, app


def corre(w, seg):
    fin = time.time() + seg
    while time.time() < fin:
        w.update()
        time.sleep(0.02)


def espera(w, cond, seg, que):
    fin = time.time() + seg
    while time.time() < fin:
        w.update()
        if cond():
            return
        time.sleep(0.05)
    raise RuntimeError(f"no ha llegado {que} en {seg} s")


def espera_video(a):
    """Hasta que VLC lleve un par de segundos poniendo lo último que se pidió."""
    corre(a, 1.0)
    espera(a, lambda: a.player.mp.is_playing() and a.player.mp.get_time() > 2000,
           ESPERA_VIDEO, "el vídeo")


def _hwnd(w):
    return _U.GetAncestor(w.winfo_id(), _GA_ROOT)


def _dibujo(w):
    """Lo que hay dibujado en la ventana, sin su marco, esté o no a la vista."""
    hwnd = _hwnd(w)
    r = wintypes.RECT()
    _U.GetClientRect(hwnd, ctypes.byref(r))
    ancho, alto = r.right, r.bottom
    pantalla = _U.GetDC(None)
    dc = _G.CreateCompatibleDC(pantalla)
    mapa = _G.CreateCompatibleBitmap(pantalla, ancho, alto)
    antes = _G.SelectObject(dc, mapa)
    try:
        if not _U.PrintWindow(hwnd, dc, _PW_CLIENTE_ENTERO):
            raise RuntimeError("Windows no ha dado el dibujo de la ventana")
        # BITMAPINFOHEADER: 32 bits por punto y las filas de arriba abajo.
        cabecera = struct.pack("<IiiHHIIiiII", 40, ancho, -alto, 1, 32, 0, 0, 0, 0, 0, 0)
        datos = ctypes.create_string_buffer(ancho * alto * 4)
        _G.SelectObject(dc, antes)
        _G.GetDIBits(dc, mapa, 0, alto, datos, ctypes.create_string_buffer(cabecera), 0)
    finally:
        _G.DeleteObject(mapa)
        _G.DeleteDC(dc)
        _U.ReleaseDC(None, pantalla)
    return Image.frombuffer("RGB", (ancho, alto), datos, "raw", "BGRX", 0, 1)


def _franjas_negras(a, img):
    """Pinta de negro lo que el vídeo deja libre en su hueco.

    Ahí asoma la ventana madre de VLC, y PrintWindow la da a medio pintar."""
    salida = []
    clase = ctypes.create_unicode_buffer(64)

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def mira(hwnd, _):
        _U.GetClassNameW(wintypes.HWND(hwnd), clase, len(clase))
        if clase.value.startswith("VLC video output"):
            salida.append(hwnd)
        return True

    _U.EnumChildWindows(wintypes.HWND(_hwnd(a)), mira, 0)
    if not salida:
        return
    r = wintypes.RECT()
    _U.GetWindowRect(wintypes.HWND(salida[-1]), ctypes.byref(r))
    x0, y0 = a.winfo_rootx(), a.winfo_rooty()
    dentro = (r.left - x0, r.top - y0, r.right - x0, r.bottom - y0)
    video = a.player.video
    x, y = video.winfo_rootx() - x0, video.winfo_rooty() - y0
    imagen = img.crop(dentro)
    img.paste((0, 0, 0), (x, y, x + video.winfo_width(), y + video.winfo_height()))
    img.paste(imagen, dentro[:2])


def foto(a, nombre):
    """La ventana con las barras del vídeo encima, como se ven en pantalla."""
    a.update()
    img = _dibujo(a)
    _franjas_negras(a, img)
    for barra in (a.player.top, a.player.bottom):
        x, y = barra.winfo_rootx() - a.winfo_rootx(), barra.winfo_rooty() - a.winfo_rooty()
        if 0 <= x < img.width and 0 <= y < img.height:
            capa = _dibujo(barra)
            opaca = Image.new("L", capa.size, round(255 * barra.attributes("-alpha")))
            img.paste(capa, (x, y), opaca)
    ruta = os.path.join(SALIDA, nombre)
    img.save(ruta, optimize=True)
    print("   %-26s %dx%d" % (nombre, img.width, img.height), flush=True)


def fotos(settings, app, url):
    """Un canal en directo, los favoritos por grupos y el cuadrante de catch-up."""
    fuera = _U.GetSystemMetrics(_SM_XVIRTUALSCREEN) + _U.GetSystemMetrics(_SM_CXVIRTUALSCREEN)
    settings.save_config({"server": url, "username": USUARIO, "password": CLAVE,
                          "window_geometry": "%dx%d+%d+60" % (*TAMANO, fuera + 200),
                          "volume": 70, "favorites": FAVORITOS,
                          "favorite_groups": GRUPOS})
    # El programa no deja que la ventana se quede fuera de la pantalla.
    app.LiveApp._geometria_visible = lambda self, geometria, *_: geometria
    a = app.LiveApp()
    espera(a, lambda: len(a.all_streams) >= TOTAL, 30, "la lista de canales")
    # Las barras del vídeo solo salen con el ratón encima: se le dice que lo está.
    a.player._pointer_over = lambda: True

    a.select_key("5")
    a.tree.selection_set("501")
    a.tree.see("501")
    espera_video(a)
    corre(a, 2.0)
    foto(a, "01-live.png")

    a.select_key("fav")
    a.tree.selection_set("503")
    espera_video(a)
    corre(a, 2.0)
    foto(a, "02-favourites.png")

    a._catch_abre()
    a._catch_modo_var.set(True)
    a._catch_modo_cambia()
    corre(a, 0.5)
    libres = [m for _, m, hay in a._catch_celdas if hay]
    dia = sorted({m.date() for m in libres})[-3]
    franja = [m for m in libres if m.date() == dia and m.hour in (20, 22)]
    a._catch_clic(franja[0])
    a._catch_clic(franja[1])
    corre(a, 1.5)
    foto(a, "03-catch-up.png")
    a._on_close()


def main():
    if not sys.platform.startswith("win"):
        sys.exit("Las capturas salen de la ventana de Windows: solo va en Windows.")
    if len(sys.argv) != 2 or not os.path.isfile(sys.argv[1]):
        sys.exit("Falta el vídeo de las capturas: python make_capturas.py video.mp4")
    origen = os.path.abspath(sys.argv[1])
    if not shutil.which("ffmpeg"):
        sys.exit("Hace falta ffmpeg en el PATH para preparar el vídeo de las capturas.")
    tmp = tempfile.mkdtemp(prefix="piedrasonic-capturas-")
    srv = None
    try:
        datos = os.path.join(tmp, "datos")
        os.makedirs(datos)
        os.chdir(datos)             # lo que se escriba sin ruta, que caiga aquí
        settings, app = prepara_app(datos)
        import player
        if not player.VLC_OK:
            sys.exit("Sin VLC de 64 bits no hay vídeo que fotografiar.\n"
                     + (player.VLC_HINT or str(player.VLC_ERR)))
        print("Preparando el vídeo…", flush=True)
        os.makedirs(SALIDA, exist_ok=True)
        Panel.videos = os.path.join(tmp, "videos")
        haz_videos(origen, Panel.videos)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Panel)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        print("Capturas:")
        fotos(settings, app, "http://127.0.0.1:%d" % srv.server_address[1])
    finally:
        if srv is not None:
            srv.shutdown()
        os.chdir(APP)
        try:
            shutil.rmtree(tmp)
        except OSError as e:
            print(f"No se ha podido borrar la carpeta temporal {tmp}: {e}")


if __name__ == "__main__":
    main()
