"""El log.

`logging` de la biblioteca estándar: a `datos/registro.log` con
`RotatingFileHandler` (que no crezca sin fin en un NAS) y además a stdout, que es
donde lo lee Docker.

Regla: lo que se escriba tiene que servir para entender una grabación que salió
mal tres días después. O sea: cada corte, con hora y duración; cada relanzamiento
de ffmpeg, con el motivo; y el tamaño final del fichero.

Nunca la contraseña del panel, que va dentro de la URL del canal: se tapa antes
# de escribir cualquier URL.
"""

import logging
import logging.handlers
import sys


def configurar(ruta, nivel=logging.INFO):
    """Configura el log rotado y stdout, y devuelve el logger."""
    logger = logging.getLogger("piedrasonic-web")
    logger.setLevel(nivel)
    logger.handlers = []

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Fichero rotado por tamaño (10 MB, una copia de seguridad).
    fh = logging.handlers.RotatingFileHandler(
        ruta, maxBytes=10 * 1024 * 1024, backupCount=1, encoding="utf-8"
    )
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    # stdout, que es donde lo lee Docker/systemd.
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(fmt)
    logger.addHandler(ch)

    return logger


def tapar_contrasena(texto, contrasena):
    """Reemplaza la contraseña en URLs o textos antes de escribirlos al log."""
    if not contrasena:
        return texto
    return texto.replace(contrasena, "***")

