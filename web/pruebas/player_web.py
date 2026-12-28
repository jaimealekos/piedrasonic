"""Prueba del reproductor web: enlace Ver, página, stream con Range y estado.

Sin red exterior, con ffmpeg: fabrica un TS pequeño en una carpeta temporal,
levanta el servidor de verdad en 127.0.0.1 y comprueba:

    1. el enlace Ver en Grabaciones (y que no salga en .part ni .srt)
    2. la página en preparación, con sus data-* y el refresco sin JS
    3. el sondeo de /api/player hasta «listo»
    4. la página ya lista, con <video> y sin data-player
    5. /grabaciones/stream: inline, video/mp4, Range 206 y 416
    6. límites de ruta y ficheros rechazados en las tres rutas
    7. el error de preparación, su alerta y Reintentar
    8. sin sesión: redirección en páginas y 401 JSON en /api/player
    9. sin reproductor en deps: 503 en las tres rutas nuevas

Uso:
    python3 pruebas/player_web.py
"""
import http.cookiejar
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from psr.config import Config  # noqa
from psr.registro import configurar  # noqa
from psr.reproductor import Preparador  # noqa
from psr.seguridad import Sesiones, hashear_contrasena  # noqa
from psr.web.servidor import Servidor  # noqa

USUARIO = "jefe"
CLAVE = "una-clave-larga-de-prueba"
BASE = os.path.join(AQUI, "grabado", "player_web")

mal = []


def comprueba(que, condicion, detalle=""):
    print("   %-62s %s%s" % (que, "bien" if condicion else "MAL",
                             "" if condicion else "  <- " + detalle))
    if not condicion:
        mal.append(que)


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Navegador:
    """Cliente HTTP con galletas; devuelve cuerpo binario y cabeceras."""

    def __init__(self, base):
        self.base = base
        self.abridor = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            _SinRedirecciones())

    def pide(self, ruta, datos=None, json_=False, cabeceras=None):
        cuerpo = urllib.parse.urlencode(datos).encode("utf-8") if datos is not None else None
        req = urllib.request.Request(self.base + ruta, data=cuerpo)
        if json_:
            req.add_header("Accept", "application/json")
        for k, v in (cabeceras or {}).items():
            req.add_header(k, v)
        try:
            r = self.abridor.open(req, timeout=20)
        except urllib.error.HTTPError as e:
            r = e
        codigo = r.status if hasattr(r, "status") else r.code
        return codigo, r.headers, r.read()

    def texto(self, ruta, datos=None, json_=False, cabeceras=None):
        codigo, cabeceras, cuerpo = self.pide(ruta, datos, json_, cabeceras)
        return codigo, cabeceras, cuerpo.decode("utf-8", "replace")


def arranca(deps):
    servidor = Servidor("127.0.0.1", 0, deps)
    threading.Thread(target=servidor.arrancar, daemon=True).start()
    fin = time.monotonic() + 5
    while servidor._httpd is None and time.monotonic() < fin:
        time.sleep(0.05)
    return servidor, "http://127.0.0.1:%d" % servidor._httpd.server_address[1]


def entrar(nav):
    nav.pide("/entrar", {"usuario": USUARIO, "clave": CLAVE})


def fabrica_ts(destino):
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc=size=320x180:rate=25:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-g", "25", "-b:v", "250k", "-c:a", "mp2", "-b:a", "64k",
        "-f", "mpegts", destino,
    ], check=True, timeout=60)


def espera_estado(nav, ruta, estados, plazo):
    limite = time.monotonic() + plazo
    ultimo = None
    while time.monotonic() < limite:
        codigo, _, cuerpo = nav.texto(ruta, json_=True)
        try:
            datos = json.loads(cuerpo)
        except ValueError:
            datos = None
        ultimo = (codigo, datos, cuerpo)
        if codigo == 200 and isinstance(datos, dict) and datos.get("estado") in estados:
            return codigo, datos, cuerpo
        time.sleep(0.05)
    return ultimo if ultimo else (None, None, "")


