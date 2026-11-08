"""ATR de Wilder: rango verdadero suavizado sobre máximo, mínimo y cierre.

Los valores esperados están **calculados a mano** y escritos en el comentario de
cada test. No se copiaron de la salida de la implementación: si los dos
cambiaran juntos, el test no probaría nada.

Lo que se fija acá son las reglas: el rango verdadero usa los tres términos (y no
sólo `alto - bajo`), el suavizado es el de Wilder y no la media simple, `None`
cuando falta un dato o no alcanzan las sesiones —nunca una aproximación desde los
cierres— y `Decimal`, nunca `float`.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from modules.trading import indicadores as i


def d(*valores: str) -> tuple[Decimal, ...]:
    return tuple(Decimal(v) for v in valores)


# Cinco sesiones que dan rangos verdaderos 3, 3, 3 y 9.
#   sesión 1: alto 10, bajo 8,  cierre 9   (su rango no se usa: no hay cierre previo)
#   sesión 2: alto 12, bajo 9,  cierre 11  -> max(3, |12-9|, |9-9|)   = 3
#   sesión 3: alto 13, bajo 10, cierre 11  -> max(3, |13-11|, |10-11|) = 3
#   sesión 4: alto 14, bajo 11, cierre 13  -> max(3, |14-11|, |11-11|) = 3
#   sesión 5: alto 20, bajo 11, cierre 19  -> max(9, |20-13|, |11-13|) = 9
ALTOS = d("10", "12", "13", "14", "20")
BAJOS = d("8", "9", "10", "11", "11")
CIERRES = d("9", "11", "11", "13", "19")


# --- ATR de Wilder -----------------------------------------------------------

def test_atr_calculado_a_mano():
    # n = 3. Semilla = media simple de los tres primeros rangos = (3+3+3)/3 = 3
    # Después, suavizado de Wilder con el cuarto rango (9):
    #   (3 * 2 + 9) / 3 = 15 / 3 = 5
    assert i.atr(ALTOS, BAJOS, CIERRES, 3) == Decimal("5.0000")


def test_el_atr_suaviza_y_no_es_la_media_simple_de_los_rangos():
    # La media simple de 3, 3, 3 y 9 es 18/4 = 4,5. El ATR de Wilder da 5: el
    # test distingue las dos definiciones, que es justo lo que hay que fijar.
    assert i.atr(ALTOS, BAJOS, CIERRES, 3) == Decimal("5.0000")
    assert i.atr(ALTOS, BAJOS, CIERRES, 3) != Decimal("4.5000")


def test_el_rango_verdadero_usa_el_hueco_hacia_arriba():
    # n = 1: el ATR es el último rango verdadero, sin suavizado que lo tape.
    # Cierre previo 9; sesión: alto 20, bajo 15, cierre 19.
    #   max(20-15, |20-9|, |15-9|) = max(5, 11, 6) = 11
    assert i.atr(d("10", "20"), d("8", "15"), d("9", "19"), 1) == Decimal("11.0000")


def test_el_rango_verdadero_usa_el_hueco_hacia_abajo():
    # Cierre previo 30; sesión: alto 29, bajo 20, cierre 21.
    #   max(29-20, |29-30|, |20-30|) = max(9, 1, 10) = 10
    assert i.atr(d("31", "29"), d("29", "20"), d("30", "21"), 1) == Decimal("10.0000")


def test_el_rango_verdadero_usa_el_rango_de_la_sesion():
    # Cierre previo 10; sesión: alto 12, bajo 6, cierre 7.
    #   max(12-6, |12-10|, |6-10|) = max(6, 2, 4) = 6
    assert i.atr(d("11", "12"), d("9", "6"), d("10", "7"), 1) == Decimal("6.0000")


def test_atr_de_una_serie_plana_es_cero():
    # Sin rango y sin hueco el rango verdadero es 0 en cada sesión: el ATR es 0,
    # que es un valor calculado y no un «no alcanza».
    plana = tuple(Decimal("100") for _ in range(20))
    assert i.atr(plana, plana, plana, 14) == Decimal("0.0000")


# --- None cuando no se puede calcular ---------------------------------------

def test_atr_es_none_sin_maximos_ni_minimos():
    # El histórico que sólo guarda el cierre no da ATR. No se aproxima desde los
    # cierres: `None`, no una cifra inventada.
    assert i.atr(None, None, CIERRES, 3) is None


def test_atr_es_none_si_las_tres_series_no_tienen_el_mismo_largo():
    assert i.atr(ALTOS, BAJOS[:-1], CIERRES, 3) is None


def test_atr_es_none_si_no_alcanzan_las_sesiones():
    # Hacen falta n + 1 sesiones: el rango de la primera no existe.
    serie = tuple(Decimal("100") for _ in range(14))
    assert i.atr(serie, serie, serie, 14) is None


def test_justo_con_las_sesiones_que_hacen_falta_ya_devuelve_un_numero():
    serie = tuple(Decimal("100") for _ in range(15))
    assert i.atr(serie, serie, serie, 14) is not None


def test_atr_es_none_si_falta_un_maximo():
    altos = list(ALTOS)
    altos[2] = None
    assert i.atr(tuple(altos), BAJOS, CIERRES, 3) is None


def test_atr_es_none_si_falta_un_cierre():
    cierres = list(CIERRES)
    cierres[1] = None
    assert i.atr(ALTOS, BAJOS, tuple(cierres), 3) is None


def test_atr_es_none_si_falta_un_dato_en_la_primera_sesion():
    # Regla uniforme: un solo dato que falte en cualquiera de las tres series
    # deja el suavizado sin definir, aunque el máximo de la primera sesión no
    # entre en ningún rango verdadero.
    altos = list(ALTOS)
    altos[0] = None
    assert i.atr(tuple(altos), BAJOS, CIERRES, 3) is None


# --- Decimal, nunca float ----------------------------------------------------

def test_el_atr_es_decimal_y_no_float():
    valor = i.atr(ALTOS, BAJOS, CIERRES, 3)
    assert isinstance(valor, Decimal)
    assert not isinstance(valor, float)


def test_un_maximo_en_float_se_rechaza():
    # El helper `d()` convertiría el float a Decimal, así que la serie va cruda.
    with pytest.raises(i.ErrorIndicador, match="float"):
        i.atr((Decimal("10"), 20.0), d("8", "9"), d("9", "11"), 1)


def test_un_maximo_que_no_es_decimal_se_rechaza():
    with pytest.raises(i.ErrorIndicador, match="Decimal"):
        i.atr(("10", "20"), d("8", "9"), d("9", "11"), 1)


@pytest.mark.parametrize("ventana", [0, -1])
def test_una_ventana_no_positiva_falla(ventana):
    with pytest.raises(i.ErrorIndicador, match="mayor que cero"):
        i.atr(ALTOS, BAJOS, CIERRES, ventana)


def test_una_ventana_que_no_es_entero_falla():
    with pytest.raises(i.ErrorIndicador, match="entero"):
        i.atr(ALTOS, BAJOS, CIERRES, 3.0)


# --- indicadores(): el ATR entra en el informe -------------------------------

def test_el_atr_ya_no_esta_entre_los_no_calculables():
    # Dejó de ser un hueco declarado: ahora es un indicador más, con su `None`
    # cuando no hay máximo ni mínimo.
    assert "atr" not in i.NO_CALCULABLES


def test_indicadores_con_la_llamada_de_antes_sigue_funcionando():
    # La llamada de un argumento no cambia de forma: las mismas claves de
    # siempre más `atr`, con `None` porque no se le dio máximo ni mínimo.
    resultado = i.indicadores(CIERRES)
    assert set(resultado) == {
        "sma_20", "sma_50", "sma_200", "ema_20",
        "rsi_14", "macd", "bollinger", "atr",
    }
    assert resultado["atr"] is None


def test_indicadores_calcula_el_atr_cuando_le_dan_maximo_y_minimo():
    cierres = tuple(Decimal(100 + paso) for paso in range(20))
    maximos = tuple(Decimal(101 + paso) for paso in range(20))
    minimos = tuple(Decimal(99 + paso) for paso in range(20))
    # Con cierre previo c - 1: max(2, 2, 0) = 2 en cada sesión, así que el ATR es 2.
    assert i.indicadores(cierres, maximos, minimos)["atr"] == Decimal("2.0000")


def test_indicadores_no_inventa_el_atr_si_solo_le_dan_cierres():
    # Aunque alcancen las sesiones para el resto de indicadores, sin máximo ni
    # mínimo el ATR es `None`: no se aproxima desde los cierres.
    cierres = tuple(Decimal(100 + paso) for paso in range(40))
    assert i.indicadores(cierres)["atr"] is None
