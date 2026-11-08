"""Tests de la cola y el estado del Reader (S4).

El estado vive en SQLite, así que lo que se prueba son las reglas que lo
mantienen coherente: la velocidad es texto y no se recorta en silencio,
`avanzar` no se sale del documento, un documento con error no se guarda y leer
el estado de un documento nuevo no escribe nada.

Todo pasa por las funciones públicas del servicio y por los `queries`/`commands`
del módulo; el único vistazo a la tabla es para comprobar que **no** se escribió.
"""

from __future__ import annotations

import sqlite3
from contextlib import nullcontext
from decimal import Decimal

import pytest

from core import db
from core.module import validar
from modules.reader import service as s
from modules.reader.module import Lector


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, s.TABLAS)
    return c


def extraccion(parrafos=None, **kw) -> dict:
    """Lo que devuelven `extraer_url`, `extraer_pdf` y `extraer_nota`."""
    datos = {
        "titulo": "El faro de Trafalgar",
        "parrafos": (
            ["Primero.", "Segundo.", "Tercero."] if parrafos is None else parrafos
        ),
        "fuente": "artículo · diario.es",
        "error": "",
    }
    datos.update(kw)
    return datos


def filas_estado(conn) -> int:
    """Cuántas filas de estado hay. Sólo para comprobar que no se escribió."""
    return conn.execute("SELECT COUNT(*) FROM reader_estado").fetchone()[0]


# --- Guardar -----------------------------------------------------------------

def test_guardar_devuelve_un_id_y_guarda_los_parrafos_en_orden(conn):
    documento_id = s.guardar(conn, extraccion())

    assert isinstance(documento_id, int) and documento_id > 0
    d = s.documento(conn, documento_id)
    assert d["id"] == documento_id
    assert d["titulo"] == "El faro de Trafalgar"
    assert d["fuente"] == "artículo · diario.es"
    assert d["parrafos"] == ["Primero.", "Segundo.", "Tercero."]


def test_el_orden_es_el_de_la_extraccion_y_no_el_alfabetico(conn):
    parrafos = ["Zorro.", "Ábaco.", "Mesa."]
    documento_id = s.guardar(conn, extraccion(parrafos))
    assert s.documento(conn, documento_id)["parrafos"] == parrafos


def test_dos_documentos_no_comparten_parrafos(conn):
    uno = s.guardar(conn, extraccion(["Uno.", "Dos."]))
    otro = s.guardar(conn, extraccion(["Tres."]))
    assert s.documento(conn, uno)["parrafos"] == ["Uno.", "Dos."]
    assert s.documento(conn, otro)["parrafos"] == ["Tres."]


def test_guardar_acepta_el_origen_opcional(conn):
    documento_id = s.guardar(
        conn, extraccion(origen="https://diario.es/faro")
    )
    assert s.documento(conn, documento_id)["origen"] == "https://diario.es/faro"


@pytest.mark.parametrize(
    "datos,motivo",
    [
        (extraccion(error="La página no tiene un artículo legible"), "con error"),
        (extraccion(parrafos=[]), "sin párrafos"),
        (extraccion(parrafos=["   ", ""]), "sin párrafos"),
    ],
)
def test_guardar_se_niega_y_no_guarda_nada(conn, datos, motivo):
    with pytest.raises(ValueError, match=motivo):
        s.guardar(conn, datos)
    assert s.documentos(conn) == [], "un documento que no se puede leer no se guarda"


def test_un_documento_que_no_existe_se_dice(conn):
    with pytest.raises(ValueError, match="no existe"):
        s.documento(conn, 999)
    with pytest.raises(ValueError, match="no existe"):
        s.estado(conn, 999)
    with pytest.raises(ValueError, match="no existe"):
        s.avanzar(conn, 999)


# --- Estado ------------------------------------------------------------------

def test_estado_de_un_documento_nuevo_no_escribe_nada(conn):
    documento_id = s.guardar(conn, extraccion())

    e = s.estado(conn, documento_id)

    assert e == {"parrafo": 0, "velocidad": "1.00", "total": 3}
    assert filas_estado(conn) == 0, "mirar el estado no lo guarda"


def test_avanzar_avanza_y_se_queda_en_el_ultimo(conn):
    documento_id = s.guardar(conn, extraccion())

    assert s.avanzar(conn, documento_id)["parrafo"] == 1
    assert s.avanzar(conn, documento_id)["parrafo"] == 2
    assert s.avanzar(conn, documento_id)["parrafo"] == 2, "no se pasa del último"
    assert s.avanzar(conn, documento_id, 99)["parrafo"] == 2


