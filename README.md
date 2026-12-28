<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/wordmark-dark.svg">
    <img alt="Piedrasonic" src="docs/assets/wordmark.svg" width="588">
  </picture>
</h1>

<p align="center">
  <a href="docs/CHANGELOG.md"><img alt="Versión" src="https://img.shields.io/github/v/release/jaimealekos/piedrasonic"></a>
  <a href="LICENSE"><img alt="Licencia: MIT" src="https://img.shields.io/badge/license-MIT-green"></a>
  <img alt="Plataforma: Windows y web" src="https://img.shields.io/badge/platform-Windows%20%7C%20web-lightgrey">
  <img alt="Python" src="https://img.shields.io/badge/Python-3-3776ab">
</p>

<p align="center"><strong><!-- SINOPSIS_PROGRAMA -->Reproductor y grabador de IPTV sobre el protocolo Xtream Codes<!-- /SINOPSIS_PROGRAMA --></strong></p>

<p align="center"><!-- DESARROLLO_PROGRAMA -->Incluye guía de programación, favoritos por grupos y posibilidad de ver<br>o descargar emisiones pasadas, si el servicio&nbsp;las&nbsp;guarda.<!-- /DESARROLLO_PROGRAMA --></p>

<p align="center"><a href="https://github.com/jaimealekos/piedrasonic/releases/latest"><strong>Descargar para Windows</strong></a>: un solo <code>.exe</code>, que se abre directamente.<br><a href="web/README.md"><strong>Instalar la versión web</strong></a>: para un NAS, un VPS o&nbsp;cualquier&nbsp;Linux.</p>

![Un canal en directo en la versión de Windows](docs/screenshots/01-live.png)

## Dos versiones

Son dos programas independientes. Se puede usar uno sin el otro.

| | Windows | Web |
|---|---|---|
| Para qué | ver la televisión en el ordenador | grabar en un equipo encendido siempre y manejarlo desde el navegador |
| Directo | dentro de la ventana, con VLC incluido | lo abre en el VLC del equipo desde el que se entra |
| Grabación | del canal que se está viendo | programada, por la guía o por la hora |
| Emisiones pasadas | se ven y se descargan | se descargan |
| Funciona en | Windows 10 y 11 de 64 bits | Linux, con Python 3.8 y ffmpeg, o Docker |
| Carpeta y manual | [`windows/`](windows/README.md) | [`web/`](web/README.md) |

Ninguna de las dos incluye canales: usan los de la cuenta Xtream Codes que se configure.

## Funciones

**Windows**

- **Lista de canales** por categorías, con buscador, programa en emisión y siguiente.
- **Favoritos** en grupos, que se reordenan arrastrando.
- **Catch-up**: cuadrante de días y horas. Un clic reproduce ese momento; dos marcan una franja para guardarla en un `.ts`.
- **Grabación** del canal en curso. Si la emisión se corta, reconecta y sigue.
- **Exportación** de la lista a M3U.

**Web**

- **Grabaciones programadas** desde la guía o con día y hora, sueltas o en serie. Si la emisión se corta, sigue en el mismo fichero.
- **Reproductor** de lo grabado en el navegador, en dos calidades, sin tocar el original.
- **Directo en VLC** con un enlace que no lleva la contraseña del servicio y caduca a las 12 horas.
- **Catch-up**: descarga al servidor o al equipo desde el que se entra.

| Windows: favoritos por grupos | Windows: descarga de catch-up |
|---|---|
| ![Favoritos por grupos en Windows](docs/screenshots/02-favourites.png) | ![Franja de catch-up marcada en Windows](docs/screenshots/03-catch-up.png) |
| **Web: guía y grabación** | **Web: reproductor de grabaciones** |
| ![Ficha de un canal en la web](docs/screenshots/04-web-guide.png) | ![Una grabación en el navegador](docs/screenshots/05-web-player.png) |

## Privacidad

Las dos versiones se conectan al servicio Xtream Codes configurado. La web se conecta además a los servidores de los logotipos que indique ese servicio y, si se configura, a la dirección de avisos. La contraseña del servicio se guarda sin cifrar en el equipo, porque hace falta para reconectar.

## Licencia

[MIT](LICENSE). La versión de Windows incluye VLC (LGPL 2.1+ / GPL 2+) y la web, la letra Source Sans 3 (SIL OFL 1.1). Las imágenes de las capturas son de «Earth from Orbit 2014», de la NASA.
