"""UI web de Clima: el día completo, con la franja de 24 horas.

Dirección 05, «El día completo» (`design/clima/05-dia-completo.html`): hoy en
una tarjeta ancha y los seis días siguientes en tarjetas que se abren en su
sitio. La tarjeta abierta ocupa la rejilla entera y se vuelve la vista del día:
la franja de 24 horas —curva de temperatura y barras de probabilidad— y las
seis cifras. La franja lleva encima una rejilla de celdas enfocables cuyo
tooltip, sin JavaScript, dice la hora, la probabilidad y los milímetros.

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca. La previsión se
siembra en la caché del módulo, que es el camino real de lectura, así que ningún
test toca la red.
"""

import os
import re
import shutil
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-clima-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402
from modules.weather import service as clima  # noqa: E402

# Las 24 horas del sábado 7: la única hora con lluvia clara es la 15, que es la
# que el test abre en su tooltip. El domingo 8 solo trae dos horas y las dos sin
# dato de lluvia, para que la raya tenga algo que demostrar.
TEMPERATURAS = [13.0, 12.6, 12.2, 11.9, 11.6, 11.4, 11.8, 12.6, 13.9, 15.4,
                16.8, 18.0, 19.1, 19.8, 20.2, 20.0, 19.4, 18.6, 17.7, 16.9,
                16.1, 15.4, 14.6, 13.9]
PROBABILIDADES = [0, 0, 0, 0, 5, 5, 10, 10, 20, 30,
                  40, 55, 70, 75, 78, 80, 70, 55, 40, 30,
                  20, 10, 5, 0]
PRECIPITACIONES = [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                   0.2, 0.4, 0.8, 1.0, 1.1, 1.2, 0.9, 0.6, 0.3, 0.1,
                   0.0, 0.0, 0.0, 0.0]
SENSACIONES = [round(t - 1.2, 1) for t in TEMPERATURAS]
HUMEDADES = [88 - hora for hora in range(24)]
RACHAS = [round(8 + hora * 1.5, 1) for hora in range(24)]

