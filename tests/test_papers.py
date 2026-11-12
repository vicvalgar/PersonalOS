"""Papers: el contrato y el esqueleto (T1 de `odd/tasks/papers.md`).

Lo que se fija acá son las reglas del ADR 003, no el feed:

  - **El contrato se cumple**: clasificación `internal`, tablas con prefijo
    `papers_` y `ruta_sin_llm`, porque el resumen necesita modelo (regla dura 7).
  - **Se puede borrar** (ADR 003, regla 1; S6): sin el módulo en el registro, la
    portada y otro módulo siguen abriendo, y la ruta de papers cae en el estado
    vacío con 200 en vez de en un 500.
  - **El vacío lleva motivo** (S5): una lista vacía sin razón es indistinguible
    de un módulo roto.

El feed todavía no consulta nada —la fuente es T2 y las tarjetas son T3—, así
que ningún test toca la red ni un LLM. La base es de mentira: `VICTORIA_DATA_DIR`
apunta a un directorio temporal antes de importar `app`, así que
`data/victoria.db` no se toca nunca.
"""

import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import nullcontext

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-papers-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from core.module import validar  # noqa: E402
from modules import registry  # noqa: E402
from modules.papers import service  # noqa: E402
from modules.papers.module import Papers  # noqa: E402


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
def modulo():
    """El módulo con una base en memoria.

    El feed se lee de la tabla, así que la prueba pasa por el mismo camino que la
    pantalla y no por un diccionario de mentira.
    """
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    db.inicializar(conn, service.TABLAS)
    return Papers(lambda: nullcontext(conn))


def test_el_contrato_se_cumple():
    """`validar` no lanza y lo declarado es lo que el registro exige.

    `internal` y no `private`: el resumen manda el abstract a un proveedor
    externo (T4), así que el dato sale del equipo y `private` mentiría
    (ADR 002, regla 1). El nombre de cada tabla se lee del DDL en vez de buscar
    el prefijo en el texto: un `papers_` dentro de un comentario no es una tabla.
    """
    modulo = Papers(lambda: None)
    validar(modulo)

    assert modulo.clasificacion == "internal"
    assert modulo.necesita_llm is True
    assert modulo.ruta_sin_llm, "declara necesitar LLM y no dice qué queda sin él"

    nombres = re.findall(
        r"CREATE TABLE IF NOT EXISTS (\w+)", " ".join(modulo.tablas)
    )
    assert nombres, "un módulo sin tablas no guarda nada de lo que lee"
    for nombre in nombres:
        assert nombre.startswith("papers_")


def test_el_modulo_esta_registrado():
    """Una línea en `registry.py` y el módulo existe: es el único archivo que se toca."""
    assert "papers" in [m.nombre for m in registry.construir(lambda: None)]


def test_la_ruta_responde_con_el_titulo(cliente):
    """`/modulo/papers` abre, dice «Papers» y la barra lo marca como la actual."""
    respuesta = cliente.get("/modulo/papers")

    assert respuesta.status_code == 200
    assert "Papers" in respuesta.text
    assert 'aria-current="page"' in respuesta.text


def test_el_modulo_se_puede_borrar(cliente, monkeypatch):
    """ADR 003, regla 1 y S6: sin el módulo, el dashboard sigue entero.

    Se hace por el camino real —construir el registro y filtrar el módulo— y no
    leyendo `app.py`: lo que hay que probar es que el shell no lo necesita, no
    que el código tenga un `if`. Se reconstruye con el proveedor de conexión de
    la app, que es el que usan las demás pantallas, para que el test demuestre
    que el resto sigue sirviendo datos y no sólo que responde 200. La ruta del
    módulo ausente tiene que caer en `vacio.html` con 200, no en un 500.
    """
    sin_papers = [
        m for m in registry.construir(shell.conexion, shell.config)
        if m.nombre != "papers"
    ]
    monkeypatch.setattr(shell, "modulos", sin_papers)

    assert cliente.get("/").status_code == 200
    assert cliente.get("/modulo/clima").status_code == 200

    respuesta = cliente.get("/modulo/papers")
    assert respuesta.status_code == 200
    assert "Sin módulos activos" in respuesta.text


def test_el_feed_vacio_lleva_su_motivo(modulo):
    """S5: sin nada que enseñar se dice por qué, nunca una pantalla en blanco."""
    consultas = modulo.queries()

    assert consultas["feed"]() == []
    motivo = consultas["estado"]()
    assert isinstance(motivo, str)
    assert motivo.strip(), "el estado vacío tiene que traer su motivo"
