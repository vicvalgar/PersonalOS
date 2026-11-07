"""Servicio de Finance: cuentas, categorías y transacciones.

Los importes son enteros en unidades menores y el saldo es derivado: no se
guarda un saldo, se calcula. Una sola fuente de verdad.
"""

import sqlite3

import pytest

from core import ids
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


# --- Cuentas -----------------------------------------------------------------

def test_una_cuenta_nueva_nace_con_saldo_cero(conn, cuenta):
    (fila,) = s.cuentas(conn)
    assert fila.nombre == "Nómina"
    assert fila.saldo == 0
    assert fila.moneda == "EUR"


def test_una_cuenta_sin_nombre_se_rechaza(conn):
    with pytest.raises(s.ErrorFinanzas, match="nombre"):
        s.crear_cuenta(conn, "   ")


def test_un_tipo_de_cuenta_inventado_se_rechaza(conn):
    with pytest.raises(s.ErrorFinanzas, match="tipo"):
        s.crear_cuenta(conn, "Cripto", tipo="exchange")


def test_una_moneda_que_no_es_codigo_se_rechaza(conn):
    with pytest.raises(s.ErrorFinanzas, match="moneda"):
        s.crear_cuenta(conn, "Nómina", moneda="euros")


# --- Categorías --------------------------------------------------------------

def test_las_categorias_se_filtran_por_tipo(conn):
    s.crear_categoria(conn, "Comida", "gasto")
    s.crear_categoria(conn, "Nómina", "ingreso")

    assert [c.nombre for c in s.categorias(conn, tipo="gasto")] == ["Comida"]
    assert [c.nombre for c in s.categorias(conn, tipo="ingreso")] == ["Nómina"]
    assert len(s.categorias(conn)) == 2


def test_una_categoria_padre_inexistente_se_rechaza(conn):
    with pytest.raises(s.ErrorFinanzas, match="padre"):
        s.crear_categoria(conn, "Sub", "gasto", padre_id="no-existe")


def test_un_tipo_de_categoria_inventado_se_rechaza(conn):
    with pytest.raises(s.ErrorFinanzas, match="tipo"):
        s.crear_categoria(conn, "Ocio", "capricho")


# --- Transacciones -----------------------------------------------------------

def test_un_gasto_deja_el_saldo_en_negativo(conn, cuenta):
    s.registrar(conn, cuenta, "2026-11-05", "gasto", "12,34")
    assert s.saldo(conn, cuenta) == -1234


def test_un_ingreso_deja_el_saldo_en_positivo(conn, cuenta):
    s.registrar(conn, cuenta, "2026-11-05", "ingreso", "2000")
    assert s.saldo(conn, cuenta) == 200000


def test_el_saldo_suma_ingresos_y_resta_gastos(conn, cuenta):
    s.registrar(conn, cuenta, "2026-11-05", "ingreso", "1000")
    s.registrar(conn, cuenta, "2026-11-06", "gasto", "300")
    s.registrar(conn, cuenta, "2026-11-07", "gasto", "200")
    assert s.saldo(conn, cuenta) == 50000


def test_un_importe_cero_se_rechaza(conn, cuenta):
    with pytest.raises(s.ErrorFinanzas, match="importe"):
        s.registrar(conn, cuenta, "2026-11-05", "gasto", "0")


def test_un_importe_negativo_se_rechaza(conn, cuenta):
    """El signo lo pone el tipo, no el importe. Un gasto de -5 es un ingreso."""
    with pytest.raises(s.ErrorFinanzas, match="importe"):
        s.registrar(conn, cuenta, "2026-11-05", "gasto", "-500")


def test_un_float_se_rechaza(conn, cuenta):
    with pytest.raises(s.ErrorDinero, match="float"):
        s.registrar(conn, cuenta, "2026-11-05", "gasto", 12.34)


def test_una_fecha_imposible_se_rechaza(conn, cuenta):
    with pytest.raises(s.ErrorFinanzas, match="fecha"):
        s.registrar(conn, cuenta, "2026-02-30", "gasto", "100")


