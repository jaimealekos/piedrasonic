"""El HTML.

Cadenas de Python y `html.escape`, sin motor de plantillas. Una función por
página, más `base()`, que pone el marco común: la barra de arriba con la marca,
la navegación, el piloto REC y el disco.

La capa visual es hermana del reproductor Piedrasonic: tema
oscuro, acento azul, dorado para los favoritos, tipografía del sistema y tres
columnas en escritorio —grupos · canales · ficha—. El marcado es semántico y
**todo funciona sin JavaScript**: los formularios de cada acción están en el
HTML; el JS (`estatico/app.js`) solo añade lo instantáneo —buscar sin
recargar, la hoja flotante de «grabar este programa», el estado en vivo, los
diálogos de confirmación— y si no está, el navegador hace lo de siempre.

Convenciones que el CSS y el JS dan por hechas:
    * `body.vista-<nombre>` dice qué página es; `.columnas[data-ficha]` si la
      tercera columna lleva ficha o está vacía.
    * Los tiempos para el JS van en época en atributos `data-*-ts`; las horas
      escritas son locales y solo para leer.
    * Las barras de progreso son `<span class="progreso"><i style="--p:43%">`:
      el ancho lo pone la variable, y el JS la va subiendo entre lecturas de
      `/estado`.
"""

import html
import os
import urllib.parse
from datetime import datetime, timedelta
from math import ceil

from psr import NOMBRE_APP, REPOSITORIO, VERSION
from psr import asociar_vlc
from psr import catchup as logica_catchup
from psr import reproductor as videos

URL_VLC_IOS = "https://apps.apple.com/es/app/vlc-media-player/id650377962"


def _e(texto):
    return html.escape(str(texto), quote=True)


def _local(ts):
    """Época UTC a hora local de la máquina."""
    return datetime.fromtimestamp(ts)


def _fecha(dt):
    """Como la lee una persona."""
    return dt.strftime("%d/%m/%Y")


def _fecha_iso(dt):
    """Como la quiere `<input type="date">`, que no entiende otra cosa.

    El navegador PINTA la fecha con el formato del país, pero el valor que
    manda —y el que acepta en el atributo `value`— es siempre `aaaa-mm-dd`.
    Poniendo ahí `dd/mm/aaaa` el campo salía vacío y la tarea no se podía
    crear desde el navegador.
    """
    return dt.strftime("%Y-%m-%d")


def _hora(dt):
    return dt.strftime("%H:%M")


_DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
_DIAS_CORTOS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]
_MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
          "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


def _dia_humano(dt, hoy=None):
    """«Hoy», «Mañana», o «jueves 4 de septiembre».

    En castellano a mano: el `%A` de `strftime` sale en inglés dentro del
    contenedor, que corre en locale C.
    """
    hoy = hoy or datetime.now()
    d = dt.date()
    if d == hoy.date():
        return "Hoy"
    if d == (hoy + timedelta(days=1)).date():
        return "Mañana"
    if d == (hoy - timedelta(days=1)).date():
        return "Ayer"
    return "%s %d de %s" % (_DIAS[d.weekday()], d.day, _MESES[d.month - 1])


def _dia_corto(dt):
    return "%s %d" % (_DIAS_CORTOS[dt.weekday()], dt.day)


# Entre una cifra y su unidad va `\u00a0`, el espacio que no se parte: «1 h» no
# puede acabar con la «h» sola en la línea de abajo. `app.js` hace lo mismo.

