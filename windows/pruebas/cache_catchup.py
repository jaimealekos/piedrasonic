"""La caché progresiva de catch-up contra un descargador falso, sin red ni Tk.

    python pruebas\\cache_catchup.py

Se comprueba lo que el reproductor necesita: que el primer trozo queda listo
antes de avanzar, que el buffer rodante solo pide el siguiente trozo cuando la
posición se acerca, que un error no relanza ni deja temporales, que cancelar
no se confunde con fallo y que una franja más corta que el buffer se sirve en
un solo trozo.
"""
import os
import shutil
import sys
import threading
import time
from datetime import datetime, timedelta

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
except Exception:
    pass

from cache_catchup import CacheCatchup          # noqa: E402

INICIO = datetime(2026, 1, 1, 12, 0, 0)
UA_DEFECTO = "VLC/3.0.20 LibVLC/3.0.20"


def url_falsa(inicio, minutos):
    return "fake://%s/%d" % (inicio.strftime("%Y-%m-%dT%H:%M"), minutos)


def comprueba(mal, nombre, condicion, detalle=""):
    if condicion:
        print("   %s: bien" % nombre)
    else:
        print("   %s: MAL %s" % (nombre, detalle))
        mal.append(nombre)


def espera_hasta(condicion, tope=5.0, paso=0.02):
    """Espera a que `condicion()` sea verdad; devuelve si lo fue a tiempo."""
    limite = time.monotonic() + tope
    while time.monotonic() < limite:
        if condicion():
            return True
        time.sleep(paso)
    return bool(condicion())


def arranca(cache, dirs):
    """Arranca y apunta el directorio temporal para limpiarlo al final."""
    ruta = cache.arranca()
    directorio = os.path.dirname(ruta)
    if directorio not in dirs:
        dirs.append(directorio)
    return ruta


def descargador_falso(llamadas, falla_en=None, motivo="fallo simulado",
                      dormir=0.05):
    """Descargador inyectable: escribe la URL como bytes y avisa progreso."""
    def descargar(url, destino, user_agent=None, on_progreso=None,
                  cancelado=None, max_s=None):
        indice = len(llamadas)
        llamadas.append({
            "url": url,
            "destino": destino,
            "user_agent": user_agent,
            "max_s": max_s,
            "cancelado": cancelado,
        })
        if on_progreso is not None:
            on_progreso({"hechos": 0, "total": 1})
        if dormir:
            time.sleep(dormir)
        datos = url.encode("utf-8")
        with open(destino, "wb") as f:
            f.write(datos)
        if on_progreso is not None:
            on_progreso({"hechos": 1, "total": 1})
        if falla_en is not None and indice == falla_en:
            raise RuntimeError(motivo)
        return {"destino": destino, "bytes": len(datos)}
    return descargar


