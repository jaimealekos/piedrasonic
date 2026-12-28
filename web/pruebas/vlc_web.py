"""Pruebas del módulo `vlc-web`.

Levanta el servidor de verdad sobre el catálogo falso del banco, sin red
externa: el panel solo se usa para construir la URL de redirección.

    python3 pruebas/vlc_web.py
"""
import http.cookiejar
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from pruebas.banco_web import USUARIO, CLAVE, montar, parrilla  # noqa
from psr.web import vistas  # noqa
from psr.web.servidor import Servidor  # noqa

PANEL = {
    "url": "https://panel.example",
    "usuario": "usuario-panel",
    "contrasena": "clave-panel-secreta",
    "user_agent": "VLC/3.0.20 LibVLC/3.0.20",
    "formato": "m3u8",
}
NOMBRE_CANAL = "MOVISTAR ESPAÑA 1"
LIVE_ESPERADA = ("https://panel.example/live/usuario-panel/"
                 "clave-panel-secreta/1001.m3u8")

mal = []


def comprueba(que, condicion, detalle=""):
    print("   %-58s %s%s" % (que, "bien" if condicion else "MAL",
                             "" if condicion else "  <- " + str(detalle)[:180]))
    if not condicion:
        mal.append(que)


class _SinRedirecciones(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Navegador:
    """Cliente HTTP con galletas; las redirecciones se miran, no se siguen."""

    def __init__(self, base):
        self.base = base
        self.abridor = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            _SinRedirecciones())

    def pide(self, ruta, campos=None, cabeceras=None):
        datos = (urllib.parse.urlencode(campos).encode("utf-8")
                 if campos is not None else None)
        req = urllib.request.Request(self.base + ruta, data=datos)
        for clave, valor in (cabeceras or {}).items():
            req.add_header(clave, valor)
        try:
            r = self.abridor.open(req, timeout=20)
        except urllib.error.HTTPError as e:
            r = e
        codigo = r.status if hasattr(r, "status") else r.code
        self.cabeceras = r.headers
        return codigo, r.headers.get("Location", ""), r.read().decode("utf-8", "replace")


def _url_ver_de(html):
    m = re.search(
        r'href="vlc://(http://127\.0\.0\.1:\d+/ver/[A-Za-z0-9_-]+)"', html)
    return m.group(1) if m else None


def _token_de(url_ver):
    return url_ver.rsplit("/", 1)[-1] if url_ver else None


