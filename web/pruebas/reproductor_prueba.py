"""Pruebas del módulo `reproductor`: MP4 reproducible en dos calidades.

Sin red: fabrica un TS minúsculo con `ffmpeg` en un directorio temporal y usa
`Config` real sobre ese temporal. Cubre la interfaz pública y los casos límite
del contrato.

    python3 pruebas/reproductor_prueba.py
"""

import io
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path
from unittest.mock import patch

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)

from psr import reproductor  # noqa
from psr.config import Config  # noqa
from psr.registro import configurar  # noqa
from psr.reproductor import (  # noqa
    CALIDADES, CALIDAD_DEFECTO, PERFILES, VERSION_CACHE, Preparador,
    clave_cache, comando_preparacion, es_reproducible, parsear_sonda,
    ruta_cache)

FFMPEG = "ffmpeg"
CLAVES_ESTADO = {"clave", "estado", "progreso", "error"}
mal = []


def comprueba(que, condicion, detalle=""):
    print("   %-58s %s%s" % (que, "bien" if condicion else "MAL",
                             "" if condicion else "  <- " + str(detalle)[:180]))
    if not condicion:
        mal.append(que)


class Captura(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lineas = []

    def emit(self, record):
        self.lineas.append(self.format(record))


def lanza(fn, tipo=ValueError):
    try:
        fn()
    except tipo:
        return True
    except Exception:
        return False
    return False


def fabrica_ts(destino, duracion=2):
    cmd = [
        FFMPEG, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i",
        f"testsrc=size=320x180:rate=10:duration={duracion}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duracion}",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "mp2", "-b:a", "128k", "-f", "mpegts", str(destino),
    ]
    subprocess.run(cmd, check=True)


def sondear(ruta):
    res = subprocess.run(
        [FFMPEG, "-hide_banner", "-i", str(ruta)],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, errors="replace")
    return res.stdout or ""


def sigue(cmd, trozo):
    n = len(trozo)
    return any(cmd[i:i + n] == trozo for i in range(len(cmd) - n + 1))


def corre():
    temporal = tempfile.mkdtemp(prefix="reproductor_")
    base = Path(temporal)
    try:
        log = configurar(str(base / "registro.log"), logging.WARNING)
        cap = Captura()
        cap.setFormatter(logging.Formatter("%(message)s"))
        log.addHandler(cap)

        ts = base / "valido.ts"
        fabrica_ts(ts)
        tamano_ts = ts.stat().st_size
        sonda_ts = parsear_sonda(sondear(ts))

        print("\n=== reproductor: utilidades (1-4) ===")
        comprueba("1: es_reproducible acepta ts/mp4/mkv y rechaza part/srt/"
                  "sin_ext",
                  all(es_reproducible(n) for n in ("a.ts", "B.MP4", "c.mkv"))
                  and not any(es_reproducible(n) for n in
                              ("d.part", "e.srt", "sin_ext")),
                  [es_reproducible(n) for n in
                   ("a.ts", "B.MP4", "c.mkv", "d.part", "e.srt", "sin_ext")])

        f = base / "clave.bin"
        f.write_bytes(b"abc")
        c1 = clave_cache(f)
        c1b = clave_cache(str(f))
        comprueba("2a: misma ruta da la misma clave de 24 hex",
                  c1 == c1b and len(c1) == 24
                  and all(ch in "0123456789abcdef" for ch in c1), c1)
        os.utime(f, ns=(1700000000000000000, 1700000000000000000))
        c2 = clave_cache(f)
        f.write_bytes(b"abcd")
        c3 = clave_cache(f)
        f2 = base / "clave2.bin"
        f2.write_bytes(b"abcd")
        os.utime(f2, ns=(1700000000000000000, 1700000000000000000))
        c4 = clave_cache(f2)
        comprueba("2b: cambian mtime, tamaño o ruta cambian la clave",
                  c2 != c1 and c3 != c2 and c4 != c3,
                  (c1, c2, c3, c4))
        comprueba("2c: ruta inexistente sube FileNotFoundError",
                  lanza(lambda: clave_cache(base / "no_existe.ts"),
                        FileNotFoundError))
        comprueba("2d: CALIDADES, VERSION_CACHE y ruta_cache por calidad",
                  CALIDADES == ("baja", "media")
                  and CALIDAD_DEFECTO == "baja" and VERSION_CACHE == "v2"
                  and ruta_cache(base / "cx", "abc")
                  == base / "cx" / "v2-abc.mp4"
                  and ruta_cache(base / "cx", "abc", "media")
                  == base / "cx" / "media-v1-abc.mp4"
                  and lanza(lambda: ruta_cache(base / "cx", "abc", "alta"),
                            ValueError))

        texto_ejemplo = (
            "Input #0, mpegts, from 'ejemplo.ts':\n"
            "  Duration: 00:02:00.01, start: 1.400000, bitrate: 2000 kb/s\n"
            "  Stream #0:0[0x100]: Video: h264 (High 4:4:4 Predictive), "
            "yuv420p(progressive), 1920x1080\n"
            "  Stream #0:1[0x101]: Audio: mp2, 48000 Hz, stereo, s16, "
            "128 kb/s\n"
        )
        s = parsear_sonda(texto_ejemplo)
        comprueba("3a: sonda de ejemplo da 120.01 s, h264 y mp2",
                  abs(s["duracion_s"] - 120.01) < 0.001
                  and s["video"] == "h264" and s["audio"] == "mp2", s)
        comprueba("3b: sin Duration o N/A da ValueError",
                  lanza(lambda: parsear_sonda(
                      "  Stream #0:0: Video: h264\n"))
                  and lanza(lambda: parsear_sonda(
                      "  Duration: N/A, start: 0.000000\n"
                      "  Stream #0:0: Video: h264\n")))
        comprueba("3c: sin línea Video da ValueError",
                  lanza(lambda: parsear_sonda(
                      "  Duration: 00:00:01.00, start: 0\n"
                      "  Stream #0:0: Audio: aac\n")))
        s_sin_audio = parsear_sonda(
            "  Duration: 00:00:01.00, start: 0\n"
            "  Stream #0:0: Video: HEVC\n")
        comprueba("3d: sin audio da None y códec en minúsculas",
                  s_sin_audio["audio"] is None
                  and s_sin_audio["video"] == "hevc", s_sin_audio)

        sonda_con_audio = {"duracion_s": 2.0, "video": "h264", "audio": "mp2"}
        sonda_sin_audio = {"duracion_s": 2.0, "video": "h264", "audio": None}
        cmd_baja = comando_preparacion(FFMPEG, "origen.ts", "destino.mp4",
                                       sonda_con_audio)
        cmd_media = comando_preparacion(FFMPEG, "origen.ts", "destino.mp4",
                                        sonda_con_audio, "media")
        cmd_mudo = comando_preparacion(FFMPEG, "origen.ts", "destino.mp4",
                                       sonda_sin_audio, "media")

        def comun(cmd):
            return (cmd[0] == FFMPEG and cmd[-1] == "destino.mp4"
                    and sigue(cmd, ["-i", "origen.ts"])
                    and sigue(cmd, ["-map", "0:v:0?"])
                    and sigue(cmd, ["-map", "0:a:0?"])
                    and sigue(cmd, ["-movflags", "+faststart", "-f", "mp4",
                                    "-progress", "pipe:1", "-nostats"])
                    and not sigue(cmd, ["-c:v", "copy"])
                    and not sigue(cmd, ["-c:a", "copy"]))

        comprueba("4a: baja (por defecto) usa su perfil y audio 96k",
                  comun(cmd_baja)
                  and sigue(cmd_baja, ["-vf", "scale=-2:'min(720,ih)'"])
                  and sigue(cmd_baja, [
                      "-c:v", "libx264", "-preset", "ultrafast",
                      "-b:v", "900k", "-maxrate", "1100k",
                      "-bufsize", "2200k", "-pix_fmt", "yuv420p"])
                  and sigue(cmd_baja, [
                      "-c:a", "aac", "-b:a", "96k", "-ac", "2"]),
                  cmd_baja)
        comprueba("4b: media usa su perfil y audio 128k",
                  comun(cmd_media)
                  and sigue(cmd_media, ["-vf", "scale=-2:'min(1080,ih)'"])
                  and sigue(cmd_media, [
                      "-c:v", "libx264", "-preset", "superfast",
                      "-b:v", "2500k", "-maxrate", "3000k",
                      "-bufsize", "6000k", "-pix_fmt", "yuv420p"])
                  and sigue(cmd_media, [
                      "-c:a", "aac", "-b:a", "128k", "-ac", "2"]),
                  cmd_media)
        comprueba("4c: sin audio usa -an y jamás copy",
                  comun(cmd_mudo) and sigue(cmd_mudo, ["-an"])
                  and not any(x.startswith("-c:a") for x in cmd_mudo),
                  cmd_mudo)
        comprueba("4d: calidad desconocida lanza ValueError",
                  lanza(lambda: comando_preparacion(
                      FFMPEG, "origen.ts", "destino.mp4", sonda_con_audio,
                      "alta"), ValueError))

        print("\n=== reproductor: preparación y dos calidades (5-6) ===")
        cache5 = base / "cache5"
        p = Preparador(cache5, log)
        clave_ts = clave_cache(ts)
        est_baja = p.estado(ts)
        est_media = p.estado(ts, "media")
        comprueba("5a: estado inicial sin_preparar en baja y media",
                  est_baja == {"clave": clave_ts, "estado": "sin_preparar",
                               "progreso": 0, "error": None}
                  and est_media == est_baja
                  and set(est_baja) == CLAVES_ESTADO,
                  (est_baja, est_media))
        r = p.preparar(ts)
        comprueba("5b: preparar devuelve preparando/encolado con clave y "
                  "cuatro claves",
                  r["estado"] in ("preparando", "encolado")
                  and r["clave"] == clave_ts and len(r["clave"]) == 24
                  and set(r) == CLAVES_ESTADO, r)
        final = p.esperar(ts, 30)
        comprueba("5c: esperar deja listo, progreso 100 y sin error",
                  final["estado"] == "listo" and final["progreso"] == 100
                  and final["error"] is None, final)
        mp4 = p.listo(ts)
        esperado_baja = cache5 / f"v2-{clave_ts}.mp4"
        comprueba("5d: listo es v2-<clave>.mp4 existente y no vacío",
                  mp4 == esperado_baja and mp4.is_file()
                  and mp4.stat().st_size > 0, mp4)
        cabecera = mp4.read_bytes()[:8] if mp4 else b""
        comprueba("5e: el MP4 empieza por ftyp (bytes 4..8)",
                  cabecera[4:8] == b"ftyp", cabecera)
        sonda_mp4 = parsear_sonda(sondear(mp4))
        comprueba("5f: MP4 con h264 + aac y duración ≈ la del TS",
                  sonda_mp4["video"] == "h264"
                  and sonda_mp4["audio"] == "aac"
                  and abs(sonda_mp4["duracion_s"]
                          - sonda_ts["duracion_s"]) < 0.5,
                  (sonda_mp4, sonda_ts))
        comprueba("5g: el original sigue con el mismo tamaño",
                  ts.is_file() and ts.stat().st_size == tamano_ts,
                  (ts.is_file(), ts.stat().st_size if ts.is_file() else None,
                   tamano_ts))

        comprueba("5b-1: estado media sigue sin_preparar antes de pedirla",
                  p.estado(ts, "media")["estado"] == "sin_preparar")
        r_m = p.preparar(ts, "media")
        comprueba("5b-2: preparar media empieza preparando/encolada",
                  r_m["estado"] in ("preparando", "encolado")
                  and r_m["clave"] == clave_ts and set(r_m) == CLAVES_ESTADO,
                  r_m)
        final_m = p.esperar(ts, 30, "media")
        mp4_m = p.listo(ts, "media")
        esperado_media = cache5 / f"media-v1-{clave_ts}.mp4"
        comprueba("5b-3: media queda listo, es media-v1-<clave>.mp4 y "
                  "coexiste con baja",
                  final_m["estado"] == "listo" and final_m["progreso"] == 100
                  and mp4_m == esperado_media and mp4_m.is_file()
                  and mp4_m != mp4 and mp4.is_file()
                  and p.estado(ts, "baja")["estado"] == "listo",
                  (final_m, mp4_m, mp4))
        sonda_media = parsear_sonda(sondear(mp4_m))
        comprueba("5b-4: el MP4 de media tiene h264 + aac",
                  sonda_media["video"] == "h264"
                  and sonda_media["audio"] == "aac", sonda_media)

        os.utime(mp4, (1700000000, 1700000000))
        os.utime(mp4_m, (1700000000, 1700000000))
        mtime_baja = mp4.stat().st_mtime_ns
        mtime_media = mp4_m.stat().st_mtime_ns
        r6_baja = p.preparar(ts)
        r6_media = p.preparar(ts, "media")
        comprueba("6: preparar ya listo (baja y media) devuelve listo sin "
                  "tocar mtime",
                  r6_baja["estado"] == "listo"
                  and r6_baja["progreso"] == 100
                  and r6_media["estado"] == "listo"
                  and r6_media["progreso"] == 100
                  and mp4.stat().st_mtime_ns == mtime_baja
                  and mp4_m.stat().st_mtime_ns == mtime_media,
                  (r6_baja, r6_media))

        print("\n=== reproductor: errores, fallo con .part y cancelación ===")
        roto = base / "roto.ts"
        roto.write_bytes(b"esto no es un video " * 200)
        cache7 = base / "cache7"
        p7 = Preparador(cache7, log)
        cap.lineas.clear()
        p7.preparar(roto)
        e7 = p7.esperar(roto, 15)
        clave_roto = clave_cache(roto)
        partes7 = list(cache7.glob("*.part")) if cache7.is_dir() else []
        mp4s7 = list(cache7.glob("*.mp4")) if cache7.is_dir() else []
        comprueba("7a: roto queda en error con mensaje no vacío",
                  e7["estado"] == "error" and bool(e7["error"]), e7)
        comprueba("7b: sin .part ni .mp4 para la clave del roto",
                  not partes7 and not mp4s7
                  and not ruta_cache(cache7, clave_roto).exists()
                  and not ruta_cache(cache7, clave_roto, "media").exists(),
                  (partes7, mp4s7))
        comprueba("7c: el log tiene un warning con no se pudo preparar",
                  any("no se pudo preparar" in l for l in cap.lineas),
                  cap.lineas[-5:])
        r7b = p7.preparar(roto)
        comprueba("7d: segunda llamada reintenta (no error viejo/listo)",
                  r7b["estado"] in ("preparando", "encolado"), r7b)
        e7b = p7.esperar(roto, 15)
        comprueba("7e: el reintento vuelve a quedar en error",
                  e7b["estado"] == "error" and bool(e7b["error"]), e7b)

        sonda_valida = (
            "  Duration: 00:00:02.00, start: 0.000000, bitrate: 500 kb/s\n"
            "  Stream #0:0[0x100]: Video: h264 (High), yuv420p, 320x180\n"
            "  Stream #0:1[0x101]: Audio: mp2, 48000 Hz, stereo\n"
        )

        class PopenFallaPart:
            def __init__(self, cmd, **kwargs):
                Path(cmd[-1]).write_bytes(b"parcial")
                self.stdout = io.StringIO("")

            def wait(self):
                return 1

            def terminate(self):
                pass

        cache7f = base / "cache7f"
        p7f = Preparador(cache7f, log)
        with patch.object(reproductor.subprocess, "run",
                          return_value=types.SimpleNamespace(
                              stdout=sonda_valida)), \
             patch.object(reproductor.subprocess, "Popen", PopenFallaPart):
            p7f.preparar(ts)
            e7f = p7f.esperar(ts, 15)
        part7f = cache7f / f"v2-{clave_ts}.mp4.part"
        comprueba("7f: fallo de ffmpeg con .part creado lo deja en error "
                  "ffmpeg falló y sin .part",
                  e7f["estado"] == "error"
                  and "ffmpeg falló" in (e7f["error"] or "")
                  and not part7f.exists(), (e7f, part7f))

        iniciado = threading.Event()
        terminado = threading.Event()

        class SalidaBloqueada:
            def __iter__(self):
                iniciado.set()
                terminado.wait(15)
                return iter(())

            def close(self):
                pass

        class PopenCancelable:
            def __init__(self, cmd, **kwargs):
                Path(cmd[-1]).write_bytes(b"parcial")
                self.stdout = SalidaBloqueada()

            def wait(self):
                return -15

            def terminate(self):
                terminado.set()

        cache14 = base / "cache14"
        p14 = Preparador(cache14, log)
        with patch.object(reproductor.subprocess, "run",
                          return_value=types.SimpleNamespace(
                              stdout=sonda_valida)), \
             patch.object(reproductor.subprocess, "Popen", PopenCancelable):
            p14.preparar(ts)
            arranco = iniciado.wait(5)
            p14.parar()
            e14 = p14.esperar(ts, 15)
        part14 = cache14 / f"v2-{clave_ts}.mp4.part"
        mp4_14 = cache14 / f"v2-{clave_ts}.mp4"
        comprueba("14a: parar cancela el trabajo activo sin .part ni .mp4",
                  arranco and terminado.is_set()
                  and e14["estado"] == "error"
                  and "preparación cancelada" in (e14["error"] or "")
                  and not part14.exists() and not mp4_14.exists(),
                  (arranco, terminado.is_set(), e14, part14))
        p_inactivo = Preparador(base / "cache14_inactivo", log)
        comprueba("14b: parar() sin trabajo activo no lanza",
                  not lanza(lambda: p_inactivo.parar(), Exception))

        print("\n=== reproductor: cola entre calidades (8) ===")
        a = base / "a.ts"
        b = base / "b.ts"
        shutil.copy2(ts, a)
        shutil.copy2(ts, b)
        cache8 = base / "cache8"
        p8 = Preparador(cache8, log)
        ra = p8.preparar(a)
        rb = p8.preparar(b)
        rm = p8.preparar(a, "media")
        comprueba("8a: baja ocupa y b/media quedan encoladas o preparando",
                  ra["estado"] == "preparando"
                  and rb["estado"] in ("encolado", "preparando")
                  and rm["estado"] in ("encolado", "preparando"),
                  (ra, rb, rm))
        limite = time.monotonic() + 30
        ea = p8.estado(a)
        eb = p8.estado(b)
        em = p8.estado(a, "media")
        while time.monotonic() < limite:
            ea = p8.esperar(a, 1)
            eb = p8.esperar(b, 1)
            em = p8.esperar(a, 1, "media")
            if (ea["estado"] == "listo" and eb["estado"] == "listo"
                    and em["estado"] == "listo"):
                break
        mp4_a = p8.listo(a)
        mp4_b = p8.listo(b)
        mp4_am = p8.listo(a, "media")
        comprueba("8b: las tres preparaciones (baja a, baja b, media a) "
                  "acaban listo",
                  ea["estado"] == "listo" and eb["estado"] == "listo"
                  and em["estado"] == "listo"
                  and mp4_a is not None and mp4_b is not None
                  and mp4_am is not None
                  and mp4_a != mp4_b and mp4_a != mp4_am
                  and mp4_am.name.startswith("media-v1-"),
                  (ea, eb, em, mp4_a, mp4_b, mp4_am))

        print("\n=== reproductor: caché y espacio (9-10) ===")
        original_max = reproductor.MAX_CACHE_BYTES
        cache9 = base / "cache9"
        cache9.mkdir()
        viejo = cache9 / f"{VERSION_CACHE}-viejo.mp4"
        viejo.write_bytes(b"x" * (2 * 1024 * 1024))
        p9 = Preparador(cache9, log)
        try:
            reproductor.MAX_CACHE_BYTES = 800 * 1024
            p9.preparar(ts)
            e9 = p9.esperar(ts, 30)
            nuevo = p9.listo(ts)
            comprueba("9: evicción borra VERSION_CACHE-viejo.mp4 y conserva "
                      "el MP4 nuevo",
                      e9["estado"] == "listo" and not viejo.exists()
                      and nuevo is not None and nuevo.is_file()
                      and nuevo != viejo,
                      (e9, viejo.exists(), nuevo))
        finally:
            reproductor.MAX_CACHE_BYTES = original_max

        original_disk = reproductor.shutil.disk_usage
        cache10 = base / "cache10"
        p10 = Preparador(cache10, log)
        try:
            reproductor.shutil.disk_usage = (
                lambda ruta: types.SimpleNamespace(free=1_000_000))
            p10.preparar(ts)
            e10 = p10.esperar(ts, 15)
        finally:
            reproductor.shutil.disk_usage = original_disk
        comprueba("10a: poco espacio queda en error explicando falta de sitio",
                  e10["estado"] == "error"
                  and "no hay espacio suficiente" in (e10["error"] or ""), e10)
        partes10 = list(cache10.glob("*.part")) if cache10.is_dir() else []
        mp4_10 = cache10 / f"v2-{clave_ts}.mp4"
        comprueba("10b: sin .part ni .mp4 tras el error de espacio",
                  not partes10 and not mp4_10.exists(), (partes10, mp4_10))

        print("\n=== reproductor: arranque, Config y validación (11-13) ===")
        cache11 = base / "cache11"
        cache11.mkdir()
        resto = cache11 / "resto.mp4.part"
        resto.write_bytes(b"resto")
        viejo_prefijo = cache11 / "viejo.mp4"
        viejo_prefijo.write_bytes(b"viejo")
        conservado_baja = cache11 / "v2-seguir.mp4"
        conservado_baja.write_bytes(b"v2")
        conservado_media = cache11 / "media-v1-seguir.mp4"
        conservado_media.write_bytes(b"media")
        Preparador(cache11, log)
        comprueba("11: __init__ borra .part y prefijo antiguo y conserva "
                  "v2- y media-v1-",
                  not resto.exists() and not viejo_prefijo.exists()
                  and conservado_baja.exists() and conservado_media.exists(),
                  (resto.exists(), viejo_prefijo.exists(),
                   conservado_baja.exists(), conservado_media.exists()))

        datos12 = base / "datos12"
        cfg = Config(datos12)
        comprueba("12: Config.player_dir es datos/player y no se crea",
                  cfg.player_dir == Path(datos12) / "player"
                  and not cfg.player_dir.exists(), cfg.player_dir)

        srt = base / "subtitulo.srt"
        srt.write_text("1\n00:00:01,000 --> 00:00:02,000\nhola\n")
        p13 = Preparador(base / "cache13", log)
        inexistente = base / "no_existe.ts"
        comprueba("13a: estado/preparar/esperar con .srt lanzan ValueError",
                  lanza(lambda: p13.estado(srt), ValueError)
                  and lanza(lambda: p13.preparar(srt), ValueError)
                  and lanza(lambda: p13.esperar(srt, 0), ValueError))
        comprueba("13b: estado/preparar/esperar/listo sin fichero lanzan "
                  "FileNotFoundError",
                  lanza(lambda: p13.estado(inexistente), FileNotFoundError)
                  and lanza(lambda: p13.preparar(inexistente),
                            FileNotFoundError)
                  and lanza(lambda: p13.esperar(inexistente, 0),
                            FileNotFoundError)
                  and lanza(lambda: p13.listo(inexistente),
                            FileNotFoundError))
        comprueba("13c: calidad desconocida lanza ValueError en los métodos",
                  lanza(lambda: p13.estado(ts, "alta"), ValueError)
                  and lanza(lambda: p13.preparar(ts, "alta"), ValueError)
                  and lanza(lambda: p13.esperar(ts, 0, "alta"), ValueError)
                  and lanza(lambda: p13.listo(ts, "alta"), ValueError))

        if mal:
            print("\n   MAL: %d comprobaciones -> %s"
                  % (len(mal), ", ".join(mal)))
            return False
        print("\n   BIEN: reproductor")
        return True
    finally:
        shutil.rmtree(temporal, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(0 if corre() else 1)
