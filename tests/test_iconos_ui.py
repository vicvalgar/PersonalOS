"""Los iconos del menú: un SVG en línea por entrada, sin fuente ni JS.

Cada módulo se reconoce en el menú y en la portada por su icono, y el icono toma
el color del módulo desde `--tono`, el mismo token que tiñe el fondo de la
página. Portada y Opciones no son módulos y no tienen tono: llevan icono igual y
heredan el color de la letra del menú. El dibujo es decorativo —la palabra ya
nombra la entrada— así que va oculto a los lectores de pantalla: si se anunciara,
el menú diría «cartera cartera».

Los nombres se comprueban pintando la macro de verdad y buscando el `<svg` en lo
que devuelve, no leyendo el archivo: así el test sigue valiendo si los trazos
cambian de forma.

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca.
"""

import os
import re
import shutil
import tempfile
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-iconos-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
CSS = (RAIZ / "ui" / "static" / "tokens.css").read_text(encoding="utf-8")

# Los nueve módulos del registro. Se escriben aquí y no se leen del registro
# porque éste también prueba lo contrario: que ningún módulo se quede sin icono.
NOMBRES = (
    "cartera", "trading", "clima", "finance", "lector", "captura", "designer",
    "papers", "tutor",
)

# Las dos pantallas del shell que no son módulos y también viven en el menú. No
# tienen `--tono`, así que su icono se pinta con el color de la letra del menú.
PANTALLAS = ("portada", "opciones")
TODOS = NOMBRES + PANTALLAS


def _icono():
    """La macro `icono()` del archivo de iconos, lista para llamarla."""
    entorno = Environment(loader=FileSystemLoader(str(RAIZ / "ui" / "templates")))
    return entorno.get_template("_iconos.html").module.icono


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


def test_cada_modulo_del_registro_tiene_icono():
    """Ningún módulo del registro se queda sin dibujo en el menú.

    Se compara contra los nombres que la macro pinta de verdad, así que añadir un
    módulo sin icono rompe este test y no un `<svg>` vacío en la barra.
    """
    icono = _icono()
    dibujados = {nombre for nombre in NOMBRES if "<svg" in icono(nombre)}
    assert {m.nombre for m in registry.construir(lambda: None)} <= dibujados


def test_la_macro_dibuja_los_once_y_nada_si_el_nombre_no_existe():
    """Un `<svg>` por cada uno de los once nombres; un nombre inventado no pinta
    nada y tampoco revienta: la plantilla no puede caerse por un icono."""
    icono = _icono()
    for nombre in TODOS:
        assert "<svg" in icono(nombre), f"«{nombre}» no dibuja nada"
    assert icono("no-existe").strip() == ""


def test_cada_icono_es_decorativo():
    """El icono no se anuncia: la palabra de al lado ya nombra el módulo.

    `aria-hidden` lo saca del árbol de accesibilidad y `focusable="false"` evita
    que el SVG se lleve el tabulador en los navegadores viejos. `role="img"` sería
    lo contrario: convertir la decoración en una imagen con nombre.
    """
    icono = _icono()
    for nombre in TODOS:
        svg = icono(nombre)
        assert 'aria-hidden="true"' in svg, nombre
        assert 'focusable="false"' in svg, nombre
        assert 'role="img"' not in svg, nombre


def test_el_menu_pinta_un_icono_por_entrada(cliente):
    """Un icono por entrada dentro de la barra lateral: los módulos y las dos
    pantallas del shell.

    Se cuenta sólo en `.nav-escritorio`: la macro `navegacion()` se pinta dos
    veces —escritorio y móvil— desde el mismo sitio, así que el documento entero
    lleva el doble de iconos y contar ahí no diría nada del menú.
    """
    html = cliente.get("/modulo/cartera").text
    barra = re.search(r'<nav class="nav-escritorio".*?</nav>', html, re.S)
    assert barra, "la barra de escritorio no está en la página"
    assert barra.group(0).count('class="icono"') == len(shell.modulos) + len(PANTALLAS)


def test_la_portada_y_opciones_llevan_icono_y_el_color_del_menu(cliente):
    """Portada y Opciones son pantallas del shell, no módulos.

    Llevan icono como los módulos —el usuario las echaba de menos—, pero no
    llevan `data-tono`: no están en el mapa de colores, así que su dibujo toma
    el color de la letra del enlace, que es el del menú. El único color que se
    declara para un icono es el del módulo, y por eso estas dos no lo reciben.
    """
    html = cliente.get("/opciones").text
    barra = re.search(r'<nav class="nav-escritorio".*?</nav>', html, re.S)
    assert barra, "la barra de escritorio no está en la página"

    for href, palabra in (("/", "Portada"), ("/opciones", "Opciones")):
        enlace = re.search(rf'<a href="{href}"[^>]*>(.*?)</a>', barra.group(0), re.S)
        assert enlace, f"la barra no tiene el enlace a {palabra}"
        assert 'class="icono"' in enlace.group(1), f"«{palabra}» se quedó sin icono"
        assert "data-tono" not in enlace.group(0), (
            f"«{palabra}» no es un módulo: no lleva tono, hereda el del menú"
        )

    regla = re.search(r"\.icono \{(.*?)\}", CSS, re.S)
    assert regla, "tokens.css no tiene la regla del icono"
    assert "color" not in regla.group(1), (
        "el icono no declara color propio: hereda `currentColor` de su enlace"
    )
    assert "nav a[data-tono] .icono { color: var(--tono); }" in CSS


def test_el_punto_del_menu_ya_no_esta():
    """El punto de color lo sustituye el icono: si la regla siguiera, el menú
    pintaría las dos señales a la vez."""
    assert "nav a[data-tono]::before" not in CSS
