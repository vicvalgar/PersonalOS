"""Reparto entre participantes y liquidación mínima de Finance (T2).

S6: al añadir un gasto se elige **quiénes participan**, no siempre todos los
miembros. En una cena de cinco puede haber pagado uno y cenado tres. S7: el
resultado se muestra como **quién debe a quién con el menor número de
transferencias**, no como un saldo por persona que hay que interpretar.

El caso de referencia es el del pedido: cuatro personas, cuatro gastos y tres
transferencias. Todos los importes son enteros en unidades menores; en este
fichero no hay ni un float.

Los tests hablan sólo por las funciones públicas del servicio.
"""

import sqlite3

import pytest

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
def cuadrilla(conn):
    """El grupo del caso de referencia: Ana, Luis, Marta y Abraham."""
    grupo = s.crear_grupo(conn, "Cuadrilla")
    return {
        "grupo": grupo,
        "ana": s.crear_miembro(conn, grupo, "Ana"),
        "luis": s.crear_miembro(conn, grupo, "Luis"),
        "marta": s.crear_miembro(conn, grupo, "Marta"),
        "abraham": s.crear_miembro(conn, grupo, "Abraham"),
    }


def gasto_repartido(conn, grupo, pagador, fecha, importe, participantes, cerrar=True):
    """Alta completa de un gasto: crear, repartir en igual y, si toca, cerrar."""
    ident = s.crear_gasto_compartido(conn, grupo, pagador, fecha, importe)
    s.repartir_gasto_igual(conn, ident, participantes)
    if cerrar:
        s.cerrar_gasto(conn, ident)
    return ident


def caso_de_referencia(conn, c):
    """Los cuatro gastos del pedido, con el orden de participantes del pedido.

    El orden importa en el reparto de la Luz: 5830 entre cuatro son 1458, 1458,
    1457 y 1457, y el céntimo sobrante va a los dos primeros de la lista.
    """
    mercadona = gasto_repartido(
        conn, c["grupo"], c["ana"], "2026-11-01", 4720,
        [c["ana"], c["luis"], c["marta"], c["abraham"]],
    )
    tabanco = gasto_repartido(
        conn, c["grupo"], c["luis"], "2026-11-02", 6000,
        [c["ana"], c["luis"], c["abraham"]],
    )
    luz = gasto_repartido(
        conn, c["grupo"], c["marta"], "2026-11-03", 5830,
        [c["ana"], c["luis"], c["marta"], c["abraham"]],
    )
    cafe = gasto_repartido(
        conn, c["grupo"], c["abraham"], "2026-11-04", 750,
        [c["abraham"], c["ana"]],
    )
    return {"mercadona": mercadona, "tabanco": tabanco, "luz": luz, "cafe": cafe}


# --- El caso de referencia, de principio a fin -------------------------------

def test_el_caso_de_referencia_da_los_saldos_exactos(conn, cuadrilla):
    caso_de_referencia(conn, cuadrilla)

    saldos = s.saldos(conn, cuadrilla["grupo"])
    assert saldos[cuadrilla["ana"]].pendiente == -293
    assert saldos[cuadrilla["luis"]].pendiente == 1362
    assert saldos[cuadrilla["marta"]].pendiente == 3193
    assert saldos[cuadrilla["abraham"]].pendiente == -4262


def test_el_caso_de_referencia_da_exactamente_tres_transferencias(conn, cuadrilla):
    caso_de_referencia(conn, cuadrilla)

    transferencias = s.liquidacion_minima(conn, cuadrilla["grupo"])

    assert [
        (t.de_nombre, t.a_nombre, t.importe) for t in transferencias
    ] == [
        ("Abraham", "Marta", 3193),
        ("Abraham", "Luis", 1069),
        ("Ana", "Luis", 293),
    ]
    # Y con los identificadores, que es lo que necesita la pantalla para actuar.
    assert [
        (t.de_id, t.a_id) for t in transferencias
    ] == [
        (cuadrilla["abraham"], cuadrilla["marta"]),
        (cuadrilla["abraham"], cuadrilla["luis"]),
        (cuadrilla["ana"], cuadrilla["luis"]),
    ]
    # Cuatro personas: como mucho tres transferencias.
    assert len(transferencias) <= 3


