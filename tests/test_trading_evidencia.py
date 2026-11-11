"""Qué evidencia pide cada clase, y qué dice la sección que no se pidió.

Lo que se fija acá son las reglas de T3:

  - **Un fondo no pide cuentas de la SEC ni StockTwits.** No las tiene, y pedirlas
    gasta una petición para traer un error que ya se sabía.
  - **Un índice, una materia prima y una cripto piden noticias y técnicos**, no
    fundamentales ni sentimiento.
  - **Una acción pide las cuatro.**
  - **Sin clase se piden las cuatro**, que es el camino de siempre: el parámetro
    es una opción, no un cambio de comportamiento para quien no lo usa.
  - **Una clase desconocida no recorta nada.** Decidir sin saber es peor que
    pedir de más y mostrar el error de la fuente.
  - **La sección que no se pidió dice por qué.** Una sección en blanco no
    distingue «no aplica» de «falló», y son dos cosas distintas.
  - **El debate no corre si falló todo lo que se pidió.** Con una sola etapa
    esperada, un fallo la deja sola: debatir sobre un informe vacío produce un
    rating sin nada detrás.

Todo pasa por la interfaz pública (`service.evidencia_para` y
`service.analizar`). Las tres fuentes de red son dobles que registran su llamada
y fallan: ningún test toca la red ni llama a un LLM. El técnico falla solo porque
el ticker no está mapeado, así que no hace falta sembrar nada.
"""

from __future__ import annotations

import sqlite3

import pytest

from core import db
from modules.markets.service import TABLAS as TABLAS_MARKETS
from modules.trading import fundamentales, noticias, sentimiento
from modules.trading import service as s


@pytest.fixture()
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, s.TABLAS + TABLAS_MARKETS)
    return c


@pytest.fixture()
def fuentes(monkeypatch):
    """Las tres fuentes de red, dobladas: registran la llamada y fallan."""
    llamadas: list[str] = []

    def doble(nombre: str, resultado: dict):
        def _doble(*args, **kwargs):
            llamadas.append(nombre)
            return dict(resultado)
        return _doble

    monkeypatch.setattr(
        fundamentales, "resumen", doble("fundamentales", {"error": "sin cuentas"})
    )
    monkeypatch.setattr(
        noticias, "titulares", doble("noticias", {"error": "sin noticias"})
    )
    monkeypatch.setattr(
        sentimiento, "sentimiento", doble("sentimiento", {"error": "sin mensajes"})
    )
    return llamadas


# --- La política: función pura ----------------------------------------------


def test_sin_clase_se_piden_las_cuatro_etapas():
    assert s.evidencia_para(None) == ("tecnico", "fundamentales", "noticias",
                                      "sentimiento")


def test_una_accion_pide_las_cuatro_etapas():
    assert s.evidencia_para("accion") == s.evidencia_para(None)


def test_un_indice_no_pide_fundamentales_ni_sentimiento():
    assert s.evidencia_para("indice") == ("tecnico", "noticias")


def test_un_fondo_solo_pide_tecnico():
    assert s.evidencia_para("fondo") == ("tecnico",)


def test_una_materia_prima_no_pide_fundamentales_ni_sentimiento():
    assert s.evidencia_para("materia") == ("tecnico", "noticias")


def test_una_cripto_no_pide_fundamentales_ni_sentimiento():
    assert s.evidencia_para("cripto") == ("tecnico", "noticias")


def test_una_clase_desconocida_no_recorta_evidencia():
    # Decidir sin saber es peor que pedir de más: el informe muestra el error.
    assert s.evidencia_para("derivado") == s.evidencia_para(None)


# --- Lo que corre de verdad: qué etapas se llaman ---------------------------


def test_un_fondo_no_pide_sec_ni_stocktwits(conn, fuentes):
    s.analizar("IE00BYX5MX67", conn=conn, clase="fondo")

    assert fuentes == []


def test_un_indice_pide_noticias_y_no_fundamentales(conn, fuentes):
    s.analizar("^GSPC", conn=conn, clase="indice")

    assert fuentes == ["noticias"]


def test_una_accion_pide_las_tres_fuentes_de_red(conn, fuentes):
    s.analizar("NVDA", conn=conn, clase="accion")

    assert fuentes == ["fundamentales", "noticias", "sentimiento"]


def test_sin_clase_pide_las_tres_fuentes_de_red(conn, fuentes):
    # El camino de siempre: quien no pasa la clase no nota que existe.
    s.analizar("NVDA", conn=conn)

    assert fuentes == ["fundamentales", "noticias", "sentimiento"]


def test_la_seccion_que_no_se_pidio_dice_por_que(conn, fuentes):
    informe = s.analizar("IE00BYX5MX67", conn=conn, clase="fondo")

    secciones = informe["secciones"]
    assert "No se pidió" in secciones["fundamentales"]
    assert "SEC" in secciones["fundamentales"]
    assert "No se pidió" in secciones["sentimiento"]
    # La que sí se pidió no lleva el cartel: su texto es el del técnico.
    assert "No se pidió" not in secciones["tecnico"]


def test_un_fondo_cuyo_tecnico_falla_no_debate(conn, fuentes):
    # Una sola etapa esperada y falla: no hay nada que debatir.
    informe = s.analizar("IE00BYX5MX67", conn=conn, clase="fondo")

    assert "no se pidió el debate" in informe["error"]
    assert informe["rating"] == ""


def test_una_accion_cuyas_cuatro_etapas_fallan_tampoco_debate(conn, fuentes):
    informe = s.analizar("NVDA", conn=conn, clase="accion")

    assert "no se pidió el debate" in informe["error"]
