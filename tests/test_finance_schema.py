"""Esquema de Finance: las nueve tablas y la invariante del reparto.

La invariante `sum(split) = amount` no cabe en un `CHECK` de SQLite (suma varias
filas y los `CHECK` no admiten subconsultas), así que vive en triggers con un
estado `borrador`/`cerrado`. Estos tests son los que la sostienen.
"""

import sqlite3
import uuid

import pytest

from core import ids
from core import money as m
from core.module import validar
from modules.finance import service
from modules.finance.module import Finance


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.execute("PRAGMA foreign_keys=ON")
    for ddl in service.TABLAS:
        c.execute(ddl)
    yield c
    c.close()


@pytest.fixture
def base(conn):
    """Un grupo, dos miembros y una cuenta, que es lo mínimo para un gasto."""
    grupo = ids.uuid7()
    ana, luis = ids.uuid7(), ids.uuid7()
    cuenta = ids.uuid7()
    conn.execute("INSERT INTO finance_grupo (id, nombre) VALUES (?, 'Piso')", (grupo,))
    conn.executemany(
        "INSERT INTO finance_miembro (id, grupo_id, nombre) VALUES (?, ?, ?)",
        [(ana, grupo, "Ana"), (luis, grupo, "Luis")],
    )
    conn.execute(
        "INSERT INTO finance_cuenta (id, nombre, creada) VALUES (?, 'Nómina', '2026-11-07')",
        (cuenta,),
    )
    conn.commit()
    return {"grupo": grupo, "ana": ana, "luis": luis, "cuenta": cuenta}


def gasto(conn, base, importe, *, estado="borrador", pagador=None):
    ident = ids.uuid7()
    conn.execute(
        """INSERT INTO finance_gasto_compartido
           (id, grupo_id, pagador_id, fecha, importe, estado)
           VALUES (?, ?, ?, '2026-11-07', ?, ?)""",
        (ident, base["grupo"], pagador or base["ana"], importe, estado),
    )
    return ident


def repartos(conn, gasto_id, partes, miembros):
    conn.executemany(
        "INSERT INTO finance_reparto (id, gasto_id, miembro_id, importe) VALUES (?, ?, ?, ?)",
        [(ids.uuid7(), gasto_id, miembro, parte) for miembro, parte in zip(miembros, partes)],
    )


# --- Las nueve tablas --------------------------------------------------------

def test_se_crean_las_nueve_tablas_de_la_auditoria(conn):
    tablas = {
        fila[0] for fila in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    esperadas = {
        "finance_cuenta",
        "finance_categoria",
        "finance_transaccion",
        "finance_presupuesto",
        "finance_grupo",
        "finance_miembro",
        "finance_gasto_compartido",
        "finance_reparto",
        "finance_liquidacion",
    }
    assert esperadas <= tablas


def test_el_modulo_cumple_el_contrato_del_adr_003():
    modulo = Finance(lambda: None)
    validar(modulo)
    assert modulo.clasificacion == "private"
    assert modulo.necesita_llm is False
    assert modulo.prefijo_tablas == "finance"


def test_los_ids_son_uuid7(base):
    for clave in ("grupo", "ana", "cuenta"):
        assert uuid.UUID(base[clave]).version == 7


# --- Restricciones por fila --------------------------------------------------

def test_una_clave_foranea_inexistente_se_rechaza(conn, base):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO finance_reparto (id, gasto_id, miembro_id, importe)
               VALUES (?, 'no-existe', ?, 100)""",
            (ids.uuid7(), base["ana"]),
        )


def test_una_moneda_que_no_es_codigo_se_rechaza(conn, base):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO finance_transaccion
               (id, cuenta_id, fecha, tipo, importe, moneda)
               VALUES (?, ?, '2026-11-07', 'gasto', 100, 'euros')""",
            (ids.uuid7(), base["cuenta"]),
        )