def _duracion(segundos):
    if segundos < 60:
        return f"{int(segundos)}\u00a0s"
    if segundos < 3600:
        return f"{int(segundos // 60)}\u00a0min"
    h = int(segundos // 3600)
    m = int((segundos % 3600) // 60)
    return f"{h}\u00a0h\u00a0{m:02d}\u00a0min"


def _tamano(bytes_totales):
    if not bytes_totales:
        return ""
    if bytes_totales >= 1024 ** 3:
        return "%.2f\u00a0GB" % (bytes_totales / 1024 ** 3)
    return "%.1f\u00a0MB" % (bytes_totales / 1024 ** 2)


# ---- iconos ------------------------------------------------------------
# Trazos simples en `currentColor`, en línea para no hacer una petición por
# icono.

def _estatico(nombre):
    ruta = os.path.join(os.path.dirname(__file__), "estatico", nombre)
    with open(ruta, encoding="utf-8") as fh:
        return fh.read().strip()


# El título es un dibujo: la tele y el nombre en trazos, sin fuente que cargar.
# Va en línea para que tome el color del tema y para que su piloto se encienda
# cuando hay algo grabando (lo mira el CSS en `body[data-grabando]`). La hoja
# enseña uno u otro: el corto, donde el largo no deja sitio a los controles.
_TITULO = (f'<span class="titulo titulo-largo">{_estatico("titulo.svg")}</span>'
           f'<span class="titulo titulo-corto">{_estatico("titulo-corto.svg")}</span>')

_ICONOS = {
    "canales": '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M8 3l4 4 4-4"/>',
    "programas": '<circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/>',
    "tareas": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    "grabaciones": '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2.5h8.5A1.5 1.5 0 0 1 21 9v9.5a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5z"/>',
    "catchup": '<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/><path d="M12 8v4l3 2"/>',
    "opciones": '<path d="M4 7h16M4 12h16M4 17h16"/>',
    "salir": '<path d="M10 4H5v16h5M14 8l4 4-4 4M18 12H9"/>',
    "estrella": '<path d="M12 3l2.8 5.9 6.4.8-4.7 4.4 1.2 6.4L12 17.4l-5.7 3.1 1.2-6.4L2.8 9.7l6.4-.8z"/>',
    "volver": '<path d="M15 5l-7 7 7 7"/>',
    "rec": '<circle cx="12" cy="12" r="6" fill="currentColor" stroke="none"/>',
    "descargar": '<path d="M12 4v11M7 10l5 5 5-5M4 19h16"/>',
    "mas": '<path d="M12 5v14M5 12h14"/>',
    "reproducir": '<path d="M7 5l11 7-11 7z"/>',
    "luna": '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/>',
    "sol": '<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4"/>',
    "copiar": '<rect x="9" y="9" width="10" height="10" rx="1.5"/><path d="M5 15V5h10"/>',
}


def _icono(nombre, clase=""):
    return ('<svg class="icono%s" viewBox="0 0 24 24" fill="none" stroke="currentColor" '
            'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" '
            'aria-hidden="true">%s</svg>' % (" " + clase if clase else "", _ICONOS[nombre]))


# ---- «Acerca de» -------------------------------------------------------

def _carta_ajuste():
    """La franja de la carta de ajuste de la tele: seis tonos que bajan y seis
    que suben, con las mismas opacidades que en `titulo.svg`."""
    filas = ((0, 7, (.95, .78, .6, .44, .3, .16)),
             (8, 4, (.12, .28, .46, .64, .82, 1)))
    tonos = "".join(f'<path d="M{i} {y}h1v{alto}h-1z" opacity="{opacidad}"/>'
                    for y, alto, opacidades in filas
                    for i, opacidad in enumerate(opacidades))
    return ('<svg class="acerca-carta" viewBox="0 0 6 12" preserveAspectRatio="none" '
            f'aria-hidden="true">{tonos}</svg>')


def _acerca():
    """La ventana que abre el título. Los datos van bajo las letras y sus
    rótulos bajo la tele, así que la propia marca hace de retícula."""
    # Con otros `id`: los del título de la barra se repetirían en la página.
    titulo = _TITULO.replace("tv-Piedrasonic", "acerca-tv-Piedrasonic")
    # En el móvil la dirección se parte por las barras, no por medio de un nombre.
    direccion = _e(REPOSITORIO).replace("/", "/<wbr>")
    return f"""<dialog class="hoja acerca" id="dialogo-acerca" closedby="any" aria-label="Acerca de {_e(NOMBRE_APP)}">
<button type="button" class="cerrar" data-cerrar aria-label="Cerrar">×</button>
<div class="acerca-marca">{titulo}</div>
{_carta_ajuste()}
<div class="acerca-datos">
<p class="acerca-nombre">{_e(NOMBRE_APP)} {_e(VERSION)}</p>
<h2>Créditos</h2>
<p><strong>Jaime Alekos Miralles</strong><br>Idea, diseño y dirección</p>
<h2>Código</h2>
<p><a href="{_e(REPOSITORIO)}" target="_blank" rel="noopener">{direccion}</a></p>
</div>
</dialog>"""


# ---- el marco ----------------------------------------------------------

def base(titulo, contenido, csrf=None, usuario=None, refrescar=False, marco=None,
         vista="", cuerpo_extra=""):
    """La página entera: la barra de arriba y el contenido de la vista.

    `marco` trae lo que la barra enseña en todas las páginas: `disco` (ruta,
    libres, total) y `grabando` (cuántas en curso). Sin sesión no hay barra,
    que era ofrecer enlaces a quien todavía no ha entrado.
    """
    marco = marco or {}
    grabando = int(marco.get("grabando") or 0)
    disco = marco.get("disco")

    barra = ""
    if usuario:
        enlaces = [("canales", "/", "Canales"), ("programas", "/programas", "Programas"),
                   ("tareas", "/tareas", "Tareas"),
                   ("grabaciones", "/grabaciones", "Grabaciones"),
                   ("catchup", "/catchup", "Catch-up"),
                   ("opciones", "/opciones", "Opciones")]
        nav = ""
        for clave, ruta, texto in enlaces:
            actual = ' aria-current="page"' if clave == vista else ""
            extra = ""
            if clave == "tareas":
                extra = ('<span class="chapa-rec" data-rec-cuenta%s>%d</span>'
                         % ("" if grabando else " hidden", grabando))
            nav += (f'<a href="{ruta}"{actual}>{_icono(clave)}<span>{_e(texto)}</span>'
                    f'{extra}</a>')
        barra = f"""<header class="barra">
<button type="button" class="marca" aria-haspopup="dialog" title="Acerca de {_e(NOMBRE_APP)}">{_TITULO}</button>
<div class="barra-pie">
{_disco_barra(disco)}
<button type="button" class="tema" data-tema-boton>{_icono("luna", "luna")}{_icono("sol", "sol")}</button>
<form method="post" action="/salir" class="salir">{_csrf_input(csrf)}<button type="submit" title="Salir">{_icono("salir")}<span>Salir</span></button></form>
</div>
<nav class="principal">{nav}</nav>
</header>"""
        cuerpo_extra += _acerca()

    meta_csrf = f'<meta name="csrf" content="{_e(csrf)}">' if csrf else ""
    # Sin JS, la página con algo grabando se refresca sola; con JS lo hace
    # `/estado` cada 5 s sin recargar, y el meta refresh estorbaría.
    if refrescar:
        segundos = (refrescar if isinstance(refrescar, int)
                    and not isinstance(refrescar, bool) else 10)
        refresco = (f'<noscript><meta http-equiv="refresh" content="{segundos}">'
                    '</noscript>')
    else:
        refresco = ""
    clase_body = ("vista-%s" % vista) if vista else "vista-suelta"

    return f"""<!DOCTYPE html>
<html lang="es" data-tema="dia">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#ffffff">
<script src="/estatico/tema.js"></script>
{meta_csrf}
{refresco}
<title>{_e(titulo)} · {_e(NOMBRE_APP)}</title>
<link rel="icon" href="/estatico/icono.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/estatico/icono-192.png">
<link rel="manifest" href="/estatico/manifest.webmanifest">
<link rel="preload" href="/estatico/fuentes/source-sans-3.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/estatico/estilo.css">
</head>
<body class="{clase_body}" data-grabando="{grabando}">
{barra}
<main class="vista" id="contenido">
{contenido}
</main>
{cuerpo_extra}
<div class="avisos" id="avisos" aria-live="polite"></div>
<script src="/estatico/titulo.js" defer></script>
<script src="/estatico/app.js" defer></script>
</body>
</html>"""


def _giga(g):
    """Gigabytes con la unidad que se lee mejor: 812 GB, 1.82 TB."""
    return ("%.2f\u00a0TB" % (g / 1024)) if g >= 1024 else ("%.0f\u00a0GB" % g)


def _uso_disco(disco):
    """(clase CSS, % usado, libre en GB, total en GB) o None sin datos de disco."""
    if not disco or not disco.get("total_bytes"):
        return None
    giga = 1024 ** 3
    libre = disco["libre_bytes"] / giga
    total = disco["total_bytes"] / giga
    usado_pct = 100 - (libre / total * 100 if total else 0)
    clase = " lleno" if usado_pct > 92 else (" justo" if usado_pct > 80 else "")
    return clase, usado_pct, libre, total


def _disco_barra(disco):
    """El espacio que queda, siempre a la vista: un disco lleno no avisa."""
    uso = _uso_disco(disco)
    if not uso:
        return ""
    clase, usado_pct, libre, total = uso
    return (f'<div class="disco{clase}" data-disco title="{_e(disco["ruta"])}">'
            f'<span class="progreso"><i style="--p:{usado_pct:.1f}%"></i></span>'
            f'<small>Quedan <b data-disco-libre>{_giga(libre)}</b> de {_giga(total)}</small></div>')


def _csrf_input(csrf):
    return f'<input type="hidden" name="csrf" value="{_e(csrf)}">' if csrf else ""


REPETICIONES_TEXTO = {
    "": "No se repite",
    "diaria": "Cada día",
    "semanal": "Cada semana",
    "laborables": "De lunes a viernes",
}


def _select_repetir(actual):
    """El desplegable de repetición, con lo puesto por el usuario o la tarea."""
    actual = actual or ""
    opciones = "".join(
        '<option value="%s"%s>%s</option>' % (v, " selected" if v == actual else "", _e(t))
        for v, t in REPETICIONES_TEXTO.items())
    return f'<label><span>Repetición</span><select name="repetir">{opciones}</select></label>'


def _alerta(mensaje, tipo="error"):
    if not mensaje:
        return ""
    return f'<p class="alerta {tipo}" role="alert">{_e(mensaje)}</p>'


# ---- entrar y crear cuenta ---------------------------------------------

def _tarjeta_entrada(titulo, cuerpo):
    """Las dos pantallas sin sesión: una tarjeta centrada con la tele."""
    return f"""<div class="entrada">
<div class="entrada-marca"><h1>{_TITULO}</h1></div>
<section class="tarjeta">
<h2>{_e(titulo)}</h2>
{cuerpo}
</section>
<p class="entrada-pie">Grabador IPTV sin pantalla · <a href="https://github.com/jaimealekos/piedrasonic">código</a></p>
</div>"""


def crear_cuenta(error=None):
    cuerpo = """<p class="ayuda">Es la primera vez que se abre este grabador. Elige un usuario y
una contraseña; después podrás configurar la cuenta del panel IPTV.</p>"""
    cuerpo += _alerta(error)
    cuerpo += """
<form method="post" action="/crear-cuenta" class="apilado">
<label><span>Usuario</span><input type="text" name="usuario" required autofocus autocomplete="username"></label>
<label><span>Contraseña</span><input type="password" name="clave" required autocomplete="new-password"></label>
<label><span>Repite la contraseña</span><input type="password" name="clave2" required autocomplete="new-password"></label>
<button type="submit" class="primario">Crear cuenta</button>
</form>"""
    return base("Crear cuenta", _tarjeta_entrada("Crear cuenta de administración", cuerpo),
                usuario=False, vista="entrar")


def entrar(error=None, aviso=None):
    cuerpo = _alerta(error) or _alerta(aviso, "ok")
    cuerpo += """
<form method="post" action="/entrar" class="apilado">
<label><span>Usuario</span><input type="text" name="usuario" required autofocus autocomplete="username"></label>
<label><span>Contraseña</span><input type="password" name="clave" required autocomplete="current-password"></label>
<button type="submit" class="primario">Entrar</button>
</form>"""
    return base("Entrar", _tarjeta_entrada("Entrar", cuerpo), usuario=False, vista="entrar")


_ERRORES = {
    400: "Los datos que llegaron no valen.",
    403: "Ahí no se puede entrar.",
    404: "Aquí no hay nada.",
    500: "Algo se rompió por dentro. Mira el registro.",
}


def error(codigo, mensaje=None, usuario=False):
    """La página de error, con la misma piel que el resto.

    Un texto plano en medio de la aplicación parece que se ha roto algo por
    debajo, aunque solo sea una dirección mal escrita.
    """
    cuerpo = f"""<div class="entrada">
<div class="entrada-marca"><h1>{_TITULO}</h1></div>
<section class="tarjeta pagina-error">
<p class="codigo">{int(codigo)}</p>
<h2>{_e(_ERRORES.get(codigo, "No se pudo hacer."))}</h2>
{f'<p class="ayuda">{_e(mensaje)}</p>' if mensaje else ''}
<p><a href="/">Volver a los canales</a></p>
</section>
</div>"""
    return base("Error %d" % codigo, cuerpo, usuario=False, vista="entrar")


# ---- opciones ----------------------------------------------------------

def opciones(config, csrf, error=None, ok=None, valores=None, marco=None):
    p = config.datos_panel()
    webhook = config.get("webhook_url") or ""
    if valores:
        # Lo que el usuario acaba de teclear en «Probar cuenta» o «Probar
        # aviso»: si probamos con datos que no están guardados, la página tiene
        # que devolver los que él escribió, no los del config, que son otros.
        p = {**p, **{k[6:]: v for k, v in valores.items() if k.startswith("panel_")}}
        if "webhook_url" in valores:
            webhook = valores.get("webhook_url") or ""
    admin_usuario = ""
    admin = config.get("admin")
    if admin:
        admin_usuario = admin.get("usuario", "")
    cuerpo = '<header class="cabecera-vista"><h1>Opciones</h1></header>'
    cuerpo += _alerta(error)
    cuerpo += _alerta(ok, tipo="ok")
    cuerpo += f"""
<div class="aj-marco">
<nav class="aj-indice" aria-label="Secciones de opciones">
<a href="#panel">Panel IPTV</a>
<a href="#grabacion">Grabación</a>
<a href="#aviso">Avisos</a>
<a href="#acceso">Acceso a la web</a>
</nav>
<form method="post" action="/opciones" class="opciones">
{_csrf_input(csrf)}
<section class="aj-grupo" id="panel">
<header><h2>Panel IPTV</h2><p>La cuenta de la que salen los canales y las grabaciones.</p></header>
<div class="aj ancho"><label for="op-url">Dirección del servidor</label>
<div><input type="url" name="panel_url" value="{_e(p['url'])}" placeholder="https://servidor.com:8080" id="op-url"></div></div>
<div class="aj"><label for="op-usuario">Usuario</label>
<div><input type="text" name="panel_usuario" value="{_e(p['usuario'])}" autocomplete="off" id="op-usuario"></div></div>
<div class="aj"><label for="op-contrasena">Contraseña</label>
<div><input type="password" name="panel_contrasena" value="{_e(p['contrasena'])}" autocomplete="off" id="op-contrasena"></div>
<p>Se guarda sin cifrar en <code>datos/config.json</code>: hace falta para reconectar.</p></div>
<div class="aj"><label for="op-agente">User-Agent</label>
<div><input type="text" name="panel_user_agent" value="{_e(p['user_agent'])}" id="op-agente"></div></div>
<div class="aj-probar"><button type="submit" formaction="/opciones/probar" formmethod="post" data-probar="cuenta">Probar cuenta</button>
<span class="resultado-prueba" data-resultado="cuenta"></span></div>
</section>

<section class="aj-grupo" id="grabacion">
<header><h2>Grabación</h2><p>Dónde se guarda y cuánto se graba de más.</p></header>
<div class="aj ancho"><label for="op-carpeta_grabaciones">Carpeta de grabaciones</label>
<div>{_campo_carpeta("carpeta_grabaciones", config.get('carpeta_grabaciones') or '', "vacía = la carpeta del programa", "op-carpeta_grabaciones")}</div></div>
<div class="aj"><label for="op-antes">Empezar antes</label>
<div class="aj-linea"><input type="number" name="margen_antes_s" min="0" value="{int(config.get('margen_antes_s', 0))}" id="op-antes"><span>segundos</span></div></div>
<div class="aj"><label for="op-despues">Acabar después</label>
<div class="aj-linea"><input type="number" name="margen_despues_s" min="0" value="{int(config.get('margen_despues_s', 0))}" id="op-despues"><span>segundos</span></div>
<p>Valen para toda tarea que no traiga los suyos.</p></div>
<div class="aj"><label for="op-conexiones">Conexiones a la vez</label>
<div class="aj-linea"><input type="number" name="max_conexiones" min="1" max="10" value="{int(config.get('max_conexiones', 1))}" id="op-conexiones"></div>
<p>Casi todas las cuentas admiten una sola. Con más, dos grabaciones se cortan entre sí.</p></div>
</section>

<section class="aj-grupo" id="aviso">
<header><h2>Avisos</h2><p>Un mensaje cuando una grabación empieza o termina.</p></header>
<div class="aj ancho"><label for="op-webhook">Dirección del webhook</label>
<div class="aj-linea"><input type="url" name="webhook_url" value="{_e(webhook)}" placeholder="https://ntfy.sh/mi-clave-secreta" id="op-webhook">
<button type="submit" formaction="/opciones/probar-aviso" formmethod="post" data-probar="aviso">Probar aviso</button></div>
<p class="resultado-prueba" data-resultado="aviso"></p>
<p>Recibe un POST con un JSON. Sirve para ntfy, Home Assistant o cualquier servicio que
reciba HTTP.</p></div>
</section>

<section class="aj-grupo" id="acceso">
<header><h2>Acceso a la web</h2><p>Con qué usuario entras y en qué puerto escucha.</p></header>
<div class="aj"><label for="op-admin">Usuario</label>
<div><input type="text" name="admin_usuario" value="{_e(admin_usuario)}" required autocomplete="username" id="op-admin"></div></div>
<div class="aj"><label for="op-clave">Contraseña nueva</label>
<div><input type="password" name="admin_clave" autocomplete="new-password" id="op-clave"></div>
<p>En blanco, no cambia.</p></div>
<div class="aj"><label for="op-clave2">Repite la contraseña</label>
<div><input type="password" name="admin_clave2" autocomplete="new-password" id="op-clave2"></div></div>
<div class="aj"><label for="op-puerto">Puerto</label>
<div class="aj-linea"><input type="number" name="puerto" min="1" max="65535" value="{int(config.get('puerto', 8901))}" id="op-puerto"></div></div>
<div class="aj ancho"><label for="op-cookie">Cookie segura</label>
<div class="aj-linea"><input type="checkbox" name="cookie_segura" value="1" {'checked' if config.get('cookie_segura') else ''} id="op-cookie"><span>Solo si entras por HTTPS</span></div></div>
</section>

<div class="aj-guardar"><button type="submit" class="primario">Guardar opciones</button></div>
</form>
</div>
"""
    return base("Opciones", cuerpo, csrf=csrf, usuario=True, marco=marco, vista="opciones")


# ---- canales: las tres columnas ---------------------------------------

def _boton_favorito(canal_id, favorito, csrf):
    """La estrella, en un formulario mínimo: funciona sin JavaScript.

    El botón manda un POST que alterna la marca; sin JS la página vuelve
    (redirige el servidor) y la estrella ya está al revés. Con JS se alterna
    en el sitio, sin recargar.
    """
    que = "Quitar de favoritos" if favorito else "Marcar como favorito"
    return (f'<form method="post" action="/canal/{canal_id}/favorito" class="favoritar">'
            f'{_csrf_input(csrf)}<button type="submit" name="favorito" value="1" '
            f'class="favorito{" activo" if favorito else ""}" title="{_e(que)}" '
            f'aria-pressed="{"true" if favorito else "false"}" data-canal="{canal_id}">'
            f'{_icono("estrella")}</button></form>')


def _progreso(inicio_ts, fin_ts, ahora_ts=None):
    """La barra de un programa o de una grabación en curso.

    El porcentaje va calculado del servidor —así se ve sin JavaScript— y las
    dos épocas viajan en `data-*` para que el JS la siga moviendo sola.
    """
    ahora_ts = ahora_ts or datetime.now().timestamp()
    dur = max(1, fin_ts - inicio_ts)
    p = max(0.0, min(100.0, (ahora_ts - inicio_ts) / dur * 100))
    return (f'<span class="progreso" data-inicio-ts="{int(inicio_ts)}" '
            f'data-fin-ts="{int(fin_ts)}"><i style="--p:{p:.1f}%"></i></span>')


def _fila_canal(c, epg_ahora, csrf, activo=False):
    cid = c.get("stream_id")
    nombre = c.get("name", "")
    ahora, luego = epg_ahora.get(cid, (None, None))
    # La inicial del canal debajo, y el logo encima cuando llegue. Mientras el
    # proxy sale a buscarlo —la primera vez, con la lista real, son cientos—
    # se lee la letra en vez de un cuadro vacío. Carga perezosa y prioridad
    # baja: el logo nunca debe estorbar a lo que sí importa de la página.
    logo = f'<span class="inicial">{_e(nombre[:1].upper())}</span>' if nombre else ""
    if c.get("stream_icon"):
        logo += (f'<img src="/logo/{cid}" alt="" loading="lazy" decoding="async" '
                 f'fetchpriority="low">')
    ahora_html = ""
    datos = ""
    if ahora:
        ahora_html = (f'<span class="canal-ahora"><span class="titulo">{_e(ahora.get("titulo") or "")}</span>'
                      f'{_progreso(ahora["inicio_ts"], ahora["fin_ts"])}</span>')
        datos = (' data-ahora-inicio-ts="%d" data-ahora-fin-ts="%d"'
                 % (int(ahora.get("inicio_ts", 0)), int(ahora.get("fin_ts", 0))))
    luego_html = ""
    if luego:
        luego_html = (f'<span class="canal-luego">{_e(_hora(_local(luego["inicio_ts"])))} · '
                      f'{_e(luego.get("titulo") or "")}</span>')
    return (f'<li class="canal{" activo" if activo else ""}" data-id="{cid}"{datos}>'
            f'{_boton_favorito(cid, c.get("favorito"), csrf)}'
            f'<a class="canal-enlace" href="/canal/{cid}"><span class="canal-logo">{logo}</span>'
            f'<span class="canal-datos"><span class="canal-nombre">{_e(nombre)}</span>'
            f'<span class="canal-grupo">{_e(c.get("category_name", c.get("grupo", "")))}</span>'
            f'{ahora_html}{luego_html}</span></a></li>')


def lista_canales(canales, epg_ahora, csrf, activo_id=None, busqueda="", grupo="",
                  hay_cuenta=True, encontrados=None, todos=False):
    """La segunda columna sola. Una lista vacía no dice nada: aquí hay tres
    motivos distintos de estar vacía y cada uno tiene su remedio."""
    if not canales:
        if not busqueda and not grupo:
            if not hay_cuenta:
                return ('<p class="vacio">Todavía no hay cuenta del panel IPTV. Ponla en '
                        '<a href="/opciones">Opciones</a> y aquí saldrán los canales.</p>')
            return ('<p class="vacio">La lista aún no ha llegado. Se pide al panel al arrancar '
                    'y al guardar la cuenta, y tarda cerca de medio minuto.</p>')
        return '<p class="vacio">Ningún canal con ese nombre.</p>'
    filas = "".join(_fila_canal(c, epg_ahora, csrf, activo=(c.get("stream_id") == activo_id))
                    for c in canales)
    # Con la lista entera —1.755 canales— la página pesaba metro y medio de
    # HTML. Se pintan los primeros y se dice cuántos quedan: lo normal es
    # buscar o filtrar por grupo, no bajar mil setecientas filas con el dedo.
    if encontrados and encontrados > len(canales) and not todos:
        faltan = encontrados - len(canales)
        enlace = "/?todos=1"
        if busqueda:
            enlace += "&q=" + _e(urllib.parse.quote(busqueda))
        if grupo:
            enlace += "&grupo=" + _e(urllib.parse.quote(grupo))
        filas += (f'<li class="mas"><span>Se enseñan {len(canales)} de {encontrados}. '
                  f'Busca por nombre o filtra por grupo.</span>'
                  f'<a href="{enlace}">Ver los {encontrados}</a></li>')
    return f'<ul class="canales">{filas}</ul>'


def _recarga(csrf, antiguedad):
    """El botón de recargar la lista, con la edad de la que hay puesta.

    La lista se pide sola al arrancar si la guardada tiene más de doce horas;
    para el resto de veces está este botón. Pedirla en cada reinicio era
    maltratar al panel —1.755 canales y más de medio minuto de trabajo—, y estos
    paneles responden a eso poniéndose bordes."""
    if antiguedad is None:
        edad = "no hay lista guardada"
    elif antiguedad < 3600:
        edad = "de hace %d\u00a0min" % int(antiguedad // 60)
    elif antiguedad < 48 * 3600:
        edad = "de hace %d\u00a0h" % int(antiguedad // 3600)
    else:
        edad = "de hace %d\u00a0días" % int(antiguedad // 86400)
    return f"""<form method="post" action="/canales/refrescar" class="recarga">
{_csrf_input(csrf)}
<button type="submit" class="sutil">Actualizar lista</button>
<small>{_e(edad)}</small>
</form>"""


def _columna_grupos(columnas, csrf):
    grupos = columnas.get("grupos") or []
    conteo = columnas.get("conteo") or {}
    grupo = columnas.get("grupo") or ""
    n_fav = columnas.get("n_favoritos") or 0
    total = columnas.get("total") or sum(conteo.values())
    items = [f'<li><a href="/" class="{"activo" if not grupo else ""}">Todos<span>{total}</span></a></li>']
    if n_fav:
        items.append(f'<li><a href="/?grupo=favoritos" class="fav {"activo" if grupo == "favoritos" else ""}">'
                     f'{_icono("estrella")}Favoritos<span>{n_fav}</span></a></li>')
    for g in grupos:
        items.append(f'<li><a href="/?grupo={_e(g)}" class="{"activo" if g == grupo else ""}">'
                     f'<span class="nombre">{_e(g)}</span><span>{conteo.get(g, 0)}</span></a></li>')
    return (f'<section class="col col-grupos"><header><h2>Grupos</h2></header>'
            f'<div class="col-cuerpo"><ul class="grupos">{"".join(items)}</ul></div>'
            f'{_recarga(csrf, columnas.get("antiguedad"))}</section>')


def _select_grupos(columnas):
    """El filtro de grupo como desplegable, para cuando no cabe su columna.

    En escritorio la columna de grupos está a la izquierda y este desplegable
    sobra; en una pantalla estrecha esa columna no cabe, y sin esto no habría
    forma de filtrar por grupo ni de llegar a los favoritos. El CSS enseña uno
    u otro; los dos son el mismo `GET /?grupo=…`, o sea que funcionan sin
    JavaScript.
    """
    grupo = columnas.get("grupo") or ""
    conteo = columnas.get("conteo") or {}
    opciones = ['<option value="">Todos los grupos</option>']
    if columnas.get("n_favoritos"):
        sel = " selected" if grupo == "favoritos" else ""
        opciones.append('<option value="favoritos"%s>★ Favoritos (%d)</option>'
                        % (sel, columnas["n_favoritos"]))
    for g in columnas.get("grupos") or []:
        sel = " selected" if g == grupo else ""
        opciones.append('<option value="%s"%s>%s (%d)</option>'
                        % (_e(g), sel, _e(g), conteo.get(g, 0)))
    # `name="grupo"` también cuando está escondido: así el buscador de arriba
    # sigue llevando el grupo elegido al enviar.
    return ('<select name="grupo" class="grupos-select" aria-label="Filtrar por grupo">'
            + "".join(opciones) + "</select>")


def _columnas(columnas, csrf, ficha_html, activo_id=None):
    """El armazón de tres columnas. Con `ficha_html` vacío, la tercera enseña
    el hueco («elige un canal»); en el móvil solo se ve una de las tres."""
    busqueda = columnas.get("busqueda") or ""
    grupo = columnas.get("grupo") or ""
    lista = lista_canales(columnas.get("canales") or [], columnas.get("epg_ahora") or {},
                          csrf, activo_id=activo_id, busqueda=busqueda, grupo=grupo,
                          hay_cuenta=columnas.get("hay_cuenta", True),
                          encontrados=columnas.get("encontrados"),
                          todos=columnas.get("todos", False))
    titulo_lista = {"": "Todos los canales", "favoritos": "Favoritos"}.get(grupo, grupo)
    n = columnas.get("encontrados", len(columnas.get("canales") or []))
    tercera = ficha_html or ('<div class="ficha-vacia"><div>' + _icono("canales") +
                             '<p>Elige un canal para verlo en directo en VLC o grabar.</p>'
                             '<p class="ayuda">Pulsa <kbd>/</kbd> para buscar.</p></div></div>')
    return f"""<div class="columnas" data-ficha="{'1' if ficha_html else '0'}">
{_columna_grupos(columnas, csrf)}
<section class="col col-canales" id="col-canales">
<header>
<form method="get" action="/" class="buscador" role="search">
<input type="search" name="q" value="{_e(busqueda)}" placeholder="Buscar canal…" aria-label="Buscar canal" autocomplete="off" data-buscador>
{_select_grupos(columnas)}
<button type="submit" class="sutil solo-sin-js">Buscar</button>
</form>
<p class="col-titulo"><span data-lista-titulo>{_e(titulo_lista)}</span> <small data-lista-cuenta>{n}</small></p>
</header>
<div class="col-cuerpo" id="lista-canales">{lista}</div>
</section>
<section class="col col-ficha" id="ficha">{tercera}</section>
</div>"""


def trayendo_lista(refresco):
    """El panel de «trayendo la lista», con lo que lleva llegado.

    La lista viene a goteo y tarda más de medio minuto, así que hay
    progreso de verdad que enseñar: los canales van subiendo solos. Antes, todo
    lo que se decía era «recarga esta página en un rato», y el usuario tenía que
    ir probando a ver si ya.

    Sin JavaScript no se queda muerto: el `meta refresh` del `<noscript>` que
    pone `base()` recarga la página cada diez segundos mientras esto esté aquí,
    igual que hace la lista de tareas con una grabación en marcha.
    """
    if not refresco or not refresco.get("en_marcha"):
        return ""
    canales = refresco.get("canales") or 0
    grupos = refresco.get("grupos") or 0
    referencia = refresco.get("referencia") or 0
    # Con una lista anterior de la que fiarse, la barra sabe por dónde va. La
    # primera vez no hay referencia: entonces se mueve sola, sin prometer un
    # porcentaje que nadie puede calcular.
    pct = ""
    if referencia:
        pct = ' style="--p:%.1f%%"' % min(100.0, canales * 100.0 / referencia)
    return f"""<section class="trayendo{'' if referencia else ' sin-medida'}" data-trayendo
 data-empezado="{int(refresco.get('empezado_ts') or 0)}" aria-live="polite">
<div class="trayendo-texto">
<strong>Trayendo la lista del panel</strong>
<span class="ayuda">Llega a goteo y tarda cerca de un minuto. Esto se pone al día solo.</span>
</div>
<p class="trayendo-cuenta"><b data-trayendo-canales>{canales}</b> canales
<span class="ayuda">en <b data-trayendo-grupos>{grupos}</b> grupos</span></p>
<div class="trayendo-barra"><i{pct}></i></div>
</section>"""


def canales(columnas, csrf, refresco=None, marco=None):
    """La vista de canales: las tres columnas con la ficha todavía vacía."""
    trayendo = trayendo_lista(refresco)
    cuerpo = trayendo
    cuerpo += _columnas(columnas, csrf, "")
    # Mientras la lista está llegando, la página se refresca sola aunque no
    # haya JavaScript: es el mismo recurso que usa la lista de tareas con una
    # grabación en marcha.
    return base("Canales", cuerpo, csrf=csrf, usuario=True, marco=marco, vista="canales",
                refrescar=bool(trayendo), cuerpo_extra=hoja_grabar(csrf))


# ---- la ficha del canal ------------------------------------------------

def _programa_en_curso(programas, ahora_ts):
    """El programa cuyo intervalo contiene este instante, o None."""
    for p in programas:
        if p.get("inicio_ts", 0) <= ahora_ts < p.get("fin_ts", 0):
            return p
    return None


def _texto_solapes(solapes):
    """El listado de choques en una línea: canal, título, día y horas."""
    partes = []
    for t in solapes:
        ini = _local(t.get("inicio_ts", 0))
        fin = _local(t.get("fin_ts", 0))
        partes.append("%s — %s (%s %s–%s)" % (
            t.get("canal_nombre", ""), t.get("titulo") or "(sin título)",
            _fecha(ini), _hora(ini), _hora(fin)))
    return "Se solapa con: " + "; ".join(partes)


def _alerta_solapes(solapes):
    items = "".join(
        f'<li><b>{_e(t.get("canal_nombre", ""))}</b> — {_e(t.get("titulo") or "(sin título)")} '
        f'<small>{_e(_fecha(_local(t.get("inicio_ts", 0))))} '
        f'{_e(_hora(_local(t.get("inicio_ts", 0))))}–{_e(_hora(_local(t.get("fin_ts", 0))))}</small></li>'
        for t in solapes)
    return (f'<div class="alerta solape" role="alert"><p>Se solapa con otra grabación. Con una sola '
            f'conexión, dos a la vez se tiran la una a la otra.</p><ul>{items}</ul></div>')


def _form_grabar_programa(cid, nombre, grupo, prog, csrf):
    """El formulario de un clic de cada programa.

    Sin JavaScript manda directamente y la tarea queda puesta; con JavaScript,
    el mismo `<li>` abre la hoja flotante con estos datos ya rellenos.
    """
    return (f'<form class="grabar-programa" method="post" action="/tareas/nueva">'
            f'{_csrf_input(csrf)}<input type="hidden" name="canal_id" value="{cid}">'
            f'<input type="hidden" name="canal_nombre" value="{_e(nombre)}">'
            f'<input type="hidden" name="grupo" value="{_e(grupo)}">'
            f'<input type="hidden" name="titulo" value="{_e(prog.get("titulo") or "")}">'
            f'<input type="hidden" name="inicio_ts" value="{int(prog.get("inicio_ts", 0))}">'
            f'<input type="hidden" name="fin_ts" value="{int(prog.get("fin_ts", 0))}">'
            f'<button type="submit" class="grabar" title="Grabar este programa">'
            f'{_icono("rec")}<span>Grabar</span></button></form>')


def _parrilla(cid, nombre, grupo, programas, csrf, ahora_ts):
    """La programación agrupada por día, con el programa en curso marcado."""
    if not programas:
        return ('<p class="vacio">Este canal no trae programación. Pon las horas a mano '
                'en «Nueva tarea».</p>')
    hoy = datetime.now()
    salida = []
    dia_actual = None
    for prog in programas:
        inicio = _local(prog.get("inicio_ts", 0))
        fin = _local(prog.get("fin_ts", 0))
        if inicio.date() != dia_actual:
            if dia_actual is not None:
                salida.append("</ul>")
            dia_actual = inicio.date()
            salida.append(f'<h3 class="dia">{_e(_dia_humano(inicio, hoy))}</h3><ul class="programas">')
        estado = ""
        barra = ""
        if prog.get("fin_ts", 0) <= ahora_ts:
            estado = " pasado"
        elif prog.get("inicio_ts", 0) <= ahora_ts:
            estado = " en-curso"
            barra = _progreso(prog["inicio_ts"], prog["fin_ts"], ahora_ts)
        tit = prog.get("titulo") or "Sin título"
        desc = prog.get("descripcion", "")
        salida.append(
            f'<li class="programa{estado}" data-inicio-ts="{int(prog.get("inicio_ts", 0))}" '
            f'data-fin-ts="{int(prog.get("fin_ts", 0))}" data-titulo="{_e(tit)}" '
            f'data-inicio="{_e(_fecha_iso(inicio))}" data-hora-inicio="{_e(_hora(inicio))}" '
            f'data-fin="{_e(_fecha_iso(fin))}" data-hora-fin="{_e(_hora(fin))}">'
            f'<time>{_e(_hora(inicio))}<small>{_e(_hora(fin))}</small></time>'
            f'<div class="programa-texto"><span class="titulo">{_e(tit)}</span>'
            f'{barra}<small>{_e(desc)}</small></div>'
            f'{_form_grabar_programa(cid, nombre, grupo, prog, csrf)}</li>')
    salida.append("</ul>")
    return "".join(salida)


def _campos_tarea(titulo_v, fecha_ini_v, hora_ini_v, fecha_fin_v, hora_fin_v, v,
                  margen_antes="", margen_despues="", repetir="", mover=False, mover_a=""):
    """Los campos comunes de la tarea nueva, la de editar y la hoja flotante.

    Si viene `v` —el último envío del usuario— manda ese; si no, los valores
    sueltos, que es como los pasa la página de editar desde la tarea guardada.
    """
    if v:
        margen_antes = v.get("margen_antes_min", "")
        margen_despues = v.get("margen_despues_min", "")
        repetir = v.get("repetir", "")
        mover = bool(v.get("mover"))
        mover_a = v.get("mover_a") or ""
    return f"""<label><span>Título</span><input type="text" name="titulo" value="{_e(titulo_v)}" placeholder="opcional; da nombre al fichero"></label>
<div class="fila">
<label><span>Inicio</span><span class="fecha-hora"><input type="date" name="fecha_inicio" value="{_e(fecha_ini_v)}" required><input type="time" name="hora_inicio" value="{_e(hora_ini_v)}" required></span></label>
<label><span>Fin</span><span class="fecha-hora"><input type="date" name="fecha_fin" value="{_e(fecha_fin_v)}" required><input type="time" name="hora_fin" value="{_e(hora_fin_v)}" required></span></label>
</div>
<div class="fila margenes">
<label><span>Margen antes <small>min</small></span><input type="number" name="margen_antes_min" min="0" max="180" value="{_e(margen_antes)}" placeholder="global"></label>
<label><span>Margen después <small>min</small></span><input type="number" name="margen_despues_min" min="0" max="180" value="{_e(margen_despues)}" placeholder="global"></label>
{_select_repetir(repetir)}
</div>
<label class="casilla"><input type="checkbox" name="mover" value="1" {'checked' if mover else ''}><span>Mover a otra carpeta al terminar</span></label>
<label class="mover-ruta"><span>Carpeta de destino</span>{_campo_carpeta("mover_a", mover_a)}</label>"""


def ficha_canal(canal, programas, csrf, error=None, valores=None, solapes=None,
                max_conexiones=1, alerta_tipo="error", ahora_solape=None, estimacion=None,
                directo=None):
    """Solo la tercera columna: la ficha del canal.

    `valores` es el último envío del usuario: cuando algo pide confirmación o
    salió mal, el formulario vuelve con lo que él tecleó puesto, no en blanco.
    `solapes`, si viene, activa el aviso de choque: dice con quién, el
    formulario lleva el `confirmar_solape` oculto y el botón pasa a decir
    «Guardar de todas formas».
    """
    cid = canal.get("stream_id")
    nombre = canal.get("name", "")
    g = canal.get("category_name", canal.get("grupo", ""))
    ahora = datetime.now()
    ahora_ts = ahora.timestamp()
    v = valores or {}
    en_curso = _programa_en_curso(programas, ahora_ts)

    logo = (f'<img class="ficha-logo" src="/logo/{cid}" alt="" decoding="async">'
            if canal.get("stream_icon") else "")
    cuerpo = f"""<article class="ficha" data-canal-id="{cid}" data-canal-nombre="{_e(nombre)}" data-grupo="{_e(g)}">
<header class="ficha-cabecera">
<a class="volver solo-movil" href="/">{_icono("volver")}</a>
{logo}
<div class="ficha-titulo"><h1>{_e(nombre)}</h1><p class="grupo">{_e(g)}</p></div>
{_boton_favorito(cid, canal.get("favorito"), csrf)}
</header>"""

    if solapes:
        cuerpo += _alerta_solapes(solapes)
    elif error:
        cuerpo += _alerta(error, tipo=alerta_tipo)

    # ---- lo que echan ahora, y grabarlo de un botón ----
    ahora_html = ""
    if en_curso:
        ahora_html = (f'<div class="ahora-programa"><span class="etiqueta">Ahora</span>'
                      f'<b>{_e(en_curso.get("titulo") or "")}</b>'
                      f'<small>{_e(_hora(_local(en_curso["inicio_ts"])))}–{_e(_hora(_local(en_curso["fin_ts"])))}</small>'
                      f'{_progreso(en_curso["inicio_ts"], en_curso["fin_ts"], ahora_ts)}</div>')
    if ahora_solape:
        # El botón que se pulsó, devuelto con la confirmación: «de todas
        # formas» es el mismo envío con `confirmar_solape=1`.
        if ahora_solape.get("duracion_min"):
            d = _e(ahora_solape["duracion_min"])
            boton = (f'<button type="submit" name="duracion_min" value="{d}" class="peligro">'
                     f'Grabar de todas formas ({d}\u00a0min)</button>')
        else:
            boton = ('<button type="submit" name="hasta_fin_programa" value="1" class="peligro">'
                     'Grabar de todas formas (hasta que acabe)</button>')
        botones = f'<input type="hidden" name="confirmar_solape" value="1">{boton}'
    else:
        botones = ('<button type="submit" name="duracion_min" value="30">30 min</button>'
                   '<button type="submit" name="duracion_min" value="60">1 h</button>'
                   '<button type="submit" name="duracion_min" value="120">2 h</button>')
        if en_curso:
            botones += ('<button type="submit" name="hasta_fin_programa" value="1" '
                        'class="primario">Hasta que acabe</button>')
    if directo is not None:
        acciones = f"""<div class="ver-acciones">
<a class="boton-vlc" href="{_e(directo['vlc'])}" data-vlc>{_icono("reproducir")} Abrir en VLC</a>
<a class="sutil" href="{_e(directo['m3u'])}" download>{_icono("descargar")} Descargar lista .m3u</a>
</div>
<label class="campo-enlace"><span>Enlace directo para VLC o reproductor</span>
<span class="con-boton"><input type="text" id="url-directo-{cid}" class="url-directo" value="{_e(directo['url'])}" readonly spellcheck="false" aria-label="Enlace directo del canal">
<button type="button" class="sutil solo-con-js" data-copiar="url-directo-{cid}" title="Copiar el enlace">{_icono("copiar")} Copiar</button></span></label>
<div class="vlc-asociar" data-vlc-asociar hidden>
<p><strong>¿No se ha abierto VLC?</strong> En Windows hace falta asociar el protocolo <code>vlc://</code> con VLC; el navegador no puede hacerlo solo.</p>
<a class="sutil" href="{_e(asociar_vlc.RUTA)}" download>{_icono("descargar")} Asociar vlc:// en Windows</a>
<p class="ayuda">Pulsa el botón para descargar el archivo <code>.reg</code>, ábrelo y acepta el aviso de Windows. Solo hace falta una vez; después vuelve a pulsar «Abrir en VLC».</p>
</div>
<div class="vlc-asociar" data-vlc-ios hidden>
<p><strong>¿No se ha abierto VLC?</strong> Si Safari dice que la dirección no es válida, falta la app VLC en este iPad o iPhone.</p>
<a class="sutil" href="{URL_VLC_IOS}" target="_blank" rel="noopener">{_icono("descargar")} Instalar VLC (App Store)</a>
<p class="ayuda">Es gratuita. Cuando esté instalada, vuelve a pulsar «Abrir en VLC» y acepta abrirla.</p>
</div>"""
    else:
        acciones = ('<p class="ayuda">Configura la cuenta del panel IPTV en '
                    '<a href="/opciones">Opciones</a> para ver este canal en VLC.</p>')
    cuerpo += f"""<section class="tarjeta ver-ahora-caja" data-directo>
<span class="etiqueta">Ver en directo</span>
{acciones}
</section>"""

    cuerpo += f"""<section class="tarjeta grabar-ahora-caja">
{ahora_html}
<form class="grabar-ahora" method="post" action="/tareas/ahora">
{_csrf_input(csrf)}
<input type="hidden" name="canal_id" value="{cid}">
<span class="etiqueta">{_icono("rec")} Grabar ahora</span>
<div class="chips">{botones}</div>
</form>
{f'<p class="estimacion">{_e(estimacion)}</p>' if estimacion else ''}
</section>"""

    # ---- la tarea a mano, plegada mientras no haga falta ----
    confirmar = bool(solapes) or bool(v.get("confirmar_solape"))
    abierto = " open" if (v or error or solapes) else ""
    titulo_v = v.get("titulo", "") if "titulo" in v else ""
    cuerpo += f"""<details class="tarjeta plegable"{abierto}>
<summary>{_icono("mas")} Nueva tarea a mano</summary>
<form method="post" action="/tareas/nueva" class="tarea-nueva">
{_csrf_input(csrf)}
<input type="hidden" name="canal_id" value="{cid}">
<input type="hidden" name="canal_nombre" value="{_e(nombre)}">
<input type="hidden" name="grupo" value="{_e(g)}">
{'<input type="hidden" name="confirmar_solape" value="1">' if confirmar else ''}
{_campos_tarea(titulo_v, v.get("fecha_inicio") or _fecha_iso(ahora), v.get("hora_inicio") or _hora(ahora),
               v.get("fecha_fin") or _fecha_iso(ahora), v.get("hora_fin") or _hora(ahora), v)}
<div class="pie-formulario"><button type="submit" class="{'peligro' if confirmar else 'primario'}">{'Guardar de todas formas' if confirmar else 'Añadir tarea'}</button></div>
</form>
</details>"""

    cuerpo += (f'<section class="parrilla"><h2>Programación</h2>'
               f'{_parrilla(cid, nombre, g, programas, csrf, ahora_ts)}</section></article>')
    return cuerpo


def canal_ficha(canal, programas, csrf, error=None, marco=None, valores=None,
                solapes=None, max_conexiones=1, alerta_tipo="error",
                ahora_solape=None, estimacion=None, columnas=None, directo=None):
    """La ficha de un canal dentro de las tres columnas."""
    ficha = ficha_canal(canal, programas, csrf, error=error, valores=valores,
                        solapes=solapes, max_conexiones=max_conexiones,
                        alerta_tipo=alerta_tipo, ahora_solape=ahora_solape,
                        estimacion=estimacion, directo=directo)
    cuerpo = _columnas(columnas or {}, csrf, ficha, activo_id=canal.get("stream_id"))
    return base(canal.get("name", "Canal"), cuerpo, csrf=csrf, usuario=True, marco=marco,
                vista="canales", cuerpo_extra=hoja_grabar(csrf))


def hoja_grabar(csrf):
    """La hoja flotante de «grabar este programa».

    Es un `<dialog>` con el mismo formulario que la tarea nueva: la abre el JS
    al pinchar un programa y la rellena con sus `data-*`. Sin JavaScript no se
    ve, y cada programa manda su propio formulario, que hace lo mismo.
    """
    ahora = datetime.now()
    return f"""<dialog class="hoja" id="hoja-grabar" aria-labelledby="hoja-titulo">
<form method="post" action="/tareas/nueva" class="tarea-nueva" data-hoja-form>
{_csrf_input(csrf)}
<input type="hidden" name="canal_id" value="">
<input type="hidden" name="canal_nombre" value="">
<input type="hidden" name="grupo" value="">
<header class="hoja-cabecera"><div><p class="etiqueta" data-hoja-canal></p>
<h2 id="hoja-titulo" data-hoja-titulo>Grabar</h2></div>
<button type="button" class="cerrar" data-cerrar aria-label="Cerrar">×</button></header>
<div class="hoja-cuerpo">
<div data-hoja-solapes></div>
{_campos_tarea("", _fecha_iso(ahora), _hora(ahora), _fecha_iso(ahora), _hora(ahora), None)}
<p class="estimacion" data-hoja-estimacion hidden></p>
</div>
<footer class="hoja-pie"><button type="button" class="sutil" data-cerrar>Cancelar</button>
<button type="submit" class="primario" data-hoja-guardar>Añadir tarea</button></footer>
</form>
</dialog>"""


def _campo_carpeta(nombre, valor="", marcador="/ruta/de/destino", ident=""):
    """Un campo de ruta con su botón de elegir.

    El botón lo enciende el JavaScript; sin él queda el campo de texto de
    siempre, que se puede escribir a mano. La ruta sigue siendo la de verdad y
    se ve entera: el explorador es una ayuda para no teclearla, no una capa que
    la esconda.
    """
    atributo_id = f' id="{_e(ident)}"' if ident else ""
    return f"""<span class="carpeta">
<input type="text"{atributo_id} name="{_e(nombre)}" value="{_e(valor)}" placeholder="{_e(marcador)}">
<button type="button" class="elegir-carpeta" data-campo="{_e(nombre)}" hidden>Elegir…</button>
</span>"""


# ---- tareas --------------------------------------------------------------

_ESTADOS_TEXTO = {
    "pendiente": "Programada", "grabando": "Grabando", "hecha": "Hecha",
    "parcial": "Parcial", "fallida": "Fallida", "cancelada": "Cancelada",
}


def _chapa_estado(estado):
    return (f'<span class="chapa estado-{_e(estado)}">'
            f'{_e(_ESTADOS_TEXTO.get(estado, estado))}</span>')


def _titulo_tarea(t, cuantos_ficheros):
    """El título, y si hay grabación en el disco, pinchable para bajarla.

    Lo natural es que lo grabado se recoja desde donde se programó, sin ir a
    buscarlo por SMB. Si la tarea dejó más de un fichero —pasa cuando el canal
    vuelve con otros códecs— se enumeran al lado.
    """
    tid = t.get("id", "")
    titulo = _e(t.get("titulo") or "(sin título)")
    if not cuantos_ficheros:
        return f'<span class="titulo">{titulo}</span>'
    if cuantos_ficheros == 1:
        return (f'<a class="titulo descarga" href="/descargar/{_e(tid)}" '
                f'title="Descargar la grabación">{_icono("descargar")}{titulo}</a>')
    enlaces = " ".join(
        f'<a href="/descargar/{_e(tid)}?n={i}" title="Descargar la parte {i + 1}">'
        f'{i + 1}</a>' for i in range(cuantos_ficheros))
    return (f'<span class="titulo">{titulo}</span> '
            f'<small class="partes">{cuantos_ficheros} ficheros: {enlaces}</small>')


def _acciones_tarea(t, csrf, con_detalle=True):
    tid = t.get("id", "")
    estado = t.get("estado", "")
    # Lo que hace el botón según el estado, dicho con su nombre: en una tarea
    # terminada NO borra la grabación —el fichero se queda donde esté—, solo la
    # quita de la lista. Con el título ya pinchable para bajar el fichero, un
    # «Borrar» a secas se entiende como que se lleva la grabación por delante.
    if estado == "grabando":
        que_hace = "Cancelar"
        aviso = "Para ya y borra del disco lo grabado; la tarea queda como cancelada"
        if t.get("repetir"):
            aviso += " y termina la serie"
    elif estado == "pendiente":
        que_hace = "Borrar"
        aviso = ("Borra esta y termina la serie" if t.get("repetir")
                 else "Quita la tarea; todavía no ha grabado nada")
    else:
        que_hace, aviso = "Quitar de la lista", "La grabación se queda en el disco"
    acciones = ""
    if con_detalle:
        acciones += f'<a class="sutil" href="/tarea/{_e(tid)}/detalle">Detalle</a>'
    if estado in ("pendiente", "grabando"):
        acciones += f'<a class="sutil" href="/tarea/{_e(tid)}">Editar</a>'
    acciones += (f'<form method="post" action="/tarea/{_e(tid)}/duplicar">'
                 f'{_csrf_input(csrf)}<button type="submit" class="sutil" '
                 f'title="Crea una copia mañana, a la misma hora, y te lleva a ajustarla">'
                 f'Duplicar</button></form>')
    titulo = f'{_e(t.get("canal_nombre", ""))} — {_e(t.get("titulo") or "(sin título)")}'
    # Cerrando ficheros (renombrar, mover) ya no se puede parar ni cancelar.
    if estado == "grabando" and t.get("cerrando_ts"):
        return f'<div class="acciones">{acciones}<small>Cerrando la grabación…</small></div>'
    if estado == "grabando":
        acciones += (f'<form method="post" action="/tarea/{_e(tid)}/parar" class="parar" '
                     f'data-dialogo="dialogo-parar" data-titulo="{titulo}">'
                     f'{_csrf_input(csrf)}<button type="submit" class="sutil" '
                     f'title="Para ya y conserva lo grabado; la tarea queda como hecha">'
                     f'Parar</button></form>')
    dialogo = ' data-dialogo="dialogo-cancelar"' if estado == "grabando" else ""
    acciones += (f'<form method="post" action="/tarea/{_e(tid)}/borrar" class="borrar"{dialogo} '
                 f'data-titulo="{titulo}">'
                 f'{_csrf_input(csrf)}<button type="submit" class="sutil peligro-sutil" '
                 f'title="{_e(aviso)}">{_e(que_hace)}</button></form>')
    return f'<div class="acciones">{acciones}</div>'


def _detalles_fila(t):
    """Lo pequeño que acompaña a la tarea: error, márgenes, repetición, cortes."""
    partes = []
    if t.get("error"):
        partes.append(f'<small class="error">{_e(t["error"])}</small>')
    if t.get("margen_antes_s") is not None or t.get("margen_despues_s") is not None:
        ma = int(t.get("margen_antes_s") or 0) // 60
        md = int(t.get("margen_despues_s") or 0) // 60
        partes.append(f'<small class="margenes" title="Márgenes propios">+{ma} / +{md}\u00a0min</small>')
    rep = t.get("repetir")
    if rep:
        partes.append(f'<small class="repeticion">↻ {_e(REPETICIONES_TEXTO.get(rep, rep).lower())}</small>')
    cortes = t.get("cortes") or []
    if cortes:
        partes.append(f'<small class="cortes">{len(cortes)} corte{"s" if len(cortes) != 1 else ""}</small>')
    return "".join(partes)


def _fila_tarea(t, csrf, cuantos_ficheros=0):
    tid = t.get("id", "")
    inicio = _local(t.get("inicio_ts", 0))
    fin = _local(t.get("fin_ts", 0))
    estado = t.get("estado", "")
    tam = _tamano(t.get("bytes", 0))
    mismo_dia = inicio.date() == fin.date()
    hasta = _hora(fin) if mismo_dia else "%s %s" % (_dia_corto(fin), _hora(fin))
    cuando = (f'<time datetime="{inicio.isoformat()}"><b>{_e(_dia_humano(inicio))}</b> '
              f'{_e(_hora(inicio))}–{_e(hasta)}'
              f'<small>{_e(_duracion(t.get("fin_ts", 0) - t.get("inicio_ts", 0)))}</small></time>')
    return (f'<li class="tarea estado-{_e(estado)}" data-id="{_e(tid)}" '
            f'data-inicio-ts="{int(t.get("inicio_ts", 0))}" data-fin-ts="{int(t.get("fin_ts", 0))}">'
            f'<div class="tarea-estado">{_chapa_estado(estado)}</div>'
            f'<div class="tarea-que"><span class="canal">{_e(t.get("canal_nombre", ""))}</span>'
            f'{_titulo_tarea(t, cuantos_ficheros)}{_detalles_fila(t)}</div>'
            f'<div class="tarea-cuando">{cuando}</div>'
            f'<div class="tarea-tam">{_e(tam)}</div>'
            f'{_acciones_tarea(t, csrf)}</li>')


def _tarjeta_en_vivo(t, csrf):
    """Una grabación en curso: barra, MB, cortes, y sus mismos botones."""
    tid = t.get("id", "")
    inicio_ts = t.get("inicio_ts", 0)
    fin_ts = t.get("fin_ts", 0)
    empezo = t.get("empezo_ts") or inicio_ts
    cortes = len(t.get("cortes") or [])
    # Mientras el canal no dé señal, la tarjeta lo dice con esas palabras: un
    # «0 MB» a secas se lee como «acaba de empezar», y puede llevar media hora
    # intentándolo. El JS lo mantiene al día con lo que trae `/estado`.
    hay_senal = bool(t.get("primer_byte_ts"))
    intentos = t.get("intentos") or 0
    if hay_senal:
        rotulo, valor = "Grabado", _tamano(t.get("bytes", 0)) or "0\u00a0MB"
    else:
        rotulo = "Sin señal"
        valor = "%d intento%s" % (intentos, "" if intentos == 1 else "s") if intentos else "…"
    return f"""<article class="tarjeta en-vivo" data-id="{_e(tid)}" data-inicio-ts="{int(inicio_ts)}" data-fin-ts="{int(fin_ts)}">
<header><span class="rec-punto">{_icono("rec")}REC</span>
<div><b>{_e(t.get("canal_nombre", ""))}</b><span class="titulo">{_e(t.get("titulo") or "(sin título)")}</span></div></header>
{_progreso(inicio_ts, fin_ts)}
<div class="en-vivo-datos">
<span><small>Empezó</small><b>{_e(_hora(_local(empezo)))}</b></span>
<span><small>Termina</small><b>{_e(_hora(_local(fin_ts)))}</b></span>
<span class="{'' if hay_senal else 'sin-senal'}"><small data-vivo-rotulo>{_e(rotulo)}</small><b data-vivo-bytes>{_e(valor)}</b></span>
<span><small>Cortes</small><b data-vivo-cortes>{cortes}</b></span>
</div>
{_acciones_tarea(t, csrf)}
</article>"""


def _agenda(tareas, hoy=None, dias=7):
    """Los próximos días como pistas de 24 h con las tareas de bloque.

    Se pinta en el servidor con posiciones en porcentaje: la agenda vale sin
    JavaScript, y los solapes se ven porque cada bloque que pisa a otro cae en
    un carril distinto. Que un solape se VEA es el aviso más barato que hay
    con `max_conexiones` a 1.
    """
    hoy = hoy or datetime.now()
    inicio_dia0 = hoy.replace(hour=0, minute=0, second=0, microsecond=0)
    activas = [t for t in tareas if t.get("estado") in ("pendiente", "grabando")]
    salida = ['<div class="agenda">']
    regla = "".join(f'<span style="--h:{h}">{h:02d}</span>' for h in range(0, 24, 3))
    salida.append('<div class="agenda-regla"><span class="agenda-dia-nombre"></span>'
                  f'<div class="pista-regla">{regla}</div></div>')
    for d in range(dias):
        dia_ini = inicio_dia0 + timedelta(days=d)
        dia_fin = dia_ini + timedelta(days=1)
        ini_ts, fin_ts = dia_ini.timestamp(), dia_fin.timestamp()
        del_dia = [t for t in activas
                   if t.get("inicio_ts", 0) < fin_ts and t.get("fin_ts", 0) > ini_ts]
        del_dia.sort(key=lambda t: t.get("inicio_ts", 0))
        carriles = []          # hasta cuándo está ocupado cada carril
        bloques = []
        for t in del_dia:
            a = max(t.get("inicio_ts", 0), ini_ts)
            b = min(t.get("fin_ts", 0), fin_ts)
            carril = next((i for i, ocupado_hasta in enumerate(carriles) if a >= ocupado_hasta), None)
            if carril is None:
                carriles.append(b)
                carril = len(carriles) - 1
            else:
                carriles[carril] = b
            izq = (a - ini_ts) / 86400 * 100
            ancho = max(0.6, (b - a) / 86400 * 100)
            titulo = "%s — %s" % (t.get("canal_nombre", ""), t.get("titulo") or "(sin título)")
            horas = "%s–%s" % (_hora(_local(t.get("inicio_ts", 0))), _hora(_local(t.get("fin_ts", 0))))
            bloques.append(
                f'<a class="bloque estado-{_e(t.get("estado", ""))}" href="/tarea/{_e(t.get("id", ""))}/detalle" '
                f'style="--izq:{izq:.2f}%;--ancho:{ancho:.2f}%;--carril:{carril}" '
                f'title="{_e(titulo)} · {_e(horas)}">'
                f'<span>{_e(t.get("titulo") or t.get("canal_nombre", ""))}</span></a>')
        marca_ahora = ""
        if d == 0:
            marca_ahora = '<i class="ahora" style="--izq:%.2f%%"></i>' % ((hoy.timestamp() - ini_ts) / 864)
        nombre = _dia_humano(dia_ini, hoy) if d < 2 else _dia_corto(dia_ini)
        salida.append(
            f'<div class="agenda-dia{" hoy" if d == 0 else ""}" style="--carriles:{max(1, len(carriles))}">'
            f'<span class="agenda-dia-nombre"><b>{_e(nombre)}</b></span>'
            f'<div class="pista">{"".join(bloques)}{marca_ahora}</div></div>')
    salida.append("</div>")
    return "".join(salida)


def lista_tareas(tareas, csrf, alerta=None, descargables=None, marco=None):
    descargables = descargables or {}
    cuerpo = '<header class="cabecera-vista"><h1>Tareas</h1></header>'
    cuerpo += _alerta(alerta, tipo="ok")

    grabando = [t for t in tareas if t.get("estado") == "grabando"]
    pendientes = sorted((t for t in tareas if t.get("estado") == "pendiente"),
                        key=lambda t: t.get("inicio_ts", 0))
    # El historial son TODAS las que ya terminaron, salgan bien o mal. Cuando
    # solo listaba las «hecha», una grabación fallida desaparecía de la vista y
    # el usuario no llegaba a enterarse de que no tenía nada.
    historial = [t for t in tareas
                 if t.get("estado") in ("hecha", "parcial", "fallida", "cancelada")][:50]

    cuerpo += '<section class="en-vivo-zona" data-en-vivo>'
    if grabando:
        cuerpo += ('<div class="tarjetas">'
                   + "".join(_tarjeta_en_vivo(t, csrf) for t in grabando) + "</div>")
    cuerpo += "</section>"

    cuerpo += ('<section><h2>Agenda <small>próximos 7 días</small></h2>'
               + _agenda(tareas) + "</section>")

    cuerpo += f'<section><h2>Programadas <small>{len(pendientes)}</small></h2>'
    if pendientes:
        cuerpo += '<ul class="tareas">' + "".join(_fila_tarea(t, csrf) for t in pendientes) + "</ul>"
    else:
        cuerpo += '<p class="vacio">Nada programado. Busca un canal y pincha un programa.</p>'
    cuerpo += "</section>"

    cuerpo += '<section><h2>Historial</h2>'
    if historial:
        cuerpo += '<ul class="tareas">' + "".join(
            _fila_tarea(t, csrf, descargables.get(t.get("id"), 0)) for t in historial) + "</ul>"
    else:
        cuerpo += '<p class="vacio">Todavía no se ha grabado nada.</p>'
    cuerpo += "</section>"

    return base("Tareas", cuerpo, csrf=csrf, usuario=True, refrescar=bool(grabando),
                marco=marco, vista="tareas", cuerpo_extra=_dialogos_confirmar())


def _dialogo(ident, titulo, cuerpo, si, clase_si, no="No, seguir grabando"):
    """Un `<dialog>` de confirmación; el JS abre el que dice `form[data-dialogo]`."""
    return f"""<dialog class="hoja hoja-pequena" id="{ident}">
<header class="hoja-cabecera"><h2>{titulo}</h2>
<button type="button" class="cerrar" data-cerrar aria-label="Cerrar">×</button></header>
<div class="hoja-cuerpo"><p>{cuerpo}</p></div>
<footer class="hoja-pie"><button type="button" class="sutil" data-cerrar autofocus>{no}</button>
<button type="button" class="{clase_si}" data-confirmar-si>{si}</button></footer>
</dialog>"""


def _dialogo_borrar_grabacion():
    """El «¿borrar?» de la página Grabaciones. El detalle (con o sin .srt) lo
    rellena el JS desde `data-detalle` del formulario."""
    return _dialogo("dialogo-borrar-grabacion", "Borrar la grabación",
                    "¿Borrar <em data-confirmar-titulo></em>? "
                    "<span data-confirmar-detalle></span> No se puede deshacer.",
                    "Sí, borrar", "peligro", no="No, conservarla")


def _dialogos_confirmar():
    """Los «¿parar?» y «¿cancelar?» que el JS enseña sin cambiar de página.

    Sin JavaScript no se ven: el servidor devuelve entonces la página de
    confirmación de siempre, que hace exactamente lo mismo.
    """
    return (
        _dialogo("dialogo-parar", "Parar la grabación",
                 "¿Parar ya la grabación de <em data-confirmar-titulo></em>? "
                 "Lo grabado hasta ahora se conserva y la tarea queda como hecha.",
                 "Sí, parar", "primario")
        + _dialogo("dialogo-cancelar", "Cancelar la grabación",
                   "¿Cancelar la grabación de <em data-confirmar-titulo></em>? "
                   "Se para ya y se borra del disco todo lo grabado. "
                   "No se puede deshacer.",
                   "Sí, cancelar y borrar", "peligro"))


def editar_tarea(t, csrf, error=None, marco=None, valores=None, solapes=None,
                 max_conexiones=1, alerta_tipo="error"):
    """Editar una tarea. Como la ficha, admite `valores` (el último envío) y
    `solapes` (el aviso antes de guardar)."""
    inicio = _local(t.get("inicio_ts", 0))
    fin = _local(t.get("fin_ts", 0))
    v = valores or {}
    confirmar = bool(solapes) or bool(v.get("confirmar_solape"))

    cuerpo = (f'<header class="cabecera-vista"><a class="volver" href="/tareas">{_icono("volver")}</a>'
              f'<h1>Editar tarea</h1>{_chapa_estado(t.get("estado", ""))}</header>')
    if solapes:
        cuerpo += _alerta_solapes(solapes)
    elif error:
        cuerpo += _alerta(error, tipo=alerta_tipo)

    if v:
        campos = _campos_tarea(v.get("titulo", t.get("titulo", "")),
                               v.get("fecha_inicio") or _fecha_iso(inicio),
                               v.get("hora_inicio") or _hora(inicio),
                               v.get("fecha_fin") or _fecha_iso(fin),
                               v.get("hora_fin") or _hora(fin), v)
    else:
        campos = _campos_tarea(
            t.get("titulo", ""), _fecha_iso(inicio), _hora(inicio), _fecha_iso(fin), _hora(fin),
            None,
            margen_antes="" if t.get("margen_antes_s") is None else int(t["margen_antes_s"] // 60),
            margen_despues="" if t.get("margen_despues_s") is None else int(t["margen_despues_s"] // 60),
            repetir=t.get("repetir") or "", mover=bool(t.get("mover_a")),
            mover_a=t.get("mover_a") or "")

    cuerpo += f"""
<form method="post" action="/tarea/{_e(t['id'])}" class="tarea-nueva tarjeta estrecha">
{_csrf_input(csrf)}
{'<input type="hidden" name="confirmar_solape" value="1">' if confirmar else ''}
<p class="etiqueta">{_e(t.get('canal_nombre', ''))} <small>{_e(t.get('grupo', ''))}</small></p>
{campos}
<div class="pie-formulario"><a class="sutil" href="/tareas">Cancelar</a>
<button type="submit" class="{'peligro' if confirmar else 'primario'}">{'Guardar de todas formas' if confirmar else 'Guardar cambios'}</button></div>
</form>
"""
    return base("Editar tarea", cuerpo, csrf=csrf, usuario=True, marco=marco, vista="tareas")


def _confirmacion(t, csrf, accion, titulo_pagina, pregunta, si, clase_si, marco):
    """La página de confirmación sin JavaScript: mismos textos que el diálogo."""
    canal = _e(t.get("canal_nombre", ""))
    titulo = _e(t.get("titulo") or "(sin título)")
    cuerpo = f"""<header class="cabecera-vista"><h1>{titulo_pagina}</h1></header>
<div class="confirmar tarjeta estrecha">
<p>{pregunta.format(f"<em>{canal} — {titulo}</em>")}</p>
<form method="post" action="/tarea/{_e(t['id'])}/{accion}" class="pie-formulario">
{_csrf_input(csrf)}
<input type="hidden" name="confirmar" value="1">
<a class="sutil" href="/tareas">No, seguir grabando</a>
<button type="submit" class="{clase_si}">{si}</button>
</form>
</div>"""
    return base("Confirmar", cuerpo, csrf=csrf, usuario=True, marco=marco, vista="tareas")


def confirmar_parar(t, csrf, marco=None):
    """La duda razonable de parar una grabación en marcha: lo grabado se conserva."""
    return _confirmacion(
        t, csrf, "parar", "Parar la grabación",
        "¿Parar ya la grabación de {}? Lo grabado hasta ahora se conserva y la "
        "tarea queda como hecha.", "Sí, parar", "primario", marco)


def confirmar_borrado(t, csrf, marco=None):
    """La duda razonable de cancelar una grabación en marcha: se borra lo grabado."""
    return _confirmacion(
        t, csrf, "borrar", "Cancelar la grabación",
        "¿Cancelar la grabación de {}? Se para ya y se borra del disco todo lo "
        "grabado. No se puede deshacer.", "Sí, cancelar y borrar", "peligro", marco)


# ---- grabaciones -------------------------------------------------------

_TITULO_ORDEN = {
    ("nombre", "asc"): "Ordenado de la A a la Z",
    ("nombre", "desc"): "Ordenado de la Z a la A",
    ("fecha", "desc"): "Ordenado de la más nueva a la más antigua",
    ("fecha", "asc"): "Ordenado de la más antigua a la más nueva",
    ("tamano", "desc"): "Ordenado de la más grande a la más pequeña",
    ("tamano", "asc"): "Ordenado de la más pequeña a la más grande",
}
_COLUMNAS_ORDEN = (("nombre", "Nombre", "asc", "nombre"),
                   ("fecha", "Modificada", "desc", "fecha"),
                   ("tamano", "Tamaño", "desc", "tamaño"))


def _url_grabaciones(orden, dir, **extra):
    """`/grabaciones` con el orden puesto, y lo que se quiera añadir."""
    campos = {"orden": orden, "dir": dir, **extra}
    return "/grabaciones?" + urllib.parse.urlencode(campos)


def _orden_grabaciones(orden, dir):
    """La barra de orden: pulsar la columna activa invierte la dirección."""
    enlaces = ""
    for clave, texto, natural, nombre in _COLUMNAS_ORDEN:
        clase = ' class="orden-tam"' if clave == "tamano" else ""
        if clave == orden:
            contraria = "desc" if dir == "asc" else "asc"
            flecha = " ↑" if dir == "asc" else " ↓"
            enlaces += (f'<a href="{_e(_url_grabaciones(clave, contraria))}"{clase} '
                        f'aria-current="true" title="{_e(_TITULO_ORDEN[(clave, dir)])}">'
                        f'{_e(texto)}<span aria-hidden="true">{flecha}</span></a>')
        else:
            enlaces += (f'<a href="{_e(_url_grabaciones(clave, natural))}"{clase} '
                        f'title="Ordenar por {nombre}">{_e(texto)}</a>')
    return f'<nav class="grabaciones-orden" aria-label="Ordenar">{enlaces}</nav>'


def _ocupacion_grabaciones(ocupado, cuantos, disco):
    """Lo que ocupan las grabaciones y lo que queda libre en el disco."""
    uso = _uso_disco(disco)
    clase, usado_pct, libre, total = uso if uso else ("", 0, 0, 0)
    texto = (f'<p>En grabaciones: <b>{_e(_tamano(ocupado) or "0\u00a0MB")}</b> '
             f'en <b>{cuantos}</b> ficheros</p>')
    if uso:
        texto += (f'<p>Quedan <b>{_giga(libre)}</b> de <b>{_giga(total)}</b> en el disco</p>'
                  f'<span class="progreso"><i style="--p:{usado_pct:.1f}%"></i></span>')
    return f'<div class="tarjeta ocupacion{clase}">{texto}</div>'


def _fila_grabacion(f, csrf, orden, dir):
    """Una fila: nombre (con chapas), fecha, tamaño y sus dos acciones."""
    nombre = _e(f["nombre"])
    chapas = ""
    if f["srt"]:
        chapas += ' <span class="chapa" title="Tiene subtítulos con los cortes de señal">.srt</span>'
    if f["en_curso"]:
        chapas += ' <span class="chapa estado-grabando">Grabando</span>'
    fecha = _local(f["mtime"])
    acciones = ""
    if not f["en_curso"]:
        ruta = _e(f["ruta_relativa"])
        url = "/grabaciones/descargar?f=" + urllib.parse.quote(f["ruta_relativa"], safe="")
        detalle = ("Se borra del disco junto con su .srt." if f["srt"]
                   else "Se borra del disco.")
        titulo = "%s (%s)" % (f["nombre"], _tamano(f["bytes"]) or "0\u00a0MB")
        ver = ""
        if videos.es_reproducible(f["nombre"]):
            url_ver = "/grabaciones/ver?f=" + urllib.parse.quote(
                f["ruta_relativa"], safe="")
            ver = (f'<a class="sutil ver" href="{_e(url_ver)}" '
                   f'aria-label="Ver {nombre}">{_icono("reproducir")}Ver</a>')
        acciones = (
            ver +
            f'<a class="sutil descarga" href="{_e(url)}" download '
            f'aria-label="Descargar {nombre}">{_icono("descargar")}Descargar</a>'
            f'<form method="post" action="/grabaciones/borrar" class="borrar-grabacion" '
            f'data-dialogo="dialogo-borrar-grabacion" data-titulo="{_e(titulo)}" '
            f'data-detalle="{_e(detalle)}">{_csrf_input(csrf)}'
            f'<input type="hidden" name="f" value="{ruta}">'
            f'<input type="hidden" name="orden" value="{_e(orden)}">'
            f'<input type="hidden" name="dir" value="{_e(dir)}">'
            f'<button type="submit" class="sutil peligro-sutil" aria-label="Borrar {nombre}" '
            f'title="Borra el fichero y su .srt del disco">Borrar</button></form>')
    return (f'<li class="grabacion{" en-curso" if f["en_curso"] else ""}">'
            f'<span class="grabacion-nombre">{nombre}{chapas}</span>'
            f'<span class="grabacion-fecha"><time datetime="{fecha.isoformat(timespec="seconds")}">'
            f'{_fecha(fecha)} {_hora(fecha)}</time></span>'
            f'<span class="grabacion-tam">{_e(_tamano(f["bytes"]))}</span>'
            f'<div class="acciones">{acciones}</div></li>')


def _resumen_borrar_todas(filas):
    """(título, detalle) de lo que se borraría: cuántas, cuánto ocupan y qué
    queda grabándose."""
    terminadas = [f for f in filas if not f["en_curso"]]
    en_curso = [f for f in filas if f["en_curso"]]
    total = sum(f["bytes"] for f in terminadas)
    tamano = _tamano(total) or "0\u00a0MB"
    con_srt = any(f.get("srt") for f in terminadas)
    if len(terminadas) == 1:
        titulo = "la grabación %s (%s)" % (terminadas[0]["nombre"], tamano)
        detalle = ("Se borra del disco con su .srt." if con_srt
                   else "Se borra del disco.")
    else:
        titulo = "las %d grabaciones (%s)" % (len(terminadas), tamano)
        detalle = ("Se borran del disco con sus .srt." if con_srt
                   else "Se borran del disco.")
    if len(en_curso) == 1:
        detalle += " La que sigue grabándose no se toca."
    elif en_curso:
        detalle += " Las %d que siguen grabándose no se tocan." % len(en_curso)
    return titulo, detalle


def _boton_borrar_todas(filas, csrf, orden, dir):
    """El formulario de «borrar todas», solo si hay algo terminado que borrar."""
    if not any(not f["en_curso"] for f in filas):
        return ""
    titulo, detalle = _resumen_borrar_todas(filas)
    return (
        '<form method="post" action="/grabaciones/borrar-todas" '
        'class="borrar-grabaciones" data-dialogo="dialogo-borrar-todas" '
        f'data-titulo="{_e(titulo)}" data-detalle="{_e(detalle)}">'
        f'{_csrf_input(csrf)}'
        f'<input type="hidden" name="orden" value="{_e(orden)}">'
        f'<input type="hidden" name="dir" value="{_e(dir)}">'
        '<button type="submit" class="sutil peligro-sutil" '
        'title="Borra del disco todas las grabaciones terminadas">'
        'Borrar todas</button></form>')


def grabaciones(filas, csrf, orden, dir, disco=None, ocupado=0, alerta=None,
                alerta_tipo="error", marco=None):
    """La página Grabaciones. `filas` viene de `psr.grabaciones.listar`;
    sin filas y con `alerta` de error es que la carpeta no se pudo leer."""
    cuerpo = ('<header class="cabecera-vista"><div><h1>Grabaciones</h1></div>'
              f'{_boton_borrar_todas(filas, csrf, orden, dir)}</header>')
    cuerpo += _alerta(alerta, tipo=alerta_tipo)
    cuerpo += _ocupacion_grabaciones(ocupado, len(filas), disco)
    cuerpo += _orden_grabaciones(orden, dir)
    if filas:
        cuerpo += ('<ul class="grabaciones">'
                   + "".join(_fila_grabacion(f, csrf, orden, dir) for f in filas) + "</ul>")
    else:
        cuerpo += '<p class="vacio">Todavía no hay grabaciones en la carpeta.</p>'
    return base("Grabaciones", cuerpo, csrf=csrf, usuario=True, marco=marco,
                vista="grabaciones",
                cuerpo_extra=_dialogo_borrar_grabacion() + _dialogo_borrar_todas())


def ver_grabacion(fila, estado, csrf, marco=None, calidad="baja", estados=None):
    """La página del reproductor: el vídeo preparado o su estado de preparación."""
    tamano = _tamano(fila["bytes"]) or "0\u00a0MB"
    fecha = _local(fila["mtime"])
    cuerpo = (
        '<header class="cabecera-vista">'
        '<a class="volver" href="/grabaciones" title="Volver a Grabaciones">'
        f'{_icono("volver")}</a>'
        f'<div><h1>{_e(fila["nombre"])}</h1>'
        f'<p class="ayuda">{_e(tamano)} · {_e(_fecha(fecha))} '
        f'{_e(_hora(fecha))}</p></div>'
        '</header>')
    ruta_codificada = urllib.parse.quote(fila["ruta_relativa"], safe="")
    url_base = "/grabaciones/ver?f=" + ruta_codificada
    url_original = "/grabaciones/descargar?f=" + ruta_codificada
    url_stream = ("/grabaciones/stream?f=" + ruta_codificada
                  + "&calidad=" + calidad)
    cuerpo += '<p class="player-calidades">Ver en: '
    for q, texto in (("baja", "Baja"), ("media", "Media")):
        actual = "true" if q == calidad else "false"
        cuerpo += (f'<a href="{_e(url_base + "&calidad=" + q)}" '
                   f'aria-current="{actual}">{texto}</a>')
        if q == "baja":
            cuerpo += " · "
    cuerpo += '</p>'
    en_marcha = estado["estado"] in ("preparando", "encolado", "sin_preparar")
    if estado["estado"] == "listo":
        cuerpo += (
            '<section class="tarjeta player-caja">'
            f'<video class="player-video" controls playsinline preload="metadata" '
            f'src="{_e(url_stream)}">'
            f'<p>Tu navegador no puede reproducir este vídeo. Puedes '
            f'<a href="{_e(url_original)}">descargarlo</a>.</p>'
            '</video>'
            '</section>')
    elif en_marcha:
        pct = max(0, min(100, int(estado.get("progreso") or 0)))
        texto = "En cola…" if estado["estado"] == "encolado" else "Convirtiendo…"
        cuerpo += (
            '<section class="tarjeta player-preparando" data-player '
            f'data-player-f="{_e(fila["ruta_relativa"])}" '
            f'data-player-calidad="{_e(calidad)}" '
            f'data-player-clave="{_e(estado["clave"])}">'
            '<span class="etiqueta">Preparando para ver</span>'
            f'<h2>{_e(fila["nombre"])}</h2>'
            '<p class="ayuda">Se está adaptando la grabación para el navegador; '
            'no se modifica el original.</p>'
            '<div class="player-progreso-fila">'
            f'<span data-player-texto>{_e(texto)}</span>'
            f'<b data-player-pct>{pct} %</b></div>'
            '<span class="progreso player-barra">'
            f'<i style="--p:{pct:.1f}%" data-player-barra></i></span>'
            '<p class="ayuda">Esta página se actualizará sola cuando el vídeo '
            'esté listo.</p>'
            '</section>')
    elif estado["estado"] == "error":
        cuerpo += (
            '<p class="alerta" role="alert">No se pudo preparar el vídeo: '
            f'{_e(estado.get("error") or "error desconocido")}</p>'
            '<form method="get" action="/grabaciones/ver" class="acciones">'
            f'<input type="hidden" name="f" value="{_e(fila["ruta_relativa"])}">'
            f'<input type="hidden" name="calidad" value="{_e(calidad)}">'
            '<input type="hidden" name="reintentar" value="1">'
            '<button type="submit" class="primario">Reintentar</button>'
            '</form>')

    opciones = []
    for q, n in (("baja", 2), ("media", 3)):
        e = (estados or {}).get(q) or (
            estado if q == calidad else {"estado": "sin_preparar"})
        est = e.get("estado")
        if est == "listo":
            url = ("/grabaciones/stream?f=" + ruta_codificada
                   + "&calidad=" + q + "&descargar=1")
            opciones.append(
                f'<a class="sutil descarga" data-calidad="{q}" '
                f'href="{_e(url)}" download>'
                f'{n} · Descargar {q} calidad</a>')
        elif est == "error":
            url = url_base + "&calidad=" + q + "&reintentar=1"
            opciones.append(
                f'<a class="sutil" data-calidad="{q}" href="{_e(url)}">'
                f'{n} · Reintentar {q} calidad</a>')
        else:
            url = url_base + "&calidad=" + q
            opciones.append(
                f'<a class="sutil" data-calidad="{q}" href="{_e(url)}">'
                f'{n} · Comprimir a {q} calidad</a>')
    cuerpo += (
        '<section class="tarjeta player-descargas" data-descargas>'
        '<h2>Descargar</h2>'
        '<div class="player-opciones">'
        f'<a class="sutil descarga" data-calidad="original" '
        f'href="{_e(url_original)}">1 · Descargar original</a>'
        + "".join(opciones) +
        '</div>'
        '<p class="ayuda">Baja: 720p máx., 900 kbps (~429 MiB/h). '
        'Media: 1080p máx., 2,5 Mbps (~1,1 GiB/h). El original no se modifica.</p>'
        '</section>')
    cuerpo += ('<p class="player-pie"><a class="sutil" href="/grabaciones">'
               'Volver a Grabaciones</a></p>')
    return base("Ver " + fila["nombre"], cuerpo, csrf=csrf, usuario=True,
                refrescar=2 if en_marcha else False, marco=marco,
                vista="grabaciones")

def _dialogo_borrar_todas():
    """El «¿borrar todas?» de la página Grabaciones: el resumen lo rellena el JS."""
    return _dialogo("dialogo-borrar-todas", "Borrar todas las grabaciones",
                    "¿Borrar <em data-confirmar-titulo></em>? "
                    "<span data-confirmar-detalle></span> No se puede deshacer.",
                    "Sí, borrar todas", "peligro", no="No, conservarlas")


def confirmar_borrar_todas(filas, csrf, orden, dir, marco=None):
    """La confirmación sin JavaScript: mismo texto que el diálogo."""
    titulo, detalle = _resumen_borrar_todas(filas)
    atras = _e(_url_grabaciones(orden, dir))
    cuerpo = f"""<header class="cabecera-vista"><h1>Borrar todas las grabaciones</h1></header>
<div class="confirmar tarjeta estrecha">
<p>¿Borrar <em>{_e(titulo)}</em>? {_e(detalle)} No se puede deshacer.</p>
<form method="post" action="/grabaciones/borrar-todas" class="pie-formulario">
{_csrf_input(csrf)}
<input type="hidden" name="orden" value="{_e(orden)}">
<input type="hidden" name="dir" value="{_e(dir)}">
<input type="hidden" name="confirmar" value="1">
<a class="sutil" href="{atras}">No, conservarlas</a>
<button type="submit" class="peligro">Sí, borrar todas</button>
</form>
</div>"""
    return base("Confirmar", cuerpo, csrf=csrf, usuario=True, marco=marco, vista="grabaciones")


def confirmar_borrar_grabacion(f, csrf, orden, dir, marco=None):
    """La confirmación sin JavaScript: mismo texto que el diálogo."""
    detalle = "Se borra del disco junto con su .srt." if f["srt"] else "Se borra del disco."
    atras = _e(_url_grabaciones(orden, dir))
    cuerpo = f"""<header class="cabecera-vista"><h1>Borrar la grabación</h1></header>
<div class="confirmar tarjeta estrecha">
<p>¿Borrar <em>{_e(f["nombre"])} ({_e(_tamano(f["bytes"]) or "0\u00a0MB")})</em>? {detalle} No se puede deshacer.</p>
<form method="post" action="/grabaciones/borrar" class="pie-formulario">
{_csrf_input(csrf)}
<input type="hidden" name="f" value="{_e(f["ruta_relativa"])}">
<input type="hidden" name="orden" value="{_e(orden)}">
<input type="hidden" name="dir" value="{_e(dir)}">
<input type="hidden" name="confirmar" value="1">
<a class="sutil" href="{atras}">No, conservarla</a>
<button type="submit" class="peligro">Sí, borrar</button>
</form>
</div>"""
    return base("Confirmar", cuerpo, csrf=csrf, usuario=True, marco=marco, vista="grabaciones")


def _srt_segundos(segundos):
    """Como en el .srt: MM:SS, para leer los cortes de un vistazo."""
    s = int(round(segundos))
    return "%02d:%02d" % (s // 60, s % 60)


def _senal_y_cortes(senal, cortes, estado):
    """Cómo entró la señal y qué se perdió después, dicho por separado.

    Son dos cosas distintas y confundirlas es mentir: un corte es la señal que
    se va **habiendo llegado antes**. Una grabación en la que el canal nunca
    respondió no tiene cero cortes: no tiene principio. Lo primero que se pinta
    es, por eso, si la señal llegó y cuánto costó; los cortes vienen después y
    solo cuentan lo de una vez había imagen.
    """
    llego = senal.get("llego")
    espera = senal.get("espera_s")
    intentos = senal.get("intentos_arranque") or 0
    en_curso = senal.get("en_curso")

    partes = []

    if not llego:
        # Nunca llegó nada. Es el caso que decía «ningún corte».
        if en_curso:
            texto = "El canal todavía no ha dado señal"
        else:
            texto = "El canal no dio señal en ningún momento"
        if espera:
            texto += ", y lleva %s intentándolo" % _duracion(espera) if en_curso                 else ": %s intentándolo" % _duracion(espera)
        if senal.get("intentos"):
            texto += " (%d intentos)" % senal["intentos"]
        partes.append('<p class="senal mal">%s. No hay cortes que contar porque '
                      'no llegó a haber imagen.</p>' % _e(texto))
        return "".join(partes)

    if espera and espera >= 30:
        # Tardó en arrancar: hay que decirlo con su nombre y sus números, que
        # es justo lo que no se veía por ningún lado.
        cuando = _local(senal["primer_byte_ts"])
        texto = ("La señal tardó %s en llegar: no conectó hasta las %s"
                 % (_duracion(espera), _hora(cuando)))
        if intentos:
            texto += ", tras %d intento%s" % (intentos, "" if intentos == 1 else "s")
        partes.append('<p class="senal aviso-arranque">%s. Ese rato no está '
                      'grabado, y no cuenta como corte: no se perdió nada por '
                      'el camino, es que no había empezado.</p>' % _e(texto))
    else:
        partes.append('<p class="senal bien ayuda">La señal entró enseguida%s.</p>'
                      % (_e(" (%s)" % _duracion(espera)) if espera else ""))

    if not cortes:
        partes.append('<p class="sin-cortes ayuda">%s</p>' % _e(
            "Y desde que entró no se ha ido ni una vez." if en_curso
            else "Y una vez entró, no se fue ni una vez: lo grabado va del tirón."))
    return "".join(partes)


def detalle_tarea(t, detalle, csrf, marco=None):
    """Todo lo que se sabe de una tarea: cortes con su hora, ficheros, su log.

    La lista enseña el qué; esto enseña el cómo fue. Es también la página desde
    la que se descarga, se edita, se duplica y se quita —los mismos enlaces y
    botones que en la fila de la lista, para que no haya que volver a ella—.
    """
    tid = t.get("id", "")
    estado = t.get("estado", "")
    inicio = _local(t.get("inicio_ts", 0))
    fin = _local(t.get("fin_ts", 0))
    empezo = t.get("empezo_ts")
    termino = t.get("termino_ts")

    cuerpo = (f'<header class="cabecera-vista"><a class="volver" href="/tareas">{_icono("volver")}</a>'
              f'<div><p class="etiqueta">{_e(t.get("canal_nombre", ""))} <small>{_e(t.get("grupo", ""))}</small></p>'
              f'<h1>{_e(t.get("titulo") or "(sin título)")}</h1></div>{_chapa_estado(estado)}</header>')
    cuerpo += '<div class="detalle-tarea">'
    if estado == "grabando":
        cuerpo += ('<section class="en-vivo-zona" data-en-vivo><div class="tarjetas">'
                   + _tarjeta_en_vivo(t, csrf) + "</div></section>")

    filas = [
        ("Programada", "%s %s – %s %s" % (_fecha(inicio), _hora(inicio), _fecha(fin), _hora(fin))),
        ("Duración programada", _duracion(detalle.get("duracion_programada_s") or 0)),
    ]
    if empezo:
        e = _local(empezo)
        filas.append(("Empezó de verdad", "%s %s" % (_fecha(e), _hora(e))))
    if termino:
        e = _local(termino)
        filas.append(("Terminó", "%s %s" % (_fecha(e), _hora(e))))
    if t.get("parada_ts"):
        filas.append(("Parada a mano", "a las %s" % _hora(_local(t["parada_ts"]))))
    if detalle.get("duracion_grabada_s") is not None:
        filas.append(("Grabado (sin los huecos)", _duracion(detalle["duracion_grabada_s"])))
    # Sin bytes no se dice «0»: se dice que no llegó a grabar nada, que es
    # distinto de una grabación de cero bytes.
    filas.append(("Tamaño", _tamano(t.get("bytes", 0)) or "todavía nada"))
    filas.append(("Reconexiones", str(t.get("intentos", 0))))
    ma, md = t.get("margen_antes_s"), t.get("margen_despues_s")
    if ma is not None or md is not None:
        filas.append(("Márgenes", "+%d / +%d\u00a0min" % (int(ma or 0) // 60, int(md or 0) // 60)))
    rep = t.get("repetir")
    if rep:
        filas.append(("Repetición", REPETICIONES_TEXTO.get(rep, rep).lower()))
    if t.get("mover_a"):
        filas.append(("Mover al terminar a", t["mover_a"]))
    if t.get("error"):
        filas.append(("Error", t["error"]))
    filas.append(("Id", tid))
    cuerpo += '<section class="tarjeta"><h2>Datos</h2><dl class="detalle-datos">'
    for clave, valor in filas:
        cuerpo += f'<dt>{_e(clave)}</dt><dd>{_e(valor)}</dd>'
    cuerpo += "</dl></section>"

    # ---- descargas: se pide por tarea, nunca por ruta ----
    descargas = detalle.get("descargas") or []
    if descargas:
        cuerpo += '<section class="tarjeta"><h2>Descargar</h2><ul class="descargas">'
        for d in descargas:
            parte = f' <small>(parte {d["n"] + 1})</small>' if len(descargas) > 1 else ""
            cuerpo += (f'<li><a class="descarga" href="{_e(d["url"])}">{_icono("descargar")}'
                       f'{_e(d["nombre"])}</a>{parte}</li>')
        cuerpo += "</ul></section>"

    # ---- la señal y los cortes ----
    cortes = detalle.get("cortes") or []
    cuerpo += '<section class="tarjeta"><h2>Señal y cortes</h2>'
    cuerpo += _senal_y_cortes(detalle.get("senal") or {}, cortes, estado)
    if cortes:
        cuerpo += ('<table class="cortes"><thead><tr><th>#</th><th>Dentro del '
                   'fichero</th><th>A qué hora fue</th><th>Duró</th></tr></thead><tbody>')
        for i, c in enumerate(cortes, 1):
            dentro = "%s – %s" % (_srt_segundos(c.get("inicio_s", 0)),
                                  _srt_segundos(c.get("fin_s", 0)))
            si = c.get("inicio_ts")
            cuando = "%s %s" % (_fecha(_local(si)), _hora(_local(si))) if si else ""
            cuerpo += (f'<tr><td>{i}</td><td>{_e(dentro)}</td>'
                       f'<td>{_e(cuando)}</td><td>{_e(_duracion(c.get("duracion_s", 0)))}</td></tr>')
        cuerpo += "</tbody></table>"
    cuerpo += "</section>"

    # ---- ficheros ----
    cuerpo += '<section class="tarjeta"><h2>Ficheros</h2><ul class="ficheros">'
    for f in detalle.get("ficheros_detalle") or []:
        tam = _tamano(f["bytes"]) if f.get("existe") else ""
        falta = "" if f.get("existe") else ' <small class="error">(ya no está)</small>'
        cuerpo += (f'<li><span class="nombre">{_e(f["nombre"])}</span> '
                   f'<small>{_e(tam)}</small>{falta}'
                   f'<br><small class="ruta">{_e(f["ruta"])}</small></li>')
    if not detalle.get("ficheros_detalle"):
        cuerpo += '<li class="ayuda">Ningún fichero.</li>'
    cuerpo += "</ul></section>"

    # ---- su trozo de log ----
    registro = detalle.get("registro") or []
    cuerpo += '<section class="tarjeta"><h2>Registro</h2>'
    if registro:
        cuerpo += '<pre class="registro">' + "\n".join(_e(l) for l in registro) + "</pre>"
    else:
        cuerpo += '<p class="ayuda">Nada en el log sobre esta tarea.</p>'
    cuerpo += "</section>"

    cuerpo += '<section class="tarjeta">' + _acciones_tarea(t, csrf, con_detalle=False) + "</section>"
    cuerpo += "</div>"
    return base("Detalle de tarea", cuerpo, csrf=csrf, usuario=True,
                refrescar=(estado == "grabando"), marco=marco, vista="tareas",
                cuerpo_extra=_dialogos_confirmar())


# ---- catch-up ----------------------------------------------------------

def _velocidad_catchup(bps):
    """Velocidad en el formato que usa también app.js."""
    if not bps or bps <= 0:
        return "0.0\u00a0MB/s"
    if bps >= 1024 ** 3:
        return "%.2f\u00a0GB/s" % (bps / 1024 ** 3)
    if bps >= 1024 ** 2:
        return "%.1f\u00a0MB/s" % (bps / 1024 ** 2)
    if bps >= 1024:
        return "%.0f\u00a0kB/s" % (bps / 1024)
    return "%.0f\u00a0B/s" % bps


def _eta_catchup(seg):
    """Tiempo restante legible; None si aún no se sabe."""
    if seg is None:
        return "—"
    total = int(ceil(max(0, seg)))
    if total < 60:
        return "%d\u00a0s" % total
    if total < 3600:
        return "%d\u00a0min\u00a0%d\u00a0s" % (total // 60, total % 60)
    return "%d\u00a0h\u00a0%d\u00a0min" % (total // 3600, (total % 3600) // 60)


def _duracion_catchup(minutos):
    """Duración de una franja: «2 h», «1 h 30 min» o «45 min»."""
    m = int(minutos)
    if m < 60:
        return "%d\u00a0min" % m
    if m % 60 == 0:
        return "%d\u00a0h" % (m // 60)
    return "%d\u00a0h\u00a0%d\u00a0min" % (m // 60, m % 60)


def _opciones_canales_archivo(canales, canal):
    """Las opciones del selector, agrupadas por grupo en el orden recibido."""
    grupos = []
    por_grupo = {}
    for c in canales:
        g = c.get("category_name") or c.get("grupo") or "Sin grupo"
        if g not in por_grupo:
            por_grupo[g] = []
            grupos.append(g)
        por_grupo[g].append(c)
    elegido = str(canal.get("stream_id")) if canal else None
    salida = []
    for g in grupos:
        salida.append('<optgroup label="%s">' % _e(g))
        for c in por_grupo[g]:
            sid = c.get("stream_id")
            sel = " selected" if elegido is not None and str(sid) == elegido else ""
            salida.append('<option value="%s"%s>%s</option>'
                          % (_e(sid), sel, _e(c.get("name", ""))))
        salida.append("</optgroup>")
    return "".join(salida)


def _tarjeta_descarga_activa(trabajo, csrf):
    p = trabajo.get("progreso") or {}
    hechos = int(p.get("hechos") or 0)
    total = int(p.get("total") or 0)
    pct = round(hechos / total * 100) if total > 0 else 0
    hilos_vel = p.get("hilos_vel") or []
    hilos = "".join(
        '<li>Hilo %d <b data-dl-hilo-vel="%d">%s</b></li>'
        % (n, n, _velocidad_catchup(hilos_vel[n - 1])
           if n - 1 < len(hilos_vel) else "—")
        for n in range(1, 5))
    cancelando = trabajo.get("estado") == "cancelando"
    boton = ('<button type="submit" class="sutil peligro-sutil" data-dl-cancelar%s>%s</button>'
             % (" disabled" if cancelando else "",
                "Cancelando…" if cancelando else "Cancelar descarga"))
    etiqueta = ("Descargando en tu navegador"
                if trabajo.get("modo") == "navegador" else "Descargando")
    return f"""<section class="tarjeta catchup-descarga" data-dl-activa="1" data-dl-id="{_e(trabajo.get('id', ''))}">
<div class="dl-cabecera"><div><span class="etiqueta">{etiqueta}</span>
<h2>{_e(trabajo.get('nombre', ''))}</h2>
<p class="ayuda">{_e(trabajo.get('canal_nombre', ''))} · {_e(trabajo.get('inicio', ''))} → {_e(trabajo.get('fin', ''))} · {int(trabajo.get('minutos') or 0)}&nbsp;min</p></div>
<b class="dl-pct" data-dl-pct>{pct} %</b></div>
<span class="progreso dl-barra"><i style="--p:{pct:.1f}%" data-dl-barra></i></span>
<div class="dl-datos">
<span><small>Segmentos</small><b data-dl-hechos>{hechos} de {total}</b></span>
<span><small>Hilos</small><b data-dl-hilos>{int(p.get('hilos') or 0)}</b></span>
<span><small>Velocidad</small><b data-dl-vel>{_e(_velocidad_catchup(p.get('velocidad') or 0))}</b></span>
<span><small>Restante</small><b data-dl-eta>{_e(_eta_catchup(p.get('eta_s')))}</b></span>
<span><small>Descargado</small><b data-dl-bytes>{_e(_tamano(trabajo.get('bytes') or p.get('bytes') or 0) or "0\u00a0MB")}</b></span>
</div>
<ul class="dl-hilos">{hilos}</ul>
<form method="post" action="/catchup/cancelar" class="dl-cancelar">
{_csrf_input(csrf)}
<input type="hidden" name="canal" value="{_e(trabajo.get('canal_id', ''))}">
<input type="hidden" name="ini" value="{_e(trabajo.get('inicio', ''))}">
<input type="hidden" name="fin" value="{_e(trabajo.get('fin', ''))}">
{boton}
</form>
</section>"""


def _resultado_catchup(ultima):
    estado = ultima.get("estado")
    navegador = ultima.get("modo") == "navegador"
    if estado == "terminada":
        nombre = ultima.get("nombre", "")
        tamano = _tamano(ultima.get("bytes", 0)) or "0\u00a0MB"
        if navegador:
            descarga = (f'<p class="alerta ok" role="status">Descarga enviada '
                        f'a tu navegador: <b>{_e(nombre)}</b> ({_e(tamano)}).</p>')
            return (f'<div class="catchup-resultado" data-catchup-resultado>'
                    f'{descarga}</div>')
        q = _e(urllib.parse.quote(nombre))
        descarga = (f'<p class="alerta ok" role="status">Descarga terminada: '
                    f'<b>{_e(nombre)}</b> ({_e(tamano)} · {int(ultima.get("segmentos") or 0)} '
                    f'segmentos en {float(ultima.get("segundos") or 0):.1f}\u00a0s).</p>'
                    f'<p class="player-opciones">'
                    f'<a class="sutil descarga" href="/grabaciones/descargar?f={q}" '
                    f'download>1 · Descargar original</a>'
                    f'<a class="sutil" href="/grabaciones/ver?f={q}&amp;calidad=baja">'
                    f'2 · Comprimir a baja calidad</a>'
                    f'<a class="sutil" href="/grabaciones/ver?f={q}&amp;calidad=media">'
                    f'3 · Comprimir a media calidad</a>'
                    f'<a href="/grabaciones">Ver en Grabaciones</a></p>')
        return f'<div class="catchup-resultado" data-catchup-resultado>{descarga}</div>'
    if estado == "cancelada":
        if navegador:
            return ('<div class="catchup-resultado" data-catchup-resultado>'
                    '<p class="alerta aviso" role="status">Descarga al navegador '
                    'cancelada.</p></div>')
        return ('<div class="catchup-resultado" data-catchup-resultado>'
                '<p class="alerta aviso" role="status">Descarga cancelada; '
                'no se ha guardado nada.</p></div>')
    if estado == "fallida":
        return ('<div class="catchup-resultado" data-catchup-resultado>'
                '<p class="alerta" role="alert">La descarga falló: %s</p></div>'
                % _e(ultima.get("error") or ""))
    return ""


def _cuadrante_catchup(canal, dias, ini, fin, csrf, estado, ahora):
    stream_id = canal.get("stream_id")
    nombre = canal.get("name", "")
    grupo = canal.get("category_name") or canal.get("grupo") or "Sin grupo"
    en_curso = bool((estado or {}).get("en_curso"))

    cabeceras = ['<th class="cuadrante-esquina"></th>']
    for d in dias:
        clase = ' class="hoy"' if d == ahora.date() else ""
        cabeceras.append('<th scope="col"%s>%s</th>'
                         % (clase, _e(logica_catchup.etiqueta_dia(d))))

    lo = min(ini, fin) if (ini and fin) else None
    hi = max(ini, fin) if (ini and fin) else None
    filas = []
    for hora in range(24):
        celdas = ['<th scope="row">%02d</th>' % hora]
        for d in dias:
            momento = datetime(d.year, d.month, d.day, hora)
            if not logica_catchup.disponible(momento, ahora, len(dias)):
                celdas.append('<td><span class="celda-cuadrante no" aria-hidden="true"></span></td>')
                continue
            clases = ["celda-cuadrante", "si"]
            if lo and hi and lo <= momento <= hi:
                clases.append("rango")
            if ini and momento == ini:
                clases.append("inicio")
            if fin and momento == fin:
                clases.append("fin")
            if ini and fin and ini == fin and momento == ini:
                texto = "Inicio y fin"
            elif ini and momento == ini:
                texto = "Inicio"
            elif fin and momento == fin:
                texto = "Fin"
            else:
                texto = ""
            etiqueta = "%s %02d:00" % (logica_catchup.etiqueta_dia(d), hora)
            celdas.append(
                '<td><button type="submit" class="%s" name="celda" value="%s" '
                'title="%s" aria-label="%s">%s</button></td>'
                % (" ".join(clases), _e(logica_catchup.hora_celda(momento)),
                   _e(etiqueta), _e(etiqueta), _e(texto)))
        filas.append("<tr>%s</tr>" % "".join(celdas))

    ocultos = '<input type="hidden" name="canal" value="%s">' % _e(stream_id)
    if ini:
        ocultos += ('<input type="hidden" name="ini" value="%s">'
                    % _e(logica_catchup.hora_celda(ini)))
    if fin:
        ocultos += ('<input type="hidden" name="fin" value="%s">'
                    % _e(logica_catchup.hora_celda(fin)))

    if not ini:
        resumen = "<p>Pincha una hora para elegir el inicio.</p>"
    else:
        def momento_texto(m):
            return "%s, %s:00" % (logica_catchup.etiqueta_dia(m.date()), m.strftime("%H"))

        if fin:
            _, minutos = logica_catchup.franja(lo, hi)
            datos = [("Inicio", _e(momento_texto(lo))), ("Fin", _e(momento_texto(hi))),
                     ("Duración", _e(_duracion_catchup(minutos)))]
        else:
            datos = [("Inicio", _e(momento_texto(ini))), ("Fin", "Pincha la hora final")]
        resumen = "<dl>%s</dl>" % "".join(
            "<div><dt>%s</dt><dd>%s</dd></div>" % d for d in datos)
    limpiar = ('<a class="sutil" href="/catchup?canal=%s">Limpiar</a>' % _e(stream_id)
               if ini else "")

    if en_curso:
        botones = ('<button type="submit" class="primario" disabled>'
                   'Descarga en curso</button>')
    elif not (ini and fin):
        botones = ('<button type="submit" class="primario" disabled>'
                   'Elige inicio y fin</button>')
    else:
        botones = ('<div class="catchup-destinos">'
                   '<button type="submit" name="destino" value="servidor" '
                   'class="primario">Descargar al servidor</button>'
                   '<button type="submit" name="destino" value="navegador" '
                   'class="primario">Descargar en este equipo</button>'
                   '</div>')
    ayuda = ""
    if ini and fin:
        # El nombre se parte, si hace falta, entre el canal y las fechas.
        canal_txt, _, fechas = logica_catchup.nombre_fichero(nombre, lo, hi).rpartition(" - ")
        ayuda = ('<p class="ayuda"><code>%s - <span>%s</span></code></p>'
                 '<p class="ayuda">«Al servidor» lo guarda en Grabaciones; '
                 '«En este equipo» lo descarga tu navegador y no se guarda en '
                 'el servidor.</p>' % (_e(canal_txt), _e(fechas)))

    ini_val = logica_catchup.hora_celda(ini) if ini else ""
    fin_val = logica_catchup.hora_celda(fin) if fin else ""
    return f"""<section class="tarjeta catchup-cuadrante-caja">
<div class="catchup-canal-actual"><b>{_e(nombre)}</b> <small>{_e(grupo)} · {len(dias)}&nbsp;días de archivo</small></div>
<div class="catchup-cuerpo">
<form method="get" action="/catchup" class="catchup-cuadrante" data-cuadrante>
{ocultos}
<div class="cuadrante-envoltura"><table class="cuadrante" style="--dias:{len(dias)}">
<thead><tr>{''.join(cabeceras)}</tr></thead>
<tbody>{''.join(filas)}</tbody>
</table></div>
</form>
<div class="catchup-eleccion">
<div class="catchup-pie">
<div class="catchup-resumen" data-catchup-resumen role="status">{resumen}</div>
{limpiar}
</div>
<form method="post" action="/catchup/descargar" class="catchup-descargar">
{_csrf_input(csrf)}
<input type="hidden" name="canal_id" value="{_e(stream_id)}">
<input type="hidden" name="ini" value="{_e(ini_val)}">
<input type="hidden" name="fin" value="{_e(fin_val)}">
{botones}
{ayuda}
</form>
</div>
</div>
</section>"""


def catchup(canales_archivo, canal, dias, ini, fin, csrf, estado,
            alerta=None, alerta_tipo="error", marco=None, ahora=None):
    """La página Catch-up: selector, cuadrante, dos destinos y resultado."""
    if ahora is None:
        ahora = datetime.now()
    estado = estado or {}
    cuerpo = (f'<header class="cabecera-vista"><div><h1>Catch-up</h1>'
              f'<p class="ayuda">Descarga emisiones pasadas de los canales con archivo.</p>'
              f'</div></header>')
    cuerpo += _alerta(alerta, tipo=alerta_tipo)
    cuerpo += '<div data-catchup>'
    if estado.get("en_curso"):
        cuerpo += _tarjeta_descarga_activa(estado["en_curso"], csrf)
    elif estado.get("ultima"):
        cuerpo += _resultado_catchup(estado["ultima"])
    cuerpo += '</div>'

    if not canales_archivo:
        cuerpo += '<p class="vacio">Ningún canal de la lista tiene archivo (catch-up).</p>'
        return base("Catch-up", cuerpo, csrf=csrf, usuario=True,
                    refrescar=bool(estado.get("en_curso")), marco=marco, vista="catchup")

    cuerpo += f"""<section class="tarjeta catchup-elegir" data-catchup-canal>
<form method="get" action="/catchup" class="catchup-form-canal">
<label><span>Canal con archivo</span>
<select name="canal" required data-catchup-select>{_opciones_canales_archivo(canales_archivo, canal)}</select></label>
<button type="submit" class="primario">Ver cuadrante</button>
</form></section>"""
    if canal is None:
        cuerpo += '<p class="vacio">Elige un canal para ver sus horas disponibles.</p>'
    else:
        cuerpo += _cuadrante_catchup(canal, dias or [], ini, fin, csrf, estado, ahora)

    return base("Catch-up", cuerpo, csrf=csrf, usuario=True,
                refrescar=bool(estado.get("en_curso")), marco=marco, vista="catchup")


# ---- buscar en la programación ------------------------------------------

def programas(q, programas, total, csrf, marco=None):
    """Buscar en la programación de todos los canales.

    Cada resultado lleva su formulario «Grabar» —el mismo de la parrilla de la
    ficha—, para que encontrar un partido y programarlo sean un clic y otro.
    """
    cuerpo = f"""<header class="cabecera-vista"><h1>Programas</h1></header>
<form method="get" action="/programas" class="buscador grande" role="search">
<input type="search" name="q" value="{_e(q)}" placeholder="Buscar en la programación de todos los canales…" aria-label="Buscar programa" autofocus autocomplete="off">
<button type="submit" class="primario">Buscar</button>
</form>
"""
    if len((q or "").strip()) < 2:
        cuerpo += ('<p class="ayuda">Escribe al menos dos letras. Solo se busca en la programación '
                   'que ya está en la caché: la de los canales que has abierto o buscado.</p>')
    elif not programas:
        cuerpo += f'<p class="vacio">Nada que se llame «{_e(q)}» en lo que viene por delante.</p>'
    else:
        cuerpo += (f'<p class="ayuda">{total} programa{"s" if total != 1 else ""} coinciden; '
                   f'se enseñan los {len(programas)} más próximos.</p>')

    ahora_ts = datetime.now().timestamp()
    hoy = datetime.now()
    dia_actual = None
    for p in programas:
        ini = _local(p["inicio_ts"])
        fin = _local(p["fin_ts"])
        if ini.date() != dia_actual:
            if dia_actual is not None:
                cuerpo += "</ul>"
            dia_actual = ini.date()
            cuerpo += f'<h3 class="dia">{_e(_dia_humano(ini, hoy))}</h3><ul class="programas buscados">'
        estado = " en-curso" if p["inicio_ts"] <= ahora_ts < p["fin_ts"] else ""
        cuerpo += (f'<li class="programa{estado}" data-canal-id="{p["canal_id"]}" '
                   f'data-canal-nombre="{_e(p["canal_nombre"])}" data-grupo="{_e(p["grupo"])}" '
                   f'data-inicio-ts="{p["inicio_ts"]}" data-fin-ts="{p["fin_ts"]}" '
                   f'data-titulo="{_e(p["titulo"])}" data-inicio="{_e(_fecha_iso(ini))}" '
                   f'data-hora-inicio="{_e(_hora(ini))}" data-fin="{_e(_fecha_iso(fin))}" '
                   f'data-hora-fin="{_e(_hora(fin))}">'
                   f'<time>{_e(_hora(ini))}<small>{_e(_hora(fin))}</small></time>'
                   f'<div class="programa-texto"><a class="canal" href="/canal/{p["canal_id"]}">{_e(p["canal_nombre"])}</a>'
                   f'<span class="titulo">{_e(p["titulo"])}</span><small>{_e(p["descripcion"])}</small></div>'
                   f'{_form_grabar_programa(p["canal_id"], p["canal_nombre"], p["grupo"], p, csrf)}</li>')
    if dia_actual is not None:
        cuerpo += "</ul>"
    return base("Programas", cuerpo, csrf=csrf, usuario=True, marco=marco, vista="programas",
                cuerpo_extra=hoja_grabar(csrf))
