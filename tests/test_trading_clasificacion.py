"""Qué se puede analizar de cada posición, y por qué no cuando no se puede.

Lo que se fija acá son las reglas de T2, no el camino feliz:

  - **Cada clase se analiza por lo que es.** Una acción, un índice, un fondo, una
    materia prima y una cripto tienen serie propia; el efectivo y lo gestionado
    no cotizan y su valor es el declarado.
  - **`sin_serie` no es una identidad.** Es el estado de una posición que no se
    puede analizar. La insignia muestra lo que la posición *es* y el motivo dice
    por qué no hay veredicto: «no se pudo» sin decir por qué no sirve.
  - **Una serie corta no es una tendencia plana.** Por debajo de veinte cierres
    el veredicto dice cuántos hay y cuántos hacen falta. Un fondo recién
    sembrado cae acá, y decirlo es la respuesta correcta.
  - **El índice se reconoce por el ticker.** `indice` no existe en el vocabulario
    de la cartera, así que sólo puede venir de la convención de Yahoo (`^GSPC`).
  - **Una clase desconocida no se adivina.** Cae sin analizar con su nombre en el
    motivo.
  - **Una cartera ilegible no es una cartera de ceros.** Vuelve vacía con su
    error.

Todo pasa por la interfaz pública (`service.clasificar` y `service.posiciones`).
Las posiciones se siembran con `registrar`, `mapear` y `guardar_cierres` del
módulo Cartera, no con SQL a mano: así el valor y el peso salen de las reglas de
verdad y lo que se afirma es lo que la pantalla de Cartera mostraría.
"""

from __future__ import annotations

import sqlite3
from collections import namedtuple
from datetime import date, timedelta
from decimal import Decimal

import pytest

from core import db
from modules.markets.service import TABLAS as TABLAS_MARKETS
from modules.markets.service import (
    Operacion,
    guardar_cierres,
    guardar_precio,
    mapear,
    registrar,
)
from modules.trading import service as s

# Lo que `guardar_cierres` sabe guardar: fecha, precio y, si la fuente los trajo,
# el máximo y el mínimo. Acá no hacen falta, pero la forma es la del módulo.
Cierre = namedtuple("Cierre", "fecha precio maximo minimo")


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, s.TABLAS + TABLAS_MARKETS)
    return c


def sembrar(conn, instrumento: str, clase: str, ticker: str = "",
            clase_mapeo: str | None = None, cierres: int = 30,
            precio: str = "10", cantidad: str = "2",
            precio_compra: str = "5") -> None:
    """Una posición real de la cartera, con su mapeo, sus cierres y su precio.

    `clase_mapeo` existe por una razón concreta: `mapear` valida contra el
    vocabulario de Cartera, que no tiene `indice`. Un índice se registra como
    acción y se mapea a un ticker de Yahoo que empieza con `^`.
    """
    registrar(conn, Operacion(
        fecha="2026-01-02", instrumento=instrumento, clase=clase,
        tipo="compra", cantidad=Decimal(cantidad), precio=Decimal(precio_compra),
    ))
    if ticker:
        mapear(conn, instrumento, ticker, clase_mapeo or clase, "EUR")
    if cierres:
        inicio = date(2026, 1, 1)
        guardar_cierres(conn, instrumento, [
            Cierre(
                (inicio + timedelta(days=i)).isoformat(),
                Decimal(precio) + Decimal(i) / Decimal(4),
                None, None,
            )
            for i in range(cierres)
        ])
    guardar_precio(conn, instrumento, Decimal(precio), "EUR")
    conn.commit()


# --- La clasificación: función pura, sin base --------------------------------


def test_una_accion_con_serie_se_analiza_como_accion():
    assert s.clasificar("accion", "NVDA", 30) == {
        "clase": "accion", "analizable": True, "motivo": "",
    }


def test_un_indice_se_reconoce_por_el_ticker_de_yahoo():
    # `indice` no está en el vocabulario de la cartera: llega por el `^` de Yahoo.
    resultado = s.clasificar("accion", "^GSPC", 30)

    assert resultado["clase"] == "indice"
    assert resultado["analizable"] is True


def test_un_fondo_con_serie_se_analiza_como_fondo():
    resultado = s.clasificar("fondo", "IE00BYX5MX67", 30)

    assert resultado["clase"] == "fondo"
    assert resultado["analizable"] is True


def test_una_materia_prima_con_serie_se_analiza_como_materia():
    resultado = s.clasificar("materia", "SI=F", 30)

    assert resultado["clase"] == "materia"
    assert resultado["analizable"] is True


def test_una_cripto_con_serie_se_analiza_como_cripto():
    resultado = s.clasificar("cripto", "BTC-USD", 30)

    assert resultado["clase"] == "cripto"
    assert resultado["analizable"] is True


def test_el_efectivo_es_declarado_y_no_tiene_serie():
    resultado = s.clasificar("efectivo", "", 0)

    assert resultado["analizable"] is False
    assert resultado["clase"] == "efectivo"
    assert "declarada" in resultado["motivo"]


