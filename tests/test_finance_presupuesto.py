"""Presupuesto por categoría: el límite contra lo que llevas gastado.

Un presupuesto es de una categoría y de una moneda, así que sólo mide el gasto
de esa categoría **en esa moneda**: sumar euros con dólares daría un número que
no es dinero de ninguna de las dos (misma regla que `total_mes`).

El porcentaje es un entero. `gastado * 100 // limite`: un porcentaje con
decimales no vale un float, y el dinero de este módulo no lleva floats.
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
def cuenta(conn):
    return s.crear_cuenta(conn, "Nómina")


@pytest.fixture
def comida(conn):
    return s.crear_categoria(conn, "Comida", "gasto")


# --- Alta y listado ----------------------------------------------------------

def test_un_presupuesto_se_crea_y_se_lista(conn, comida):
    ident = s.crear_presupuesto(conn, comida, "2026-11", "300")

    (presupuesto,) = s.presupuestos(conn, "2026-11")
    assert presupuesto.id == ident
    assert presupuesto.categoria_id == comida
    assert presupuesto.periodo == "2026-11"
    assert presupuesto.importe == 30000, "el importe se guarda en unidades menores"
    assert presupuesto.moneda == "EUR"


def test_los_presupuestos_se_filtran_por_periodo(conn, comida):
    s.crear_presupuesto(conn, comida, "2026-11", "300")

    assert s.presupuestos(conn, "2026-12") == []


def test_un_presupuesto_para_una_categoria_de_gasto_se_acepta(conn):
    ocio = s.crear_categoria(conn, "Ocio", "gasto")

    assert s.crear_presupuesto(conn, ocio, "2026-11", "120")


def test_un_presupuesto_para_una_categoria_de_ingreso_se_rechaza(conn):
    nomina = s.crear_categoria(conn, "Nómina", "ingreso")

    with pytest.raises(s.ErrorFinanzas, match="ingreso"):
        s.crear_presupuesto(conn, nomina, "2026-11", "300")


def test_una_categoria_inexistente_se_rechaza_con_mensaje_claro(conn):
    with pytest.raises(s.ErrorFinanzas, match="categoría"):
        s.crear_presupuesto(conn, "no-existe", "2026-11", "300")


def test_dos_presupuestos_de_la_misma_categoria_y_periodo_se_rechazan(conn, comida):
    s.crear_presupuesto(conn, comida, "2026-11", "300")

    with pytest.raises(s.ErrorFinanzas) as error:
        s.crear_presupuesto(conn, comida, "2026-11", "500")

    mensaje = str(error.value)
    assert "ya hay un presupuesto" in mensaje
    assert "UNIQUE" not in mensaje, "el choque de la base no se filtra al usuario"
    assert len(s.presupuestos(conn, "2026-11")) == 1


def test_la_misma_categoria_en_otro_periodo_es_otro_presupuesto(conn, comida):
    s.crear_presupuesto(conn, comida, "2026-11", "300")
    s.crear_presupuesto(conn, comida, "2026-12", "350")

    assert len(s.presupuestos(conn, "2026-11")) == 1
    assert len(s.presupuestos(conn, "2026-12")) == 1


@pytest.mark.parametrize("periodo", ["2026-13", "2026-1", "11/2026", "2026-11-01", ""])
def test_un_periodo_que_no_es_aaaa_mm_se_rechaza(conn, comida, periodo):
    with pytest.raises(s.ErrorFinanzas, match="periodo"):
        s.crear_presupuesto(conn, comida, periodo, "300")


@pytest.mark.parametrize("importe", ["0", "-50"])
def test_un_importe_que_no_es_positivo_se_rechaza(conn, comida, importe):
    with pytest.raises(s.ErrorFinanzas, match="importe"):
        s.crear_presupuesto(conn, comida, "2026-11", importe)


def test_una_moneda_que_no_es_codigo_se_rechaza(conn, comida):
    with pytest.raises(s.ErrorFinanzas, match="moneda"):
        s.crear_presupuesto(conn, comida, "2026-11", "300", moneda="euros")


# --- Borrado -----------------------------------------------------------------

def test_borrar_un_presupuesto_lo_saca_de_la_lista_sin_perderlo(conn, comida):
    ident = s.crear_presupuesto(conn, comida, "2026-11", "300")

    assert s.borrar_presupuesto(conn, ident) is True
    assert s.presupuestos(conn, "2026-11") == []
    assert s.estado_presupuestos(conn, "2026-11") == []

    fila = conn.execute(
        "SELECT deleted_at, rev FROM finance_presupuesto WHERE id=?", (ident,)
    ).fetchone()
    assert fila["deleted_at"] is not None, "es borrado suave: la fila sigue"
    assert fila["rev"] == 2


def test_borrar_dos_veces_devuelve_false(conn, comida):
    ident = s.crear_presupuesto(conn, comida, "2026-11", "300")

    assert s.borrar_presupuesto(conn, ident) is True
    assert s.borrar_presupuesto(conn, ident) is False


def test_volver_a_fijar_un_presupuesto_quitado_lo_revive(conn, comida):
    """Quitarlo por error no puede dejar la categoría sin presupuesto nunca más."""
    ident = s.crear_presupuesto(conn, comida, "2026-11", "300")
    s.borrar_presupuesto(conn, ident)

    otra_vez = s.crear_presupuesto(conn, comida, "2026-11", "500")

    assert otra_vez == ident, "se revive la misma fila: la UNIQUE no deja otra"
    (presupuesto,) = s.presupuestos(conn, "2026-11")
    assert presupuesto.importe == 50000
    fila = conn.execute(
        "SELECT deleted_at, rev FROM finance_presupuesto WHERE id=?", (ident,)
    ).fetchone()
    assert fila["deleted_at"] is None
    assert fila["rev"] == 3, "borrar y revivir deja rastro en rev"


# --- Estado: límite contra gastado -------------------------------------------

def test_sin_gasto_el_estado_es_cero_y_cero_por_ciento(conn, comida):
    s.crear_presupuesto(conn, comida, "2026-11", "300")

    (estado,) = s.estado_presupuestos(conn, "2026-11")
    assert estado.categoria_id == comida
    assert estado.categoria == "Comida"
    assert estado.moneda == "EUR"
    assert estado.limite == 30000
    assert estado.gastado == 0
    assert estado.restante == 30000
    assert estado.porcentaje == 0


def test_por_debajo_del_limite_queda_restante(conn, cuenta, comida):
    s.crear_presupuesto(conn, comida, "2026-11", "300")
    s.registrar(conn, cuenta, "2026-11-05", "gasto", "120", categoria_id=comida)

    (estado,) = s.estado_presupuestos(conn, "2026-11")
    assert estado.gastado == 12000
    assert estado.restante == 18000
    assert estado.porcentaje == 40


def test_justo_en_el_limite_no_queda_nada(conn, cuenta, comida):
    s.crear_presupuesto(conn, comida, "2026-11", "300")
    s.registrar(conn, cuenta, "2026-11-05", "gasto", "300", categoria_id=comida)

    (estado,) = s.estado_presupuestos(conn, "2026-11")
    assert estado.gastado == 30000
    assert estado.restante == 0
    assert estado.porcentaje == 100


def test_por_encima_del_limite_el_restante_es_negativo(conn, cuenta, comida):
    s.crear_presupuesto(conn, comida, "2026-11", "300")
    s.registrar(conn, cuenta, "2026-11-05", "gasto", "450", categoria_id=comida)

    (estado,) = s.estado_presupuestos(conn, "2026-11")
    assert estado.gastado == 45000
    assert estado.restante == -15000, "pasarse deja el restante en negativo, no en cero"
    assert estado.porcentaje == 150


def test_el_porcentaje_es_un_entero_sin_decimales(conn, cuenta, comida):
    """100 de 300 es 33,33 %: el porcentaje se trunca, no se guarda en un float."""
    s.crear_presupuesto(conn, comida, "2026-11", "3")
    s.registrar(conn, cuenta, "2026-11-05", "gasto", "1", categoria_id=comida)

    (estado,) = s.estado_presupuestos(conn, "2026-11")
    assert estado.porcentaje == 33
    assert isinstance(estado.porcentaje, int)


def test_el_gasto_de_otro_mes_no_cuenta(conn, cuenta, comida):
    s.crear_presupuesto(conn, comida, "2026-11", "300")
    s.registrar(conn, cuenta, "2026-10-31", "gasto", "100", categoria_id=comida)

    (estado,) = s.estado_presupuestos(conn, "2026-11")
    assert estado.gastado == 0


def test_el_gasto_sin_categoria_no_cuenta_en_ningun_presupuesto(conn, cuenta, comida):
    s.crear_presupuesto(conn, comida, "2026-11", "300")
    s.registrar(conn, cuenta, "2026-11-05", "gasto", "100")

    (estado,) = s.estado_presupuestos(conn, "2026-11")
    assert estado.gastado == 0


def test_un_presupuesto_en_euros_no_cuenta_el_gasto_en_dolares(conn, comida):
    """Un presupuesto es de una moneda: el gasto de otra divisa no lo consume."""
    euros = s.crear_cuenta(conn, "Nómina", moneda="EUR")
    dolares = s.crear_cuenta(conn, "Viaje", moneda="USD")
    s.crear_presupuesto(conn, comida, "2026-11", "300", moneda="EUR")
    s.registrar(conn, euros, "2026-11-05", "gasto", "100", categoria_id=comida)
    s.registrar(conn, dolares, "2026-11-06", "gasto", "200", categoria_id=comida)

    (estado,) = s.estado_presupuestos(conn, "2026-11")
    assert estado.gastado == 10000, "200 USD no es gasto en euros"
    assert estado.restante == 20000
    assert estado.porcentaje == 33


def test_un_presupuesto_en_dolares_mide_el_gasto_en_dolares(conn, comida):
    dolares = s.crear_cuenta(conn, "Viaje", moneda="USD")
    s.crear_presupuesto(conn, comida, "2026-11", "100", moneda="USD")
    s.registrar(conn, dolares, "2026-11-06", "gasto", "50", categoria_id=comida)

    (estado,) = s.estado_presupuestos(conn, "2026-11")
    assert estado.moneda == "USD"
    assert estado.gastado == 5000
    assert estado.restante == 5000
    assert estado.porcentaje == 50


def test_el_estado_se_ordena_por_porcentaje_descendente(conn, cuenta):
    """Lo que está a punto de reventar va arriba."""
    comida = s.crear_categoria(conn, "Comida", "gasto")
    ocio = s.crear_categoria(conn, "Ocio", "gasto")
    transporte = s.crear_categoria(conn, "Transporte", "gasto")
    s.crear_presupuesto(conn, comida, "2026-11", "300")
    s.crear_presupuesto(conn, ocio, "2026-11", "100")
    s.crear_presupuesto(conn, transporte, "2026-11", "200")
    s.registrar(conn, cuenta, "2026-11-05", "gasto", "150", categoria_id=comida)
    s.registrar(conn, cuenta, "2026-11-06", "gasto", "120", categoria_id=ocio)

    estados = s.estado_presupuestos(conn, "2026-11")

    assert [e.categoria for e in estados] == ["Ocio", "Comida", "Transporte"]
    assert [e.porcentaje for e in estados] == [120, 50, 0]
