"""Smoke tests consolidados de rutas SSR, invariantes sin JS y modo demo."""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-ui-smoke-")
os.environ.setdefault("VICTORIA_DATA_DIR", _DIR_TEMPORAL)

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
PLANTILLAS = RAIZ / "ui" / "templates"


@pytest.fixture(scope="module", autouse=True)
def limpiar_temporal():
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


@pytest.fixture()
def cliente(tmp_path, monkeypatch):
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()
    with TestClient(shell.app) as c:
        yield c


@pytest.mark.parametrize(
    "ruta",
    [
        "/",
        "/modulo/clima",
        "/modulo/cartera",
        "/modulo/finance",
        "/modulo/finance/personal",
        "/modulo/lector",
        "/modulo/captura",
        "/modulo/agenda",
        "/modulo/trading",
        "/modulo/trading/consejo",
        "/bandeja",
        "/consumo",
        "/opciones",
        "/estado",
        "/api/patrimonio",
    ],
)
def test_rutas_principales_responden_200(cliente, ruta):
    resp = cliente.get(ruta)
    assert resp.status_code == 200


@pytest.mark.parametrize(
    "plantilla",
    ["lector.html", "notas.html", "trading.html", "opciones.html"],
)
def test_plantillas_sin_javascript(plantilla):
    html = (PLANTILLAS / plantilla).read_text(encoding="utf-8").lower()
    assert "<script" not in html
    assert "onclick=" not in html
    assert "javascript:" not in html


def test_mapa_cuadro_en_trading_html_esta_vacio():
    html = (PLANTILLAS / "trading.html").read_text(encoding="utf-8")
    cuadros = re.findall(r'<li class="mapa-cuadro[^"]*"[^>]*>(.*?)</li>', html, re.S)
    assert cuadros, "trading.html debe contener la plantilla del cuadro del mapa"
    for interior in cuadros:
        assert interior.strip() == ""


def test_barra_lateral_muestra_finanzas_y_no_avaricia(cliente):
    html = cliente.get("/").text
    assert "Finanzas" in html
    assert "AvaricIA" not in html


def test_modo_demo_oculta_avisos_de_arranque(cliente, monkeypatch):
    monkeypatch.setenv("VICTORIA_ENV", "demo")
    html = cliente.get("/").text
    assert "no está en este equipo" not in html
    assert "No hay .env" not in html