def main():
    mal = []
    dirs = []
    try:
        print("=== a) validaciones de franja, buffer y estado ===")
        try:
            CacheCatchup(url_falsa,
                         datetime(2026, 1, 1, 12, 0, 45),
                         datetime(2026, 1, 1, 12, 0, 0), 5)
            mensaje = ""
        except ValueError as e:
            mensaje = str(e)
        except Exception as e:
            mensaje = "tipo inesperado: %s" % type(e).__name__
        comprueba(mal, "fin <= inicio (tras normalizar) da ValueError",
                  "la franja no tiene duración" in mensaje, mensaje)

        fin_cinco = INICIO + timedelta(minutes=5)
        c_def = CacheCatchup(url_falsa, INICIO, fin_cinco, "no")
        c_cero = CacheCatchup(url_falsa, INICIO, fin_cinco, 0)
        c_mucho = CacheCatchup(url_falsa, INICIO, fin_cinco, 100)
        comprueba(mal, "buffer no válido usa 5 min (1 trozo de 5)",
                  c_def.estado()["trozos"] == 1,
                  str(c_def.estado()["trozos"]))
        comprueba(mal, "buffer 0 se limita a 1 min (5 trozos)",
                  c_cero.estado()["trozos"] == 5,
                  str(c_cero.estado()["trozos"]))
        comprueba(mal, "buffer 100 se limita a 30 min (1 trozo)",
                  c_mucho.estado()["trozos"] == 1,
                  str(c_mucho.estado()["trozos"]))
        comprueba(mal, "ruta() vacía antes de arranca",
                  c_def.ruta() in (None, ""), repr(c_def.ruta()))
        c_def.avance(-5)
        comprueba(mal, "avance negativo se limita a 0",
                  c_def.estado()["pos"] == 0.0, str(c_def.estado()["pos"]))

        print("\n=== b) inicio normalizado y rango menor que el buffer ===")
        llamadas_n = []
        c_n = CacheCatchup(
            url_falsa, datetime(2026, 1, 1, 12, 0, 45),
            datetime(2026, 1, 1, 12, 1, 0), 5,
            descargador=descargador_falso(llamadas_n, dormir=0.0))
        ruta_n = arranca(c_n, dirs)
        espera_hasta(lambda: c_n.estado()["terminado"])
        est_n = c_n.estado()
        comprueba(mal, "un trozo: listo y terminado",
                  est_n["trozos"] == 1 and est_n["listo"]
                  and est_n["terminado"], str(est_n))
        inicio_norm = datetime(2026, 1, 1, 12, 0, 0)
        comprueba(mal, "inicio normalizado al minuto",
                  llamadas_n and llamadas_n[0]["url"]
                  == url_falsa(inicio_norm, 1), str(llamadas_n[:1]))
        with open(ruta_n, "rb") as f:
            datos_n = f.read()
        comprueba(mal, "cache.ts con el trozo único",
                  datos_n == url_falsa(inicio_norm, 1).encode(),
                  "contenido inesperado")

        print("\n=== c) 5 min con buffer 2: tres trozos y buffer rodante ===")
        fin = INICIO + timedelta(minutes=5)
        peticiones_url = []

        def url_registrada(inicio_trozo, minutos):
            peticiones_url.append((inicio_trozo, minutos))
            return url_falsa(inicio_trozo, minutos)

        llamadas = []
        cache = CacheCatchup(url_registrada, INICIO, fin, 2,
                             user_agent="UA-prueba",
                             descargador=descargador_falso(llamadas))
        ruta = arranca(cache, dirs)
        comprueba(mal, "arranca devuelve un cache.ts existente",
                  ruta.endswith("cache.ts") and os.path.exists(ruta), ruta)
        ruta2 = arranca(cache, dirs)
        comprueba(mal, "arranca dos veces devuelve la misma ruta",
                  ruta2 == ruta, "%s != %s" % (ruta2, ruta))
        comprueba(mal, "directorio temporal con el prefijo esperado",
                  os.path.basename(os.path.dirname(ruta)).startswith(
                      "piedrasonic-catchup-"), ruta)
        listo = espera_hasta(lambda: cache.estado()["listo"])
        comprueba(mal, "primer trozo listo en menos de 5 s", listo,
                  str(cache.estado()))
        comprueba(mal, "ruta existe y tiene tamaño",
                  os.path.exists(ruta) and os.path.getsize(ruta) > 0, ruta)
        comprueba(mal, "primera llamada a url_de = (inicio, 2)",
                  peticiones_url[:1] == [(INICIO, 2)], str(peticiones_url))
        trozo0 = url_falsa(INICIO, 2).encode()
        with open(ruta, "rb") as f:
            datos = f.read()
        comprueba(mal, "cache.ts = bytes del trozo 0", datos == trozo0,
                  "contenido inesperado")
        est = cache.estado()
        comprueba(mal, "estado: total 300, descargado 120, trozos 3",
                  est["total"] == 300.0 and est["descargado"] == 120.0
                  and est["trozos"] == 3, str(est))
        comprueba(mal, "estado: claves completas",
                  set(est.keys()) == {
                      "listo", "terminado", "error", "descargado", "total",
                      "pos", "buffer_ahead", "trozo", "trozos", "progreso",
                      "ruta"}, str(sorted(est.keys())))
        comprueba(mal, "estado: buffer_ahead 120 sin avance",
                  est["buffer_ahead"] == 120.0 and est["pos"] == 0.0,
                  str(est))
        comprueba(mal, "user_agent y cancelado llegan al descargador",
                  llamadas and llamadas[0]["user_agent"] == "UA-prueba"
                  and hasattr(llamadas[0]["cancelado"], "is_set"),
                  str(llamadas[:1]))
        time.sleep(0.4)
        comprueba(mal, "sin avance, el segundo trozo no se pide",
                  len(llamadas) == 1 and len(peticiones_url) == 1,
                  "llamadas=%d" % len(llamadas))
        cache.avance(1)
        segundo = espera_hasta(
            lambda: cache.estado()["descargado"] == 240.0)
        comprueba(mal, "avance(1) pide el segundo trozo", segundo,
                  str(cache.estado()))
        trozo1 = url_falsa(INICIO + timedelta(minutes=2), 2).encode()
        with open(ruta, "rb") as f:
            datos = f.read()
        comprueba(mal, "cache.ts = trozo0 + trozo1",
                  datos == trozo0 + trozo1, "contenido inesperado")
        comprueba(mal, "segunda url_de = (inicio+2min, 2)",
                  peticiones_url[1:2]
                  == [(INICIO + timedelta(minutes=2), 2)],
                  str(peticiones_url))
        comprueba(mal, "tercer trozo aún no pedido con ahead 239",
                  len(llamadas) == 2, "llamadas=%d" % len(llamadas))
        cache.avance(200)
        tercero = espera_hasta(lambda: cache.estado()["terminado"])
        comprueba(mal, "avance(200) pide el tercer trozo y termina",
                  tercero, str(cache.estado()))
        comprueba(mal, "tercera url_de = (inicio+4min, 1)",
                  peticiones_url[2:3]
                  == [(INICIO + timedelta(minutes=4), 1)],
                  str(peticiones_url))
        trozo2 = url_falsa(INICIO + timedelta(minutes=4), 1).encode()
        with open(ruta, "rb") as f:
            datos = f.read()
        comprueba(mal, "cache.ts = los tres trozos",
                  datos == trozo0 + trozo1 + trozo2,
                  "contenido inesperado")
        est = cache.estado()
        comprueba(mal, "terminado sin error, listo y progreso final",
                  est["terminado"] and est["error"] is None and est["listo"]
                  and est["descargado"] == 300.0
                  and est["progreso"] == 1.0, str(est))
        comprueba(mal, "una sola petición por trozo",
                  len(llamadas) == 3 and len(peticiones_url) == 3,
                  "llamadas=%d" % len(llamadas))
        comprueba(mal, "max_s de trozos de 1-2 min es 1800",
                  all(l["max_s"] == 1800 for l in llamadas),
                  str([l["max_s"] for l in llamadas]))

        print("\n=== d) espera se llama antes del primer trozo ===")
        secuencia = []

        def espera_falsa():
            secuencia.append("espera")

        def desc_secuencia(url, destino, user_agent=None, on_progreso=None,
                           cancelado=None, max_s=None):
            secuencia.append("descarga")
            with open(destino, "wb") as f:
                f.write(url.encode("utf-8"))
            if on_progreso is not None:
                on_progreso({"hechos": 1, "total": 1})
            return {"destino": destino}

        cache_e = CacheCatchup(url_falsa, INICIO,
                               INICIO + timedelta(minutes=1), 5,
                               descargador=desc_secuencia,
                               espera=espera_falsa)
        arranca(cache_e, dirs)
        espera_hasta(lambda: cache_e.estado()["terminado"])
        comprueba(mal, "espera se llamó una vez",
                  secuencia.count("espera") == 1, str(secuencia))
        comprueba(mal, "espera antes de la primera descarga",
                  secuencia[:2] == ["espera", "descarga"], str(secuencia))

        print("\n=== e) error en el trozo 1 ===")
        llamadas_err = []
        cache_err = CacheCatchup(
            url_falsa, INICIO, INICIO + timedelta(minutes=5), 2,
            descargador=descargador_falso(llamadas_err, falla_en=1,
                                          motivo="fallo simulado"))
        ruta_err = arranca(cache_err, dirs)
        cache_err.avance(1)
        ok_err = espera_hasta(lambda: cache_err.estado()["terminado"])
        est = cache_err.estado()
        comprueba(mal, "termina y guarda el motivo en error",
                  ok_err and est["terminado"]
                  and isinstance(est["error"], str)
                  and "fallo simulado" in est["error"], str(est))
        with open(ruta_err, "rb") as f:
            datos = f.read()
        comprueba(mal, "cache.ts solo contiene el trozo 0",
                  datos == url_falsa(INICIO, 2).encode(),
                  "contenido inesperado")
        restos = sorted(os.listdir(os.path.dirname(ruta_err)))
        comprueba(mal, "sin trozo temporal tras el fallo",
                  restos == ["cache.ts"], str(restos))
        comprueba(mal, "no se pidió el trozo 2",
                  len(llamadas_err) == 2, "llamadas=%d" % len(llamadas_err))

        print("\n=== f) cancelación ===")
        llamadas_can = []
        inicio_descarga = threading.Event()

        def desc_cancelable(url, destino, user_agent=None, on_progreso=None,
                            cancelado=None, max_s=None):
            llamadas_can.append(url)
            inicio_descarga.set()
            if cancelado is not None:
                cancelado.wait(5.0)
            raise RuntimeError("descarga cancelada")

        cache_can = CacheCatchup(
            url_falsa, INICIO, INICIO + timedelta(minutes=5), 2,
            descargador=desc_cancelable)
        ruta_can = arranca(cache_can, dirs)
        comprueba(mal, "el descargador empieza",
                  inicio_descarga.wait(5.0), "no arrancó")
        cache_can.cancela()
        cache_can.cancela()
        ok_can = espera_hasta(lambda: cache_can.estado()["terminado"])
        est = cache_can.estado()
        comprueba(mal, "termina sin error de fallo",
                  ok_can and est["terminado"] and est["error"] is None,
                  str(est))
        comprueba(mal, "listo sigue False", est["listo"] is False, str(est))
        time.sleep(0.3)
        comprueba(mal, "no se piden más trozos",
                  len(llamadas_can) == 1,
                  "llamadas=%d" % len(llamadas_can))
        restos = os.listdir(os.path.dirname(ruta_can))
        comprueba(mal, "sin trozo temporal tras cancelar",
                  restos == ["cache.ts"], str(restos))

        print("\n=== g) max_s proporcional y user_agent por defecto ===")
        llamadas_m = []
        cache_m = CacheCatchup(
            url_falsa, INICIO, INICIO + timedelta(minutes=10), 10,
            descargador=descargador_falso(llamadas_m, dormir=0.0))
        arranca(cache_m, dirs)
        espera_hasta(lambda: cache_m.estado()["terminado"])
        comprueba(mal, "trozo de 10 min pide max_s 3000",
                  llamadas_m and llamadas_m[0]["max_s"] == 3000,
                  str(llamadas_m[:1]))
        comprueba(mal, "user_agent por defecto de VLC",
                  llamadas_m
                  and llamadas_m[0]["user_agent"] == UA_DEFECTO,
                  str(llamadas_m[:1]))
        est = cache_m.estado()
        comprueba(mal, "10 min en un trozo de 10",
                  est["trozos"] == 1 and est["descargado"] == 600.0
                  and est["listo"] and est["terminado"]
                  and est["error"] is None, str(est))
    finally:
        for directorio in dirs:
            shutil.rmtree(directorio, ignore_errors=True)

    print("\n--- %s" % ("BIEN" if not mal else "MAL: " + "; ".join(mal)))
    return 0 if not mal else 1


if __name__ == "__main__":
    sys.exit(main())
