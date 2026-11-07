"""Reparto compartido de Finance: grupos, gastos, repartos y liquidaciones.

S2: todo reparto suma exactamente el importe, y los céntimos sobrantes van por
el método del mayor resto. S3: `pagado`, `parte` y `pendiente` son derivados,
nunca columnas. S4: una liquidación no es un gasto. S10: el caso de 120 € →
30 € de parte y 90 € pendientes sale bien.

Los tests hablan sólo por las funciones públicas del servicio. La única
excepción son dos casos que necesitan mirar o escribir una fila a mano: probar
que un reparto inválido no dejó nada escrito, y probar que la invariante la
sostiene la base aunque el servicio no la valide.
"""

import sqlite3

import pytest

from core import money as m
from modules.finance import service as s


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    for ddl in s.TABLAS:
        c.execute(ddl)
    yield c
    c.close()


@pytest.fixture
def piso(conn):
    """Un piso con tres miembros."""
    grupo = s.crear_grupo(conn, "Piso")
    return {
        "grupo": grupo,
        "ana": s.crear_miembro(conn, grupo, "Ana"),
        "luis": s.crear_miembro(conn, grupo, "Luis"),
        "marta": s.crear_miembro(conn, grupo, "Marta"),
    }


def gasto_de_120(conn, piso):
    """El caso de la auditoría: Ana adelanta 120 € y su parte es de 30 €."""
    gasto = s.crear_gasto_compartido(conn, piso["grupo"], piso["ana"], "2026-11-07", "120")
    s.repartir_gasto(conn, gasto, {piso["ana"]: 3000, piso["luis"]: 9000})
    s.cerrar_gasto(conn, gasto)
    return gasto