def test_aplicar_las_transferencias_deja_a_todo_el_mundo_en_cero(conn, cuadrilla):
    caso_de_referencia(conn, cuadrilla)
    transferencias = s.liquidacion_minima(conn, cuadrilla["grupo"])

    for transferencia in transferencias:
        s.liquidar(
            conn,
            cuadrilla["grupo"],
            transferencia.de_id,
            transferencia.a_id,
            "2026-11-30",
            transferencia.importe,
        )

    saldos = s.saldos(conn, cuadrilla["grupo"])
    assert all(saldo.pendiente == 0 for saldo in saldos.values())
    assert s.liquidacion_minima(conn, cuadrilla["grupo"]) == []


# --- Reparto entre participantes elegidos (S6) -------------------------------

def test_el_reparto_entre_tres_de_cuatro_deja_al_cuarto_fuera(conn, cuadrilla):
    ident = gasto_repartido(
        conn, cuadrilla["grupo"], cuadrilla["luis"], "2026-11-02", 6000,
        [cuadrilla["ana"], cuadrilla["luis"], cuadrilla["abraham"]],
    )

    partes = s.partes(conn, ident)
    assert [(p.nombre, p.importe) for p in partes] == [
        ("Abraham", 2000),
        ("Ana", 2000),
        ("Luis", 2000),
    ]
    assert all(p.miembro_id != cuadrilla["marta"] for p in partes)

    saldos = s.saldos(conn, cuadrilla["grupo"])
    assert saldos[cuadrilla["marta"]].parte == 0
    assert saldos[cuadrilla["marta"]].pendiente == 0
    assert saldos[cuadrilla["luis"]].pendiente == 6000 - 2000


def test_un_reparto_entre_tres_suma_el_importe_con_el_centimo_por_mayor_resto(conn, cuadrilla):
    ident = gasto_repartido(
        conn, cuadrilla["grupo"], cuadrilla["ana"], "2026-11-05", 1000,
        [cuadrilla["ana"], cuadrilla["luis"], cuadrilla["marta"]],
    )

    partes = s.partes(conn, ident)
    assert [p.importe for p in partes] == [334, 333, 333]
    assert sum(p.importe for p in partes) == 1000
    assert s.reparto_desigual(conn, ident) is True


def test_repartir_en_igual_no_cierra_el_gasto(conn, cuadrilla):
    ident = s.crear_gasto_compartido(
        conn, cuadrilla["grupo"], cuadrilla["ana"], "2026-11-05", 1000
    )
    s.repartir_gasto_igual(conn, ident, [cuadrilla["ana"], cuadrilla["luis"]])

    assert s.gasto_compartido(conn, ident).estado == "borrador"
    assert len(s.partes(conn, ident)) == 2


def test_un_reparto_sin_participantes_se_rechaza(conn, cuadrilla):
    ident = s.crear_gasto_compartido(
        conn, cuadrilla["grupo"], cuadrilla["ana"], "2026-11-05", 1000
    )

    with pytest.raises(s.ErrorFinanzas, match="participante"):
        s.repartir_gasto_igual(conn, ident, [])
    assert s.partes(conn, ident) == []


def test_un_participante_de_otro_grupo_se_rechaza(conn, cuadrilla):
    otro = s.crear_grupo(conn, "Oficina")
    eva = s.crear_miembro(conn, otro, "Eva")
    ident = s.crear_gasto_compartido(
        conn, cuadrilla["grupo"], cuadrilla["ana"], "2026-11-05", 1000
    )

    with pytest.raises(s.ErrorFinanzas, match="grupo"):
        s.repartir_gasto_igual(conn, ident, [cuadrilla["ana"], eva])
    assert s.partes(conn, ident) == []


