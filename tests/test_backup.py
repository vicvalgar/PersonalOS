"""Tests de copias de seguridad.

Lo que se prueba no es que se copie un archivo: es que la copia **sirva**. Un
backup que nunca se restauró no es un backup (regla dura 9).
"""

from __future__ import annotations

import sqlite3

import pytest

from core import backup, db

TABLAS = [
    """
    CREATE TABLE IF NOT EXISTS weather_cache (
        celda TEXT PRIMARY KEY,
        obtenido_en TEXT NOT NULL,
        payload TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS inbox_update (
        update_id INTEGER PRIMARY KEY,
        texto TEXT
    );
    """,
]


def base_con_datos(ruta) -> None:
    conn = db.conectar(ruta)
    db.inicializar(conn, TABLAS)
    conn.execute("INSERT INTO weather_cache VALUES ('37.4,-6.1','x','{}')")
    conn.executemany(
        "INSERT INTO inbox_update (update_id, texto) VALUES (?, ?)",
        [(1, "uno"), (2, "dos"), (3, "tres")],
    )
    conn.close()


@pytest.fixture()
def entorno(tmp_path):
    ruta_db = tmp_path / "victoria.db"
    base_con_datos(ruta_db)
    return ruta_db, tmp_path / "backups"


# --- Crear ------------------------------------------------------------------

def test_crear_copia_la_base(entorno):
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino)
    assert r.ok
    assert r.ruta.is_file()
    assert r.ruta.stat().st_size > 0


def test_crear_sin_base_falla_con_motivo(tmp_path):
    r = backup.crear(tmp_path / "no-existe.db", tmp_path / "b")
    assert not r.ok
    assert "no existe la base" in r.detalle[0]


def test_la_copia_contiene_los_datos(entorno):
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino)

    conn = sqlite3.connect(r.ruta)
    try:
        assert conn.execute("SELECT COUNT(*) FROM inbox_update").fetchone()[0] == 3
        assert conn.execute("SELECT COUNT(*) FROM weather_cache").fetchone()[0] == 1
    finally:
        conn.close()


def test_la_etiqueta_aparece_en_el_nombre(entorno):
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino, etiqueta="pre-migracion")
    assert "pre-migracion" in r.ruta.name


# --- Verificar: el simulacro de restauración --------------------------------

def test_verificar_una_copia_buena(entorno):
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino)
    v = backup.verificar(r.ruta, ruta_db)
    assert v.ok
    assert v.tablas["inbox_update"] == 3


def test_verificar_detecta_un_archivo_que_no_es_sqlite(tmp_path):
    falso = tmp_path / "falsa.db"
    falso.write_bytes(b"esto no es una base de datos" * 100)
    v = backup.verificar(falso)
    assert not v.ok


def test_verificar_detecta_una_tabla_que_falta(entorno):
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino)

    # Se le quita una tabla a la copia.
    conn = sqlite3.connect(r.ruta)
    conn.execute("DROP TABLE inbox_update")
    conn.commit()
    conn.close()

    v = backup.verificar(r.ruta, ruta_db)
    assert not v.ok
    assert any("FALTAN" in d for d in v.detalle)


def test_verificar_detecta_mas_filas_que_el_original(entorno):
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino)

    conn = sqlite3.connect(r.ruta)
    conn.execute("INSERT INTO inbox_update VALUES (99, 'intruso')")
    conn.commit()
    conn.close()

    v = backup.verificar(r.ruta, ruta_db)
    assert not v.ok
    assert any("más filas" in d for d in v.detalle)


def test_verificar_sin_original_solo_comprueba_integridad(entorno):
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino)
    v = backup.verificar(r.ruta)
    assert v.ok
    assert any("sin original" in d for d in v.detalle)


# --- Rotación ---------------------------------------------------------------