def filas_reparto(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM finance_reparto").fetchone()[0]


# --- Grupos y miembros -------------------------------------------------------

def test_un_grupo_nuevo_aparece_con_su_moneda(conn):
    s.crear_grupo(conn, "Piso")
    (grupo,) = s.grupos(conn)
    assert grupo.nombre == "Piso"
    assert grupo.moneda == "EUR"


def test_una_moneda_de_grupo_que_no_es_codigo_se_rechaza(conn):
    with pytest.raises(s.ErrorFinanzas, match="moneda"):
        s.crear_grupo(conn, "Piso", moneda="euros")


def test_los_miembros_se_listan_por_grupo(conn, piso):
    otro = s.crear_grupo(conn, "Oficina")
    s.crear_miembro(conn, otro, "Eva")

    assert [mi.nombre for mi in s.miembros(conn, piso["grupo"])] == ["Ana", "Luis", "Marta"]
    assert [mi.nombre for mi in s.miembros(conn, otro)] == ["Eva"]
    assert all(mi.grupo_id == piso["grupo"] for mi in s.miembros(conn, piso["grupo"]))


# --- Gasto compartido --------------------------------------------------------

def test_un_gasto_nuevo_nace_en_borrador_con_la_moneda_del_grupo(conn, piso):
    ident = s.crear_gasto_compartido(
        conn, piso["grupo"], piso["ana"], "2026-11-07", "120", nota="Compra"
    )
    gasto = s.gasto_compartido(conn, ident)
    assert gasto.estado == "borrador"
    assert gasto.moneda == "EUR"
    assert gasto.importe == 12000
    assert gasto.pagador_id == piso["ana"]
    assert gasto.nota == "Compra"


def test_el_pagador_tiene_que_ser_del_grupo(conn, piso):
    otro = s.crear_grupo(conn, "Oficina")
    ajeno = s.crear_miembro(conn, otro, "Eva")

    with pytest.raises(s.ErrorFinanzas, match="grupo"):
        s.crear_gasto_compartido(conn, piso["grupo"], ajeno, "2026-11-07", "120")
    assert s.gastos_compartidos(conn, piso["grupo"]) == []


def test_la_misma_clave_no_crea_dos_gastos(conn, piso):
    primero = s.crear_gasto_compartido(
        conn, piso["grupo"], piso["ana"], "2026-11-07", "120", clave="tg:gasto:1"
    )
    segundo = s.crear_gasto_compartido(
        conn, piso["grupo"], piso["ana"], "2026-11-07", "120", clave="tg:gasto:1"
    )

    assert primero is not None
    assert segundo is None
    assert len(s.gastos_compartidos(conn, piso["grupo"])) == 1


# --- El caso de aceptación (S3, S10) -----------------------------------------

def test_el_caso_de_120_euros_da_30_de_parte_y_90_pendientes(conn, piso):
    gasto_de_120(conn, piso)

    saldos = s.saldos(conn, piso["grupo"])
    assert saldos[piso["ana"]].pagado == 12000
    assert saldos[piso["ana"]].parte == 3000
    assert saldos[piso["ana"]].pendiente == 9000

    # Lo que Ana recupera lo debe Luis, que no adelantó nada.
    assert saldos[piso["luis"]].pagado == 0
    assert saldos[piso["luis"]].parte == 9000
    assert saldos[piso["luis"]].pendiente == -9000


# --- Repartos (S2) -----------------------------------------------------------

def test_un_reparto_de_tres_cierra_con_el_sobrante_por_mayor_resto(conn, piso):
    partes = m.repartir_igual(1000, 3)
    assert partes == [334, 333, 333]

    gasto = s.crear_gasto_compartido(conn, piso["grupo"], piso["ana"], "2026-11-07", 1000)
    s.repartir_gasto(
        conn,
        gasto,
        dict(zip((piso["ana"], piso["luis"], piso["marta"]), partes, strict=True)),
    )
    s.cerrar_gasto(conn, gasto)

    assert s.gasto_compartido(conn, gasto).estado == "cerrado"
    saldos = s.saldos(conn, piso["grupo"])
    assert saldos[piso["ana"]].pendiente == 1000 - 334
    assert saldos[piso["luis"]].pendiente == -333
    assert saldos[piso["marta"]].pendiente == -333


def test_un_reparto_que_no_suma_se_rechaza_antes_de_escribir(conn, piso):
    gasto = s.crear_gasto_compartido(conn, piso["grupo"], piso["ana"], "2026-11-07", "120")

    with pytest.raises(s.ErrorFinanzas, match="suma"):
        s.repartir_gasto(conn, gasto, {piso["ana"]: 3000, piso["luis"]: 8000})
    assert filas_reparto(conn) == 0


def test_un_reparto_que_no_suma_lo_rechaza_la_base(conn, piso):
    """La invariante vive en la base: se escribe a mano para saltarse el servicio."""
    gasto = s.crear_gasto_compartido(conn, piso["grupo"], piso["ana"], "2026-11-07", "120")
    conn.executemany(
        "INSERT INTO finance_reparto (id, gasto_id, miembro_id, importe) VALUES (?, ?, ?, ?)",
        [
            ("r1", gasto, piso["ana"], 3000),
            ("r2", gasto, piso["luis"], 8000),
        ],
    )

    with pytest.raises(sqlite3.IntegrityError, match="no suma"):
        s.cerrar_gasto(conn, gasto)
    assert s.gasto_compartido(conn, gasto).estado == "borrador"


def test_un_miembro_de_otro_grupo_no_entra_en_el_reparto(conn, piso):
    otro = s.crear_grupo(conn, "Oficina")
    ajeno = s.crear_miembro(conn, otro, "Eva")
    gasto = s.crear_gasto_compartido(conn, piso["grupo"], piso["ana"], "2026-11-07", "120")

    with pytest.raises(s.ErrorFinanzas, match="grupo"):
        s.repartir_gasto(conn, gasto, {piso["ana"]: 3000, ajeno: 9000})
    assert filas_reparto(conn) == 0


def test_un_reparto_negativo_se_rechaza(conn, piso):
    gasto = s.crear_gasto_compartido(conn, piso["grupo"], piso["ana"], "2026-11-07", "120")

    with pytest.raises(s.ErrorFinanzas, match="negativo"):
        s.repartir_gasto(conn, gasto, {piso["ana"]: -100, piso["luis"]: 12100})
    assert filas_reparto(conn) == 0


def test_no_se_reparte_un_gasto_ya_cerrado(conn, piso):
    gasto = gasto_de_120(conn, piso)

    with pytest.raises(s.ErrorFinanzas, match="borrador"):
        s.repartir_gasto(conn, gasto, {piso["ana"]: 12000})
    assert filas_reparto(conn) == 2


# --- Liquidaciones (S4) ------------------------------------------------------

def test_una_liquidacion_mueve_el_pendiente_sin_crear_gasto(conn, piso):
    gasto_de_120(conn, piso)
    antes = s.saldos(conn, piso["grupo"])

    s.liquidar(conn, piso["grupo"], piso["luis"], piso["ana"], "2026-11-08", 9000)

    despues = s.saldos(conn, piso["grupo"])
    # Regla de T4: se resta lo que sale de cada miembro y se suma lo que le llega.
    # Luis debía 9000 y los paga: su deuda sube hacia cero. Ana los cobra: su
    # saldo a favor baja. Si fuera al revés, la deuda se duplicaría.
    assert despues[piso["luis"]].pendiente == antes[piso["luis"]].pendiente + 9000
    assert despues[piso["ana"]].pendiente == antes[piso["ana"]].pendiente - 9000


def test_una_liquidacion_por_la_deuda_exacta_deja_los_saldos_en_cero(conn, piso):
    """El caso completo de la auditoría, de principio a fin.

    Ana adelanta 120 €, su parte son 30 €, así que Luis le debe 90 €. Cuando
    Luis le devuelve los 90 €, nadie debe nada.
    """
    ident = s.crear_gasto_compartido(conn, piso["grupo"], piso["ana"], "2026-11-07", 12000)
    s.repartir_gasto(conn, ident, {piso["ana"]: 3000, piso["luis"]: 9000})
    s.cerrar_gasto(conn, ident)

    s.liquidar(conn, piso["grupo"], piso["luis"], piso["ana"], "2026-11-08", 9000)

    saldos = s.saldos(conn, piso["grupo"])
    assert saldos[piso["ana"]].pendiente == 0
    assert saldos[piso["luis"]].pendiente == 0

    # Una liquidación no es un gasto: no aparece ningún gasto nuevo.
    assert len(s.gastos_compartidos(conn, piso["grupo"])) == 1
    (liquidacion,) = s.liquidaciones(conn, piso["grupo"])
    assert liquidacion.de_id == piso["luis"]
    assert liquidacion.a_id == piso["ana"]
    assert liquidacion.importe == 9000


def test_dos_liquidaciones_cuentan_lo_mismo_que_una(conn, piso):
    gasto_de_120(conn, piso)
    s.liquidar(conn, piso["grupo"], piso["luis"], piso["ana"], "2026-11-08", 4500)
    s.liquidar(conn, piso["grupo"], piso["luis"], piso["ana"], "2026-11-09", 4500)

    en_dos = s.saldos(conn, piso["grupo"])

    otro = s.crear_grupo(conn, "Oficina")
    ana2 = s.crear_miembro(conn, otro, "Ana")
    luis2 = s.crear_miembro(conn, otro, "Luis")
    gasto = s.crear_gasto_compartido(conn, otro, ana2, "2026-11-07", "120")
    s.repartir_gasto(conn, gasto, {ana2: 3000, luis2: 9000})
    s.cerrar_gasto(conn, gasto)
    s.liquidar(conn, otro, luis2, ana2, "2026-11-08", 9000)
    en_una = s.saldos(conn, otro)

    assert len(s.liquidaciones(conn, piso["grupo"])) == 2
    assert en_dos[piso["luis"]].pendiente == en_una[luis2].pendiente
    assert en_dos[piso["ana"]].pendiente == en_una[ana2].pendiente


def test_una_liquidacion_de_uno_a_si_mismo_se_rechaza(conn, piso):
    with pytest.raises(s.ErrorFinanzas, match="mismo"):
        s.liquidar(conn, piso["grupo"], piso["ana"], piso["ana"], "2026-11-08", 9000)


# --- Saldos derivados (S3) ---------------------------------------------------

def test_un_borrador_no_mueve_los_saldos(conn, piso):
    gasto = s.crear_gasto_compartido(conn, piso["grupo"], piso["ana"], "2026-11-07", "120")
    s.repartir_gasto(conn, gasto, {piso["ana"]: 12000})

    saldos = s.saldos(conn, piso["grupo"])
    assert set(saldos) == {piso["ana"], piso["luis"], piso["marta"]}
    assert all(mi.pagado == 0 for mi in saldos.values())
    assert all(mi.parte == 0 for mi in saldos.values())
    assert all(mi.pendiente == 0 for mi in saldos.values())


def test_los_saldos_suman_cero_sin_liquidaciones(conn, piso):
    gasto_de_120(conn, piso)
    otro = s.crear_gasto_compartido(conn, piso["grupo"], piso["marta"], "2026-11-08", "90")
    s.repartir_gasto(conn, otro, {piso["ana"]: 3000, piso["luis"]: 3000, piso["marta"]: 3000})
    s.cerrar_gasto(conn, otro)

    saldos = s.saldos(conn, piso["grupo"])
    assert sum(mi.pendiente for mi in saldos.values()) == 0
    assert sum(mi.pagado for mi in saldos.values()) == 12000 + 9000
    assert sum(mi.parte for mi in saldos.values()) == 12000 + 9000


# --- Errores de dominio, no de SQLite ----------------------------------------

def test_un_grupo_con_nombre_repetido_da_error_de_dominio(conn, piso):
    """El llamante no tiene por qué saber que por debajo hay un UNIQUE."""
    with pytest.raises(s.ErrorFinanzas, match="ya existe un grupo"):
        s.crear_grupo(conn, "Piso")


def test_un_miembro_repetido_en_el_grupo_da_error_de_dominio(conn, piso):
    with pytest.raises(s.ErrorFinanzas, match="ya hay un miembro"):
        s.crear_miembro(conn, piso["grupo"], "Ana")


def test_el_mismo_nombre_de_miembro_vale_en_otro_grupo(conn, piso):
    otro = s.crear_grupo(conn, "Trabajo")
    assert s.crear_miembro(conn, otro, "Ana")
