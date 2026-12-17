"""`schema_version` decide en las dos direcciones, no sólo con `!=`.

Lo que puede romperse en silencio: una base *más vieja que el código* tiene que
reconstruir el esquema derivado —los `CREATE TABLE IF NOT EXISTS` ya son
idempotentes— y anotar la versión; una *más nueva* no puede escribir nada,
porque el código viejo no sabe qué columnas nuevas hay y adivinar corrompe. Hoy
sólo se compara `!=`, así que la base futura gana una fila en cada arranque y la
vieja no se reporta nunca.

Las cuatro direcciones se miden por lo que quedó guardado, no por lo que la
función dice: la fila de `schema_version` y los datos que ya estaban.
"""

from __future__ import annotations

from core import db


def _version(tmp_path):
    conn = db.conectar(tmp_path / "victoria.db")
    return conn


def _filas(conn):
    """Las filas de `schema_version`, tal cual quedaron guardadas."""
    return [
        (f["version"], f["aplicado_en"])
        for f in conn.execute(
            "SELECT version, aplicado_en FROM schema_version ORDER BY version"
        )
    ]


def _tablas(conn):
    return {
        f["name"]
        for f in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def test_una_base_sin_version_se_crea_y_anota_la_version_del_codigo(tmp_path):
    """Primer arranque: una sola fila, la versión del código."""
    conn = _version(tmp_path)
    try:
        assert db.inicializar(conn, [], version=1) == "creada"
        assert [v for v, _ in _filas(conn)] == [1]
    finally:
        conn.close()


def test_una_base_al_dia_no_escribe_nada(tmp_path):
    """`==`: el arranque siguiente no toca la tabla ni sus marcas de tiempo."""
    conn = _version(tmp_path)
    try:
        db.inicializar(conn, [], version=1)
        antes = _filas(conn)

        assert db.inicializar(conn, [], version=1) == "igual"
        assert _filas(conn) == antes
    finally:
        conn.close()


def test_una_base_vieja_reconstruye_el_esquema_y_anota_la_version_nueva(tmp_path):
    """`<`: se aplica el esquema derivado y se anota la versión del código."""
    conn = _version(tmp_path)
    try:
        db.inicializar(conn, [], version=1)
        conn.execute("DROP TABLE IF EXISTS preferencias")

        assert db.inicializar(conn, [], version=2) == "actualizada"
        assert [v for v, _ in _filas(conn)] == [1, 2]
        assert "preferencias" in _tablas(conn)
    finally:
        conn.close()


def test_una_base_futura_no_escribe_nada_ni_levanta(tmp_path):
    """`>`: el código viejo no adivina columnas nuevas; no escribe y no falla."""
    conn = _version(tmp_path)
    try:
        db.inicializar(conn, [], version=5)
        antes = _filas(conn)

        assert db.inicializar(conn, [], version=1) == "futura"
        assert _filas(conn) == antes
    finally:
        conn.close()


def test_una_base_futura_no_gana_una_fila_por_arranque(tmp_path):
    """El defecto medido: dos arranques más no dejan dos filas de la versión 1."""
    conn = _version(tmp_path)
    try:
        db.inicializar(conn, [], version=5)
        conn.execute(
            "INSERT INTO preferencias (clave, valor) VALUES ('tema', 'oscuro')"
        )
        antes = _filas(conn)

        assert db.inicializar(conn, [], version=1) == "futura"
        assert db.inicializar(conn, [], version=1) == "futura"

        assert _filas(conn) == antes
        assert [v for v, _ in _filas(conn)] == [5]
        assert conn.execute("SELECT valor FROM preferencias").fetchone()["valor"] == (
            "oscuro"
        )
    finally:
        conn.close()
