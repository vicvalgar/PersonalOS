"""Fundamentales de SEC EDGAR: las cuentas de una empresa, con su fecha.

Todos los tests usan un **transporte inyectado**: ninguno toca la red. Las
respuestas de ejemplo tienen la forma real de EDGAR (`company_tickers.json` y
`companyfacts`), recortadas a lo que el módulo lee.

Lo que se fija acá son las reglas, no el camino feliz:

  - El CIK va **con diez dígitos**, que es como lo pide la URL de la SEC.
  - Cada cifra lleva el periodo que cubre y **la fecha en que se presentó**.
  - Un hecho presentado **después** de `hasta` no se usa: para eso está EDGAR y
    no un scraper. Se usa el anterior, no un hueco.
  - Sin CIK no hay cifras: un error honesto, nunca seis ceros presentados como
    éxito.
  - Nada lanza. Ni una red caída ni un JSON roto: `error` en español.
  - Todo es `Decimal`. Un `float` ya perdió precisión antes de llegar.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from modules.trading import fundamentales as f

# --- Fixtures con la forma real de EDGAR -------------------------------------

# Recorte de `https://www.sec.gov/files/company_tickers.json`: un objeto con
# claves numéricas correlativas, no una lista.
TICKERS = {
    "0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."},
    "1": {"cik_str": 789019, "ticker": "MSFT", "title": "Microsoft Corporation"},
}

# Recorte de `companyfacts`. Los hechos de balance (activos, pasivos,
# patrimonio, efectivo) son instantáneos: sólo traen `end`. Los de resultado
# (ingresos, beneficio) cubren un periodo: traen `start` y `end`. Todos traen
# `filed`, que es lo que hace posible el point-in-time.
HECHOS = {
    "cik": 320193,
    "entityName": "Apple Inc.",
    "facts": {
        "us-gaap": {
            "Assets": {
                "label": "Assets",
                "units": {
                    "USD": [
                        # El año anterior, presentado el 2024-11-01.
                        {"end": "2024-09-28", "val": 364980000000,
                         "filed": "2024-11-01", "form": "10-K", "fy": 2024, "fp": "FY"},
                        # El año corriente, presentado el 2025-10-31.
                        {"end": "2025-09-27", "val": 359241000000,
                         "filed": "2025-10-31", "form": "10-K", "fy": 2025, "fp": "FY"},
                    ]
                },
            },
            "Liabilities": {
                "units": {
                    "USD": [
                        {"end": "2025-09-27", "val": 285508000000,
                         "filed": "2025-10-31", "form": "10-K"},
                    ]
                },
            },
            "StockholdersEquity": {
                "units": {
                    "USD": [
                        {"end": "2025-09-27", "val": 73733000000,
                         "filed": "2025-10-31", "form": "10-K"},
                    ]
                },
            },
            "RevenueFromContractWithCustomerExcludingAssessedTax": {
                "units": {
                    "USD": [
                        {"start": "2024-09-29", "end": "2025-09-27", "val": 416161000000,
                         "filed": "2025-10-31", "form": "10-K", "fy": 2025, "fp": "FY"},
                    ]
                },
            },
            "NetIncomeLoss": {
                "units": {
                    "USD": [
                        {"start": "2024-09-29", "end": "2025-09-27", "val": 112010000000,
                         "filed": "2025-10-31", "form": "10-K", "fy": 2025, "fp": "FY"},
                    ]
                },
            },
            "CashAndCashEquivalentsAtCarryingValue": {
                "units": {
                    "USD": [
                        {"end": "2025-09-27", "val": 35934000000,
                         "filed": "2025-10-31", "form": "10-K"},
                    ]
                },
            },
        }
    },
}

# El mismo balance, más un trimestre de beneficio presentado **después** del
# anual. Un trimestre y un año no son la misma cifra: el anual es el que se
# compara de un ejercicio a otro.
HECHOS_CON_TRIMESTRE = {
    "cik": 320193,
    "entityName": "Apple Inc.",
    "facts": {
        "us-gaap": {
            "NetIncomeLoss": {
                "units": {
                    "USD": [
                        {"start": "2024-09-29", "end": "2025-09-27", "val": 112010000000,
                         "filed": "2025-10-31", "form": "10-K", "fy": 2025, "fp": "FY"},
                        {"start": "2025-09-28", "end": "2025-12-27", "val": 42000000000,
                         "filed": "2026-02-01", "form": "10-Q", "fy": 2026, "fp": "Q1"},
                    ]
                },
            },
        }
    },
}


class TransporteFalso:
    """Transporte inyectado: devuelve el cuerpo que corresponda a la URL.

    Guarda las URLs pedidas para poder afirmar qué se llamó y qué no.
    """

    def __init__(self, respuestas: dict[str, str]):
        self.respuestas = respuestas
        self.llamadas: list[str] = []

    def obtener(self, url: str, timeout: float = 10.0) -> str:
        self.llamadas.append(url)
        for fragmento, cuerpo in self.respuestas.items():
            if fragmento in url:
                return cuerpo
        raise AssertionError(f"URL no prevista en el test: {url}")


class TransporteQueFalla:
    """Una red caída: el módulo no puede dejarla escapar."""

    def obtener(self, url: str, timeout: float = 10.0) -> str:
        raise OSError("sin ruta al host")


def transporte(hechos: dict = HECHOS) -> TransporteFalso:
    return TransporteFalso({
        "company_tickers.json": json.dumps(TICKERS),
        "companyfacts/CIK0000320193.json": json.dumps(hechos),
    })


# --- CIK ---------------------------------------------------------------------

def test_cik_se_rellena_a_diez_digitos():
    # 320193 son seis dígitos: la URL de la SEC los quiere con diez.
    assert f.cik_de("AAPL", transporte=transporte()) == "0000320193"


def test_cik_de_un_ticker_desconocido_es_none():
    assert f.cik_de("NOEXISTE", transporte=transporte()) is None


def test_cik_no_distingue_mayusculas():
    assert f.cik_de("aapl", transporte=transporte()) == "0000320193"


# --- Las seis cifras ---------------------------------------------------------

def test_resumen_extrae_las_seis_cifras():
    r = f.resumen("AAPL", transporte=transporte())

    assert r["error"] == ""
    assert r["ticker"] == "AAPL"
    assert r["cik"] == "0000320193"
    assert r["nombre"] == "Apple Inc."
    assert r["cifras"]["activos"] == {
        "valor": Decimal("359241000000"),
        "periodo": "2025-09-27",
        "presentado": "2025-10-31",
    }
    assert r["cifras"]["pasivos"]["valor"] == Decimal("285508000000")
    assert r["cifras"]["patrimonio"]["valor"] == Decimal("73733000000")
    assert r["cifras"]["ingresos"]["valor"] == Decimal("416161000000")
    assert r["cifras"]["beneficio_neto"]["valor"] == Decimal("112010000000")
    assert r["cifras"]["efectivo"]["valor"] == Decimal("35934000000")


def test_el_periodo_de_un_flujo_es_el_cierre_del_periodo():
    # Ingresos cubre 2024-09-29 .. 2025-09-27 y se presentó el 2025-10-31.
    r = f.resumen("AAPL", transporte=transporte())
    assert r["cifras"]["ingresos"]["periodo"] == "2025-09-27"
    assert r["cifras"]["ingresos"]["presentado"] == "2025-10-31"


def test_todas_las_cifras_son_decimal():
    r = f.resumen("AAPL", transporte=transporte())
    for nombre, cifra in r["cifras"].items():
        assert isinstance(cifra["valor"], Decimal), f"{nombre} no es Decimal"


# --- Point-in-time -----------------------------------------------------------

def test_un_hecho_presentado_despues_de_hasta_se_excluye():
    # El balance del 2025-09-27 se presentó el 2025-10-31: al 2025-01-01 no
    # existía para el analista, así que se usa el del año anterior.
    r = f.resumen("AAPL", transporte=transporte(), hasta="2025-01-01")

    assert r["error"] == ""
    assert r["cifras"]["activos"] == {
        "valor": Decimal("364980000000"),
        "periodo": "2024-09-28",
        "presentado": "2024-11-01",
    }


def test_un_hecho_presentado_el_mismo_dia_de_hasta_se_acepta():
    # El límite es «presentado hasta hoy», no «presentado antes de hoy».
    r = f.resumen("AAPL", transporte=transporte(), hasta="2025-10-31")
    assert r["cifras"]["activos"]["valor"] == Decimal("359241000000")


def test_sin_hasta_se_usa_lo_ultimo_presentado():
    r = f.resumen("AAPL", transporte=transporte())
    assert r["cifras"]["activos"]["presentado"] == "2025-10-31"


def test_lo_que_no_se_presento_todavia_queda_en_none():
    # Al 2024-06-01 no había ni un 10-K de 2025: las cifras no existen.
    r = f.resumen("AAPL", transporte=transporte(), hasta="2024-06-01")
    assert r["error"] == ""
    assert r["cifras"]["activos"] is None
    assert r["cifras"]["ingresos"] is None


def test_una_cifra_trimestral_no_desplaza_a_la_anual():
    # El trimestre se presentó después (2026-02-01) y termina después
    # (2025-12-27), pero es un trimestre: compararlo con un año sería mentir.
    r = f.resumen("AAPL", transporte=transporte(HECHOS_CON_TRIMESTRE))
    assert r["cifras"]["beneficio_neto"] == {
        "valor": Decimal("112010000000"),
        "periodo": "2025-09-27",
        "presentado": "2025-10-31",
    }


# --- Sin CIK, sin cifras -----------------------------------------------------

def test_ticker_sin_cik_devuelve_error_y_sin_cifras():
    r = f.resumen("IWDA.AS", transporte=transporte())

    assert r["error"] != ""
    assert "CIK" in r["error"]
    assert r["cik"] == ""
    assert r["nombre"] == ""
    assert all(cifra is None for cifra in r["cifras"].values())


def test_la_forma_es_la_misma_siempre():
    # La pantalla no tiene que distinguir éxito de fallo para leer el dict.
    claves = {"activos", "pasivos", "patrimonio", "ingresos",
              "beneficio_neto", "efectivo"}
    for r in (f.resumen("AAPL", transporte=transporte()),
              f.resumen("IWDA.AS", transporte=transporte())):
        assert set(r) == {"ticker", "cik", "nombre", "cifras", "error"}
        assert set(r["cifras"]) == claves


# --- Nada lanza --------------------------------------------------------------

def test_un_transporte_que_falla_devuelve_error():
    r = f.resumen("AAPL", transporte=TransporteQueFalla())
    assert "sin ruta al host" in r["error"] or "OSError" in r["error"]
    assert all(cifra is None for cifra in r["cifras"].values())


def test_json_malformado_devuelve_error():
    roto = TransporteFalso({"company_tickers.json": "{esto no es json"})
    r = f.resumen("AAPL", transporte=roto)
    assert "JSON" in r["error"]
    assert all(cifra is None for cifra in r["cifras"].values())


def test_un_hasta_que_no_es_fecha_devuelve_error():
    r = f.resumen("AAPL", transporte=transporte(), hasta="31/01/2025")
    assert "hasta" in r["error"]
    assert all(cifra is None for cifra in r["cifras"].values())


# --- Los otros dos puntos de entrada -----------------------------------------

def test_hechos_devuelve_el_json_crudo():
    crudo = f.hechos("AAPL", transporte=transporte())
    assert crudo["entityName"] == "Apple Inc."
    assert "us-gaap" in crudo["facts"]


def test_hechos_de_un_fallo_es_un_dict_vacio():
    assert f.hechos("AAPL", transporte=TransporteQueFalla()) == {}


# --- Identificación ante la SEC ----------------------------------------------

def test_el_agente_lleva_el_contacto_y_la_variable_de_entorno_manda(monkeypatch):
    # La SEC rechaza las peticiones sin una dirección de contacto en el
    # User-Agent, así que esto no es cosmético.
    monkeypatch.delenv("SEC_EDGAR_USER_AGENT", raising=False)
    assert "@" in f._agente() or "contacto" in f._agente()

    monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "VictorIA/0.1 (yo@ejemplo.test)")
    assert f._agente() == "VictorIA/0.1 (yo@ejemplo.test)"


def test_la_url_del_cik_usa_diez_digitos():
    t = transporte()
    f.hechos("AAPL", transporte=t)
    assert any("CIK0000320193.json" in url for url in t.llamadas)


@pytest.mark.parametrize("ticker", ["", "   "])
def test_un_ticker_vacio_no_pide_nada(ticker):
    t = transporte()
    r = f.resumen(ticker, transporte=t)
    assert r["error"] != ""
    assert t.llamadas == []
