"""Pruebas del módulo `catchup-descargas`: gestor de descargas en segundo plano.

Sin red: se inyectan cliente y descargador falsos, y la config es real sobre
un directorio temporal. Las esperas usan `esperar(timeout)` o `Event`.

    python3 pruebas/catchup_descargas_prueba.py
"""

import logging
import os
import shutil
import sys
import tempfile
import threading
from datetime import date, datetime
from pathlib import Path

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from psr import catchup, catchup_descargas  # noqa
from psr.catchup_descargas import (  # noqa
    DescargaEnCurso, GestorDescargas, tiempo_maximo)
from psr.config import Config  # noqa
from psr.descarga import DescargaError  # noqa
from psr.xtream import XtreamError  # noqa


INI = datetime(2026, 12, 9, 21, 0)
FIN = datetime(2026, 12, 9, 23, 0)
INICIO_TEXTO = "2026-12-09:21-00"
MINUTOS = 180
CANAL = {"stream_id": 123, "name": "Canal Prueba"}
PANEL = {
    "url": "http://panel:8080",
    "usuario": "usuario",
    "contrasena": "clave",
    "user_agent": "UA-prueba",
    "formato": "ts",
}

mal = []


def comprueba(que, condicion, detalle=""):
    print("   %-58s %s%s" % (que, "bien" if condicion else "MAL",
                             "" if condicion else "  <- " + str(detalle)[:180]))
    if not condicion:
        mal.append(que)


