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


def test_nav_agrupa_secciones_semanticas(cliente):
    html = cliente.get("/").text
    for grupo in ("Hoy", "Finanzas", "Conocimiento", "Sistema"):
        assert f'aria-label="{grupo}"' in html


def test_agenda_muestra_libro_mensual_y_navegacion(cliente):
    html = cliente.get("/modulo/agenda").text
    assert "agenda-cabecera" in html
    assert "agenda-selector" in html
    assert "Mes anterior" in html
    assert "Mes siguiente" in html


def test_avisos_tienen_role_accesible():
    for ruta in sorted(PLANTILLAS.glob("*.html")):
        contenido = ruta.read_text(encoding="utf-8")
        for tag in re.findall(r'<p\s+class="aviso"[^>]*>', contenido):
            assert 'role="status"' in tag or 'role="alert"' in tag, (
                f"{ruta.name} tiene un .aviso sin role accesible: {tag}"
            )


def test_cielo_no_inventa_nubes_sin_prevision():
    cielo_html = (PLANTILLAS / "_cielo.html").read_text(encoding="utf-8")
    assert "if (!estado)" in cielo_html
    assert "cuerpo.dataset.cielo || 'nubes'" not in cielo_html


def test_app_css_cumple_invariantes_anti_slop_y_cielo():
    css = (RAIZ / "ui" / "static" / "app.css").read_text(encoding="utf-8")
    assert "scroll-margin-top" in css
    assert "@view-transition" in css
    assert "@media (prefers-reduced-motion: reduce)" in css
    assert "@media (hover: hover) and (pointer: fine)" in css
    assert "radial-gradient" not in css
    assert ".sr {" in css
    # El cielo real debe ser visible y no quedar aplastado a opacidad 0.06/0.08
    assert "z-index: -2;" in css
    assert "opacity: 0.06" not in css
    assert "opacity: 0.08" not in css
    # Los :hover de efecto real viven dentro de @media (hover: hover) and (pointer: fine)
    limpio = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    en_hover_media = False
    profundidad_hover = 0
    profundidad = 0
    lineas = limpio.splitlines()
    for idx, linea in enumerate(lineas):
        if "@media (hover: hover) and (pointer: fine)" in linea and not en_hover_media:
            en_hover_media = True
            profundidad_hover = profundidad
        if ":hover" in linea and not en_hover_media:
            bloque = "\n".join(lineas[idx : idx + 3])
            assert (
                "background: transparent" in bloque
                or "transform: none" in bloque
            ), f"Regla :hover fuera de @media (hover: hover): {linea.strip()}"
        profundidad += linea.count("{") - linea.count("}")
        if en_hover_media and profundidad <= profundidad_hover:
            en_hover_media = False

