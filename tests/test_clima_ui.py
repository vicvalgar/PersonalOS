"""UI web de Clima: la pantalla de tarjetas por día.

Dirección 03, «Tarjetas por día» (`design/clima/03-tarjetas-por-dia.html`): hoy
en una tarjeta ancha con su escena y los seis días siguientes en tarjetas, cada
una con la suya.

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca. La previsión se
siembra en la caché del módulo, que es el camino real de lectura, así que ningún
test toca la red.
"""

import os
import re
import shutil
import tempfile

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-clima-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402
from modules.weather import service as clima  # noqa: E402

# Previsión de mentira con fechas fijas: viernes 6 de noviembre y los seis días
# siguientes. Los códigos WMO cubren las escenas que la pantalla sabe dibujar.
PAYLOAD = {
    "daily": {
        "time": [f"2026-11-{dia:02d}" for dia in range(6, 13)],
        "weather_code": [0, 3, 51, 63, 95, 45, 2],
        "temperature_2m_max": [24.4, 25.1, 19.8, 18.2, 17.0, 20.5, 23.3],
        "temperature_2m_min": [12.1, 13.0, 11.4, 10.9, 9.8, 11.2, 12.6],
        "precipitation_sum": [0.0, 0.0, 4.2, 11.6, 22.0, 0.0, 0.0],
        "wind_speed_10m_max": [12.0, 15.5, 28.3, 31.0, 40.2, 8.0, 10.4],
    }
}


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


def _sembrar() -> None:
    """Deja la previsión en la caché del módulo: el camino real, sin red."""
    with shell.conexion() as conn:
        clima.guardar_cache(conn, clima.celda(), PAYLOAD)


def _pagina(cliente) -> str:
    r = cliente.get("/modulo/clima")
    assert r.status_code == 200, r.text
    return r.text


def _hoy(html: str) -> str:
    """El trozo de HTML de la tarjeta ancha de hoy."""
    encontrado = re.search(
        r'<div class="[^"]*hoy[^"]*">.*?(?=<div class="[^"]*rejilla-dias[^"]*">)', html, re.S
    )
    assert encontrado, "la página no tiene la tarjeta de hoy"
    return encontrado.group(0)


def _rejilla(html: str) -> str:
    """El trozo de HTML de la rejilla de los días siguientes, sin la nota al pie."""
    encontrado = re.search(r'<div class="[^"]*rejilla-dias[^"]*">(.*?)(?=<p class="meta">)', html, re.S)
    assert encontrado, "la página no tiene la rejilla de los días siguientes"
    return encontrado.group(1)


def _tarjetas(rejilla: str) -> list[str]:
    """Cada día es un `<details>`: la cara se abre en su sitio, sin salir de la página."""
    return re.findall(r'<details class="[^"]*tarjeta-dia[^"]*">.*?</details>', rejilla, re.S)


def _detalle(tarjeta: str) -> str:
    """Lo que se abre bajo la cara: de `</summary>` al cierre del `<details>`."""
    encontrado = re.search(r"</summary>(.*)</details>", tarjeta, re.S)
    assert encontrado, "la tarjeta no tiene detalle"
    return encontrado.group(1)


def _grados(hoy: str) -> str:
    """El bloque de la temperatura grande de hoy."""
    encontrado = re.search(r'<p class="hoy-grados">(.*?)</p>', hoy, re.S)
    assert encontrado, "la tarjeta de hoy no enseña la máxima"
    return encontrado.group(1)


def _escenas(trozo: str) -> list[str]:
    """Las escenas del tiempo de un trozo de HTML. La flecha de abrir no cuenta:
    se reconoce por su caja de 12×12, no por la de las escenas."""
    return re.findall(r'<svg viewBox="0 0 96 72".*?</svg>', trozo, re.S)


def _escena(trozo: str) -> str:
    """La primera escena del tiempo de un trozo de HTML."""
    escenas = _escenas(trozo)
    assert escenas, "el trozo no tiene escena"
    return escenas[0]


# --- Hoy: la tarjeta ancha ---------------------------------------------------


def test_el_hoy_es_una_tarjeta_ancha_con_su_maxima_su_condicion_y_su_meta(cliente):
    _sembrar()

    hoy = _hoy(_pagina(cliente))

    assert "Hoy · viernes 6 de noviembre" in hoy, "la etiqueta dice qué día es hoy"
    assert _grados(hoy).startswith("24"), "la máxima del día va grande"
    assert "°" in _grados(hoy)
    assert "Despejado" in hoy
    assert "mín 12°" in hoy
    assert "viento 12 km/h" in hoy
    assert "25°" not in hoy, "la tarjeta de hoy no enseña los días siguientes"


def test_la_escena_del_hoy_se_anuncia_porque_es_la_unica_con_texto_propio(cliente):
    _sembrar()

    hoy = _hoy(_pagina(cliente))
    svg = re.search(r"<svg[^>]*>", hoy)

    assert svg, "la tarjeta de hoy no tiene escena"
    assert 'role="img"' in svg.group(0)
    assert 'aria-label="Despejado"' in svg.group(0)


# --- Los seis días siguientes ------------------------------------------------


def test_los_seis_dias_siguientes_van_cada_uno_en_su_tarjeta_con_su_escena(cliente):
    _sembrar()

    rejilla = _rejilla(_pagina(cliente))
    tarjetas = _tarjetas(rejilla)

    assert len(tarjetas) == 6, "hoy no se repite en la rejilla"
    assert len(_escenas(rejilla)) == 12, "cada día tiene su escena en la cara y en el detalle"
    assert len(_escenas(tarjetas[0])) == 2, "la cara y el detalle llevan la misma escena"
    assert "Sábado" in tarjetas[0] and "7 nov" in tarjetas[0]
    assert "Nublado" in tarjetas[0]
    assert "25°" in tarjetas[0] and "13°" in tarjetas[0]
    assert "Jueves" in tarjetas[5] and "12 nov" in tarjetas[5]
    assert "Parcialmente nublado" in tarjetas[5]