def prueba_enlaces(nav):
    print("\n--- 1. enlaces en Grabaciones")
    codigo, _, html = nav.texto("/grabaciones")
    comprueba("la página de grabaciones sale (200)", codigo == 200, str(codigo))
    enlace = 'href="/grabaciones/ver?f=Canal%20de%20pruebas.ts"'
    descarga = 'href="/grabaciones/descargar?f=Canal%20de%20pruebas.ts"'
    comprueba("está el enlace Ver con la ruta codificada", enlace in html)
    if enlace in html and descarga in html:
        i_ver = html.index(enlace)
        i_desc = html.index(descarga)
        comprueba("Ver va antes que Descargar y dice «Ver»",
                  i_ver < i_desc and "Ver</a>" in html[i_ver:i_desc],
                  "%d %d" % (i_ver, i_desc))
    else:
        comprueba("Ver va antes que Descargar y dice «Ver»", False)
    comprueba("enlace codificado para la subcarpeta",
              'href="/grabaciones/ver?f=sub%2Fotro.ts"' in html)
    comprueba("no hay Ver para el .part ni para el .srt suelto",
              "ver?f=d-vivo.part" not in html and "ver?f=suelto.srt" not in html)
    comprueba("siguen los enlaces de Descargar y Borrar",
              descarga in html and 'action="/grabaciones/borrar"' in html)


def prueba_ver_y_api(nav, cfg):
    print("\n--- 2. página en preparación")
    ruta_ver = "/grabaciones/ver?f=Canal%20de%20pruebas.ts"
    codigo, _, html = nav.texto(ruta_ver)
    comprueba("la página sale (200) con el nombre en <h1>",
              codigo == 200 and "<h1>Canal de pruebas.ts</h1>" in html, str(codigo))
    comprueba("cabecera con enlace a /grabaciones",
              'class="volver" href="/grabaciones"' in html)
    comprueba("tarjeta de preparación con data-player y su fichero",
              "data-player" in html
              and 'data-player-f="Canal de pruebas.ts"' in html
              and 'data-player-calidad="baja"' in html)
    m = re.search(r'data-player-clave="([0-9a-f]{24})"', html)
    comprueba("data-player-clave de 24 hex", bool(m))
    comprueba("texto, porcentaje y barra de progreso",
              "data-player-texto" in html and "data-player-pct" in html
              and "data-player-barra" in html)
    comprueba("sin JS: meta refresh de 2 segundos",
              '<noscript><meta http-equiv="refresh" content="2"></noscript>' in html)

    print("\n--- 3. /api/player hasta listo")
    ruta_api = "/api/player?f=Canal%20de%20pruebas.ts"
    limite = time.monotonic() + 20
    listo = None
    todas_bien = True
    while time.monotonic() < limite:
        codigo, _, cuerpo = nav.texto(ruta_api, json_=True)
        try:
            datos = json.loads(cuerpo)
        except ValueError:
            datos = None
        if (codigo != 200 or not isinstance(datos, dict)
                or set(datos.keys()) != {"clave", "estado", "progreso", "error"}
                or not re.fullmatch(r"[0-9a-f]{24}", str(datos.get("clave", "")))
                or not isinstance(datos.get("progreso"), int)
                or not 0 <= datos["progreso"] <= 100
                or datos.get("error") is not None):
            todas_bien = False
            comprueba("respuesta 200 con claves, clave, progreso y error exactos",
                      False, "%s %s" % (codigo, cuerpo))
            break
        if datos["estado"] == "listo":
            listo = datos
            break
        if datos["estado"] == "error":
            comprueba("la preparación no acaba en error", False, cuerpo)
            break
        time.sleep(0.05)
    comprueba("todas las respuestas 200 con ecos exactos", todas_bien)
    comprueba("llega a listo en plazo", listo is not None)
    if listo:
        comprueba("listo con progreso 100", listo["progreso"] == 100, str(listo))
    return listo["clave"] if listo else None


