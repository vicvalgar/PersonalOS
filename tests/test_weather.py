"""Tests del módulo Clima.

Cubren lo que puede romperse en silencio: la celda de rejilla (privacidad), la
caché (coste y frescura), el mapeo de códigos WMO (lo que el usuario lee) y el
contrato de módulo (ADR 003). Ninguno toca la red: el buscador se inyecta.
"""

from __future__ import annotations

import sqlite3
from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from core import db
from core.module import ModuloBase, validar
from modules.weather import service
from modules.weather.module import Clima


@pytest.fixture()
def conn() -> sqlite3.Connection:
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, service.TABLAS)
    return c


def payload_falso() -> dict:
    hoy = datetime.now().date()
    fechas = [(hoy + timedelta(days=i)).isoformat() for i in range(7)]
    return {
        "daily": {
            "time": fechas,
            "weather_code": [0, 3, 61, 63, 95, 45, 2],
            "temperature_2m_max": [24.4, 25.1, 19.8, 18.2, 17.0, 20.5, 23.3],
            "temperature_2m_min": [12.1, 13.0, 11.4, 10.9, 9.8, 11.2, 12.6],
            "precipitation_sum": [0.0, 0.0, 4.2, 11.6, 22.0, 0.0, 0.0],
            "wind_speed_10m_max": [12.0, 15.5, 28.3, 31.0, 40.2, 8.0, 10.4],
        }
    }


def payload_completo() -> dict:
    """El payload de hoy: el diario de siempre más probabilidad y horas.

    Las horas cubren los tres primeros tramos de hoy y dos de mañana, así que
    agrupar por fecha tiene algo que demostrar. Ningún nulo: los huecos tienen
    su propio payload, para que un fallo de alineación no se confunda con un
    dato que falta.
    """
    p = payload_falso()
    fechas = p["daily"]["time"]
    p["daily"]["precipitation_probability_max"] = [5, 10, 80, 95, 99, 0, 100]
    p["daily"]["sunrise"] = [f"{f}T07:52" for f in fechas]
    p["daily"]["sunset"] = [f"{f}T18:14" for f in fechas]
    p["daily"]["uv_index_max"] = [4.5, 5.2, 3.1, 2.7, 6.4, 1.3, 4.9]
    p["daily"]["wind_gusts_10m_max"] = [18.0, 22.4, 45.1, 52.6, 70.3, 11.2, 15.8]
    hoy = datetime.now().date()
    manana = hoy + timedelta(days=1)
    p["hourly"] = {
        "time": [
            f"{hoy.isoformat()}T00:00",
            f"{hoy.isoformat()}T01:00",
            f"{hoy.isoformat()}T02:00",
            f"{manana.isoformat()}T13:00",
            f"{manana.isoformat()}T14:00",
        ],
        "temperature_2m": [14.2, 13.8, 13.5, 21.0, 22.4],
        "precipitation_probability": [0, 10, 20, 40, 55],
        "precipitation": [0.0, 0.4, 1.2, 0.0, 2.6],
        "apparent_temperature": [13.6, 12.9, 12.4, 22.1, 23.8],
        "relative_humidity_2m": [78, 81, 84, 52, 48],
        "wind_gusts_10m": [8.4, 9.1, 10.3, 26.5, 28.9],
        # El código WMO de cada hora: despejado, nublado y lluvia, para que la
        # condición de la hora se distinga de la del día (hoy es despejado).
        "weather_code": [0, 3, 63, 0, 0],
    }
    return p


# --- Privacidad: la celda no puede revelar la ubicación exacta ---------------

def test_celda_redondea_a_rejilla_gruesa():
    assert service.celda(37.3849, -6.1287) == "37.4,-6.1"


def test_la_peticion_usa_la_celda_no_las_coordenadas_exactas():
    url = service._url(37.4, -6.1)
    assert "latitude=37.4" in url
    assert "longitude=-6.1" in url
    assert "37.38" not in url


