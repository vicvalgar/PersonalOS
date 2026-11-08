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


# --- Dibujo: los datos que la pantalla necesita para dibujar ------------------

# El brief guarda el Mermaid; la pantalla dibuja la misma cadena lineal en SVG.
# El servicio devuelve datos (piezas, posiciones, flechas), nunca HTML.

def test_el_dibujo_conserva_el_orden_de_las_piezas():
    d = s.dibujo(brief_completo())

    assert [p["nombre"] for p in d["piezas"]] == ["Lista", "Correo"]
    assert d["piezas"][0]["x"] < d["piezas"][1]["x"], "se dibujan de izquierda a derecha"


def test_el_dibujo_marca_las_piezas_que_necesitan_ia():
    d = s.dibujo(brief_completo())

    assert [p["ia"] for p in d["piezas"]] == [False, True]
    assert d["hay_ia"] is True


def test_un_dibujo_sin_piezas_no_tiene_cajas_ni_flechas():
    d = s.dibujo(s.Brief(nombre="X"))

    assert d["piezas"] == []
    assert d["flechas"] == []
    assert d["hay_ia"] is False
    assert "sin piezas" in d["etiqueta"], "el hueco se declara, no se dibuja vacío"


def test_una_sola_pieza_no_lleva_flechas():
    d = s.dibujo(s.Brief(nombre="X", piezas=[s.Pieza("Lista")]))

    assert len(d["piezas"]) == 1
    assert d["flechas"] == []


def test_hay_una_flecha_por_cada_hueco_entre_piezas():
    b = s.Brief(nombre="X", piezas=[s.Pieza("A"), s.Pieza("B"), s.Pieza("C")])
    d = s.dibujo(b)

    assert len(d["flechas"]) == 2
    for izquierda, derecha, flecha in zip(d["piezas"], d["piezas"][1:], d["flechas"]):
        assert izquierda["x"] + izquierda["ancho"] <= flecha["x1"] < flecha["x2"] <= derecha["x"]


def test_la_etiqueta_nombra_las_piezas_en_orden():
    d = s.dibujo(brief_completo())

    assert d["etiqueta"] == "Diagrama del proyecto: Lista, Correo (con IA)"


def test_el_dibujo_no_se_sale_de_su_ancho():
    b = s.Brief(nombre="X", piezas=[s.Pieza(f"Pieza {i}") for i in range(6)])
    d = s.dibujo(b)
    ultima = d["piezas"][-1]

    assert d["piezas"][0]["x"] > 0
    assert ultima["x"] + ultima["ancho"] < d["ancho"]


def test_un_nombre_largo_se_parte_en_dos_lineas_y_no_ensancha_la_caja():
    largo = "Redacción del primer correo a partir de la empresa y el CV"
    d = s.dibujo(s.Brief(nombre="X", piezas=[s.Pieza(largo), s.Pieza("Lista")]))
    primera = d["piezas"][0]

    assert len(primera["lineas"]) == 2
    assert primera["lineas"][-1]["texto"].endswith("…")
    assert primera["ancho"] <= 200
    assert primera["ancho"] == d["piezas"][1]["ancho"], "la cadena son cajas iguales"


def test_una_palabra_mas_larga_que_la_caja_no_deja_lineas_vacias():
    d = s.dibujo(s.Brief(nombre="X", piezas=[s.Pieza("L" * 48)]))
    lineas = d["piezas"][0]["lineas"]

    assert len(lineas) == 2
    assert all(linea["texto"] for linea in lineas)


def test_las_piezas_se_recuperan_del_brief_escrito():
    b = brief_completo()

    assert s.piezas_de(s.a_markdown(b)) == b.piezas


def test_un_brief_sin_piezas_no_devuelve_piezas():
    assert s.piezas_de(s.a_markdown(s.Brief(nombre="Vacío"))) == []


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


def test_listar_trae_el_dibujo_de_cada_proyecto(tmp_path):
    s.crear(tmp_path, brief_completo())

    d = s.listar(tmp_path)[0]["dibujo"]

    assert [p["nombre"] for p in d["piezas"]] == ["Lista", "Correo"]
    assert d["hay_ia"] is True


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