def prueba_lista_y_stream(nav, cfg, clave):
    print("\n--- 4. página ya lista (baja)")
    ruta_ver = "/grabaciones/ver?f=Canal%20de%20pruebas.ts"
    codigo, _, html = nav.texto(ruta_ver)
    comprueba("la página lista sale (200)", codigo == 200, str(codigo))
    comprueba("hay <video class=player-video controls playsinline>",
              "<video" in html and 'class="player-video"' in html
              and " controls" in html and "playsinline" in html)
    comprueba("src del stream de baja",
              'src="/grabaciones/stream?f=Canal%20de%20pruebas.ts&amp;calidad=baja"' in html)
    comprueba("sin data-player en la página lista", "data-player" not in html)
    comprueba("selector Ver en: Baja activo y Media presente",
              "Ver en:" in html and ">Baja</a>" in html and ">Media</a>" in html
              and re.search(r'calidad=baja"[^>]*aria-current="true"[^>]*>Baja<', html) is not None)
    comprueba("tarjeta de descargas presente", "data-descargas" in html)
    orig = 'href="/grabaciones/descargar?f=Canal%20de%20pruebas.ts">1 · Descargar original</a>'
    baja = ('data-calidad="baja" '
            'href="/grabaciones/stream?f=Canal%20de%20pruebas.ts&amp;calidad=baja&amp;descargar=1" '
            'download>2 · Descargar baja calidad</a>')
    media = ('data-calidad="media" '
             'href="/grabaciones/ver?f=Canal%20de%20pruebas.ts&amp;calidad=media">'
             '3 · Comprimir a media calidad</a>')
    comprueba("tres opciones en orden: original, baja y comprimir media",
              orig in html and baja in html and media in html
              and html.index("1 · Descargar original") < html.index("2 · Descargar baja calidad")
              < html.index("3 · Comprimir a media calidad"),
              "orig=%s baja=%s media=%s" % (orig in html, baja in html, media in html))
    mp4_baja = cfg.player_dir / ("v2-%s.mp4" % clave)
    existe_mp4 = mp4_baja.is_file()
    comprueba("el MP4 de caché baja existe", existe_mp4, str(mp4_baja))
    if existe_mp4:
        mtime = mp4_baja.stat().st_mtime_ns
        nav.texto(ruta_ver)
        comprueba("recargar la página no cambia el mtime del MP4",
                  mp4_baja.is_file() and mp4_baja.stat().st_mtime_ns == mtime)
    else:
        comprueba("recargar la página no cambia el mtime del MP4", False,
                  "no existe %s" % mp4_baja)

    print("\n--- 4b. calidad media")
    ruta_media = ruta_ver + "&calidad=media"
    codigo, _, html = nav.texto(ruta_media)
    comprueba("media en preparación: 200 con data-player y calidad media",
              codigo == 200 and "data-player" in html
              and 'data-player-calidad="media"' in html, str(codigo))
    ruta_api_media = "/api/player?f=Canal%20de%20pruebas.ts&calidad=media"
    limite = time.monotonic() + 20
    listo_media = None
    media_bien = True
    while time.monotonic() < limite:
        codigo, _, cuerpo = nav.texto(ruta_api_media, json_=True)
        try:
            datos = json.loads(cuerpo)
        except ValueError:
            datos = None
        if (codigo != 200 or not isinstance(datos, dict)
                or set(datos.keys()) != {"clave", "estado", "progreso", "error"}
                or datos.get("clave") != clave
                or not isinstance(datos.get("progreso"), int)
                or not 0 <= datos["progreso"] <= 100
                or datos.get("error") is not None):
            media_bien = False
            comprueba("media: respuestas 200 con ecos exactos", False,
                      "%s %s" % (codigo, cuerpo))
            break
        if datos["estado"] == "listo":
            listo_media = datos
            break
        if datos["estado"] == "error":
            comprueba("media: la preparación no acaba en error", False, cuerpo)
            break
        time.sleep(0.05)
    comprueba("media: todas las respuestas 200 con ecos exactos", media_bien)
    comprueba("media llega a listo en plazo", listo_media is not None)
    media_mp4 = cfg.player_dir / ("media-v1-%s.mp4" % clave)
    comprueba("existe media-v1 y es distinto del v2",
              media_mp4.is_file() and mp4_baja.is_file()
              and media_mp4.name != mp4_baja.name, str(media_mp4))
    codigo, _, html = nav.texto(ruta_media)
    comprueba("media lista muestra <video> con calidad=media",
              codigo == 200
              and 'src="/grabaciones/stream?f=Canal%20de%20pruebas.ts&amp;calidad=media"' in html
              and "data-player" not in html, str(codigo))
    comprueba("con ambas listas: Descargar baja y media con descargar=1",
              "2 · Descargar baja calidad" in html
              and "3 · Descargar media calidad" in html
              and ('data-calidad="baja" '
                   'href="/grabaciones/stream?f=Canal%20de%20pruebas.ts&amp;calidad=baja&amp;descargar=1"'
                   in html)
              and ('data-calidad="media" '
                   'href="/grabaciones/stream?f=Canal%20de%20pruebas.ts&amp;calidad=media&amp;descargar=1"'
                   in html))
    comprueba("el v2 sigue existiendo tras preparar media", mp4_baja.is_file())

    print("\n--- 5. /grabaciones/stream con Range")
    ruta_stream = "/grabaciones/stream?f=Canal%20de%20pruebas.ts&calidad=baja"
    total = mp4_baja.stat().st_size if existe_mp4 else 0
    codigo, cab, cuerpo = nav.pide(ruta_stream)
    comprueba("200 con video/mp4", codigo == 200 and
              cab.get("Content-Type") == "video/mp4",
              "%s %s" % (codigo, cab.get("Content-Type")))
    comprueba("Content-Disposition empieza por inline;",
              (cab.get("Content-Disposition") or "").startswith("inline;"),
              str(cab.get("Content-Disposition")))
    comprueba("Accept-Ranges: bytes", cab.get("Accept-Ranges") == "bytes")
    comprueba("Content-Length igual al MP4 y cuerpo completo",
              cab.get("Content-Length") == str(total) and len(cuerpo) == total,
              "%s %d %d" % (cab.get("Content-Length"), len(cuerpo), total))
    comprueba("el MP4 empieza por ftyp", cuerpo[4:8] == b"ftyp", repr(cuerpo[4:8]))
    codigo, cab, parcial = nav.pide(ruta_stream, cabeceras={"Range": "bytes=0-99"})
    comprueba("Range 0-99 da 206 con Content-Range y 100 bytes iguales",
              codigo == 206 and cab.get("Content-Range") == "bytes 0-99/%d" % total
              and len(parcial) == 100 and parcial == cuerpo[:100],
              "%s %s %d" % (codigo, cab.get("Content-Range"), len(parcial)))
    codigo, _, _ = nav.pide(ruta_stream, cabeceras={"Range": "bytes=999999999-"})
    comprueba("Range fuera de tamaño da 416", codigo == 416, str(codigo))
    codigo, cab, _ = nav.pide(ruta_stream + "&descargar=1")
    cd = cab.get("Content-Disposition") or ""
    comprueba("descargar=1 da attachment con nombre (baja).mp4",
              codigo == 200 and cd.startswith("attachment;")
              and re.search(r'filename="[^"]*\(baja\)\.mp4"', cd) is not None, cd)
    ruta_stream_media = "/grabaciones/stream?f=Canal%20de%20pruebas.ts&calidad=media"
    total_media = media_mp4.stat().st_size if media_mp4.is_file() else 0
    codigo, cab, cuerpo = nav.pide(ruta_stream_media)
    comprueba("stream media sirve el tamaño de media-v1",
              codigo == 200 and cab.get("Content-Type") == "video/mp4"
              and cab.get("Content-Length") == str(total_media)
              and len(cuerpo) == total_media,
              "%s %s %d %d" % (codigo, cab.get("Content-Length"), len(cuerpo), total_media))

