"""Lógica pura del cuadrante de catch-up (archivo de un canal Xtream).

Sin red, sin interfaz y sin tocar ficheros salvo consultar si existen: fechas,
horas, celdas y nombre/destino del fichero, para poder probarlo con un «ahora»
inyectado.
"""

import re
from datetime import datetime, timedelta
from pathlib import Path

# El panel no suele guardar más de una semana; se topa por si miente.
DIAS_MAX = 7
# Valor razonable cuando tv_archive_duration falta o no se entiende.
DIAS_POR_DEFECTO = 5
HORAS = 24

# Nombres completos, capitalizados: el cuadrante no usa locale del sistema.
_DIAS = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado",
         "Domingo")

CARACTERES_INVALIDOS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def dias(duracion, ahora=None):
    """Días con archivo, del más antiguo a hoy (hoy el último).

    `duracion` es texto o número en días; si no se entiende o es <= 0 se usan
    DIAS_POR_DEFECTO días; nunca se superan DIAS_MAX. `ahora` se inyecta en
    las pruebas y por omisión es la hora local.
    """
    if ahora is None:
        ahora = datetime.now()
    try:
        n = int(duracion)
    except (TypeError, ValueError):
        n = DIAS_POR_DEFECTO
    if n <= 0:
        n = DIAS_POR_DEFECTO
    n = min(n, DIAS_MAX)

    hoy = ahora.date()
    return [hoy - timedelta(days=i) for i in range(n - 1, -1, -1)]


def disponible(momento, ahora, n_dias):
    """True si la hora de `momento` cae en la ventana de `n_dias` días.

    La ventana empieza a las 00:00 del día más antiguo y termina en `ahora`,
    ambos inclusive. Se compara el inicio de la hora de `momento` para que la
    hora en curso siga disponible aunque `ahora` vaya por la mitad.
    """
    inicio = momento.replace(minute=0, second=0, microsecond=0)
    desde = (ahora - timedelta(days=n_dias - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return desde <= inicio <= ahora


def franja(ini, fin=None):
    """Inicio y minutos de una franja de celdas horarias.

    `ini` y `fin` son inicios de hora; sin `fin` la franja es solo esa hora.
    Cada celda cuenta la hora entera. Si los extremos vienen al revés se
    ordenan.
    """
    if fin is None:
        fin = ini
    if fin < ini:
        ini, fin = fin, ini
    minutos = int((fin - ini).total_seconds() // 60) + 60
    return ini.strftime("%Y-%m-%d:%H-%M"), minutos


def etiqueta_dia(d):
    """Etiqueta del día, p. ej. 'Miércoles 09/12'."""
    return f"{_DIAS[d.weekday()]} {d.day:02d}/{d.month:02d}"


def hora_celda(momento):
    """Valor de la celda del cuadrante: 'AAAA-MM-DD:HH-00'."""
    return momento.strftime("%Y-%m-%d:%H-00")


def parsear_celda(texto):
    """Interpreta una celda 'AAAA-MM-DD:HH-MM' estricta (minuto y segundo 00)."""
    try:
        momento = datetime.strptime(texto, "%Y-%m-%d:%H-%M")
    except (TypeError, ValueError):
        raise ValueError(f"hora de celda inválida: {texto!r}")
    if (momento.second != 0
            or momento.strftime("%Y-%m-%d:%H-%M") != texto):
        raise ValueError(f"hora de celda inválida: {texto!r}")
    if momento.minute != 0:
        raise ValueError("las celdas tienen que ser horas en punto (minuto 00)")
    return momento


def validar_franja(ini_texto, fin_texto, duracion, ahora=None):
    """Valida y ordena una franja elegida en el cuadrante.

    Devuelve `(ini, fin, inicio_texto, minutos)` con las horas ya ordenadas.
    """
    if ahora is None:
        ahora = datetime.now()
    n_dias = len(dias(duracion, ahora))
    ini = parsear_celda(ini_texto)
    fin = parsear_celda(fin_texto)
    if not disponible(ini, ahora, n_dias) or not disponible(fin, ahora, n_dias):
        raise ValueError(
            "la franja elegida no está disponible en el archivo del canal")
    if fin < ini:
        ini, fin = fin, ini
    inicio_texto, minutos = franja(ini, fin)
    return ini, fin, inicio_texto, minutos


def nombre_fichero(canal_nombre, ini, fin):
    """Nombre del .ts de una grabación de catch-up, saneado para el disco."""
    base = (f"{canal_nombre} - {ini:%Y%m%d-%H%M} a {fin:%Y%m%d-%H%M}")
    base = CARACTERES_INVALIDOS.sub("", base)[:120]
    if not base:
        base = "catchup"
    return base + ".ts"


def ruta_destino(directorio, canal_nombre, ini, fin):
    """Ruta libre dentro de `directorio`, con « (2)», « (3)»… si ya existe."""
    nombre = nombre_fichero(canal_nombre, ini, fin)
    ruta = Path(directorio) / nombre
    if not ruta.exists():
        return ruta
    raiz = Path(nombre).stem
    ext = Path(nombre).suffix
    i = 2
    while True:
        candidato = Path(directorio) / f"{raiz} ({i}){ext}"
        if not candidato.exists():
            return candidato
        i += 1
