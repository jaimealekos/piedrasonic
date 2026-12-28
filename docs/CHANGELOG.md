# Registro de cambios

## 1.0.0

El repositorio reúne dos versiones, cada una en su carpeta: `windows/` y `web/`.

### Windows

- **Un solo archivo**: se descarga `piedrasonic-windows-x64.exe` y se abre. Ya
  no hay carpeta que descomprimir.
- **Arranque sin saltos**: la ventana aparece ya terminada y nada cambia de sitio
  mientras se carga la lista.
- **Grabaciones más seguras**: si la grabación se queda parada, el programa avisa
  en vez de seguir como si grabara. Ahora van a `Vídeos\Piedrasonic`.
- **Descargas de catch-up completas**: una descarga que llega cortada se reintenta
  o avisa; ya no se da por buena.
- **Datos a salvo**: un corte mientras se guarda la configuración ya no la
  estropea, y una carga a medias no sustituye a la última lista buena.
- **Cierre sin cuelgues** y logotipo nuevo.

### Web

- Primera versión publicada.

## Versiones antiguas

Solo Windows. Se quedan como referencia y no reciben correcciones.

- **0.3.0** (2026-12-17): caché local de catch-up y franja exacta por fechas.
- **0.2.0** (2026-12-11).
- **0.1.0** (2026-09-24).
