"""Levanta el programa con datos de mentira para mirarlo en el navegador.

No hace falta ni panel ni canal: se le mete a mano un catálogo con grupos en un
orden que NO es el alfabético —para poder comprobar que se respeta el del
servidor— y una parrilla de ejemplo en la caché del EPG. El banco siembra
además tareas de muestra (historial con bytes, una serie diaria con su
siguiente, márgenes propios, dos pendientes que se solapan) y tres favoritos,
para poder ver las funciones nuevas sin panel ni grabaciones de verdad.

    python pruebas\\banco_web.py [puerto]

Sale la dirección y la cuenta por pantalla. Para mirar la interfaz y para probar
lo que solo se puede probar en un navegador: el JavaScript.

Lo mismo monta `montar()`, que es la función reutilizable que usan las pruebas
(`pruebas/funciones_01.py`): levanta todas las piezas sobre una carpeta de
datos y devuelve `deps` listo para el servidor, sin abrir puerto ni hilo.
"""
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from psr import seguridad  # noqa
from psr.catalogo import Catalogo, _sin_tildes  # noqa
from psr.catchup_descargas import GestorDescargas  # noqa
from psr.config import Config  # noqa
from psr.directo import ServicioDirecto  # noqa
from psr.epg import EPG  # noqa
from psr.favoritos import Favoritos  # noqa
from psr.logos import Logos  # noqa
from psr.planificador import Planificador  # noqa
from psr.registro import configurar  # noqa
from psr.reproductor import Preparador  # noqa
from psr.salud import Salud  # noqa
from psr.seguridad import Sesiones  # noqa
from psr.tareas import AlmacenTareas  # noqa
from psr.web.servidor import Servidor  # noqa

USUARIO, CLAVE = "banco", "banco"

# A propósito desordenados: si la web los pinta así, respeta al servidor; si los
# pinta como AUTONOMICOS, DEPORTES, MOVISTAR..., los está ordenando ella.
GRUPOS = ["MOVISTAR ESPAÑA", "TDT", "AUTONOMICOS", "DEPORTES", "Latinos"]


def catalogo_falso():
    canales = []
    sid = 1000
    for orden, grupo in enumerate(GRUPOS):
        for n in range(1, 4):
            sid += 1
            canales.append({
                "stream_id": sid,
                "name": f"{grupo} {n}",
                "category_id": str(orden + 1),
                "category_name": grupo,
                "nombre_normalizado": f"{grupo.lower()} {n}",
                "epg_channel_id": "",
            })
    # Un canal con logo apuntando a una URL imposible: sirve para ver que el
    # proxy de logos se estrella bien —404 en el acto, y caché negativa para no
    # reintentar cada vez que se abre la página—.
    canales[0]["stream_icon"] = "https://logos.ejemplo.invalid/la1.png"
    for c in canales:
        c["tv_archive"] = "0"
    for c in (canales[0], canales[3]):
        c["tv_archive"] = "1"
        c["tv_archive_duration"] = "5"
    return canales


