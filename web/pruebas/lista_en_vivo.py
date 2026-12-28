"""La lista del panel, mientras llega: que se vea el progreso y no haya que
recargar a mano.

La lista viene a goteo y tarda más de medio minuto. Antes,
al pulsar «Actualizar lista», todo lo que se decía era «recarga esta página en
un rato»: el usuario tenía que ir probando a ver si ya. Aquí se comprueba que
hay progreso de verdad —canales y grupos subiendo— y que el camino funciona con
y sin JavaScript.

No hace falta ni panel ni red: el catálogo recibe un cliente de mentira que
suelta la lista despacio, igual que el de verdad.

    python pruebas/lista_en_vivo.py
"""
import http.cookiejar
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from pruebas.banco_web import catalogo_falso, montar, USUARIO, CLAVE  # noqa
from psr import catalogo as mod_catalogo  # noqa
from psr.web.servidor import Servidor  # noqa

# Un fallo de verdad reintenta tres veces esperando un minuto entre una y otra:
# dos minutos de prueba para ver un mensaje de error. Aquí se acorta, que lo
# que se mide es que el motivo llegue a la página, no la paciencia del
# reintento.
mod_catalogo._ESPERA_REINTENTO = 0.2


fallos = []


def comprueba(que, bien, detalle=""):
    print("   %-58s %s" % (que, "bien" if bien else "MAL"), flush=True)
    if not bien:
        fallos.append((que, detalle))


class ClienteGoteo:
    """Un panel de mentira que suelta la lista despacio, como el de verdad."""

    def __init__(self, canales, por_lote=2, pausa=0.35, revienta=False):
        self.canales = canales
        self.por_lote = por_lote
        self.pausa = pausa
        self.revienta = revienta

    def login(self):
        if self.revienta:
            raise RuntimeError("el panel dice que no")
        return {"user_info": {"auth": 1}}

    def live_categories(self):
        vistos, cats = set(), []
        for c in self.canales:
            g = c["category_name"]
            if g not in vistos:
                vistos.add(g)
                cats.append({"category_id": c["category_id"], "category_name": g})
        return cats

    def live_streams_goteo(self, on_lote=None, corta=None):
        salida = []
        for i in range(0, len(self.canales), self.por_lote):
            if corta and corta():
                break
            lote = [dict(c) for c in self.canales[i:i + self.por_lote]]
            salida.extend(lote)
            if on_lote:
                on_lote(lote)
            time.sleep(self.pausa)
        return salida


class Navegador:
    """Un cliente con galletas, como el navegador."""

    def __init__(self, base):
        self.base = base
        self.op = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def pide(self, ruta, datos=None, json_por_favor=False):
        cuerpo = urllib.parse.urlencode(datos).encode() if datos is not None else None
        req = urllib.request.Request(self.base + ruta, data=cuerpo)
        if json_por_favor:
            req.add_header("Accept", "application/json")
        try:
            r = self.op.open(req, timeout=20)
            return r.status, r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace")

    def estado(self):
        _, cuerpo = self.pide("/estado", json_por_favor=True)
        return json.loads(cuerpo)