def test_la_peticion_pide_la_probabilidad_diaria_y_las_horas():
    consulta = parse_qs(urlparse(service._url(37.4, -6.1)).query)

    assert "precipitation_probability_max" in consulta["daily"][0].split(",")
    assert consulta["hourly"][0].split(",") == [
        "temperature_2m",
        "precipitation_probability",
        "precipitation",
        "apparent_temperature",
        "relative_humidity_2m",
        "wind_gusts_10m",
        "weather_code",
    ]


def test_la_peticion_pide_sol_uv_y_rachas_del_dia():
    consulta = parse_qs(urlparse(service._url(37.4, -6.1)).query)
    diario = consulta["daily"][0].split(",")

    for nombre in ("sunrise", "sunset", "uv_index_max", "wind_gusts_10m_max"):
        assert nombre in diario, f"falta {nombre} en la petición diaria"


# --- Caché -------------------------------------------------------------------

def test_primera_consulta_va_a_la_red_y_guarda(conn):
    llamadas = []

    def buscador(lat, lon):
        llamadas.append((lat, lon))
        return payload_falso()

    r = service.previsión(conn, buscador=buscador)
    assert len(llamadas) == 1
    assert r["desde_cache"] is False
    assert len(r["dias"]) == 7


def test_segunda_consulta_usa_cache_y_no_llama_a_la_red(conn):
    llamadas = []

    def buscador(lat, lon):
        llamadas.append(1)
        return payload_falso()

    service.previsión(conn, buscador=buscador)
    r = service.previsión(conn, buscador=buscador)

    assert len(llamadas) == 1, "la segunda consulta no debe salir a la red"
    assert r["desde_cache"] is True


def test_cache_caducada_vuelve_a_consultar(conn):
    llamadas = []

    def buscador(lat, lon):
        llamadas.append(1)
        return payload_falso()

    service.previsión(conn, buscador=buscador)
    viejo = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
    conn.execute("UPDATE weather_cache SET obtenido_en = ?", (viejo,))

    service.previsión(conn, buscador=buscador)
    assert len(llamadas) == 2


def test_una_cache_vieja_sin_los_campos_nuevos_se_lee_sin_romper(conn):
    llamadas = []

    def buscador(lat, lon):
        llamadas.append(1)
        return payload_falso()

    service.guardar_cache(conn, service.celda(), payload_falso())
    r = service.previsión(conn, buscador=buscador)

    assert llamadas == [], "la caché fresca se lee, no se vuelve a pedir"
    assert r["desde_cache"] is True
    assert len(r["dias"]) == 7, "el payload viejo sigue dando sus siete días"
    assert r["dias"][0].prob_lluvia is None, "sin dato no es cero por ciento"
    assert r["dias"][0].horas == ()


def test_sin_red_devuelve_error_sin_romper(conn):
    def buscador(lat, lon):
        raise OSError("sin red")

    r = service.previsión(conn, buscador=buscador)
    assert r["dias"] == []
    assert "No se pudo consultar" in r["error"]


# --- Lo que el usuario lee ---------------------------------------------------

def test_codigos_wmo_se_traducen():
    assert service.describir(0) == ("Despejado", False)
    assert service.describir(61) == ("Lluvia débil", True)
    assert service.describir(95) == ("Tormenta", True)
    assert service.describir(9999) == ("Sin dato", False)


def test_interpretar_marca_los_dias_de_lluvia():
    dias = service.interpretar(payload_falso())
    assert len(dias) == 7
    assert [d.llueve for d in dias] == [False, False, True, True, True, False, False]
    assert dias[4].lluvia_mm == 22.0
    assert dias[0].t_max == 24.4