def corre():
    datos = os.path.join(AQUI, "grabado", "vlc_web")
    if os.path.exists(datos):
        shutil.rmtree(datos, ignore_errors=True)

    cfg, deps, plan = montar(datos)
    # Parrilla para todos los canales: así la lista no pide EPG al panel.
    for c in deps["catalogo"].canales():
        parrilla(cfg, c["stream_id"])
    cfg.set("panel", dict(PANEL))
    cfg.guardar()
    servidor = Servidor("127.0.0.1", 0, deps)
    try:
        threading.Thread(target=servidor.arrancar, daemon=True).start()
        fin = time.monotonic() + 5
        while servidor._httpd is None and time.monotonic() < fin:
            time.sleep(0.05)
        puerto = servidor._httpd.server_address[1]
        base = "http://127.0.0.1:%d" % puerto

        nav = Navegador(base)
        nav.pide("/entrar", {"usuario": USUARIO, "clave": CLAVE})
        sin_galletas = Navegador(base)

        # 1. ficha con tarjeta de directo, sin credenciales del panel
        codigo, _, html = nav.pide("/canal/1001")
        comprueba("1a: ficha 200 con data-directo", codigo == 200 and "data-directo" in html,
                  str(codigo))
        comprueba("1b: textos y controles de la tarjeta",
                  "Abrir en VLC" in html and "Descargar lista .m3u" in html
                  and "Copiar" in html, "")
        comprueba("1c: input readonly con class url-directo",
                  re.search(r'<input[^>]*class="url-directo"[^>]*readonly', html) is not None,
                  "")
        comprueba("1d: el HTML no lleva credenciales del panel",
                  "usuario-panel" not in html and "clave-panel-secreta" not in html, "")

        # 2. enlaces coherentes
        url_ver = _url_ver_de(html)
        comprueba("2a: href vlc:// con la URL /ver/<token>", url_ver is not None, "")
        token = _token_de(url_ver)
        comprueba("2b: descargar apunta a .m3u y el enlace queda en el input",
                  ('href="%s.m3u" download' % url_ver) in html
                  and ('value="%s"' % url_ver) in html, url_ver)
        m_id = re.search(r'<input[^>]*id="([^"]+)"[^>]*class="url-directo"', html)
        if not m_id:
            m_id = re.search(r'<input[^>]*class="url-directo"[^>]*id="([^"]+)"', html)
        input_id = m_id.group(1) if m_id else None
        boton_ok = False
        if input_id is not None:
            boton_ok = (
                re.search(r'<button[^>]*solo-con-js[^>]*data-copiar="%s"'
                          % re.escape(input_id), html) is not None
                or re.search(r'<button[^>]*data-copiar="%s"[^>]*solo-con-js'
                             % re.escape(input_id), html) is not None)
        comprueba("2c: botón copiar apunta al input y lleva solo-con-js",
                  boton_ok, input_id)

        # 3. /ver/<token> sin galletas redirige al panel
        codigo, destino, cuerpo = sin_galletas.pide("/ver/" + token)
        comprueba("3a: /ver/<token> sin sesión da 302 al panel",
                  codigo == 302 and destino == LIVE_ESPERADA and cuerpo == "",
                  "%s %s %r" % (codigo, destino, cuerpo[:60]))
        codigo, _, parcial = nav.pide("/canal/1001?parcial=ficha")
        comprueba("3b: la ficha parcial trae enlace VLC",
                  codigo == 200 and "data-directo" in parcial
                  and _url_ver_de(parcial) is not None, str(codigo))

        # 4. lista .m3u sin galletas
        codigo, _, cuerpo = sin_galletas.pide("/ver/" + token + ".m3u")
        ct = sin_galletas.cabeceras.get("Content-Type", "")
        cd = sin_galletas.cabeceras.get("Content-Disposition", "")
        cc = sin_galletas.cabeceras.get("Cache-Control", "")
        esperado = "#EXTM3U\n#EXTINF:-1,%s\n%s\n" % (NOMBRE_CANAL, url_ver)
        comprueba("4a: .m3u 200 audio/x-mpegurl",
                  codigo == 200 and ct.startswith("audio/x-mpegurl"), "%s %s" % (codigo, ct))
        comprueba("4b: Content-Disposition attachment y .m3u",
                  cd.startswith("attachment;") and cd.endswith(".m3u"), cd)
        comprueba("4c: Cache-Control no-store", cc == "no-store", cc)
        comprueba("4d: cuerpo exacto y sin credenciales del panel",
                  cuerpo == esperado and "usuario-panel" not in cuerpo
                  and "clave-panel-secreta" not in cuerpo, repr(cuerpo))

        # 5. token desconocido
        for ruta in ("/ver/no-existe", "/ver/no-existe.m3u"):
            codigo, _, cuerpo = sin_galletas.pide(ruta)
            comprueba("5: %s da 404 «enlace caducado o no válido»" % ruta,
                      codigo == 404 and "enlace caducado o no válido" in cuerpo,
                      "%s %r" % (codigo, cuerpo[:80]))

        # 6. recargar emite otro token y el anterior sigue valiendo
        _, _, html2 = nav.pide("/canal/1001")
        url2 = _url_ver_de(html2)
        token2 = _token_de(url2)
        comprueba("6a: recargar da un token distinto", token2 and token2 != token, token2)
        c1, d1, _ = sin_galletas.pide("/ver/" + token)
        c2, d2, _ = sin_galletas.pide("/ver/" + token2)
        comprueba("6b: el token viejo y el nuevo redirigen al panel",
                  c1 == 302 and d1 == LIVE_ESPERADA and c2 == 302 and d2 == LIVE_ESPERADA,
                  "%s %s / %s %s" % (c1, d1, c2, d2))

        # 7. panel sin configurar
        cfg.set("panel", {"url": "", "usuario": "", "contrasena": "", "formato": "m3u8"})
        try:
            codigo, _, html_sin = nav.pide("/canal/1001")
            comprueba("7a: sin panel, ficha con aviso de Opciones y sin vlc://",
                      codigo == 200 and "vlc://" not in html_sin
                      and "Configura la cuenta del panel IPTV" in html_sin
                      and 'href="/opciones"' in html_sin, str(codigo))
            codigo, _, cuerpo = sin_galletas.pide("/ver/" + token)
            comprueba("7b: /ver/<token> sin panel da 503",
                      codigo == 503
                      and "falta configurar la cuenta del panel IPTV" in cuerpo,
                      "%s %r" % (codigo, cuerpo[:80]))
        finally:
            cfg.set("panel", dict(PANEL))
            cfg.guardar()

        # 8. navegación reorganizada y ficha vacía
        codigo, _, inicio = nav.pide("/")
        comprueba("8a: barra con Canales marcado como página actual",
                  codigo == 200
                  and '<a href="/" aria-current="page">' in inicio, str(codigo))
        comprueba("8b: botón de día y noche, y su script antes de pintar",
                  "data-tema-boton" in inicio
                  and 0 < inicio.find('<script src="/estatico/tema.js"></script>')
                  < inicio.find("<body"), "")
        hrefs = [href for href in ("/", "/programas", "/tareas", "/grabaciones",
                                   "/catchup", "/opciones") if ('href="%s"' % href) in inicio]
        posiciones = [inicio.index('href="%s"' % h) for h in hrefs]
        comprueba("8c: orden de href conservado",
                  hrefs == ["/", "/programas", "/tareas", "/grabaciones",
                            "/catchup", "/opciones"]
                  and posiciones == sorted(posiciones), str(posiciones))
        comprueba("8d: ficha vacía con el texto nuevo",
                  "Elige un canal para verlo en directo en VLC o grabar." in inicio, "")

        # 9. /ver sin sesión no manda a /entrar; /canal sí
        codigo, destino, _ = sin_galletas.pide("/ver/" + token)
        comprueba("9a: /ver/<token> sin sesión no redirige a /entrar",
                  codigo == 302 and "/entrar" not in destino, destino)
        codigo, destino, _ = sin_galletas.pide("/canal/1001")
        comprueba("9b: /canal/1001 sin sesión sigue redirigiendo a /entrar",
                  codigo == 302 and destino == "/entrar", "%s %s" % (codigo, destino))

        # casos límite de la lista: nombre con saltos y caracteres raros
        raro = deps["directo"].token(1001, 'Canal\nraro/:*?"<>|nombre')
        codigo, _, cuerpo = sin_galletas.pide("/ver/" + raro + ".m3u")
        cd = sin_galletas.cabeceras.get("Content-Disposition", "")
        comprueba("10a: nombre de la lista en una sola línea",
                  codigo == 200 and "#EXTINF:-1,Canal raro/:*?\"<>|nombre\n" in cuerpo,
                  repr(cuerpo))
        comprueba("10b: el nombre del fichero se sanea",
                  'filename="Canal raronombre.m3u"' in cd, cd)
        vacio = deps["directo"].token(1001, "   ")
        codigo, _, cuerpo = sin_galletas.pide("/ver/" + vacio + ".m3u")
        cd = sin_galletas.cabeceras.get("Content-Disposition", "")
        comprueba("10c: nombre en blanco queda como Canal",
                  codigo == 200 and "#EXTINF:-1,Canal\n" in cuerpo
                  and 'filename="Canal.m3u"' in cd, "%s %r" % (cd, cuerpo))
        solo_simbolos = deps["directo"].token(1001, "///")
        codigo, _, cuerpo = sin_galletas.pide("/ver/" + solo_simbolos + ".m3u")
        cd = sin_galletas.cabeceras.get("Content-Disposition", "")
        comprueba("10d: si el nombre saneado queda vacío, canal.m3u",
                  codigo == 200 and 'filename="canal.m3u"' in cd, "%s %r" % (cd, cuerpo))

        # URL absoluta con X-Forwarded-Proto y Host
        codigo, _, html_proxy = nav.pide("/canal/1001", cabeceras={
            "X-Forwarded-Proto": "https, http", "Host": "piedra.ejemplo:8443"})
        comprueba("11: la URL absoluta respeta Host y X-Forwarded-Proto",
                  'value="https://piedra.ejemplo:8443/ver/' in html_proxy, "")

        # 12. registro .reg de asociación de vlc:// en Windows
        from psr import asociar_vlc
        codigo, _, reg = nav.pide(asociar_vlc.RUTA)
        ct = nav.cabeceras.get("Content-Type", "")
        cd = nav.cabeceras.get("Content-Disposition", "")
        cc = nav.cabeceras.get("Cache-Control", "")
        comprueba("12a: GET /vlc/asociar.reg con sesión da 200",
                  codigo == 200, str(codigo))
        comprueba("12b: Content-Type application/x-ms-reg",
                  ct == "application/x-ms-reg", ct)
        comprueba("12c: Content-Disposition attachment y nombre .reg",
                  cd.startswith("attachment;")
                  and cd.rstrip('"').endswith("asociar-vlc-windows.reg"), cd)
        comprueba("12d: Cache-Control no-store", cc == "no-store", cc)
        comprueba("12e: cuerpo exacto a contenido_registro()",
                  reg == asociar_vlc.contenido_registro().decode("ascii"),
                  repr(reg[:120]))
        comprueba("12f: el .reg no lleva datos del panel",
                  "usuario-panel" not in reg and "clave-panel-secreta" not in reg,
                  "")
        codigo, destino, _ = sin_galletas.pide(asociar_vlc.RUTA)
        comprueba("12g: sin sesión redirige 302 a /entrar",
                  codigo == 302 and destino == "/entrar",
                  "%s %s" % (codigo, destino))

        # 13. tarjeta con enlace de asociación y static
        boton_asociar = f'<a class="sutil" href="{asociar_vlc.RUTA}" download>'
        for titulo, ruta in (("13a: ficha", "/canal/1001"),
                             ("13b: ficha parcial", "/canal/1001?parcial=ficha")):
            codigo, _, html_f = nav.pide(ruta)
            comprueba(titulo + " responde 200", codigo == 200, str(codigo))
            comprueba(titulo + " trae bloque data-vlc-asociar hidden",
                      'class="vlc-asociar" data-vlc-asociar hidden' in html_f
                      and "Asociar vlc:// en Windows" in html_f
                      and boton_asociar in html_f, "")
            comprueba(titulo + " trae instrucciones del .reg",
                      "Pulsa el botón para descargar el archivo <code>.reg</code>"
                      in html_f, "")
            comprueba(titulo + " trae ayuda de iPad oculta con la App Store",
                      'class="vlc-asociar" data-vlc-ios hidden' in html_f
                      and html_f.count(f'href="{vistas.URL_VLC_IOS}"') == 1, "")
        comprueba("13c: la ficha no lleva credenciales del panel",
                  "usuario-panel" not in html_f
                  and "clave-panel-secreta" not in html_f, "")

        cfg.set("panel", {"url": "", "usuario": "", "contrasena": "", "formato": "m3u8"})
        try:
            codigo, _, html_sin2 = nav.pide("/canal/1001")
            comprueba("13d: sin panel no hay enlace ni bloque de asociación",
                      codigo == 200 and asociar_vlc.RUTA not in html_sin2
                      and "data-vlc-asociar" not in html_sin2
                      and "Asociar vlc://" not in html_sin2
                      and "vlc://" not in html_sin2, str(codigo))
        finally:
            cfg.set("panel", dict(PANEL))
            cfg.guardar()

        codigo, _, js = nav.pide("/estatico/app.js")
        comprueba("13e: app.js trae data-vlc-asociar, data-vlc, visibilitychange y Windows",
                  codigo == 200 and "data-vlc-asociar" in js and "data-vlc" in js
                  and "visibilitychange" in js and "Windows" in js, str(codigo))
        comprueba("13g: app.js usa el enlace de VLC para iOS",
                  "vlc-x-callback://x-callback-url/stream?url=" in js
                  and "data-vlc-ios" in js, "")
        codigo, _, css = nav.pide("/estatico/estilo.css")
        comprueba("13f: estilo.css trae .vlc-asociar",
                  codigo == 200 and ".vlc-asociar" in css, str(codigo))

    finally:
        servidor.parar()
        plan.parar()
        shutil.rmtree(datos, ignore_errors=True)

    if mal:
        print("\n   MAL: %d comprobaciones -> %s" % (len(mal), ", ".join(mal)))
        return False
    print("\n   BIEN: vlc-web")
    return True


if __name__ == "__main__":
    sys.exit(0 if corre() else 1)
