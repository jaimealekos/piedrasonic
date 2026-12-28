"""Arranque de Piedrasonic-web.

    python3 recorder.py [--datos ./datos] [--puerto 8901] [--host 0.0.0.0]

Lo que hace, por orden:

    1. Lee los argumentos y resuelve la carpeta de datos. Si no se puede escribir
       en ella, se queja y se va: mejor eso que descubrirlo en la primera
       grabación, tres días después y de noche.
    2. Monta el log (`psr.registro`) y carga `config.json` (`psr.config`).
    3. Comprueba que hay `ffmpeg` en el PATH. Si no, lo dice con todas las letras
       y sigue arrancando: la web tiene que poder abrirse para configurar cosas
       aunque todavía no se pueda grabar.
    4. Construye catálogo, EPG, almacén de tareas y planificador, y arranca el
       hilo del planificador, que lo primero que hace es RECUPERAR las tareas que
       quedaron a medias.
    5. Levanta el servidor web y se queda ahí.
    6. Al recibir SIGTERM o SIGINT: cierra el servidor, para las grabaciones en
       curso como es debido (SIGTERM al ffmpeg, esperar, cerrar el fichero) y
       guarda el estado. Nada de dejar un .ts a medio escribir sin apuntar.

Sin dependencias: Python 3.8 o superior y `ffmpeg` en el PATH.
"""

import argparse
import shutil
import signal
import sys
import threading
from pathlib import Path

from psr import NOMBRE_APP
from psr.catalogo import Catalogo
from psr.catchup_descargas import GestorDescargas
from psr.config import Config
from psr.directo import ServicioDirecto
from psr.epg import EPG
from psr.favoritos import Favoritos
from psr.logos import Logos
from psr.planificador import Planificador
from psr.registro import configurar
from psr.reproductor import Preparador
from psr.salud import Salud
from psr.seguridad import Sesiones
from psr.tareas import AlmacenTareas
from psr.web.servidor import Servidor


def _ffmpeg_presente(log):
    exe = shutil.which("ffmpeg")
    if exe:
        log.info("ffmpeg encontrado: %s", exe)
        return True
    log.error("ffmpeg NO está en el PATH. Las grabaciones no funcionarán.")
    return False


def main():
    ap = argparse.ArgumentParser(description="Grabador IPTV sin pantalla")
    ap.add_argument("--datos", default="./datos", help="carpeta de datos (por defecto ./datos)")
    ap.add_argument("--puerto", type=int, default=None, help="puerto HTTP (por defecto el de config.json o 8901)")
    ap.add_argument("--host", default="0.0.0.0", help="interfaz de escucha (por defecto 0.0.0.0)")
    ap.add_argument("--grabaciones", default=None,
                    help="carpeta de grabaciones la primera vez (después se cambia en Opciones)")
    args = ap.parse_args()

    try:
        config = Config(args.datos)
    except OSError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)

    log = configurar(config.registro_path)
    log.info("%s arrancando", NOMBRE_APP)

    # `--grabaciones` solo pone el valor la primera vez, y luego manda lo que
    # diga Opciones. Existe por Docker: dentro del contenedor la carpeta buena
    # es /grabaciones, y sin esto el usuario tendría que ir a configurarla a
    # mano antes de poder grabar nada.
    if args.grabaciones and not config.get("carpeta_grabaciones"):
        config.set("carpeta_grabaciones", args.grabaciones)
        config.guardar()
        config.aplicar_carpeta_grabaciones()
    if getattr(config, "aviso_grabaciones", None):
        log.warning("%s", config.aviso_grabaciones)
    log.info("las grabaciones van a %s", config.grabaciones_dir)

    _ffmpeg_presente(log)

    sesiones = Sesiones(config.sesiones_path, duracion_dias=config.get("cookie_dias", 365))
    salud = Salud(config.salud_path, log)
    favoritos = Favoritos(config.favoritos_path)
    logos = Logos(config.logos_dir, config, log)
    catalogo = Catalogo(config, log, salud=salud)
    epg = EPG(config, log, catalogo=catalogo, salud=salud)
    tareas = AlmacenTareas(config.tareas_path, log, config)

    descargas = GestorDescargas(config, log)
    reproductor = Preparador(config.player_dir, log)
    directo = ServicioDirecto()
    planificador = Planificador(config, tareas, catalogo, log, salud=salud)
    planificador.start()

    deps = {
        "config": config,
        "sesiones": sesiones,
        "catalogo": catalogo,
        "epg": epg,
        "tareas": tareas,
        "planificador": planificador,
        "salud": salud,
        "favoritos": favoritos,
        "logos": logos,
        "descargas": descargas,
        "reproductor": reproductor,
        "directo": directo,
        "log": log,
    }

    # Refrescar catálogo y EPG en segundo plano si hay cuenta del panel.
    p = config.datos_panel()
    if p["url"] and p["usuario"] and p["contrasena"]:
        catalogo.refrescar()
        epg.refrescar_xmltv()

    puerto = args.puerto if args.puerto else config.get("puerto", 8901)
    servidor = Servidor(args.host, puerto, deps)

    def _apagar(signum, frame):
        log.info("señal %s recibida, cerrando…", signum)
        catalogo.parar()
        descargas.cancelar()
        reproductor.parar()
        planificador.parar()
        servidor.parar()

    signal.signal(signal.SIGTERM, _apagar)
    signal.signal(signal.SIGINT, _apagar)

    try:
        servidor.arrancar()
    finally:
        planificador.parar()
        planificador.join(timeout=15)
        log.info("%s detenido", NOMBRE_APP)


if __name__ == "__main__":
    main()