def corre():
    print("\n=== la lista, mientras llega ===", flush=True)
    base_dir = os.path.join(AQUI, "grabado", "lista_en_vivo")
    os.makedirs(base_dir, exist_ok=True)

    cfg, deps, plan = montar(base_dir, sembrar=True)
    catalogo = deps["catalogo"]
    canales = catalogo_falso()

    servidor = Servidor("127.0.0.1", 0, deps)
    threading.Thread(target=servidor.arrancar, daemon=True).start()
    time.sleep(0.6)
    puerto = servidor._httpd.server_address[1]
    nav = Navegador("http://127.0.0.1:%d" % puerto)
    nav.pide("/entrar", {"usuario": USUARIO, "clave": CLAVE})

    # ---- en reposo -------------------------------------------------------
    e = nav.estado()
    comprueba("/estado trae el bloque `catalogo`", isinstance(e.get("catalogo"), dict),
              json.dumps(e.get("catalogo")))
    cat = e.get("catalogo") or {}
    comprueba("en reposo, `en_marcha` es falso", cat.get("en_marcha") is False, str(cat))
    comprueba("y trae las claves que la página necesita",
              all(k in cat for k in ("canales", "grupos", "referencia",
                                     "empezado_ts", "terminado_ts", "error")),
              str(sorted(cat)))

    _, parcial = nav.pide("/?parcial=trayendo")
    comprueba("en reposo, `?parcial=trayendo` no devuelve nada", not parcial.strip(),
              parcial[:80])
    _, pagina = nav.pide("/")
    comprueba("y la página de canales no lleva el panel",
              "data-trayendo" not in pagina)

    # ---- mientras llega --------------------------------------------------
    catalogo.refrescar(cliente=ClienteGoteo(canales), forzar=True)
    time.sleep(0.5)

    cat = nav.estado().get("catalogo") or {}
    comprueba("al refrescar, `en_marcha` se pone a cierto", cat.get("en_marcha") is True,
              str(cat))
    primeros = cat.get("canales", 0)

    _, parcial = nav.pide("/?parcial=trayendo")
    comprueba("`?parcial=trayendo` devuelve el panel", "data-trayendo" in parcial,
              parcial[:120])
    comprueba("con el recuento dentro", "data-trayendo-canales" in parcial)
    comprueba("y con la barra a un porcentaje, que hay lista anterior",
              "--p:" in parcial, parcial[:200])

    _, pagina = nav.pide("/")
    comprueba("la página de canales lleva el panel", "data-trayendo" in pagina)
    comprueba("y el meta refresh dentro de <noscript>, para quien no tenga JS",
              "<noscript><meta http-equiv=\"refresh\"" in pagina,
              pagina[:400])

    # El recuento tiene que SUBIR: es lo que hace que valga la pena mirarlo.
    time.sleep(1.2)
    cat2 = nav.estado().get("catalogo") or {}
    comprueba("el recuento de canales sube solo (%d -> %d)"
              % (primeros, cat2.get("canales", 0)),
              cat2.get("canales", 0) > primeros, str(cat2))

    # ---- al terminar -----------------------------------------------------
    limite = time.time() + 30
    while time.time() < limite:
        cat3 = nav.estado().get("catalogo") or {}
        if not cat3.get("en_marcha"):
            break
        time.sleep(0.3)
    comprueba("al acabar, `en_marcha` vuelve a falso", not cat3.get("en_marcha"),
              str(cat3))
    comprueba("y queda `terminado_ts`, que es como la página se entera",
              bool(cat3.get("terminado_ts")), str(cat3))
    comprueba("con todos los canales dentro (%d)" % cat3.get("canales", 0),
              cat3.get("canales") == len(canales),
              "%s de %s" % (cat3.get("canales"), len(canales)))

    _, parcial = nav.pide("/?parcial=trayendo")
    comprueba("y `?parcial=trayendo` vuelve a no devolver nada",
              not parcial.strip(), parcial[:80])

    # ---- cuando la lista NO llega ---------------------------------------
    # Antes que nada hay que dejar el catálogo en reposo: mientras hay un
    # refresco en marcha, `refrescar()` no hace nada —y esa es justo la razón
    # por la que un `refrescar` puesto detrás de otro se perdía sin ruido—.
    espera_reposo(nav)
    catalogo.refrescar(cliente=ClienteGoteo(canales, revienta=True), forzar=True)
    cat4 = espera_reposo(nav, plazo=40)
    comprueba("si la lista no llega, queda dicho el motivo",
              bool(cat4.get("error")), str(cat4))

    _, parcial = nav.pide("/?parcial=trayendo")
    comprueba("y el panel no se queda girando para siempre",
              not parcial.strip(), parcial[:80])

    # ---- el botón, pedido en JSON ---------------------------------------
    codigo, cuerpo = nav.pide("/canales/refrescar", {"csrf": _csrf(nav)},
                              json_por_favor=True)
    datos = json.loads(cuerpo) if cuerpo.strip().startswith("{") else {}
    comprueba("el botón «Actualizar lista» contesta JSON si se le pide",
              codigo == 200 and isinstance(datos.get("catalogo"), dict),
              "%s %s" % (codigo, cuerpo[:120]))
    espera_reposo(nav, plazo=40)

    servidor.parar()
    print()
    if fallos:
        print("   MAL: %d" % len(fallos))
        for que, detalle in fallos:
            print("     - %s" % que)
            if detalle:
                print("       %s" % detalle[:200].replace("\n", " "))
        return False
    print("   BIEN: la lista se ve llegar")
    return True


def espera_reposo(nav, plazo=40):
    """Espera a que no haya refresco en marcha y devuelve el último estado."""
    limite = time.time() + plazo
    cat = nav.estado().get("catalogo") or {}
    while time.time() < limite and cat.get("en_marcha"):
        time.sleep(0.3)
        cat = nav.estado().get("catalogo") or {}
    return cat


def _csrf(nav):
    _, pagina = nav.pide("/")
    m = re.search(r'<meta name="csrf" content="([^"]+)"', pagina)
    return m.group(1) if m else ""


if __name__ == "__main__":
    sys.exit(0 if corre() else 1)
