"""Tests de la serie del NAV de fondos.

Un fondo no cotiza en Yahoo: su único dato es el valor liquidativo que publica
quefondos, una vez al día. Para poder leerlo técnicamente hace falta que ese NAV
quede en `markets_precio_historial` como un cierre más. Sin serie no hay
tendencia, y sin tendencia el veredicto de un fondo sería inventado.
"""

from __future__ import annotations

import sqlite3
from contextlib import nullcontext
from decimal import Decimal

import pytest

from core import db
from modules.markets import service as s
from modules.markets.module import Cartera

ISIN = "IE00BYX5MX67"

HTML_FONDO = (
    '<span class="floatleft">Valor liquidativo: </span>'
    '<span class="floatright">16,929200 EUR</span>'
    '<span class="floatright">04/11/2026</span>'
)

HTML_SIN_FECHA = (
    '<span class="floatleft">Valor liquidativo: </span>'
    '<span class="floatright">16,929200 EUR</span>'
)

ECB = (
    '<Cube><Cube time="2026-11-04">'
    '<Cube currency="USD" rate="1.1165"/></Cube></Cube>'
)


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, s.TABLAS)
    return c


@pytest.fixture()
def modulo(conn):
    return Cartera(lambda: nullcontext(conn))


class TransporteFalso:
    """Devuelve el HTML del fondo para quefondos y los tipos para el BCE."""

    def __init__(self, cuerpo: str = HTML_FONDO) -> None:
        self.cuerpo = cuerpo
        self.urls: list[str] = []

    def obtener(self, url: str, timeout: float = 20.0) -> str:
        self.urls.append(url)
        return ECB if "europa.eu" in url else self.cuerpo


def _historico(conn, instrumento: str = ISIN) -> list[tuple[str, str]]:
    return [
        (f["fecha"], f["precio"])
        for f in conn.execute(
            "SELECT fecha, precio FROM markets_precio_historial "
            "WHERE instrumento = ? ORDER BY fecha",
            (instrumento,),
        )
    ]


def test_actualizar_fondos_guarda_el_nav_en_el_historico(conn, modulo):
    s.guardar_participaciones(conn, ISIN, Decimal("10"))

    r = modulo.actualizar_fondos(transporte=TransporteFalso())

    assert r["ok"] is True
    # El cierre es el NAV por participación, no el valor de la posición: 10
    # participaciones a 16,9292 valen 169,292, y eso no es un precio.
    assert _historico(conn) == [("2026-11-04", "16.929200")]


def test_actualizar_fondos_no_duplica_el_mismo_dia(conn, modulo):
    s.guardar_participaciones(conn, ISIN, Decimal("10"))

    modulo.actualizar_fondos(transporte=TransporteFalso())
    modulo.actualizar_fondos(transporte=TransporteFalso())

    assert len(_historico(conn)) == 1


def test_actualizar_fondos_sin_fecha_no_inventa_un_dia(conn, modulo):
    s.guardar_participaciones(conn, ISIN, Decimal("10"))

    r = modulo.actualizar_fondos(transporte=TransporteFalso(HTML_SIN_FECHA))

    # El precio actual sí se actualiza; el histórico no, porque no se sabe de qué
    # día es y una fila sin fecha rompe el orden de la serie.
    assert r["ok"] is True
    assert _historico(conn) == []
    assert s.precios(conn)[ISIN] == Decimal("16.929200")
