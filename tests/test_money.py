"""Dinero de VictorIA: enteros en unidades menores y reparto por mayor resto.

Fija la regla de la auditoría §3.6: el dinero nunca es coma flotante, y un
reparto suma siempre el importe exacto.
"""

import random

import pytest

from core import money as m


# --- Lectura de importes -----------------------------------------------------

def test_un_entero_ya_son_centimos():
    assert m.a_centimos(1234) == 1234
    assert m.a_centimos(0) == 0
    assert m.a_centimos(-500) == -500


@pytest.mark.parametrize("texto,esperado", [
    ("12,34", 1234),
    ("12.34", 1234),
    ("12", 1200),
    ("0,05", 5),
    ("-7,5", -750),
    ("  3,10  ", 310),
])
def test_una_cadena_se_lee_como_importe(texto, esperado):
    assert m.a_centimos(texto) == esperado


def test_un_float_se_rechaza_porque_ya_perdio_precision():
    with pytest.raises(m.ErrorDinero, match="float"):
        m.a_centimos(12.34)


def test_un_booleano_se_rechaza():
    with pytest.raises(m.ErrorDinero):
        m.a_centimos(True)


def test_un_decimal_se_rechaza_para_no_mezclar_modelos():
    from decimal import Decimal
    with pytest.raises(m.ErrorDinero, match="Decimal"):
        m.a_centimos(Decimal("12.34"))


@pytest.mark.parametrize("texto", ["12,345", "doce", "", "1.234,56", "12,3,4"])
def test_un_importe_que_no_se_representa_falla(texto):
    with pytest.raises(m.ErrorDinero):
        m.a_centimos(texto)


# --- Escritura de importes ---------------------------------------------------

def test_formatear_en_euros():
    assert m.formatear(1234) == "12,34 €"
    assert m.formatear(5) == "0,05 €"
    assert m.formatear(-1234) == "-12,34 €"


def test_formatear_otra_moneda_usa_su_codigo():
    assert m.formatear(1000, "USD") == "10,00 USD"


def test_una_moneda_invalida_falla():
    with pytest.raises(m.ErrorDinero):
        m.formatear(100, "euros")


# --- Reparto -----------------------------------------------------------------

def test_el_reparto_suma_siempre_el_total():
    assert sum(m.repartir(1000, [1, 1, 1])) == 1000


def test_los_centimos_sobrantes_van_por_mayor_resto():
    # 10,00 € entre 3: 3,34 + 3,33 + 3,33. El céntimo sobrante va al primero
    # por empate de resto, y el empate se rompe por orden.
    assert m.repartir(1000, [1, 1, 1]) == [334, 333, 333]


def test_el_caso_de_la_auditoria_reparte_sin_sobras():
    # 120 € entre 4 son 30 € exactos para cada uno.
    assert m.repartir(12000, [1, 1, 1, 1]) == [3000, 3000, 3000, 3000]


def test_un_solo_miembro_se_lleva_todo():
    assert m.repartir(999, [1]) == [999]


def test_un_peso_cero_no_paga_nada():
    assert m.repartir(1000, [1, 0, 1]) == [500, 0, 500]


def test_los_pesos_desiguales_reparten_en_proporcion():
    assert m.repartir(100, [1, 1, 2]) == [25, 25, 50]


def test_un_total_negativo_se_reparte_con_su_signo():
    assert m.repartir(-1000, [1, 1, 1]) == [-334, -333, -333]
    assert sum(m.repartir(-1000, [1, 1, 1])) == -1000


def test_un_total_cero_no_deja_centimos():
    assert m.repartir(0, [1, 1, 1]) == [0, 0, 0]


@pytest.mark.parametrize("pesos", [[], [0, 0], [-1, 2]])
def test_unos_pesos_imposibles_fallan(pesos):
    with pytest.raises(m.ErrorDinero):
        m.repartir(100, pesos)


# --- Propiedades -------------------------------------------------------------

def test_propiedad_el_reparto_suma_el_total_y_no_se_desvia():
    """Para cualquier total y pesos: suma exacta y desvío menor que un céntimo."""
    rng = random.Random(20261107)
    for _ in range(500):
        total = rng.randint(-500_000, 500_000)
        pesos = [rng.randint(0, 9) for _ in range(rng.randint(1, 6))]
        if sum(pesos) == 0:
            continue

        partes = m.repartir(total, pesos)

        assert len(partes) == len(pesos)
        assert sum(partes) == total, (total, pesos, partes)
        suma_pesos = sum(pesos)
        for parte, peso in zip(partes, pesos):
            exacto = total * peso / suma_pesos
            assert abs(parte - exacto) < 1, (total, pesos, partes, exacto)
        assert all(p == 0 for p, peso in zip(partes, pesos) if peso == 0)


def test_propiedad_repartir_igual_es_repartir_con_pesos_unos():
    rng = random.Random(7)
    for _ in range(200):
        total = rng.randint(-100_000, 100_000)
        n = rng.randint(1, 8)
        assert m.repartir(total, [1] * n) == m.repartir_igual(total, n)