def prueba_limites(nav):
    print("\n--- 6. límites en las tres rutas")
    rutas = {
        "stream": "/grabaciones/stream?f=",
        "ver": "/grabaciones/ver?f=",
        "api": "/api/player?f=",
    }
    casos = [
        ("../fuera.ts", 400),
        ("/etc/passwd", 400),
        ("no-existe.ts", 404),
        ("d-vivo.part", 409),
        ("suelto.srt", 400),
    ]
    for nombre, prefijo in rutas.items():
        for valor, esperado in casos:
            codigo, _, cuerpo = nav.texto(prefijo + urllib.parse.quote(valor, safe=""))
            comprueba("%s %s -> %d" % (nombre, valor, esperado),
                      codigo == esperado, "%s %s" % (codigo, cuerpo[:100]))
    for valor, esperado in [("", 400), ("../fuera.ts", 400),
                            ("no-existe.ts", 404), ("d-vivo.part", 409),
                            ("suelto.srt", 400)]:
        codigo, _, cuerpo = nav.texto("/api/player?f=" + urllib.parse.quote(valor, safe=""),
                                      json_=True)
        try:
            datos = json.loads(cuerpo)
        except ValueError:
            datos = None
        comprueba("/api/player f=%r -> %d JSON con error" % (valor, esperado),
                  codigo == esperado and isinstance(datos, dict)
                  and set(datos.keys()) == {"error"} and bool(datos["error"]),
                  "%s %s" % (codigo, cuerpo[:120]))
    for nombre, prefijo in rutas.items():
        ruta = (prefijo + urllib.parse.quote("Canal de pruebas.ts", safe="")
                + "&calidad=alta")
        codigo, _, cuerpo = nav.texto(ruta, json_=(nombre == "api"))
        datos = None
        if nombre == "api":
            try:
                datos = json.loads(cuerpo)
            except ValueError:
                datos = None
        comprueba("%s calidad=alta -> 400" % nombre,
                  codigo == 400 and (nombre != "api" or (
                      isinstance(datos, dict) and datos.get("error") == "calidad desconocida: alta")),
                  "%s %s" % (codigo, cuerpo[:120]))
    codigo, _, cuerpo = nav.texto(
        "/grabaciones/stream?f=Canal%20de%20pruebas.ts&calidad=alta", json_=True)
    try:
        datos = json.loads(cuerpo)
    except ValueError:
        datos = None
    comprueba("stream con Accept JSON: calidad inválida da JSON 400",
              codigo == 400 and isinstance(datos, dict)
              and datos.get("error") == "calidad desconocida: alta",
              "%s %s" % (codigo, cuerpo[:120]))
    for nombre, prefijo in rutas.items():
        ruta = (prefijo + urllib.parse.quote("no-existe.ts", safe="")
                + "&calidad=alta")
        codigo, _, _ = nav.texto(ruta, json_=(nombre == "api"))
        comprueba("%s valida f antes que calidad (404)" % nombre,
                  codigo == 404, str(codigo))