def test_una_fecha_con_formato_raro_se_rechaza(conn, cuenta):
    with pytest.raises(s.ErrorFinanzas, match="fecha"):
        s.registrar(conn, cuenta, "5/11/2026", "gasto", "100")


def test_una_cuenta_inexistente_se_rechaza_con_mensaje_claro(conn):
    with pytest.raises(s.ErrorFinanzas, match="cuenta"):
        s.registrar(conn, "no-existe", "2026-11-05", "gasto", "100")


def test_una_categoria_inexistente_se_rechaza_con_mensaje_claro(conn, cuenta):
    with pytest.raises(s.ErrorFinanzas, match="categoría"):
        s.registrar(conn, cuenta, "2026-11-05", "gasto", "100", categoria_id="no-existe")


# --- Idempotencia ------------------------------------------------------------

def test_la_misma_clave_no_registra_dos_veces(conn, cuenta):
    assert s.registrar(conn, cuenta, "2026-11-05", "gasto", "100", clave="tg:1") is True
    assert s.registrar(conn, cuenta, "2026-11-05", "gasto", "100", clave="tg:1") is False
    assert len(s.transacciones(conn)) == 1


def test_claves_distintas_registran_las_dos(conn, cuenta):
    assert s.registrar(conn, cuenta, "2026-11-05", "gasto", "100", clave="tg:1") is True
    assert s.registrar(conn, cuenta, "2026-11-05", "gasto", "100", clave="tg:2") is True
    assert len(s.transacciones(conn)) == 2


def test_sin_clave_se_pueden_registrar_gastos_iguales(conn, cuenta):
    """Dos cafés de 1,50 el mismo día son dos gastos, no un duplicado."""
    s.registrar(conn, cuenta, "2026-11-05", "gasto", "1,50")
    s.registrar(conn, cuenta, "2026-11-05", "gasto", "1,50")
    assert len(s.transacciones(conn)) == 2


# --- Consultas ---------------------------------------------------------------

def test_las_transacciones_se_filtran_por_fechas(conn, cuenta):
    for dia in ("2026-10-31", "2026-11-01", "2026-11-30", "2026-12-01"):
        s.registrar(conn, cuenta, dia, "gasto", "100")

    rango = s.transacciones(conn, desde="2026-11-01", hasta="2026-11-30")
    assert [t.fecha for t in rango] == ["2026-11-01", "2026-11-30"]


def test_las_transacciones_se_filtran_por_cuenta(conn):
    una = s.crear_cuenta(conn, "Nómina")
    otra = s.crear_cuenta(conn, "Ahorro")
    s.registrar(conn, una, "2026-11-05", "gasto", "100")
    s.registrar(conn, otra, "2026-11-05", "gasto", "200")

    assert len(s.transacciones(conn, cuenta_id=una)) == 1
    assert s.saldo(conn, otra) == -20000


def test_el_gasto_por_categoria_agrupa_el_mes(conn, cuenta):
    comida = s.crear_categoria(conn, "Comida", "gasto")
    ocio = s.crear_categoria(conn, "Ocio", "gasto")
    s.registrar(conn, cuenta, "2026-11-02", "gasto", "10", categoria_id=comida)
    s.registrar(conn, cuenta, "2026-11-09", "gasto", "5,50", categoria_id=comida)
    s.registrar(conn, cuenta, "2026-11-10", "gasto", "20", categoria_id=ocio)
    s.registrar(conn, cuenta, "2026-10-10", "gasto", "99", categoria_id=ocio)

    totales = {(g.moneda, g.categoria_id): g.total for g in s.gasto_por_categoria(conn, "2026-11")}
    assert totales[("EUR", comida)] == 1550
    assert totales[("EUR", ocio)] == 2000


