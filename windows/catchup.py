"""
Lógica pura del cuadrante de catch-up (archivo de un canal Xtream).

Sin Tk, sin red y sin ficheros: solo fechas y horas, para poder probarla con
un "ahora" inyectado. La interfaz pública la consume la interfaz de usuario.
"""
from datetime import datetime, timedelta

# El panel no suele guardar más de una semana; se topa por si miente.
DIAS_MAX = 7
# Valor razonable cuando tv_archive_duration falta o no se entiende.
DIAS_POR_DEFECTO = 5

# Nombres completos, capitalizados: el cuadrante no usa locale del sistema.
_DIAS = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado",
         "Domingo")


def dias(duracion, ahora=None):
    """Días con archivo, del más antiguo a hoy (hoy el último).

    `duracion` es tv_archive_duration (texto o número, en días). Si no se
    entiende o es <= 0 se usan DIAS_POR_DEFECTO días; nunca se superan
    DIAS_MAX. `ahora` se inyecta en las pruebas y por omisión es la hora local.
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

    La ventana son los `n_dias` días de archivo, contando hoy: empieza a las
    00:00 del día más antiguo de `dias()` y termina en `ahora`. Se compara el
    inicio de la hora de `momento` (no sus minutos) para que la hora en curso
    siga disponible aunque `ahora` vaya por la mitad.
    """
    inicio = momento.replace(minute=0, second=0, microsecond=0)
    desde = (ahora - timedelta(days=n_dias - 1)).replace(
        hour=0, minute=0, second=0, microsecond=0)
    return desde <= inicio <= ahora


def franja(ini, fin=None):
    """Inicio y minutos de una franja de celdas horarias (API heredada).

    `ini` y `fin` son inicios de hora; sin `fin` la franja es solo esa hora.
    Cada celda cuenta la hora entera (la misma celda son 60 minutos). Si los
    extremos vienen al revés se ordenan. La aplicación ya no la usa para
    descargar: la fila de fecha/hora y el tramo exacto van por `minutos_entre`;
    se conserva para quien trabaje con horas enteras."""
    if fin is None:
        fin = ini
    if fin < ini:
        ini, fin = fin, ini
    minutos = int((fin - ini).total_seconds() // 60) + 60
    return ini.strftime("%Y-%m-%d:%H-%M"), minutos


def etiqueta_dia(d):
    """Etiqueta del día, p. ej. 'Miércoles 09/12'."""
    return f"{_DIAS[d.weekday()]} {d.day:02d}/{d.month:02d}"


def desde_texto(texto, dias):
    """'dd/mm HH:MM' -> datetime del día de `dias` que coincide.

    Mismo día y mes; el año sale de `dias`. ValueError si el formato no vale
    o la fecha no está en `dias`.
    """
    if not isinstance(texto, str):
        raise ValueError("Formato: dd/mm HH:MM")
    partes = texto.split()
    if len(partes) != 2:
        raise ValueError("Formato: dd/mm HH:MM")
    try:
        # Con un año bisiesto por delante: sin año, strptime usa 1900 y
        # rechaza el 29 de febrero.
        dt = datetime.strptime("2000 " + texto, "%Y %d/%m %H:%M")
    except ValueError:
        raise ValueError("Formato: dd/mm HH:MM") from None
    for d in dias:
        if d.day == dt.day and d.month == dt.month:
            return datetime(d.year, d.month, d.day, dt.hour, dt.minute)
    raise ValueError("La fecha no está en el archivo disponible")


def minutos_entre(ini, fin):
    """Minutos exactos de [ini, fin): exige fin > ini y al menos 1 minuto."""
    total = (fin - ini).total_seconds()
    if total <= 0:
        raise ValueError("El fin debe ser posterior al inicio")
    minutos = int(total // 60)
    if minutos < 1:
        raise ValueError("La franja mínima es de 1 minuto")
    return minutos


def formato_campo(dt):
    """Texto de fecha/hora para los campos de la fila: 'dd/mm HH:MM'."""
    return dt.strftime("%d/%m %H:%M")