class Captura(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lineas = []

    def emit(self, record):
        self.lineas.append(self.format(record))


LOG = logging.getLogger("catchup_descargas_prueba")
LOG.handlers.clear()
LOG.setLevel(logging.DEBUG)
LOG.propagate = False
CAP = Captura()
CAP.setFormatter(logging.Formatter("%(message)s"))
LOG.addHandler(CAP)


class InstanciaFalsa:
    def __init__(self, exterior):
        self.exterior = exterior

    def login(self):
        self.exterior.logins += 1
        if self.exterior.error_login is not None:
            raise self.exterior.error_login
        return {}

    def a_hora_servidor_texto(self, texto):
        self.exterior.horas.append(texto)
        return self.exterior.hora_devuelta

    def timeshift_url(self, stream_id, inicio_srv, minutos):
        self.exterior.urls.append((stream_id, inicio_srv, minutos))
        if self.exterior.error_url is not None:
            raise self.exterior.error_url
        return self.exterior.url_resultante


class ClienteFalso:
    """Fabrica instancias falsas de XtreamClient y recuerda los argumentos."""

    def __init__(self, error_login=None, error_url=None):
        self.error_login = error_login
        self.error_url = error_url
        self.hora_devuelta = "2026-12-09:22-00"
        self.url_resultante = "http://panel:8080/timeshift/falsa.m3u8"
        self.llamadas = []
        self.logins = 0
        self.horas = []
        self.urls = []

    def __call__(self, url, usuario, contrasena, user_agent=None,
                 output=None, timeout=None):
        self.llamadas.append({
            "url": url, "usuario": usuario, "contrasena": contrasena,
            "user_agent": user_agent, "output": output, "timeout": timeout,
        })
        return InstanciaFalsa(self)


class DescargadorFalso:
    """Sustituto de `descarga_hls`, configurable y sin tocar disco."""

    def __init__(self, resultado=None, error=None, progreso=None,
                 bloquear=False, espera_cancelacion=False, inicia_salida=False):
        self.resultado = resultado
        self.error = error
        self.progreso = progreso
        self.bloquear = bloquear
        self.espera_cancelacion = espera_cancelacion
        self.inicia_salida = inicia_salida
        self.llamadas = []
        self.entro = threading.Event()
        self.soltar = threading.Event()

    def __call__(self, url, destino, user_agent=None, on_progreso=None,
                 cancelado=None, max_s=None, hilos=None, salida=None):
        self.llamadas.append({
            "url": url, "destino": destino, "user_agent": user_agent,
            "on_progreso": on_progreso, "cancelado": cancelado,
            "max_s": max_s, "hilos": hilos, "salida": salida,
        })
        if salida is not None and self.inicia_salida:
            salida.iniciado = True
        if self.progreso is not None and on_progreso is not None:
            on_progreso(self.progreso)
        self.entro.set()
        if self.espera_cancelacion:
            cancelado.wait(5)
            if cancelado.is_set():
                raise DescargaError("descarga cancelada")
        if self.bloquear:
            self.soltar.wait(5)
        if self.error is not None:
            raise self.error
        if self.resultado is not None:
            return dict(self.resultado)
        return {"destino": destino, "segmentos": 8, "bytes": 4000,
                "segundos": 1.5}


class SalidaFalsa:
    """Salida de `transmitir` para las pruebas, sin tocar disco ni red."""

    def __init__(self):
        self.iniciado = False
        self.trozos = []
        self.terminado = False

    def write(self, datos):
        self.iniciado = True
        self.trozos.append(bytes(datos))

    def terminar(self):
        self.terminado = True


def lanza(fn, tipo=ValueError):
    try:
        fn()
    except tipo:
        return True
    except Exception:
        return False
    return False


def corre():
    temporal = tempfile.mkdtemp(prefix="catchup_descargas_")
    try:
        datos = os.path.join(temporal, "datos")
        grabaciones = os.path.join(temporal, "grabaciones")
        cfg = Config(datos)
        cfg.set("carpeta_grabaciones", grabaciones)
        cfg.aplicar_carpeta_grabaciones()
        cfg.set("panel", dict(PANEL))

        def nuevo(cliente=None, descargador=None):
            return GestorDescargas(
                cfg, LOG,
                cliente=cliente if cliente is not None else ClienteFalso(),
                descargador=(descargador if descargador is not None
                             else DescargadorFalso()))

        print("\n=== catchup-descargas: tiempo máximo y estado vacío ===")
        comprueba("1a: tiempo_maximo(1) == 1800",
                  tiempo_maximo(1) == 1800, tiempo_maximo(1))
        comprueba("1b: tiempo_maximo(10) == 3000",
                  tiempo_maximo(10) == 3000, tiempo_maximo(10))
        comprueba("1c: tiempo_maximo(60) == 15000",
                  tiempo_maximo(60) == 15000, tiempo_maximo(60))

        g = nuevo()
        comprueba("2a: estado vacío",
                  g.estado() == {"en_curso": None, "ultima": None},
                  g.estado())
        comprueba("2b: cancelar sin nada devuelve False",
                  g.cancelar() is False)
        comprueba("2c: esperar(0) sin nada devuelve None",
                  g.esperar(0) is None)

        print("\n=== catchup-descargas: iniciar, progreso y resultado ===")
        d = DescargadorFalso(bloquear=True)
        g = nuevo(descargador=d)
        trabajo = g.iniciar(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS)
        comprueba("3a: iniciar devuelve estado preparando",
                  trabajo["estado"] == "preparando", trabajo)
        comprueba("3b: nombre con canal y franja",
                  "Canal Prueba" in trabajo["nombre"]
                  and "20261209-2100" in trabajo["nombre"]
                  and trabajo["nombre"].endswith(".ts"),
                  trabajo["nombre"])
        comprueba("3c: destino dentro de grabaciones_dir",
                  Path(trabajo["destino"]).parent == Path(grabaciones)
                  and Path(trabajo["destino"]).name == trabajo["nombre"],
                  trabajo["destino"])
        comprueba("3d: forma del trabajo",
                  trabajo["canal_id"] == 123
                  and trabajo["canal_nombre"] == "Canal Prueba"
                  and trabajo["inicio"] == INICIO_TEXTO
                  and trabajo["fin"] == "2026-12-09:23-00"
                  and trabajo["minutos"] == MINUTOS
                  and trabajo["bytes"] == 0
                  and trabajo["segmentos"] == 0
                  and trabajo["segundos"] is None
                  and trabajo["error"] is None
                  and trabajo["terminado_ts"] is None
                  and trabajo["progreso"]["hechos"] == 0
                  and trabajo["progreso"]["hilos_bytes"] == []
                  and isinstance(trabajo["id"], str)
                  and len(trabajo["id"]) == 8,
                  trabajo)
        d.entro.wait(2)
        en_curso = g.estado()["en_curso"]
        segundo_error = None
        try:
            g.iniciar(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS)
        except DescargaEnCurso as e:
            segundo_error = e
        except Exception as e:
            segundo_error = ("otro", e)
        comprueba("3e: estado() con en_curso no nulo y segundo iniciar falla",
                  en_curso is not None
                  and isinstance(segundo_error, DescargaEnCurso)
                  and g.estado()["en_curso"]["id"] == trabajo["id"],
                  (en_curso, segundo_error))
        d.soltar.set()
        g.esperar(2)
        d.soltar.clear()

        cl = ClienteFalso()
        d = DescargadorFalso()
        g = nuevo(cliente=cl, descargador=d)
        trabajo = g.iniciar(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS)
        g.esperar(2)
        ll_cli = cl.llamadas[0] if cl.llamadas else {}
        ll_desc = d.llamadas[0] if d.llamadas else {}
        comprueba("4a: cliente recibe datos del panel y login una vez",
                  ll_cli.get("url") == PANEL["url"]
                  and ll_cli.get("usuario") == PANEL["usuario"]
                  and ll_cli.get("contrasena") == PANEL["contrasena"]
                  and cl.logins == 1, (ll_cli, cl.logins))
        comprueba("4b: hora de servidor y timeshift con sus argumentos",
                  cl.horas == [INICIO_TEXTO]
                  and cl.urls == [(123, "2026-12-09:22-00", MINUTOS)],
                  (cl.horas, cl.urls))
        comprueba("4c: descargador recibe URL, destino, UA, cancelado, max_s e hilos",
                  ll_desc.get("url") == "http://panel:8080/timeshift/falsa.m3u8"
                  and ll_desc.get("destino") == trabajo["destino"]
                  and ll_desc.get("user_agent") == PANEL["user_agent"]
                  and isinstance(ll_desc.get("cancelado"), threading.Event)
                  and ll_desc.get("max_s") == tiempo_maximo(MINUTOS)
                  and ll_desc.get("hilos") == catchup_descargas.HILOS,
                  ll_desc)

        progreso = {
            "hechos": 2, "total": 8, "bytes": 1000, "segundos": 1.2,
            "hilos": 4, "hilos_bytes": [250, 250, 250, 250],
            "hilos_vel": [10, 20, 30, 40], "velocidad": 100, "eta_s": 5,
        }
        d = DescargadorFalso(progreso=progreso, bloquear=True)
        g = nuevo(descargador=d)
        g.iniciar(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS)
        d.entro.wait(2)
        est = g.estado()["en_curso"]
        ok_prog = (est is not None and est["estado"] == "descargando"
                   and est["progreso"]["hechos"] == 2
                   and est["progreso"]["total"] == 8
                   and est["progreso"]["bytes"] == 1000
                   and est["progreso"]["hilos_bytes"] == [250, 250, 250, 250]
                   and est["progreso"]["hilos_vel"] == [10, 20, 30, 40]
                   and est["progreso"]["velocidad"] == 100
                   and est["progreso"]["eta_s"] == 5)
        if est is not None:
            est["progreso"]["hilos_bytes"].append(999)
            est["progreso"]["hilos_vel"].append(999)
        est2 = g.estado()["en_curso"]
        comprueba("5: progreso reflejado, estado descargando y copias aisladas",
                  ok_prog
                  and est2["progreso"]["hilos_bytes"] == [250, 250, 250, 250]
                  and est2["progreso"]["hilos_vel"] == [10, 20, 30, 40],
                  est2)
        d.soltar.set()
        g.esperar(2)

        CAP.lineas.clear()
        d = DescargadorFalso(resultado={"segmentos": 8, "bytes": 4000,
                                        "segundos": 1.5})
        g = nuevo(descargador=d)
        trabajo = g.iniciar(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS)
        ult = g.esperar(2)
        comprueba("6a: terminada con bytes, segmentos y segundos",
                  ult is not None
                  and ult["estado"] == "terminada"
                  and ult["bytes"] == 4000
                  and ult["segmentos"] == 8
                  and ult["segundos"] == 1.5
                  and ult["error"] is None
                  and isinstance(ult["terminado_ts"], float),
                  ult)
        comprueba("6b: en_curso None y log con descarga terminada",
                  g.estado()["en_curso"] is None
                  and any("descarga terminada" in l for l in CAP.lineas),
                  (g.estado(), CAP.lineas))
        comprueba("6c: el resultado conserva el destino pedido",
                  ult is not None
                  and ult["destino"] == trabajo["destino"]
                  and ult["canal_id"] == CANAL["stream_id"],
                  ult)

        print("\n=== catchup-descargas: cancelación y errores ===")
        d = DescargadorFalso(espera_cancelacion=True)
        g = nuevo(descargador=d)
        trabajo = g.iniciar(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS)
        d.entro.wait(2)
        cancelado = g.cancelar()
        estado_cancelando = g.estado()["en_curso"]
        cancelado_otra = g.cancelar()
        ult = g.esperar(2)
        comprueba("7a: cancelar devuelve True y pasa a cancelando",
                  cancelado is True and cancelado_otra is True
                  and estado_cancelando is not None
                  and estado_cancelando["estado"] == "cancelando",
                  (cancelado, estado_cancelando))
        comprueba("7b: última cancelada sin error y sin ficheros",
                  ult is not None
                  and ult["estado"] == "cancelada"
                  and ult["error"] is None
                  and not Path(trabajo["destino"]).exists()
                  and not Path(trabajo["destino"] + ".part").exists(),
                  ult)

        CAP.lineas.clear()
        d = DescargadorFalso(
            error=DescargaError("falló el segmento 2: HTTP 503"))
        g = nuevo(descargador=d)
        g.iniciar(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS)
        ult = g.esperar(2)
        comprueba("8: error del descargador queda fallida y en el log",
                  ult is not None
                  and ult["estado"] == "fallida"
                  and "falló el segmento 2: HTTP 503" in (ult["error"] or "")
                  and any("descarga fallida" in l for l in CAP.lineas),
                  (ult, CAP.lineas))

        cl = ClienteFalso(error_url=DescargaError(
            "no se pudo conectar con https://x/timeshift/"
            "usuario_secreto/clave_secreta/60/a/1.m3u8"))
        d = DescargadorFalso()
        g = nuevo(cliente=cl, descargador=d)
        g.iniciar(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS)
        ult = g.esperar(2)
        err = (ult or {}).get("error") or ""
        comprueba("9: error con credenciales se sanea",
                  ult is not None
                  and ult["estado"] == "fallida"
                  and "usuario_secreto" not in err
                  and "clave_secreta" not in err
                  and "<usuario>/<clave>" in err
                  and not d.llamadas,
                  (ult, err))

        cl = ClienteFalso(error_login=XtreamError(
            "usuario o contrasena incorrectos"))
        d = DescargadorFalso()
        g = nuevo(cliente=cl, descargador=d)
        g.iniciar(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS)
        ult = g.esperar(2)
        comprueba("10: login fallido queda fallida y no descarga",
                  ult is not None
                  and ult["estado"] == "fallida"
                  and "usuario o contrasena incorrectos" in (ult["error"] or "")
                  and not d.llamadas,
                  (ult, d.llamadas))

        cfg.set("panel", {})
        cl = ClienteFalso()
        d = DescargadorFalso()
        g = nuevo(cliente=cl, descargador=d)
        g.iniciar(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS)
        ult = g.esperar(2)
        comprueba("11: sin panel falla sin tocar cliente ni descargador",
                  ult is not None
                  and ult["estado"] == "fallida"
                  and "falta configurar la cuenta del panel IPTV"
                  in (ult["error"] or "")
                  and not cl.llamadas and not d.llamadas,
                  (ult, cl.llamadas, d.llamadas))
        cfg.set("panel", dict(PANEL))

        print("\n=== catchup-descargas: repetición y validación ===")
        canal_rep = {"stream_id": 456, "name": "Repetido"}
        d = DescargadorFalso()
        g = nuevo(descargador=d)
        primero = g.iniciar(canal_rep, INI, FIN, INICIO_TEXTO, MINUTOS)
        ult = g.esperar(2)
        Path(primero["destino"]).write_bytes(b"ya existe")
        segundo = g.iniciar(canal_rep, INI, FIN, INICIO_TEXTO, MINUTOS)
        g.esperar(2)
        comprueba("12: repetir tras existir el fichero da « (2).ts»",
                  segundo["destino"].endswith(" (2).ts")
                  and Path(segundo["destino"]).parent == Path(grabaciones),
                  (primero["destino"], segundo["destino"]))

        g = nuevo()
        comprueba("13a: DescargaEnCurso es ValueError",
                  issubclass(DescargaEnCurso, ValueError))
        comprueba("13b: canal sin stream_id o no dict lanza ValueError",
                  lanza(lambda: g.iniciar("no", INI, FIN, INICIO_TEXTO, MINUTOS))
                  and lanza(lambda: g.iniciar({}, INI, FIN, INICIO_TEXTO, MINUTOS))
                  and lanza(lambda: g.iniciar({"name": "x"}, INI, FIN,
                                              INICIO_TEXTO, MINUTOS)))
        comprueba("13c: fechas no datetime lanzan ValueError",
                  lanza(lambda: g.iniciar(CANAL, "2026-12-09:21-00", FIN,
                                          INICIO_TEXTO, MINUTOS))
                  and lanza(lambda: g.iniciar(CANAL, INI, "2026-12-09:23-00",
                                              INICIO_TEXTO, MINUTOS))
                  and lanza(lambda: g.iniciar(
                      CANAL, date(2026, 12, 9), FIN, INICIO_TEXTO, MINUTOS)))
        comprueba("13d: tras los inicios inválidos no queda nada en curso",
                  g.estado() == {"en_curso": None, "ultima": None},
                  g.estado())

        archivo = Path(temporal) / "no-es-carpeta"
        archivo.write_bytes(b"x")
        cfg.grabaciones_dir = archivo
        try:
            g = nuevo()
            sube = lanza(lambda: g.iniciar(CANAL, INI, FIN,
                                           INICIO_TEXTO, MINUTOS), OSError)
            en_curso = g.estado()["en_curso"]
            comprueba("14: carpeta de grabaciones imposible sube OSError "
                      "sin activa",
                      sube and en_curso is None, (sube, en_curso))
        finally:
            cfg.grabaciones_dir = Path(grabaciones)

        print("\n=== catchup-descargas: modo navegador (transmitir) ===")
        grabaciones_original = cfg.grabaciones_dir
        no_crear = Path(temporal) / "no-crear-grabaciones"
        cfg.grabaciones_dir = no_crear
        try:
            CAP.lineas.clear()
            salida_nav = SalidaFalsa()
            abiertas = []

            def abrir_nav(nombre, cancelado):
                abiertas.append((nombre, cancelado, salida_nav))
                return salida_nav

            progreso = {
                "hechos": 1, "total": 8, "bytes": 250, "segundos": 0.2,
                "hilos": 4, "hilos_bytes": [250], "hilos_vel": [10],
                "velocidad": 100, "eta_s": 3,
            }
            d = DescargadorFalso(
                resultado={"segmentos": 8, "bytes": 1234, "segundos": 0.5},
                progreso=progreso, inicia_salida=True)
            g = nuevo(descargador=d)
            nombre_esperado = catchup.nombre_fichero(
                CANAL["name"], INI, FIN)
            res = g.transmitir(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS,
                               abrir_nav)
            ll = d.llamadas[0] if d.llamadas else {}
            comprueba("15a: transmitir usa modo navegador, destino None y "
                      "nombre de nombre_fichero",
                      res is not None
                      and res["modo"] == "navegador"
                      and res["destino"] is None
                      and res["nombre"] == nombre_esperado
                      and res["estado"] == "terminada",
                      res)
            comprueba("15b: descarga_hls recibe salida y max_s None",
                      ll.get("salida") is salida_nav
                      and ll.get("max_s") is None
                      and ll.get("destino") is None
                      and callable(ll.get("cancelado"))
                      and ll.get("hilos") == catchup_descargas.HILOS,
                      ll)
            comprueba("15c: abrir_salida recibe nombre y cancelado()",
                      len(abiertas) == 1
                      and abiertas[0][0] == nombre_esperado
                      and callable(abiertas[0][1])
                      and abiertas[0][1]() is False,
                      abiertas)
            comprueba("15d: terminar solo al acabar y entregando activado",
                      salida_nav.terminado is True
                      and res["entregando"] is True
                      and res["bytes"] == 1234
                      and res["segmentos"] == 8,
                      (salida_nav.terminado, res))
            comprueba("15e: ultima en navegador, hueco libre y sin carpeta",
                      g.estado()["en_curso"] is None
                      and (g.estado()["ultima"] or {}).get("modo") == "navegador"
                      and not no_crear.exists(),
                      (g.estado(), no_crear.exists()))
            comprueba("15f: el log distingue el modo navegador",
                      any("descarga terminada [navegador]" in l
                          for l in CAP.lineas), CAP.lineas)

            CAP.lineas.clear()
            d = DescargadorFalso()
            g = nuevo(descargador=d)

            def abrir_falla(nombre, cancelado):
                raise RuntimeError("no se pudo abrir el flujo")

            res = g.transmitir(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS,
                               abrir_falla)
            comprueba("16: fallo de abrir_salida deja fallida y hueco libre",
                      res is not None
                      and res["estado"] == "fallida"
                      and "no se pudo abrir el flujo" in (res["error"] or "")
                      and g.estado()["en_curso"] is None
                      and not d.llamadas
                      and any("descarga fallida [navegador]" in l
                              for l in CAP.lineas),
                      (res, g.estado()["en_curso"], CAP.lineas))

            CAP.lineas.clear()
            salida_com = SalidaFalsa()
            d = DescargadorFalso(error=ConnectionError("cerró el navegador"),
                                 inicia_salida=True)
            g = nuevo(descargador=d)
            res = g.transmitir(
                CANAL, INI, FIN, INICIO_TEXTO, MINUTOS,
                lambda nombre, cancelado: salida_com)
            comprueba("17: ConnectionError con salida iniciada es cancelada",
                      res is not None
                      and res["estado"] == "cancelada"
                      and res["error"] is None
                      and not salida_com.terminado
                      and g.estado()["en_curso"] is None
                      and any("descarga cancelada [navegador]" in l
                              for l in CAP.lineas),
                      (res, CAP.lineas))

            CAP.lineas.clear()
            salida_fall = SalidaFalsa()
            d = DescargadorFalso(
                error=DescargaError("falló el segmento 2: HTTP 503"))
            g = nuevo(descargador=d)
            res = g.transmitir(
                CANAL, INI, FIN, INICIO_TEXTO, MINUTOS,
                lambda nombre, cancelado: salida_fall)
            comprueba("18: error normal es fallida y no llama a terminar",
                      res is not None
                      and res["estado"] == "fallida"
                      and "HTTP 503" in (res["error"] or "")
                      and not salida_fall.terminado
                      and g.estado()["en_curso"] is None,
                      (res, salida_fall.terminado))
        finally:
            cfg.grabaciones_dir = grabaciones_original

        d = DescargadorFalso(bloquear=True)
        g = nuevo(descargador=d)
        g.iniciar(CANAL, INI, FIN, INICIO_TEXTO, MINUTOS)
        d.entro.wait(2)
        salida_blq = SalidaFalsa()
        rechazado = lanza(
            lambda: g.transmitir(
                CANAL, INI, FIN, INICIO_TEXTO, MINUTOS,
                lambda nombre, cancelado: salida_blq),
            DescargaEnCurso)
        d.soltar.set()
        g.esperar(2)
        comprueba("19: el hueco es unico para los dos modos (409/DescargaEnCurso)",
                  rechazado and not salida_blq.trozos,
                  rechazado)

        if mal:
            print("\n   MAL: %d comprobaciones -> %s"
                  % (len(mal), ", ".join(mal)))
            return False
        print("\n   BIEN: catchup-descargas")
        return True
    finally:
        shutil.rmtree(temporal, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if corre() else 1)
