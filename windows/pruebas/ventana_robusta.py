"""La ventana y la carga de la lista aguantan los fallos de la revisión.

    python pruebas\\ventana_robusta.py

Un caso por punto comprobable, con un panel Xtream falso en 127.0.0.1, la
ventana fuera de pantalla y una carpeta de datos temporal: nunca se toca el
config.json real. Sin red exterior ni ffmpeg.
"""
import json
import os
import queue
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
MODO = {"cats": "ok", "streams": "ok"}
MAL = []


class PanelFalso(BaseHTTPRequestHandler):
    """Lo justo del protocolo Xtream, con modos para provocar fallos."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _responde(self, codigo, cuerpo):
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        PEDIDOS.append(self.path)
        if "get_live_categories" in self.path:
            if MODO["cats"] == "vacio":
                cuerpo = b"[]"
            elif MODO["cats"] == "malo":
                cuerpo = json.dumps({"error": "no es una lista"}).encode()
            else:
                cuerpo = json.dumps(
                    [{"category_id": str(i), "category_name": n,
                      "stream_count": 2}
                     for i, n in enumerate(CATS, 1)]).encode()
            self._responde(200, cuerpo)
        elif "get_live_streams" in self.path:
            if MODO["streams"] == "falla":
                self._responde(500, b"")
                return
            cid = self.path.split("category_id=")[-1].split("&")[0] or "1"
            try:
                i = int(cid) - 1
            except ValueError:
                i = 0
            cuerpo = json.dumps(
                [{"stream_id": int(cid) * 10 + k, "category_id": cid,
                  "name": "%s %d" % (CATS[i % len(CATS)], k)}
                 for k in (1, 2)]).encode()
            self._responde(200, cuerpo)
        elif "player_api.php" in self.path and "action=" not in self.path:
            self._responde(200, json.dumps(
                {"user_info": {"auth": "1"}}).encode())
        else:
            self._responde(200, b"{}")


def comprueba(que, cond):
    print("   %-56s %s" % (que, "bien" if cond else "MAL"))
    if not cond:
        MAL.append(que)


def usa_dir(app, d):
    os.makedirs(d, exist_ok=True)
    app.APP_DIR = d
    app.CACHE_PATH = os.path.join(d, "cache.json")


def espera(a, cond, seg):
    fin = time.time() + seg
    while time.time() < fin:
        if cond():
            return True
        a.update()
        time.sleep(0.05)
    return cond()


def corre(a, seg):
    fin = time.time() + seg
    while time.time() < fin:
        a.update()
        time.sleep(0.05)


def cfg_disco(settings):
    with open(settings.CONFIG_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def nombres_m3u(ruta):
    nombres = []
    with open(ruta, encoding="utf-8") as fh:
        for linea in fh:
            if linea.startswith("#EXTINF:"):
                nombres.append(linea.rstrip("\n").split(",", 1)[-1])
    return nombres


def textos_widgets(w, tk):
    fuera = []
    try:
        t = w.cget("text")
        if isinstance(t, str):
            fuera.append(t)
    except (tk.TclError, ValueError):
        pass
    for h in w.winfo_children():
        fuera.extend(textos_widgets(h, tk))
    return fuera


def caso_descarga(app):
    print("\n=== 1. la descarga avisa del fallo y de hilos colgados")

    class ClienteRoto:
        timeout = 25

        def login(self):
            return {"user_info": {"auth": 1}}

        def live_categories(self):
            return {"error": "no es una lista"}

    d = app._Descarga(ClienteRoto()).arranca()
    eventos = []
    fin = time.time() + 3
    while time.time() < fin:
        try:
            ev = d.cola.get(timeout=0.2)
        except queue.Empty:
            continue
        eventos.append(ev)
        if ev[0] == "fin":
            break
    fin_ev = [e[1] for e in eventos if e[0] == "fin"]
    comprueba("categorías que no son lista → fin ok=False y claro",
              bool(fin_ev) and fin_ev[0]["ok"] is False
              and "categoría" in fin_ev[0]["error"])

    class ClienteGrita:
        timeout = 25

        def login(self):
            raise ValueError("credenciales raras")

        def live_categories(self):
            return []

    d = app._Descarga(ClienteGrita()).arranca()
    eventos = []
    fin = time.time() + 3
    while time.time() < fin:
        try:
            ev = d.cola.get(timeout=0.2)
        except queue.Empty:
            continue
        eventos.append(ev)
        if ev[0] == "fin":
            break
    fin_ev = [e[1] for e in eventos if e[0] == "fin"]
    comprueba("excepción en el hilo → fin ok=False con mensaje",
              bool(fin_ev) and fin_ev[0]["ok"] is False
              and "credenciales raras" in fin_ev[0]["error"])

    class ClienteLento:
        def __init__(self):
            self._lecturas = 0

        @property
        def timeout(self):
            self._lecturas += 1
            return 25 if self._lecturas <= 2 else -60

        def login(self):
            return {"user_info": {"auth": 1}}

        def live_categories(self):
            return [{"category_id": "1", "category_name": "Uno",
                     "stream_count": 1}]

        def live_streams_goteo(self, category_id=None, on_lote=None,
                               corta=None):
            time.sleep(0.5)
            return []

    d = app._Descarga(ClienteLento()).arranca()
    eventos = []
    fin = time.time() + 3
    while time.time() < fin:
        try:
            ev = d.cola.get(timeout=0.2)
        except queue.Empty:
            continue
        eventos.append(ev)
        if ev[0] == "fin":
            break
    d.cancela()
    fallas = [e for e in eventos if e[0] == "falla"]
    fin_ev = [e[1] for e in eventos if e[0] == "fin"]
    comprueba("un hilo vivo tras el join cuenta como categoría fallida",
              any(e[1] == "1" for e in fallas)
              and bool(fin_ev) and fin_ev[0]["ok"] is True)

    class ClienteSinFiltro:
        """Panel que ignora category_id y contesta siempre la lista entera."""
        timeout = 25

        def login(self):
            return {"user_info": {"auth": 1}}

        def live_categories(self):
            return [{"category_id": str(i), "category_name": "C%d" % i}
                    for i in range(1, 11)]

        def live_streams_goteo(self, category_id=None, on_lote=None,
                               corta=None):
            todo = [{"stream_id": i, "category_id": str(i)}
                    for i in range(1, 11)]
            on_lote(todo)
            return todo

    d = app._Descarga(ClienteSinFiltro()).arranca()
    listas, fallas = set(), []
    while True:
        ev = d.cola.get(timeout=5)
        if ev[0] == "lista":
            listas.add(ev[1])
        elif ev[0] == "falla":
            fallas.append(ev)
        elif ev[0] == "fin":
            break
    comprueba("panel que no filtra: todas las categorías acaban completas",
              listas == {str(i) for i in range(1, 11)} and not fallas)


def caso_cuenta(app, a, settings):
    print("\n=== 4. cuenta nueva: olvida canal y listas de antes")
    original_prec = a._precarga_info_servidor
    original_load = a.load
    a._precarga_info_servidor = lambda: None
    a.load = lambda: None
    for n in range(app.LISTAS_GUARDADAS):
        if os.path.exists(app._ruta_lista(n)):
            os.remove(app._ruta_lista(n))
    for n in range(1, app.LISTAS_GUARDADAS):
        with open(app._ruta_lista(n), "w", encoding="utf-8") as fh:
            fh.write("{}")
    with open(app.CACHE_PATH, "w", encoding="utf-8") as fh:
        fh.write("{}")
    a.current_stream = {"stream_id": 11}
    paradas = []
    stop_original = a.player.stop
    a.player.stop = lambda: paradas.append(1)
    a._cuenta_nueva(URL, "u", "p")
    a.player.stop = stop_original
    comprueba("se para lo que sonaba de la cuenta anterior", paradas == [1])
    comprueba("mismo canal se puede volver a pulsar",
              a.current_stream is None)
    comprueba("misma cuenta: se conservan cache.1..9",
              os.path.exists(app._ruta_lista(1))
              and os.path.exists(app._ruta_lista(9))
              and not os.path.exists(app.CACHE_PATH))

    for n in range(1, app.LISTAS_GUARDADAS):
        with open(app._ruta_lista(n), "w", encoding="utf-8") as fh:
            fh.write("{}")
    with open(app.CACHE_PATH, "w", encoding="utf-8") as fh:
        fh.write("{}")
    a.current_stream = {"stream_id": 22}
    a._cuenta_nueva(URL, "otro", "p")
    quedan = [n for n in range(app.LISTAS_GUARDADAS)
              if os.path.exists(app._ruta_lista(n))]
    comprueba("usuario nuevo: fuera cache.1..9 y la última",
              a.current_stream is None and not quedan)

    with open(app._ruta_lista(1), "w", encoding="utf-8") as fh:
        fh.write("{}")
    avisos = []
    aviso_original = app.messagebox.showwarning
    app.messagebox.showwarning = lambda *x, **k: avisos.append(x)
    os.mkdir(app._ruta_lista(2))       # un directorio: os.remove no puede
    a._cuenta_nueva("http://127.0.0.1:9", "otro", "p")
    app.messagebox.showwarning = aviso_original
    os.rmdir(app._ruta_lista(2))
    comprueba("si una lista vieja no se puede borrar, se avisa",
              len(avisos) == 1
              and os.path.basename(app._ruta_lista(2)) in avisos[0][1])
    comprueba("servidor nuevo: también fuera cache.1..9",
              not os.path.exists(app._ruta_lista(1))
              and cfg_disco(settings).get("server") == "http://127.0.0.1:9")
    a._cuenta_nueva(URL, "u", "p")
    a._precarga_info_servidor = original_prec
    a.load = original_load


def caso_final_y_cache(app, a, settings, tmp, tk):
    print("\n=== 2. carga sin canales con fallidas y sin categorías")
    for n in range(app.LISTAS_GUARDADAS):
        if os.path.exists(app._ruta_lista(n)):
            os.remove(app._ruta_lista(n))
    with open(app.CACHE_PATH, "w", encoding="utf-8") as fh:
        json.dump({"fetched_at": time.time(),
                   "categories": [{"category_id": "1",
                                   "category_name": "Uno",
                                   "stream_count": 1}],
                   "streams": [{"stream_id": 11, "category_id": "1",
                                "name": "Guardado"}]}, fh)
    MODO.update(cats="vacio", streams="falla")
    a._formato_ok = True
    a.load()
    ok = espera(a, lambda: not a._loading and bool(a.fallidas), 10)
    corre(a, 0.2)
    comprueba("la descarga termina y cuenta la categoría fallida", ok)
    cartel = getattr(a, "_cartel_w", None)
    textos = textos_widgets(cartel, tk) if cartel is not None else []
    comprueba("no queda el cartel «Pidiendo los canales…»",
              cartel is not None
              and not any("Pidiendo los canales" in t for t in textos))
    comprueba("ofrece reintentar y usar la lista guardada",
              any("Reintentar" in t for t in textos)
              and any("Usar la lista guardada" in t for t in textos))
    comprueba("el estado deja de decir «Conectando con el servidor…»",
              "Conectando" not in a.sync_lbl.cget("text")
              and "Sin lista de canales" in a.sync_lbl.cget("text"))

    print("\n=== 3. no se guarda ni rota con fallidas o hilos vivos")
    with open(app.CACHE_PATH, "w", encoding="utf-8") as fh:
        json.dump({"fetched_at": 1, "categories": [], "streams": []}, fh)
    a.fallidas = []
    a._descarga = None
    a._estado_cat = {"1": "lista"}
    a.categories = [{"category_id": "1", "category_name": "Uno",
                     "stream_count": 999}]
    a.all_streams = [{"stream_id": 11, "category_id": "1",
                      "name": "Primero"}]
    a.by_id = {"11": a.all_streams[0]}
    a._guarda_cache()
    guardado = json.load(open(app.CACHE_PATH, encoding="utf-8-sig"))
    comprueba("una diferencia con stream_count no impide guardar",
              len(guardado.get("streams") or []) == 1)
    if os.path.exists(app._ruta_lista(1)):
        os.remove(app._ruta_lista(1))
    antes = open(app.CACHE_PATH, encoding="utf-8").read()

    a.fallidas = [("1", "no cargó")]
    a.all_streams = [{"stream_id": 12, "category_id": "1",
                      "name": "Segundo"}]
    a.by_id = {"12": a.all_streams[0]}
    a._guarda_cache()
    comprueba("con categorías fallidas no guarda ni rota",
              open(app.CACHE_PATH, encoding="utf-8").read() == antes
              and not os.path.exists(app._ruta_lista(1)))

    a.fallidas = []
    hilo = threading.Thread(target=lambda: time.sleep(0.4), daemon=True)
    hilo.start()
    desc = app._Descarga(object())
    desc._hilos_cat = [hilo]
    a._descarga = desc
    a._guarda_cache()
    comprueba("con un hilo sin acabar no guarda ni rota",
              open(app.CACHE_PATH, encoding="utf-8").read() == antes
              and not os.path.exists(app._ruta_lista(1)))
    hilo.join(2)
    a._descarga = None
    MODO.update(cats="ok", streams="ok")


def caso_export_epg(app, a, settings, tmp, tk):
    print("\n=== 5 y 6. exportar lo visible y EPG del canal actual")
    a._formato_ok = True
    a.fallidas = []
    a.load()
    ok = espera(a, lambda: not a._loading and len(a.by_id) == 8, 10)
    comprueba("la lista normal carga (8 canales)", ok)
    corre(a, 0.2)

    servidas = []
    originales = (app.messagebox.askyesno, app.messagebox.showerror,
                  app.filedialog.asksaveasfilename)
    try:
        app.messagebox.askyesno = lambda *x, **k: True
        app.messagebox.showerror = lambda *x, **k: servidas.append(x)
        ruta = os.path.join(tmp, "vista.m3u")
        app.filedialog.asksaveasfilename = lambda *x, **k: ruta
        a.search_var.set("Noticias")
        a.update()
        a.export_m3u()
        nombres = nombres_m3u(ruta)
        comprueba("solo la lista actual: filas del árbol y en su orden",
                  nombres == ["Noticias 1", "Noticias 2"])

        a.search_var.set("")
        a.favorites = {"11", "21", "22", "31"}
        a.fav_groups = [{"name": "Grupo A", "channels": ["22", "11"]}]
        a.select_key("fav")
        a.update()
        ruta_fav = os.path.join(tmp, "favoritos.m3u")
        app.filedialog.asksaveasfilename = lambda *x, **k: ruta_fav
        a.export_m3u()
        nombres = nombres_m3u(ruta_fav)
        comprueba("en Favoritos exporta los canales, sin grupos ni repetir",
                  nombres == ["Cine 2", "Deportes 1", "Cine 1", "Noticias 1"]
                  and len(nombres) == len(set(nombres)))

        servidas.clear()
        app.filedialog.asksaveasfilename = lambda *x, **k: os.path.join(
            tmp, "no-existe", "x.m3u")
        a.export_m3u()
        comprueba("si falla al escribir se avisa al usuario",
                  bool(servidas))
    finally:
        (app.messagebox.askyesno, app.messagebox.showerror,
         app.filedialog.asksaveasfilename) = originales

    s1 = sorted(a.by_id.values(), key=lambda s: str(s["stream_id"]))[0]
    s2 = sorted(a.by_id.values(), key=lambda s: str(s["stream_id"]))[-1]
    a.client.short_epg = lambda sid, limit=2: [
        {"title": "Ahora %s" % sid}]
    llamadas = []
    a.player.set_epg = lambda txt: llamadas.append(txt)
    a.current_stream = s1
    a._load_epg(s2)
    comprueba("la EPG de un canal que ya no es el actual no se deja",
              a._epg_pendiente is None)
    a._load_epg(s1)
    pend = a._epg_pendiente
    comprueba("el hilo deja (stream_id, texto)",
              isinstance(pend, tuple)
              and pend[0] == str(s1["stream_id"])
              and "Ahora" in pend[1] and not llamadas)
    a.current_stream = s2
    a._vigila()
    comprueba("un resultado del canal anterior no se aplica",
              a._epg_pendiente is None and not llamadas)
    a._load_epg(s2)
    a._vigila()
    comprueba("el del canal actual sí se aplica",
              llamadas == ["AHORA · Ahora %s" % s2["stream_id"]])

    print("\n=== 9. cerrar en modo edición guarda las categorías ocultas")
    a.toggle_category_edit()
    a._marca_visible("2")
    comprueba("todavía no se ha guardado al marcar",
              cfg_disco(settings).get("hidden_categories") is None)
    a._on_close()
    comprueba("al cerrar se guardan las ocultas marcadas",
              cfg_disco(settings).get("hidden_categories") == ["2"])


def caso_arranque(app, settings, tmp, tk):
    print("\n=== 10. arranque: cachés huérfanas, config apartada y grabaciones")
    d = os.path.join(tmp, "d10")
    os.makedirs(d, exist_ok=True)
    original_rec = settings.RECORD_DIR
    original_limpia = app.cache_catchup.limpia_huerfanas
    original_vlc = app.VlcPlayer
    original_showerror = app.messagebox.showerror
    original_config = settings.CONFIG_PATH
    capturado = {}
    hilo = {}
    hecho = threading.Event()

    def limpia_falsa():
        hilo["daemon"] = threading.current_thread().daemon
        hecho.set()
        return []

    def espia_vlc(*args, **kwargs):
        capturado.update(kwargs)
        return original_vlc(*args, **kwargs)

    config_roto = os.path.join(d, "config.json")
    with open(config_roto, "w", encoding="utf-8") as fh:
        fh.write('{"server": "http')
    try:
        settings.CONFIG_PATH = config_roto
        settings.CONFIG_APARTADA = None
        settings.RECORD_DIR = os.path.join(d, "grabaciones")
        app.cache_catchup.limpia_huerfanas = limpia_falsa
        app.VlcPlayer = espia_vlc
        a = app.LiveApp()
        a.geometry("1280x760+-4000+-4000")
        comprueba("limpia_huerfanas se llama en un hilo demonio",
                  hecho.wait(2) and hilo.get("daemon") is True)
        comprueba("record_dir es settings.RECORD_DIR",
                  capturado.get("record_dir") == settings.RECORD_DIR)
        nombre = os.path.basename(settings.CONFIG_APARTADA or "")
        comprueba("la línea de estado avisa del fichero apartado",
                  bool(nombre) and nombre in a.sync_lbl.cget("text"))
        a.destroy()
    finally:
        settings.CONFIG_PATH = original_config
        settings.RECORD_DIR = original_rec
        app.cache_catchup.limpia_huerfanas = original_limpia
        app.VlcPlayer = original_vlc

    print("\n=== config.json ilegible: avisa y sale sin guardar encima")
    no_leible = os.path.join(tmp, "config_no_leible.json")
    os.mkdir(no_leible)
    errores = []
    guardados = []
    save_original = app.save_config
    try:
        settings.CONFIG_PATH = no_leible
        app.save_config = lambda cfg: guardados.append(cfg)
        app.messagebox.showerror = lambda *x, **k: errores.append(x)

        def lanza():
            try:
                app.LiveApp()
                return False
            except SystemExit:
                return True

        salio = lanza()
        comprueba("se enseña el error al usuario",
                  salio and bool(errores))
        comprueba("no se guarda encima del config.json ilegible",
                  not guardados)
    finally:
        app.save_config = save_original
        settings.CONFIG_PATH = original_config
        app.messagebox.showerror = original_showerror


def main():
    import settings
    tmp = tempfile.mkdtemp(prefix="piedrasonic-robusta-")
    settings.CONFIG_PATH = os.path.join(tmp, "config.json")
    import iptv_player as app
    import tkinter as tk
    app.LiveApp._autoplay = lambda self: None

    srv = ThreadingHTTPServer(("127.0.0.1", 0), PanelFalso)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    global URL
    URL = "http://127.0.0.1:%d" % srv.server_address[1]

    try:
        caso_descarga(app)

        usa_dir(app, os.path.join(tmp, "d1"))
        settings.save_config({"server": URL, "username": "u", "password": "p",
                              "load_on_start": False})
        a = app.LiveApp()
        a.geometry("1280x760+-4000+-4000")

        caso_cuenta(app, a, settings)
        caso_final_y_cache(app, a, settings, tmp, tk)
        caso_export_epg(app, a, settings, tmp, tk)

        caso_arranque(app, settings, tmp, tk)
    finally:
        srv.shutdown()
        srv.server_close()
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n--- %s" % ("BIEN" if not MAL else "MAL: " + "; ".join(MAL)))
    return 0 if not MAL else 1


if __name__ == "__main__":
    sys.exit(main())
