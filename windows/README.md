# Piedrasonic para Windows

Manual de la versión de escritorio. Presentación y capturas: [README general](../README.md).
La otra versión, la que graba en un servidor, está en [`web/`](../web/README.md).

## Instalación

1. Descargar `piedrasonic-windows-x64.exe` desde
   **[Releases](https://github.com/jaimealekos/piedrasonic/releases/latest)**.
2. Abrirlo. Cada arranque tarda unos segundos, porque extrae VLC en una carpeta
   temporal que se borra al cerrar.

Para conservar la cuenta y los favoritos de la 0.3, copiar el `.exe` en la carpeta
donde está su `config.json`.

Windows 10/11 de 64 bits. El binario no está firmado; SmartScreen mostrará un
aviso en el primer arranque (*Más información* → *Ejecutar de todas formas*).

## Uso

La primera ejecución solicita la URL del panel Xtream Codes, el usuario y la
contraseña; la cuenta se valida contra el panel antes de guardarse.

- Un clic en un canal lo reproduce. El buscador filtra por nombre y el botón
  *Actualizar* vuelve a pedir el catálogo al panel.
- **★** añade o quita el canal de *Favoritos*. En esa vista se crean grupos y se
  mueven canales entre ellos; el orden de los grupos se cambia arrastrando.
- **Catch-up** abre el cuadrante del archivo del canal: días en columnas y 24
  horas en filas. Un clic en una hora reproduce ese momento con una caché local
  progresiva (el buffer se ajusta en Ajustes; 5 minutos por defecto); el hover
  muestra la celda con su día y hora. **Modo descarga** activa la selección de
  una franja (dos clics, o inicio y fin exactos en `dd/mm HH:MM`, mínimo 1
  minuto) y **Guardar vídeo…** descarga los segmentos en paralelo, parando el
  vídeo para no abrir dos conexiones. Poner otro canal cancela la descarga.
- **●** inicia o detiene la grabación del canal en curso; el fichero queda en
  la carpeta de grabaciones.
- **Exportar M3U** genera una lista con los canales visibles (o con todos) para
  otros reproductores.

| Tecla | Función |
|-------|---------|
| `F11` o doble clic en el vídeo | Pantalla completa (`Esc` para salir) |
| `L` | Solo el vídeo (oculta las listas) |
| `M` | Silencio |
| `A` | Ventana siempre encima |
| `S` | Captura del fotograma al Escritorio |
| `F5` | Vuelve a pedir la lista de canales |

La configuración, los favoritos y las últimas listas se guardan en
`%LOCALAPPDATA%\piedrasonic`, y las grabaciones en `Vídeos\Piedrasonic`. Si junto
al ejecutable hay un `config.json` y se puede escribir ahí, se guarda todo en esa
carpeta (modo portátil).

## Compilación

Requisitos: Python 3.12 y VLC 3 de 64 bits. El VLC puede estar instalado o
descomprimido en `vendor\vlc` (debe quedar `vendor\vlc\libvlc.dll`); también se
puede indicar la carpeta con `PIEDRASONIC_VLC_DIR`. Las órdenes se lanzan desde
esta carpeta, `windows/`.

```bash
pip install -r requirements.txt
pythonw iptv_player.pyw
```

Para generar el `.exe` (en PowerShell):

```powershell
pip install pyinstaller==6.22.2
$env:PIEDRASONIC_UNICO = '1'
pyinstaller piedrasonic.spec
```

El resultado es `dist\piedrasonic.exe`. Sin esa variable sale la carpeta
`dist\piedrasonic`, que arranca más rápido. El workflow de GitHub compila y publica
el `.exe` al subir una etiqueta `vX.Y.Z`.
Diseño interno: [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md). Pruebas:
[pruebas/LEEME.md](pruebas/LEEME.md).

## Licencia

[MIT](../LICENSE). Incluye VLC (VideoLAN), con licencia LGPL 2.1+ / GPL 2+; el
texto va dentro del ejecutable y su código está en
[videolan.org](https://www.videolan.org/vlc/download-sources.html).
