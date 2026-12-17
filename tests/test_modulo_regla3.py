"""La regla 3 del contrato, aplicada donde se registra (T2, S2).

El chequeo vivía en `ModuloBase.__post_init__`, era opcional —un
`prefijo_tablas` vacío lo desactivaba— y buscaba la subcadena del prefijo en el
DDL entero, así que un `CREATE TABLE otra (...)` pasaba si la palabra aparecía
en cualquier parte del texto, aunque fuera un comentario. Ahora lo aplica
`validar()`, que es lo que `modules/registry.py` llama antes de dar de alta: se
parsean los `CREATE TABLE` y **cada** nombre tiene que empezar por el prefijo del
módulo.
"""

from __future__ import annotations

import pytest

from core.module import ModuloBase, validar
from modules import registry


def modulo(tablas: list[str], prefijo: str) -> ModuloBase:
    """Un módulo de mentira con las tablas y el prefijo que pide cada prueba."""
    return ModuloBase(
        nombre="x",
        titulo="X",
        clasificacion="public",
        tablas=tablas,
        prefijo_tablas=prefijo,
    )


# --- El prefijo se lee del nombre de la tabla, no del texto ------------------

def test_el_prefijo_en_un_comentario_no_salva_la_tabla():
    """La subcadena en un comentario no es una tabla con ese prefijo."""
    m = modulo(
        ["CREATE TABLE otra (a INTEGER);  -- antes era weather_cache"], "weather"
    )

    with pytest.raises(ValueError, match="otra"):
        validar(m)


def test_el_prefijo_dentro_de_otro_identificador_no_salva_la_tabla():
    """`mi_weather_cache` contiene el prefijo y no empieza por él."""
    m = modulo(["CREATE TABLE mi_weather_cache (a INTEGER);"], "weather")

    with pytest.raises(ValueError, match="mi_weather_cache"):
        validar(m)


@pytest.mark.parametrize(
    "ddl",
    [
        "CREATE TABLE otra (a INTEGER);",
        "CREATE TABLE IF NOT EXISTS otra (a INTEGER);",
        "CREATE TABLE IF NOT EXISTS otra (a INTEGER);\n"
        "CREATE TABLE IF NOT EXISTS weather_cache (b INTEGER);",
    ],
)
def test_una_tabla_sin_prefijo_no_se_registra(ddl):
    """Las dos formas válidas de `CREATE TABLE` se parsean, no se adivinan."""
    m = modulo([ddl], "weather")

    with pytest.raises(ValueError) as excinfo:
        validar(m)

    mensaje = str(excinfo.value)
    assert "otra" in mensaje, "el mensaje dice qué tabla incumple"
    assert "weather_" in mensaje, "el mensaje dice qué prefijo falta"
    assert "regla 3" in mensaje, "el mensaje cita la regla que se incumple"


def test_cada_tabla_declarada_se_comprueba_y_no_solo_la_primera():
    m = modulo(
        [
            "CREATE TABLE IF NOT EXISTS weather_cache (a INTEGER);",
            "CREATE TABLE IF NOT EXISTS otra (b INTEGER);",
        ],
        "weather",
    )

    with pytest.raises(ValueError, match="otra"):
        validar(m)


# --- Un módulo con tablas y sin prefijo falla cerrado -----------------------

def test_un_modulo_con_tablas_y_sin_prefijo_no_se_registra():
    """ADR 003, regla 3: el prefijo no es opcional si hay tablas."""
    m = modulo(["CREATE TABLE IF NOT EXISTS otra (a INTEGER);"], "")

    with pytest.raises(ValueError) as excinfo:
        validar(m)

    mensaje = str(excinfo.value)
    assert "otra" in mensaje, "el mensaje dice qué tabla incumple"
    assert "prefijo" in mensaje, "el mensaje dice qué falta declarar"
    assert "regla 3" in mensaje


def test_un_modulo_sin_tablas_y_sin_prefijo_se_registra():
    """Notas y Proyectos escriben en el vault: no hay prefijo que exigir."""
    validar(modulo([], ""))


def test_un_modulo_con_todas_sus_tablas_prefijadas_se_registra():
    m = modulo(
        [
            "CREATE TABLE IF NOT EXISTS weather_cache (a INTEGER);",
            "CREATE TABLE weather_otra (b INTEGER);",
        ],
        "weather",
    )

    validar(m)  # no levanta


# --- El chequeo vive en un solo sitio ---------------------------------------

def test_el_constructor_ya_no_comprueba_el_prefijo():
    """Uno solo: construye sin quejarse y es `validar()` quien falla."""
    m = modulo(["CREATE TABLE otra (a INTEGER);"], "weather")

    with pytest.raises(ValueError):
        validar(m)


def test_los_modulos_reales_declaran_prefijo_si_declaran_tablas():
    """Cada módulo del registro pasa la regla con sus tablas de verdad."""
    modulos = registry.construir(lambda: None)

    assert modulos, "el registro no devolvió ningún módulo"
    for m in modulos:
        if m.tablas:
            assert m.prefijo_tablas, f"{m.nombre} declara tablas y no declara prefijo"
