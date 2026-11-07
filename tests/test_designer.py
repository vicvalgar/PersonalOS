"""Tests del Project Designer.

Lo que se prueba: que el slug sea seguro, que el diagrama se derive de las
piezas sin inventar topología, que los huecos se **declaren** en vez de
rellenarse, y que nunca se pise un brief existente.
"""

from __future__ import annotations

from datetime import date

import pytest

from core.module import validar
from modules.designer import service as s
from modules.designer.module import Designer


def brief_completo() -> s.Brief:
    return s.Brief(
        nombre="Búsqueda de prácticas",
        problema="No hay registro de a quién se escribió.",
        resultado="Saber qué toca hoy.",
        dentro=["Empresas", "Estado"],
        fuera=["Portales de empleo"],
        piezas=[s.Pieza("Lista", "Alta"), s.Pieza("Correo", "Redacta", ia=True)],
        primer_paso="Crear la tabla.",
    )


# --- Slug --------------------------------------------------------------------

@pytest.mark.parametrize("nombre,esperado", [
    ("Búsqueda de prácticas", "busqueda-de-practicas"),
    ("TFM: series temporales", "tfm-series-temporales"),
    ("  espacios  ", "espacios"),
    ("", "proyecto"),
])
def test_slug(nombre, esperado):
    assert s.slug(nombre) == esperado


# --- Diagrama ----------------------------------------------------------------

def test_el_diagrama_sale_de_las_piezas():
    d = s.diagrama(brief_completo())
    assert d.startswith("flowchart LR")
    assert "A[Lista]" in d
    assert "B[Correo]" in d
    assert "A --> B" in d


def test_las_piezas_con_ia_se_marcan():
    d = s.diagrama(brief_completo())
    assert "classDef ia" in d
    assert "class B ia" in d


def test_sin_piezas_el_diagrama_lo_declara():
    d = s.diagrama(s.Brief(nombre="X"))
    assert "pendiente" in d


def test_el_diagrama_escapa_corchetes():
    b = s.Brief(nombre="X", piezas=[s.Pieza("Lista [v2]")])
    assert "[" not in s.diagrama(b).split("A[")[1].split("]")[0]


# --- Huecos: se declaran, no se rellenan -------------------------------------

def test_un_brief_vacio_declara_todos_los_huecos():
    b = s.Brief(nombre="Vacío")
    faltan = b.faltantes()
    assert "problema" in faltan
    assert "piezas" in faltan
    assert len(faltan) == 6


def test_el_markdown_marca_los_huecos_como_pendiente():
    md = s.a_markdown(s.Brief(nombre="Vacío"), cuando=date(2026, 11, 7))
    assert "pendiente" in md
    assert "## 8. Huecos" in md
    assert "problema: la idea no lo dice" in md


def test_el_markdown_de_un_brief_completo_no_tiene_pendientes():
    md = s.a_markdown(brief_completo(), cuando=date(2026, 11, 7))
    assert "pendiente" not in md.lower()


def test_el_markdown_lleva_frontmatter():
    md = s.a_markdown(brief_completo(), cuando=date(2026, 11, 7))
    assert md.startswith("---\n")
    assert "tipo: proyecto" in md
    assert "fecha: 2026-11-07" in md


def test_el_markdown_tiene_las_ocho_secciones():
    md = s.a_markdown(brief_completo())
    for n in range(1, 9):
        assert f"## {n}." in md


# --- Escritura ---------------------------------------------------------------

def test_crea_el_brief_en_su_carpeta(tmp_path):
    r = s.crear(tmp_path, brief_completo(), cuando=date(2026, 11, 7))
    assert r.ok and not r.existia
    assert r.ruta == tmp_path / "Proyectos" / "busqueda-de-practicas" / "brief.md"
    assert r.ruta.is_file()


def test_no_pisa_un_brief_existente(tmp_path):
    s.crear(tmp_path, brief_completo())
    ruta = tmp_path / "Proyectos" / "busqueda-de-practicas" / "brief.md"
    original = ruta.read_text(encoding="utf-8")

    otro = brief_completo()
    otro.problema = "OTRA COSA"
    r = s.crear(tmp_path, otro)

    assert r.existia
    assert ruta.read_text(encoding="utf-8") == original


def test_sin_nombre_falla(tmp_path):
    r = s.crear(tmp_path, s.Brief(nombre="  "))
    assert not r.ok
    assert "nombre" in r.error


def test_sin_vault_falla(tmp_path):
    r = s.crear(tmp_path / "no-existe", brief_completo())
    assert not r.ok
    assert "vault no está" in r.error


def test_listar_devuelve_los_creados(tmp_path):
    s.crear(tmp_path, brief_completo())
    lista = s.listar(tmp_path)
    assert len(lista) == 1
    assert lista[0]["titulo"] == "Búsqueda de prácticas"


def test_listar_sin_carpeta_devuelve_vacio(tmp_path):
    assert s.listar(tmp_path) == []


# --- Contrato de módulo ------------------------------------------------------

def test_el_modulo_cumple_el_contrato(tmp_path):
    class V:
        nombre = "general"
        ruta = tmp_path
        presente = True

    m = Designer((V(),))
    validar(m)
    assert m.clasificacion == "internal"
    assert m.necesita_llm is False
    assert "crear" in m.commands()
    assert "listar" in m.queries()
