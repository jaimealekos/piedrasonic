"""El cuadrante de catch-up y la descarga, con la ventana de verdad.

    python pruebas\\catchup_cuadrante_interfaz.py

No hay red exterior ni ffmpeg: el panel Xtream es un servidor falso en
127.0.0.1 y las medias de VLC se sustituyen por dobles. La ventana va fuera de
pantalla para no molestar. Se comprueba:

- que el cuadrante se abre, selecciona una franja y se cierra;
- que la descarga pide la URL de timeshift y pasa los minutos;
- que el hilo de descarga avisa al terminar desde el latido.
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

MAL = []
URL = ""


class PanelFalso(BaseHTTPRequestHandler):
    """Lo justo del protocolo Xtream para que la cuenta valga."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        if "player_api.php" in self.path and "action=" not in self.path:
            c = json.dumps({"user_info": {"auth": "1"}}).encode()
        else:
            c = b"{}"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(c)))
        self.end_headers()
        self.wfile.write(c)


def comprueba(que, cond):
    print("   %-52s %s" % (que, "bien" if cond else "MAL"))
    if not cond:
        MAL.append(que)


def empaquetado(w, fill):
    """El widget está empaquetado con ese fill y expand activo."""
    info = w.pack_info()
    return (str(info.get("fill", "")).lower() == fill
            and str(info.get("expand", "")).lower() in ("1", "true"))


def abre(app, settings, tmp):
    """Una ventana nueva, sin cargar la lista al arrancar."""
    cfg = {"server": URL, "username": "u", "password": "p",
           "load_on_start": False}
    settings.save_config(cfg)
    a = app.LiveApp()
    a.geometry("1280x760+-4000+-4000")
    return a


def corre(a, seg):
    fin = time.time() + seg
    while time.time() < fin:
        a.update()
        time.sleep(0.05)


def cierra(a):
    a.destroy()
    time.sleep(0.3)


