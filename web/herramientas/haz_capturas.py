"""Genera las capturas de la versión web del README (docs/screenshots).

    python herramientas/haz_capturas.py video.mp4

Usa los mismos canales inventados y el mismo vídeo que las capturas de Windows
(`windows/make_capturas.py`, donde se dice cuál es). Levanta la web de verdad
sobre una carpeta temporal, sin panel, y la fotografía con Edge sin ventana.

Necesita ffmpeg en el PATH y `pip install playwright pillow`. Solo Windows.
"""
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.dirname(AQUI)
REPO = os.path.dirname(WEB)
sys.path[:0] = [WEB, os.path.join(WEB, "pruebas"), os.path.join(REPO, "windows")]

import banco_web  # noqa: E402
from make_capturas import CATEGORIAS, FAVORITOS, GUIA, VIDEOS  # noqa: E402
from psr.catalogo import _sin_tildes  # noqa: E402
from psr.web.servidor import Servidor  # noqa: E402

SALIDA = os.path.join(REPO, "docs", "screenshots")
PUERTO = 8973
VENTANA = {"width": 1592, "height": 654}    # en puntos CSS
ESCALA = 5 / 3                              # da el tamaño de las de Windows
CANAL = 501                                 # Planeta Azul
HORA = 3600
CICLO = ("Primera sesión", "Reportaje", "Edición especial", "Entre amigos",
         "La tarde", "Última sesión")
DISCO = shutil._ntuple_diskusage(4 * 10**12, 1.4 * 10**12, 2.6 * 10**12)
PREPARACION = 60                            # segundos para el MP4 del reproductor


def canales():
    lista = []
    for cid, grupo, suyos in CATEGORIAS:
        for sid, nombre, archivo in suyos:
            lista.append({"stream_id": sid, "name": nombre, "category_id": cid,
                          "category_name": grupo, "epg_channel_id": "",
                          "nombre_normalizado": _sin_tildes(nombre),
                          "tv_archive": str(int(archivo)),
                          "tv_archive_duration": "7"})
    return lista


def siembra_guia(cfg, lista):
    inicio = int(time.time()) // HORA * HORA
    filas = []
    for c in lista:
        sid = c["stream_id"]
        for i, titulo in enumerate(GUIA.get(sid) or CICLO[sid % 6:] + CICLO[:sid % 6]):
            filas.append((sid, str(sid), titulo, "", inicio + i * HORA,
                          inicio + (i + 1) * HORA, _sin_tildes(titulo)))
    con = sqlite3.connect(cfg.epg_path)
    con.executemany("INSERT INTO programas (canal_id, epg_channel_id, titulo, "
                    "descripcion, inicio_ts, fin_ts, titulo_normalizado) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)", filas)
    con.commit()
    con.close()


def monta(datos, video):
    """La web sembrada y una grabación terminada, lista para verse."""
    cfg, deps, _ = banco_web.montar(datos, sembrar=False)
    # Una cuenta de mentira, para que la ficha ofrezca ver el directo en VLC.
    cfg.set("panel", {**(cfg.get("panel") or {}), "url": "http://127.0.0.1:9",
                      "usuario": "demo", "contrasena": "demo"})
    lista = canales()
    deps["catalogo"]._indexar(lista)
    deps["catalogo"]._guardar(lista)
    siembra_guia(cfg, lista)
    for sid in FAVORITOS:
        deps["favoritos"].alternar(int(sid))
    inicio, dura = VIDEOS["noche"]
    nombre = "Planeta Azul - La Tierra de noche.ts"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-ss", str(inicio), "-t", str(dura),
         "-i", video, "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
         "-map", "0:v", "-map", "1:a", "-vf", "setpts=PTS*4,fps=25",
         "-t", str(dura * 4), "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac",
         os.path.join(str(cfg.grabaciones_dir), nombre)], check=True)
    return deps, nombre


def fotos(base, grabacion):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        nav = p.chromium.launch(channel="msedge", headless=True)
        pag = nav.new_page(viewport=VENTANA, device_scale_factor=ESCALA,
                           color_scheme="dark", locale="es-ES")
        pag.add_init_script("localStorage.setItem('tema', 'noche')")
        pag.goto(base + "/entrar")
        pag.fill("input[name=usuario]", banco_web.USUARIO)
        pag.fill("input[type=password]", banco_web.CLAVE)
        pag.keyboard.press("Enter")
        pag.wait_for_load_state("networkidle")

        pag.goto(f"{base}/canal/{CANAL}")
        pag.wait_for_load_state("networkidle")
        pag.screenshot(path=os.path.join(SALIDA, "04-web-guide.png"))

        pag.goto(base + "/grabaciones/ver?f=" + grabacion.replace(" ", "%20"))
        pag.wait_for_selector("video", timeout=PREPARACION * 1000)
        pag.evaluate("""async () => {
            const v = document.querySelector('video');
            v.muted = true; await v.play();
            await new Promise(r => setTimeout(r, 3000)); v.pause(); }""")
        pag.screenshot(path=os.path.join(SALIDA, "05-web-player.png"))
        nav.close()


def main():
    if len(sys.argv) != 2 or not os.path.isfile(sys.argv[1]):
        sys.exit("Falta el vídeo de las capturas: python haz_capturas.py video.mp4")
    if not shutil.which("ffmpeg"):
        sys.exit("Hace falta ffmpeg en el PATH.")
    os.makedirs(SALIDA, exist_ok=True)
    # El disco que enseña la cabecera tampoco es el de quien hace las fotos.
    shutil.disk_usage = lambda _: DISCO
    tmp = tempfile.mkdtemp(prefix="piedrasonic-web-capturas-")
    deps, grabacion = monta(tmp, os.path.abspath(sys.argv[1]))
    srv = Servidor("127.0.0.1", PUERTO, deps)
    threading.Thread(target=srv.arrancar, daemon=True).start()
    try:
        fotos(f"http://127.0.0.1:{PUERTO}", grabacion)
    finally:
        srv.parar()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
