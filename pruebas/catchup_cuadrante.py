"""
Pruebas de la lógica pura del cuadrante de catch-up.

Fijan el 2026-12-10 15:30 (jueves) como "ahora" para que días, límites y
etiquetas sean deterministas. No hay red ni ficheros.
"""
import sys
import os
from datetime import date, datetime, timedelta

# Insertar la raíz del proyecto en sys.path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import catchup
from xtream import XtreamClient

AHORA = datetime(2026, 12, 10, 15, 30)


def test_dias():
    """dias() lista del más antiguo a hoy, con recorte y valores por defecto."""
    dias = catchup.dias("5", AHORA)
    esperado = [date(2026, 12, 6) + timedelta(days=i) for i in range(5)]
    assert dias == esperado, f"dias('5') = {dias} != {esperado}"
    assert dias[-1] == date(2026, 12, 10), "hoy debe ser el último"
    print("[OK] dias('5') da 06..10 con hoy al final")

    recortados = catchup.dias("30", AHORA)
    assert len(recortados) == catchup.DIAS_MAX, \
        f"dias('30') tiene {len(recortados)} elementos, no {catchup.DIAS_MAX}"
    assert recortados[0] == date(2026, 12, 4) and recortados[-1] == date(2026, 12, 10), \
        f"dias('30') = {recortados}"
    print("[OK] dias('30') se recorta a 7")

    for valor in ("", "x", "0"):
        obtenidos = catchup.dias(valor, AHORA)
        assert len(obtenidos) == catchup.DIAS_POR_DEFECTO, \
            f"dias({valor!r}) tiene {len(obtenidos)} elementos"
        assert obtenidos[-1] == date(2026, 12, 10), \
            f"dias({valor!r}) no termina en hoy"
    print("[OK] dias(''), dias('x') y dias('0') usan 5 días")


def test_disponible():
    """disponible() acepta la hora en curso y el primer día de la ventana."""
    assert catchup.disponible(datetime(2026, 12, 10, 15, 0), AHORA, 5), \
        "la hora en curso debe estar disponible"
    assert not catchup.disponible(datetime(2026, 12, 10, 16, 0), AHORA, 5), \
        "una hora futura no debe estar disponible"
    assert not catchup.disponible(datetime(2026, 12, 5, 23, 0), AHORA, 5), \
        "una hora anterior al primer día no debe estar disponible"
    assert catchup.disponible(datetime(2026, 12, 6, 0, 0), AHORA, 5), \
        "el primer día de la ventana debe estar disponible"
    print("[OK] disponible() respeta hora en curso y límites")


def test_franja():
    """franja() devuelve el inicio formateado y cada celda cuenta 60 minutos."""
    assert catchup.franja(datetime(2026, 12, 10, 15, 0)) == \
        ("2026-12-10:15-00", 60), "una sola hora debe durar 60 minutos"
    assert catchup.franja(datetime(2026, 12, 10, 14, 0),
                          datetime(2026, 12, 10, 16, 0)) == \
        ("2026-12-10:14-00", 180), "14:00..16:00 debe dar 180 minutos"
    assert catchup.franja(datetime(2026, 12, 10, 16, 0),
                          datetime(2026, 12, 10, 14, 0)) == \
        ("2026-12-10:14-00", 180), "los extremos al revés deben ordenarse"
    assert catchup.franja(datetime(2026, 12, 9, 23, 0),
                          datetime(2026, 12, 10, 1, 0)) == \
        ("2026-12-09:23-00", 180), "la franja puede cruzar de día"
    print("[OK] franja() formatea, ordena y cruza días")


def test_url():
    """La URL de timeshift del cliente coincide con el formato del panel."""
    cliente = XtreamClient("https://panel.example", "u", "p")
    url = cliente.timeshift_url(123, "2026-12-09:23-00", 180)
    esperada = "https://panel.example/timeshift/u/p/180/2026-12-09:23-00/123.m3u8"
    assert url == esperada, f"URL {url} != {esperada}"
    print("[OK] timeshift_url() usa la ruta acordada")


def test_etiqueta_dia():
    """La etiqueta usa abreviaturas fijas, sin depender del locale."""
    assert catchup.etiqueta_dia(date(2026, 12, 10)) == "Jueves 10/12", \
        catchup.etiqueta_dia(date(2026, 12, 10))
    print("[OK] etiqueta_dia() da 'Jueves 10/12'")


def test_hora_servidor():
    """El desfase sale del server_info, no de asumir UTC ni +1."""
    cli = XtreamClient("https://panel.example", "u", "p")
    cli.info = {"server_info": {
        "time_now": "2026-12-11 01:05:22",
        "timestamp_now": datetime(2026, 12, 11, 2, 5, 22).timestamp()}}
    assert cli.desfase_servidor() == timedelta(hours=-1), \
        f"desfase {cli.desfase_servidor()} != -1h"
    assert cli.a_hora_servidor(datetime(2026, 12, 9, 21, 0)) == \
        datetime(2026, 12, 9, 20, 0), "a_hora_servidor() no resta la hora"
    assert cli.a_hora_servidor_texto("2026-12-09:21-00") == \
        "2026-12-09:20-00", "a_hora_servidor_texto() no resta la hora"
    cli.info = None
    assert cli.desfase_servidor() == timedelta(0), \
        "sin info el desfase debe ser 0"
    cli.info = {"server_info": "no es dict"}
    assert cli.desfase_servidor() == timedelta(0), \
        "un server_info inválido debe dar desfase 0"
    cli.info = {"server_info": {"time_now": "no-fecha", "timestamp_now": "x"}}
    assert cli.desfase_servidor() == timedelta(0), \
        "datos ilegibles deben dar desfase 0"
    print("[OK] desfase_servidor() usa time_now y timestamp_now")


def main():
    try:
        test_dias()
        test_disponible()
        test_franja()
        test_url()
        test_etiqueta_dia()
        test_hora_servidor()
        print("--- BIEN")
        return 0
    except AssertionError as e:
        print(f"--- MAL: {e}")
        return 1
    except Exception as e:
        print(f"--- MAL: {type(e).__name__}: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
