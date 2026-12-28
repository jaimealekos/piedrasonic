# Piedrasonic para la web

Manual de la versión para Linux, NAS y VPS. Presentación y capturas: [README general](../README.md).
La otra versión, el reproductor de escritorio, está en [`windows/`](../windows/README.md).

## Funciones

- Se entra por web. La primera vez pide crear usuario y contraseña de
  administración; después recuerda la sesión.
- **Ver la TV en directo**: en la ficha de cada canal, tarjeta **Ver en
  directo** con **Abrir en VLC**, **Copiar enlace** y **Descargar lista .m3u**.
  El enlace `/ver/<token>` de nuestra app no lleva el usuario ni la contraseña
  del panel, caduca a las 12 h y redirige al flujo real del panel.
- Lista de canales por grupos, con buscador y con la programación de cada uno si
  el servidor la sirve.
- Tareas: **grabar del día *dd/mm/aaaa* a las *hh:mm* hasta el día *dd/mm/aaaa* a
  las *hh:mm***. Pinchando un programa de la parrilla, el formulario se rellena
  solo.
- Opción de mover la grabación a otra carpeta al terminar.
- Sección de tareas programadas, para editarlas o borrarlas.
- Catch-up: descarga emisiones pasadas de los canales que tienen archivo a un
  único `.ts` en la carpeta de grabaciones.
- Reproductor online: las grabaciones terminadas se pueden ver en el navegador
  desde **Grabaciones** con el botón **Ver**, sin tocar el original.
- Graba **en el formato en que viaja el canal**, sin recodificar. Si el canal se
  cae, reconecta y **sigue en el mismo fichero**, que luego se ve del tirón.

## Requisitos

- Python **3.8 o superior**. Sin dependencias: solo biblioteca estándar.
- **ffmpeg** en el `PATH`.

## Uso

Desde esta carpeta, `web/`:

```bash
python3 recorder.py --datos ./datos --puerto 8901
```

Y abrir `http://<la-máquina>:8901`. También hay unidad de systemd en `systemd/` e
imagen Docker en `docker/`. El menú va arriba: Canales, Programas,
Tareas, Grabaciones, Catch-up y Opciones (en el móvil, abajo). El botón de la
luna o el sol alterna entre modo día y modo noche; cada navegador recuerda el
suyo.

La letra es [Source Sans 3](https://github.com/adobe-fonts/source-sans), con
licencia SIL OFL 1.1; va dentro del programa (`psr/web/estatico/fuentes/`).

## Ver en directo (VLC)

La ficha de cada canal abre con la tarjeta **Ver en directo**:

- **Abrir en VLC** usa el protocolo `vlc://` con el enlace de nuestra app; si
  VLC está instalado y el protocolo está asociado en el equipo del usuario, lo
  abre directamente.
- **Asociar `vlc://` en Windows**: Windows no trae asociado ese protocolo. Si
  al pulsar **Abrir en VLC** no se abre nada (la ventana sigue enfocada a los
  1,4 s), la ficha ofrece **Asociar vlc:// en Windows**. Descarga `asociar-vlc-windows.reg` (ruta
  `/vlc/asociar.reg`, con sesión): se abre una vez, se acepta el aviso de
  Windows y registra el manejador solo para el usuario actual, sin
  administrador ni tocar el registro el navegador. El manejador
  (PowerShell) busca VLC donde lo registró su instalador y, si no, en las dos
  carpetas de programas; recompone el enlace y solo acepta http(s). Si no
  encuentra VLC, lo dice en un aviso.
- **iPad y iPhone**: hace falta la app VLC (App Store). La web cambia el enlace
  por `vlc-x-callback://x-callback-url/stream?url=...`, el propio de VLC para
  iOS; si no se abre, la ficha enseña el acceso a la App Store.
- **Descargar lista .m3u** guarda una lista que apunta a `/ver/<token>`.
- **Copiar enlace** copia la URL para pegarla en VLC o en cualquier reproductor
  externo (sin JavaScript, el campo se puede seleccionar y copiar a mano).

`/ver/<token>` no pide sesión ni CSRF: el token es la credencial, caduca a las
12 h y vive en memoria (reiniciar el programa invalida los enlaces abiertos).
Redirige (302) al flujo `live` real del panel usando los datos configurados en
Opciones; por tanto el
reproductor externo necesita alcanzar el panel. El HTML de la ficha y la lista
`.m3u` no contienen el usuario ni la contraseña del panel. Si no hay cuenta del
panel configurada, la ficha muestra un aviso con enlace a Opciones.

No se reproduce el directo dentro del navegador: esta fase delega en VLC u otro
reproductor externo.

## Catch-up