def parrilla(cfg, canal_id):
    ahora = int(time.time())
    filas = []
    for i, titulo in enumerate(["Aquí la Tierra", "Telediario 2", "Deportes 2",
                                "El Grand Prix del Verano", "Cine de madrugada"]):
        filas.append((canal_id, str(canal_id), titulo, "Descripción de ejemplo.",
                      ahora + i * 1800, ahora + (i + 1) * 1800))
    con = sqlite3.connect(cfg.epg_path)
    con.execute("DELETE FROM programas WHERE canal_id = ?", (canal_id,))
    con.executemany("INSERT INTO programas (canal_id, epg_channel_id, titulo, "
                    "descripcion, inicio_ts, fin_ts, titulo_normalizado) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                  [(c, e, t, d, i, f, _sin_tildes(t)) for c, e, t, d, i, f in filas])
    con.commit()
    con.close()


def limpiar_datos(cfg):
    """El banco se re-siembra en cada arranque.

    Si no, a la segunda vez habría el doble de tareas de ejemplo, y las
    estrellas de favoritos puestas al revés: sembrar es de nuevo, y sembrar dos
    veces seguidas da un banco que miente sobre lo que hay.
    """
    for archivo in (cfg.tareas_path, cfg.favoritos_path, cfg.salud_path,
                    cfg.registro_path, cfg.epg_path,
                    Path(str(cfg.epg_path) + "-wal"), Path(str(cfg.epg_path) + "-shm")):
        try:
            os.remove(archivo)
        except OSError:
            pass
    if cfg.logos_dir.exists():
        shutil.rmtree(cfg.logos_dir, ignore_errors=True)


def sembrar_tareas(tareas, canales):
    """Tareas de muestra para ver las funciones nuevas sin panel ni grabación.

    Todas las pendientes caen lejos en el tiempo: el planificador está vivo en
    el banco y la que llegue a su hora intentaría grabar contra un panel que no
    existe.
    """
    ahora = time.time()
    c0, c1 = canales[0], canales[1]

    # Historial con bytes, para la estimación de tamaño de la ficha.
    for i, (estado, mb) in enumerate([("hecha", 420.0), ("hecha", 380.0),
                                      ("parcial", 90.0)]):
        ini = ahora - 86400 * (i + 2)
        t = tareas.crear(c0["stream_id"], c0["name"], c0["category_name"],
                         "Programa visto %d" % (i + 1), ini, ini + 3600)
        tareas.actualizar(t["id"], estado=estado, bytes=int(mb * 1e6),
                          empezo_ts=ini, termino_ts=ini + 3600)

    # Una serie diaria ya terminada, con su siguiente generada aquí mismo para
    # ver el indicador ↻ y el «Borra esta y termina la serie» sin esperar.
    madre = tareas.crear(c0["stream_id"], c0["name"], c0["category_name"],
                         "Telediario (serie)", ahora - 3600, ahora - 1800,
                         repetir="diaria")
    tareas.actualizar(madre["id"], estado="hecha", bytes=123456,
                      empezo_ts=ahora - 3600, termino_ts=ahora - 1800)
    sig = tareas.siguiente_de_la_serie(madre)
    tareas.actualizar(madre["id"], siguiente_id=sig["id"])

    # Márgenes propios, para ver el «+5 / +15 min» en la lista.
    manana = ahora + 86400
    tareas.crear(c1["stream_id"], c1["name"], c1["category_name"],
                 "Partido con prórroga", manana + 7200, manana + 10800,
                 margen_antes_s=300, margen_despues_s=900)

    # Dos pendientes que se solapan: para ver el aviso al crear una tercera
    # (con una conexión, cualquiera choca con las dos).
    tarde = ahora + 3 * 86400
    tareas.crear(c1["stream_id"], c1["name"], c1["category_name"],
                 "Solapada A", tarde, tarde + 3600)
    tareas.crear(c0["stream_id"], c0["name"], c0["category_name"],
                 "Solapada B", tarde + 1800, tarde + 5400)


def montar(datos, usuario=USUARIO, clave=CLAVE, sembrar=True):
    """Todas las piezas sobre una carpeta de datos, sin servidor ni hilos.

    Devuelve (config, deps, planificador). `deps` es el diccionario que espera
    `Servidor`; el planificador viene parado: que lo arranque quien lo necesite.
    """
    cfg = Config(datos)
    log = configurar(cfg.registro_path)
    if sembrar:
        limpiar_datos(cfg)
    cfg.set("admin", {"usuario": usuario, **seguridad.hashear_contrasena(clave)})
    cfg.guardar()

    sesiones = Sesiones(cfg.sesiones_path)
    salud = Salud(cfg.salud_path, log)
    favoritos = Favoritos(cfg.favoritos_path)
    catalogo = Catalogo(cfg, log, salud=salud)
    canales = catalogo_falso()
    catalogo._indexar(canales)
    catalogo._guardar(canales)
    epg = EPG(cfg, log, catalogo=catalogo, salud=salud)
    if sembrar:
        parrilla(cfg, canales[0]["stream_id"])
    tareas = AlmacenTareas(cfg.tareas_path, log, cfg)
    if sembrar:
        sembrar_tareas(tareas, canales)
        for c in canales[:3]:
            if not favoritos.es(c["stream_id"]):
                favoritos.alternar(c["stream_id"])

    plan = Planificador(cfg, tareas, catalogo, log, salud=salud)
    deps = {
        "config": cfg, "sesiones": sesiones, "catalogo": catalogo, "epg": epg,
        "tareas": tareas, "planificador": plan, "salud": salud,
        "favoritos": favoritos, "logos": Logos(cfg.logos_dir, cfg, log),
        "descargas": GestorDescargas(cfg, log),
        "reproductor": Preparador(cfg.player_dir, log),
        "directo": ServicioDirecto(),
        "log": log,
    }
    return cfg, deps, plan


def main():
    puerto = int(sys.argv[1]) if len(sys.argv) > 1 else 8902
    datos = os.path.join(AQUI, "grabado", "banco")
    cfg, deps, plan = montar(datos)
    plan.start()

    servidor = Servidor("127.0.0.1", puerto, deps)
    print(f"\n   http://127.0.0.1:{puerto}   ·   {USUARIO} / {CLAVE}")
    print(f"   canal con parrilla: /canal/{1001}")
    print("   Ctrl+C para parar\n")
    try:
        servidor.arrancar()
    except KeyboardInterrupt:
        pass
    finally:
        plan.parar()


if __name__ == "__main__":
    main()
