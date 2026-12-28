"""Pruebas del módulo `catchup` y de la hora de `xtream`.

Sin red y con `AHORA` inyectado: no se toca el panel real ni se crean
carpetas fuera de una carpeta temporal.

    python pruebas/catchup_prueba.py
"""
import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from psr import catchup  # noqa
from psr.xtream import XtreamClient  # noqa

AHORA = datetime(2026, 12, 10, 15, 30)  # jueves

mal = []


def comprueba(que, condicion, detalle=""):
    print("   %-58s %s%s" % (que, "bien" if condicion else "MAL",
                             "" if condicion else "  <- " + str(detalle)[:180]))
    if not condicion:
        mal.append(que)


def lanza(fn, tipo=ValueError):
    try:
        fn()
    except tipo:
        return True
    except Exception:
        return False
    return False


def corre():
    # 1. dias
    comprueba("1a: dias('5') termina hoy",
              catchup.dias("5", AHORA) == [date(2026, 12, 6) + timedelta(days=i)
                                           for i in range(5)],
              catchup.dias("5", AHORA))
    comprueba("1b: dias('30') recorta a 7",
              catchup.dias("30", AHORA) == [date(2026, 12, 4) + timedelta(days=i)
                                            for i in range(7)],
              catchup.dias("30", AHORA))
    for valor in ("", "x", "0", None):
        comprueba("1c: dias(%r) da 5 dias" % (valor,),
                  catchup.dias(valor, AHORA) == [date(2026, 12, 6) + timedelta(days=i)
                                                 for i in range(5)],
                  catchup.dias(valor, AHORA))

    # 2. disponible
    comprueba("2a: hora en curso disponible",
              catchup.disponible(datetime(2026, 12, 10, 15, 0), AHORA, 5) is True)
    comprueba("2b: hora futura de hoy no disponible",
              catchup.disponible(datetime(2026, 12, 10, 16, 0), AHORA, 5) is False)
    comprueba("2c: dia anterior a la ventana no disponible",
              catchup.disponible(datetime(2026, 12, 5, 23, 0), AHORA, 5) is False)
    comprueba("2d: primer dia a las 00:00 disponible",
              catchup.disponible(datetime(2026, 12, 6, 0, 0), AHORA, 5) is True)
    comprueba("2e: se compara la hora, no los minutos",
              catchup.disponible(datetime(2026, 12, 10, 15, 59), AHORA, 5) is True)
    comprueba("2f: inicio == ahora es limite inclusivo",
              catchup.disponible(datetime(2026, 12, 10, 15, 0),
                                 datetime(2026, 12, 10, 15, 0), 5) is True)

    # 3. franja
    comprueba("3a: una celda son 60 minutos",
              catchup.franja(datetime(2026, 12, 10, 15)) == ("2026-12-10:15-00", 60),
              catchup.franja(datetime(2026, 12, 10, 15)))
    comprueba("3b: franja de dos horas",
              catchup.franja(datetime(2026, 12, 10, 14),
                             datetime(2026, 12, 10, 16)) == ("2026-12-10:14-00", 180))
    comprueba("3c: al reves da lo mismo",
              catchup.franja(datetime(2026, 12, 10, 16),
                             datetime(2026, 12, 10, 14)) == ("2026-12-10:14-00", 180))
    comprueba("3d: cruzando dia",
              catchup.franja(datetime(2026, 12, 9, 23),
                             datetime(2026, 12, 10, 1)) == ("2026-12-09:23-00", 180))

    # 4. etiqueta_dia
    comprueba("4: etiqueta_dia",
              catchup.etiqueta_dia(date(2026, 12, 10)) == "Jueves 10/12",
              catchup.etiqueta_dia(date(2026, 12, 10)))

    # 5. hora_celda
    comprueba("5: hora_celda",
              catchup.hora_celda(datetime(2026, 12, 10, 15, 30)) == "2026-12-10:15-00",
              catchup.hora_celda(datetime(2026, 12, 10, 15, 30)))

    # 6. parsear_celda
    comprueba("6a: parsear_celda valida",
              catchup.parsear_celda("2026-12-10:15-00") == datetime(2026, 12, 10, 15, 0))
    comprueba("6b: minuto no cero lanza ValueError",
              lanza(lambda: catchup.parsear_celda("2026-12-10:15-30")))
    comprueba("6c: basura lanza ValueError",
              lanza(lambda: catchup.parsear_celda("basura")))
    comprueba("6d: vacio lanza ValueError",
              lanza(lambda: catchup.parsear_celda("")))

    # 7. validar_franja
    comprueba("7a: valida y ordena",
              catchup.validar_franja("2026-12-09:22-00", "2026-12-09:20-00",
                                     "5", AHORA)
              == (datetime(2026, 12, 9, 20), datetime(2026, 12, 9, 22),
                  "2026-12-09:20-00", 180),
              catchup.validar_franja("2026-12-09:22-00", "2026-12-09:20-00",
                                     "5", AHORA))
    comprueba("7b: hora futura lanza ValueError",
              lanza(lambda: catchup.validar_franja("2026-12-10:16-00",
                                                   "2026-12-10:17-00", "5", AHORA)))
    comprueba("7c: hora fuera de ventana lanza ValueError",
              lanza(lambda: catchup.validar_franja("2026-12-05:10-00",
                                                   "2026-12-05:11-00", "5", AHORA)))
    comprueba("7d: formato malo lanza ValueError",
              lanza(lambda: catchup.validar_franja("basura", "2026-12-09:20-00",
                                                   "5", AHORA)))
    comprueba("7e: minuto no cero lanza ValueError",
              lanza(lambda: catchup.validar_franja("2026-12-09:20-30",
                                                   "2026-12-09:21-00", "5", AHORA)))

    # 8. nombre_fichero
    comprueba("8a: limpia caracteres prohibidos sin sustituir",
              catchup.nombre_fichero("Canal / raro: 1", datetime(2026, 12, 9, 21),
                                     datetime(2026, 12, 9, 23))
              == "Canal  raro 1 - 20261209-2100 a 20261209-2300.ts",
              catchup.nombre_fichero("Canal / raro: 1", datetime(2026, 12, 9, 21),
                                     datetime(2026, 12, 9, 23)))
    nombre_largo = catchup.nombre_fichero("a" * 300, datetime(2026, 12, 9, 21),
                                          datetime(2026, 12, 9, 23))
    comprueba("8b: recorta la base a 120 caracteres",
              nombre_largo.endswith(".ts") and len(nombre_largo) == 123,
              len(nombre_largo))

    # 9. ruta_destino
    with tempfile.TemporaryDirectory() as carpeta:
        ini = datetime(2026, 12, 9, 21)
        fin = datetime(2026, 12, 9, 23)
        esperado = Path(carpeta) / "Canal - 20261209-2100 a 20261209-2300.ts"
        comprueba("9a: ruta nueva",
                  catchup.ruta_destino(carpeta, "Canal", ini, fin) == esperado,
                  catchup.ruta_destino(carpeta, "Canal", ini, fin))
        esperado.write_bytes(b"")
        comprueba("9b: si existe prueba (2)",
                  catchup.ruta_destino(carpeta, "Canal", ini, fin)
                  == Path(carpeta) / "Canal - 20261209-2100 a 20261209-2300 (2).ts")
        (Path(carpeta) / "Canal - 20261209-2100 a 20261209-2300 (2).ts").write_bytes(b"")
        comprueba("9c: si tambien existe prueba (3)",
                  catchup.ruta_destino(carpeta, "Canal", ini, fin)
                  == Path(carpeta) / "Canal - 20261209-2100 a 20261209-2300 (3).ts")
        sin_crear = Path(carpeta) / "no-existe"
        comprueba("9d: no crea carpetas",
                  catchup.ruta_destino(sin_crear, "Canal", ini, fin).parent == sin_crear
                  and not sin_crear.exists())

    # 10. timeshift_url
    cli = XtreamClient("https://panel.example", "u", "p")
    comprueba("10a: timeshift_url",
              cli.timeshift_url(123, "2026-12-09:23-00", 180)
              == "https://panel.example/timeshift/u/p/180/2026-12-09:23-00/123.m3u8",
              cli.timeshift_url(123, "2026-12-09:23-00", 180))
    cli = XtreamClient("https://panel.example", "u/1", "p@2")
    url = cli.timeshift_url(123, "2026-12-09:23-00", 180)
    comprueba("10b: timeshift_url escapa usuario y clave",
              "u%2F1" in url and "p%402" in url, url)

    # 11. catchup_url
    cli = XtreamClient("https://panel.example", "u", "p")
    url = cli.catchup_url(123, "2026-12-09:23-00", 180)
    comprueba("11: catchup_url por query",
              url.startswith("https://panel.example/streaming/timeshift.php?")
              and "username=u&password=p&stream=123&start=2026-12-09%3A23-00&duration=180"
              in url, url)

    # 12. desfase
    cli = XtreamClient("https://panel.example", "u", "p")
    cli.info = {"server_info": {
        "time_now": "2026-12-11 01:05:22",
        "timestamp_now": datetime(2026, 12, 11, 2, 5, 22).timestamp()}}
    comprueba("12a: desfase de una hora menos",
              cli.desfase_servidor() == timedelta(hours=-1),
              cli.desfase_servidor())
    comprueba("12b: a_hora_servidor",
              cli.a_hora_servidor(datetime(2026, 12, 9, 21))
              == datetime(2026, 12, 9, 20))
    comprueba("12c: a_hora_servidor_texto",
              cli.a_hora_servidor_texto("2026-12-09:21-00") == "2026-12-09:20-00")
    for formato, time_now in (("%Y-%m-%d %H:%M", "2026-12-11 01:05"),
                              ("%Y-%m-%dT%H:%M:%S", "2026-12-11T01:05:22")):
        cli = XtreamClient("https://panel.example", "u", "p")
        cli.info = {"server_info": {
            "time_now": time_now,
            "timestamp_now": datetime(2026, 12, 11, 2, 5, 22).timestamp()}}
        comprueba("12e: formato alternativo %s" % (formato,),
                  cli.desfase_servidor() == timedelta(hours=-1),
                  cli.desfase_servidor())
    for info in (None, {"server_info": "no es dict"},
                 {"server_info": {"time_now": "no-fecha", "timestamp_now": 0}},
                 {"server_info": {"time_now": "2026-12-11 01:05:22",
                                  "timestamp_now": "x"}},
                 {"server_info": {"timestamp_now": 0}},
                 {"server_info": {"time_now": "2026-12-11 01:05:22"}}):
        cli = XtreamClient("https://panel.example", "u", "p")
        cli.info = info
        comprueba("12d: datos malos dan timedelta(0) (%r)" % (info,),
                  cli.desfase_servidor() == timedelta(0),
                  cli.desfase_servidor())

    if mal:
        print("\n   MAL: %d comprobaciones -> %s" % (len(mal), ", ".join(mal)))
        return False
    print("\n   BIEN: catchup")
    return True


if __name__ == "__main__":
    sys.exit(0 if corre() else 1)
