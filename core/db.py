"""SQLite del plano operativo y derivado (ADR 001).

Reglas que este módulo hace cumplir:
  - WAL activado: lecturas y escritura no se bloquean.
  - Cada módulo declara sus tablas; aquí sólo se aplican.
  - `schema_version` permite que el portátil detecte un esquema viejo y
    reconstruya en vez de migrar (ADR 001, regla 3).
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

ESQUEMA_BASE = """
CREATE TABLE IF NOT EXISTS schema_version (
    version    INTEGER NOT NULL,
    aplicado_en TEXT NOT NULL
);
"""

# Las preferencias de usuario (S1, S2, S3) van en el esquema base y no en las
# tablas de un módulo: no son de ningún módulo, las lee el shell en **cada**
# pantalla para pintar el `<html>`, y cualquier base que la app abra tiene que
# tenerlas. Con `IF NOT EXISTS` la migración se aplica en cada arranque y no
# toca lo guardado.
ESQUEMA_PREFERENCIAS = """
CREATE TABLE IF NOT EXISTS preferencias (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
"""

# La bandeja de Telegram (A15) también va en el esquema base y no en las tablas
# de un módulo: el bot no conoce a ningún módulo por su nombre (ADR 003, regla
# 1), y lo que llega tiene que quedar guardado aunque el módulo que lo atendía
# esté comentado en el registro. Si la bandeja viviera en un módulo, borrar ese
# módulo se llevaría por delante los mensajes que todavía no se clasificaron.
#
# `telegram_update` guarda **antes** de despachar y `estado` se marca después.
# El `update_id` es la clave primaria porque Telegram entrega *al menos una vez*:
# el mismo update puede volver y no puede duplicarse.
#
# `telegram_estado` es el estado operativo del bot —hoy sólo el `offset`—, y no
# se mezcla con `preferencias`: aquello es lo que el usuario elige en Opciones y
# esto es lo que el bot necesita para no repetir ni saltar mensajes al reiniciar.
ESQUEMA_TELEGRAM = """
CREATE TABLE IF NOT EXISTS telegram_update (
    update_id   INTEGER PRIMARY KEY,
    chat_id     INTEGER,
    user_id     INTEGER,
    message_id  INTEGER,
    texto       TEXT NOT NULL DEFAULT '',
    recibido_at TEXT NOT NULL,
    estado      TEXT NOT NULL DEFAULT 'pendiente',
    destino     TEXT,
    respuesta   TEXT,
    motivo      TEXT,
    -- Qué es el mensaje, no a qué módulo fue: la etiqueta con la que el panel
    -- deja entrar filtrado (`odd/tasks/telegram-clasificacion.md`, S2). Nula en
    -- una fila que todavía no se despachó, que es lo mismo que sin clasificar.
    clasificacion TEXT,
    -- Lo que dedujo el bot, escrito una sola vez. Si el usuario corrige la
    -- etiqueta, ésta se queda: la diferencia entre las dos es el dato que dice
    -- dónde están mal las reglas de deducción (S6). Nula en una fila cuya
    -- deducción no se conoce —las de antes de la columna—: no se adivina.
    clasificacion_sugerida TEXT,
    -- Cuándo el usuario hizo algo con esta fila. Es la acción manual la que la
    -- saca de la bandeja, no el estado: que el bot ya la haya ingerido no es
    -- que el usuario la haya visto (S6).
    revisado_at TEXT,
    -- El adjunto que trajo el mensaje, para poder volver a pedirlo (S4). La
    -- bandeja no lo descarga: guarda con qué pedirlo. `adjunto_file_id` es lo
    -- que se le pasa a `getFile` para la miniatura —de una foto, el del tamaño
    -- mayor— y caduca, así que se pide al pintar en vez de copiarse a disco.
    -- `adjunto_nombre`, `adjunto_mime` y `adjunto_bytes` son del documento.
    --
    -- Vacías y en 0, no `NULL`: no traer adjunto es un dato sabido, no uno que
    -- falte, y así la pantalla no distingue dos ausencias que son lo mismo.
    adjunto_tipo    TEXT NOT NULL DEFAULT '',
    adjunto_file_id TEXT NOT NULL DEFAULT '',
    adjunto_nombre  TEXT NOT NULL DEFAULT '',
    adjunto_mime    TEXT NOT NULL DEFAULT '',
    adjunto_bytes   INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS telegram_update_estado
    ON telegram_update (estado, update_id);

CREATE TABLE IF NOT EXISTS telegram_estado (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);
"""

# Un recordatorio no es una nota: tiene dos momentos. `vence_en` es cuándo hay
# que entregar y `avisa_en` desde cuándo empieza a avisar; separarlos es lo que
# permite decir «entrego el 12» y «avisame el 9». `repite` guarda que el aviso
# vuelve cada día hasta que el usuario lo marque —y no que el recordatorio se
# repita—, porque una entrega de clase se hace una sola vez
# (`odd/tasks/recordatorios.md`, S2).
#
# `estado` es un valor cerrado: `pendiente`, `avisado`, `entregado`, `anulado`.
# `anulado` existe para que borrar sea un estado visible y no un `DELETE` que se
# lleva el historial de qué se entregó.
#
# Las fechas son texto `AAAA-MM-DD HH:MM` en hora local. Comparar cadenas
# ordena fechas sin conversión ni zona, y es lo que hace que un aviso vencido se
# encuentre con un `WHERE avisa_en <= ?` sin sacar filas de más.
ESQUEMA_RECORDATORIOS = """
CREATE TABLE IF NOT EXISTS recordatorio (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    titulo     TEXT    NOT NULL,
    -- Asignatura o proyecto. Es por donde se consulta «las entregas de
    -- Historia», y por eso agrupa la respuesta (S5).
    categoria  TEXT    NOT NULL DEFAULT '',
    vence_en   TEXT    NOT NULL,
    avisa_en   TEXT    NOT NULL,
    repite     INTEGER NOT NULL DEFAULT 1,
    estado     TEXT    NOT NULL DEFAULT 'pendiente',
    creado_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS recordatorio_vence
    ON recordatorio (estado, vence_en);

-- Cada aviso enviado es una fila, no una columna: un recordatorio avisa todos
-- los días hasta que se entrega, y `message_id` es lo que permite reconocer la
-- reacción del usuario a *ese* mensaje (`message_reaction`) y darlo por
-- atendido sin teclear nada (S3).
CREATE TABLE IF NOT EXISTS recordatorio_aviso (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    recordatorio_id INTEGER NOT NULL REFERENCES recordatorio (id) ON DELETE CASCADE,
    message_id      INTEGER NOT NULL DEFAULT 0,
    enviado_at      TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS recordatorio_aviso_message
    ON recordatorio_aviso (message_id);

-- Un día enviado es una fila, y la clave primaria es el día: la agenda de hoy
-- no puede salir dos veces ni por un reinicio ni porque el bucle dé otra vuelta
-- (`buzon-nube.md`, S7). `message_id` en 0 es un envío que falló, y `intentos`
-- es lo que impide martillar a Telegram todo el día cuando falla: se reintenta
-- hasta un techo y se rinde, que es más honesto que un silencio o un bucle.
CREATE TABLE IF NOT EXISTS agenda_envio (
    dia        TEXT    PRIMARY KEY,
    enviado_at TEXT    NOT NULL,
    message_id INTEGER NOT NULL DEFAULT 0,
    atrasada   INTEGER NOT NULL DEFAULT 0,
    intentos   INTEGER NOT NULL DEFAULT 1
);
"""

# La pregunta abierta del intérprete (`telegram-interprete.md`, S5 y S11) va en
# el esquema base por la misma razón que la bandeja: es del bot —algo que quedó
# esperando respuesta en un chat— y no de un módulo, y tiene que sobrevivir a un
# reinicio. Lo que se pregunta a las 16:32 se contesta a las 16:39, y la pasada
# del buzón puede procesar esa respuesta horas después; en memoria del proceso
# la pregunta se perdía en el reinicio y la respuesta caía en la captura.
#
# `clase` distingue las dos cosas que quedan abiertas: `frase` es lo que el
# usuario dijo de un recordatorio al que le falta un dato, y `propuesta` es el
# comando que espera el «sí» del ruteo (S11). Una tabla con una columna y no dos
# tablas: el chat y el reloj son los mismos, y así hay un solo sitio donde mirar
# qué está pendiente.
#
# `frase` guarda **la frase acumulada**, no el título: «recordar X» + «mañana» se
# guarda como «recordar X mañana», y la tercera respuesta ve el encargo completo
# en vez de perder los fragmentos anteriores.
#
# `visto_en` es la hora de Madrid en texto `AAAA-MM-DD HH:MM:SS`, como el resto
# de las fechas: una pregunta vencida se descarta y se olvida.
ESQUEMA_ASISTENTE = """
CREATE TABLE IF NOT EXISTS asistente_pendiente (
    chat_id  INTEGER PRIMARY KEY,
    clase    TEXT    NOT NULL DEFAULT 'frase',
    frase    TEXT    NOT NULL DEFAULT '',
    destino  TEXT    NOT NULL DEFAULT '',
    texto    TEXT    NOT NULL DEFAULT '',
    comando  TEXT    NOT NULL DEFAULT '',
    visto_en TEXT    NOT NULL
);
"""

# Índice derivado y cola de cuarentena del Segundo Cerebro (`core/cerebro.py`).
# El Markdown del vault sigue siendo la fuente de verdad (ADR 001): estas
# tablas son reconstruibles desde disco salvo `cerebro_cuarentena`, que guarda
# propuestas pendientes de revisión para el fin de semana o bajo demanda.
ESQUEMA_CEREBRO = """
CREATE TABLE IF NOT EXISTS cerebro_nota (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    vault             TEXT    NOT NULL,
    ruta              TEXT    NOT NULL,
    titulo            TEXT    NOT NULL,
    carpeta           TEXT    NOT NULL DEFAULT '',
    tags              TEXT    NOT NULL DEFAULT '[]',
    encabezados       TEXT    NOT NULL DEFAULT '[]',
    resumen           TEXT    NOT NULL DEFAULT '',
    palabras          INTEGER NOT NULL DEFAULT 0,
    tiene_frontmatter INTEGER NOT NULL DEFAULT 0,
    mtime             REAL    NOT NULL DEFAULT 0,
    sha256            TEXT    NOT NULL DEFAULT '',
    indexado_en       TEXT    NOT NULL,
    UNIQUE (vault, ruta)
);

CREATE VIRTUAL TABLE IF NOT EXISTS cerebro_fts USING fts5(
    vault UNINDEXED,
    ruta UNINDEXED,
    titulo,
    encabezados,
    tags,
    cuerpo,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS cerebro_enlace (
    vault        TEXT NOT NULL,
    origen_ruta  TEXT NOT NULL,
    destino_raw  TEXT NOT NULL,
    destino_ruta TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (vault, origen_ruta, destino_raw)
);

CREATE INDEX IF NOT EXISTS cerebro_enlace_destino
    ON cerebro_enlace (vault, destino_ruta);

CREATE TABLE IF NOT EXISTS cerebro_cuarentena (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    clave          TEXT    NOT NULL UNIQUE,
    tipo           TEXT    NOT NULL,
    vault          TEXT    NOT NULL DEFAULT 'general',
    ruta           TEXT    NOT NULL DEFAULT '',
    peticion       TEXT    NOT NULL,
    motivo         TEXT    NOT NULL DEFAULT '',
    contexto_citas TEXT    NOT NULL DEFAULT '[]',
    estado         TEXT    NOT NULL DEFAULT 'pendiente'
                   CHECK (estado IN ('pendiente', 'propuesta_lista', 'aprobada', 'descartada')),
    propuesta      TEXT    NOT NULL DEFAULT '',
    modelo_usado   TEXT    NOT NULL DEFAULT '',
    creado_en      TEXT    NOT NULL,
    procesado_en   TEXT    NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS cerebro_cuarentena_estado
    ON cerebro_cuarentena (estado, id);

CREATE TABLE IF NOT EXISTS cerebro_embedding (
    vault          TEXT NOT NULL,
    ruta           TEXT NOT NULL,
    modelo         TEXT NOT NULL,
    dim            INTEGER NOT NULL,
    vector         BLOB NOT NULL,
    actualizado_at TEXT NOT NULL,
    PRIMARY KEY (vault, ruta)
);
"""


def conectar(ruta: Path) -> sqlite3.Connection:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(ruta, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _asegurar_columna(
    conn: sqlite3.Connection, tabla: str, columna: str, tipo: str
) -> bool:
    """Agrega una columna si falta. Devuelve si hubo que agregarla.

    `CREATE TABLE IF NOT EXISTS` no toca una tabla que ya existe, así que una
    base anterior a una columna nueva se queda sin ella para siempre. Es lo que
    pasa con `telegram_update.clasificacion` en la base del usuario. `ADD
    COLUMN` de una columna anulable es aditivo: no reescribe ninguna fila y no
    puede perder datos.

    Si la tabla todavía no existe no hay nada que añadir: la crea el DDL, ya con
    la columna. `PRAGMA table_info` de una tabla que no existe no falla, devuelve
    nada, así que sin este `if` el `ALTER TABLE` sería el que reventara.
    """
    nombres = {fila["name"] for fila in conn.execute(f"PRAGMA table_info({tabla})")}
    if not nombres:
        return False
    if columna in nombres:
        return False
    conn.execute(f"ALTER TABLE {tabla} ADD COLUMN {columna} {tipo}")
    return True


def inicializar(
    conn: sqlite3.Connection, tablas: list[str], version: int = 1
) -> str:
    """Crea el esquema base y las tablas de los módulos registrados.

    Devuelve qué hizo con `schema_version`: `"creada"` en la primera migración,
    `"actualizada"` si la base era más vieja que el código, `"igual"` si ya
    estaba al día y `"futura"` si es **más nueva**. Con una base futura no se
    escribe nada y no se levanta: el código viejo no sabe qué columnas nuevas
    hay y adivinar sí corrompe, pero un error dejaría la app sin arrancar al
    volver atrás de un `git checkout`. El aviso lo da el llamante; desde acá no
    se imprime ni se registra nada.
    """
    conn.executescript(ESQUEMA_BASE)
    conn.executescript(ESQUEMA_PREFERENCIAS)
    conn.executescript(ESQUEMA_TELEGRAM)
    conn.executescript(ESQUEMA_RECORDATORIOS)
    conn.executescript(ESQUEMA_ASISTENTE)
    conn.executescript(ESQUEMA_CEREBRO)
    # Una base que ya tenía la bandeja no gana la columna con el script de
    # arriba, y sin ella no hay clasificación primaria que leer.
    _asegurar_columna(conn, "telegram_update", "clasificacion", "TEXT")
    # La marca de acción manual y la apuesta del bot (S6). Las filas que ya
    # estaban quedan con las dos en `NULL`: no consta que el usuario las haya
    # revisado ni qué había deducido el bot, y rellenarlas inventaría historia.
    _asegurar_columna(conn, "telegram_update", "revisado_at", "TEXT")
    _asegurar_columna(conn, "telegram_update", "clasificacion_sugerida", "TEXT")
    # El adjunto (S4). Una base que ya tenía la bandeja no gana estas columnas
    # con el script de arriba, y sin `adjunto_file_id` no hay con qué pedir la
    # miniatura: las filas de antes quedan con las cinco vacías, que es la
    # verdad —de esos mensajes no se guardó el archivo—, y las nuevas se llenan
    # al guardar. `NOT NULL DEFAULT` y no `NULL`: un mensaje sin adjunto tiene
    # que guardarse igual que hoy, sin estrenar ausencias ambiguas.
    _asegurar_columna(
        conn, "telegram_update", "adjunto_tipo", "TEXT NOT NULL DEFAULT ''"
    )
    _asegurar_columna(
        conn, "telegram_update", "adjunto_file_id", "TEXT NOT NULL DEFAULT ''"
    )
    _asegurar_columna(
        conn, "telegram_update", "adjunto_nombre", "TEXT NOT NULL DEFAULT ''"
    )
    _asegurar_columna(
        conn, "telegram_update", "adjunto_mime", "TEXT NOT NULL DEFAULT ''"
    )
    _asegurar_columna(
        conn, "telegram_update", "adjunto_bytes", "INTEGER NOT NULL DEFAULT 0"
    )
    for ddl in tablas:
        conn.executescript(ddl)

    fila = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
    actual = fila["v"] if fila else None

    if actual is None:
        resultado = "creada"
    elif actual < version:
        resultado = "actualizada"
    elif actual > version:
        # Base de una versión posterior: se deja como está.
        return "futura"
    else:
        return "igual"

    conn.execute(
        "INSERT INTO schema_version (version, aplicado_en) VALUES (?, datetime('now'))",
        (version,),
    )
    return resultado


@contextmanager
def transaccion(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Transacción explícita. Un `commands` tiene que ser idempotente y atómico."""
    conn.execute("BEGIN")
    try:
        yield conn
    except Exception:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
