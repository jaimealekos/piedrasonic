"""Reordenar los grupos de favoritos arrastrándolos con el ratón.

    python pruebas\\favoritos_arrastre.py

Con tres grupos (A, B, C) y la vista Favoritos abierta, se simulan los
eventos del ratón sobre el árbol y se mira el config.json que queda en disco:

- arrastrar A sobre C deja B, C, A;
- un clic sin mover no cambia nada;
- soltar sobre «Sin grupo» o debajo del final lleva al último puesto;
- subir un grupo con los botones (move_selected) sigue funcionando.

Levanta un panel Xtream falso: ni servidor de verdad ni ffmpeg. La ventana va
fuera de pantalla.
"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

CATS = ["Deportes", "Cine", "Noticias", "Infantil"]
PEDIDOS = []


class PanelFalso(BaseHTTPRequestHandler):
    """Lo justo del protocolo Xtream para que la ventana se llene."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        PEDIDOS.append(self.path)
        if "get_live_categories" in self.path:
            c = json.dumps([{"category_id": str(i), "category_name": n,
                             "stream_count": 2}
                            for i, n in enumerate(CATS, 1)]).encode()
        elif "get_live_streams" in self.path:
            cid = self.path.split("category_id=")[-1].split("&")[0] or "1"
            c = json.dumps([{"stream_id": int(cid) * 10 + k, "category_id": cid,
                             "name": "%s %d" % (CATS[int(cid) - 1], k)}
                            for k in (1, 2)]).encode()
        elif "player_api.php" in self.path and "action=" not in self.path:
            c = json.dumps({"user_info": {"auth": "1"}}).encode()
        else:
            c = b"{}"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(c)))
        self.end_headers()
        self.wfile.write(c)


MAL = []


def comprueba(que, cond):
    print("   %-52s %s" % (que, "bien" if cond else "MAL"))
    if not cond:
        MAL.append(que)


def abre(app, settings, cfg_extra=None):
    """Una ventana nueva, con su configuración recién hecha."""
    cfg = {"server": URL, "username": "u", "password": "p"}
    cfg.update(cfg_extra or {})
    settings.save_config(cfg)
    a = app.LiveApp()
    a.geometry("1280x760+-4000+-4000")
    return a


def corre(a, seg):
    fin = time.time() + seg
    while time.time() < fin:
        a.update()
        time.sleep(0.05)


def cierra(a, seg=3.0):
    """Cierra la ventana y espera a que no lleguen más peticiones."""
    a.destroy()
    quieto, ultimo = time.time(), len(PEDIDOS)
    while time.time() - quieto < seg:
        if len(PEDIDOS) != ultimo:
            ultimo, quieto = len(PEDIDOS), time.time()
        time.sleep(0.1)


def raton(a, evento, x, y):
    a.tree.event_generate(evento, x=x, y=y)
    a.update()


def hay_resalte(a):
    """Si algún grupo lleva el tag del destino del arrastre."""
    return any("drop" in a.tree.item(i, "tags") for i in a.tree.get_children())


