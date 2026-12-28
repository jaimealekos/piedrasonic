"""Pruebas del módulo `directo`.

Sin red y sin ficheros: reloj falso inyectado en todas las pruebas.

    python3 pruebas/directo_prueba.py
"""
import os
import re
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from psr import directo  # noqa

mal = []


def comprueba(que, condicion, detalle=""):
    print("   %-58s %s%s" % (que, "bien" if condicion else "MAL",
                             "" if condicion else "  <- " + str(detalle)[:180]))
    if not condicion:
        mal.append(que)


class Reloj:
    def __init__(self, ahora=1000):
        self.ahora = ahora

    def __call__(self):
        return self.ahora


def lanza(fn, tipo=ValueError):
    try:
        fn()
    except tipo:
        return True
    except Exception:
        return False
    return False


def corre():
    # 1. token basico y dos tokens distintos
    reloj = Reloj(1000)
    servicio = directo.ServicioDirecto(reloj=reloj)
    t1 = servicio.token(1001, "La 1")
    t2 = servicio.token(1001, "La 1")
    comprueba("1a: token es cadena no vacia de [A-Za-z0-9_-]",
              isinstance(t1, str) and bool(t1)
              and re.fullmatch(r"[A-Za-z0-9_-]+", t1) is not None,
              t1)
    comprueba("1b: dos llamadas seguidas dan tokens distintos",
              t1 != t2, (t1, t2))
    esperado = {"canal_id": 1001, "nombre": "La 1",
                "expira_ts": 1000 + 43200}
    comprueba("1c: resolver devuelve el primer token",
              servicio.resolver(t1) == esperado, servicio.resolver(t1))
    comprueba("1d: resolver devuelve el segundo token",
              servicio.resolver(t2) == esperado, servicio.resolver(t2))

    # 2. tokens desconocidos o vacios
    comprueba("2a: resolver('no-existe') da None",
              servicio.resolver("no-existe") is None)
    comprueba("2b: resolver('') da None",
              servicio.resolver("") is None)
    comprueba("2c: resolver(None) da None",
              servicio.resolver(None) is None)
    comprueba("2d: resolver con token raro no lanza",
              servicio.resolver(["raro"]) is None)

    # 3. caducidad con reloj que avanza
    reloj = Reloj(1000)
    servicio = directo.ServicioDirecto(reloj=reloj, vida_s=60)
    t = servicio.token(1001, "La 1")
    reloj.ahora = 1059
    comprueba("3a: a t=1059 sigue vigente",
              servicio.resolver(t) is not None, servicio.resolver(t))
    reloj.ahora = 1060
    comprueba("3b: a t=1060 da None", servicio.resolver(t) is None)
    comprueba("3c: segunda llamada a resolver sigue dando None",
              servicio.resolver(t) is None)
    comprueba("3d: la entrada caducada se borro",
              t not in servicio._tokens, list(servicio._tokens))

    # 4. token nuevo purga entradas caducadas
    reloj = Reloj(1000)
    servicio = directo.ServicioDirecto(reloj=reloj, vida_s=60)
    viejo = servicio.token(1001, "La 1")
    reloj.ahora = 1061
    nuevo = servicio.token(1002, "La 2")
    comprueba("4a: el token caducado se purgo al crear otro",
              viejo not in servicio._tokens and nuevo in servicio._tokens,
              list(servicio._tokens))
    comprueba("4b: solo queda el token nuevo",
              len(servicio._tokens) == 1, len(servicio._tokens))
    comprueba("4c: el token viejo ya no resuelve",
              servicio.resolver(viejo) is None)

    # 5. canales distintos y copia del resultado
    reloj = Reloj(2000)
    servicio = directo.ServicioDirecto(reloj=reloj, vida_s=60)
    ta = servicio.token(1001, "Uno")
    tb = servicio.token(1002, "Dos")
    comprueba("5a: cada token resuelve a su canal",
              servicio.resolver(ta)["canal_id"] == 1001
              and servicio.resolver(tb)["canal_id"] == 1002,
              (servicio.resolver(ta), servicio.resolver(tb)))
    copia = servicio.resolver(ta)
    copia["canal_id"] = 9999
    copia["nombre"] = "mutado"
    copia["expira_ts"] = 1
    comprueba("5b: mutar el resultado no altera el guardado",
              servicio.resolver(ta) == {"canal_id": 1001, "nombre": "Uno",
                                        "expira_ts": 2000 + 60},
              servicio.resolver(ta))

    # 6. vida_s distinto, canal en texto y nombre vacio
    reloj = Reloj(500)
    servicio = directo.ServicioDirecto(reloj=reloj, vida_s=1)
    t = servicio.token("123", "")
    resuelto = servicio.resolver(t)
    comprueba("6a: canal de texto se guarda como entero",
              resuelto is not None and resuelto["canal_id"] == 123
              and isinstance(resuelto["canal_id"], int),
              resuelto)
    comprueba("6b: nombre vacio se guarda como cadena vacia",
              resuelto is not None and resuelto["nombre"] == "",
              resuelto)
    comprueba("6c: con vida_s=1 caduca a los 1 s",
              resuelto is not None and resuelto["expira_ts"] == 501,
              resuelto)
    reloj.ahora = 501
    comprueba("6d: a t=501 el token de vida 1 ya caduco",
              servicio.resolver(t) is None)
    comprueba("6e: canal no numerico lanza ValueError",
              lanza(lambda: servicio.token("abc")))
    comprueba("6f: canal None lanza TypeError",
              lanza(lambda: servicio.token(None), TypeError))

    # 7. constante de vida por defecto
    comprueba("7: VIDA_TOKEN_S == 12 * 3600",
              directo.VIDA_TOKEN_S == 12 * 3600, directo.VIDA_TOKEN_S)

    if mal:
        print("\n   MAL: %d comprobaciones -> %s" % (len(mal), ", ".join(mal)))
        return False
    print("\n   BIEN: directo")
    return True


if __name__ == "__main__":
    sys.exit(0 if corre() else 1)