def test_un_array_diario_mas_corto_que_time_no_rompe_la_portada():
    """Un `temperature_2m_max` más corto que `time` levantaba IndexError [i].

    Era un 500 en la raíz: `interpretar` corre dentro del render de la portada
    (auditoría 14-11, P2 · weather). Ahora un array corto deja huecos al final,
    igual que el resto de los arrays paralelos del fichero.
    """
    p = payload_completo()
    p["daily"]["temperature_2m_max"] = p["daily"]["temperature_2m_max"][:3]
    p["daily"]["temperature_2m_min"] = p["daily"]["temperature_2m_min"][:2]
    p["daily"]["weather_code"] = p["daily"]["weather_code"][:5]
    p["daily"]["precipitation_sum"] = p["daily"]["precipitation_sum"][:4]
    p["daily"]["wind_speed_10m_max"] = []  # el array entero, ausente de facto

    dias = service.interpretar(p)  # no levanta

    assert len(dias) == 7
    assert dias[0].t_max == 24.4, "los días que sí tienen dato, lo conservan"
    assert dias[3].t_max == 0, (
        "el hueco queda en el defecto del contrato de Dia (float, 0): "
        "nunca un None que reventaría el render en otra vía"
    )
    assert dias[0].viento_kmh == 0


# --- Probabilidad de lluvia y horas -----------------------------------------

def test_la_probabilidad_diaria_llega_a_cada_dia():
    dias = service.interpretar(payload_completo())

    assert [d.prob_lluvia for d in dias] == [5, 10, 80, 95, 99, 0, 100]


def test_una_probabilidad_diaria_nula_queda_sin_dato_y_no_rompe():
    p = payload_completo()
    p["daily"]["precipitation_probability_max"][3] = None

    dias = service.interpretar(p)

    assert dias[3].prob_lluvia is None
    assert dias[2].prob_lluvia == 80, "el nulo no corre la probabilidad de al lado"
    assert dias[4].prob_lluvia == 99


def test_las_horas_de_cada_dia_llegan_con_su_temperatura_y_su_probabilidad():
    dias = service.interpretar(payload_completo())

    hoy, manana = dias[0], dias[1]
    assert [(h.hora, h.temperatura, h.prob_lluvia) for h in hoy.horas] == [
        (0, 14.2, 0),
        (1, 13.8, 10),
        (2, 13.5, 20),
    ]
    assert [(h.hora, h.temperatura, h.prob_lluvia) for h in manana.horas] == [
        (13, 21.0, 40),
        (14, 22.4, 55),
    ]
    assert dias[2].horas == (), "un día sin horas no inventa ninguna"


def test_una_hora_nula_no_rompe_ni_desplaza_las_demas():
    p = payload_completo()
    p["hourly"]["temperature_2m"][1] = None
    p["hourly"]["precipitation_probability"][2] = None

    dias = service.interpretar(p)

    assert [(h.hora, h.temperatura, h.prob_lluvia) for h in dias[0].horas] == [
        (0, 14.2, 0),
        (1, None, 10),
        (2, 13.5, None),
    ], "cada hora conserva su sitio: un nulo no corre las demás"


def test_una_hora_sin_tiempo_valido_se_salta_sin_correr_las_demas():
    p = payload_completo()
    p["hourly"]["time"][1] = "sin hora"

    dias = service.interpretar(p)

    assert [(h.hora, h.temperatura) for h in dias[0].horas] == [(0, 14.2), (2, 13.5)]


def test_la_peticion_pide_los_milimetros_de_cada_hora():
    consulta = parse_qs(urlparse(service._url(37.4, -6.1)).query)

    assert "precipitation" in consulta["hourly"][0].split(",")


def test_los_milimetros_de_cada_hora_llegan_a_su_hora():
    dias = service.interpretar(payload_completo())

    assert [(h.hora, h.lluvia_mm) for h in dias[0].horas] == [
        (0, 0.0),
        (1, 0.4),
        (2, 1.2),
    ]
    assert [(h.hora, h.lluvia_mm) for h in dias[1].horas] == [(13, 0.0), (14, 2.6)]


