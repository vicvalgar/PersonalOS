"""Indicadores técnicos: aritmética pura sobre una serie de cierres.

Los valores esperados están **calculados a mano** sobre series cortas y están
escritos en el comentario de cada test. No se copiaron de la salida de la
implementación: si los dos cambiaran juntos, el test no probaría nada.

Lo que se fija acá son las reglas, no el camino feliz: `Decimal` y no `float`,
`None` cuando no alcanza (nunca cero, nunca «con lo que había»), las
definiciones estándar (RSI de Wilder, EMA sembrada con la SMA, Bollinger de
población) y que la resta del MACD cuadre con lo que se muestra.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from modules.trading import indicadores as i

# 40 cierres de 100 a 139: alcanza para todo, incluido el MACD (34).
SERIE_LARGA = tuple(Decimal(100 + paso) for paso in range(40))


def d(*valores: str) -> tuple[Decimal, ...]:
    return tuple(Decimal(v) for v in valores)


# --- SMA ---------------------------------------------------------------------

def test_sma_de_cuatro_cierres():
    # (12 + 13 + 14 + 15) / 4 = 54 / 4 = 13,5
    assert i.sma(d("10", "11", "12", "13", "14", "15"), 4) == Decimal("13.5")


def test_sma_usa_los_ultimos_cierres_no_los_primeros():
    # La ventana es la cola de la serie: (100 + 100 + 100) / 3 = 100
    assert i.sma(d("1", "2", "3", "100", "100", "100"), 3) == Decimal("100")


def test_sma_200_sobre_65_cierres_no_alcanza():
    # 65 < 200: None, no la media de los 65 que hay.
    serie = tuple(Decimal(100 + paso) for paso in range(65))
    assert i.sma(serie, 200) is None


# --- EMA ---------------------------------------------------------------------

def test_ema_sembrada_con_la_sma_de_los_primeros_n():
    # n = 4, k = 2 / (4 + 1) = 0,4
    # semilla = (10 + 11 + 12 + 13) / 4 = 11,5
    # cierre 20: 20 * 0,4 + 11,5 * 0,6 = 8 + 6,9 = 14,9
    assert i.ema(d("10", "11", "12", "13", "20"), 4) == Decimal("14.9")


def test_ema_sobre_serie_plana_es_ese_mismo_valor():
    # 100 * 0,4 + 100 * 0,6 = 100 en cada paso.
    assert i.ema(tuple(Decimal("100") for _ in range(10)), 4) == Decimal("100")


# --- RSI de Wilder -----------------------------------------------------------

def test_rsi_de_una_serie_que_solo_sube_es_100():
    # Variaciones +1, +1, +1, +1, +1: sin pérdidas, RS infinito, RSI 100.
    assert i.rsi(d("10", "11", "12", "13", "14", "15"), 3) == Decimal("100")


def test_rsi_de_una_serie_que_solo_baja_es_0():
    # Variaciones -1, -1, -1, -1, -1: sin ganancias, RS 0, RSI 0.
    assert i.rsi(d("15", "14", "13", "12", "11", "10"), 3) == Decimal("0")


def test_rsi_en_el_rango_medio():
    # n = 3 sobre 10, 11, 10, 12: variaciones +1, -1, +2
    # media_ganancia = (1 + 0 + 2) / 3 = 1
    # media_perdida  = (0 + 1 + 0) / 3 = 1/3
    # RS = 1 / (1/3) = 3  ->  RSI = 100 - 100 / 4 = 75
    assert i.rsi(d("10", "11", "10", "12"), 3) == Decimal("75")


def test_rsi_de_wilder_suaviza_las_medias():
    # n = 3 sobre 10, 11, 10, 12, 11: variaciones +1, -1, +2, -1
    # semilla: ganancia 1, pérdida 1/3
    # suavizado con la última variación (-1):
    #   ganancia = (1 * 2 + 0) / 3 = 2/3
    #   pérdida  = (1/3 * 2 + 1) / 3 = 5/9
    # RS = (2/3) / (5/9) = 6/5 = 1,2
    # RSI = 100 - 100 / 2,2 = 54,545454...  ->  54,5455
    #
    # Con la media simple en vez de la de Wilder saldría 60: el test distingue
    # las dos definiciones, que es justo lo que hay que fijar.
    assert i.rsi(d("10", "11", "10", "12", "11"), 3) == Decimal("54.5455")


def test_rsi_de_una_serie_plana_es_el_neutro():
    # Sin ganancias ni pérdidas el cociente es 0/0: no está definido y se
    # devuelve 50, la convención documentada.
    assert i.rsi(tuple(Decimal("100") for _ in range(20)), 3) == Decimal("50")


# --- MACD --------------------------------------------------------------------

def test_macd_devuelve_las_tres_claves():
    resultado = i.macd(SERIE_LARGA)
    assert resultado is not None
    assert set(resultado) == {"macd", "senal", "histograma"}


def test_el_histograma_es_la_linea_menos_la_senal():
    resultado = i.macd(SERIE_LARGA)
    assert resultado["histograma"] == resultado["macd"] - resultado["senal"]


def test_macd_de_una_serie_plana_es_cero():
    # Todas las EMA valen 100, así que la línea es 0 en cada punto y su EMA
    # también: 0 - 0 = 0.
    resultado = i.macd(tuple(Decimal("100") for _ in range(40)))
    assert resultado == {
        "macd": Decimal("0"),
        "senal": Decimal("0"),
        "histograma": Decimal("0"),
    }


def test_macd_de_una_rampa_lineal_es_la_mitad_de_la_diferencia_de_ventanas():
    # Sobre una rampa de pendiente 1 la EMA queda exactamente (n - 1) / 2 por
    # debajo del cierre: la SMA de los primeros n ya cae en ese punto fijo, así
    # que la recursión no se despega nunca.
    #   EMA(12) = cierre - 11/2 = cierre - 5,5
    #   EMA(26) = cierre - 25/2 = cierre - 12,5
    #   línea = 12,5 - 5,5 = 7, constante
    # La señal es la EMA de una línea constante, o sea 7, y el histograma 0.
    assert i.macd(SERIE_LARGA) == {
        "macd": Decimal("7"),
        "senal": Decimal("7"),
        "histograma": Decimal("0"),
    }


def test_macd_de_una_serie_que_acelera_tiene_histograma_positivo():
    # Con cierres convexos (100 + paso^2) la línea MACD sube, así que la señal
    # —su EMA— va por detrás y el histograma queda por encima de cero.
    convexa = tuple(Decimal(100 + paso * paso) for paso in range(40))
    resultado = i.macd(convexa)
    assert resultado["macd"] > 0
    assert resultado["histograma"] > 0


# --- Bollinger ---------------------------------------------------------------

def test_la_banda_central_es_la_sma():
    serie = tuple(Decimal(100 + paso) for paso in range(25))
    assert i.bollinger(serie, 20)["media"] == i.sma(serie, 20)


def test_bollinger_calculado_a_mano():
    # n = 4 sobre 10, 12, 14, 16
    # media = 52 / 4 = 13
    # varianza de población = (9 + 1 + 1 + 9) / 4 = 5
    # desviación = raíz(5) = 2,2360679...
    # bandas = 13 ± 2 * 2,2360679... = 13 ± 4,4721359...
    bandas = i.bollinger(d("10", "12", "14", "16"), 4)
    assert bandas == {
        "media": Decimal("13"),
        "superior": Decimal("17.4721"),
        "inferior": Decimal("8.5279"),
        "desviacion": Decimal("2.2361"),
    }


def test_las_bandas_son_simetricas_alrededor_de_la_media():
    bandas = i.bollinger(d("10", "12", "14", "16"), 4)
    assert bandas["superior"] - bandas["media"] == bandas["media"] - bandas["inferior"]


def test_bollinger_sobre_serie_plana_no_tiene_ancho():
    bandas = i.bollinger(tuple(Decimal("100") for _ in range(20)), 20)
    assert bandas["superior"] == bandas["inferior"] == bandas["media"]


# --- None cuando no alcanza --------------------------------------------------

@pytest.mark.parametrize("funcion,largo,esperado", [
    (lambda s: i.sma(s, 5), 4, None),
    (lambda s: i.ema(s, 5), 4, None),
    (lambda s: i.rsi(s, 14), 14, None),      # hacen falta 15: n variaciones
    (lambda s: i.macd(s), 33, None),         # 26 + 9 - 1
    (lambda s: i.bollinger(s, 20), 19, None),
])
def test_none_cuando_la_serie_es_mas_corta_que_la_ventana(funcion, largo, esperado):
    serie = tuple(Decimal(100 + paso) for paso in range(largo))
    assert funcion(serie) is esperado


@pytest.mark.parametrize("funcion,largo", [
    (lambda s: i.sma(s, 5), 5),
    (lambda s: i.ema(s, 5), 5),
    (lambda s: i.rsi(s, 14), 15),
    (lambda s: i.macd(s), 34),
    (lambda s: i.bollinger(s, 20), 20),
])
def test_justo_con_la_ventana_ya_devuelve_un_numero(funcion, largo):
    # El borde exacto: un cierre menos es None, el que hace falta ya calcula.
    serie = tuple(Decimal(100 + paso) for paso in range(largo))
    assert funcion(serie) is not None


# --- indicadores -------------------------------------------------------------

def test_indicadores_con_una_serie_corta_devuelve_todo_none_y_no_falla():
    resultado = i.indicadores(d("10"))
    assert resultado == {
        "sma_20": None,
        "sma_50": None,
        "sma_200": None,
        "ema_20": None,
        "rsi_14": None,
        "macd": None,
        "bollinger": None,
        "atr": None,
    }


def test_indicadores_no_devuelve_none_donde_si_alcanza():
    # 25 cierres: alcanza para 20 (SMA, EMA, Bollinger) y para el RSI de 14,
    # no para 50, 200 ni el MACD.
    serie = tuple(Decimal(100 + paso) for paso in range(25))
    resultado = i.indicadores(serie)
    assert resultado["sma_20"] is not None
    assert resultado["ema_20"] is not None
    assert resultado["rsi_14"] is not None
    assert resultado["bollinger"] is not None
    assert resultado["sma_50"] is None
    assert resultado["sma_200"] is None
    assert resultado["macd"] is None


def test_el_atr_no_se_inventa():
    # El ATR necesita máximo y mínimo de cada sesión. Sin ellos no se aproxima
    # desde los cierres: `None`, nunca una cifra inventada. Con ellos, se calcula.
    assert i.indicadores(SERIE_LARGA)["atr"] is None

    maximos = tuple(Decimal(101 + paso) for paso in range(40))
    minimos = tuple(Decimal(99 + paso) for paso in range(40))
    # Rango verdadero de cada sesión, con cierre previo c - 1:
    #   max(alto - bajo, |alto - (c-1)|, |bajo - (c-1)|) = max(2, 2, 0) = 2
    # Todos los rangos son 2, así que el ATR es 2.
    assert i.indicadores(SERIE_LARGA, maximos, minimos)["atr"] == Decimal("2.0000")


# --- Decimal, nunca float ----------------------------------------------------

def test_ningun_valor_devuelto_es_float():
    resultados = [
        i.sma(SERIE_LARGA, 20),
        i.ema(SERIE_LARGA, 20),
        i.rsi(SERIE_LARGA),
        i.macd(SERIE_LARGA),
        i.bollinger(SERIE_LARGA),
    ]
    valores = [
        valor
        for resultado in resultados
        for valor in (resultado.values() if isinstance(resultado, dict) else [resultado])
    ]
    assert len(valores) == 10  # 1 + 1 + 1 + 3 del MACD + 4 de Bollinger
    for valor in valores:
        assert isinstance(valor, Decimal), valor
        assert not isinstance(valor, float), valor


def test_indicadores_devuelve_decimales_no_floats():
    resultado = i.indicadores(SERIE_LARGA)
    assert isinstance(resultado["sma_20"], Decimal)
    assert isinstance(resultado["rsi_14"], Decimal)
    assert isinstance(resultado["macd"]["histograma"], Decimal)
    assert isinstance(resultado["bollinger"]["desviacion"], Decimal)


def test_un_cierre_en_float_se_rechaza():
    with pytest.raises(i.ErrorIndicador, match="float"):
        i.sma([Decimal("10"), 11.0], 2)


def test_un_cierre_que_no_es_decimal_se_rechaza():
    with pytest.raises(i.ErrorIndicador, match="Decimal"):
        i.sma(["10", "11"], 2)


@pytest.mark.parametrize("ventana", [0, -1])
def test_una_ventana_no_positiva_falla(ventana):
    with pytest.raises(i.ErrorIndicador, match="mayor que cero"):
        i.sma(SERIE_LARGA, ventana)


def test_una_ventana_que_no_es_entero_falla():
    with pytest.raises(i.ErrorIndicador, match="entero"):
        i.rsi(SERIE_LARGA, 14.0)


def test_unas_desviaciones_en_float_se_rechazan():
    with pytest.raises(i.ErrorIndicador, match="Decimal"):
        i.bollinger(SERIE_LARGA, 20, 2.0)
