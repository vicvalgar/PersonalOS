"""UI web de Cartera: qué explica la página al usuario.

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca.
"""

import os
import shutil
import tempfile

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-cartera-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402
from modules.markets import service as mercados  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def directorio_temporal():
    """El directorio temporal se borra al terminar el módulo."""
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    """Un cliente con una base recién creada: cada test arranca de cero."""
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()
    with TestClient(shell.app) as c:
        yield c


def _una_posicion_sin_ticker(cliente) -> None:
    r = cliente.post("/api/cartera", json={
        "fecha": "2026-01-10", "instrumento": "Fondo X", "clase": "fondo",
        "tipo": "compra", "cantidad": "10", "precio": "100",
    })
    assert r.json()["ok"], r.json()


def _posicion(cliente, instrumento: str, cantidad: str, precio: str,
              moneda: str = "EUR") -> None:
    r = cliente.post("/api/cartera", json={
        "fecha": "2026-01-10", "instrumento": instrumento, "clase": "fondo",
        "tipo": "compra", "cantidad": cantidad, "precio": precio,
        "moneda": moneda,
    })
    assert r.json()["ok"], r.json()


def _precio(instrumento: str, precio: str) -> None:
    """Deja un precio guardado: sin precio no hay valor, y sin valor no hay peso."""
    with shell.conexion() as conn:
        mercados.guardar_precio(conn, instrumento, mercados.a_decimal(precio))


def test_la_pagina_explica_que_es_un_ticker(cliente):
    """Sin la explicación, «Asignar ticker» pide un dato que nadie sabe qué es."""
    _una_posicion_sin_ticker(cliente)

    html = cliente.get("/modulo/cartera").text

    assert "Asignar ticker" in html
    assert "El ticker es el código con el que Yahoo conoce ese instrumento" in html
    assert "IWDA.AS" in html


def test_la_composicion_ordena_las_barras_por_peso(cliente):
    """Dos posiciones de valor distinto: la de más peso arriba, con su porcentaje.

    Las barras comparten una sola escala: la mayor ocupa el ancho entero y el
    resto se mide contra ella, así que las longitudes se comparan de un vistazo.
    """
    _posicion(cliente, "Fondo Grande", "10", "100")
    _posicion(cliente, "Fondo Chico", "10", "100")
    _precio("Fondo Grande", "120")  # 10 × 120 = 1200
    _precio("Fondo Chico", "40")    # 10 × 40  =  400

    html = cliente.get("/modulo/cartera").text

    assert "Composición" in html
    grande, chico = html.index("Fondo Grande"), html.index("Fondo Chico")
    assert grande < chico, "el instrumento de más peso va primero"
    assert "75.0 %" in html[grande:chico]
    assert "25.0 %" in html
    assert "width: 100.0%" in html  # la mayor define la escala
    assert "width: 33.3%" in html   # 400 sobre 1200


def test_sin_posiciones_no_se_dibuja_la_composicion(cliente):
    """Sin posiciones no hay nada que repartir: queda el estado vacío, sin cáscara."""
    html = cliente.get("/modulo/cartera").text

    assert "Composición" not in html
    assert "Sin posiciones" in html


def test_un_instrumento_sin_precio_queda_fuera_del_reparto(cliente):
    """Sin precio no hay valor: no se inventa un peso, se dice aparte."""
    _posicion(cliente, "Fondo Grande", "10", "100")
    _posicion(cliente, "Fondo Chico", "10", "100")
    _precio("Fondo Grande", "120")

    html = cliente.get("/modulo/cartera").text

    assert "100.0 %" in html
    assert "Fondo Chico: sin precio, fuera del reparto" in html


def test_la_composicion_separa_las_dos_razones_para_quedar_fuera(cliente, monkeypatch):
    """Sin precio y sin tipo de cambio son problemas distintos, y se dicen aparte.

    El instrumento en dólares no tiene tasa: no pesa, no vale cero y no aparece
    en una fila. Sólo se nombra en el pie, con su motivo.
    """
    monkeypatch.setattr("modules.markets.precios.tipos_ecb",
                        lambda transporte=None, timeout=20.0: {})
    _posicion(cliente, "Fondo Grande", "10", "100")
    _posicion(cliente, "Fondo Chico", "10", "100")
    _posicion(cliente, "Bitcoin", "1", "100", moneda="USD")
    _precio("Fondo Grande", "120")
    _precio("Bitcoin", "100")

    html = cliente.get("/modulo/cartera").text

    assert "100.0 %" in html
    assert "Fondo Chico: sin precio, fuera del reparto" in html
    assert "Bitcoin (USD): sin tipo de cambio, fuera del reparto" in html
    assert ">0.0 %" not in html, "lo que no se puede valorar no pesa cero"

    seccion = html[html.index("Composición"):html.index("Nueva operación")]
    assert seccion.index("Bitcoin") > seccion.index("composicion-pie"), \
        "el instrumento sin tasa sólo se nombra en el pie, nunca en una fila"


def test_la_tabla_pinta_los_importes_ya_redondeados(cliente):
    """El redondeo se decide en el módulo, con exponente explícito, no en la plantilla.

    La plantilla convertía el `Decimal` a `float` para redondear, que puede mover un
    céntimo y contradice la regla del proyecto. Ahora pinta texto ya redondeado.

    El caso deja fijada además una regla que sorprende: el coste se redondea **al
    céntimo al registrar** (3 x 10,125 = 30,375 -> 30,38), así que el coste medio es
    30,38 / 3 = 10,1267 y se pinta 10,13, no 10,12. El redondeo bancario del borde
    exacto se prueba aparte, en `test_redondeo_bancario_no_sesga`.
    """
    _posicion(cliente, "Fondo X", cantidad="3", precio="10.125")
    _precio("Fondo X", "10.125")

    html = cliente.get("/modulo/cartera").text

    assert "3.0000 a 10.13 EUR" in html
    assert "30.38 EUR" in html
