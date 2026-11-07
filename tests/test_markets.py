"""Tests de cartera.

El dinero es donde un bug **miente en silencio**, así que estos tests van a las
reglas, no al camino feliz: float prohibido, redondeo explícito, venta
proporcional, y que no se pueda vender lo que no se tiene sin avisar.
"""

from __future__ import annotations

import sqlite3
from contextlib import nullcontext
from decimal import Decimal

import pytest

from core import db
from core.module import validar
from modules.markets import service as s
from modules.markets.module import Cartera


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, s.TABLAS)
    return c


def op(tipo="compra", cant="10", precio="100", **kw) -> s.Operacion:
    base = dict(
        fecha=kw.pop("fecha", "2026-01-10"),
        instrumento=kw.pop("instrumento", "Fondo X"),
        clase=kw.pop("clase", "fondo"),
        tipo=tipo,
        cantidad=s.a_decimal(cant),
        precio=s.a_decimal(precio),
    )
    base.update(kw)
    for campo in ("cantidad", "precio", "comisiones"):
        if campo in base and not isinstance(base[campo], Decimal):
            base[campo] = s.a_decimal(base[campo])
    return s.Operacion(**base)


# --- Reglas monetarias -------------------------------------------------------

def test_float_esta_prohibido():
    with pytest.raises(s.ErrorMonetario, match="float prohibido"):
        s.a_decimal(0.1)


def test_str_con_coma_se_acepta():
    assert s.a_decimal("1.234,56".replace(".", "").replace(",", ".")) == Decimal("1234.56")


def test_decimal_e_int_se_aceptan():
    assert s.a_decimal(Decimal("2.5")) == Decimal("2.5")
    assert s.a_decimal(3) == Decimal("3")


def test_un_booleano_no_es_un_importe():
    with pytest.raises(s.ErrorMonetario):
        s.a_decimal(True)


def test_redondear_exige_exponente():
    with pytest.raises(s.ErrorMonetario, match="exponente"):
        s.redondear(Decimal("1.5"), "")


def test_redondeo_bancario_no_sesga():
    # 0.125 y 0.135 al par más cercano: 0.12 y 0.14, no 0.13 y 0.14.
    assert s.redondear(Decimal("0.125"), "0.01") == Decimal("0.12")
    assert s.redondear(Decimal("0.135"), "0.01") == Decimal("0.14")


def test_la_suma_no_redondea():
    total = Decimal("0.1") + Decimal("0.2")
    assert total == Decimal("0.3"), "con Decimal la suma es exacta"


# --- Derivación de posiciones ------------------------------------------------

def test_una_compra_crea_la_posicion():
    c = s.derivar([op()])
    assert len(c.posiciones) == 1
    p = c.posiciones[0]
    assert p.cantidad == Decimal("10")
    assert p.coste == Decimal("1000.00")


def test_las_comisiones_entran_en_el_coste():
    c = s.derivar([op(comisiones=Decimal("5"))])
    assert c.posiciones[0].coste == Decimal("1005.00")


def test_dos_compras_dan_coste_medio_ponderado():
    c = s.derivar([op(cant="10", precio="100"), op(cant="10", precio="200", fecha="2026-02-01")])
    p = c.posiciones[0]
    assert p.cantidad == Decimal("20")
    assert p.coste == Decimal("3000.00")
    assert p.coste_medio == Decimal("150.0000")


def test_una_venta_reduce_cantidad_y_coste_en_proporcion():
    c = s.derivar([
        op(cant="10", precio="100"),
        op(tipo="venta", cant="4", precio="150", fecha="2026-03-01"),
    ])
    p = c.posiciones[0]
    assert p.cantidad == Decimal("6")
    assert p.coste == Decimal("600.00"), "sale el 40% del coste"
    assert p.coste_medio == Decimal("100.0000"), "el coste medio no cambia al vender"


def test_vender_todo_deja_la_posicion_fuera():
    c = s.derivar([op(cant="10"), op(tipo="venta", cant="10", fecha="2026-03-01")])
    assert c.posiciones == []


def test_vender_mas_de_lo_que_hay_avisa():
    c = s.derivar([op(cant="5"), op(tipo="venta", cant="10", fecha="2026-03-01")])
    assert c.avisos
    assert "venta de 10 con sólo 5" in c.avisos[0]


def test_las_posiciones_salen_ordenadas():
    c = s.derivar([
        op(instrumento="Zeta", cant="1"),
        op(instrumento="Alfa", cant="1"),
    ])
    assert [p.instrumento for p in c.posiciones] == ["Alfa", "Zeta"]


# --- Valoración --------------------------------------------------------------