def test_el_gasto_por_categoria_junta_lo_que_no_tiene_categoria(conn, cuenta):
    s.registrar(conn, cuenta, "2026-11-02", "gasto", "7")
    (total,) = s.gasto_por_categoria(conn, "2026-11")
    assert total.categoria_id == "", "la clave vacía es «sin categoría»"
    assert total.total == 700


def test_el_gasto_por_categoria_no_junta_monedas_distintas(conn):
    """Sumar 100 EUR con 100 USD daría un número que no es dinero de ninguna."""
    euros = s.crear_cuenta(conn, "Nómina", moneda="EUR")
    dolares = s.crear_cuenta(conn, "Viaje", moneda="USD")
    comida = s.crear_categoria(conn, "Comida", "gasto")
    s.registrar(conn, euros, "2026-11-02", "gasto", "100", categoria_id=comida)
    s.registrar(conn, dolares, "2026-11-03", "gasto", "100", categoria_id=comida)

    totales = s.gasto_por_categoria(conn, "2026-11")

    assert [(g.moneda, g.categoria_id, g.total) for g in totales] == [
        ("EUR", comida, 10000),
        ("USD", comida, 10000),
    ]


def test_el_total_del_mes_separa_gastos_e_ingresos(conn, cuenta):
    s.registrar(conn, cuenta, "2026-11-01", "ingreso", "2000")
    s.registrar(conn, cuenta, "2026-11-02", "gasto", "500")

    totales = s.total_mes(conn, "2026-11")
    assert set(totales) == {"EUR"}, "un mes de una sola moneda devuelve una sola entrada"
    assert totales["EUR"]["ingresos"] == 200000
    assert totales["EUR"]["gastos"] == 50000
    assert totales["EUR"]["neto"] == 150000


def test_el_total_del_mes_no_junta_monedas_distintas(conn):
    """Dos divisas son dos líneas: sumarlas daría un número que no es dinero."""
    euros = s.crear_cuenta(conn, "Nómina", moneda="EUR")
    dolares = s.crear_cuenta(conn, "Viaje", moneda="USD")
    s.registrar(conn, euros, "2026-11-01", "ingreso", "1000")
    s.registrar(conn, euros, "2026-11-02", "gasto", "200")
    s.registrar(conn, dolares, "2026-11-03", "gasto", "50")

    totales = s.total_mes(conn, "2026-11")

    assert set(totales) == {"EUR", "USD"}
    assert totales["EUR"] == {"ingresos": 100000, "gastos": 20000, "neto": 80000}
    assert totales["USD"] == {"ingresos": 0, "gastos": 5000, "neto": -5000}


# --- Borrado -----------------------------------------------------------------

def test_borrar_una_transaccion_la_saca_de_los_totales_sin_perderla(conn, cuenta):
    s.registrar(conn, cuenta, "2026-11-05", "gasto", "100", clave="tg:1")
    s.registrar(conn, cuenta, "2026-11-05", "gasto", "100")
    otra = s.transacciones(conn)[1].id

    assert s.borrar_transaccion(conn, otra) is True
    assert s.saldo(conn, cuenta) == -10000
    assert len(s.transacciones(conn)) == 1

    # Sigue en la base, marcada, no borrada.
    fila = conn.execute(
        "SELECT deleted_at, rev FROM finance_transaccion WHERE id=?", (otra,)
    ).fetchone()
    assert fila["deleted_at"] is not None
    assert fila["rev"] == 2


def test_borrar_dos_veces_no_es_un_error_silencioso(conn, cuenta):
    s.registrar(conn, cuenta, "2026-11-05", "gasto", "100")
    ident = s.transacciones(conn)[0].id
    assert s.borrar_transaccion(conn, ident) is True
    assert s.borrar_transaccion(conn, ident) is False


def test_una_cuenta_borrada_no_aparece_por_defecto(conn, cuenta):
    assert s.borrar_cuenta(conn, cuenta) is True
    assert s.cuentas(conn) == []
    assert len(s.cuentas(conn, incluir_borradas=True)) == 1