def test_un_participante_repetido_se_rechaza(conn, cuadrilla):
    ident = s.crear_gasto_compartido(
        conn, cuadrilla["grupo"], cuadrilla["ana"], "2026-11-05", 1000
    )

    with pytest.raises(s.ErrorFinanzas, match="repetido"):
        s.repartir_gasto_igual(conn, ident, [cuadrilla["ana"], cuadrilla["ana"]])
    assert s.partes(conn, ident) == []


def test_un_gasto_cerrado_no_se_vuelve_a_repartir(conn, cuadrilla):
    ident = gasto_repartido(
        conn, cuadrilla["grupo"], cuadrilla["ana"], "2026-11-05", 1000,
        [cuadrilla["ana"], cuadrilla["luis"]],
    )

    with pytest.raises(s.ErrorFinanzas, match="borrador"):
        s.repartir_gasto_igual(conn, ident, [cuadrilla["marta"]])
    assert [p.nombre for p in s.partes(conn, ident)] == ["Ana", "Luis"]


# --- Leer el reparto de vuelta ----------------------------------------------

def test_las_partes_vuelven_ordenadas_por_nombre(conn, cuadrilla):
    ident = gasto_repartido(
        conn, cuadrilla["grupo"], cuadrilla["marta"], "2026-11-06", 900,
        [cuadrilla["marta"], cuadrilla["ana"], cuadrilla["luis"]],
    )

    partes = s.partes(conn, ident)
    assert [p.nombre for p in partes] == ["Ana", "Luis", "Marta"]
    assert all(p.importe == 300 for p in partes)
    assert [p.miembro_id for p in partes] == [
        cuadrilla["ana"],
        cuadrilla["luis"],
        cuadrilla["marta"],
    ]


def test_el_reparto_de_la_luz_es_desigual_y_el_de_la_compra_no(conn, cuadrilla):
    gastos = caso_de_referencia(conn, cuadrilla)

    assert s.reparto_desigual(conn, gastos["luz"]) is True
    assert s.reparto_desigual(conn, gastos["mercadona"]) is False


# --- La liquidación mínima (S7) ---------------------------------------------

def test_quien_debe_es_el_que_paga_la_transferencia(conn, cuadrilla):
    """Ana adelanta 10 € y comparte con Luis: la transferencia va de Luis a Ana."""
    gasto_repartido(
        conn, cuadrilla["grupo"], cuadrilla["ana"], "2026-11-07", 1000,
        [cuadrilla["ana"], cuadrilla["luis"]],
    )

    (transferencia,) = s.liquidacion_minima(conn, cuadrilla["grupo"])
    assert transferencia.de_id == cuadrilla["luis"]
    assert transferencia.de_nombre == "Luis"
    assert transferencia.a_id == cuadrilla["ana"]
    assert transferencia.a_nombre == "Ana"
    assert transferencia.importe == 500


def test_sin_gastos_no_hay_nada_que_liquidar(conn, cuadrilla):
    assert s.liquidacion_minima(conn, cuadrilla["grupo"]) == []


def test_un_gasto_que_solo_comparte_quien_paga_no_mueve_nada(conn, cuadrilla):
    gasto_repartido(
        conn, cuadrilla["grupo"], cuadrilla["ana"], "2026-11-07", 500, [cuadrilla["ana"]]
    )

    assert s.liquidacion_minima(conn, cuadrilla["grupo"]) == []


def test_un_borrador_no_entra_en_la_liquidacion(conn, cuadrilla):
    gasto_repartido(
        conn, cuadrilla["grupo"], cuadrilla["ana"], "2026-11-07", 1000,
        [cuadrilla["ana"], cuadrilla["luis"]], cerrar=False,
    )

    assert s.liquidacion_minima(conn, cuadrilla["grupo"]) == []