def test_rotar_conserva_las_mas_recientes(entorno):
    ruta_db, destino = entorno
    for i in range(5):
        backup.crear(ruta_db, destino, etiqueta=f"n{i}")

    borradas = backup.rotar(destino, mantener=2)
    assert len(borradas) == 3
    assert len(backup.listar(destino)) == 2


# --- Restaurar --------------------------------------------------------------

def test_restaurar_sin_forzar_no_pisa(entorno):
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino)
    res = backup.restaurar(r.ruta, ruta_db)
    assert not res.ok
    assert any("--forzar" in d for d in res.detalle)


def test_restaurar_con_forzar_conserva_la_anterior(entorno):
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino)

    # Se ensucia la base viva después de la copia.
    conn = db.conectar(ruta_db)
    conn.execute("DELETE FROM inbox_update")
    conn.close()

    res = backup.restaurar(r.ruta, ruta_db, forzar=True)
    assert res.ok

    conn = db.conectar(ruta_db)
    try:
        assert conn.execute("SELECT COUNT(*) FROM inbox_update").fetchone()[0] == 3
    finally:
        conn.close()

    previa = ruta_db.with_suffix(ruta_db.suffix + ".antes-de-restaurar")
    assert previa.is_file(), "la base anterior debe conservarse"


def test_restaurar_una_copia_rota_se_niega(entorno):
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino)
    # Corrupción real: bytes que no son SQLite. La integridad de la copia es la
    # única cosa que hace negarse una restauración (P0-3); que a la copia le
    # falten tablas es una copia vetusta, no una copia rota.
    r.ruta.write_bytes(b"esto no es una base de datos")

    res = backup.restaurar(r.ruta, ruta_db, forzar=True)
    assert not res.ok
    assert any("no pasa la verificación" in d for d in res.detalle)


def test_restaurar_copia_vieja_sin_tablas_nuevas_procede(entorno):
    """Una copia más antigua que el código le faltan tablas nuevas: se acepta.

    Al arrancar, `CREATE TABLE IF NOT EXISTS` las repone (ADR 001). Antes se
    rechazaba por comparación contra la base viva — P0-3, tercer fallo.
    """
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino)

    # El código crece: la base viva gana una tabla que la copia no conoce.
    conn = db.conectar(ruta_db)
    conn.execute("CREATE TABLE tabla_nueva_del_codigo (id INTEGER PRIMARY KEY)")
    conn.close()

    res = backup.restaurar(r.ruta, ruta_db, forzar=True)
    assert res.ok, res.detalle
    assert any("aviso" in d for d in res.detalle)


def test_restaurar_sobre_base_corrupta_procede(entorno):
    """El caso de desastre: la base viva está corrupta y se restaura encima.

    Antes el `verificar` contra la viva reventaba con traceback (P0-3, segundo
    fallo). Ahora la verificación de la viva es informativa y aguantada.
    """
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino)
    ruta_db.write_bytes(b"database rota por el desastre")

    res = backup.restaurar(r.ruta, ruta_db, forzar=True)
    assert res.ok, res.detalle

    conn = sqlite3.connect(ruta_db)
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        conn.close()
    previa = ruta_db.with_suffix(ruta_db.suffix + ".antes-de-restaurar")
    assert previa.is_file(), "la base corrupta anterior debe conservarse"


def test_restaurar_borra_el_wal_viejo(entorno):
    """Un `-wal` dejado por la base viva no reaplica transacciones viejas."""
    ruta_db, destino = entorno
    r = backup.crear(ruta_db, destino)
    wal = ruta_db.with_name(ruta_db.name + "-wal")
    wal.write_text("")  # un WAL del que SQLite aplicaría lo suyo
    shm = ruta_db.with_name(ruta_db.name + "-shm")
    shm.write_text("")

    res = backup.restaurar(r.ruta, ruta_db, forzar=True)
    assert res.ok, res.detalle
    assert not wal.exists(), "el -wal de la base vieja debe borrarse"
    assert not shm.exists(), "el -shm de la base vieja debe borrarse"