def main():
    import settings
    import catchup
    tmp = tempfile.mkdtemp(prefix="piedrasonic-pruebas-")
    settings.CONFIG_PATH = os.path.join(tmp, "config.json")
    import iptv_player as app
    app.CACHE_PATH = os.path.join(tmp, "cache.json")
    app.APP_DIR = tmp
    from datetime import datetime as _dt, timedelta as _td

    ahora_fijo = _dt(2026, 12, 13, 15, 30)

    class _AhoraFija(_dt):
        @classmethod
        def now(cls, tz=None):
            return ahora_fijo

    orig_app_datetime = app.datetime
    app.datetime = _AhoraFija

    def modo_on(ventana):
        ventana._catch_modo_sw.toggle()
        if not ventana._catch_modo_var.get():
            ventana._catch_modo_sw.select()
            ventana._catch_modo_cambia()
        if ventana._catch_fila.winfo_manager() != "pack":
            ventana._catch_modo_cambia()
        ventana.update_idletasks()

    def pon_campos(ventana, ini_txt, fin_txt):
        ventana._catch_ent_ini.delete(0, "end")
        ventana._catch_ent_fin.delete(0, "end")
        if ini_txt:
            ventana._catch_ent_ini.insert(0, ini_txt)
        if fin_txt:
            ventana._catch_ent_fin.insert(0, fin_txt)

    def aplica(ventana):
        boton = next(w for w in ventana._catch_fila.winfo_children()
                     if isinstance(w, app.ctk.CTkButton)
                     and w.cget("text") == "Aplicar")
        boton.invoke()

    def descarga_capturada(ventana, tmp, nombre):
        capturado, dialogo = {}, {}
        destino = os.path.join(tmp, nombre)

        def doble_arranque(url, destino_arg, minutos_arg):
            capturado.update(url=url, destino=destino_arg,
                             minutos=minutos_arg)

        orig_dialog = app.filedialog.asksaveasfilename
        orig_arranca = ventana._descarga_arranca
        try:
            def falso_dialog(**kw):
                dialogo.update(kw)
                return destino

            app.filedialog.asksaveasfilename = falso_dialog
            ventana._descarga_arranca = doble_arranque
            ventana._catch_descarga()
        finally:
            app.filedialog.asksaveasfilename = orig_dialog
            ventana._descarga_arranca = orig_arranca
        return capturado, dialogo, destino

    # ---- el cuadrante ----
    print("\n=== el cuadrante de catch-up")
    a = abre(app, settings, tmp)
    corre(a, 1.0)
    a.current_stream = {"stream_id": 101, "name": "Canal",
                        "tv_archive": "1", "tv_archive_duration": "5"}
    a.player.enable_actions(True)
    a._catch_abre()
    corre(a, 0.4)
    # En ventana las barras solo se ven con el puntero encima. El clic real
    # llega desde ahí; aquí se simula justo antes de asentar la geometría,
    # sin volver a procesar un <Leave> que las escondería otra vez.
    for _ in range(4):
        a.player._pointer_in = True
        a.player._refresh()
        a.update_idletasks()
    comprueba("se abre con 5 días y 120 celdas",
              a._catch_abierto and len(a._catch_celdas) == 120)
    comprueba("al abrir el modo descarga viene apagado",
              a._catch_modo_var.get() is False)
    comprueba("al abrir la fila de fecha/hora está oculta y vacía",
              a._catch_fila is not None
              and a._catch_fila.winfo_manager() == ""
              and a._catch_ent_ini.get() == ""
              and a._catch_ent_fin.get() == "")
    comprueba("con el cuadrante abierto se oculta la barra superior",
              "-10000" in a.player.top.geometry())
    # El panel ocupa el alto: se mira el empaquetado, los pesos de la rejilla
    # y (si está mapeado) la altura real del panel frente a la barra.
    g = a.player._geom()
    ocupa_alto = bool(g) and g[6] >= g[3] - 2 * g[4] - 2
    a.update_idletasks()
    alto_panel = a._catch_panel.winfo_height()
    alto_barras = a.player.bottom.inner.winfo_height()
    medidas_ok = True
    if alto_panel > 300 and alto_barras > 1:
        medidas_ok = alto_panel >= alto_barras - 80
    comprueba("reserva hueco y el panel queda empaquetado",
              a.player._extra_fill is True
              and a._catch_panel.winfo_manager() == "pack"
              and empaquetado(a._catch_panel, "both")
              and empaquetado(a._catch_rejilla, "both")
              and int(a._catch_rejilla.grid_rowconfigure(1, "weight")) == 1
              and int(a._catch_rejilla.grid_columnconfigure(1, "weight")) == 1
              and ocupa_alto
              and medidas_ok)

    # ---- el hover del cuadrante ----
    print("\n=== el hover del cuadrante")
    celda_h, m_h, _ = next(c for c in a._catch_celdas if c[2])
    a._catch_entra(m_h, celda_h)
    a.update_idletasks()
    texto_celda = celda_h.cget("text")
    dia_lbl = a._catch_dia_lbls.get(m_h.date())
    pie_hover = a._catch_sel_lbl.cget("text")
    texto_h = f"{catchup.etiqueta_dia(m_h.date())} {m_h:%H:%M}"
    comprueba("el hover pinta la celda de teal con su día y hora",
              str(celda_h.cget("bg")).lower() == app.C["teal"].lower()
              and texto_celda == texto_h)
    comprueba("el pie y la cabecera del día acompañan al hover",
              catchup.etiqueta_dia(m_h.date()) in pie_hover
              and "clic para verlo" in pie_hover
              and str(dia_lbl.cget("fg")).lower() == app.C["teal"].lower()
              and str(a._catch_hora_lbls[m_h.hour].cget("fg")).lower()
              == app.C["teal"].lower())
    a._catch_sale(celda_h)
    a.update_idletasks()
    comprueba("al salir se borra el hover y vuelve el pie normal",
              celda_h.cget("text") == ""
              and a._catch_sel_lbl.cget("text") == "Pincha una hora para verla")

    m38 = a._catch_celdas[38][1]
    m40 = a._catch_celdas[40][1]
    m42 = a._catch_celdas[42][1]

    # Sin modo descarga, un clic lanza la reproducción de ese día y hora (a
    # través de la caché: aquí se sustituye _cache_play para ver los datos).
    capturado_cache = {}
    orig_cache_play = a._cache_play

    def falso_cache_play(s_canal, inicio, titulo):
        capturado_cache.update(s=s_canal, inicio=inicio, titulo=titulo)

    a.client.info = {"server_info": {
        "time_now": "2026-12-11 01:05:22",
        "timestamp_now": _dt(2026, 12, 11, 2, 5, 22).timestamp()}}
    fijo = m38 + _td(days=2, hours=3, minutes=34, seconds=50)
    minutos_esperados = int((fijo - m38).total_seconds() // 60)

    class _FijoDatetime(_dt):
        @classmethod
        def now(cls, tz=None):
            return fijo

    orig_datetime = app.datetime
    try:
        app.datetime = _FijoDatetime
        a._cache_play = falso_cache_play
        a._catch_celda(m38)
    finally:
        app.datetime = orig_datetime
        a._cache_play = orig_cache_play
    comprueba("un clic sin modo descarga lanza el catch-up en caché",
              capturado_cache.get("inicio") == m38
              and "catch-up" in capturado_cache.get("titulo", "")
              and f"{m38:%d/%m %H:%M}" in capturado_cache.get("titulo", "")
              and a._catchup_min == minutos_esperados
              and not a._catch_abierto
              and not a.player._extra_fill)

    # play_catchup arranca la caché desde hace 60 min (inicio a minuto entero).
    capturado_pc = {}

    def falso_cache_pc(s_canal, inicio, titulo):
        capturado_pc.update(s=s_canal, inicio=inicio, titulo=titulo)

    try:
        app.datetime = _FijoDatetime
        a._cache_play = falso_cache_pc
        a.play_catchup(60)
    finally:
        app.datetime = orig_datetime
        a._cache_play = orig_cache_play
    esperado_pc = (fijo - _td(minutes=60)).replace(second=0, microsecond=0)
    comprueba("play_catchup arranca la caché desde hace 60 min",
              capturado_pc.get("inicio") == esperado_pc
              and "-1h" in capturado_pc.get("titulo", "")
              and a._catchup_min == 60)
    a._catch_abre()
    corre(a, 0.3)
    comprueba("al reabrir el modo descarga vuelve apagado",
              a._catch_modo_var.get() is False)
    m38 = a._catch_celdas[38][1]
    m40 = a._catch_celdas[40][1]
    m42 = a._catch_celdas[42][1]

    orig_play = a.player.play
    # Una celda no disponible no tiene binding y no hace nada. A las 23:xx no
    # quedan horas futuras hoy y no habría ninguna: se prueba el guardarraíl.
    no = [c for c in a._catch_celdas if not c[2]]
    c_si = next(c for c in a._catch_celdas if c[2])
    comprueba("una celda disponible sí está bindeada",
              c_si[0].bind("<Button-1>") != "")
    ini_antes, fin_antes = a._catch_ini, a._catch_fin
    sin_play = []
    if no:
        c_no = no[0]
        try:
            a.player.play = lambda *args, **kw: sin_play.append((args, kw))
            a._catch_celda(c_no[1])
        finally:
            a.player.play = orig_play
        comprueba("una celda no disponible ni se bindea ni hace nada",
                  c_no[0].bind("<Button-1>") == ""
                  and c_no[0].bind("<Enter>") == ""
                  and not sin_play
                  and a._catch_ini == ini_antes and a._catch_fin == fin_antes)
    else:
        fuera = m38 + _td(days=30)
        a._catch_no.add(fuera)
        try:
            a.player.play = lambda *args, **kw: sin_play.append((args, kw))
            a._catch_celda(fuera)
        finally:
            a.player.play = orig_play
            a._catch_no.discard(fuera)
        print("   (sin celdas no disponibles a esta hora: se prueba el "
              "guardarraíl)")
        comprueba("el guardarraíl de una hora fuera de ventana no hace nada",
                  not sin_play
                  and a._catch_ini == ini_antes and a._catch_fin == fin_antes)

    # El switch enciende el modo y el clic entonces selecciona, no reproduce.
    a._catch_modo_sw.toggle()
    if not a._catch_modo_var.get():
        a._catch_modo_sw.select()
        a._catch_modo_cambia()
    comprueba("el switch enciende el modo descarga",
              a._catch_modo_var.get() is True)
    llamadas_play = []

    def falso_play2(*args, **kw):
        llamadas_play.append((args, kw))

    try:
        a.player.play = falso_play2
        a._catch_celda(m38)
    finally:
        a.player.play = orig_play
    comprueba("con el modo encendido el clic selecciona y no reproduce",
              not llamadas_play
              and a._catch_ini == m38 and a._catch_fin is None)
    a._catch_limpia()

    a._catch_clic(m38)
    comprueba("primer clic: inicio, campo y Guardar apagado",
              a._catch_ini == m38 and a._catch_fin is None
              and a._catch_btn.cget("state") == "disabled"
              and a._catch_ent_ini.get() == f"{m38:%d/%m %H:%M}"
              and a._catch_ent_fin.get() == "")
    a._catch_clic(m40)
    fin_esperado = m40 + _td(hours=1)
    pie = a._catch_sel_lbl.cget("text")
    w38 = next(w for w, m, h in a._catch_celdas if m == m38)
    w40 = next(w for w, m, h in a._catch_celdas if m == m40)
    etiqueta38 = f"{catchup.etiqueta_dia(m38.date())} {m38:%H:%M}"
    etiqueta40fin = (f"{catchup.etiqueta_dia(fin_esperado.date())} "
                     f"{fin_esperado:%H:%M}")
    comprueba("segundo clic: fin real, botón y franja de 3 h",
              a._catch_fin == fin_esperado
              and a._catch_ent_fin.get() == f"{fin_esperado:%d/%m %H:%M}"
              and a._catch_btn.cget("state") == "normal"
              and a._catch_btn.cget("text") == "Guardar vídeo…"
              and "→" in pie and "3 h" in pie)
    comprueba("inicio y fin llevan su etiqueta dentro del cuadro",
              w38.cget("text") == "Inicio: " + etiqueta38
              and w40.cget("text") == "Fin: " + etiqueta40fin)
    a._catch_clic(m42)
    comprueba("tercer clic: empieza otra selección",
              a._catch_ini == m42 and a._catch_fin is None
              and a._catch_btn.cget("state") == "disabled")
    a._catch_limpia()
    comprueba("limpiar deja la selección vacía",
              a._catch_ini is None and a._catch_fin is None
              and a._catch_ent_ini.get() == "" and a._catch_ent_fin.get() == ""
              and a._catch_btn.cget("state") == "disabled")
    # La misma hora marca inicio y fin a la vez.
    a._catch_clic(m38)
    a._catch_clic(m38)
    w38 = next(w for w, m, h in a._catch_celdas if m == m38)
    comprueba("la misma hora se marca como inicio y fin",
              a._catch_fin == m38 + _td(hours=1)
              and a._catch_btn.cget("state") == "normal"
              and w38.cget("text").startswith("Inicio y fin: "))
    a._catch_limpia()

    # ---- la fila de fecha y hora: tramos exactos y minutos ----
    print("\n=== la fila de fecha y hora")
    comprueba("con el modo descarga la fila está visible",
              a._catch_fila.winfo_manager() == "pack")
    t_ini = f"{m38:%d/%m %H:%M}"
    t_fin = f"{(m38 + _td(minutes=1)):%d/%m %H:%M}"

    def pon_campos(ini_txt, fin_txt):
        a._catch_ent_ini.delete(0, "end")
        a._catch_ent_ini.insert(0, ini_txt)
        a._catch_ent_fin.delete(0, "end")
        a._catch_ent_fin.insert(0, fin_txt)
        a._catch_aplica_campos()

    pon_campos(t_ini, t_fin)
    w38 = next(w for w, m, h in a._catch_celdas if m == m38)
    comprueba("los campos fijan una franja de 1 minuto",
              a._catch_ini == m38
              and a._catch_fin == m38 + _td(minutes=1)
              and a._catch_btn.cget("state") == "normal"
              and "1 min" in a._catch_sel_lbl.cget("text")
              and w38.cget("text").startswith("Inicio y fin: "))
    # Descarga con la franja de 1 minuto de los campos.
    capt_1 = {}
    orig_dialog_1 = app.filedialog.asksaveasfilename
    orig_arranca_1 = a._descarga_arranca

    def arranca_1(url, destino_arg, minutos_arg):
        capt_1.update(url=url, destino=destino_arg, minutos=minutos_arg)

    try:
        app.filedialog.asksaveasfilename = (
            lambda **kw: os.path.join(tmp, "unmin.ts"))
        a._descarga_arranca = arranca_1
        a._catch_descarga()
    finally:
        app.filedialog.asksaveasfilename = orig_dialog_1
        a._descarga_arranca = orig_arranca_1
    esperada_1 = a.client.timeshift_url(
        101, (m38 - _td(hours=1)).strftime("%Y-%m-%d:%H-%M"), 1)
    comprueba("la descarga de 1 minuto pide 1 minuto y su hora",
              capt_1.get("url") == esperada_1
              and capt_1.get("minutos") == 1)
    # Reabrir para las pruebas de error y del switch.
    a._catch_abre()
    a._catch_modo_var.set(True)
    a._catch_modo_cambia()
    pon_campos(f"{m40:%d/%m %H:%M}", f"{m38:%d/%m %H:%M}")
    comprueba("fin anterior al inicio: error y Guardar apagado",
              "posterior" in a._catch_sel_lbl.cget("text")
              and a._catch_btn.cget("state") == "disabled")
    pon_campos("01/01 00:00", "01/01 01:00")
    comprueba("fecha fuera del archivo: error y Guardar apagado",
              "archivo" in a._catch_sel_lbl.cget("text")
              and a._catch_btn.cget("state") == "disabled")
    pon_campos("no es fecha", t_fin)
    comprueba("formato malo: error y Guardar apagado",
              "Formato" in a._catch_sel_lbl.cget("text")
              and a._catch_btn.cget("state") == "disabled")
    # El reloj de la app está fijo en el 13/12 15:30: el futuro se construye
    # sobre ese mismo día, dentro del archivo del test.
    ahora_real = app.datetime.now()
    futura = ahora_real.replace(hour=23, minute=59, second=0, microsecond=0)
    pon_campos(t_ini, f"{futura:%d/%m %H:%M}")
    comprueba("fin futuro del mismo día: error fuera del archivo",
              "fuera del archivo" in a._catch_sel_lbl.cget("text")
              and a._catch_btn.cget("state") == "disabled")
    a._catch_limpia()
    # La hora en curso está a medias: el fin se corta en el minuto actual.
    celda_ahora = next((m for w, m, h in a._catch_celdas
                        if h and m == ahora_real.replace(
                            minute=0, second=0, microsecond=0)), None)
    if celda_ahora:
        a._catch_clic(celda_ahora)
        a._catch_clic(celda_ahora)
        esperado_btn = ("normal" if ahora_real.minute > 0 else "disabled")
        comprueba("la hora en curso no deja el fin en el futuro",
                  a._catch_fin is not None
                  and a._catch_fin <= app.datetime.now()
                  and a._catch_btn.cget("state") == esperado_btn)
        a._catch_limpia()

    # Apagar el switch reinicia la selección y deshabilita el botón.
    a._catch_clic(m38)
    a._catch_clic(m40)
    a._catch_modo_sw.toggle()
    if a._catch_modo_var.get() is True:
        # Por si esta versión de CTkSwitch no dispara el command al togglear.
        a._catch_modo_sw.deselect()
        a._catch_modo_cambia()
    comprueba("apagar el switch reinicia la selección",
              a._catch_modo_var.get() is False
              and a._catch_ini is None and a._catch_fin is None
              and a._catch_btn.cget("state") == "disabled"
              and a._catch_fila.winfo_manager() == "")

    # Con el modo apagado, aunque haya selección forzada, no se descarga.
    a._catch_ini, a._catch_fin = m38, m40
    no_dialogo, no_arranque = [], []
    orig_dialog_off = app.filedialog.asksaveasfilename
    orig_arranca_off = a._descarga_arranca
    try:
        app.filedialog.asksaveasfilename = (
            lambda **kw: no_dialogo.append(kw) or os.path.join(tmp, "no.ts"))
        a._descarga_arranca = lambda *args, **kw: no_arranque.append(
            (args, kw))
        a._catch_descarga()
    finally:
        app.filedialog.asksaveasfilename = orig_dialog_off
        a._descarga_arranca = orig_arranca_off
    comprueba("con el modo apagado no se descarga",
              not no_dialogo and not no_arranque)

    a._catch_cierra()
    corre(a, 0.2)
    a.player._pointer_in = True
    a.player._refresh()
    a.update_idletasks()
    comprueba("cerrar quita el hueco y devuelve la barra superior",
              not a._catch_abierto and not a.player._extra_fill
              and "-10000" not in a.player.top.geometry())

    # ---- la descarga desde el cuadrante ----
    print("\n=== la descarga desde el cuadrante")
    a._catch_abre()
    corre(a, 0.3)
    comprueba("al abrir para descargar el modo vuelve apagado",
              a._catch_modo_var.get() is False)
    a._catch_modo_var.set(True)
    a._catch_pinta()
    a._catch_clic(a._catch_celdas[38][1])
    a._catch_clic(a._catch_celdas[40][1])
    ini, fin = a._catch_ini, a._catch_fin
    destino = os.path.join(tmp, "franja.ts")
    capturado = {}

    def doble_arranque(url, destino_arg, minutos_arg):
        capturado.update(url=url, destino=destino_arg, minutos=minutos_arg)

    orig_dialog = app.filedialog.asksaveasfilename
    orig_arranca = a._descarga_arranca
    try:
        app.filedialog.asksaveasfilename = lambda **kw: destino
        a._descarga_arranca = doble_arranque
        a._catch_descarga()
    finally:
        app.filedialog.asksaveasfilename = orig_dialog
        a._descarga_arranca = orig_arranca

    minutos = catchup.minutos_entre(ini, fin)
    start_srv = (ini - _td(hours=1)).strftime("%Y-%m-%d:%H-%M")
    esperada = a.client.timeshift_url(101, start_srv, minutos)
    comprueba("la URL es la de timeshift de 180 minutos",
              capturado.get("url") == esperada
              and "/timeshift/u/p/180/" in capturado.get("url", ""))
    comprueba("el destino exacto y los minutos llegan enteros",
              capturado.get("destino") == destino
              and capturado.get("minutos") == 180)
    comprueba("al aceptar se cierra el cuadrante", not a._catch_abierto)

    llamadas = []
    a._catch_abre()
    corre(a, 0.2)
    comprueba("al reabrir para cancelar el modo vuelve apagado",
              a._catch_modo_var.get() is False)
    a._catch_modo_var.set(True)
    a._catch_pinta()
    a._catch_clic(a._catch_celdas[38][1])
    a._catch_clic(a._catch_celdas[40][1])

    def doble_vacio(*args, **kw):
        llamadas.append((args, kw))

    try:
        app.filedialog.asksaveasfilename = lambda **kw: ""
        a._descarga_arranca = doble_vacio
        a._catch_descarga()
    finally:
        app.filedialog.asksaveasfilename = orig_dialog
        a._descarga_arranca = orig_arranca
    comprueba("cancelar el diálogo no descarga", not llamadas)

    # ---- el hilo de descarga y el latido ----
    print("\n=== el hilo de descarga y el latido")
    llamadas_hls = {}
    listo = threading.Event()

    def falso_hls(url, destino, user_agent=None, on_progreso=None,
                  cancelado=None, max_s=None):
        llamadas_hls["max_s"] = max_s
        on_progreso({"hechos": 1, "total": 2, "bytes": 1048576,
                     "segundos": 1.0, "hilos": 4,
                     "hilos_bytes": [262144] * 4,
                     "hilos_vel": [262144.0] * 4,
                     "velocidad": 1048576.0, "eta_s": 1.0})
        listo.wait(5)
        return {"destino": destino, "segmentos": 2, "bytes": 1048576,
                "segundos": 0.1}

    orig_hls = app.descarga.descarga_hls
    try:
        app.descarga.descarga_hls = falso_hls
        a._descarga_arranca("http://127.0.0.1:1/pl.m3u8",
                            os.path.join(tmp, "rapida.ts"), 1)
        corre(a, 0.8)
        comprueba("el panel de descarga se ve y tapa el placeholder",
                  a.player._desc_visible is True
                  and a.player.placeholder.winfo_manager() == "")
        comprueba("porcentaje, barra, hilos y velocidades del panel",
                  a.dl_pct.cget("text") == "50 %"
                  and abs(float(a.dl_bar.get()) - 0.5) < 0.02
                  and a.dl_hilos_lbl.cget("text") == "4 hilos"
                  and "MB/s" in a.dl_vel.cget("text")
                  and "restante" in a.dl_eta.cget("text")
                  and all("Hilo" in lbl.cget("text")
                          for lbl in a.dl_hilo_lbls))
        listo.set()
        limite = time.time() + 5
        while time.time() < limite:
            a.update()
            if a._desc_hilo is None:
                break
            time.sleep(0.05)
        corre(a, 0.5)
    finally:
        app.descarga.descarga_hls = orig_hls
    comprueba("la descarga termina, oculta el panel y deja el aviso",
              a._desc_hilo is None
              and a.player._desc_visible is False
              and "Descarga terminada" in a.player._msg_txt)
    a.player.muestra_placeholder()
    comprueba("el placeholder vuelve tras el aviso (sin descarga ni vídeo)",
              a.player.placeholder.winfo_manager() == "place")
    a.player.oculta_placeholder()
    a.player.muestra_descarga(True)
    a._cancela_descarga()
    comprueba("cancelar oculta el panel de descarga",
              a.player._desc_visible is False)
    comprueba("el tope cubre una hora como mínimo",
              llamadas_hls.get("max_s", 0) >= 1800)
    a.client.info = None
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