def test_una_hora_sin_milimetros_queda_sin_dato_y_no_desplaza_las_demas():
    p = payload_completo()
    p["hourly"]["precipitation"][1] = None

    dias = service.interpretar(p)

    assert [(h.hora, h.lluvia_mm) for h in dias[0].horas] == [
        (0, 0.0),
        (1, None),
        (2, 1.2),
    ], "cada hora conserva su sitio: un nulo no corre las demás"
    assert dias[1].horas[1].lluvia_mm == 2.6, "el nulo no corre el valor de al lado"


def test_una_lista_de_milimetros_mas_corta_no_corre_las_demas_horas():
    p = payload_completo()
    p["hourly"]["precipitation"] = [0.4]

    dias = service.interpretar(p)

    assert [h.lluvia_mm for h in dias[0].horas] == [0.4, None, None]
    assert [h.temperatura for h in dias[0].horas] == [14.2, 13.8, 13.5]


def test_un_payload_sin_milimetros_por_hora_sigue_parseando():
    p = payload_completo()
    del p["hourly"]["precipitation"]

    dias = service.interpretar(p)

    assert [h.lluvia_mm for h in dias[0].horas] == [None, None, None], (
        "sin dato, no un cero que diría que no llueve"
    )
    assert [h.prob_lluvia for h in dias[0].horas] == [0, 10, 20]


def test_una_lista_de_horas_mas_corta_que_el_tiempo_no_corre_las_demas():
    p = payload_completo()
    p["hourly"]["precipitation_probability"] = [0]

    dias = service.interpretar(p)

    assert [h.prob_lluvia for h in dias[0].horas] == [0, None, None]
    assert [h.temperatura for h in dias[0].horas] == [14.2, 13.8, 13.5]


def test_el_codigo_del_tiempo_de_cada_hora_llega_a_su_hora():
    dias = service.interpretar(payload_completo())

    assert [(h.hora, h.descripcion) for h in dias[0].horas] == [
        (0, "Despejado"),
        (1, "Nublado"),
        (2, "Lluvia"),
    ]
    assert [h.descripcion for h in dias[1].horas] == ["Despejado", "Despejado"]


def test_una_hora_sin_codigo_queda_sin_descripcion_y_no_corre_las_demas():
    p = payload_completo()
    p["hourly"]["weather_code"][1] = None

    dias = service.interpretar(p)

    assert [h.descripcion for h in dias[0].horas] == ["Despejado", None, "Lluvia"], (
        "sin código no hay condición: `None`, no una cadena vacía"
    )
    assert [h.temperatura for h in dias[0].horas] == [14.2, 13.8, 13.5]


def test_un_payload_sin_codigo_por_hora_queda_sin_descripcion():
    p = payload_completo()
    del p["hourly"]["weather_code"]

    dias = service.interpretar(p)

    assert [h.descripcion for h in dias[0].horas] == [None, None, None], (
        "una caché anterior a pedir el código no inventa la condición"
    )
    assert [h.prob_lluvia for h in dias[0].horas] == [0, 10, 20]


# --- El cielo del fondo: la hora manda sobre el resumen del día -------------

def test_el_cielo_de_la_hora_manda_sobre_el_resumen_del_dia():
    """S4: el día dice «Despejado» y la hora actual, «Nublado». Manda la hora."""
    dias = service.interpretar(payload_completo())
    momento = datetime.fromisoformat(f"{dias[0].fecha}T01:00")

    fondo = service.cielo(dias, momento)

    assert dias[0].descripcion == "Despejado", "el resumen del día no cambió"
    assert fondo["estado"] == "nubes", "la condición de la hora es la que se pinta"
    assert fondo["noche"] is True, "la noche sigue mandando por encima"


def test_sin_dato_horario_el_cielo_se_cae_al_resumen_del_dia():
    """Una caché vieja no trae horas: se pinta el día, que es lo que había."""
    dias = service.interpretar(payload_falso())

    assert dias[0].horas == ()
    assert service.cielo(dias, datetime.fromisoformat(f"{dias[0].fecha}T12:00"))[
        "estado"
    ] == "sol"