def test_lo_gestionado_es_declarado_y_no_tiene_serie():
    # Un robo-advisor no publica desglose: no hay serie ni descomposición.
    resultado = s.clasificar("gestionado", "", 0)

    assert resultado["analizable"] is False
    assert resultado["clase"] == "gestionado"
    assert "declarada" in resultado["motivo"]


def test_sin_ticker_ni_serie_el_motivo_dice_las_dos_cosas():
    resultado = s.clasificar("accion", "", 0)

    assert resultado["analizable"] is False
    assert "serie insuficiente" in resultado["motivo"]
    assert "ticker mapeado" in resultado["motivo"]


def test_un_fondo_sin_ticker_se_analiza_si_tiene_su_serie():
    # El NAV de un fondo se guarda bajo el ISIN, sin ticker: la serie alcanza.
    resultado = s.clasificar("fondo", "", s.MINIMO_CIERRES)

    assert resultado["analizable"] is True
    assert resultado["clase"] == "fondo"


def test_una_serie_corta_no_alcanza_para_una_tendencia():
    resultado = s.clasificar("fondo", "IE00BYX5MX67", s.MINIMO_CIERRES - 1)

    assert resultado["analizable"] is False
    assert resultado["clase"] == "fondo"
    assert f"{s.MINIMO_CIERRES - 1} de {s.MINIMO_CIERRES}" in resultado["motivo"]


def test_la_ventana_minima_ya_alcanza():
    resultado = s.clasificar("fondo", "IE00BYX5MX67", s.MINIMO_CIERRES)

    assert resultado["analizable"] is True
    assert resultado["motivo"] == ""


def test_una_clase_que_no_existe_no_se_adivina():
    resultado = s.clasificar("derivado", "X", 30)

    assert resultado["analizable"] is False
    assert resultado["clase"] == "derivado"
    assert "no reconocida" in resultado["motivo"]


# --- La cartera entera: cada posición con su clase --------------------------


def test_las_cinco_clases_de_la_cartera_real_salen_clasificadas(conn):
    sembrar(conn, "NVDA", "accion", "NVDA")
    sembrar(conn, "SP500", "accion", "^GSPC")
    sembrar(conn, "IE00BYX5MX67", "fondo", cierres=0)
    sembrar(conn, "XAG", "materia", "SI=F")
    sembrar(conn, "Efectivo", "efectivo", cierres=0)
    sembrar(conn, "Revolut Robo-advisor", "gestionado", cierres=0)

    salida = s.posiciones(conn)

    assert salida["error"] == ""
    por = {p["instrumento"]: p for p in salida["posiciones"]}
    assert por["NVDA"]["clase"] == "accion"
    assert por["NVDA"]["clase_analisis"] == "accion"
    assert por["SP500"]["clase"] == "indice"
    assert por["XAG"]["clase"] == "materia"
    # El fondo todavía no tiene serie: la clase la dice, el estado la niega.
    assert por["IE00BYX5MX67"]["clase"] == "fondo"
    assert por["IE00BYX5MX67"]["clase_analisis"] == "sin_serie"
    assert "serie insuficiente" in por["IE00BYX5MX67"]["motivo"]
    assert por["Efectivo"]["clase_analisis"] == "sin_serie"
    assert "declarada" in por["Efectivo"]["motivo"]
    assert por["Revolut Robo-advisor"]["clase_analisis"] == "sin_serie"


def test_el_valor_y_el_peso_salen_de_la_cartera(conn):
    # NVDA vale 3 × 100 = 300 y MSFT 4 × 50 = 200: NVDA pesa 60 %.
    sembrar(conn, "NVDA", "accion", "NVDA", precio="100", cantidad="3")
    sembrar(conn, "MSFT", "accion", "MSFT", precio="50", cantidad="4")

    por = {p["instrumento"]: p for p in s.posiciones(conn)["posiciones"]}

    assert por["NVDA"]["valor"] == Decimal("300.00")
    assert por["NVDA"]["peso"] == Decimal("60.0")
    assert por["NVDA"]["coste_medio"] == Decimal("5.0000")
    assert por["NVDA"]["moneda"] == "EUR"
    assert por["NVDA"]["ticker"] == "NVDA"


def test_los_cierres_se_cuentan_por_instrumento(conn):
    sembrar(conn, "NVDA", "accion", "NVDA", cierres=30)
    sembrar(conn, "PLTR", "accion", "PLTR", cierres=7)

    por = {p["instrumento"]: p for p in s.posiciones(conn)["posiciones"]}

    assert por["NVDA"]["cierres"] == 30
    assert por["PLTR"]["cierres"] == 7
    assert por["PLTR"]["analizable"] is False


def test_una_cartera_ilegible_lo_dice_y_no_devuelve_ceros(conn):
    # Sin las tablas de Cartera (módulo desregistrado) no se puede leer nada.
    conn.execute("DROP TABLE markets_operacion")

    salida = s.posiciones(conn)

    assert salida["posiciones"] == []
    assert "no se pudo leer la cartera" in salida["error"]


def test_una_cartera_vacia_no_es_un_error(conn):
    salida = s.posiciones(conn)

    assert salida == {"posiciones": [], "error": ""}
