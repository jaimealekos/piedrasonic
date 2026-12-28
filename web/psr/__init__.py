"""Piedrasonic-web: grabador de televisión por internet, sin pantalla.

El paquete expone el nombre de la aplicación, su versión y dónde está su código
(los enseña «Acerca de»). El resto de módulos se importa por su nombre.
Qué hace cada uno está en su propia cabecera.

Regla del proyecto: solo biblioteca estándar. La única dependencia externa es el
binario `ffmpeg`, que se invoca como proceso.
"""

# Nombre público de la aplicación.
NOMBRE_APP = "Piedrasonic-web"
VERSION = "1.0.0"

# El del programa de escritorio: esta versión aún no tiene el suyo publicado.
REPOSITORIO = "https://github.com/jaimealekos/piedrasonic"