def arrastra(a, origen, destino_y=None, destino_iid=None):
    """Pulsa sobre la fila origen y la lleva hasta un sitio, sin soltar."""
    x = 60
    bb = a.tree.bbox(origen)
    y0 = bb[1] + bb[3] // 2
    if destino_iid:
        bd = a.tree.bbox(destino_iid)
        destino_y = bd[1] + bd[3] // 2
    raton(a, "<ButtonPress-1>", x, y0)
    pasos = 6
    for i in range(1, pasos + 1):
        raton(a, "<B1-Motion>", x, y0 + (destino_y - y0) * i // pasos)
    return x, destino_y


def main():
    import settings
    tmp = tempfile.mkdtemp(prefix="piedrasonic-pruebas-")
    settings.CONFIG_PATH = os.path.join(tmp, "config.json")
    import iptv_player as app
    app.CACHE_PATH = os.path.join(tmp, "cache.json")
    app.APP_DIR = tmp

    def orden_disco():
        cfg = json.load(open(settings.CONFIG_PATH, encoding="utf-8"))
        return [g["name"] for g in cfg["favorite_groups"]]

    extra = {
        "favorites": ["11", "12", "21", "22", "31", "41"],
        "favorite_groups": [
            {"name": "A", "channels": ["11", "12"]},
            {"name": "B", "channels": ["21", "22"]},
            {"name": "C", "channels": ["31"]},
        ],
    }

    def nueva():
        a = abre(app, settings, extra)
        corre(a, 7)
        a.select_key("fav")
        corre(a, 0.5)
        return a

    print("\n=== arrastrar un grupo")
    a = nueva()
    comprueba("la vista trae los tres grupos y «Sin grupo»",
              all(a.tree.exists(i) for i in ("grp:0", "grp:1", "grp:2", "grp:_ung")))
    x, y = arrastra(a, "grp:0", destino_iid="grp:2")
    comprueba("durante el arrastre sale el cursor de arrastre",
              str(a.tree.cget("cursor")) == app.DRAG_CURSOR)
    comprueba("y el grupo destino queda resaltado",
              "drop" in a.tree.item("grp:2", "tags"))
    raton(a, "<ButtonRelease-1>", x, y)
    corre(a, 0.3)
    comprueba("A sobre C deja B, C, A en disco", orden_disco() == ["B", "C", "A"])
    comprueba("y en memoria", [g["name"] for g in a.fav_groups] == ["B", "C", "A"])
    comprueba("el grupo movido queda seleccionado",
              a.tree.selection() == ("grp:2",))
    comprueba("el resalte y el cursor se quitan al soltar",
              "drop" not in a.tree.item("grp:2", "tags")
              and str(a.tree.cget("cursor")) == "")
    cierra(a)

    print("\n=== un clic sin mover")
    a = nueva()
    bb = a.tree.bbox("grp:0")
    y = bb[1] + bb[3] // 2
    raton(a, "<ButtonPress-1>", 60, y)
    raton(a, "<B1-Motion>", 60, y + app.DRAG_THRESHOLD_PX - 1)
    comprueba("bajo el umbral no hay cursor de arrastre",
              str(a.tree.cget("cursor")) == "")
    comprueba("ni resalte en ningún grupo", not hay_resalte(a))
    raton(a, "<ButtonRelease-1>", 60, y + app.DRAG_THRESHOLD_PX - 1)
    corre(a, 0.3)
    comprueba("el orden no cambia", [g["name"] for g in a.fav_groups] == ["A", "B", "C"])
    comprueba("y el cursor sigue normal", str(a.tree.cget("cursor")) == "")
    cierra(a)

    print("\n=== moverse el umbral o menos, hasta otro grupo")
    a = nueva()
    for g in ("grp:0", "grp:1", "grp:2", "grp:_ung"):
        a.tree.item(g, open=False)
    corre(a, 0.3)
    bb = a.tree.bbox("grp:0")
    y = bb[1] + bb[3] - 1
    raton(a, "<ButtonPress-1>", 60, y)
    raton(a, "<B1-Motion>", 60, y + app.DRAG_THRESHOLD_PX)
    comprueba("el puntero ha llegado a la fila de B",
              a.tree.identify_row(y + app.DRAG_THRESHOLD_PX) == "grp:1")
    raton(a, "<ButtonRelease-1>", 60, y + app.DRAG_THRESHOLD_PX)
    corre(a, 0.3)
    comprueba("no hay arrastre: el orden en disco no cambia",
              orden_disco() == ["A", "B", "C"])
    cierra(a)

    print("\n=== soltar sobre un canal de otro grupo")
    a = nueva()
    x, y = arrastra(a, "grp:0", destino_iid="31")
    raton(a, "<ButtonRelease-1>", x, y)
    corre(a, 0.3)
    comprueba("A sobre un canal de C deja B, C, A en disco",
              orden_disco() == ["B", "C", "A"])
    cierra(a)

    print("\n=== ir y volver al mismo sitio")
    a = nueva()
    antes = os.path.getmtime(settings.CONFIG_PATH)
    time.sleep(0.05)
    x, y = arrastra(a, "grp:0", destino_iid="grp:2")
    bb = a.tree.bbox("grp:0")
    y = bb[1] + bb[3] // 2
    raton(a, "<B1-Motion>", x, y)
    raton(a, "<ButtonRelease-1>", x, y)
    corre(a, 0.3)
    comprueba("el orden no cambia", orden_disco() == ["A", "B", "C"])
    comprueba("y no se guarda nada",
              os.path.getmtime(settings.CONFIG_PATH) == antes)
    comprueba("sin resalte al soltar", not hay_resalte(a))
    cierra(a)

    print("\n=== soltar sobre «Sin grupo» o debajo del final")
    a = nueva()
    x, y = arrastra(a, "grp:0", destino_iid="grp:_ung")
    raton(a, "<ButtonRelease-1>", x, y)
    corre(a, 0.3)
    comprueba("sobre «Sin grupo» va al último puesto",
              orden_disco() == ["B", "C", "A"])
    cierra(a)

    a = nueva()
    x, y = arrastra(a, "grp:0", destino_y=a.tree.winfo_height() - 2)
    raton(a, "<ButtonRelease-1>", x, y)
    corre(a, 0.3)
    comprueba("debajo del final va al último puesto",
              orden_disco() == ["B", "C", "A"])
    cierra(a)

    a = nueva()
    x, y = arrastra(a, "grp:0", destino_iid="grp:2")
    raton(a, "<ButtonRelease-1>", x, y)
    corre(a, 0.3)
    x, y = arrastra(a, "grp:2", destino_y=-5)
    raton(a, "<ButtonRelease-1>", x, y)
    corre(a, 0.3)
    comprueba("arriba del todo sin fila va al primer puesto",
              orden_disco() == ["A", "B", "C"])
    cierra(a)

    print("\n=== subir y bajar con los botones")
    a = nueva()
    a.tree.selection_set("grp:1")
    a.move_selected(-1)
    corre(a, 0.3)
    comprueba("subir B deja B, A, C en disco", orden_disco() == ["B", "A", "C"])
    comprueba("y B sigue seleccionado", a.tree.selection() == ("grp:0",))
    cierra(a)

    shutil.rmtree(tmp, ignore_errors=True)
    print("\n--- %s" % ("BIEN" if not MAL else "MAL: " + "; ".join(MAL)))
    return 0 if not MAL else 1


if __name__ == "__main__":
    srv = ThreadingHTTPServer(("127.0.0.1", 0), PanelFalso)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    URL = "http://127.0.0.1:%d" % srv.server_address[1]
    sys.exit(main())