def test_las_escenas_de_las_tarjetas_son_decorativas(cliente):
    _sembrar()

    rejilla = _rejilla(_pagina(cliente))

    escenas = _escenas(rejilla)
    assert len(escenas) == 12
    assert all('aria-hidden="true"' in escena for escena in escenas)
    assert 'role="img"' not in rejilla, "el nombre del día y la condición ya lo dicen"


def test_solo_el_sol_y_la_lluvia_llevan_color_y_la_nube_sigue_en_tinta(cliente):
    _sembrar()

    html = _pagina(cliente)
    sol = _escena(_hoy(html))
    lluvia = _escena(_tarjetas(_rejilla(html))[1])

    assert 'stroke="var(--cielo-sol)"' in sol, "el sol se pinta con el amarillo del cielo"
    assert "--accent" not in sol, "el acento de la interfaz no es color de dibujo"
    assert 'stroke="var(--cielo-lluvia)"' in lluvia, "la lluvia se pinta con el azul del cielo"
    assert "--accent" not in lluvia, "el acento de la interfaz no es color de dibujo"
    assert 'stroke="var(--text-primary)"' in lluvia, "la escena sigue siendo trazo de tinta"
    nube = re.search(r'<path d="M20 50[^"]*"[^>]*>', lluvia)
    assert nube, "el día de lluvia no tiene nube"
    assert "stroke" not in nube.group(0), "la nube hereda la tinta: el color es el acento, no el relleno"
    assert "--cielo-sol" not in lluvia, "un día de lluvia no lleva sol"


def test_la_lluvia_solo_se_ve_cuando_es_mayor_que_cero(cliente):
    _sembrar()

    rejilla = _rejilla(_pagina(cliente))
    tarjetas = _tarjetas(rejilla)

    assert "4.2 mm" in tarjetas[1], "el día de llovizna enseña sus milímetros"
    assert "11.6 mm" in tarjetas[2]
    assert "0.0 mm" not in rejilla, "un día sin lluvia no enseña un cero"
    assert 'class="tarjeta-lluvia cero"' in tarjetas[0]
    assert "—" in tarjetas[0], "sin lluvia, la casilla dice que no llueve"


# --- Abrir un día en su sitio ------------------------------------------------


def test_cada_dia_se_abre_en_su_sitio_con_su_nombre_en_la_cara_y_su_detalle(cliente):
    _sembrar()

    html = _pagina(cliente)
    rejilla = _rejilla(html)
    tarjetas = _tarjetas(rejilla)

    assert rejilla.count("<details") == 6, "los seis días siguientes se abren en su sitio"
    assert rejilla.count("</details>") == 6
    assert "<script" not in html, "la tarjeta se abre sin JavaScript"

    for tarjeta in tarjetas:
        assert re.search(r"<summary[^>]*>", tarjeta), "cada tarjeta tiene su cara pulsable"
        assert 'class="tarjeta-flecha"' in tarjeta, "la cara dice que se puede abrir"

    assert re.search(r"<summary[^>]*>.*?Sábado.*?</summary>", tarjetas[0], re.S), (
        "la cara lleva el nombre del día"
    )
    assert re.search(r"<summary[^>]*>.*?Jueves.*?</summary>", tarjetas[5], re.S)


def test_el_detalle_de_cada_dia_lleva_su_viento_y_su_lluvia(cliente):
    _sembrar()

    tarjetas = _tarjetas(_rejilla(_pagina(cliente)))

    sabado = _detalle(tarjetas[0])
    assert "16 km/h" in sabado, "el viento del sábado, que es el de su día"
    assert "0 mm" in sabado, "sin lluvia el detalle dice 0, no lo esconde"
    assert "25°" in sabado and "13°" in sabado, "la máxima y la mínima de su día"

    domingo = _detalle(tarjetas[1])
    assert "28 km/h" in domingo
    assert "4.2 mm" in domingo

    jueves = _detalle(tarjetas[5])
    assert "10 km/h" in jueves, "cada detalle lleva el viento de su día"
    assert "0 mm" in jueves


def test_el_hoy_no_se_abre_porque_ya_enseña_lo_mismo(cliente):
    _sembrar()

    hoy = _hoy(_pagina(cliente))

    assert "<details" not in hoy, "la tarjeta de hoy no se abre: ya lo enseña todo"
    assert "<summary" not in hoy


# --- Lo que ya estaba --------------------------------------------------------


def test_el_error_de_la_consulta_sigue_cayendo_en_el_vacio_de_siempre(cliente, monkeypatch):
    monkeypatch.setattr(
        clima,
        "previsión",
        lambda conn, **kw: {
            "lugar": clima.NOMBRE_LUGAR,
            "celda": clima.celda(),
            "desde_cache": False,
            "dias": [],
            "error": "No se pudo consultar el tiempo: URLError",
        },
    )

    html = _pagina(cliente)

    assert 'class="vacio"' in html
    assert "No hay previsión ahora mismo" in html
    assert "No se pudo consultar el tiempo: URLError" in html
    assert 'class="rejilla-dias"' not in html


def test_la_pagina_sigue_diciendo_de_donde_sale_el_dato(cliente):
    _sembrar()

    html = _pagina(cliente)

    assert "Espartinas" in html
    assert "37.4,-6.1" in html, "la celda de rejilla, no la ubicación exacta"
    assert "desde caché" in html
    assert "Open-Meteo" in html
