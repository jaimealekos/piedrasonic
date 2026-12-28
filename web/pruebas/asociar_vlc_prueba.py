"""Pruebas del módulo `asociar-vlc`.

Sin red: comprueba las constantes y el contenido del `.reg` que asocia `vlc://`
con VLC en Windows y, si hay `pwsh`, ejecuta el manejador contra un VLC falso.

    python3 pruebas/asociar_vlc_prueba.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from psr import asociar_vlc  # noqa

ESPERA_VLC_S = 2

mal = []


def comprueba(que, condicion, detalle=""):
    print("   %-58s %s%s" % (que, "bien" if condicion else "MAL",
                             "" if condicion else "  <- " + str(detalle)[:180]))
    if not condicion:
        mal.append(que)


def _lanza_manejador(enlace, con_vlc=True):
    """Ejecuta el manejador con `pwsh` y un VLC falso; devuelve lo que recibe.

    `None` si VLC no llega a lanzarse.
    """
    with tempfile.TemporaryDirectory() as carpeta:
        # Con espacio y paréntesis, como la ruta real que falló.
        programas = os.path.join(carpeta, "Program Files (x86)")
        recibido = os.path.join(carpeta, "recibido")
        os.makedirs(os.path.join(programas, "VideoLAN", "VLC"))
        if con_vlc:
            vlc = os.path.join(programas, "VideoLAN", "VLC", "vlc.exe")
            with open(vlc, "w", encoding="utf-8") as f:
                f.write('#!/bin/sh\nprintf "%s|" "$@" > "$RECIBIDO.tmp"\n'
                        'mv "$RECIBIDO.tmp" "$RECIBIDO"\n')
            os.chmod(vlc, 0o755)
        entorno = dict(os.environ, RECIBIDO=recibido)
        entorno.pop("ProgramFiles", None)
        entorno["ProgramFiles(x86)"] = programas
        subprocess.run(["pwsh", "-NoProfile", "-Command",
                        asociar_vlc.CODIGO_MANEJADOR + " #", enlace],
                       env=entorno, cwd=carpeta, capture_output=True, timeout=60)
        limite = time.time() + ESPERA_VLC_S
        while time.time() < limite:
            if os.path.exists(recibido):
                with open(recibido, encoding="utf-8") as f:
                    return f.read()
            time.sleep(0.05)
        # Una orden colada en el enlace dejaría este fichero.
        return "COLADO" if os.path.exists(os.path.join(carpeta, "colado")) else None


def corre():
    # 1. constantes publicas
    comprueba("1a: RUTA exacta",
              asociar_vlc.RUTA == "/vlc/asociar.reg", asociar_vlc.RUTA)
    comprueba("1b: NOMBRE_FICHERO exacto",
              asociar_vlc.NOMBRE_FICHERO == "asociar-vlc-windows.reg",
              asociar_vlc.NOMBRE_FICHERO)
    comprueba("1c: TIPO_CONTENIDO exacto",
              asociar_vlc.TIPO_CONTENIDO == "application/x-ms-reg",
              asociar_vlc.TIPO_CONTENIDO)

    datos = asociar_vlc.contenido_registro()

    # 2. bytes ASCII con solo CRLF y final CRLF
    comprueba("2a: devuelve bytes", isinstance(datos, bytes), type(datos))
    texto = datos.decode("ascii")
    comprueba("2b: es ASCII descodificable", isinstance(texto, str))
    comprueba("2c: empieza por la cabecera y CRLF",
              datos.startswith(b"Windows Registry Editor Version 5.00\r\n"),
              repr(datos[:50]))
    comprueba("2d: termina en CRLF", datos.endswith(b"\r\n"), repr(datos[-10:]))
    comprueba("2e: no hay LF suelto ni CR suelto",
              b"\n" not in datos.replace(b"\r\n", b"")
              and b"\r" not in datos.replace(b"\r\n", b""), repr(datos))
    comprueba("2f: no lleva BOM",
              not datos.startswith(b"\xef\xbb\xbf"), repr(datos[:5]))

    # 3. clave por usuario y protocolo
    comprueba("3a: clave HKEY_CURRENT_USER",
              r"[HKEY_CURRENT_USER\Software\Classes\vlc]" in texto)
    comprueba("3b: no contiene HKEY_CLASSES_ROOT",
              "HKEY_CLASSES_ROOT" not in texto)
    comprueba("3c: URL Protocol vacio",
              r'"URL Protocol"=""' in texto)
    comprueba("3d: URL:VLC Protocol",
              r'@="URL:VLC Protocol"' in texto)

    # 4. orden del manejador
    orden = asociar_vlc.ORDEN_MANEJADOR
    linea = texto.split("\\command]\r\n@=\"", 1)[1].rstrip("\r\n")[:-1]
    comprueba("4a: el escapado .reg devuelve la orden exacta",
              re.sub(r"\\(.)", r"\1", linea) == orden, linea[:180])
    comprueba("4b: el único % es el de %1 (Windows se come los demás)",
              orden.count("%") == 1 and orden.endswith(' #" "%1"'), orden[-40:])
    comprueba("4c: el código no lleva comillas dobles",
              '"' not in asociar_vlc.CODIGO_MANEJADOR)
    comprueba("4d: busca VLC donde lo registró su instalador",
              r"HKLM:\SOFTWARE\VideoLAN\VLC" in orden
              and r"HKLM:\SOFTWARE\WOW6432Node\VideoLAN\VLC" in orden)

    # 5. sin credenciales
    comprueba("5a: no lleva credenciales ni datos del panel",
              "usuario-panel" not in texto and "clave-panel-secreta" not in texto
              and "contrasena" not in texto.lower(), "")

    # 6. el manejador, ejecutado de verdad
    if shutil.which("pwsh"):
        destino = "http://servidor:8901/ver/aB-9_x"
        for caso, enlace, esperado in (
                ("6a: enlace tal cual", "vlc://" + destino, destino + "|"),
                ("6b: enlace como lo deja el navegador",
                 "vlc://http//servidor:8901/ver/aB-9_x", destino + "|"),
                ("6c: https con consulta y %", "vlc://https//h/a?b=1&c=%20d",
                 "https://h/a?b=1&c=%20d|"),
                ("6d: no cuela órdenes", "vlc://http//h/;New-Item colado", None),
                ("6e: no cuela opciones de VLC", "vlc://http//h/a --intf=x", None),
                ("6f: rechaza lo que no es http(s)", "vlc://file:///c:/x", None)):
            recibido = _lanza_manejador(enlace)
            comprueba(caso, recibido == esperado, recibido)
        comprueba("6g: sin VLC no lanza nada",
                  _lanza_manejador("vlc://" + destino, con_vlc=False) is None)
    else:
        print("   6: OMITIDO, no hay pwsh para ejecutar el manejador")

    if mal:
        print("\n   MAL: %d comprobaciones -> %s" % (len(mal), ", ".join(mal)))
        return False
    print("\n   BIEN: asociar-vlc")
    return True


if __name__ == "__main__":
    sys.exit(0 if corre() else 1)
