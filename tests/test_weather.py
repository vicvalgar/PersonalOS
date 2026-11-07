"""Tests del módulo Clima.

Cubren lo que puede romperse en silencio: la celda de rejilla (privacidad), la
caché (coste y frescura), el mapeo de códigos WMO (lo que el usuario lee) y el
contrato de módulo (ADR 003). Ninguno toca la red: el buscador se inyecta.
"""

from __future__ import annotations

import sqlite3
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone

import pytest

from core import db
from core.module import ModuloBase, validar
from modules.weather import service
from modules.weather.module import Clima


@pytest.fixture()
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, service.TABLAS)
    return c


def payload_falso() -> dict:
    hoy = datetime.now().date()
    fechas = [(hoy + timedelta(days=i)).isoformat() for i in range(7)]
    return {
        "daily": {
            "time": fechas,
            "weather_code": [0, 3, 61, 63, 95, 45, 2],
            "temperature_2m_max": [24.4, 25.1, 19.8, 18.2, 17.0, 20.5, 23.3],
            "temperature_2m_min": [12.1, 13.0, 11.4, 10.9, 9.8, 11.2, 12.6],
            "precipitation_sum": [0.0, 0.0, 4.2, 11.6, 22.0, 0.0, 0.0],
            "wind_speed_10m_max": [12.0, 15.5, 28.3, 31.0, 40.2, 8.0, 10.4],
        }
    }


# --- Privacidad: la celda no puede revelar la ubicación exacta ---------------

def test_celda_redondea_a_rejilla_gruesa():
    assert service.celda(37.3849, -6.1287) == "37.4,-6.1"


def test_la_peticion_usa_la_celda_no_las_coordenadas_exactas():
    url = service._url(37.4, -6.1)
    assert "latitude=37.4" in url
    assert "longitude=-6.1" in url
    assert "37.38" not in url


# --- Caché -------------------------------------------------------------------

def test_primera_consulta_va_a_la_red_y_guarda(conn):
    llamadas = []

    def buscador(lat, lon):
        llamadas.append((lat, lon))
        return payload_falso()

    r = service.previsión(conn, buscador=buscador)
    assert len(llamadas) == 1
    assert r["desde_cache"] is False
    assert len(r["dias"]) == 7


def test_segunda_consulta_usa_cache_y_no_llama_a_la_red(conn):
    llamadas = []

    def buscador(lat, lon):
        llamadas.append(1)
        return payload_falso()

    service.previsión(conn, buscador=buscador)
    r = service.previsión(conn, buscador=buscador)

    assert len(llamadas) == 1, "la segunda consulta no debe salir a la red"
    assert r["desde_cache"] is True


def test_cache_caducada_vuelve_a_consultar(conn):
    llamadas = []

    def buscador(lat, lon):
        llamadas.append(1)
        return payload_falso()

    service.previsión(conn, buscador=buscador)
    viejo = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
    conn.execute("UPDATE weather_cache SET obtenido_en = ?", (viejo,))

    service.previsión(conn, buscador=buscador)
    assert len(llamadas) == 2


def test_sin_red_devuelve_error_sin_romper(conn):
    def buscador(lat, lon):
        raise OSError("sin red")

    r = service.previsión(conn, buscador=buscador)
    assert r["dias"] == []
    assert "No se pudo consultar" in r["error"]


# --- Lo que el usuario lee ---------------------------------------------------

def test_codigos_wmo_se_traducen():
    assert service.describir(0) == ("Despejado", False)
    assert service.describir(61) == ("Lluvia débil", True)
    assert service.describir(95) == ("Tormenta", True)
    assert service.describir(9999) == ("Sin dato", False)


def test_interpretar_marca_los_dias_de_lluvia():
    dias = service.interpretar(payload_falso())
    assert len(dias) == 7
    assert [d.llueve for d in dias] == [False, False, True, True, True, False, False]
    assert dias[4].lluvia_mm == 22.0
    assert dias[0].t_max == 24.4


# --- Contrato de módulo (ADR 003) -------------------------------------------

def test_el_modulo_cumple_el_contrato(conn):
    m = Clima(lambda: nullcontext(conn))
    validar(m)
    assert m.clasificacion in ("private", "internal", "public")
    assert m.necesita_llm is False
    assert "prevision" in m.queries()


def test_una_clasificacion_invalida_no_registra(conn):
    with pytest.raises(ValueError):
        ModuloBase(nombre="x", titulo="X", clasificacion="secreto")


def test_una_tabla_sin_prefijo_no_registra(conn):
    with pytest.raises(ValueError):
        ModuloBase(
            nombre="x", titulo="X", clasificacion="public",
            tablas=["CREATE TABLE otra (a INTEGER);"], prefijo_tablas="weather",
        )


def test_un_modulo_que_necesita_llm_sin_ruta_no_registra():
    class Malo(ModuloBase):
        pass

    with pytest.raises(ValueError):
        validar(Malo(nombre="x", titulo="X", clasificacion="public", necesita_llm=True))
