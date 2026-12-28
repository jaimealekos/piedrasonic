"""Un manejador por página.

    GET/POST  /crear-cuenta     solo la primera vez: usuario y contraseña de
                                administración, dos veces. Mientras no exista
                                cuenta, todo redirige aquí; en cuanto existe, esta
                                ruta se cierra.
    GET/POST  /entrar           login
    POST      /salir            logout
    GET       /                 canales: buscador, filtro por grupo (y el valor
                                especial `favoritos`) y el «ahora / luego» de
                                cada uno; los favoritos van primero
    GET       /canal/<id>       ficha: «grabar ahora», la parrilla con su botón
                                «Grabar» por programa y el formulario de tarea nueva
    POST      /canal/<id>/favorito   alternar la estrella (HTML redirige; JSON)
    GET       /logo/<id>        el logo del canal, por proxy con caché en disco
    GET       /ver/<token>      redirige (302) al flujo live del panel; sin
                                sesión: el token es la credencial
    GET       /ver/<token>.m3u  lista de reproducción con la URL /ver/<token>
    GET       /vlc/asociar.reg  descarga el .reg que asocia vlc:// con VLC en
                                Windows (con sesión)
    GET       /api/canales      la lista en JSON: búsqueda instantánea y «ahora»
                                con sus horas para la barra de progreso
    POST      /tareas/nueva     crear (acepta fechas tecleadas o `inicio_ts` /
                                `fin_ts` en época; avisa del solape antes de guardar)
    POST      /tareas/ahora     grabar lo de ahora: `duracion_min` o
                                `hasta_fin_programa=1`
    GET       /tareas           programadas, en curso e historial
    GET       /tarea/<id>       editar
    GET       /tarea/<id>/detalle  todo lo de una tarea: cortes con hora, ficheros,
                                duración real y su trozo de log
    POST      /tarea/<id>       editar (también avisa del solape)
    POST      /tarea/<id>/borrar   cancelar o quitar; una grabación en marcha
                                pide confirmación (`confirmar=1`) y, cancelada,
                                se borra del disco lo grabado
    POST      /tarea/<id>/parar    parar YA una grabación en marcha y conservar
                                lo grabado (acaba `hecha`); pide confirmación
                                (`confirmar=1`); 409 si la tarea no está grabando
    POST      /tarea/<id>/duplicar copia mañana, en hora local, y lleva a editar
    GET/POST  /opciones         cuenta de administración, cuenta del panel,
                                carpeta de grabaciones, márgenes,
                                max_conexiones, refresco del EPG, puerto, avisos
    POST      /opciones/probar  prueba la cuenta del panel SIN guardar nada
    POST      /opciones/probar-aviso  manda un aviso de prueba al webhook del
                                formulario y espera la respuesta
    GET       /estado           JSON con lo que está pasando: en vivo, próximas,
                                disco y salud del panel
    GET       /api/solapes      qué choca con una ventana, para avisar mientras
                                se rellena
    GET       /api/estimacion   cuánto puede ocupar una grabación de N segundos
    GET       /api/tareas       las tareas en JSON, para la agenda
    GET       /api/tarea/<id>   la tarea entera en JSON, con el detalle
    GET       /api/programas    búsqueda en la programación de todos los canales
    GET       /programas        la misma búsqueda, en HTML, con su «Grabar»
    GET       /carpetas         las carpetas que hay dentro de una, en JSON, para
                                el explorador que elige el destino
    GET       /descargar/<id>   la grabación de esa tarea (`?n=1` para la segunda)
    GET       /grabaciones      los ficheros grabados (`?orden=nombre|fecha|tamano`
                                `&dir=asc|desc`; por defecto fecha desc), con lo que
                                ocupan y lo que queda libre en el disco
    GET       /grabaciones/descargar  `?f=<ruta relativa>`: baja un fichero; 400 si
                                la ruta sale de la carpeta, 409 si es un `.part`
    GET       /grabaciones/ver  `?f=<ruta relativa>`: página del reproductor con
                                el `<video>` o el estado de preparación
    GET       /grabaciones/stream  `?f=<ruta relativa>`: el MP4 preparado, inline
                                y con `Range`; 409 si aún no está preparado
    GET       /api/player       `?f=<ruta relativa>`: estado de preparación en
                                JSON (`clave`, `estado`, `progreso`, `error`)
    POST      /grabaciones/borrar  `f=<ruta relativa>`: borra el vídeo y su .srt;
                                pide confirmación (`confirmar=1`; con JSON, 409);
                                400 si sale de la carpeta; 409 si es un `.part`;
                                vuelve a /grabaciones conservando el orden
    POST      /grabaciones/borrar-todas  borra todo lo terminado salvo los
                                `.part`; pide confirmación (`confirmar=1`; con
                                JSON, 409); vuelve a /grabaciones conservando el
                                orden y contando lo borrado y lo que sigue
                                grabándose
    GET       /catchup          selector de canal con archivo, cuadrante de días
                                × horas y estado de la descarga
    POST      /catchup/descargar  inicia una descarga de la franja elegida,
                                al servidor (`destino=servidor`, por defecto)
                                o al navegador (`destino=navegador`)
    POST      /catchup/cancelar  cancela la descarga de catch-up en curso
    GET       /estatico/*       CSS, JS y el manifest de la PWA

`/ver/*` no pide sesión ni CSRF: el token del enlace es la credencial.

Reglas de la API: `/api/*` y `/estado` contestan `401 {"error":
"sin sesión"}` en JSON cuando no hay sesión; el testigo CSRF vale en el
formulario o en la cabecera `X-CSRF`; donde este fichero dice «con JSON», la
misma ruta mira `Accept: application/json` y contesta con `_enviar_json`.
Los códigos: 400 datos mal, 404 no existe, 409 hace falta confirmar (solape,
cancelar en curso).

El formulario de tarea
    canal (ya puesto), día y hora de inicio, día y hora de fin, márgenes
    propios opcionales, repetición, casilla «mover a carpeta al terminar» con
    su ruta al lado, y el botón *Añadir tarea*. Desmarcada la casilla, va a la
    carpeta por defecto.

Trampas
    * TODO lo que venga del panel se escapa con `html.escape`: nombres de canal y
      títulos de programa son texto ajeno y llegan con lo que les dé la gana.
    * Las horas se pintan en la hora local de la máquina y se guardan en época
      UTC. El formulario acepta `aaaa-mm-dd` (lo que manda `<input type="date">`)
      y `dd/mm/aaaa` (lo que se teclea a mano).
    * Al guardar una tarea que se solapa con otra, se avisa ANTES y no se
      guarda hasta confirmar; no se impide.
    * La ruta de destino se valida escribiendo en ella, no con `os.access`.
    * Un POST sin testigo CSRF válido se rechaza con 400 y se anota.
    * Al devolver un formulario tras un aviso, los campos vuelven con lo que
      mandó el usuario —y la época de un clic en la parrilla se reconvierte a
      fecha y hora, o el formulario volvería con las horas de hoy—.
"""

import html
import json
import mimetypes
import os
import re
import shutil
import time
import traceback
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

from psr import asociar_vlc, avisos, catchup, grabaciones, reproductor, seguridad
from psr.catchup_descargas import DescargaEnCurso
from psr.directo import ServicioDirecto
from psr.salud import cuenta_desde_user_info
from psr.tareas import ESTADOS_FINALES, MENSAJE_CERRANDO
from psr.web import vistas


# `mimetypes` no conoce `.webmanifest` en todos los sistemas, y un manifest
# servido como `application/octet-stream` no lo instala ningún navegador.
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("font/woff2", ".woff2")


