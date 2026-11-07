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


def conectar(ruta: Path) -> sqlite3.Connection:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(ruta, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def inicializar(conn: sqlite3.Connection, tablas: list[str], version: int = 1) -> None:
    """Crea el esquema base y las tablas de los módulos registrados."""
    conn.executescript(ESQUEMA_BASE)
    for ddl in tablas:
        conn.executescript(ddl)

    fila = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
    actual = fila["v"] if fila else None
    if actual != version:
        conn.execute(
            "INSERT INTO schema_version (version, aplicado_en) VALUES (?, datetime('now'))",
            (version,),
        )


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
