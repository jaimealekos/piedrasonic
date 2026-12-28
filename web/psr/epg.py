"""La programación: caché en sqlite3.

Responsabilidad
    Mantener `datos/epg.db` (sqlite3, de la biblioteca estándar) con la parrilla,
    y responder dos preguntas rápido:
        qué hay ahora y qué hay luego en cada canal   -> para la lista
        la parrilla entera de un canal                -> para su ficha

Dos fuentes, porque cubren cosas distintas
    xmltv.php               cada `epg_horas` (6 por defecto), en segundo plano.
                            Se lee con `iterparse` y se vuelca por lotes: el
                            fichero puede ser de decenas de MB y no cabe como
                            árbol en memoria.
    get_simple_data_table   a demanda, al abrir la ficha de un canal que no esté
                            en la caché o la tenga vieja. Es el respaldo para los
                            paneles que no sirven xmltv.

Trampas
    * Todo se guarda en época UTC. Los `20260901210000 +0200` de XMLTV traen el
      desplazamiento y hay que aplicarlo; los `start`/`end` del JSON del panel no
      lo traen y no se usan.
    * El canal se cruza por `epg_channel_id`, no por el nombre.
    * Si no hay EPG, la lista sale sin él y no pasa nada. Nunca se bloquea.
"""

import sqlite3
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from io import BytesIO

from psr.catalogo import _sin_tildes
from psr.xtream import XtreamClient


# Cuanto se espera al XMLTV. Este fichero es el mas grande y el mas lento que
# sirve un panel: medido contra uno real, gotea a unos 3 kB/s. Con
# plazo, lo que llegue se guarda y el hilo no se queda colgado horas.
_PLAZO_XMLTV_S = 300
_TOPE_XMLTV = 200 * 1024 * 1024

_SQL_CREAR = """
CREATE TABLE IF NOT EXISTS programas (
    canal_id INTEGER,
    epg_channel_id TEXT,
    titulo TEXT,
    descripcion TEXT,
    inicio_ts INTEGER,
    fin_ts INTEGER
);
CREATE INDEX IF NOT EXISTS idx_programas_canal ON programas(canal_id);
CREATE INDEX IF NOT EXISTS idx_programas_epg ON programas(epg_channel_id);
CREATE INDEX IF NOT EXISTS idx_programas_tiempo ON programas(inicio_ts, fin_ts);
"""

# La columna para buscar sin tildes ni mayúsculas no estaba en el esquema
# original; las bases de datos ya creadas la ganan con una migración a
# primera en `EPG._inicializar_db`.
_SQL_NUEVA_COLUMNA = "ALTER TABLE programas ADD COLUMN titulo_normalizado TEXT"

# Tope de filas que se traen de una búsqueda: 168 horas por 1.755 canales son
# decenas de miles de programas, y ni la memoria ni el navegador necesitan
# más de este corte para responder bien.
_BUSCAR_TOPE_FILAS = 5000