class ManejadoresRutas:
    def __init__(self, deps):
        self.deps = deps
        self._fuerza_bruta = seguridad.FuerzaBruta()
        self._directo = deps.get("directo") or ServicioDirecto()

    # ---- utilidades ---------------------------------------------------
    @staticmethod
    def _quiere_json(req):
        """Si el cliente pidió JSON en la cabecera `Accept`.

        Las rutas que pintan HTML contestan también en JSON cuando se les
        dice, para que el JavaScript de la capa visual llame a las mismas
        rutas que el formulario sin JavaScript.
        """
        return "application/json" in (req.headers.get("Accept") or "")

    def _csrf(self, req, token_sesion):
        return self.deps["sesiones"].csrf(token_sesion)

    def _renovar_cookie(self, req, token_sesion):
        """Renueva la sesión y deja la cookie lista para el próximo envío."""
        if not token_sesion:
            return
        self.deps["sesiones"].renovar(token_sesion)
        dias = self.deps["config"].get("cookie_dias", 365)
        segura = self.deps["config"].get("cookie_segura", False)
        req._set_cookie("sesion", token_sesion, dias * 24 * 3600, segura=segura)

    def _usuario_sesion(self, sesion):
        return sesion.get("usuario") if sesion else None

    def _post(self, req):
        return req._campos(req._leer_post())

    def _parsear_fecha_hora(self, fecha, hora):
        """Convierte fecha y hora locales a época UTC.

        Se aceptan los dos formatos a propósito: `<input type="date">` manda
        siempre `aaaa-mm-dd` —da igual cómo lo pinte el navegador—, y a mano o
        desde un script se escribe `dd/mm/aaaa`. La hora puede traer segundos
        si el navegador los enseña.
        """
        fecha = (fecha or "").strip()
        hora = (hora or "").strip()
        if not fecha or not hora:
            return None
        for formato in ("%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M",
                        "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S"):
            try:
                return datetime.strptime(f"{fecha} {hora}", formato).timestamp()
            except ValueError:
                continue
        return None

    @staticmethod
    def _entero(post, clave, defecto, minimo=None, maximo=None):
        """Lee un número del formulario sin tumbar la petición si viene basura."""
        try:
            valor = int(str(post.get(clave, defecto)).strip())
        except (TypeError, ValueError):
            valor = defecto
        if minimo is not None:
            valor = max(minimo, valor)
        if maximo is not None:
            valor = min(maximo, valor)
        return valor

    def _validar_destino(self, ruta):
        """Comprueba que la ruta existe, es carpeta y se puede escribir."""
        if not ruta:
            return None
        p = Path(ruta)
        if not p.exists():
            return f"la carpeta no existe: {ruta}"
        if not p.is_dir():
            return f"no es una carpeta: {ruta}"
        prueba = p / ".psr-escritura.tmp"
        try:
            prueba.write_bytes(b"")
            prueba.unlink()
        except OSError as e:
            return f"no se puede escribir en {ruta}: {e}"
        return None

    # ---- cuenta inicial y login ---------------------------------------
    def crear_cuenta_get(self, req):
        if self.deps["config"].tiene_cuenta_admin():
            return req._redirigir("/")
        req._enviar_html(vistas.crear_cuenta())

    def crear_cuenta_post(self, req, token_sesion=None, sesion=None):
        post = self._post(req)
        usuario = post.get("usuario", "").strip()
        clave = post.get("clave", "")
        clave2 = post.get("clave2", "")
        if not usuario or not clave:
            return req._enviar_html(vistas.crear_cuenta("Faltan datos."))
        if clave != clave2:
            return req._enviar_html(vistas.crear_cuenta("Las contraseñas no coinciden."))
        self.deps["config"].set("admin", {
            "usuario": usuario,
            **seguridad.hashear_contrasena(clave),
        })
        self.deps["config"].guardar()
        token = self.deps["sesiones"].crear(usuario)
        self._renovar_cookie(req, token)
        self.deps["log"].info("cuenta de administración creada para %s", usuario)
        return req._redirigir("/")

    def entrar_get(self, req, token_sesion=None, sesion=None):
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
        aviso = None
        if qs.get("clave_cambiada", [""])[0] == "1":
            aviso = "Contraseña cambiada. Entra con la nueva."
        req._enviar_html(vistas.entrar(aviso=aviso))

    def entrar_post(self, req, token_sesion=None, sesion=None):
        ip = req.client_address[0]
        permitido, espera = self._fuerza_bruta.estado(ip)
        if not permitido:
            return req._enviar_html(vistas.entrar(f"Demasiados intentos. Espera {int(espera)}\u00a0s."))

        post = self._post(req)
        usuario = post.get("usuario", "").strip()
        clave = post.get("clave", "")
        admin = self.deps["config"].get("admin") or {}

        if usuario == admin.get("usuario") and seguridad.verificar_contrasena(clave, admin):
            token = self.deps["sesiones"].crear(usuario)
            self._renovar_cookie(req, token)
            self._fuerza_bruta.exito(ip)
            self.deps["log"].info("sesión iniciada para %s", usuario)
            return req._redirigir("/")

        self._fuerza_bruta.fallo(ip)
        return req._enviar_html(vistas.entrar("Usuario o contraseña incorrectos."))

    def salir(self, req, token_sesion, sesion):
        if not req._comprobar_csrf(token_sesion, req._leer_post()):
            return req._enviar_error(400)
        self.deps["sesiones"].eliminar(token_sesion)
        req._borrar_cookie("sesion")
        return req._redirigir("/entrar")

    # ---- canales -------------------------------------------------------
    def _canales_con_favoritos(self, catalogo):
        """Los canales del catálogo, con la marca `favorito` puesta.

        Copia ligera de cada diccionario: `catalogo.canales()` devuelve los
        mismos que guarda en memoria, y mutarlos aquí acabarían escritos en
        `canales.json` al siguiente refresco.
        """
        favoritos = self.deps.get("favoritos")
        fav_ids = set(favoritos.ids()) if favoritos else set()
        canales = [dict(c, favorito=int(c.get("stream_id") or 0) in fav_ids)
                   for c in catalogo.canales()]
        # Primero los favoritos, y dentro de cada grupo el orden del panel:
        # `sort` es estable y la lista ya viene en ese orden.
        canales.sort(key=lambda c: not c["favorito"])
        return canales, fav_ids

    def _canales_filtrados(self, busqueda, grupo_filtro):
        """Lo que ve la página de canales, también para la API.

        Devuelve (catálogo, canales filtrados —favoritos primero—, grupos en
        el orden del panel, número de favoritos del catálogo).
        """
        catalogo = self.deps["catalogo"]
        canales, _ = self._canales_con_favoritos(catalogo)
        n_favoritos = sum(1 for c in canales if c["favorito"])
        grupos = catalogo.grupos()
        if busqueda:
            canales = [c for c in canales
                       if busqueda in catalogo.nombre_normalizado(c.get("name", ""))]
        if grupo_filtro == "favoritos":
            canales = [c for c in canales if c["favorito"]]
        elif grupo_filtro:
            canales = [c for c in canales
                       if c.get("category_name", c.get("grupo", "")) == grupo_filtro]
        return catalogo, canales, grupos, n_favoritos

    # Cuántos canales se pintan de una vez. Con la lista real —1.755— el HTML
    # de la página de canales salía de 1.492 kB: con una conexión lenta se nota, y
    # el navegador tiene que digerir 1.755 filas con su formulario cada una.
    # Con 300 baja a ~250 kB, y quien quiera verlos todos tiene su enlace.
    CANALES_DE_GOLPE = 300

    def _columnas(self, busqueda, grupo_filtro, todos=False):
        """Lo que necesitan las tres columnas: grupos con su recuento, la lista
        filtrada y su «ahora». Lo comparten la vista de canales y la ficha, que
        son la misma página con la tercera columna llena o vacía."""
        catalogo, canales, grupos, n_favoritos = self._canales_filtrados(
            busqueda, grupo_filtro)
        encontrados = len(canales)
        if not todos and encontrados > self.CANALES_DE_GOLPE:
            canales = canales[:self.CANALES_DE_GOLPE]

        epg = self.deps.get("epg")
        # Si el usuario ha buscado o filtrado y lo que queda son unos pocos
        # canales, se le pide al panel la parrilla de esos: a la siguiente
        # recarga la columna «ahora» ya dice algo. Con la lista entera delante
        # no se hace, que son 1.755 canales.
        if epg and canales and len(canales) <= 50:
            epg.asegurar([c.get("stream_id") for c in canales if c.get("stream_id")])
        epg_ahora = epg.ahora_y_luego() if epg else {}

        conteo = {}
        for c in catalogo.canales():
            g = c.get("category_name", c.get("grupo", ""))
            conteo[g] = conteo.get(g, 0) + 1
        panel = self.deps["config"].datos_panel()
        return {
            "canales": canales,
            "encontrados": encontrados,
            "todos": todos,
            "epg_ahora": epg_ahora,
            "grupos": grupos,
            "conteo": conteo,
            "total": len(catalogo.canales()),
            "n_favoritos": n_favoritos,
            "busqueda": busqueda,
            "grupo": grupo_filtro,
            "antiguedad": catalogo.antiguedad(),
            "hay_cuenta": bool(panel["url"] and panel["usuario"] and panel["contrasena"]),
        }

    def inicio(self, req, token_sesion, sesion):
        self._renovar_cookie(req, token_sesion)
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
        busqueda = (qs.get("q", [""])[0]).strip().lower()
        grupo_filtro = (qs.get("grupo", [""])[0]).strip()
        columnas = self._columnas(busqueda, grupo_filtro, todos=bool(qs.get("todos")))
        csrf = self._csrf(req, token_sesion)

        # El JS pide solo la lista al escribir en el buscador: el mismo HTML
        # que la página entera, sin el marco, para no rehacer el marcado en
        # JavaScript y que las dos formas no se separen con el tiempo.
        if qs.get("parcial") == ["canales"]:
            return req._enviar_html(vistas.lista_canales(
                columnas["canales"], columnas["epg_ahora"], csrf,
                busqueda=busqueda, grupo=grupo_filtro,
                hay_cuenta=columnas["hay_cuenta"],
                encontrados=columnas["encontrados"], todos=columnas["todos"]))

        # El panel de «trayendo la lista» se pinta mientras el refresco está en
        # marcha de verdad, no porque venga un parámetro en la dirección: así
        # también sale si la lista se está pidiendo sola —al arrancar, o desde
        # otra pestaña— y no se queda pegado si ya terminó.
        catalogo = self.deps["catalogo"]
        refresco = catalogo.refresco()
        if qs.get("parcial") == ["trayendo"]:
            # Solo el panel, para ponerlo sin recargar la página. El marcado
            # vive en la vista y no se duplica en JavaScript.
            return req._enviar_html(vistas.trayendo_lista(refresco))
        req._enviar_html(vistas.canales(columnas, csrf, refresco=refresco,
                                        marco=self._marco()))

    def api_canales(self, req, token_sesion, sesion):
        """La lista en JSON: para la búsqueda instantánea y la barra de progreso.

        Mismos datos y mismo orden que la tabla HTML —favoritos primero—. El
        `logo` no es la URL del CDN sino la de nuestro proxy con caché: el
        navegador no debe hablar con el panel.
        """
        self._renovar_cookie(req, token_sesion)
        qs = {k: v[0] for k, v in urllib.parse.parse_qs(
            urllib.parse.urlparse(req.path).query).items()}
        busqueda = (qs.get("q", "") or "").strip().lower()
        grupo_filtro = (qs.get("grupo", "") or "").strip()
        limite = self._entero(qs, "limite", 200, minimo=1, maximo=2000)

        catalogo, canales, grupos, n_favoritos = self._canales_filtrados(
            busqueda, grupo_filtro)
        total = len(canales)
        recortados = canales[:limite]

        epg = self.deps.get("epg")
        epg_ahora = epg.ahora_y_luego() if epg else {}

        salida = []
        for c in recortados:
            cid = c.get("stream_id")
            ahora, luego = epg_ahora.get(cid, (None, None))
            salida.append({
                "id": int(cid) if cid is not None else None,
                "nombre": c.get("name", ""),
                "grupo": c.get("category_name", c.get("grupo", "")),
                "favorito": bool(c.get("favorito")),
                "logo": ("/logo/%s" % cid) if (c.get("stream_icon") or "") else None,
                "ahora": ahora,
                "luego": luego,
            })

        conteo = {}
        for c in catalogo.canales():
            g = c.get("category_name", c.get("grupo", ""))
            conteo[g] = conteo.get(g, 0) + 1

        req._enviar_json({
            "canales": salida,
            "total": total,
            "mostrados": len(salida),
            "grupos": [{"nombre": g, "canales": conteo.get(g, 0)} for g in grupos],
            "favoritos": n_favoritos,
            "lista_ts": catalogo.fecha_lista(),
        })

    def _estimacion_texto(self, canal_id):
        """«Este canal viene grabando a unos X MB por minuto», si hay historial.

        Va en el HTML para que la cuenta exista también sin JavaScript: es la
        primera que echa cualquiera antes de programar un partido.
        """
        bps, muestras = self.deps["tareas"].caudal_del_canal(canal_id)
        if not (bps and muestras):
            return None
        return ("Este canal viene grabando a unos %.0f\u00a0MB por minuto"
                " (%d muestra%s del historial)"
                % (bps * 60 / (1024 * 1024), muestras, "" if muestras == 1 else "s"))

    def canal_ficha(self, req, token_sesion, sesion, canal_id):
        self._renovar_cookie(req, token_sesion)
        canal_id = int(canal_id)
        catalogo = self.deps["catalogo"]
        canal = catalogo.canal_por_id(canal_id)
        if not canal:
            return req._enviar_error(404, "Canal no encontrado")

        favoritos = self.deps.get("favoritos")
        canal = dict(canal, favorito=bool(favoritos and favoritos.es(canal_id)))
        epg = self.deps.get("epg")
        programas = epg.programacion_canal(canal_id) if epg else []
        csrf = self._csrf(req, token_sesion)
        estimacion = self._estimacion_texto(canal_id)
        directo = self._directo_para(req, canal)

        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
        # Solo la ficha: es lo que el JS mete en la tercera columna al pinchar
        # un canal, sin recargar la lista de al lado.
        if qs.get("parcial") == ["ficha"]:
            return req._enviar_html(vistas.ficha_canal(canal, programas, csrf,
                                                       estimacion=estimacion,
                                                       directo=directo))
        columnas = self._columnas((qs.get("q", [""])[0]).strip().lower(),
                                  (qs.get("grupo", [""])[0]).strip())
        req._enviar_html(vistas.canal_ficha(canal, programas, csrf,
                                            marco=self._marco(), columnas=columnas,
                                            estimacion=estimacion, directo=directo))

    def _url_absoluta(self, req, ruta):
        proto = (req.headers.get("X-Forwarded-Proto") or "http").split(",")[0].strip().lower()
        if proto not in ("http", "https"):
            proto = "http"
        host = (req.headers.get("Host") or "").strip()
        if not host:
            host = "127.0.0.1:%d" % req.server.server_address[1]
        return "%s://%s%s" % (proto, host, ruta)

    def _enlaces_directo(self, req, canal):
        token = self._directo.token(canal.get("stream_id"), canal.get("name", ""))
        url = self._url_absoluta(req, "/ver/" + token)
        return {"token": token, "url": url, "vlc": "vlc://" + url,
                "m3u": url + ".m3u"}

    def _directo_para(self, req, canal):
        p = self.deps["config"].datos_panel()
        if not (p["url"] and p["usuario"] and p["contrasena"]):
            return None
        return self._enlaces_directo(req, canal)

    def directo_redirigir(self, req, token_sesion, sesion, token):
        info = self._directo.resolver(token)
        if info is None:
            return req._enviar_error(404, "enlace caducado o no válido")
        p = self.deps["config"].datos_panel()
        if not (p["url"] and p["usuario"] and p["contrasena"]):
            return req._enviar_error(
                503, "falta configurar la cuenta del panel IPTV en Opciones")
        from psr.xtream import XtreamClient
        cli = XtreamClient(p["url"], p["usuario"], p["contrasena"],
                           user_agent=p["user_agent"], output=p["formato"])
        formato = p["formato"] or "m3u8"
        url = cli.live_url(info["canal_id"], formato)
        req._redirigir(url)

    def directo_m3u(self, req, token_sesion, sesion, token):
        info = self._directo.resolver(token)
        if info is None:
            return req._enviar_error(404, "enlace caducado o no válido")
        url = self._url_absoluta(req, "/ver/" + token)
        nombre = " ".join(str(info.get("nombre") or "Canal").split()) or "Canal"
        cuerpo = "#EXTM3U\n#EXTINF:-1,%s\n%s\n" % (nombre, url)
        base = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "", nombre)[:80]
        nombre_fichero = (base + ".m3u") if base else "canal.m3u"
        req._enviar_playlist(cuerpo, nombre_fichero)

    def asociar_vlc_reg(self, req, token_sesion, sesion):
        """Descarga el .reg que asocia el protocolo vlc:// con VLC en Windows."""
        self._renovar_cookie(req, token_sesion)
        req._enviar_descarga(asociar_vlc.contenido_registro(),
                             asociar_vlc.TIPO_CONTENIDO,
                             asociar_vlc.NOMBRE_FICHERO)

    def canal_favorito(self, req, token_sesion, sesion, canal_id):
        """Pone o quita la estrella. Alterno: el mismo botón sirve para las dos."""
        if not req._comprobar_csrf(token_sesion, req._leer_post()):
            return req._enviar_error(400)
        canal_id = int(canal_id)
        favoritos = self.deps.get("favoritos")
        nuevo = bool(favoritos.alternar(canal_id)) if favoritos else False
        if self._quiere_json(req):
            return req._enviar_json({"canal_id": canal_id, "favorito": nuevo})
        # De vuelta a donde está el usuario —la lista con su filtro, si vino de
        # ahí—, pero solo la parte de la ruta: del Referer tomamos lo que empieza
        # por `/`, nunca una URL de fuera, que sería redirigir a casa de tercero.
        return self._volver(req, "/canal/%d" % canal_id)

    @staticmethod
    def _volver(req, defecto):
        """Redirige a la página de la que vino el usuario, o a `defecto`."""
        destino = defecto
        try:
            parsed = urllib.parse.urlparse(req.headers.get("Referer") or "")
            # `//otro.sitio` también empieza por `/`, y el navegador lo lee
            # como una URL de fuera: una barra y solo una.
            if parsed.path.startswith("/") and not parsed.path.startswith("//"):
                destino = parsed.path + ("?" + parsed.query if parsed.query else "")
        except ValueError:
            pass
        return req._redirigir(destino)

    def logo(self, req, token_sesion, sesion, canal_id):
        """El logo de un canal, servido por nosotros y cacheado en disco.

        El navegador no habla con el CDN del panel: este endpoint baja la
        imagen una vez a la semana y la enseña siempre desde casa. Un canal
        sin `stream_icon` da 404 en el acto, sin salir a la red.
        """
        canal = self.deps["catalogo"].canal_por_id(int(canal_id))
        logos = self.deps.get("logos")
        datos = logos.obtener(canal) if (canal and logos) else None
        if not datos:
            return req._enviar_bytes(b"", "image/png", 404, cache="max-age=86400")
        cuerpo, tipo = datos
        return req._enviar_bytes(cuerpo, tipo, 200, cache="public, max-age=604800")

    def canales_refrescar(self, req, token_sesion, sesion):
        """Pide la lista al panel ahora mismo, sin esperar a que caduque."""
        if not req._comprobar_csrf(token_sesion, req._leer_post()):
            return req._enviar_error(400)
        catalogo = self.deps["catalogo"]
        catalogo.refrescar(forzar=True)
        if self.deps.get("epg"):
            self.deps["epg"].refrescar_xmltv()
        self.deps["log"].info("recarga de la lista pedida a mano")
        if self._quiere_json(req):
            return req._enviar_json({"catalogo": catalogo.refresco()})
        return req._redirigir("/")

    # ---- buscar en la programación -------------------------------------
    def _buscar_programas(self, q, horas=168, limite=100):
        """Busca en `epg.db` y devuelve (programas, total), cruzados con el catálogo.

        Un programa del EPG puede llegar atado a un `canal_id` (pedida la
        parrilla canal a canal) o solo a un `epg_channel_id` (el XMLTV entero);
        los dos caminos se expanden a los canales reales, que es lo que hace
        falta para poder grabarlos. Lo que no está en la lista de canales se
        cae: no se puede programar un canal que no se sabe ni a qué id
        corresponde.
        """
        catalogo = self.deps["catalogo"]
        epg = self.deps.get("epg")
        q = (q or "").strip()
        if len(q) < 2 or not epg:
            return [], 0
        q_norm = catalogo.nombre_normalizado(q)
        ahora = int(time.time())
        filas, _total = epg.buscar(q_norm, ahora, ahora + horas * 3600)

        por_epg = {}
        for c in catalogo.canales():
            epg_id = (c.get("epg_channel_id") or "").strip()
            if epg_id and c.get("stream_id") is not None:
                por_epg.setdefault(epg_id, []).append(int(c["stream_id"]))

        vistos = set()
        salida = []
        for canal_id, epg_id, titulo, desc, inicio, fin in filas:
            destinos = []
            if canal_id is not None:
                destinos.append(int(canal_id))
            if epg_id:
                destinos.extend(por_epg.get((epg_id or "").strip(), []))
            for cid in destinos:
                clave = (cid, titulo, inicio, fin)
                if clave in vistos:
                    continue
                vistos.add(clave)
                canal = catalogo.canal_por_id(cid)
                if not canal:
                    continue
                salida.append({
                    "canal_id": cid,
                    "canal_nombre": canal.get("name", ""),
                    "grupo": canal.get("category_name", canal.get("grupo", "")),
                    "titulo": titulo or "",
                    "descripcion": desc or "",
                    "inicio_ts": int(inicio),
                    "fin_ts": int(fin),
                })
        salida.sort(key=lambda p: (p["inicio_ts"], p["canal_nombre"]))
        return salida[:limite], len(salida)

    def api_programas(self, req, token_sesion, sesion):
        qs = {k: v[0] for k, v in urllib.parse.parse_qs(
            urllib.parse.urlparse(req.path).query).items()}
        horas = self._entero(qs, "horas", 168, minimo=1, maximo=720)
        limite = self._entero(qs, "limite", 100, minimo=1, maximo=500)
        programas, total = self._buscar_programas(qs.get("q", ""), horas, limite)
        req._enviar_json({"programas": programas, "total": total})

    def programas(self, req, token_sesion, sesion):
        """La página de búsqueda: buscador y resultados con su «Grabar»."""
        self._renovar_cookie(req, token_sesion)
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
        q = qs.get("q", [""])[0]
        programas, total = self._buscar_programas(q)
        csrf = self._csrf(req, token_sesion)
        req._enviar_html(vistas.programas(q, programas, total, csrf,
                                          marco=self._marco()))

    # ---- explorador de carpetas ---------------------------------------
    # Escribir a mano la ruta de destino en un servidor es pedir una errata: sobra un
    # acento, falta una mayúscula, y la tarea se queda sin sitio a donde ir. Esto
    # es lo que hace falta para poder elegirla pinchando.
    # Lo que no se enseña al navegar. Aparte de los nombres sueltos, se saltan
    # los que empiezan por «.», «@» o «#»: en muchos NAS, todo lo interno va
    # así —@eaDir, @appdata, @docker, #recycle— y sin este filtro la lista de un
    # volumen sale con más tripas del sistema que carpetas de uno.
    SALTARSE = ("$RECYCLE.BIN", "System Volume Information", "lost+found")

    @classmethod
    def _es_ruido(cls, nombre):
        return nombre.startswith((".", "@", "#")) or nombre in cls.SALTARSE

    def _raices(self):
        """Los sitios por donde tiene sentido empezar a mirar.

        Lo que el programa alcanza son los puntos de montaje: en Docker, lo que
        se le haya montado; sin Docker, los discos de la máquina. Se leen de
        `/proc/mounts`, que es lo único que dice la verdad sobre eso, y se
        quitan los del sistema, que no pintan nada como destino de una
        grabación.
        """
        fuera = ("/proc", "/sys", "/dev", "/run", "/etc", "/var/lib", "/app",
                 "/usr", "/tmp", "/boot")
        montajes = []
        try:
            with open("/proc/mounts", "r", encoding="utf-8", errors="replace") as f:
                for linea in f:
                    partes = linea.split()
                    if len(partes) < 2:
                        continue
                    punto = partes[1].replace("\040", " ")
                    if punto == "/" or punto.startswith(fuera):
                        continue
                    # Nada con tripas del sistema dentro: en muchos NAS hay
                    # quince montajes internos por cada uno que le importe a
                    # alguien (@docker, @appdata/ContainerManager/all_shares/…).
                    if any(t.startswith(("@", "#", ".")) for t in punto.split("/") if t):
                        continue
                    if os.path.isdir(punto):
                        montajes.append(punto)
        except OSError:
            pass

        # Si un montaje cuelga de otro que ya está en la lista, sobra: se llega
        # navegando. Deja los puntos de montaje de arriba y quita el ruido.
        montajes.sort()
        de_primera = []
        for m in montajes:
            if not any(m != otro and m.startswith(otro.rstrip("/") + "/")
                       for otro in montajes):
                de_primera.append(m)

        raices = [str(self.deps["config"].grabaciones_dir)] + de_primera + ["/"]
        vistas_ya = set()
        salida = []
        for r in raices:
            if r not in vistas_ya and os.path.isdir(r):
                vistas_ya.add(r)
                salida.append(r)
        return salida

    @staticmethod
    def _se_puede_escribir(ruta):
        prueba = os.path.join(ruta, ".psr-escritura.tmp")
        try:
            with open(prueba, "wb"):
                pass
            os.unlink(prueba)
            return True
        except OSError:
            return False

    def carpetas(self, req, token_sesion, sesion):
        """Las carpetas que hay dentro de una, para el explorador."""
        self._renovar_cookie(req, token_sesion)
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
        pedida = (qs.get("ruta", [""])[0] or "").strip()
        if not pedida:
            pedida = str(self.deps["config"].grabaciones_dir)
        ruta = os.path.realpath(pedida)
        if not os.path.isdir(ruta):
            return req._enviar_json({
                "error": "no existe o no es una carpeta: %s" % pedida,
                "ruta": pedida, "raices": self._raices(), "carpetas": []})

        hijas = []
        try:
            for nombre in os.listdir(ruta):
                if self._es_ruido(nombre):
                    continue
                camino = os.path.join(ruta, nombre)
                if os.path.isdir(camino) and not os.path.islink(camino):
                    hijas.append({"nombre": nombre, "ruta": camino})
                if len(hijas) >= 500:      # una carpeta con miles no se navega
                    break
        except OSError as e:
            return req._enviar_json({
                "error": "no se puede leer: %s" % e, "ruta": ruta,
                "raices": self._raices(), "carpetas": []})

        hijas.sort(key=lambda c: c["nombre"].lower())
        padre = os.path.dirname(ruta.rstrip("/")) or "/"
        req._enviar_json({
            "ruta": ruta,
            "padre": padre if padre != ruta else None,
            "escribible": self._se_puede_escribir(ruta),
            "raices": self._raices(),
            "carpetas": hijas,
        })

    # ---- tareas --------------------------------------------------------
    def _tiempo_de_formulario(self, post, clave_ts, clave_fecha, clave_hora):
        """La época que manda el formulario de un clic, o la fecha y hora a mano.

        Cada programa de la parrilla lleva un formulario con `inicio_ts` y
        `fin_ts` en época: si vienen, mandan sobre los campos de fecha y hora,
        que están pensados para teclear. La validación posterior es la misma.
        """
        crudo = str(post.get(clave_ts, "")).strip()
        if crudo:
            try:
                return float(crudo)
            except ValueError:
                return None
        return self._parsear_fecha_hora(post.get(clave_fecha, ""),
                                        post.get(clave_hora, ""))

    def _margen_min(self, post, clave):
        """Minutos del formulario convertidos a segundos. Vacío = None.

        None es «usa el global de Opciones», que no es lo mismo que 0; de ahí
        que el campo sea un número suelto y no una casilla.
        """
        crudo = str(post.get(clave, "")).strip()
        if not crudo:
            return None
        try:
            minutos = int(crudo)
        except ValueError:
            return None
        return max(0, min(180, minutos)) * 60

    def _conflicto_solape(self, inicio_ts, fin_ts, excluir_id=None):
        """(hay_conflicto, tareas_solapadas, max_conexiones).

        Conflicto es pasarse del cupo: con una conexión, cualquier solape; con
        tres, hacen falta dos puestas para que la tercera no quepa. No se
        impide guardar —el usuario puede saber más que nosotros—: se avisa
        antes, en vez de dejarlo solo en el log.
        """
        candidata = {"id": excluir_id or "", "inicio_ts": float(inicio_ts),
                      "fin_ts": float(fin_ts)}
        solapes = self.deps["tareas"].solapes(candidata, excluir_id=excluir_id)
        max_con = self._max_conexiones()
        return (len(solapes) + 1) > max_con, solapes, max_con

    @staticmethod
    def _solape_json(t):
        return {"id": t.get("id"), "canal_nombre": t.get("canal_nombre"),
                "titulo": t.get("titulo"), "inicio_ts": t.get("inicio_ts"),
                "fin_ts": t.get("fin_ts")}

    def _devolver_ficha(self, req, post, token_sesion, mensaje,
                        solapes=None, codigo_json=400, max_conexiones=1,
                        ahora_solape=None, alerta_tipo="error",
                        inicio_ts=None, fin_ts=None):
        """La ficha del canal con el aviso puesto y lo que tecleó el usuario.

        Es la respuesta a «no guardes todavía»: el formulario vuelve lleno, con
        el botón diciendo «Guardar de todas formas» si lo que faltaba era la
        confirmación del solape.
        """
        if self._quiere_json(req):
            datos = {"error": mensaje}
            if solapes is not None:
                datos["solapes"] = [self._solape_json(s) for s in solapes]
                datos["max_conexiones"] = max_conexiones
            return req._enviar_json(datos, codigo_json)
        canal_id = self._entero(post, "canal_id", 0)
        canal = self.deps["catalogo"].canal_por_id(canal_id) or {
            "stream_id": canal_id,
            "name": post.get("canal_nombre", ""),
            "category_name": post.get("grupo", "")}
        favoritos = self.deps.get("favoritos")
        canal = dict(canal, favorito=bool(favoritos and favoritos.es(canal_id)))
        v = dict(post)
        v.setdefault("canal_nombre", canal.get("name", ""))
        v.setdefault("grupo", canal.get("category_name", canal.get("grupo", "")))
        # El formulario de un clic viaja con la época del programa y sin campos
        # de fecha: al devolverlo hay que convertir la época, o el formulario
        # volvería con las horas de hoy en vez de con las del programa elegido.
        for ts, prefijo in ((inicio_ts, "inicio"), (fin_ts, "fin")):
            if ts and not v.get("fecha_" + prefijo):
                dt = datetime.fromtimestamp(ts)
                v["fecha_" + prefijo] = dt.strftime("%Y-%m-%d")
                v["hora_" + prefijo] = dt.strftime("%H:%M")
        epg = self.deps.get("epg")
        programas = epg.programacion_canal(canal_id) if epg else []
        csrf = self._csrf(req, token_sesion)
        return req._enviar_html(vistas.canal_ficha(
            canal, programas, csrf, error=mensaje, alerta_tipo=alerta_tipo,
            valores=v, solapes=solapes, max_conexiones=max_conexiones,
            ahora_solape=ahora_solape, marco=self._marco(),
            columnas=self._columnas("", ""),
            estimacion=self._estimacion_texto(canal_id),
            directo=self._directo_para(req, canal)))

    def _crear_tarea_desde_formulario(self, req, token_sesion, post):
        """El cuerpo de `/tareas/nueva` y de `/tareas/ahora`: validar, avisar
        del solape, crear. Devuelve (codigo, None) si ya se ha contestado, o
        (None, tarea) si se creó."""
        canal_id = self._entero(post, "canal_id", 0)
        canal_nombre = str(post.get("canal_nombre", "")).strip()
        grupo = str(post.get("grupo", "")).strip()
        titulo = str(post.get("titulo", "")).strip()

        inicio = self._tiempo_de_formulario(post, "inicio_ts", "fecha_inicio", "hora_inicio")
        fin = self._tiempo_de_formulario(post, "fin_ts", "fecha_fin", "hora_fin")
        if inicio is None or fin is None:
            self._devolver_ficha(req, post, token_sesion, "La fecha u hora no son válidas.")
            return 400, None

        mover_a = ""
        if post.get("mover"):
            mover_a = str(post.get("mover_a", "")).strip()
            err = self._validar_destino(mover_a)
            if err:
                self._devolver_ficha(req, post, token_sesion, err)
                return 400, None

        # Idéntica a una puesta: ni se guarda ni se avisa del solape —es la
        # misma—, se dice que ya estaba.
        gemela = self.deps["tareas"].repetida({"canal_id": canal_id, "id": "-",
                                               "inicio_ts": inicio, "fin_ts": fin})
        if gemela:
            if self._quiere_json(req):
                req._enviar_json({"tarea": gemela, "repetida": True})
            else:
                req._redirigir("/tareas?repetida=1")
            return 302, None

        conflicto, solapes, max_con = self._conflicto_solape(inicio, fin)
        if conflicto and not post.get("confirmar_solape"):
            self._devolver_ficha(req, post, token_sesion,
                                 "se solapa con otras grabaciones",
                                 solapes=solapes, codigo_json=409,
                                 max_conexiones=max_con, alerta_tipo="solape",
                                 inicio_ts=inicio, fin_ts=fin)
            return 409, None

        try:
            tarea = self.deps["tareas"].crear(
                canal_id=canal_id,
                canal_nombre=canal_nombre,
                grupo=grupo,
                titulo=titulo,
                inicio_ts=inicio,
                fin_ts=fin,
                mover_a=mover_a or None,
                margen_antes_s=self._margen_min(post, "margen_antes_min"),
                margen_despues_s=self._margen_min(post, "margen_despues_min"),
                repetir=(str(post.get("repetir", "")).strip() or None),
            )
        except ValueError as e:
            self._devolver_ficha(req, post, token_sesion, str(e))
            return 400, None
        return None, tarea

    def tarea_nueva(self, req, token_sesion, sesion):
        post = self._post(req)
        if not req._comprobar_csrf(token_sesion, post):
            if self._quiere_json(req):
                return req._enviar_json({"error": "testigo CSRF inválido"}, 400)
            return req._enviar_error(400)
        codigo, tarea = self._crear_tarea_desde_formulario(req, token_sesion, post)
        if codigo is not None:
            return
        canal_id = self._entero(post, "canal_id", 0)
        self.deps["log"].info("tarea creada %s para canal %s", tarea["id"], canal_id)
        if self._quiere_json(req):
            return req._enviar_json({"tarea": tarea})
        return req._redirigir("/tareas")

    def tarea_ahora(self, req, token_sesion, sesion):
        """Grabar lo que está echando, o los minutos que se le digan."""
        post = self._post(req)
        if not req._comprobar_csrf(token_sesion, post):
            if self._quiere_json(req):
                return req._enviar_json({"error": "testigo CSRF inválido"}, 400)
            return req._enviar_error(400)
        canal_id = self._entero(post, "canal_id", 0)
        canal = self.deps["catalogo"].canal_por_id(canal_id)
        if not canal:
            if self._quiere_json(req):
                return req._enviar_json({"error": "canal no encontrado"}, 400)
            return req._enviar_error(404, "Canal no encontrado")

        epg = self.deps.get("epg")
        programas = epg.programacion_canal(canal_id) if epg else []
        ahora_ts = time.time()
        en_curso = next((p for p in programas
                         if p.get("inicio_ts", 0) <= ahora_ts < p.get("fin_ts", 0)),
                        None)

        if post.get("hasta_fin_programa"):
            if not en_curso:
                return self._devolver_ficha(
                    req, post, token_sesion,
                    "este canal no trae programación: elige una duración")
            inicio_ts = ahora_ts
            fin_ts = float(en_curso["fin_ts"])
            titulo = en_curso.get("titulo") or ""
            pulsado = {"hasta_fin_programa": "1"}
        else:
            duracion = self._entero(post, "duracion_min", 0)
            if not 1 <= duracion <= 600:
                return self._devolver_ficha(
                    req, post, token_sesion,
                    "di una duración de 1 a 600 minutos, o pide grabar hasta "
                    "que acabe el programa")
            inicio_ts = ahora_ts
            fin_ts = ahora_ts + duracion * 60
            titulo = (en_curso or {}).get("titulo") or ""
            pulsado = {"duracion_min": str(duracion)}

        conflicto, solapes, max_con = self._conflicto_solape(inicio_ts, fin_ts)
        if conflicto and not post.get("confirmar_solape"):
            return self._devolver_ficha(
                req, post, token_sesion, "se solapa con otras grabaciones",
                solapes=solapes, codigo_json=409, max_conexiones=max_con,
                ahora_solape=pulsado, alerta_tipo="solape")

        try:
            tarea = self.deps["tareas"].crear(
                canal_id=canal_id,
                canal_nombre=canal.get("name", ""),
                grupo=canal.get("category_name", canal.get("grupo", "")),
                titulo=titulo,
                inicio_ts=inicio_ts,
                fin_ts=fin_ts,
                mover_a=None,
            )
        except ValueError as e:
            # «Hasta que acabe» con el programa acabando en este mismo segundo.
            return self._devolver_ficha(req, post, token_sesion, str(e))
        self.deps["log"].info("tarea de «grabar ahora» creada %s para canal %s (%s)",
                              tarea["id"], canal_id,
                              "hasta fin del programa" if "duracion_min" not in pulsado
                              else "%s min" % pulsado["duracion_min"])
        if self._quiere_json(req):
            return req._enviar_json({"tarea": tarea})
        return req._redirigir("/tareas")

    def lista_tareas(self, req, token_sesion, sesion):
        self._renovar_cookie(req, token_sesion)
        tareas = self.deps["tareas"].listar()
        csrf = self._csrf(req, token_sesion)
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
        alerta = None
        if qs.get("repetida"):
            alerta = ("Esa tarea ya estaba puesta: se deja la de antes y no se hace "
                      "una copia.")
        # Cuántos ficheros tiene cada tarea EN EL DISCO: es lo que decide si el
        # título se puede pinchar para bajarlo.
        descargables = {t["id"]: len(self.ficheros_de(t)) for t in tareas}
        req._enviar_html(vistas.lista_tareas(tareas, csrf, alerta=alerta,
                                             descargables=descargables,
                                             marco=self._marco()))

    def tarea_editar_get(self, req, token_sesion, sesion, tid):
        self._renovar_cookie(req, token_sesion)
        tarea = self.deps["tareas"].obtener(tid)
        if not tarea:
            return req._enviar_error(404)
        csrf = self._csrf(req, token_sesion)
        req._enviar_html(vistas.editar_tarea(tarea, csrf, marco=self._marco()))

    def tarea_editar_post(self, req, token_sesion, sesion, tid):
        post = self._post(req)
        if not req._comprobar_csrf(token_sesion, post):
            if self._quiere_json(req):
                return req._enviar_json({"error": "testigo CSRF inválido"}, 400)
            return req._enviar_error(400)
        tarea = self.deps["tareas"].obtener(tid)
        if not tarea:
            if self._quiere_json(req):
                return req._enviar_json({"error": "tarea no encontrada"}, 404)
            return req._enviar_error(404)

        def con_aviso(mensaje, solapes=None, codigo_json=400, max_con=1, tipo="error"):
            if self._quiere_json(req):
                datos = {"error": mensaje}
                if solapes is not None:
                    datos["solapes"] = [self._solape_json(s) for s in solapes]
                    datos["max_conexiones"] = max_con
                return req._enviar_json(datos, codigo_json)
            csrf = self._csrf(req, token_sesion)
            return req._enviar_html(vistas.editar_tarea(
                tarea, csrf, mensaje, valores=post, solapes=solapes,
                max_conexiones=max_con, alerta_tipo=tipo, marco=self._marco()))

        # Época o fecha y hora, como al crear: el JS de la capa visual manda
        # `inicio_ts`/`fin_ts` y se ahorra el formato de los campos de fecha.
        inicio = self._tiempo_de_formulario(post, "inicio_ts", "fecha_inicio", "hora_inicio")
        fin = self._tiempo_de_formulario(post, "fin_ts", "fecha_fin", "hora_fin")
        if inicio is None or fin is None:
            return con_aviso("Fecha u hora no válidas.")

        mover_a = ""
        if post.get("mover"):
            mover_a = post.get("mover_a", "").strip()
            err = self._validar_destino(mover_a)
            if err:
                return con_aviso(err)

        # El aviso de solape también al editar: mover una tarea a la hora de
        # otra es exactamente igual de conflictivo que crearla ahí.
        conflicto, solapes, max_con = self._conflicto_solape(inicio, fin,
                                                             excluir_id=tid)
        if conflicto and not post.get("confirmar_solape"):
            return con_aviso("se solapa con otras grabaciones", solapes=solapes,
                             codigo_json=409, max_con=max_con, tipo="solape")

        try:
            self.deps["tareas"].editar(tid, {
                "titulo": post.get("titulo", "").strip(),
                "inicio_ts": inicio,
                "fin_ts": fin,
                "mover_a": mover_a or None,
                "margen_antes_s": self._margen_min(post, "margen_antes_min"),
                "margen_despues_s": self._margen_min(post, "margen_despues_min"),
                "repetir": (str(post.get("repetir", "")).strip() or None),
            })
        except ValueError as e:
            return con_aviso(str(e))

        if self._quiere_json(req):
            return req._enviar_json({"tarea": self.deps["tareas"].obtener(tid)})
        return req._redirigir("/tareas")

    def api_solapes(self, req, token_sesion, sesion):
        """¿Dónde choca esta ventana? Para avisar mientras se rellena."""
        qs = {k: v[0] for k, v in urllib.parse.parse_qs(
            urllib.parse.urlparse(req.path).query).items()}
        try:
            inicio = float(qs.get("inicio_ts", ""))
            fin = float(qs.get("fin_ts", ""))
        except ValueError:
            return req._enviar_json({"error": "hacen falta inicio_ts y fin_ts en época"}, 400)
        if fin <= inicio:
            return req._enviar_json({"error": "la hora de fin debe ser posterior a la de inicio"}, 400)
        excluir = (qs.get("excluir") or "").strip() or None
        conflicto, solapes, max_con = self._conflicto_solape(inicio, fin,
                                                             excluir_id=excluir)
        req._enviar_json({
            "solapes": [self._solape_json(s) for s in solapes],
            "max_conexiones": max_con,
            "conflicto": conflicto,
        })

    def tarea_borrar(self, req, token_sesion, sesion, tid):
        post = req._leer_post()
        if not req._comprobar_csrf(token_sesion, post):
            if self._quiere_json(req):
                return req._enviar_json({"error": "testigo CSRF inválido"}, 400)
            return req._enviar_error(400)
        tarea = self.deps["tareas"].obtener(tid)
        if not tarea:
            if self._quiere_json(req):
                return req._enviar_json({"error": "tarea no encontrada"}, 404)
            return req._enviar_error(404)

        if tarea.get("estado") == "grabando" and tarea.get("cerrando_ts"):
            return self._rechazar_cierre(req)

        # Cancelar una grabación que está en marcha no es borrar una línea de una
        # lista: pide una confirmación expresa. Sin ella no se hace nada, y el
        # botón de la página de confirmación reenvía con `confirmar=1`.
        if tarea.get("estado") == "grabando" and not self._campos_confirmar(post).get("confirmar"):
            if self._quiere_json(req):
                return req._enviar_json({"error": "hace falta confirmar",
                                         "confirmar": True}, 409)
            csrf = self._csrf(req, token_sesion)
            return req._enviar_html(vistas.confirmar_borrado(
                tarea, csrf, marco=self._marco()))

        try:
            self.deps["tareas"].borrar(tid)
        except ValueError:
            return self._rechazar_cierre(req)     # acabó de cerrar entre medias
        self.deps["log"].info("tarea borrada %s", tid)
        if self._quiere_json(req):
            return req._enviar_json({"borrada": tid})
        return req._redirigir("/tareas")

    def _rechazar_cierre(self, req):
        """409: la grabación ya está cerrando y no admite parar ni cancelar."""
        if self._quiere_json(req):
            return req._enviar_json({"error": MENSAJE_CERRANDO}, 409)
        return req._enviar_error(409, MENSAJE_CERRANDO)

    def tarea_parar(self, req, token_sesion, sesion, tid):
        """Para una grabación en marcha y se queda con lo grabado."""
        post = req._leer_post()
        if not req._comprobar_csrf(token_sesion, post):
            if self._quiere_json(req):
                return req._enviar_json({"error": "testigo CSRF inválido"}, 400)
            return req._enviar_error(400)
        tarea = self.deps["tareas"].obtener(tid)
        if not tarea:
            if self._quiere_json(req):
                return req._enviar_json({"error": "tarea no encontrada"}, 404)
            return req._enviar_error(404)
        if tarea.get("estado") != "grabando":
            mensaje = "Solo se puede parar una tarea que está grabando."
            if self._quiere_json(req):
                return req._enviar_json({"error": mensaje}, 409)
            return req._enviar_error(409, mensaje)
        if tarea.get("cerrando_ts"):
            return self._rechazar_cierre(req)

        if not self._campos_confirmar(post).get("confirmar"):
            if self._quiere_json(req):
                return req._enviar_json({"error": "hace falta confirmar",
                                         "confirmar": True}, 409)
            csrf = self._csrf(req, token_sesion)
            return req._enviar_html(vistas.confirmar_parar(
                tarea, csrf, marco=self._marco()))

        try:
            self.deps["tareas"].parar(tid)
        except ValueError as e:
            # La grabación pudo cerrar o acabar entre la comprobación y la orden.
            if self._quiere_json(req):
                return req._enviar_json({"error": str(e)}, 409)
            return req._enviar_error(409, str(e))
        if self._quiere_json(req):
            return req._enviar_json({"parada": tid})
        return req._redirigir("/tareas")

    @staticmethod
    def _campos_confirmar(post):
        # `_leer_post` devuelve listas por clave; aquí solo hace falta mirar una.
        valor = post.get("confirmar")
        if isinstance(valor, list):
            valor = valor[0] if valor else ""
        return {"confirmar": valor or ""}

    def _tarea_al_dia(self, tid):
        """La tarea, con lo que el grabador sabe si está en marcha.

        El almacén solo se escribe al terminar la grabación: mientras dura, lo
        que hay en `tareas.json` son los bytes y los cortes de cuando empezó
        —o sea, ninguno—. El grabador lleva el estado de verdad en su propio
        diccionario, que es el que enseña `/estado`, y el detalle tiene que
        mirar ahí también. Sin esto, una grabación en curso decía «ningún
        corte» llevara los que llevara.
        """
        tarea = self.deps["tareas"].obtener(tid)
        if not tarea:
            return None
        planificador = self.deps.get("planificador")
        if not planificador:
            return tarea
        for viva in planificador.tareas_en_curso():
            if viva.get("id") == tid:
                return {**tarea, **viva}
        return tarea

    def tarea_detalle(self, req, token_sesion, sesion, tid):
        """La página de detalle de una tarea."""
        self._renovar_cookie(req, token_sesion)
        tarea = self._tarea_al_dia(tid)
        if not tarea:
            return req._enviar_error(404)
        csrf = self._csrf(req, token_sesion)
        req._enviar_html(vistas.detalle_tarea(tarea, self._tarea_detalle(tarea),
                                              csrf, marco=self._marco()))

    def api_tarea(self, req, token_sesion, sesion, tid):
        """La tarea entera en JSON, con el detalle enriquecido."""
        tarea = self._tarea_al_dia(tid)
        if not tarea:
            return req._enviar_json({"error": "tarea no encontrada"}, 404)
        req._enviar_json({**tarea, **self._tarea_detalle(tarea)})

    def _tarea_detalle(self, tarea):
        """Lo que suma el detalle sobre la tarea guardada.

        Los cortes del grabador son segundos desde que ARRANCÓ la grabación,
        no desde la hora programada: para saber a qué hora de la tarde fue cada
        hueco hace falta `empezo_ts`, que es el ancla.
        """
        tid = tarea.get("id")
        # El ancla de los cortes es cuándo llegó la PRIMERA imagen, no cuándo
        # arrancó la tarea: la línea de tiempo del fichero empieza ahí. En una
        # grabación que tardó media hora en conectar, colgarlos de `empezo_ts`
        # los situaba media hora antes de donde de verdad están.
        empezo = tarea.get("primer_byte_ts") or tarea.get("empezo_ts")
        cortes = []
        for c in (tarea.get("cortes") or []):
            ini_s = c.get("inicio_s", 0)
            fin_s = c.get("fin_s", 0)
            item = {"inicio_s": ini_s, "fin_s": fin_s,
                    "duracion_s": round(fin_s - ini_s, 3)}
            if empezo:
                item["inicio_ts"] = empezo + ini_s
                item["fin_ts"] = empezo + fin_s
            cortes.append(item)

        ficheros_detalle = []
        for f in self.ficheros_crudos(tarea):
            existe = bool(f) and os.path.isfile(f)
            ficheros_detalle.append({
                "ruta": f, "nombre": os.path.basename(f or ""),
                "bytes": os.path.getsize(f) if existe else 0,
                "existe": existe})
            srt = str(Path(f).with_suffix(".srt")) if f else None
            if srt and srt != f and os.path.isfile(srt):
                # El subtítulo de los cortes, si existe, es parte de la
                # grabación: en el detalle tiene que estar.
                ficheros_detalle.append({
                    "ruta": srt, "nombre": os.path.basename(srt),
                    "bytes": os.path.getsize(srt), "existe": True})

        duracion_programada = None
        if tarea.get("fin_ts") and tarea.get("inicio_ts"):
            duracion_programada = int(tarea["fin_ts"] - tarea["inicio_ts"])
        duracion_grabada = None
        desde = tarea.get("primer_byte_ts") or tarea.get("empezo_ts")
        if desde and tarea.get("termino_ts"):
            huecos = sum(max(0.0, c.get("fin_s", 0) - c.get("inicio_s", 0))
                         for c in (tarea.get("cortes") or []))
            duracion_grabada = round(tarea["termino_ts"] - desde - huecos, 1)

        # Cómo fue el arranque, que es la mitad de la historia que faltaba: una
        # grabación que tarda veinticinco minutos en conectar no tiene cortes,
        # tiene un principio que no existe, y eso no se puede contar con la
        # misma palabra.
        en_curso = tarea.get("estado") == "grabando"
        primer_byte = tarea.get("primer_byte_ts")
        espera_s = None
        if primer_byte and tarea.get("empezo_ts"):
            espera_s = round(primer_byte - tarea["empezo_ts"], 1)
        elif not primer_byte and tarea.get("empezo_ts"):
            # Todavía no ha llegado nada: la espera es lo que lleva intentándolo.
            hasta = time.time() if en_curso else (tarea.get("termino_ts") or time.time())
            espera_s = round(hasta - tarea["empezo_ts"], 1)
        senal = {
            "llego": bool(primer_byte),
            "primer_byte_ts": primer_byte,
            "espera_s": espera_s,
            "intentos_arranque": tarea.get("intentos_arranque") or 0,
            "intentos": tarea.get("intentos") or 0,
            "en_curso": en_curso,
        }

        registro = []
        try:
            with open(self.deps["config"].registro_path, "r",
                      encoding="utf-8", errors="replace") as f:
                registro = [l.rstrip("\n") for l in f if tid in l][-200:]
        except OSError:
            pass

        descargas = [{"n": i, "url": "/descargar/%s?n=%d" % (tid, i),
                      "nombre": os.path.basename(f)}
                     for i, f in enumerate(self.ficheros_de(tarea))]

        return {"cortes": cortes, "ficheros_detalle": ficheros_detalle,
                "duracion_programada_s": duracion_programada,
                "duracion_grabada_s": duracion_grabada,
                "senal": senal,
                "registro": registro, "descargas": descargas}

    @staticmethod
    def ficheros_crudos(tarea):
        """Todos los ficheros que la tarea dice haber dejado, estén o no.

        A diferencia de `ficheros_de` (para descargar), este no filtra por
        existencia ni por estado: el detalle tiene que poder decir «este ya no
        está», que es información.
        """
        candidatos = list(tarea.get("ficheros") or [])
        ultimo = tarea.get("fichero")
        if ultimo and ultimo not in candidatos:
            candidatos.append(ultimo)
        return [f for f in candidatos if f]

    def tarea_duplicar(self, req, token_sesion, sesion, tid):
        """Copia la tarea mañana (en hora local) y manda ajustarla.

        «Mañana» en hora local, no `+86400` segundos: duplicar una reposición
        de las 21:00 tiene que dar las 21:00 del día siguiente, también después
        del cambio de hora. Y si mañana ya pasó —o la máquina venía de un apagón—
        se siguen sumando días hasta caer en el futuro.
        """
        if not req._comprobar_csrf(token_sesion, req._leer_post()):
            if self._quiere_json(req):
                return req._enviar_json({"error": "testigo CSRF inválido"}, 400)
            return req._enviar_error(400)
        tarea = self.deps["tareas"].obtener(tid)
        if not tarea:
            if self._quiere_json(req):
                return req._enviar_json({"error": "tarea no encontrada"}, 404)
            return req._enviar_error(404)

        desde = time.time()
        # El primer día se suma SIEMPRE: duplicar es «mañana, igual», y una
        # copia con la misma ventana que la original sería la gema de ésta
        # (y `crear` no duplica gemelas). Si mañana sigue cayendo en el pasado
        # —la tarea era de ayer—, se siguen sumando días hasta que no.
        ini = datetime.fromtimestamp(tarea["inicio_ts"]) + timedelta(days=1)
        fin = datetime.fromtimestamp(tarea["fin_ts"]) + timedelta(days=1)
        while ini.timestamp() < desde:
            ini += timedelta(days=1)
            fin += timedelta(days=1)
        nueva = self.deps["tareas"].crear(
            canal_id=tarea.get("canal_id"),
            canal_nombre=tarea.get("canal_nombre", ""),
            grupo=tarea.get("grupo", ""),
            titulo=tarea.get("titulo", ""),
            inicio_ts=ini.timestamp(),
            fin_ts=fin.timestamp(),
            mover_a=tarea.get("mover_a"),
            margen_antes_s=tarea.get("margen_antes_s"),
            margen_despues_s=tarea.get("margen_despues_s"),
            repetir=None,
        )
        self.deps["log"].info("tarea %s duplicada como %s", tid, nueva["id"])
        if self._quiere_json(req):
            return req._enviar_json({"tarea": nueva})
        # A la pantalla de editar: lo normal al duplicar es querer cambiar algo.
        return req._redirigir("/tarea/%s" % nueva["id"])

    def api_tareas(self, req, token_sesion, sesion):
        """Las tareas en JSON para la agenda visual.

        Sin filtros: todas las activas y las últimas cien terminadas, que es el
        mismo corte que enseña la lista HTML. `desde_ts`/`hasta_ts` filtran por
        solape con esa ventana —una tarea entra si toca la ventana, no si cae
        entera dentro—; `estado` acepta varios separados por coma.
        """
        self._renovar_cookie(req, token_sesion)
        qs = {k: v[0] for k, v in urllib.parse.parse_qs(
            urllib.parse.urlparse(req.path).query).items()}
        try:
            desde = float(qs["desde_ts"]) if qs.get("desde_ts") else None
            hasta = float(qs["hasta_ts"]) if qs.get("hasta_ts") else None
        except ValueError:
            return req._enviar_json({"error": "desde_ts y hasta_ts van en época"}, 400)
        estados = [e.strip() for e in (qs.get("estado") or "").split(",") if e.strip()]

        todas = self.deps["tareas"].listar()
        if estados:
            seleccion = [t for t in todas if t.get("estado") in estados]
        else:
            seleccion, terminadas = [], 0
            for t in todas:          # `listar` viene de la más reciente a la más vieja
                if t.get("estado") in ESTADOS_FINALES:
                    terminadas += 1
                    if terminadas > 100:
                        continue
                seleccion.append(t)
        if desde is not None and hasta is not None and hasta > desde:
            seleccion = [t for t in seleccion
                         if t.get("inicio_ts", 0) < hasta and desde < t.get("fin_ts", 0)]
        elif desde is not None:
            seleccion = [t for t in seleccion if t.get("fin_ts", 0) > desde]
        elif hasta is not None:
            seleccion = [t for t in seleccion if t.get("inicio_ts", 0) < hasta]

        req._enviar_json({
            "tareas": seleccion,
            "max_conexiones": self._max_conexiones(),
            "hora_ts": time.time(),
        })

    def _max_conexiones(self):
        try:
            return max(1, int(self.deps["config"].get("max_conexiones", 1)))
        except (TypeError, ValueError):
            return 1

    def api_estimacion(self, req, token_sesion, sesion):
        """Cuánto puede ocupar una grabación de N segundos en este canal."""
        qs = {k: v[0] for k, v in urllib.parse.parse_qs(
            urllib.parse.urlparse(req.path).query).items()}
        try:
            canal_id = int(qs.get("canal_id", ""))
            segundos = float(qs.get("segundos", ""))
        except ValueError:
            return req._enviar_json({"error": "hacen falta canal_id y segundos"}, 400)
        if segundos <= 0:
            return req._enviar_json({"error": "segundos debe ser mayor que cero"}, 400)
        bps, muestras = self.deps["tareas"].caudal_del_canal(canal_id)
        req._enviar_json({
            "bytes": int(bps * segundos) if bps else None,
            "bytes_por_segundo": int(bps) if bps else None,
            "muestras": muestras,
        })

    # ---- descarga de lo grabado ---------------------------------------
    def descargar(self, req, token_sesion, sesion, tid):
        """Baja el fichero de una tarea terminada.

        Se baja **por tarea**, nunca por ruta: el navegador dice qué tarea
        quiere y es el programa quien sabe dónde está su fichero. Pedir aquí una
        ruta cualquiera sería abrir el disco entero por una URL.
        """
        tarea = self.deps["tareas"].obtener(tid)
        if not tarea:
            return req._enviar_error(404, "esa tarea no existe")

        ficheros = self.ficheros_de(tarea)
        if not ficheros:
            return req._enviar_error(404, "esa tarea no dejó ningún fichero")

        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
        try:
            n = int(qs.get("n", ["0"])[0])
        except ValueError:
            n = 0
        if not 0 <= n < len(ficheros):
            n = 0

        camino = ficheros[n]
        self.deps["log"].info("descargando %s", os.path.basename(camino))
        req._enviar_fichero(camino, os.path.basename(camino))

    @staticmethod
    def ficheros_de(tarea):
        """Los ficheros de una tarea que siguen estando en el disco."""
        if tarea.get("estado") not in ("hecha", "parcial"):
            return []
        candidatos = list(tarea.get("ficheros") or [])
        ultimo = tarea.get("fichero")
        if ultimo and ultimo not in candidatos:
            candidatos.append(ultimo)
        return [f for f in candidatos if f and os.path.isfile(f)]

    # ---- explorador de grabaciones ------------------------------------
    @staticmethod
    def _campo(post, clave):
        """El primer valor de un campo de `_leer_post` (que devuelve listas)."""
        valor = post.get(clave)
        if isinstance(valor, list):
            valor = valor[0] if valor else ""
        return valor or ""

    def _pagina_grabaciones(self, req, token_sesion, orden, dir, alerta=None,
                            alerta_tipo="error"):
        carpeta = self.deps["config"].grabaciones_dir
        filas = []
        try:
            filas = grabaciones.listar(carpeta, orden, dir)
        except OSError as e:
            alerta = ("No se puede leer la carpeta de grabaciones (%s): %s. "
                      "Revisa la ruta en Opciones." % (carpeta, e))
            alerta_tipo = "error"
        ocupado = grabaciones.uso(filas)
        marco = self._marco()
        req._enviar_html(vistas.grabaciones(
            filas, self._csrf(req, token_sesion), orden, dir, disco=marco["disco"],
            ocupado=ocupado, alerta=alerta, alerta_tipo=alerta_tipo, marco=marco))

    def grabaciones_pagina(self, req, token_sesion, sesion):
        self._renovar_cookie(req, token_sesion)
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
        orden, dir = grabaciones.normalizar_orden(qs.get("orden", [""])[0], qs.get("dir", [""])[0])
        aviso = (self._aviso_borradas(qs.get("borradas", [""])[0],
                                      qs.get("en_curso", [""])[0])
                 or self._aviso_borrada(qs.get("borrada", [""])[0]))
        self._pagina_grabaciones(
            req, token_sesion, orden, dir, alerta=aviso, alerta_tipo="ok")

    @staticmethod
    def _entero_no_negativo(valor):
        """El número del aviso, o None si no es un entero no negativo."""
        try:
            numero = int(str(valor).strip())
        except (TypeError, ValueError):
            return None
        return numero if numero >= 0 else None

    def _aviso_borradas(self, borradas, en_curso):
        """«Borradas N grabaciones.» y cuántas siguen grabándose, si las hay."""
        cuantas = self._entero_no_negativo(borradas)
        if not cuantas:
            return None
        aviso = ("Borrada 1 grabación." if cuantas == 1
                 else "Borradas %d grabaciones." % cuantas)
        siguen = self._entero_no_negativo(en_curso)
        if siguen:
            aviso += (" 1 sigue grabándose y no se ha tocado." if siguen == 1
                      else " %d siguen grabándose y no se han tocado." % siguen)
        return aviso

    def _aviso_borrada(self, ruta_relativa):
        """«Borrada: …» solo si ese fichero de verdad ya no está."""
        if not ruta_relativa:
            return None
        try:
            ruta = grabaciones.resolver(self.deps["config"].grabaciones_dir, ruta_relativa)
        except ValueError:
            return None
        return None if ruta.exists() else "Borrada: %s" % ruta.name

    def _rechazo_grabacion(self, req, error, nombre):
        """Contesta al fallo de una ruta: 400 fuera de la carpeta, 409 `.part`,
        404 si ya no está. En JSON o en texto, como el resto de rutas."""
        if isinstance(error, grabaciones.GrabacionEnCurso):
            codigo = 409
        elif isinstance(error, FileNotFoundError):
            codigo = 404
        else:
            codigo = 400
        mensaje = str(error)
        self.deps["log"].warning("grabaciones: %s rechazado (%d): %s", nombre, codigo, mensaje)
        if self._quiere_json(req):
            return req._enviar_json({"error": mensaje}, codigo)
        return req._enviar_error(codigo, mensaje)

    def grabaciones_descargar(self, req, token_sesion, sesion):
        """Baja un fichero de la carpeta de grabaciones, por su ruta relativa."""
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
        pedida = qs.get("f", [""])[0]
        carpeta = self.deps["config"].grabaciones_dir
        try:
            fila = grabaciones.detalle(carpeta, pedida)
            if fila["en_curso"]:
                raise grabaciones.GrabacionEnCurso(
                    "%s sigue grabándose: no se puede descargar" % fila["nombre"])
        except (ValueError, OSError) as e:
            return self._rechazo_grabacion(req, e, pedida)
        self.deps["log"].info("descargando %s", fila["ruta_relativa"])
        req._enviar_fichero(str(fila["ruta"]), fila["nombre"])

    def grabaciones_borrar(self, req, token_sesion, sesion):
        post = req._leer_post()
        if not req._comprobar_csrf(token_sesion, post):
            if self._quiere_json(req):
                return req._enviar_json({"error": "testigo CSRF inválido"}, 400)
            return req._enviar_error(400)
        pedida = self._campo(post, "f")
        orden, dir = grabaciones.normalizar_orden(self._campo(post, "orden"), self._campo(post, "dir"))
        carpeta = self.deps["config"].grabaciones_dir
        try:
            fila = grabaciones.detalle(carpeta, pedida)
            if fila["en_curso"]:
                raise grabaciones.GrabacionEnCurso(
                    "%s sigue grabándose: páralo o cancélalo desde Tareas" % fila["nombre"])
        except (ValueError, OSError) as e:
            return self._rechazo_grabacion(req, e, pedida)

        if not self._campo(post, "confirmar"):
            if self._quiere_json(req):
                return req._enviar_json({"error": "hace falta confirmar",
                                         "confirmar": True}, 409)
            return req._enviar_html(vistas.confirmar_borrar_grabacion(
                fila, self._csrf(req, token_sesion), orden, dir, marco=self._marco()))

        try:
            quitadas = grabaciones.borrar(carpeta, pedida)
        except (ValueError, FileNotFoundError) as e:
            return self._rechazo_grabacion(req, e, pedida)
        except OSError as e:
            self.deps["log"].error("no se pudo borrar %s: %s", pedida, e)
            if self._quiere_json(req):
                return req._enviar_json({"error": str(e)}, 500)
            return self._pagina_grabaciones(
                req, token_sesion, orden, dir,
                alerta="No se pudo borrar %s: %s." % (fila["nombre"], e))
        self.deps["log"].info("grabación borrada por el usuario: %s", ", ".join(quitadas))
        if self._quiere_json(req):
            return req._enviar_json({"borradas": quitadas})
        return req._redirigir("/grabaciones?" + urllib.parse.urlencode(
            {"orden": orden, "dir": dir, "borrada": fila["ruta_relativa"]}))

    def grabaciones_borrar_todas(self, req, token_sesion, sesion):
        post = req._leer_post()
        if not req._comprobar_csrf(token_sesion, post):
            if self._quiere_json(req):
                return req._enviar_json({"error": "testigo CSRF inválido"}, 400)
            return req._enviar_error(400)
        orden, dir = grabaciones.normalizar_orden(self._campo(post, "orden"), self._campo(post, "dir"))
        carpeta = self.deps["config"].grabaciones_dir
        try:
            filas = grabaciones.listar(carpeta, orden, dir)
        except OSError as e:
            self.deps["log"].error("no se pudo leer la carpeta de grabaciones: %s", e)
            if self._quiere_json(req):
                return req._enviar_json({"error": str(e)}, 500)
            return self._pagina_grabaciones(req, token_sesion, orden, dir)

        if not self._campo(post, "confirmar"):
            if self._quiere_json(req):
                return req._enviar_json({"error": "hace falta confirmar",
                                         "confirmar": True}, 409)
            if not any(not f["en_curso"] for f in filas):
                return req._redirigir("/grabaciones?" + urllib.parse.urlencode(
                    {"orden": orden, "dir": dir}))
            return req._enviar_html(vistas.confirmar_borrar_todas(
                filas, self._csrf(req, token_sesion), orden, dir, marco=self._marco()))

        try:
            resultado = grabaciones.borrar_todas(carpeta)
        except OSError as e:
            self.deps["log"].error("no se pudo borrar la carpeta de grabaciones: %s", e)
            if self._quiere_json(req):
                return req._enviar_json({"error": str(e)}, 500)
            return self._pagina_grabaciones(req, token_sesion, orden, dir)

        self.deps["log"].info("grabaciones borradas por el usuario: %d",
                              resultado["borradas"])
        for ruta, motivo in resultado["fallos"]:
            self.deps["log"].error("no se pudo borrar %s: %s", ruta, motivo)
        if self._quiere_json(req):
            return req._enviar_json({
                "borradas": resultado["quitadas"],
                "en_curso": resultado["en_curso"],
                "fallos": [{"f": ruta, "motivo": motivo}
                           for ruta, motivo in resultado["fallos"]],
            })
        if resultado["fallos"]:
            ruta, motivo = resultado["fallos"][0]
            return self._pagina_grabaciones(
                req, token_sesion, orden, dir,
                alerta="Borradas %d. No se pudieron borrar %d; la primera, %s: %s."
                       % (resultado["borradas"], len(resultado["fallos"]),
                          Path(ruta).name, motivo))
        return req._redirigir("/grabaciones?" + urllib.parse.urlencode(
            {"orden": orden, "dir": dir, "borradas": resultado["borradas"],
             "en_curso": resultado["en_curso"]}))

    # ---- reproductor ---------------------------------------------------
    def _fila_reproductible(self, req, pedida, siempre_json=False):
        """La fila de un fichero reproducible, o la respuesta de rechazo.

        Devuelve `(fila, None)` si vale; `(None, respuesta)` si no.
        """
        try:
            fila = grabaciones.detalle(self.deps["config"].grabaciones_dir, pedida)
            if fila["en_curso"]:
                raise grabaciones.GrabacionEnCurso(
                    "%s sigue grabándose: no se puede reproducir" % fila["nombre"])
            if not reproductor.es_reproducible(fila["nombre"]):
                raise ValueError(
                    "ese fichero no es un vídeo reproducible: %s" % fila["nombre"])
        except (ValueError, OSError) as e:
            if siempre_json:
                codigo = (409 if isinstance(e, grabaciones.GrabacionEnCurso)
                          else 404 if isinstance(e, FileNotFoundError) else 400)
                self.deps["log"].warning(
                    "reproductor: %s rechazado (%d): %s", pedida, codigo, e)
                return None, req._enviar_json({"error": str(e)}, codigo)
            return None, self._rechazo_grabacion(req, e, pedida)
        return fila, None

    def _calidad_de(self, req, qs, siempre_texto=False, siempre_json=False):
        """(calidad, None) si vale; (None, respuesta) si no."""
        calidad = qs.get("calidad", [""])[0] or reproductor.CALIDAD_DEFECTO
        if calidad in reproductor.CALIDADES:
            return calidad, None
        mensaje = "calidad desconocida: %s" % calidad
        if siempre_json or (not siempre_texto and self._quiere_json(req)):
            return None, req._enviar_json({"error": mensaje}, 400)
        return None, req._enviar_error(400, mensaje)

    def grabaciones_ver(self, req, token_sesion, sesion):
        """La página del reproductor de una grabación."""
        self._renovar_cookie(req, token_sesion)
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
        pedida = qs.get("f", [""])[0]
        fila, rechazo = self._fila_reproductible(req, pedida)
        if fila is None:
            return rechazo
        calidad, rechazo = self._calidad_de(req, qs, siempre_texto=True)
        if calidad is None:
            return rechazo
        preparador = self.deps.get("reproductor")
        if preparador is None:
            mensaje = "el reproductor no está disponible"
            if self._quiere_json(req):
                return req._enviar_json({"error": mensaje}, 503)
            return req._enviar_error(503, mensaje)
        reintentar = bool(qs.get("reintentar", [""])[0])
        estado = preparador.estado(fila["ruta"], calidad)
        if estado["estado"] == "sin_preparar" or (
                estado["estado"] == "error" and reintentar):
            try:
                estado = preparador.preparar(fila["ruta"], calidad)
            except OSError as e:
                estado = {
                    "clave": estado["clave"],
                    "estado": "error",
                    "progreso": 0,
                    "error": "no se pudo preparar el vídeo: %s" % e,
                }
        estados = {q: preparador.estado(fila["ruta"], q)
                   for q in reproductor.CALIDADES}
        req._enviar_html(vistas.ver_grabacion(
            fila, estado, self._csrf(req, token_sesion), marco=self._marco(),
            calidad=calidad, estados=estados))

    def grabaciones_stream(self, req, token_sesion, sesion):
        """Sirve el MP4 preparado, inline y con soporte de `Range`."""
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
        pedida = qs.get("f", [""])[0]
        fila, rechazo = self._fila_reproductible(req, pedida)
        if fila is None:
            return rechazo
        calidad, rechazo = self._calidad_de(req, qs)
        if calidad is None:
            return rechazo
        preparador = self.deps.get("reproductor")
        if preparador is None:
            mensaje = "el reproductor no está disponible"
            if self._quiere_json(req):
                return req._enviar_json({"error": mensaje}, 503)
            return req._enviar_error(503, mensaje)
        destino = preparador.listo(fila["ruta"], calidad)
        if destino is None:
            mensaje = "el vídeo aún no está preparado"
            if self._quiere_json(req):
                return req._enviar_json({"error": mensaje}, 409)
            return req._enviar_error(409, mensaje)
        descargar = bool(qs.get("descargar", [""])[0])
        if descargar:
            nombre = Path(fila["nombre"]).stem + " (%s).mp4" % calidad
        else:
            nombre = Path(fila["nombre"]).with_suffix(".mp4").name
        req._enviar_fichero(str(destino), nombre, inline=not descargar)

    def api_player(self, req, token_sesion, sesion):
        """El estado de preparación de una grabación, siempre en JSON."""
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query)
        pedida = qs.get("f", [""])[0]
        fila, rechazo = self._fila_reproductible(req, pedida, siempre_json=True)
        if fila is None:
            return rechazo
        calidad, rechazo = self._calidad_de(req, qs, siempre_json=True)
        if calidad is None:
            return rechazo
        preparador = self.deps.get("reproductor")
        if preparador is None:
            return req._enviar_json(
                {"error": "el reproductor no está disponible"}, 503)
        try:
            estado = preparador.estado(fila["ruta"], calidad)
        except FileNotFoundError as e:
            return req._enviar_json({"error": str(e)}, 404)
        except ValueError as e:
            return req._enviar_json({"error": str(e)}, 400)
        return req._enviar_json(estado, 200)

    # ---- catch-up ------------------------------------------------------
    def _canales_con_archivo(self):
        catalogo = self.deps.get("catalogo")
        canales = catalogo.canales() if catalogo else []
        with_archive = [c for c in canales
                        if str(c.get("tv_archive", "")).strip() == "1"]
        with_archive.sort(key=lambda c: (str(c.get("category_name", "")).casefold(),
                                         str(c.get("name", "")).casefold()))
        return with_archive

    def _datos_catchup(self, canal_param, ini_txt="", fin_txt="", celda_txt=""):
        """Canales, canal elegido, días y franja validada para la vista."""
        canales = self._canales_con_archivo()
        canal = None
        for c in canales:
            if str(c.get("stream_id")) == str(canal_param):
                canal = c
                break
        ahora = datetime.now()
        dias = []
        ini = fin = None
        if canal:
            dias = catchup.dias(canal.get("tv_archive_duration"), ahora)
            n_dias = len(dias)

            def parsear(texto):
                texto = (texto or "").strip()
                if not texto:
                    return None
                try:
                    dt = catchup.parsear_celda(texto)
                except ValueError:
                    return None
                if not catchup.disponible(dt, ahora, n_dias):
                    return None
                return dt

            ini = parsear(ini_txt)
            fin = parsear(fin_txt)
            celda = parsear(celda_txt)
            if celda is not None:
                if ini is None:
                    ini, fin = celda, None
                elif fin is None:
                    fin = celda
                else:
                    ini, fin = celda, None
            if ini and fin and fin < ini:
                ini, fin = fin, ini
        return canales, canal, dias, ini, fin, ahora

    def _pagina_catchup(self, req, token_sesion, alerta=None, alerta_tipo="error",
                        canal_param="", ini_txt="", fin_txt="", codigo=200):
        canales, canal, dias, ini, fin, ahora = self._datos_catchup(
            canal_param, ini_txt, fin_txt)
        csrf = self._csrf(req, token_sesion)
        html = vistas.catchup(
            canales, canal, dias, ini, fin, csrf,
            estado=self._estado_catchup(), alerta=alerta, alerta_tipo=alerta_tipo,
            marco=self._marco(), ahora=ahora)
        return req._enviar_html(html, codigo)

    def _error_catchup(self, req, token_sesion, canal_param, ini_txt,
                       fin_txt, mensaje, codigo):
        if self._quiere_json(req):
            return req._enviar_json({"error": mensaje}, codigo)
        return self._pagina_catchup(
            req, token_sesion, alerta=mensaje, alerta_tipo="error",
            canal_param=canal_param, ini_txt=ini_txt, fin_txt=fin_txt,
            codigo=codigo)

    def catchup_get(self, req, token_sesion, sesion):
        self._renovar_cookie(req, token_sesion)
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.path).query,
                                   keep_blank_values=True)
        canales, canal, dias, ini, fin, ahora = self._datos_catchup(
            qs.get("canal", [""])[0], qs.get("ini", [""])[0],
            qs.get("fin", [""])[0], qs.get("celda", [""])[0])
        csrf = self._csrf(req, token_sesion)
        req._enviar_html(vistas.catchup(
            canales, canal, dias, ini, fin, csrf,
            estado=self._estado_catchup(), marco=self._marco(), ahora=ahora))

    def catchup_descargar(self, req, token_sesion, sesion):
        post = req._leer_post()
        if not req._comprobar_csrf(token_sesion, post):
            if self._quiere_json(req):
                return req._enviar_json({"error": "testigo CSRF inválido"}, 400)
            return req._enviar_error(400)
        canal_id = self._campo(post, "canal_id")
        ini_txt = self._campo(post, "ini")
        fin_txt = self._campo(post, "fin")
        destino = (self._campo(post, "destino")
                   if "destino" in post else "servidor")
        if destino not in ("servidor", "navegador"):
            return self._error_catchup(
                req, token_sesion, canal_id, ini_txt, fin_txt,
                "destino de descarga no válido", 400)
        catalogo = self.deps.get("catalogo")
        try:
            canal = catalogo.canal_por_id(canal_id) if catalogo else None
        except (TypeError, ValueError):
            canal = None
        if not canal:
            return self._error_catchup(req, token_sesion, canal_id, ini_txt,
                                       fin_txt, "ese canal no existe", 404)
        if str(canal.get("tv_archive", "")).strip() != "1":
            return self._error_catchup(req, token_sesion, canal_id, ini_txt,
                                       fin_txt, "ese canal no tiene archivo (catch-up)",
                                       400)
        try:
            ini_dt, fin_dt, inicio_texto, minutos = catchup.validar_franja(
                ini_txt, fin_txt, canal.get("tv_archive_duration"))
        except ValueError as e:
            return self._error_catchup(req, token_sesion, canal_id, ini_txt,
                                       fin_txt, str(e), 400)
        gestor = self.deps.get("descargas")
        if gestor is None:
            return self._error_catchup(
                req, token_sesion, canal_id, ini_txt, fin_txt,
                "el gestor de descargas no está disponible", 503)

        if destino == "navegador":
            from psr.web.servidor import FlujoDescarga
            salida = [None]

            def abrir_salida(nombre, cancelado):
                self.deps["log"].info(
                    "catch-up: descarga pedida desde la web [navegador]: %s "
                    "%s -> %s (%d min)",
                    canal.get("name", ""), catchup.hora_celda(ini_dt),
                    catchup.hora_celda(fin_dt), minutos)
                salida[0] = FlujoDescarga(req, nombre, cancelado)
                return salida[0]

            try:
                resultado = gestor.transmitir(
                    canal, ini_dt, fin_dt, inicio_texto, minutos, abrir_salida)
            except DescargaEnCurso as e:
                return self._error_catchup(req, token_sesion, canal_id,
                                           ini_txt, fin_txt, str(e), 409)
            if salida[0] is not None and salida[0].iniciado:
                req.close_connection = True
                return
            if self._quiere_json(req):
                error = (resultado or {}).get("error")
                if not error:
                    error = ("descarga cancelada"
                             if (resultado or {}).get("estado") == "cancelada"
                             else "la descarga falló")
                return req._enviar_json({"error": error}, 502)
            return self._pagina_catchup(
                req, token_sesion, canal_param=canal_id, ini_txt=ini_txt,
                fin_txt=fin_txt, codigo=502)

        try:
            descarga = gestor.iniciar(canal, ini_dt, fin_dt, inicio_texto, minutos)
        except DescargaEnCurso as e:
            return self._error_catchup(req, token_sesion, canal_id, ini_txt,
                                       fin_txt, str(e), 409)
        except (OSError, ValueError) as e:
            return self._error_catchup(
                req, token_sesion, canal_id, ini_txt, fin_txt,
                "no se pudo preparar la descarga: %s" % e, 500)
        self.deps["log"].info(
            "catch-up: descarga pedida desde la web [servidor]: %s %s -> %s (%d min)",
            canal.get("name", ""), catchup.hora_celda(ini_dt),
            catchup.hora_celda(fin_dt), minutos)
        if self._quiere_json(req):
            return req._enviar_json({"ok": True, "descarga": descarga})
        url_destino = "/catchup?" + urllib.parse.urlencode({
            "canal": canal_id,
            "ini": catchup.hora_celda(ini_dt),
            "fin": catchup.hora_celda(fin_dt),
        })
        return req._redirigir(url_destino)

    def catchup_cancelar(self, req, token_sesion, sesion):
        post = req._leer_post()
        if not req._comprobar_csrf(token_sesion, post):
            if self._quiere_json(req):
                return req._enviar_json({"error": "testigo CSRF inválido"}, 400)
            return req._enviar_error(400)
        gestor = self.deps.get("descargas")
        cancelada = bool(gestor and gestor.cancelar())
        if self._quiere_json(req):
            return req._enviar_json({"ok": True, "cancelada": cancelada})
        campos = {}
        for clave in ("canal", "ini", "fin"):
            valor = self._campo(post, clave)
            if valor:
                campos[clave] = valor
        destino = "/catchup"
        if campos:
            destino += "?" + urllib.parse.urlencode(campos)
        return req._redirigir(destino)

    # ---- opciones ------------------------------------------------------
    def _pagina_opciones(self, req, token_sesion, valores=None, error=None, ok=None):
        csrf = self._csrf(req, token_sesion)
        return req._enviar_html(vistas.opciones(self.deps["config"], csrf,
                                                error=error, ok=ok,
                                                valores=valores,
                                                marco=self._marco()))

    def opciones_get(self, req, token_sesion, sesion):
        self._renovar_cookie(req, token_sesion)
        csrf = self._csrf(req, token_sesion)
        req._enviar_html(vistas.opciones(self.deps["config"], csrf,
                                         marco=self._marco()))

    def opciones_post(self, req, token_sesion, sesion):
        post = self._post(req)
        if not req._comprobar_csrf(token_sesion, post):
            return req._enviar_error(400)
        cfg = self.deps["config"]

        # Cuenta admin. Si el usuario llega vacío se conserva el que había: con
        # el nombre borrado no habría cuenta, y el programa volvería a la
        # pantalla de «crear cuenta» dejando entrar a cualquiera de la red.
        admin = dict(cfg.get("admin") or {})
        usuario_nuevo = post.get("admin_usuario", "").strip()
        if usuario_nuevo:
            admin["usuario"] = usuario_nuevo
        clave = post.get("admin_clave", "")
        clave2 = post.get("admin_clave2", "")
        clave_cambiada = bool(clave or clave2)
        if clave_cambiada:
            if clave != clave2:
                return self._pagina_opciones(req, token_sesion,
                                             error="Las contraseñas nuevas no coinciden.")
            admin.update(seguridad.hashear_contrasena(clave))
        cfg.set("admin", admin)

        # Panel
        panel = {
            "url": post.get("panel_url", "").rstrip("/"),
            "usuario": post.get("panel_usuario", "").strip(),
            "contrasena": post.get("panel_contrasena", ""),
            "user_agent": post.get("panel_user_agent", "").strip() or "VLC/3.0.20 LibVLC/3.0.20",
            "formato": "m3u8",
        }
        cfg.set("panel", panel)

        # Grabación
        cfg.set("max_conexiones", self._entero(post, "max_conexiones", 1, minimo=1, maximo=10))
        cfg.set("margen_antes_s", self._entero(post, "margen_antes_s", 0, minimo=0, maximo=3600))
        cfg.set("margen_despues_s", self._entero(post, "margen_despues_s", 0, minimo=0, maximo=3600))

        # Carpeta
        cg = post.get("carpeta_grabaciones", "").strip() or None
        if cg:
            err = self._validar_destino(cg)
            if err:
                return self._pagina_opciones(req, token_sesion, error=err)
        cfg.set("carpeta_grabaciones", cg)

        # Web y avisos
        cfg.set("puerto", self._entero(post, "puerto", 8901, minimo=1, maximo=65535))
        cfg.set("cookie_segura", bool(post.get("cookie_segura")))
        cfg.set("webhook_url", post.get("webhook_url", "").strip())

        cfg.guardar()
        # La carpeta nueva tiene que valer para la siguiente tarea, no a partir
        # del siguiente arranque.
        cfg.aplicar_carpeta_grabaciones()
        self.deps["log"].info("opciones guardadas")

        # Contraseña nueva: se cierran TODAS las sesiones, la de quien la cambia
        # también, y se vuelve a entrar con la nueva. Va aquí, ya guardado todo,
        # para que un error de validación de más arriba no deje a nadie fuera.
        if clave_cambiada:
            self.deps["sesiones"].invalidar_todas()
            req._borrar_cookie("sesion")
            self.deps["log"].info("contraseña cambiada: sesiones cerradas")
            if panel["url"] and panel["usuario"] and panel["contrasena"]:
                self.deps["catalogo"].refrescar(forzar=True)
                if self.deps.get("epg"):
                    self.deps["epg"].refrescar_xmltv()
            return req._redirigir("/entrar?clave_cambiada=1")

        # Y si acaban de darnos una cuenta del panel, se pide ya la lista de
        # canales y la programación. Sin esto, el usuario guardaba su cuenta y
        # se encontraba la lista vacía hasta que reiniciara el programa, sin
        # que nada le dijera por qué. Va en segundo plano: la lista tarda casi
        # medio minuto y la página no espera.
        aviso = "Opciones guardadas. El puerto nuevo se aplicará al reiniciar."
        if panel["url"] and panel["usuario"] and panel["contrasena"]:
            self.deps["catalogo"].refrescar(forzar=True)
            if self.deps.get("epg"):
                self.deps["epg"].refrescar_xmltv()
            aviso += " Pidiendo la lista de canales al panel; tarda un poco."

        return self._pagina_opciones(req, token_sesion, ok=aviso)

    def opciones_probar(self, req, token_sesion, sesion):
        """Probar la cuenta del panel SIN guardar nada.

        Sirve para descubrir en el acto que la contraseña está mal, o que hoy
        contesta el operador y no el panel (bloqueo judicial), en lugar de
        enterarse tres días después por una grabación fallida.
        """
        post = self._post(req)
        if not req._comprobar_csrf(token_sesion, post):
            if self._quiere_json(req):
                return req._enviar_json({"ok": False, "error": "testigo CSRF inválido"}, 400)
            return req._enviar_error(400)

        url = post.get("panel_url", "").strip().rstrip("/")
        usuario = post.get("panel_usuario", "").strip()
        contrasena = post.get("panel_contrasena", "")
        user_agent = post.get("panel_user_agent", "").strip() or "VLC/3.0.20 LibVLC/3.0.20"

        def respuesta(ok, mensaje, cuenta=None):
            if self._quiere_json(req):
                if ok:
                    return req._enviar_json({"ok": True, "cuenta": cuenta})
                return req._enviar_json({"ok": False, "error": mensaje})
            return self._pagina_opciones(req, token_sesion, valores=post,
                                         ok=mensaje if ok else None,
                                         error=None if ok else mensaje)

        if not (url and usuario and contrasena):
            return respuesta(False, "faltan la URL, el usuario o la contraseña del panel")

        from psr.xtream import XtreamClient
        try:
            info = XtreamClient(url, usuario, contrasena,
                                user_agent=user_agent).login()
        except Exception as e:
            # `xtream.py` ya traduce: contraseña mala, cuenta no activa,
            # bloqueo judicial, panel caído. Se cuenta tal cual.
            salud = self.deps.get("salud")
            if salud:
                salud.fallo("cuenta", e)
            return respuesta(False, str(e))
        ui = (info or {}).get("user_info") or {}
        cuenta = cuenta_desde_user_info(ui)
        salud = self.deps.get("salud")
        if salud:
            salud.exito("cuenta", ui)

        partes = ["Cuenta activa"]
        if cuenta.get("caduca_ts"):
            partes.append("caduca el %s" % datetime.fromtimestamp(
                cuenta["caduca_ts"]).strftime("%d/%m/%Y"))
        if cuenta.get("max_conexiones") is not None:
            conexiones = "%s conexiones" % cuenta["max_conexiones"]
            if cuenta.get("activas") is not None:
                conexiones += " (%s activa%s)" % (
                    cuenta["activas"], "" if cuenta["activas"] == 1 else "s")
            partes.append(conexiones)
        return respuesta(True, " · ".join(partes), cuenta=cuenta)

    def opciones_probar_aviso(self, req, token_sesion, sesion):
        """Mandar un aviso de prueba a la URL escrita en el formulario.

        A diferencia de los avisos de verdad, este espera: quien pulsa quiere
        leer ahora mismo si llega o no, y la dirección puede ser una que aún
        no ha guardado.
        """
        post = self._post(req)
        if not req._comprobar_csrf(token_sesion, post):
            if self._quiere_json(req):
                return req._enviar_json({"ok": False, "error": "testigo CSRF inválido"}, 400)
            return req._enviar_error(400)
        url = post.get("webhook_url", "").strip()
        ok, mensaje = avisos.probar_aviso(url, self.deps["log"])
        if self._quiere_json(req):
            if ok:
                return req._enviar_json({"ok": True, "mensaje": mensaje})
            return req._enviar_json({"ok": False, "error": mensaje})
        return self._pagina_opciones(req, token_sesion, valores=post,
                                     ok=mensaje if ok else None,
                                     error=None if ok else mensaje)

    # ---- estado y estáticos -------------------------------------------
    def _disco(self):
        """Espacio libre en la carpeta de grabaciones, para el pie y /estado.

        Que quede a la vista es lo que evita el fallo tonto: el disco lleno no
        avisa, simplemente la grabación acaba en 0 bytes.
        """
        ruta = str(self.deps["config"].grabaciones_dir)
        try:
            u = shutil.disk_usage(ruta)
        except OSError:
            return None
        return {"ruta": ruta, "libre_bytes": u.free, "total_bytes": u.total}

    def _marco(self):
        """Lo que la barra enseña en todas las páginas.

        El disco y cuántas grabaciones hay en curso: es lo que uno quiere ver
        sin entrar a mirarlo, y el JS lo va refrescando con `/estado`.
        """
        planificador = self.deps.get("planificador")
        en_curso = planificador.tareas_en_curso() if planificador else []
        return {"disco": self._disco(), "grabando": len(en_curso)}

    def _estado(self):
        """El JSON de /estado: en vivo, próximas, disco y salud del panel."""
        ahora = time.time()
        planificador = self.deps.get("planificador")
        tareas = self.deps.get("tareas")

        grabando = []
        for t in (planificador.tareas_en_curso() if planificador else []):
            grabando.append({
                "id": t.get("id"),
                "canal": t.get("canal_nombre"),
                "canal_id": t.get("canal_id"),
                "titulo": t.get("titulo"),
                "inicio_ts": t.get("inicio_ts"),
                "fin_ts": t.get("fin_ts"),
                "empezo_ts": t.get("empezo_ts"),
                "bytes": t.get("bytes", 0),
                "cortes": len(t.get("cortes") or []),
                "ficheros": len(t.get("ficheros") or []) or (1 if t.get("fichero") else 0),
                # Si el canal todavía no ha soltado un byte, la tarjeta lo dice
                # en vez de enseñar «0 MB» como si fuera el principio normal.
                "primer_byte_ts": t.get("primer_byte_ts"),
                "intentos": t.get("intentos") or 0,
            })

        proximas = []
        if tareas:
            pendientes = sorted((t for t in tareas.listar()
                                 if t.get("estado") == "pendiente"),
                                key=lambda t: t.get("inicio_ts", 0))
            proximas = [{"id": t.get("id"), "canal": t.get("canal_nombre"),
                         "titulo": t.get("titulo"),
                         "inicio_ts": t.get("inicio_ts"),
                         "fin_ts": t.get("fin_ts")}
                        for t in pendientes[:5]]

        salud = self.deps.get("salud")
        panel = {"lista_ts": 0, "lista_canales": None,
                 "epg_ts": 0, "epg_programas": None,
                 "ultimo_exito_ts": 0, "ultimo_error": None,
                 "ultimo_error_ts": None, "bloqueo_judicial": False,
                 "cuenta": None}
        if salud:
            panel.update(salud.resumen())
        catalogo = self.deps.get("catalogo")
        refresco = None
        if catalogo is not None:
            refresco = catalogo.refresco()
            panel["lista_canales"] = len(catalogo.canales())
            # La fecha buena es la de la lista guardada, que es la que hay; la
            # de salud puede ser más vieja si el último refresco falló.
            panel["lista_ts"] = catalogo.fecha_lista() or panel.get("lista_ts") or 0
        epg = self.deps.get("epg")
        if epg is not None:
            panel["epg_programas"] = epg.total_programas()

        return {
            "hora_ts": ahora,
            "hora_servidor": datetime.now().isoformat(timespec="seconds"),
            "grabando": grabando,
            "proximas": proximas,
            "disco": self._disco(),
            "panel": panel,
            # Cómo va la lista si se está pidiendo. Es lo que permite que la
            # página se ponga al día sola en vez de decir «recarga en un rato».
            "catalogo": refresco,
            "catchup": self._estado_catchup(),
        }

    def _estado_catchup(self):
        gestor = self.deps.get("descargas")
        if gestor is None:
            return {"en_curso": None, "ultima": None}
        return gestor.estado()

    def estado(self, req, token_sesion, sesion):
        req._enviar_json(self._estado())

    def estatico(self, req, ruta):
        """Sirve CSS y JS desde psr/web/estatico/."""
        base = os.path.join(os.path.dirname(__file__), "estatico")
        # Evitar salirse de la carpeta.
        ruta_limpia = ruta[len("/estatico/"):]
        ruta_limpia = os.path.normpath(ruta_limpia)
        if ruta_limpia.startswith("..") or os.path.isabs(ruta_limpia):
            return req._enviar_error(403)
        camino = os.path.join(base, ruta_limpia)
        if not os.path.isfile(camino):
            return req._enviar_error(404)
        tipo, _ = mimetypes.guess_type(camino)
        tipo = tipo or "application/octet-stream"
        with open(camino, "rb") as f:
            datos = f.read()
        req.close_connection = True
        req.send_response(200)
        req.send_header("Content-Type", tipo)
        req.send_header("Content-Length", str(len(datos)))
        if tipo == "font/woff2":
            # La letra no cambia nunca, y si llega tarde la página se recoloca.
            req.send_header("Cache-Control", "public, max-age=31536000, immutable")
        req.send_header("Connection", "close")
        req.end_headers()
        req.wfile.write(datos)
        req.wfile.flush()
