<p align="center">
  <img src="screenshots/banner.png" alt="piedrasonic" width="820">
</p>

<p align="center">
  <img alt="Windows" src="https://img.shields.io/badge/Windows-10%2F11-0a84ff">
  <img alt="Release" src="https://img.shields.io/github/v/release/jaimealekos/piedrasonic?color=f2c24c">
  <img alt="License" src="https://img.shields.io/badge/license-MIT-30d158">
</p>

Reproductor de IPTV para Windows sobre el protocolo **Xtream Codes**. El vídeo
se reproduce con VLC 3 de 64 bits embebido; no requiere una instalación aparte de
VLC ni de Python. El programa no incluye canales: reproduce los de la cuenta
Xtream configurada.

![M. LIGA DE CAMPEONES SAT](screenshots/principal.png)

## Funciones

- Catálogo de canales por categorías, EPG y actualización desde el panel.
- Favoritos con grupos; los grupos se reordenan arrastrando y los canales se
  mueven entre grupos.
- Catch-up/timeshift con cuadrante de días y horas, reproducción directa por
  hora y descarga de franjas en paralelo.
- Grabación del canal en curso con tolerancia a cortes y exportación M3U.
- Interfaz CustomTkinter con VLC embebido y controles superpuestos.

## Novedades de la 0.2

- **Cuadrante de catch-up** a pantalla completa: días y horas con el nombre
  completo del día; un clic reproduce ese momento y, al pasar el ratón, la
  celda se marca con su día y hora.
- **Modo descarga**: dos clics marcan la franja y **Guardar vídeo…** la baja en
  paralelo, sin reproducirla; el panel muestra porcentaje, barra, velocidad de
  cada hilo y tiempo restante.
- **Hora del panel**: el catch-up se pide en la hora del panel, no en la del
  PC (antes podía ir una hora desplazado).
- **Favoritos**: los grupos se pueden reordenar arrastrando.

![Cuadrante de catch-up con una franja de descarga marcada](screenshots/cuadrante.png)

## Instalación

1. Descargar `piedrasonic-windows-x64.zip` desde
   **[Releases](https://github.com/jaimealekos/piedrasonic/releases/latest)**.
2. Extraer el contenido en una carpeta local.
3. Ejecutar `piedrasonic.exe`.

Windows 10/11 de 64 bits. El binario no está firmado; SmartScreen mostrará un
aviso en el primer arranque (*Más información* → *Ejecutar de todas formas*).

## Uso

La primera ejecución solicita la URL del panel Xtream Codes, el usuario y la
contraseña; la cuenta se valida contra el panel antes de guardarse.

![Cuenta](screenshots/cuenta.png)

- Un clic en un canal lo reproduce. El buscador filtra por nombre y el botón
  *Actualizar* vuelve a pedir el catálogo al panel.
- **★** añade o quita el canal de *Favoritos*. En esa vista se crean grupos y se
  mueven canales entre ellos; el orden de los grupos se cambia arrastrando.
- **⟲ Catch-up** abre el cuadrante del archivo del canal: días en columnas y 24
  horas en filas. Un clic en una hora reproduce ese momento con una caché local
  progresiva (el buffer se ajusta en Ajustes; 5 minutos por defecto); el hover
  muestra la celda con su día y hora. **Modo descarga** activa la selección de
  una franja (dos clics, o inicio y fin exactos en `dd/mm HH:MM`, mínimo 1
  minuto) y **Guardar vídeo…** descarga los segmentos en paralelo, parando el
  vídeo para no abrir dos conexiones. Poner otro canal cancela la descarga.
- **●** inicia o detiene la grabación del canal en curso; el fichero queda en la
  carpeta de datos.
- **Exportar M3U** genera una lista con los canales visibles (o con todos) para
  otros reproductores.

![M. LIGA DE CAMPEONES 2 SAT](screenshots/canal.png)

| Tecla | Función |
|-------|---------|
| `F11` o doble clic en el vídeo | Pantalla completa (`Esc` para salir) |
| `L` | Solo el vídeo (oculta las listas) |
| `M` | Silencio |
| `A` | Ventana siempre encima |
| `S` | Captura del fotograma al Escritorio |
| `F5` | Vuelve a pedir la lista de canales |

La configuración, los favoritos, la última lista y las grabaciones se guardan
junto al ejecutable. Si la carpeta no es escribible (por ejemplo, *Archivos de
programa*), se usa `%LOCALAPPDATA%\piedrasonic`.

## Compilación

Requisitos: Python 3.12 y VLC 3 de 64 bits. El VLC puede estar instalado o
descomprimido en `vendor\vlc` (debe quedar `vendor\vlc\libvlc.dll`); también se
puede indicar la carpeta con `PIEDRASONIC_VLC_DIR`.

```bash
pip install -r requirements.txt
pythonw iptv_player.pyw
```

Para generar el paquete:

```bash
pip install pyinstaller==6.22.2
pyinstaller piedrasonic.spec
```

El resultado es la carpeta `dist\piedrasonic`, que es el contenido del zip. El
workflow de GitHub compila y publica el zip al subir una etiqueta `vX.Y.Z`.
Diseño interno: [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md). Pruebas:
[pruebas/LEEME.md](pruebas/LEEME.md).

## Licencia

[MIT](LICENSE). Incluye VLC (VideoLAN), con licencia LGPL 2.1+ / GPL 2+; el
texto de la licencia está en `_internal\vlc\COPYING.txt`.
