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


def test_la_pagina_explica_que_es_un_ticker(cliente):
    """Sin la explicación, «Asignar ticker» pide un dato que nadie sabe qué es."""
    _una_posicion_sin_ticker(cliente)

    html = cliente.get("/modulo/cartera").text

    assert "Asignar ticker" in html
    assert "El ticker es el código con el que Yahoo conoce ese instrumento" in html
    assert "IWDA.AS" in html