def test_un_payload_viejo_sin_los_campos_nuevos_sigue_parseando():
    dias = service.interpretar(payload_falso())

    assert len(dias) == 7
    assert [d.prob_lluvia for d in dias] == [None] * 7, (
        "sin dato, no un cero que afirmaría que no llueve"
    )
    assert all(d.horas == () for d in dias)
    assert dias[4].lluvia_mm == 22.0, "los campos de siempre no cambian"


# --- Sol, UV, rachas, sensación, humedad -------------------------------------

def test_el_sol_el_uv_y_las_rachas_del_dia_llegan_a_cada_dia():
    dias = service.interpretar(payload_completo())
    fechas = payload_falso()["daily"]["time"]

    assert [d.amanecer for d in dias] == [f"{f}T07:52" for f in fechas]
    assert [d.atardecer for d in dias] == [f"{f}T18:14" for f in fechas]
    assert [d.uv_max for d in dias] == [4.5, 5.2, 3.1, 2.7, 6.4, 1.3, 4.9]
    assert [d.racha_kmh for d in dias] == [18.0, 22.4, 45.1, 52.6, 70.3, 11.2, 15.8]
    assert dias[4].racha_kmh == 70.3
    assert dias[4].viento_kmh == 40.2, "la racha no sustituye al viento sostenido"


def test_un_sol_un_uv_o_una_racha_nulos_quedan_sin_dato_y_no_corren_los_demas():
    p = payload_completo()
    p["daily"]["sunrise"][2] = None
    p["daily"]["sunset"][2] = None
    p["daily"]["uv_index_max"][3] = None
    p["daily"]["wind_gusts_10m_max"][3] = None

    dias = service.interpretar(p)

    assert dias[2].amanecer is None and dias[2].atardecer is None
    assert dias[2].uv_max == 3.1, "el nulo no corre el valor de al lado"
    assert dias[3].uv_max is None and dias[3].racha_kmh is None
    assert dias[4].uv_max == 6.4 and dias[4].racha_kmh == 70.3
    assert dias[3].amanecer == f"{dias[3].fecha}T07:52"


def test_las_horas_traen_sensacion_humedad_y_racha_en_su_sitio():
    dias = service.interpretar(payload_completo())

    assert [(h.hora, h.sensacion, h.humedad, h.racha_kmh) for h in dias[0].horas] == [
        (0, 13.6, 78, 8.4),
        (1, 12.9, 81, 9.1),
        (2, 12.4, 84, 10.3),
    ]
    assert [(h.hora, h.sensacion, h.humedad, h.racha_kmh) for h in dias[1].horas] == [
        (13, 22.1, 52, 26.5),
        (14, 23.8, 48, 28.9),
    ]


def test_una_sensacion_una_humedad_o_una_racha_nulas_no_desplazan_las_horas():
    p = payload_completo()
    p["hourly"]["apparent_temperature"][0] = None
    p["hourly"]["relative_humidity_2m"][1] = None
    p["hourly"]["wind_gusts_10m"][2] = None

    dias = service.interpretar(p)

    assert [(h.hora, h.sensacion, h.humedad, h.racha_kmh) for h in dias[0].horas] == [
        (0, None, 78, 8.4),
        (1, 12.9, None, 9.1),
        (2, 12.4, 84, None),
    ], "cada hora conserva su sitio: un nulo no corre las demás"
    assert [(h.temperatura, h.prob_lluvia) for h in dias[0].horas] == [
        (14.2, 0),
        (13.8, 10),
        (13.5, 20),
    ]


def test_una_lista_de_sensacion_mas_corta_no_corre_las_demas_horas():
    p = payload_completo()
    p["hourly"]["apparent_temperature"] = [13.6]
    p["hourly"]["relative_humidity_2m"] = [78]

    dias = service.interpretar(p)

    assert [h.sensacion for h in dias[0].horas] == [13.6, None, None]
    assert [h.humedad for h in dias[0].horas] == [78, None, None]
    assert [h.racha_kmh for h in dias[0].horas] == [8.4, 9.1, 10.3]