class EPG:
    def __init__(self, config, log, cliente=None, catalogo=None, salud=None):
        self.config = config
        self.log = log
        self._cliente = cliente
        # El catálogo hace de puente: el XMLTV habla de `epg_channel_id` y la
        # web pregunta por `stream_id`. Sin él, el volcado del EPG entero se
        # guardaba y no lo leía nadie.
        self.catalogo = catalogo
        # `salud` anota en /estado el último contacto bueno o malo con la
        # programación; es opcional, para poder montar un EPG suelto en pruebas.
        self._salud = salud
        self._lock = threading.Lock()
        self._inicializar_db()
        self._refrescando = False
        self._rellenando = False
        self._pedidos = {}          # canal_id -> cuándo se le pidió la parrilla

    # ---- puente entre el id del canal y el del EPG ---------------------
    def _epg_id_de_canal(self, canal_id):
        if not self.catalogo:
            return None
        canal = self.catalogo.canal_por_id(canal_id)
        if not canal:
            return None
        return (canal.get("epg_channel_id") or "").strip() or None

    def _canales_por_epg_id(self):
        """{epg_channel_id: [stream_id, ...]}. Un mismo EPG sirve a varios
        canales (la versión HD y la SD del mismo, sin ir más lejos)."""
        mapa = {}
        if not self.catalogo:
            return mapa
        for c in self.catalogo.canales():
            epg_id = (c.get("epg_channel_id") or "").strip()
            cid = c.get("stream_id")
            if epg_id and cid is not None:
                mapa.setdefault(epg_id, []).append(int(cid))
        return mapa

    def _conexion(self):
        conn = sqlite3.connect(self.config.epg_path, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _inicializar_db(self):
        with self._conexion() as con:
            con.executescript(_SQL_CREAR)
            self._migrar_normalizado(con)

    @staticmethod
    def _migrar_normalizado(con):
        """Gana la columna `titulo_normalizado` y rellena lo que hubiera.

        Buscar «sin tildes ni mayúsculas» sobre decenas de miles de filas a
        base de `LIKE` y filtrar en Python salía caro en cuanto el EPG era de
        verdad (la parrilla de una semana entera); se optó por guardar el
        título normalizado al insertar y migrar las filas viejas de una vez.
        """
        try:
            con.execute(_SQL_NUEVA_COLUMNA)
            nuevas = True
        except sqlite3.OperationalError:
            nuevas = False       # la base ya venía con la columna
        faltan = con.execute(
            "SELECT COUNT(*) FROM programas WHERE titulo_normalizado IS NULL"
        ).fetchone()[0]
        if nuevas or faltan:
            # SQLite no sabe quitar tildes: se le presta la misma función que
            # usa el catálogo, para que buscar «Telediario» encuentre
            # «TELEDIARIO» y «Fútbol» no se quede en nada.
            con.create_function("sin_tildes", 1, _sin_tildes)
            con.execute("UPDATE programas SET titulo_normalizado = sin_tildes(titulo) "
                        "WHERE titulo_normalizado IS NULL")
        con.commit()

    def _cliente_xtream(self):
        if self._cliente:
            return self._cliente
        p = self.config.datos_panel()
        if not p["url"] or not p["usuario"] or not p["contrasena"]:
            return None
        return XtreamClient(p["url"], p["usuario"], p["contrasena"],
                            user_agent=p["user_agent"], output=p["formato"])

    # ---- consultas -----------------------------------------------------
    def ahora_y_luego(self, ventana_h=8):
        """Devuelve {canal_id: (ahora, luego)} para todos los canales.

        `ahora` y `luego` son diccionarios `{"titulo", "inicio_ts", "fin_ts"}`
        o `None`: con las horas se puede pintar la barra de progreso del
        programa en curso, y la API de canales las devuelve tal cual. Antes
        devolvían solo el título y la pregunta «¿en qué minuto de Telecinco
        estoy?» no tenía respuesta.

        Se cruza por `epg_channel_id`, que es como viene el XMLTV, y se expande
        a todos los canales que usen ese mismo EPG. Lo que se pide a sqlite es
        solo la ventana que hace falta para saber qué hay ahora y qué viene
        después; la parrilla entera son decenas de miles de filas.
        """
        ahora = int(time.time())
        limite = ahora + ventana_h * 3600
        por_epg = self._canales_por_epg_id()
        con = self._conexion()
        try:
            cur = con.execute(
                "SELECT canal_id, epg_channel_id, titulo, inicio_ts, fin_ts "
                "FROM programas WHERE fin_ts > ? AND inicio_ts < ? "
                "ORDER BY inicio_ts",
                (ahora, limite))
            filas = cur.fetchall()
        finally:
            con.close()

        # Agrupar por destino: cada fila puede valer para varios canales.
        por_canal = {}
        for canal_id, epg_id, titulo, inicio, fin in filas:
            destinos = []
            if canal_id is not None:
                destinos.append(int(canal_id))
            if epg_id:
                destinos.extend(por_epg.get(epg_id, []))
            for cid in destinos:
                por_canal.setdefault(cid, []).append((titulo, inicio, fin))

        resultado = {}
        for cid, programas in por_canal.items():
            ahora_prog = None
            luego_prog = None
            for titulo, inicio, fin in programas:
                if inicio <= ahora < fin and ahora_prog is None:
                    ahora_prog = {"titulo": titulo or "", "inicio_ts": inicio,
                                  "fin_ts": fin}
                elif inicio > ahora and luego_prog is None:
                    luego_prog = {"titulo": titulo or "", "inicio_ts": inicio,
                                  "fin_ts": fin}
                if ahora_prog and luego_prog:
                    break
            if ahora_prog or luego_prog:
                resultado[cid] = (ahora_prog, luego_prog)
        return resultado

    def programacion_canal(self, canal_id, horas=48):
        """Devuelve la parrilla de un canal. Si no la tiene, la pide a demanda."""
        canal_id = int(canal_id)
        epg_id = self._epg_id_de_canal(canal_id)
        ahora = int(time.time())
        limite = ahora + horas * 3600
        con = self._conexion()
        try:
            if epg_id:
                cur = con.execute(
                    "SELECT titulo, descripcion, inicio_ts, fin_ts FROM programas "
                    "WHERE (canal_id = ? OR epg_channel_id = ?) "
                    "AND fin_ts > ? AND inicio_ts < ? ORDER BY inicio_ts",
                    (canal_id, epg_id, ahora, limite))
            else:
                cur = con.execute(
                    "SELECT titulo, descripcion, inicio_ts, fin_ts FROM programas "
                    "WHERE canal_id = ? AND fin_ts > ? AND inicio_ts < ? "
                    "ORDER BY inicio_ts",
                    (canal_id, ahora, limite))
            filas = [
                {"titulo": t, "descripcion": d, "inicio_ts": i, "fin_ts": f}
                for t, d, i, f in cur
            ]
            if filas:
                return filas
        finally:
            con.close()

        # No hay nada: pedir por get_simple_data_table.
        return self._cargar_simple(canal_id, ahora, limite)

    def _cargar_simple(self, canal_id, desde, hasta):
        cli = self._cliente_xtream()
        if not cli:
            return []
        try:
            programas = cli.get_simple_data_table(canal_id)
            self._insertar(canal_id, programas)
            # Se guarda todo lo que manda el panel, pero se devuelve solo lo que
            # queda por delante: hay paneles que sirven la parrilla de la semana
            # pasada, y sin este filtro la ficha del canal enseñaba programas de
            # hace ocho días como si fueran los de esta noche.
            vivos = [p for p in programas
                     if p.get("fin_ts", 0) > desde and p.get("inicio_ts", 0) < hasta]
            vivos.sort(key=lambda p: p.get("inicio_ts", 0))
            if programas and not vivos:
                self.log.info("el panel solo tiene EPG viejo para el canal %s "
                              "(%d programas, el último acaba el %s)",
                              canal_id, len(programas),
                              time.strftime("%d/%m/%Y",
                                            time.localtime(max(p["fin_ts"] for p in programas))))
            return vivos
        except Exception as e:
            if self._salud:
                self._salud.fallo("epg", e)
            self.log.warning("no se pudo cargar EPG del canal %s: %s", canal_id, e)
            return []

    def buscar(self, q_normalizado, desde_ts, hasta_ts, tope=_BUSCAR_TOPE_FILAS):
        """Filas cuyo título normalizado contiene `q_normalizado` en la ventana.

        Devuelve (filas, total). El `LIKE` lleva escapados `%` y `_`: quien
        busca un porcentaje no debería conseguir buscarse media parrilla. Las
        filas salen cruzadas con el catálogo por el que llama, porque aquí se
        ignora qué canal es cada `epg_channel_id`.
        """
        patron = "%" + (q_normalizado.replace("\\", "\\\\")
                        .replace("%", "\\%").replace("_", "\\_")) + "%"
        condicion = ("titulo_normalizado LIKE ? ESCAPE '\\' "
                     "AND fin_ts > ? AND inicio_ts < ?")
        con = self._conexion()
        try:
            total = con.execute(
                "SELECT COUNT(*) FROM programas WHERE " + condicion,
                (patron, desde_ts, hasta_ts)).fetchone()[0]
            cur = con.execute(
                "SELECT canal_id, epg_channel_id, titulo, descripcion, "
                "inicio_ts, fin_ts FROM programas WHERE " + condicion +
                " ORDER BY inicio_ts LIMIT ?",
                (patron, desde_ts, hasta_ts, tope))
            return cur.fetchall(), total
        finally:
            con.close()

    def asegurar(self, canal_ids, maximo=50):
        """Trae en segundo plano la parrilla de estos canales, si les falta.

        Existe para la lista: los paneles que no sirven un `xmltv.php` completo
        —alguno suelta un canal y se corta— dejan la columna «ahora»
        vacía para siempre, porque pedir la parrilla de 1.755 canales uno a uno
        no es plan. Pero cuando el usuario busca o filtra por grupo, lo que
        queda en pantalla son unos pocos, y esos sí se pueden pedir: cada uno
        tarda un suspiro. Se piden como mucho `maximo`, y a la vuelta ya están
        en la caché.
        """
        ids = [int(c) for c in canal_ids][:maximo]
        if not ids or self._rellenando:
            return
        ahora = int(time.time())
        con = self._conexion()
        try:
            faltan = []
            for cid in ids:
                hay = con.execute(
                    "SELECT 1 FROM programas WHERE canal_id = ? AND fin_ts > ? LIMIT 1",
                    (cid, ahora)).fetchone()
                if not hay and (ahora - self._pedidos.get(cid, 0)) > 3600:
                    faltan.append(cid)
        finally:
            con.close()
        if not faltan:
            return

        self._rellenando = True

        def trabajo():
            try:
                for cid in faltan:
                    self._pedidos[cid] = int(time.time())
                    self._cargar_simple(cid, int(time.time()), int(time.time()) + 48 * 3600)
                self.log.info("EPG pedido para %d canales de la lista", len(faltan))
                if self._salud:
                    self._salud.exito("epg")
            except Exception as e:
                if self._salud:
                    self._salud.fallo("epg", e)
                self.log.warning("no se pudo rellenar el EPG de la lista: %s", e)
            finally:
                self._rellenando = False

        threading.Thread(target=trabajo, daemon=True).start()

    def total_programas(self):
        """Cuántos programas hay en la caché, para /estado."""
        try:
            con = self._conexion()
            try:
                return con.execute("SELECT COUNT(*) FROM programas").fetchone()[0]
            finally:
                con.close()
        except sqlite3.Error:
            return 0

    # ---- inserción -----------------------------------------------------
    def _insertar(self, canal_id, programas, epg_id=None):
        if not programas:
            return
        con = self._conexion()
        try:
            # Borrar programas antiguos del mismo canal para no acumular.
            con.execute("DELETE FROM programas WHERE canal_id = ?", (canal_id,))
            datos = []
            for p in programas:
                titulo = p.get("titulo", "")
                datos.append((
                    canal_id,
                    epg_id or str(canal_id),
                    titulo,
                    p.get("descripcion", ""),
                    int(p.get("inicio_ts", 0)),
                    int(p.get("fin_ts", 0)),
                    _sin_tildes(titulo),
                ))
            con.executemany(
                "INSERT INTO programas (canal_id, epg_channel_id, titulo, descripcion, "
                "inicio_ts, fin_ts, titulo_normalizado) VALUES (?, ?, ?, ?, ?, ?, ?)", datos)
            con.commit()
        finally:
            con.close()

    # ---- xmltv en segundo plano ----------------------------------------
    def refrescar_xmltv(self, cliente=None, limite_s=None):
        if self._refrescando:
            return
        self._refrescando = True
        plazo = limite_s if limite_s is not None else _PLAZO_XMLTV_S

        def trabajo():
            try:
                cli = cliente or self._cliente_xtream()
                if not cli:
                    return
                flujo = cli.xmltv_flujo(limite_s=plazo, limite_bytes=_TOPE_XMLTV)
                try:
                    cuantos = self._volcar_xmltv(flujo)
                finally:
                    try:
                        flujo.close()
                    except Exception:
                        pass
                if getattr(flujo, "cortado", False):
                    self.log.warning(
                        "EPG XMLTV: el panel lo sirve tan despacio que en %d s solo "
                        "dio para %d programas; se guarda lo que llegó", plazo, cuantos)
                else:
                    self.log.info("EPG XMLTV actualizado: %d programas", cuantos)
                # Cortado o entero, algo bueno hubo: el panel contestó y se
                # guardó programación. El fallo de verdad es la excepción.
                if self._salud:
                    self._salud.exito("epg", {"programas": cuantos})
            except Exception as e:
                if self._salud:
                    self._salud.fallo("epg", e)
                self.log.warning("fallo al actualizar XMLTV: %s", e)
            finally:
                self._refrescando = False

        threading.Thread(target=trabajo, daemon=True).start()

    def _volcar_xmltv(self, flujo):
        """Parsea el XMLTV según llega y lo va volcando a sqlite3.

        Se guarda por `epg_channel_id`, que es el único identificador que trae
        el XMLTV; el cruce con el canal lo hace la consulta, con el catálogo
        delante. La tabla vieja no se borra hasta tener el primer lote bueno:
        si el panel devuelve un XMLTV vacío o roto, más vale la parrilla de hace
        seis horas que ninguna.

        El XML puede quedarse a medias —se acabó el plazo— y entonces el
        analizador se queja del final inesperado. No es un fallo: se da por
        bueno lo que ya se había leído, que es justo lo que se quería.
        """
        if flujo is None:
            return 0
        con = self._conexion()
        insertados = 0
        lote = []
        estado = {"vaciada": False}

        def suelta(lote):
            if not lote:
                return 0
            if not estado["vaciada"]:
                # Solo lo que vino del XMLTV (esas filas no llevan canal_id).
                # Lo pedido canal a canal se respeta: con paneles como el de este
                # proyecto, que del XMLTV sueltan un canal y se cortan, era lo
                # único que había y el refresco de cada seis horas lo borraba.
                con.execute("DELETE FROM programas WHERE canal_id IS NULL")
                estado["vaciada"] = True
            con.executemany(
                "INSERT INTO programas (canal_id, epg_channel_id, titulo, "
                "descripcion, inicio_ts, fin_ts, titulo_normalizado) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)", lote)
            con.commit()
            return len(lote)

        try:
            contexto = iter(ET.iterparse(flujo, events=("start", "end")))
            evento, raiz = next(contexto)
            for evento, elem in contexto:
                if evento != "end":
                    continue
                tag = elem.tag.split("}")[-1] if "}" in elem.tag else elem.tag
                if tag != "programme":
                    if tag == "channel":
                        elem.clear()
                    continue

                epg_id = elem.get("channel")
                inicio = self._parsear_ts(elem.get("start"))
                fin = self._parsear_ts(elem.get("stop"))
                if not epg_id or not inicio or not fin:
                    elem.clear()
                    continue
                titulo = ""
                desc = ""
                for hijo in elem:
                    ctag = hijo.tag.split("}")[-1] if "}" in hijo.tag else hijo.tag
                    if ctag == "title" and hijo.text:
                        titulo = hijo.text.strip()
                    elif ctag == "desc" and hijo.text:
                        desc = hijo.text.strip()
                lote.append((None, epg_id, titulo, desc, inicio, fin,
                             _sin_tildes(titulo)))
                elem.clear()
                raiz.clear()

                if len(lote) >= 2000:
                    insertados += suelta(lote)
                    lote = []
            insertados += suelta(lote)
        except ET.ParseError:
            insertados += suelta(lote)          # se cortó: vale lo que haya
        finally:
            try:
                con.commit()
            finally:
                con.close()
        return insertados

    @staticmethod
    def _parsear_ts(valor):
        """Convierte '20260901210000 +0200' a época UTC.

        Casi todos los paneles mandan el desplazamiento; alguno lo omite. Sin
        zona no queda más remedio que suponer, y se supone la del servidor que
        corre el grabador, que es la que el usuario tiene en la cabeza.
        """
        if not valor:
            return None
        valor = valor.strip()
        for formato in ("%Y%m%d%H%M%S %z", "%Y%m%d%H%M%S"):
            try:
                dt = datetime.strptime(valor, formato)
            except ValueError:
                continue
            return int(dt.timestamp())
        return None