La entrada **Catch-up** de la barra (`/catchup`) sirve para descargar emisiones
pasadas. Se elige un canal con archivo (el panel lo marca con `tv_archive == "1"`),
se ve un cuadrante de días × horas y se pinchan el inicio y el fin de la franja.
La descarga baja los segmentos HLS en paralelo y los une en un único `.ts`. Hay
dos destinos:

- **Descargar al servidor** lo deja en la carpeta de grabaciones.
- **Descargar en este equipo** se lo manda al navegador según llega del panel,
  sin guardar nada en el servidor. Si se corta a medias, el navegador la da por
  fallida y hay que empezar de nuevo: no se puede reanudar.

El fichero se llama
`<canal> - <AAAAMMDD-HHMM> a <AAAAMMDD-HHMM>.ts`. Lo descargado al servidor aparece en
**Grabaciones** y el resultado ofrece siempre las tres opciones de descarga:
`1 · Descargar original`, `2 · Comprimir a baja calidad` y
`3 · Comprimir a media calidad`.

- Solo se ofrecen canales con archivo y horas dentro de su ventana
  `tv_archive_duration` (por defecto 5 días, máximo 7).
- Hay una descarga a la vez; la página muestra porcentaje, segmentos, hilos,
  velocidad total y por hilo, tiempo restante, y permite cancelar. Si ya hay una
  en curso, se rechaza otra.
- No recodifica ni remuxea: concatena MPEG-TS (para MP4 hay que convertir el
  `.ts` después con ffmpeg). Rechaza AES-128, fMP4 y rangos de bytes.
- No para las grabaciones en curso ni hace cola de descargas. Usa la cuenta del
  panel configurada en Opciones.

## Reproductor online

En **Grabaciones**, cada vídeo terminado (`.ts`, `.mkv` o `.mp4`) tiene un
enlace **Ver** que abre `/grabaciones/ver?f=<ruta relativa>`, un reproductor HTML5
con controles nativos que funciona en escritorio y móvil y sin JavaScript.

La primera vez, la grabación se recomprime en segundo plano a uno de dos MP4
con `faststart` en una caché dentro de `datos/player/`, sin modificar ni borrar
el original:

- **Baja** (`v2-<clave>.mp4`): H.264 `libx264` preset `ultrafast`, máximo 720p
  de alto, 900 kbps de vídeo (maxrate 1100k, bufsize 2200k) y AAC 96k estéreo;
  ~429 MiB/h medidos en una hora real.
- **Media** (`media-v1-<clave>.mp4`): H.264 `libx264` preset `superfast`,
  máximo 1080p de alto, 2500 kbps de vídeo (maxrate 3000k, bufsize 6000k) y
  AAC 128k estéreo; ~1,12 GiB/h medidos en 30 s.

La página permite ver en Baja o Media, muestra el progreso de preparación y se
actualiza sola; cuando está lista reproduce el MP4 con `Range` para poder
buscar por la línea de tiempo. Si la preparación falla, se muestra el motivo y
un botón **Reintentar**.

Siempre hay tres opciones de descarga, tanto en el reproductor como en el
resultado de catch-up, en este orden: `1 · Descargar original`,
`2 · Comprimir a baja calidad` y `3 · Comprimir a media calidad`. Cuando una
calidad ya está lista, su opción descarga el MP4 correspondiente
(`/grabaciones/stream?f=...&calidad=baja|media&descargar=1`, como adjunto
`<origen> (baja|media).mp4`); sin `descargar=1`, esa ruta sirve el MP4 inline
con `Range`.

- No se reproducen `.part` (en grabación) ni `.srt`; las rutas se validan igual
  que en Grabaciones.
- Una sola preparación activa; las demás se encolan. La caché guarda hasta 8 GB
  y va borrando los MP4 más antiguos; los de prefijos anteriores se borran al
  arrancar.
- Si falta espacio libre, se avisa del motivo y se limpia el temporal.

## Configuración

Los datos (cuenta de administración, cuenta del panel IPTV, opciones, cachés y
log) van en la carpeta indicada con `--datos` (por defecto `./datos`). La
cuenta del panel, la carpeta de grabaciones y el resto de opciones se configuran
desde **Opciones** en la web. La caché del reproductor (`datos/player/`) es
desechable: si se borra se vuelve a generar al pedir **Ver**.

## Pruebas

Las pruebas están en `pruebas/` y se ejecutan de una en una con
`python3 pruebas/<fichero>.py`: comparten puertos fijos y canal falso. Las de
grabación necesitan `ffmpeg` en el `PATH` y tardan varios minutos.

## Aviso

La contraseña de tu servidor IPTV se guarda **en claro** en `datos/config.json`
(con permisos `0600`): hace falta el original para reconectar. Esa carpeta no se
versiona.

## Licencia

[MIT](../LICENSE).