def test_un_payload_viejo_sin_sol_uv_rachas_sensacion_ni_humedad_sigue_parseando():
    dias = service.interpretar(payload_falso())

    assert len(dias) == 7
    assert [d.amanecer for d in dias] == [None] * 7, "sin dato, no una cadena vacía"
    assert [d.atardecer for d in dias] == [None] * 7
    assert [d.uv_max for d in dias] == [None] * 7, "sin dato, no un cero de UV"
    assert [d.racha_kmh for d in dias] == [None] * 7, "sin dato, no un cero de racha"
    assert dias[4].lluvia_mm == 22.0, "los campos de siempre no cambian"
    assert dias[4].viento_kmh == 40.2


def test_los_campos_de_siempre_siguen_igual_con_el_payload_nuevo():
    dias = service.interpretar(payload_completo())

    assert [d.fecha for d in dias] == payload_falso()["daily"]["time"]
    assert [d.llueve for d in dias] == [False, False, True, True, True, False, False]
    assert dias[0].descripcion == "Despejado"
    assert dias[0].dia_semana == service.DIAS[
        datetime.fromisoformat(dias[0].fecha).weekday()
    ]
    assert (dias[0].t_max, dias[0].t_min, dias[0].lluvia_mm, dias[0].viento_kmh) == (
        24.4,
        12.1,
        0.0,
        12.0,
    )


# --- Contrato de módulo (ADR 003) -------------------------------------------

def test_el_modulo_cumple_el_contrato(conn):
    m = Clima(lambda: nullcontext(conn))
    validar(m)
    assert m.clasificacion in ("private", "internal", "public")
    assert m.necesita_llm is False
    assert "prevision" in m.queries()


def test_el_modulo_expone_las_horas_y_la_probabilidad_por_dia(conn):
    m = Clima(lambda: nullcontext(conn))

    r = m.prevision(buscador=lambda lat, lon: payload_completo())

    dia = r["dias"][0]
    assert dia.prob_lluvia == 5
    assert [(h.hora, h.temperatura, h.prob_lluvia) for h in dia.horas] == [
        (0, 14.2, 0),
        (1, 13.8, 10),
        (2, 13.5, 20),
    ]


def test_el_modulo_expone_el_sol_el_uv_las_rachas_y_la_sensacion_por_hora(conn):
    m = Clima(lambda: nullcontext(conn))

    r = m.prevision(buscador=lambda lat, lon: payload_completo())

    dia = r["dias"][0]
    assert dia.amanecer == f"{dia.fecha}T07:52"
    assert dia.atardecer == f"{dia.fecha}T18:14"
    assert (dia.uv_max, dia.racha_kmh) == (4.5, 18.0)
    assert [
        (h.hora, h.sensacion, h.humedad, h.racha_kmh, h.lluvia_mm) for h in dia.horas
    ] == [
        (0, 13.6, 78, 8.4, 0.0),
        (1, 12.9, 81, 9.1, 0.4),
        (2, 12.4, 84, 10.3, 1.2),
    ]


def test_una_clasificacion_invalida_no_registra(conn):
    with pytest.raises(ValueError):
        ModuloBase(nombre="x", titulo="X", clasificacion="secreto")


def test_una_tabla_sin_prefijo_no_registra(conn):
    """Construir no es registrar: el prefijo lo exige `validar()` (T2, S2)."""
    m = ModuloBase(
        nombre="x", titulo="X", clasificacion="public",
        tablas=["CREATE TABLE otra (a INTEGER);"], prefijo_tablas="weather",
    )
    with pytest.raises(ValueError):
        validar(m)


def test_un_modulo_que_necesita_llm_sin_ruta_no_registra():
    class Malo(ModuloBase):
        pass

    with pytest.raises(ValueError):
        validar(Malo(nombre="x", titulo="X", clasificacion="public", necesita_llm=True))