def prueba_error(nav, cfg):
    print("\n--- 7. error de preparación y Reintentar")
    (cfg.grabaciones_dir / "roto.ts").write_bytes(b"no es un video")
    ruta_ver = "/grabaciones/ver?f=roto.ts"
    codigo, _, html = nav.texto(ruta_ver)
    comprueba("ver?f=roto.ts da 200 con data-player",
              codigo == 200 and "data-player" in html, str(codigo))
    codigo, datos, cuerpo = espera_estado(
        nav, "/api/player?f=roto.ts", ("error",), 15)
    comprueba("el sondeo llega a error con motivo no vacío",
              codigo == 200 and isinstance(datos, dict)
              and datos.get("estado") == "error" and bool(datos.get("error")),
              "%s %s" % (codigo, cuerpo[:160]))
    clave = datos.get("clave") if isinstance(datos, dict) else None
    codigo, _, html = nav.texto(ruta_ver)
    comprueba("sin reintentar: alerta, Reintentar y sin reproductor",
              codigo == 200 and "No se pudo preparar el vídeo:" in html
              and "Reintentar" in html and 'name="reintentar"' in html
              and "data-player" not in html and "<video" not in html,
              str(codigo))
    comprueba("el error mantiene descargas con las tres opciones",
              "data-descargas" in html and "1 · Descargar original" in html
              and "2 · Reintentar baja calidad" in html
              and "3 · Comprimir a media calidad" in html
              and "calidad=baja&amp;reintentar=1" in html)
    part = list(cfg.player_dir.glob("*.part"))
    comprueba("no queda ningún .part en la caché", part == [], str(part))
    comprueba("no queda el v2-<clave>.mp4 de roto.ts",
              clave is not None
              and not (cfg.player_dir / ("v2-%s.mp4" % clave)).exists())
    codigo, _, html = nav.texto(ruta_ver + "&reintentar=1")
    comprueba("con reintentar=1 vuelve a empezar con data-player",
              codigo == 200 and "data-player" in html, str(codigo))
    espera_estado(nav, "/api/player?f=roto.ts", ("error",), 15)


def prueba_sin_sesion(base_url):
    print("\n--- 8. sin sesión")
    nav = Navegador(base_url)
    for ruta in ("/grabaciones/ver?f=Canal%20de%20pruebas.ts",
                 "/grabaciones/stream?f=Canal%20de%20pruebas.ts"):
        codigo, cab, _ = nav.pide(ruta)
        comprueba("%s redirige a /entrar" % ruta.split("?")[0],
                  codigo == 302 and cab.get("Location") == "/entrar",
                  "%s %s" % (codigo, cab.get("Location")))
    codigo, _, cuerpo = nav.texto("/api/player?f=Canal%20de%20pruebas.ts", json_=True)
    try:
        datos = json.loads(cuerpo)
    except ValueError:
        datos = None
    comprueba("/api/player sin sesión da 401 JSON «sin sesión»",
              codigo == 401 and datos == {"error": "sin sesión"},
              "%s %s" % (codigo, cuerpo[:120]))