def test_sin_precio_no_hay_valor():
    c = s.derivar([op()])
    assert c.posiciones[0].valor(None) is None
    assert c.valor_total({}) is None


def test_con_precio_el_valor_es_cantidad_por_precio():
    c = s.derivar([op(cant="10", precio="100")])
    assert c.posiciones[0].valor(Decimal("120")) == Decimal("1200.00")


def test_el_valor_total_suma_las_posiciones():
    c = s.derivar([op(cant="10", precio="100"), op(instrumento="Otro", cant="2", precio="50")])
    assert c.valor_total({"Fondo X": Decimal("120"), "Otro": Decimal("60")}) == Decimal("1320.00")


# --- Validación --------------------------------------------------------------

@pytest.mark.parametrize("kw,error", [
    ({"tipo": "traspaso"}, "tipo no válido"),
    ({"clase": "inmueble"}, "clase no válida"),
    ({"cantidad": "0"}, "mayor que cero"),
    ({"precio": "-1"}, "no puede ser negativo"),
    ({"fecha": "ayer"}, "fecha no válida"),
])
def test_operaciones_invalidas(kw, error):
    with pytest.raises(s.ErrorMonetario, match=error):
        op(**kw).validar()


def test_efectivo_y_gestionado_son_clases_validas():
    """No cotizan, pero son posiciones: su valor es el declarado."""
    op(clase="efectivo").validar()
    op(clase="gestionado").validar()


# --- Persistencia e idempotencia ---------------------------------------------

def test_registrar_y_leer(conn):
    assert s.registrar(conn, op())
    assert len(s.operaciones(conn)) == 1


def test_la_misma_operacion_no_se_registra_dos_veces(conn):
    assert s.registrar(conn, op()) is True
    assert s.registrar(conn, op()) is False
    assert len(s.operaciones(conn)) == 1


def test_precios_se_guardan_y_actualizan(conn):
    s.guardar_precio(conn, "Fondo X", Decimal("110"))
    s.guardar_precio(conn, "Fondo X", Decimal("115"))
    assert s.precios(conn)["Fondo X"] == Decimal("115")


# --- Contrato de módulo ------------------------------------------------------

def test_el_modulo_cumple_el_contrato(conn):
    m = Cartera(lambda: nullcontext(conn))
    validar(m)
    assert m.clasificacion == "private"
    assert m.necesita_llm is False
    assert "registrar" in m.commands()
    assert "cartera" in m.queries()


def test_el_modulo_rechaza_un_float_con_motivo(conn):
    m = Cartera(lambda: nullcontext(conn))
    r = m.commands()["registrar"]({
        "fecha": "2026-01-10", "instrumento": "X", "clase": "fondo",
        "tipo": "compra", "cantidad": 1.5, "precio": "100",
    })
    assert not r["ok"]
    assert "float prohibido" in r["error"]


# --- Tickers que no existen: el error tiene que sugerir ----------------------

def test_sugerencias_ticker_encuentra_el_parecido():
    conocidos = ["VWCE.DE", "IWDA.AS", "AAPL"]
    assert s.sugerencias_ticker("VWCE", conocidos) == ["VWCE.DE"]
    assert s.sugerencias_ticker("ZZZZ", conocidos) == []


def test_actualizar_sugiere_un_ticker_parecido(conn, monkeypatch):
    from modules.markets import module as mod

    monkeypatch.setattr(mod.fuente, "tipos_ecb",
                        lambda transporte=None, timeout=20.0: {})
    s.mapear(conn, "Fondo X", "VWCE.DE")
    s.mapear(conn, "Fondo Y", "VWCE")
    m = Cartera(lambda: nullcontext(conn))

    class TransporteQueFalla:
        def obtener(self, url, timeout=20.0):
            if "VWCE.DE" in url:
                return ('{"chart":{"result":[{"meta":{"regularMarketPrice":100.0,'
                        '"currency":"EUR"},"timestamp":[],"indicators":{"quote":[{}]}}]}}')
            raise RuntimeError("No data found, symbol may be delisted")

    r = m.actualizar(transporte=TransporteQueFalla())
    assert r["fallos"], r
    assert "¿quisiste decir VWCE.DE?" in r["fallos"][0]


def test_el_modulo_devuelve_la_cartera(conn):
    m = Cartera(lambda: nullcontext(conn))
    m.commands()["registrar"]({
        "fecha": "2026-01-10", "instrumento": "Fondo X", "clase": "fondo",
        "tipo": "compra", "cantidad": "10", "precio": "100",
    })
    c = m.queries()["cartera"]()
    assert len(c["posiciones"]) == 1
    assert c["posiciones"][0]["coste"] == "1000.00"
    assert c["coste_total"] == "1000.00"