# Previsión de mentira con fechas fijas: viernes 6 de noviembre y los seis días
# siguientes. Los códigos WMO cubren las escenas que la pantalla sabe dibujar.
# El jueves 12 no trae sol, UV, racha ni probabilidad: es el día que demuestra
# que sin dato la pantalla dice una raya y nunca un cero.
PAYLOAD = {
    "daily": {
        "time": [f"2026-11-{dia:02d}" for dia in range(6, 13)],
        "weather_code": [0, 3, 51, 63, 95, 45, 2],
        "temperature_2m_max": [24.4, 25.1, 19.8, 18.2, 17.0, 20.5, 23.3],
        "temperature_2m_min": [12.1, 13.0, 11.4, 10.9, 9.8, 11.2, 12.6],
        "precipitation_sum": [0.0, 0.0, 4.2, 11.6, 22.0, 0.0, 0.0],
        "precipitation_probability_max": [5, 10, 80, 95, 99, 0, None],
        "wind_speed_10m_max": [12.0, 15.5, 28.3, 31.0, 40.2, 8.0, 10.4],
        "sunrise": [f"2026-11-{dia:02d}T07:52" for dia in range(6, 12)] + [None],
        "sunset": [f"2026-11-{dia:02d}T18:14" for dia in range(6, 12)] + [None],
        "uv_index_max": [4.5, 5.2, 3.1, 2.7, 6.4, 1.3, None],
        "wind_gusts_10m_max": [18.0, 22.4, 45.1, 52.6, 70.3, 11.2, None],
    },
    "hourly": {
        "time": [f"2026-11-07T{hora:02d}:00" for hora in range(24)]
                + ["2026-11-08T00:00", "2026-11-08T01:00"],
        "temperature_2m": TEMPERATURAS + [14.0, 13.6],
        "precipitation_probability": PROBABILIDADES + [None, None],
        "precipitation": PRECIPITACIONES + [None, None],
        "apparent_temperature": SENSACIONES + [13.0, 12.6],
        "relative_humidity_2m": HUMEDADES + [80, 82],
        "wind_gusts_10m": RACHAS + [9.0, 9.5],
    },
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


def _celdas(trozo: str) -> list[str]:
    """Las celdas de la franja: una por hora, encima del dibujo."""
    return re.findall(r'<div class="franja-hora(?: [^"]*)?"[^>]*>.*?</div>', trozo, re.S)


def _etiqueta(celda: str) -> str:
    """El texto que la celda lleva en su aria-label y en su tooltip."""
    encontrado = re.search(r'aria-label="([^"]*)"', celda)
    assert encontrado, "la celda de la hora no tiene etiqueta"
    return encontrado.group(1)


def _cifra(trozo: str, nombre: str) -> str:
    """Una de las seis cifras del día abierto, por su nombre."""
    encontrado = re.search(rf"<dt>{nombre}</dt>\s*<dd>(.*?)</dd>", trozo, re.S)
    assert encontrado, f"el día abierto no enseña «{nombre}»"
    return encontrado.group(1).strip()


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


def test_la_cara_dice_la_probabilidad_de_su_dia_o_una_raya(cliente):
    _sembrar()

    rejilla = _rejilla(_pagina(cliente))
    tarjetas = _tarjetas(rejilla)

    assert 'class="cara-prob">10%</span>' in tarjetas[0], (
        "la cara lleva la probabilidad de su día, no la de otro"
    )
    assert 'class="cara-prob">80%</span>' in tarjetas[1]
    assert 'class="cara-prob">0%</span>' in tarjetas[4], (
        "un cero medido es un cero, no una raya"
    )
    assert 'class="cara-prob cero"' in tarjetas[5], "sin dato, la raya"
    assert "—" in tarjetas[5], "sin dato la cara dice que no consta"

    caras = re.findall(r"<summary.*?</summary>", rejilla, re.S)
    assert len(caras) == 6
    assert all(" mm" not in cara for cara in caras), (
        "la cara lleva la probabilidad; los milímetros los lleva el detalle"
    )


# --- Abrir un día en su sitio ------------------------------------------------


def test_cada_dia_se_abre_en_su_sitio_con_su_nombre_en_la_cara_y_su_detalle(cliente):
    _sembrar()

    html = _pagina(cliente)
    rejilla = _rejilla(html)
    tarjetas = _tarjetas(rejilla)

    assert rejilla.count("<details") == 6, "los seis días siguientes se abren en su sitio"
    assert rejilla.count("</details>") == 6
    assert "<script" not in rejilla, "la tarjeta se abre sin JavaScript"
    # El único script de la pantalla es el del cielo, que es decoración: sin él
    # no hay nubes, pero los días se siguen abriendo y leyendo igual.
    assert html.count("<script") == 1, "un script nuevo, y no el del cielo"

    for tarjeta in tarjetas:
        assert re.search(r"<summary[^>]*>", tarjeta), "cada tarjeta tiene su cara pulsable"
        assert 'class="tarjeta-flecha"' in tarjeta, "la cara dice que se puede abrir"

    assert re.search(r"<summary[^>]*>.*?Sábado.*?</summary>", tarjetas[0], re.S), (
        "la cara lleva el nombre del día"
    )
    assert re.search(r"<summary[^>]*>.*?Jueves.*?</summary>", tarjetas[5], re.S)


def test_el_detalle_de_cada_dia_lleva_su_lluvia_su_probabilidad_y_su_racha(cliente):
    _sembrar()

    tarjetas = _tarjetas(_rejilla(_pagina(cliente)))

    sabado = _detalle(tarjetas[0])
    assert "10% de probabilidad · 0 mm" in sabado, (
        "sin lluvia el detalle dice 0, no lo esconde"
    )
    assert "25°" in sabado and "13°" in sabado, "la máxima y la mínima de su día"
    assert _cifra(sabado, "Ráfaga") == "22 km/h", "la racha del sábado, la de su día"

    domingo = _detalle(tarjetas[1])
    assert "80% de probabilidad · 4,2 mm" in domingo
    assert _cifra(domingo, "Ráfaga") == "45 km/h"

    jueves = _detalle(tarjetas[5])
    assert "— de probabilidad · 0 mm" in jueves, "sin dato no se inventa un porcentaje"
    assert _cifra(jueves, "Ráfaga") == "—"


# --- El día abierto: la franja de 24 horas y sus seis cifras -----------------


def test_el_dia_abierto_lleva_la_franja_de_24_horas_interactivas(cliente):
    _sembrar()

    tarjetas = _tarjetas(_rejilla(_pagina(cliente)))

    for tarjeta in tarjetas:
        celdas = _celdas(_detalle(tarjeta))
        assert len(celdas) == 24, (
            "una celda por hora, también en el día que no trae horas"
        )
        assert all('tabindex="0"' in celda for celda in celdas), (
            "cada hora se alcanza con el tabulador"
        )
        assert all("franja-tooltip" in celda for celda in celdas), (
            "cada hora lleva su tooltip"
        )


def test_cada_hora_lleva_su_medida_y_su_probabilidad_en_la_etiqueta(cliente):
    _sembrar()

    sabado = _detalle(_tarjetas(_rejilla(_pagina(cliente)))[0])
    celdas = _celdas(sabado)

    assert _etiqueta(celdas[15]) == "15 h · 80 % · 1,2 mm", (
        "la hora, su probabilidad y sus milímetros, en ese orden"
    )
    assert "15 h · 80 % · 1,2 mm" in celdas[15], (
        "el tooltip dice lo mismo que la etiqueta: quien no lo ve no pierde el dato"
    )
    assert _etiqueta(celdas[0]) == "0 h · 0 % · 0,0 mm", (
        "un cero medido es un cero, no una raya"
    )
    assert _etiqueta(celdas[9]) == "9 h · 30 % · 0,0 mm"


def test_una_hora_sin_dato_dice_raya_y_nunca_none(cliente):
    _sembrar()

    domingo = _detalle(_tarjetas(_rejilla(_pagina(cliente)))[1])
    celdas = _celdas(domingo)

    assert _etiqueta(celdas[0]) == "0 h · — · —", "sin dato no es cero milímetros"
    assert _etiqueta(celdas[1]) == "1 h · — · —"
    assert _etiqueta(celdas[2]) == "2 h · — · —", "la hora sin dato sigue en su sitio"
    assert "None" not in domingo, "la pantalla no enseña el None de Python"
    assert "0 mm" not in domingo, "sin dato no se inventa un cero"


def test_el_dia_abierto_lleva_sus_seis_cifras(cliente):
    _sembrar()

    sabado = _detalle(_tarjetas(_rejilla(_pagina(cliente)))[0])

    assert _cifra(sabado, "Amanecer") == "07:52", "la hora del sol, sin la fecha ISO"
    assert _cifra(sabado, "Atardecer") == "18:14"
    assert "T07:52" not in sabado, "la fecha de la salida del sol no se enseña"
    assert _cifra(sabado, "Sensación") == "10–19°", (
        "la sensación va de mínimo a máximo de las horas, no en un número inventado"
    )
    assert _cifra(sabado, "Humedad") == "65–88%"
    assert _cifra(sabado, "Ráfaga") == "22 km/h"
    assert _cifra(sabado, "UV máx") == "5,2"


def test_un_dia_sin_sol_sin_uv_y_sin_racha_ensena_rayas(cliente):
    _sembrar()

    jueves = _detalle(_tarjetas(_rejilla(_pagina(cliente)))[5])

    for nombre in ("Amanecer", "Atardecer", "Sensación", "Humedad", "Ráfaga", "UV máx"):
        assert _cifra(jueves, nombre) == "—", f"sin dato, «{nombre}» es una raya"


def test_el_tooltip_se_abre_con_css_y_el_movimiento_reducido_lo_cubre():
    css = (Path(__file__).resolve().parents[1] / "ui" / "static" / "tokens.css").read_text(
        encoding="utf-8"
    )

    assert ".franja-hora:hover .franja-tooltip" in css, "el ratón abre el tooltip"
    assert ".franja-hora:focus-visible .franja-tooltip" in css, "el tabulador también"
    assert "prefers-reduced-motion: reduce" in css, "sin movimiento si se pide"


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


# --- El resumen de la semana y el cielo del fondo ----------------------------
#
# Los umbrales los aprobó el usuario: 50 % de lluvia y 40 km/h de viento. Se
# prueban por la pantalla, que es donde se leen, con semanas de mentira para que
# el día que nombra cada frase sea el que toca.


def _semana(prob_lluvia: list, viento_kmh: list, codigo: int = 0) -> dict:
    """Un payload de siete días, del viernes 6 al jueves 12, con la probabilidad
    de lluvia y el viento que pida el test y el mismo código WMO en todos."""
    return {
        "daily": {
            "time": [f"2026-11-{dia:02d}" for dia in range(6, 13)],
            "weather_code": [codigo] * 7,
            "temperature_2m_max": [20.0] * 7,
            "temperature_2m_min": [10.0] * 7,
            "precipitation_sum": [0.0] * 7,
            "precipitation_probability_max": prob_lluvia,
            "wind_speed_10m_max": viento_kmh,
        }
    }


def _sembrar_semana(prob_lluvia: list, viento_kmh: list, codigo: int = 0) -> None:
    """Deja en la caché una semana hecha a medida, por el camino real."""
    with shell.conexion() as conn:
        clima.guardar_cache(
            conn, clima.celda(), _semana(prob_lluvia, viento_kmh, codigo)
        )


def _resumen(html: str) -> str:
    """La frase que la pantalla pone encima de los días, o «» si no hay ninguna."""
    encontrado = re.search(r'<p class="resumen">(.*?)</p>', html, re.S)
    return encontrado.group(1).strip() if encontrado else ""


def test_la_lluvia_del_50_por_ciento_nombra_su_dia_y_el_49_no_dice_nada(cliente):
    _sembrar_semana([0, 0, 0, 0, 0, 50, 0], [0] * 7)

    assert _resumen(_pagina(cliente)) == "Coge paraguas el miércoles.", (
        "al 50 % el día se nombra, y se nombra el día del dato"
    )

    _sembrar_semana([0, 0, 0, 0, 0, 49, 0], [0] * 7)

    assert _resumen(_pagina(cliente)) == "", "al 49 % no hay nada que avisar"


def test_el_viento_de_40_kmh_nombra_su_dia_y_el_de_39_no_dice_nada(cliente):
    _sembrar_semana([0] * 7, [40, 0, 0, 0, 0, 0, 0])

    assert _resumen(_pagina(cliente)) == "Ojo con el viento el viernes."

    _sembrar_semana([0] * 7, [39, 0, 0, 0, 0, 0, 0])

    assert _resumen(_pagina(cliente)) == "", "a 39 km/h no hay nada que avisar"


def test_dos_dias_de_lluvia_van_en_una_sola_frase_bien_enlazada(cliente):
    _sembrar_semana([0, 0, 0, 0, 0, 60, 70], [0] * 7)

    assert _resumen(_pagina(cliente)) == "Coge paraguas el miércoles y el jueves.", (
        "dos días son una frase, con «y» y no con una coma suelta"
    )


def test_lluvia_y_viento_en_dias_distintos_son_dos_frases_y_la_lluvia_va_primero(cliente):
    _sembrar_semana([0, 0, 80, 0, 0, 0, 0], [0, 0, 0, 0, 45, 0, 0])

    frase = _resumen(_pagina(cliente))

    assert frase == "Coge paraguas el domingo. Ojo con el viento el martes."
    assert frase.index("Coge paraguas") < frase.index("Ojo con el viento"), (
        "la lluvia va antes que el viento"
    )


def test_un_dia_sin_probabilidad_no_cuenta_como_un_dia_sin_lluvia(cliente):
    _sembrar_semana([None] * 7, [0] * 7)

    assert _resumen(_pagina(cliente)) == "", (
        "sin dato no consta que llueva: no es lo mismo que un cero"
    )

    _sembrar_semana([None, None, 80, None, None, None, None], [0] * 7)

    assert _resumen(_pagina(cliente)) == "Coge paraguas el domingo.", (
        "el día sin dato no se nombra; el que sí lo trae, sí"
    )


def test_una_semana_sin_nada_que_contar_no_inventa_una_frase(cliente):
    _sembrar_semana([10] * 7, [5] * 7)

    html = _pagina(cliente)

    assert _resumen(html) == "", "sin nada que avisar no hay frase, ni un «todo bien»"
    assert 'class="resumen"' not in html, "tampoco un párrafo vacío"
    assert len(_tarjetas(_rejilla(html))) == 6, "la pantalla sigue enseñando los días"


def test_la_pantalla_del_clima_lleva_el_cielo_de_su_propia_condición(cliente):
    _sembrar()

    html = _pagina(cliente)

    assert re.search(r'<body[^>]*data-cielo="sol"', html), (
        "hoy está despejado: el fondo se pinta con el cielo de hoy"
    )

    _sembrar_semana([90] * 7, [0] * 7, codigo=61)

    html = _pagina(cliente)

    assert re.search(r'<body[^>]*data-cielo="lluvia"', html), (
        "con lluvia el fondo cambia: es el cielo de su condición, no un color fijo"
    )


def test_la_pantalla_del_clima_dibuja_la_escena_del_cielo(cliente):
    """S3: el fondo del Clima es el de la Portada, con su escena dibujada.

    El usuario lo pidió así: «el fondo de clima será como el de la portada». El
    bloque vive en `_cielo.html` y lo incluyen las dos pantallas, así que no
    pueden divergir: el degradado, la definición de la nube y la capa donde el
    script dibuja van juntos.
    """
    _sembrar()

    html = _pagina(cliente)

    assert 'class="cielo-capa"' in html, "falta la capa del degradado"
    assert '<svg class="cielo-fondo"' in html, "falta la capa de la escena"
    assert 'id="cielo-nube"' in html, "la nube va en su propio SVG"
    assert "'.cielo-fondo'" in html, "el script dibuja sólo en la capa del fondo"
    assert html.index('class="cielo-fondo"') < html.index("<h1>Clima</h1>"), (
        "la escena va arriba del todo, dentro del contenido"
    )


# --- La caché y la red: la portada no espera ---------------------------------

def _nunca(*_args, **_kwargs):
    """Un buscador que falla si alguien lo llama: aquí no se sale a la red."""
    raise RuntimeError("sin red en las pruebas")


def _envejecer(dias: int = 7) -> None:
    """Retrasa la caché para que deje de estar fresca."""
    with shell.conexion() as conn:
        conn.execute("UPDATE weather_cache SET obtenido_en = ?",
                     ((datetime.now(timezone.utc) - timedelta(days=dias)).isoformat(),))


def test_refrescar_false_no_llama_al_buscador(cliente):
    """Sin permiso de salir a la red, el módulo sirve la caché y no consulta."""
    _sembrar()
    llamadas = []

    def buscador(*args, **kwargs):
        llamadas.append(1)
        return _nunca()

    with shell.conexion() as conn:
        datos = clima.previsión(conn, buscador=buscador, refrescar=False)

    assert llamadas == []
    assert datos["desde_cache"] is True
    assert datos["desactualizado"] is False
    assert len(datos["dias"]) == 7


def test_una_cache_vieja_se_sirve_marcada(cliente):
    """Vieja y sin permiso de refrescar: se sirve, pero se dice que es vieja."""
    _sembrar()
    _envejecer()

    with shell.conexion() as conn:
        datos = clima.previsión(conn, buscador=_nunca, refrescar=False)

    assert datos["desactualizado"] is True
    assert datos["obtenido_en"], "la pantalla tiene que poder decir de cuándo es"
    assert len(datos["dias"]) == 7


def test_sin_cache_y_sin_red_lo_dice_en_vez_de_inventar(cliente):
    with shell.conexion() as conn:
        datos = clima.previsión(conn, buscador=_nunca, refrescar=False)

    assert datos["dias"] == []
    assert datos["error"] == "Sin previsión guardada"


def test_refrescar_conserva_el_contrato_de_siempre(cliente):
    """La pantalla del clima sí refresca: caché vieja y sin red es estado vacío.

    Servir una previsión de hace una semana como si fuera de hoy sería peor que
    no servir ninguna.
    """
    _sembrar()
    _envejecer()

    with shell.conexion() as conn:
        datos = clima.previsión(conn, buscador=_nunca)

    assert datos["dias"] == [], "una previsión vieja no se hace pasar por fresca"
    assert "No se pudo consultar el tiempo" in datos["error"]


# --- S4: la densidad por debajo de 600 px ------------------------------------
#
# A 360 px el contenido tiene 328 px. Las seis cifras del día abierto van en una
# rejilla de seis columnas, que a ese ancho deja unos 40 px por cifra: la etiqueta
# y el número se parten. Por debajo de 600 px pasan a una fila por cifra, y la
# fila conserva su `dt` —una cifra sin «Sensación» delante no dice qué es—.

DENSIDAD = "/* --- Densidad por debajo de 600 px"


def _hoja() -> str:
    return (Path(__file__).resolve().parents[1] / "ui" / "static" / "tokens.css").read_text(
        encoding="utf-8"
    )


def _densidad() -> str:
    """El bloque de densidad: de su cabecera al final de la hoja."""
    css = _hoja()
    assert DENSIDAD in css, "tokens.css no tiene el bloque de densidad de 600 px"
    return css[css.index(DENSIDAD):]


def _media_estrecha() -> str:
    """El cuerpo del `@media (max-width: 599px)` del bloque de densidad."""
    encontrado = re.search(r"@media \(max-width: 599px\) \{(.*?)\n\}", _densidad(), re.S)
    assert encontrado, "el bloque de densidad no declara la media query de 599 px"
    return encontrado.group(1)


def test_por_debajo_de_600_las_seis_cifras_se_apilan_y_conservan_su_etiqueta(cliente):
    _sembrar()
    sabado = _detalle(_tarjetas(_rejilla(_pagina(cliente)))[0])

    estrecho = _media_estrecha()

    assert re.search(r"\.datos-dia \{[^}]*grid-template-columns: minmax\(0, 1fr\);", estrecho), (
        "por debajo de 600 px las seis cifras siguen en seis columnas"
    )
    for nombre in ("Amanecer", "Atardecer", "Sensación", "Humedad", "Ráfaga", "UV máx"):
        assert f"<dt>{nombre}</dt>" in sabado, (
            f"la fila apilada no lleva «{nombre}»: la cifra sin etiqueta no dice qué es"
        )
    assert not re.search(r"\.datos-dia (?:dt|dd)[^{]*\{[^}]*display:\s*none", _densidad()), (
        "la fila apilada esconde la etiqueta o la cifra"
    )


def test_la_franja_de_24_horas_sigue_siendo_una_franja_que_se_desplaza():
    """No es una tabla: es un dibujo con el tiempo en el eje. Apilarla en filas
    rompería la curva, así que en estrecho se desplaza dentro de su caja y la
    página no se mueve."""
    css = _hoja()

    assert re.search(r"@media \(max-width: 700px\) \{\s*\.franja \{ overflow-x: auto;", css), (
        "la franja dejó de desplazarse dentro de su caja"
    )
    assert ".franja-grafico { min-width: 600px; }" in css
