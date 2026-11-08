"""UI web del Project Designer: el brief se dibuja, no sólo se escribe.

La pantalla nunca dibujaba el diagrama: el brief guardaba el Mermaid y la página
no lo mostraba. Estos tests recorren la página como la recorre el usuario: se crea
un brief por la API y su diagrama aparece dibujado en SVG, sin JavaScript y sin
traer ninguna biblioteca de fuera.

La base y el vault son de mentira: `VICTORIA_DATA_DIR` apunta a un directorio
temporal antes de importar `app`, y el vault del módulo se sustituye por uno
temporal, así que ni `data/victoria.db` ni el vault real se tocan.
"""

import os
import re
import shutil
import tempfile
from types import SimpleNamespace

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-designer-ui-")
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


@pytest.fixture
def vault(tmp_path, monkeypatch):
    """El vault del Designer, temporal: el brief se escribe ahí y de ahí se lee."""
    raiz = tmp_path / "vault"
    raiz.mkdir()
    modulo = next(m for m in shell.modulos if m.nombre == "designer")
    monkeypatch.setattr(
        modulo, "_vaults", (SimpleNamespace(nombre="general", ruta=raiz, presente=True),)
    )
    return raiz


def _crear(cliente, nombre="Búsqueda de prácticas", piezas=None) -> dict:
    """Crea un brief por la misma API que usa el formulario de la página."""
    if piezas is None:
        piezas = [
            {"nombre": "Lista de empresas", "hace": "Alta y edición", "ia": False},
            {"nombre": "Borrador de correo", "hace": "Redacta el primer correo", "ia": True},
        ]
    r = cliente.post(
        "/api/designer",
        json={
            "nombre": nombre,
            "problema": "No hay registro de a quién se escribió.",
            "resultado": "Saber qué toca hoy.",
            "dentro": ["Las seis empresas"],
            "fuera": ["Portales de empleo"],
            "piezas": piezas,
            "primer_paso": "Crear la tabla.",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True, r.text
    return r.json()


def _svg(html: str) -> str:
    """El trozo de HTML del dibujo del diagrama."""
    encontrado = re.search(r'<svg class="dibujo-svg".*?</svg>', html, re.S)
    assert encontrado, "la página no dibuja el diagrama"
    return encontrado.group(0)


# --- La página sin proyectos -------------------------------------------------

def test_la_pagina_sin_proyectos_no_dibuja_nada(cliente, vault):
    r = cliente.get("/modulo/designer")

    assert r.status_code == 200
    assert "dibujo-svg" not in r.text
    assert "Nuevo proyecto" in r.text


# --- El brief creado se dibuja -----------------------------------------------

def test_el_brief_creado_se_dibuja_con_una_caja_por_pieza(cliente, vault):
    _crear(cliente)

    svg = _svg(cliente.get("/modulo/designer").text)

    assert svg.count('<rect class="dibujo-caja') == 2
    assert 'class="dibujo-svg"' in svg


def test_el_dibujo_se_anuncia_una_sola_vez(cliente, vault):
    _crear(cliente)

    svg = _svg(cliente.get("/modulo/designer").text)

    assert 'role="img"' in svg
    assert 'aria-label="Diagrama del proyecto: Lista de empresas, Borrador de correo (con IA)"' in svg
    assert 'aria-hidden="true"' in svg, "las formas no se leen dos veces"


def test_la_pieza_con_ia_lleva_el_trazo_discontinuo_y_la_leyenda(cliente, vault):
    _crear(cliente)

    html = cliente.get("/modulo/designer").text

    assert _svg(html).count('class="dibujo-caja ia"') == 1
    assert "Trazo discontinuo" in html


def test_el_brief_guardado_conserva_el_mermaid(cliente, vault):
    _crear(cliente)

    brief = vault / "Proyectos" / "busqueda-de-practicas" / "brief.md"
    texto = brief.read_text(encoding="utf-8")

    assert "```mermaid" in texto
    assert "flowchart LR" in texto, "el archivo sigue siendo la fuente que se edita"


# --- Los dos extremos: sin piezas y cadena larga -----------------------------

def test_un_brief_sin_piezas_declara_el_hueco_en_vez_de_dibujar(cliente, vault):
    _crear(cliente, nombre="Sin piezas", piezas=[])

    html = cliente.get("/modulo/designer").text

    assert "dibujo-svg" not in html
    assert "pendiente: el brief no tiene piezas" in html


def test_una_cadena_larga_se_dibuja_entera_y_se_desplaza(cliente, vault):
    piezas = [{"nombre": f"Pieza {i}", "hace": "", "ia": False} for i in range(8)]
    _crear(cliente, piezas=piezas)

    html = cliente.get("/modulo/designer").text
    svg = _svg(html)

    assert svg.count('<rect class="dibujo-caja') == 8
    ancho = int(re.search(r'width="(\d+)"', svg).group(1))
    assert ancho > 880, "no cabe en la columna: el contenedor la desplaza en horizontal"
    assert 'class="dibujo"' in html
