"""Asociación del protocolo `vlc://` con VLC en Windows.

Genera el archivo `.reg` por usuario (sin administrador) que registra
`HKEY_CURRENT_USER\\Software\\Classes\\vlc`. El manejador es una orden de
PowerShell que localiza VLC, recompone el enlace y lo abre.

Dos trampas al tocar el manejador:

- Windows interpreta los `%` de la orden como parámetros (`%1`) y se come los
  demás: `%ProgramFiles(x86)%` llega como `ProgramFiles(x86)`. El único `%`
  permitido es el de `%1`.
- El enlace lo puede escribir cualquier web. Va detrás de un `#` (comentario de
  PowerShell), nunca se ejecuta: se lee de la línea de órdenes y solo se acepta
  si es http(s) con caracteres de URL, sin espacios ni comillas.
"""

RUTA = "/vlc/asociar.reg"
NOMBRE_FICHERO = "asociar-vlc-windows.reg"
TIPO_CONTENIDO = "application/x-ms-reg"

# Sin comillas dobles ni `%`: va entre comillas dobles en la orden (`\x22` es la
# comilla y `\x25` el tanto por ciento). El navegador convierte
# `vlc://http://host` en `vlc://http//host`, de ahí el `:?`.
CODIGO_MANEJADOR = (
    r"$m=[regex]::Match([Environment]::CommandLine,"
    r"'vlc:/*(https?):?/+([\w.:/?&=~+,;@\-\[\]\x25]+)\x22?\s*$');"
    r"$d=@('HKLM:\SOFTWARE\VideoLAN\VLC','HKLM:\SOFTWARE\WOW6432Node\VideoLAN\VLC'"
    r"|ForEach-Object{(Get-ItemProperty $_ -ErrorAction SilentlyContinue).InstallDir});"
    r"$d+=@($env:ProgramFiles,${env:ProgramFiles(x86)}|Where-Object{$_}"
    r"|ForEach-Object{$_+'\VideoLAN\VLC'});"
    r"$v=$d|Where-Object{$_}|ForEach-Object{$_+'\vlc.exe'}"
    r"|Where-Object{Test-Path -LiteralPath $_}|Select-Object -First 1;"
    r"$e='';"
    r"if(-not $m.Success){$e='El enlace vlc:// no es valido.'}"
    r"elseif(-not $v){$e='No se encuentra VLC en este equipo. Instalalo desde videolan.org.'};"
    r"if($e){[void](New-Object -ComObject WScript.Shell).Popup($e,0,'Abrir en VLC',48)}"
    r"else{Start-Process -FilePath $v -ArgumentList "
    r"($m.Groups[1].Value+'://'+$m.Groups[2].Value)}"
)
ORDEN_MANEJADOR = ('powershell.exe -NoProfile -WindowStyle Hidden -Command "'
                   + CODIGO_MANEJADOR + ' #" "%1"')


def _cadena_reg(valor):
    """Escapa un texto como cadena entre comillas de un `.reg`."""
    return '"' + valor.replace("\\", "\\\\").replace('"', '\\"') + '"'


def contenido_registro():
    """Devuelve los bytes ASCII del `.reg` que asocia `vlc://` con VLC."""
    lineas = (
        r'Windows Registry Editor Version 5.00',
        r'',
        r'[HKEY_CURRENT_USER\Software\Classes\vlc]',
        r'@="URL:VLC Protocol"',
        r'"URL Protocol"=""',
        r'',
        r'[HKEY_CURRENT_USER\Software\Classes\vlc\shell\open\command]',
        '@=' + _cadena_reg(ORDEN_MANEJADOR),
    )
    return ("\r\n".join(lineas) + "\r\n").encode("ascii")
