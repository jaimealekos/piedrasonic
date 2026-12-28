"""Avisos por webhook: cuando una grabación empieza y cuando termina.

Responsabilidad
    Si el usuario deja una `webhook_url` en Opciones, mandar un POST con un
    JSON en los dos momentos que uno querría saber sin estar mirando la web:
    al arrancar una grabación y al cerrarse, con el estado final.

Trampas
    * **Nunca lanza una excepción hacia fuera y nunca retrasa la grabación.**
      Todo va en su propio hilo, con reintento a los 30 s también dentro del
      hilo. Un ntfy caído no puede hacer que se pierda un partido.
    * El cuerpo lleva solo lo que se puede saber sin mirar el disco: id, canal,
      título, horas, estado, bytes, número de cortes, ficheros y error.
    * La prueba del botón va AL REVÉS: ahí sí espera el usuario, así que se
      hace en el hilo de la petición y se cuenta lo que pasó.
"""

import json
import threading
import time
import urllib.request


_PLAZO_S = 10


def _payload(evento, tarea=None):
    t = None
    if tarea:
        t = {
            "id": tarea.get("id"),
            "canal_nombre": tarea.get("canal_nombre"),
            "titulo": tarea.get("titulo"),
            "inicio_ts": tarea.get("inicio_ts"),
            "fin_ts": tarea.get("fin_ts"),
            "estado": tarea.get("estado"),
            "bytes": tarea.get("bytes", 0),
            "cortes": len(tarea.get("cortes") or []),
            "ficheros": list(tarea.get("ficheros") or []),
            "error": tarea.get("error"),
        }
    return {"evento": evento, "estado": (tarea or {}).get("estado"),
            "tarea": t, "hora_ts": time.time()}


def enviar(url, payload, plazo=_PLAZO_S):
    """Un POST de verdad. Devuelve el código HTTP; lanza si hubo fallo."""
    cuerpo = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=cuerpo, method="POST", headers={
        "Content-Type": "application/json",
        "User-Agent": "piedrasonic-web",
    })
    with urllib.request.urlopen(req, timeout=plazo) as r:
        return getattr(r, "status", None) or r.code


def avisar(config, log, evento, tarea=None):
    """Manda el aviso si hay URL configurada. Sin URL, no hace nada."""
    url = (config.get("webhook_url") or "").strip()
    if not url:
        return

    def trabajo():
        payload = _payload(evento, tarea)
        for intento in (1, 2):
            try:
                enviar(url, payload)
                log.info("aviso %s enviado (tarea %s)", evento,
                         (tarea or {}).get("id"))
                return
            except Exception as e:
                if intento == 1:
                    log.warning("no llegó el aviso %s (%s); se reintenta en 30 s",
                                evento, e)
                    time.sleep(30)
                else:
                    log.warning("aviso %s descartado tras dos intentos: %s",
                                evento, e)

    try:
        threading.Thread(target=trabajo, daemon=True).start()
    except Exception as e:      # ni abrir el hilo puede tumbar al planificador
        log.warning("no se pudo lanzar el aviso %s: %s", evento, e)


def probar_aviso(url, log):
    """La prueba del botón de Opciones: espera la respuesta y cuenta qué pasó.

    Devuelve (ok, mensaje) y no lanza: quien llama pinta uno u otro caso.
    """
    if not url:
        return False, "no hay dirección de aviso escrita en el formulario"
    try:
        codigo = enviar(url, _payload("prueba"))
        return True, "El aviso llegó (HTTP %d)" % codigo
    except Exception as e:
        log.info("aviso de prueba falló: %s", e)
        return False, "no llegó el aviso: %s" % e