def test_avanzar_hacia_atras_se_queda_en_el_primero(conn):
    documento_id = s.guardar(conn, extraccion())
    s.avanzar(conn, documento_id, 2)

    assert s.avanzar(conn, documento_id, -1)["parrafo"] == 1
    assert s.avanzar(conn, documento_id, -5)["parrafo"] == 0
    assert s.avanzar(conn, documento_id, -1)["parrafo"] == 0, "no baja de cero"


@pytest.mark.parametrize("valor", ["0.90", "1.00", "1.20", "1.1"])
def test_velocidad_acepta_el_rango_y_guarda_dos_decimales(conn, valor):
    documento_id = s.guardar(conn, extraccion())

    e = s.velocidad(conn, documento_id, valor)

    assert e["velocidad"] == f"{Decimal(valor):.2f}"
    assert e["parrafo"] == 0


@pytest.mark.parametrize("valor", ["2.00", "0.89", "rápido", "", "1.005", 1.0, None])
def test_velocidad_rechaza_lo_que_no_vale_y_no_guarda_nada(conn, valor):
    documento_id = s.guardar(conn, extraccion())

    with pytest.raises(ValueError, match="velocidad"):
        s.velocidad(conn, documento_id, valor)

    assert s.estado(conn, documento_id)["velocidad"] == "1.00"
    assert filas_estado(conn) == 0


def test_el_estado_sobrevive_a_la_llamada_siguiente(conn):
    documento_id = s.guardar(conn, extraccion())
    s.avanzar(conn, documento_id, 2)
    s.velocidad(conn, documento_id, "1.15")

    primero = s.estado(conn, documento_id)
    segundo = s.estado(conn, documento_id)

    assert primero == segundo == {"parrafo": 2, "velocidad": "1.15", "total": 3}


def test_cambiar_la_velocidad_no_mueve_el_parrafo(conn):
    documento_id = s.guardar(conn, extraccion())
    s.avanzar(conn, documento_id, 1)

    assert s.velocidad(conn, documento_id, "0.90")["parrafo"] == 1


# --- Lista -------------------------------------------------------------------

def test_documentos_devuelve_el_mas_nuevo_primero(conn):
    viejo = s.guardar(conn, extraccion(titulo="Viejo"))
    nuevo = s.guardar(conn, extraccion(titulo="Nuevo"))

    lista = s.documentos(conn)

    assert [d["id"] for d in lista] == [nuevo, viejo]
    assert [d["titulo"] for d in lista] == ["Nuevo", "Viejo"]
    assert set(lista[0]) == {
        "id", "titulo", "fuente", "origen", "creado", "total",
    }
    assert lista[0]["total"] == 3


def test_sin_documentos_la_lista_esta_vacia(conn):
    assert s.documentos(conn) == []


# --- Contrato de módulo ------------------------------------------------------

def test_el_modulo_cumple_el_contrato(conn):
    m = Lector(lambda: nullcontext(conn))

    validar(m)

    assert m.nombre == "lector"
    assert m.titulo == "Lector"
    assert m.clasificacion == "private", "lo que leés es tuyo"
    assert m.necesita_llm is False
    assert m.prefijo_tablas == "reader"
    assert all("reader_" in ddl for ddl in m.tablas)
    assert set(m.queries()) == {"documento", "estado", "documentos"}
    assert set(m.commands()) == {"guardar", "avanzar", "velocidad"}


def test_los_commands_y_las_queries_hablan_entre_si(conn):
    m = Lector(lambda: nullcontext(conn))

    guardado = m.commands()["guardar"](extraccion())
    assert guardado["ok"] is True
    documento_id = guardado["id"]

    assert m.commands()["avanzar"](documento_id)["parrafo"] == 1
    assert m.commands()["velocidad"](documento_id, "1.10")["velocidad"] == "1.10"
    assert m.queries()["estado"](documento_id) == {
        "parrafo": 1, "velocidad": "1.10", "total": 3,
    }
    assert m.queries()["documento"](documento_id)["parrafos"] == [
        "Primero.", "Segundo.", "Tercero.",
    ]
    assert [d["id"] for d in m.queries()["documentos"]()] == [documento_id]


def test_un_command_que_falla_devuelve_el_error_y_no_levanta(conn):
    m = Lector(lambda: nullcontext(conn))

    fallido = m.commands()["guardar"](extraccion(error="La página llegó vacía"))
    assert fallido["ok"] is False
    assert "La página llegó vacía" in fallido["error"]

    assert m.commands()["velocidad"](1, "2.00")["ok"] is False
    assert m.commands()["avanzar"](999)["ok"] is False
