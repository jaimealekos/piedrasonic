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
    """Inicio y minutos de una franja de celdas horarias.

    `ini` y `fin` son inicios de hora; sin `fin` la franja es solo esa hora.
    Cada celda cuenta la hora entera (la misma celda son 60 minutos). Si los
    extremos vienen al revés se ordenan.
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
