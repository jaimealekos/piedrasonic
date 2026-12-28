# Arquitectura — Piedrasonic

Reproductor de IPTV para Windows sobre el protocolo **Xtream Codes**, con VLC
embebido de 64 bits: canales en directo, guía (EPG), favoritos, catch-up,
grabación y exportación M3U.

## 1. Visión general

La aplicación es una única ventana (CustomTkinter) con tres zonas: la columna de
categorías, la lista de canales y, a la derecha, el vídeo. Un clic en un canal lo
reproduce. Todo el estado de la cuenta (servidor, usuario, contraseña, favoritos,
preferencias) vive en `config.json`, fuera del código.

El flujo de arranque, en orden:

1. `settings.py` carga `config.json` (o pide la cuenta si es el primer arranque).
2. `xtream.py` se autentica contra el panel y pide la lista de canales por
   categorías, que se van pintando según llegan.
3. Al elegir un canal, `player.py` lo abre en el VLC embebido por HLS.

## 2. Módulos

| Módulo | Nivel | Responsabilidad |
|---|---|---|
| `iptv_player.pyw` | normal | Aplicación completa: ventana, listas, favoritos, cuadrante, caché y descarga de catch-up, atajos (~3500 líneas). |
| `xtream.py` | normal | Cliente del protocolo Xtream Codes (autenticación, listas, EPG, catch-up y hora del panel). |
| `player.py` | normal | Reproductor VLC embebido, grabación y capas del panel de descarga. |
| `catchup.py` | trivial | Días, horas, disponibilidad, rango exacto y franja del archivo de catch-up. |
| `descarga.py` | normal | Descarga HLS por segmentos en paralelo, sin reproducir. |
| `cache_catchup.py` | normal | Caché local progresiva del catch-up: trozos HLS concatenados en un TS temporal que crece. |
| `settings.py` | normal | Cuenta del usuario y rutas de datos; carga y guarda `config.json`. |
| `theme.py` | trivial | Colores y tipografías. |
| `titulo_animado.py` | normal | Animación del título al entrar el ratón en la tele: pone encima los fotogramas de `marcas/titulo.webp`. |
| `registro.py` | trivial | Cuaderno CSV de conexiones para diagnóstico. |

## 3. Decisiones y trampas

Las razones detrás del código, que no se deducen leyéndolo:

- **VLC de 64 bits dentro del `.exe`**, que lo usa antes que el instalado: muchos
  PCs tienen el VLC de 32 bits y un proceso de 64 no puede cargar esa `libvlc.dll`.
  Ejecutando desde el código se busca en `PIEDRASONIC_VLC_DIR`, luego en
  `vendor\vlc` y por último el instalado, siempre que sea de 64 bits.
- **Vídeo siempre por `.m3u8` (HLS), nunca `.ts`**: en algunos paneles la variante
  `.ts` redirige a un dominio de abuso que resuelve a `127.0.0.1`; el `.m3u8` va al
  origen. `xtream.py` compara a dónde acaba cada variante y se queda con HLS.
- **La lista se pide por categorías y se pinta según llega** (goteo): el catálogo
  entero de una vez puede tardar minutos o no responder; por categorías responde en
  segundos. Se guardan las últimas listas y rotan.
- **El panel no habla HTTP correcto**: devuelve códigos atípicos (512 con JSON
  bueno, 404 vacío, 200 con texto en vez de JSON) y campos numéricos como cadenas
  (`auth` puede llegar como `"0"`). Por eso `xtream.py` **lee siempre el cuerpo** y
  el código de estado solo decide cuando el cuerpo viene vacío.
- **Regla de hilos Tk/VLC** (crítica): ningún hilo que no sea el de Tk toca los
  widgets (todo va por `after`), y el hilo de Tk nunca llama a nada de VLC que pueda
  bloquear. Las dos cosas causaron cuelgues totales de la aplicación.
- **Grabación**: al relanzar se usa `--sout-keep` + `set_media(None)`, nunca
  `stop()`, que trunca el fichero.
- **Catch-up en la hora del panel**: el timeshift se pide con la hora local
  del panel (`server_info.time_now` frente a `timestamp_now`), no con la del
  PC. El cuadrante se sigue mostrando en hora local.
- **Cuadrante de catch-up**: días en columnas y 24 horas en filas; un clic
  reproduce ese momento, el hover pinta la celda con su día y hora, y con
  «Modo descarga» se marcan inicio y fin (dos clics, o fecha y hora exactas en
  `dd/mm HH:MM`, mínimo 1 minuto) para bajar la franja. La hora en curso se
  corta en el minuto actual, nunca en el futuro.
- **Caché del catch-up**: `cache_catchup.py` baja la franja por trozos de
  `buffer_min` minutos con `descarga_hls` y los añade a un `cache.ts` temporal
  que crece; el reproductor lo abre como VOD (`live=False`). El primer trozo es
  el buffer (configurable en Ajustes, 1..30 minutos, 5 por defecto); los
  siguientes se piden solo cuando la posición de reproducción se acerca, de
  modo que el adelanto no pasa de dos trozos. Si el primer trozo falla, la app
  avisa y cae al timeshift directo con un margen; si falla más tarde, avisa y
  suelta la caché. La franja llega hasta el momento de pedirla y los
  temporales se borran al cancelar o cerrar.
- **Descarga en paralelo**: `descarga.py` pide la lista HLS y sus segmentos
  TS con varios hilos, escribe en orden en un `.part` y lo renombra al
  acabar; se para el vídeo para no abrir dos conexiones. Rechaza AES-128 y
  fMP4, y no deja fichero a medias.

## 4. Configuración

Todo en `config.json`, junto al ejecutable (o en `%LOCALAPPDATA%\piedrasonic`
si ahí no se puede escribir), con valores por defecto documentados en
`settings.py`:

- **Cuenta Xtream**: servidor, usuario y contraseña. Se guardan **en texto claro**
  a propósito: así la configuración se lleva a otro ordenador copiando la
  carpeta. `config.json` no se versiona.
- **Preferencias**: favoritos y sus grupos, última lista, geometría de ventana,
  volumen y silencio, categorías ocultas y buffer del catch-up
  (`catchup_buffer_min`, 1..30 minutos, 5 por defecto).

## 5. Build

`pyinstaller piedrasonic.spec` produce la **carpeta** `dist\piedrasonic\`, que arranca
al instante. Con `PIEDRASONIC_UNICO=1` sale un solo `dist\piedrasonic.exe`, el que se
publica: extrae VLC en un temporal en cada arranque y lo borra al cerrar.
Necesita el VLC de 64 bits en `vendor\vlc`. El workflow de GitHub compila y sube el
`.exe` al etiquetar una versión (`git tag vX.Y.Z && git push origin vX.Y.Z`).