def prueba_sin_reproductor(cfg, sesiones, log):
    print("\n--- 9. sin reproductor en deps")
    deps = {"config": cfg, "sesiones": sesiones, "log": log}
    servidor, base_url = arranca(deps)
    try:
        nav = Navegador(base_url)
        entrar(nav)
        codigo, _, html = nav.texto("/grabaciones")
        comprueba("sin reproductor, Grabaciones sigue saliendo con Ver",
                  codigo == 200 and "ver?f=Canal%20de%20pruebas.ts" in html,
                  str(codigo))
        codigo, _, _ = nav.texto("/grabaciones/ver?f=Canal%20de%20pruebas.ts")
        comprueba("/grabaciones/ver da 503", codigo == 503, str(codigo))
        codigo, _, _ = nav.texto("/grabaciones/stream?f=Canal%20de%20pruebas.ts")
        comprueba("/grabaciones/stream da 503", codigo == 503, str(codigo))
        codigo, _, cuerpo = nav.texto("/api/player?f=Canal%20de%20pruebas.ts",
                                      json_=True)
        try:
            datos = json.loads(cuerpo)
        except ValueError:
            datos = None
        comprueba("/api/player da 503 JSON con error",
                  codigo == 503 and isinstance(datos, dict)
                  and bool(datos.get("error")), "%s %s" % (codigo, cuerpo[:120]))
    finally:
        servidor.parar()


def corre():
    if os.path.isdir(BASE):
        shutil.rmtree(BASE)
    os.makedirs(BASE)
    carpeta = os.path.join(BASE, "grabaciones")
    os.makedirs(carpeta)
    servidor = None
    preparador = None
    try:
        fabrica_ts(os.path.join(carpeta, "Canal de pruebas.ts"))
        os.makedirs(os.path.join(carpeta, "sub"))
        shutil.copyfile(os.path.join(carpeta, "Canal de pruebas.ts"),
                        os.path.join(carpeta, "sub", "otro.ts"))
        with open(os.path.join(carpeta, "d-vivo.part"), "wb") as f:
            f.write(b"en curso")
        with open(os.path.join(carpeta, "suelto.srt"), "w", encoding="utf-8") as f:
            f.write("1\n00:00:00,000 --> 00:00:01,000\nhola\n")
        with open(os.path.join(carpeta, "notas.txt"), "w", encoding="utf-8") as f:
            f.write("notas")

        cfg = Config(os.path.join(BASE, "datos"))
        log = configurar(cfg.registro_path)
        log.setLevel("ERROR")
        cfg.set("carpeta_grabaciones", carpeta)
        cfg.aplicar_carpeta_grabaciones()
        cfg.set("admin", {"usuario": USUARIO, **hashear_contrasena(CLAVE)})
        cfg.guardar()
        sesiones = Sesiones(cfg.sesiones_path, duracion_dias=cfg.get("cookie_dias", 365))
        preparador = Preparador(cfg.player_dir, log)
        deps = {"config": cfg, "sesiones": sesiones, "log": log,
                "reproductor": preparador}
        servidor, base_url = arranca(deps)
        nav = Navegador(base_url)
        entrar(nav)

        print("\n=== player-web ===")
        prueba_enlaces(nav)
        clave = prueba_ver_y_api(nav, cfg)
        prueba_lista_y_stream(nav, cfg, clave)
        prueba_limites(nav)
        prueba_error(nav, cfg)
        prueba_sin_sesion(base_url)
        prueba_sin_reproductor(cfg, sesiones, log)
    finally:
        if preparador is not None:
            preparador.parar()
        if servidor is not None:
            servidor.parar()
        shutil.rmtree(BASE, ignore_errors=True)

    if mal:
        print("\n   MAL: %d comprobaciones" % len(mal))
        return False
    print("\n   BIEN: player-web")
    return True


if __name__ == "__main__":
    sys.exit(0 if corre() else 1)
