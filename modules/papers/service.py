"""Papers: el feed de papers y su resumen. Por ahora, el esqueleto (T1).

Lo que este archivo decide y todavía no hace:

  - **La fuente es T2.** Aquí no hay HTTP: el feed se lee de la tabla y una
    tabla vacía es una lista vacía. Cuando T2 traiga arXiv, la consulta y el
    parseo del Atom entran acá, no en el módulo.
  - **El resumen es T4.** Nada de LLM en este archivo: el módulo declara
    `necesita_llm` y su `ruta_sin_llm`, y el router es quien decide qué modelo.
  - **La nota del vault es T5.** `CARPETA_VAULT` ya está declarada porque la
    carpeta es del módulo y no del usuario (regla dura 3): se escribe sólo en
    archivos que el módulo posee, y para eso hay que saber cuáles son.

Sin FastAPI y sin Jinja: este archivo se prueba solo, y por eso se prueba.
"""

from __future__ import annotations

import sqlite3

# La carpeta del vault donde el módulo deja sus notas (T5). Es suya: el módulo
# no escribe en las del usuario (regla dura 3), y por eso el nombre se decide
# acá y no en la pantalla.
CARPETA_VAULT = "Papers"

# El motivo del estado vacío, en un solo sitio: el feed y el estado no pueden
# decirlo distinto sin querer (la misma lección que `SIN_ARTICULO` del Lector).
MOTIVO_VACIO = (
    "Todavía no hay papers guardados: el feed se llena al refrescar y la fuente "
    "todavía no está conectada"
)

# Las dos tablas del módulo. Toda tabla lleva el prefijo `papers_` (ADR 003,
# regla 3) y el DDL es idempotente: se aplica en cada arranque y no toca lo
# guardado.
#
# `UNIQUE (fuente, id_externo)` es la clave natural de un paper, y es lo que
# hace idempotente el refresco de T2: el mismo paper visto dos veces se
# actualiza, no se duplica. `UNIQUE (paper_id)` es la misma decisión para el
# resumen: uno por paper, y `modelo` dice cuál lo escribió. Regenerarlo con otro
# modelo reemplaza el anterior en vez de dejar dos verdades sobre el mismo paper.
TABLAS = [
    """
    CREATE TABLE IF NOT EXISTS papers_paper (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        fuente      TEXT NOT NULL,               -- de dónde salió: "arxiv" en T2
        id_externo  TEXT NOT NULL,               -- el id de esa fuente
        titulo      TEXT NOT NULL,
        abstract    TEXT NOT NULL DEFAULT '',
        autores     TEXT NOT NULL DEFAULT '',    -- una lista de nombres, en JSON
        publicado   TEXT NOT NULL,               -- ISO, el día que dice la fuente
        url         TEXT NOT NULL,
        obtenido_en TEXT NOT NULL                -- ISO, cuándo lo trajo este equipo
    );
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS papers_paper_fuente ON papers_paper (fuente, id_externo);
    """,
    """
    CREATE TABLE IF NOT EXISTS papers_resumen (
        id       INTEGER PRIMARY KEY AUTOINCREMENT,
        paper_id INTEGER NOT NULL REFERENCES papers_paper (id) ON DELETE CASCADE,
        texto    TEXT NOT NULL,                  -- la síntesis, no el abstract recortado
        modelo   TEXT NOT NULL,                  -- qué modelo lo escribió
        creado   TEXT NOT NULL                   -- ISO
    );
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS papers_resumen_paper ON papers_resumen (paper_id);
    """,
]


def sin_red() -> dict:
    """El estado vacío con su motivo (S5).

    Sin conexión el módulo no se rompe: devuelve esto y el resto de la app sigue.
    T1 lo devuelve siempre, porque todavía no hay nada que consultar; T2 lo
    devolverá cuando la fuente no conteste. Una lista vacía nunca va sola: sin
    el motivo, la pantalla no distingue «no hay papers» de «esto está roto».
    """
    return {
        "papers": [],
        "motivo": MOTIVO_VACIO,
        "desde_cache": False,
        "obtenido_en": "",
    }


def leer_feed(conn: sqlite3.Connection) -> list[dict]:
    """Los papers guardados, el más nuevo primero.

    Vacío es un valor legítimo: significa que todavía no se consultó la fuente,
    no que algo falló. El motivo de ese vacío lo dice `sin_red()`.
    """
    filas = conn.execute(
        "SELECT id, fuente, id_externo, titulo, abstract, autores, publicado, url, "
        "obtenido_en FROM papers_paper ORDER BY publicado DESC, id DESC"
    ).fetchall()
    return [dict(fila) for fila in filas]