def test_un_importe_no_positivo_se_rechaza(conn, base):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO finance_transaccion
               (id, cuenta_id, fecha, tipo, importe)
               VALUES (?, ?, '2026-11-07', 'gasto', 0)""",
            (ids.uuid7(), base["cuenta"]),
        )


def test_un_reparto_negativo_se_rechaza(conn, base):
    ident = gasto(conn, base, 1000)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO finance_reparto (id, gasto_id, miembro_id, importe) VALUES (?, ?, ?, -1)",
            (ids.uuid7(), ident, base["ana"]),
        )


def test_una_liquidacion_a_uno_mismo_se_rechaza(conn, base):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO finance_liquidacion
               (id, grupo_id, de_id, a_id, fecha, importe)
               VALUES (?, ?, ?, ?, '2026-11-07', 500)""",
            (ids.uuid7(), base["grupo"], base["ana"], base["ana"]),
        )


def test_la_clave_de_idempotencia_impide_duplicar(conn, base):
    fila = (ids.uuid7(), base["cuenta"], "2026-11-07", "gasto", 1000, "tg:42")
    conn.execute(
        """INSERT INTO finance_transaccion (id, cuenta_id, fecha, tipo, importe, clave)
           VALUES (?, ?, ?, ?, ?, ?)""",
        fila,
    )
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            """INSERT INTO finance_transaccion (id, cuenta_id, fecha, tipo, importe, clave)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (ids.uuid7(), *fila[1:]),
        )


# --- La invariante: sum(reparto) = importe -----------------------------------

def test_un_gasto_no_cierra_sin_repartos(conn, base):
    ident = gasto(conn, base, 12000)
    with pytest.raises(sqlite3.IntegrityError, match="no suma"):
        conn.execute(
            "UPDATE finance_gasto_compartido SET estado='cerrado' WHERE id=?", (ident,)
        )


def test_un_gasto_no_cierra_si_el_reparto_no_suma(conn, base):
    ident = gasto(conn, base, 10000)
    tercero = ids.uuid7()
    conn.execute(
        "INSERT INTO finance_miembro (id, grupo_id, nombre) VALUES (?, ?, 'Eva')",
        (tercero, base["grupo"]),
    )
    # 3333 x 3 = 9999, falta un céntimo: el gasto no puede cerrar.
    repartos(conn, ident, [3333, 3333, 3333], [base["ana"], base["luis"], tercero])
    with pytest.raises(sqlite3.IntegrityError, match="no suma"):
        conn.execute(
            "UPDATE finance_gasto_compartido SET estado='cerrado' WHERE id=?", (ident,)
        )


def test_el_caso_de_la_auditoria_cierra(conn, base):
    """120 € entre 4 son 3000 céntimos exactos para cada uno."""
    ident = gasto(conn, base, 12000)
    partes = m.repartir(12000, [1, 1, 1, 1])
    assert partes == [3000, 3000, 3000, 3000]

    otros = [ids.uuid7() for _ in range(3)]
    conn.executemany(
        "INSERT INTO finance_miembro (id, grupo_id, nombre) VALUES (?, ?, ?)",
        [(i, base["grupo"], f"M{n}") for n, i in enumerate(otros)],
    )
    repartos(conn, ident, partes, [base["ana"], base["luis"], *otros])

    conn.execute("UPDATE finance_gasto_compartido SET estado='cerrado' WHERE id=?", (ident,))
    estado = conn.execute(
        "SELECT estado FROM finance_gasto_compartido WHERE id=?", (ident,)
    ).fetchone()[0]
    assert estado == "cerrado"


def test_un_reparto_con_centimos_sobrantes_tambien_cierra(conn, base):
    """10 € entre 3: 334 + 333 + 333. La suma es exacta, así que cierra."""
    ident = gasto(conn, base, 1000)
    tercero = ids.uuid7()
    conn.execute(
        "INSERT INTO finance_miembro (id, grupo_id, nombre) VALUES (?, ?, 'Eva')",
        (tercero, base["grupo"]),
    )
    partes = m.repartir(1000, [1, 1, 1])
    assert sum(partes) == 1000
    repartos(conn, ident, partes, [base["ana"], base["luis"], tercero])

    conn.execute("UPDATE finance_gasto_compartido SET estado='cerrado' WHERE id=?", (ident,))
    assert conn.execute(
        "SELECT estado FROM finance_gasto_compartido WHERE id=?", (ident,)
    ).fetchone()[0] == "cerrado"


# --- Congelado tras cerrar ---------------------------------------------------

def test_con_el_gasto_cerrado_no_se_añaden_repartos(conn, base):
    ident = gasto(conn, base, 1000)
    repartos(conn, ident, [500, 500], [base["ana"], base["luis"]])
    conn.execute("UPDATE finance_gasto_compartido SET estado='cerrado' WHERE id=?", (ident,))

    with pytest.raises(sqlite3.IntegrityError, match="cerrado"):
        conn.execute(
            "INSERT INTO finance_reparto (id, gasto_id, miembro_id, importe) VALUES (?, ?, ?, 0)",
            (ids.uuid7(), ident, base["ana"]),
        )


def test_con_el_gasto_cerrado_no_se_cambian_los_repartos(conn, base):
    ident = gasto(conn, base, 1000)
    repartos(conn, ident, [500, 500], [base["ana"], base["luis"]])
    conn.execute("UPDATE finance_gasto_compartido SET estado='cerrado' WHERE id=?", (ident,))

    with pytest.raises(sqlite3.IntegrityError, match="cerrado"):
        conn.execute("UPDATE finance_reparto SET importe=600 WHERE gasto_id=?", (ident,))


def test_con_el_gasto_cerrado_no_se_quitan_repartos(conn, base):
    ident = gasto(conn, base, 1000)
    repartos(conn, ident, [500, 500], [base["ana"], base["luis"]])
    conn.execute("UPDATE finance_gasto_compartido SET estado='cerrado' WHERE id=?", (ident,))

    with pytest.raises(sqlite3.IntegrityError, match="cerrado"):
        conn.execute("DELETE FROM finance_reparto WHERE gasto_id=?", (ident,))


def test_con_el_gasto_cerrado_no_cambia_el_importe(conn, base):
    ident = gasto(conn, base, 1000)
    repartos(conn, ident, [500, 500], [base["ana"], base["luis"]])
    conn.execute("UPDATE finance_gasto_compartido SET estado='cerrado' WHERE id=?", (ident,))

    with pytest.raises(sqlite3.IntegrityError, match="cerrado"):
        conn.execute("UPDATE finance_gasto_compartido SET importe=2000 WHERE id=?", (ident,))


def test_un_gasto_cerrado_no_se_borra(conn, base):
    ident = gasto(conn, base, 1000)
    repartos(conn, ident, [500, 500], [base["ana"], base["luis"]])
    conn.execute("UPDATE finance_gasto_compartido SET estado='cerrado' WHERE id=?", (ident,))

    with pytest.raises(sqlite3.IntegrityError, match="cerrado"):
        conn.execute("DELETE FROM finance_gasto_compartido WHERE id=?", (ident,))


def test_reabrir_permite_corregir_y_volver_a_cerrar(conn, base):
    """El camino de corrección: reabrir, arreglar, cerrar. Sin borrar historia."""
    ident = gasto(conn, base, 1000)
    repartos(conn, ident, [500, 500], [base["ana"], base["luis"]])
    conn.execute("UPDATE finance_gasto_compartido SET estado='cerrado' WHERE id=?", (ident,))

    conn.execute(
        "UPDATE finance_gasto_compartido SET estado='borrador', rev=rev+1 WHERE id=?", (ident,)
    )
    conn.execute("UPDATE finance_reparto SET importe=400 WHERE gasto_id=? AND miembro_id=?",
                 (ident, base["ana"]))
    conn.execute("UPDATE finance_reparto SET importe=600 WHERE gasto_id=? AND miembro_id=?",
                 (ident, base["luis"]))
    conn.execute("UPDATE finance_gasto_compartido SET estado='cerrado' WHERE id=?", (ident,))

    fila = conn.execute(
        "SELECT estado, rev FROM finance_gasto_compartido WHERE id=?", (ident,)
    ).fetchone()
    assert fila == ("cerrado", 2)
    assert conn.execute(
        "SELECT SUM(importe) FROM finance_reparto WHERE gasto_id=?", (ident,)
    ).fetchone()[0] == 1000
