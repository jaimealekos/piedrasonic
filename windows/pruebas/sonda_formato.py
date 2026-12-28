"""Un canal muerto no hace decir que el vídeo no se ve.

    python pruebas\\sonda_formato.py

El primer canal que llega suele ser de una categoría pequeña, y las hay de
eventos que dan 404 cuando no emiten. La sonda avisaba en rojo «La lista carga
pero el vídeo no» con todos los demás canales funcionando. Sin ventana ni red.
"""
import os
import sys
import threading
import time
from types import SimpleNamespace

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from importlib.machinery import SourceFileLoader    # noqa: E402

app = SourceFileLoader("iptv_player", os.path.join(
    os.path.dirname(AQUI), "iptv_player.pyw")).load_module()
MAL = []


def comprueba(que, cond):
    print("   %-60s %s" % (que, "bien" if cond else "MAL"))
    if not cond:
        MAL.append(que)


def ventana(vivos, ext="m3u8", cargando=False):
    """Lo justo de LiveApp para la sonda. `vivos`: canales que dan vídeo."""
    v = SimpleNamespace(cfg={"output": "m3u8"}, _token=1, _loading=cargando,
                        _formato_pendiente=None, avisos=[], probados=[])
    # Diez categorías; la c0, de un solo canal, es la primera en llegar.
    v.streams_by_cat = {
        "c%d" % n: [{"stream_id": "%d-%d" % (n, i)} for i in range(n + 1)]
        for n in range(10)}

    def formato(sid):
        v.probados.append(sid)
        return (ext, "vale") if sid in vivos else (None, "HTTP 404")

    v.client = SimpleNamespace(formato_que_funciona=formato)
    v._sync = lambda texto, color="muted": v.avisos.append(texto)
    v._sondea_grandes = lambda *a: app.LiveApp._sondea_grandes(v, *a)
    return v


def sondea(v):
    app.LiveApp._verificar_formato(v, v.streams_by_cat["c0"][0], 1)


def main():
    v = ventana({"0-0"})
    sondea(v)
    comprueba("si el primero se ve, no se prueba ninguno más",
              v.probados == ["0-0"] and not v.avisos)

    v = ventana({"8-0"})
    sondea(v)
    comprueba("primero muerto y otro vivo: sin aviso", not v.avisos)
    comprueba("se empieza por la categoría más grande",
              v.probados == ["0-0", "9-0", "8-0"])

    v = ventana(set())
    sondea(v)
    comprueba("todos muertos: un aviso, con el motivo",
              len(v.avisos) == 1 and "HTTP 404" in v.avisos[0])
    comprueba("y no se prueban más de los previstos",
              len(v.probados) == 1 + app.CATEGORIAS_SONDA)

    v = ventana({"9-0"}, ext="ts")
    sondea(v)
    comprueba("el formato que sirve en el segundo canal se aplica",
              v._formato_pendiente == "ts" and not v.avisos)

    v = ventana(set(), cargando=True)
    hilo = threading.Thread(target=sondea, args=(v,), daemon=True)
    hilo.start()
    time.sleep(0.5)
    comprueba("con la lista a medias espera sin avisar",
              v.probados == ["0-0"] and not v.avisos)
    v._token = 2                       # el usuario recarga o cambia de cuenta
    hilo.join(3)
    comprueba("una carga ya superada se calla",
              not hilo.is_alive() and v.probados == ["0-0"] and not v.avisos)

    print("\n--- " + ("MAL: " + "; ".join(MAL) if MAL else "BIEN"))
    return 1 if MAL else 0


if __name__ == "__main__":
    sys.exit(main())
