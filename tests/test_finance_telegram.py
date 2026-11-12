"""Telegram de Finance: `/gasto` registra y confirma lo mínimo (S8).

S8: «Para Finance: registrar gastos por Telegram, con respuestas limitadas a
confirmaciones mínimas. Saldos, historiales y detalles se quedan en la web hasta
que se apruebe expresamente su exposición por el bot.»

Por eso casi todos los tests comparan la respuesta **entera**: si alguien añade
un saldo, un total o una lista de cuentas a la confirmación, estos tests fallan.

Ninguno habla con la API de Telegram ni con la base real: se llama al manejador
con un mensaje y una conexión en memoria, y al despacho del script con la función
pura que decide a quién va cada mensaje.
"""

import sqlite3
from datetime import date

import pytest

from modules.finance import service as s
from modules.finance import telegram as tg
from core import telegram as t1_telegram


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    for ddl in s.TABLAS:
        c.execute(ddl)
    yield c
    c.close()


@pytest.fixture
def cuenta(conn):
    return s.crear_cuenta(conn, "Nómina")


@pytest.fixture(autouse=True)
def sin_variable_de_cuenta(monkeypatch):
    """El entorno de la máquina no debe decidir el resultado de los tests."""
    monkeypatch.delenv(tg.VARIABLE_CUENTA, raising=False)


# --- Registro ----------------------------------------------------------------

def test_un_gasto_sin_categoria_registra_y_confirma_el_importe(conn, cuenta):
    respuesta = tg.manejar(conn, "/gasto 12,34", update_id=1)

    assert respuesta == "registrado: 12,34 €"
    (movimiento,) = s.transacciones(conn)
    assert movimiento.tipo == "gasto"
    assert movimiento.importe == 1234
    assert movimiento.categoria_id is None
    assert movimiento.nota == ""
    assert movimiento.cuenta_id == cuenta
    assert movimiento.fecha == date.today().isoformat()


def test_la_categoria_se_aplica_por_nombre(conn, cuenta):
    comida = s.crear_categoria(conn, "Comida", "gasto")

    respuesta = tg.manejar(conn, "/gasto 12,34 Comida", update_id=2)

    assert respuesta == "registrado: 12,34 € — Comida"
    (movimiento,) = s.transacciones(conn)
    assert movimiento.categoria_id == comida


def test_la_nota_se_guarda(conn, cuenta):
    comida = s.crear_categoria(conn, "Comida", "gasto")

    respuesta = tg.manejar(conn, "/gasto 12,34 Comida café con Ana", update_id=3)

    assert respuesta == "registrado: 12,34 € — Comida"
    (movimiento,) = s.transacciones(conn)
    assert movimiento.categoria_id == comida
    assert movimiento.nota == "café con Ana"


def test_una_categoria_de_varias_palabras_se_reconoce_entera(conn, cuenta):
    fuera = s.crear_categoria(conn, "Comida fuera", "gasto")

    respuesta = tg.manejar(conn, "/gasto 30 Comida fuera menú", update_id=4)

    assert respuesta == "registrado: 30,00 € — Comida fuera"
    (movimiento,) = s.transacciones(conn)
    assert movimiento.categoria_id == fuera
    assert movimiento.nota == "menú"


def test_la_categoria_no_distingue_mayusculas_ni_acentos(conn, cuenta):
    comida = s.crear_categoria(conn, "Comida", "gasto")

    respuesta = tg.manejar(conn, "/gasto 5 comida", update_id=5)

    assert respuesta == "registrado: 5,00 € — Comida"
    (movimiento,) = s.transacciones(conn)
    assert movimiento.categoria_id == comida


def test_una_categoria_desconocida_no_registra_nada_y_lo_dice(conn, cuenta):
    s.crear_categoria(conn, "Comida", "gasto")

    respuesta = tg.manejar(conn, "/gasto 12,34 Transporte", update_id=6)

    assert respuesta == "no existe la categoría «Transporte». Se crea en la web"
    assert s.transacciones(conn) == []


def test_un_importe_invalido_no_registra_y_responde_el_error_de_dominio(conn, cuenta):
    respuesta = tg.manejar(conn, "/gasto doce", update_id=7)

    assert respuesta == "importe no válido: 'doce'. Se espera algo como '12,34' o 1234"
    assert s.transacciones(conn) == []


def test_un_gasto_de_importe_negativo_no_se_registra(conn, cuenta):
    respuesta = tg.manejar(conn, "/gasto -5", update_id=8)

    assert respuesta == "el importe tiene que ser mayor que cero, no -500"
    assert s.transacciones(conn) == []


def test_un_gasto_sin_importe_explica_el_uso(conn, cuenta):
    respuesta = tg.manejar(conn, "/gasto", update_id=9)

    assert respuesta == tg.USO
    assert s.transacciones(conn) == []


# --- Idempotencia ------------------------------------------------------------

def test_el_mismo_update_id_registra_un_solo_gasto(conn, cuenta):
    primera = tg.manejar(conn, "/gasto 12,34", update_id=7)
    segunda = tg.manejar(conn, "/gasto 12,34", update_id=7)

    assert primera == "registrado: 12,34 €"
    assert segunda == "ya estaba registrado"
    assert len(s.transacciones(conn)) == 1


def test_dos_update_id_distintos_son_dos_gastos(conn, cuenta):
    tg.manejar(conn, "/gasto 1,50", update_id=10)
    tg.manejar(conn, "/gasto 1,50", update_id=11)

    assert len(s.transacciones(conn)) == 2


# --- Qué cuenta --------------------------------------------------------------

def test_varias_cuentas_sin_variable_no_registran_y_explican(conn):
    s.crear_cuenta(conn, "Nómina")
    s.crear_cuenta(conn, "Ahorro")

    respuesta = tg.manejar(conn, "/gasto 12,34", update_id=12)

    assert tg.VARIABLE_CUENTA in respuesta
    assert s.transacciones(conn) == []


def test_varias_cuentas_con_la_variable_usan_la_que_dice(conn, monkeypatch):
    s.crear_cuenta(conn, "Nómina")
    ahorro = s.crear_cuenta(conn, "Ahorro")
    monkeypatch.setenv(tg.VARIABLE_CUENTA, "Ahorro")

    respuesta = tg.manejar(conn, "/gasto 12,34", update_id=13)

    assert respuesta == "registrado: 12,34 €"
    (movimiento,) = s.transacciones(conn)
    assert movimiento.cuenta_id == ahorro


def test_una_variable_que_no_nombra_ninguna_cuenta_no_registra(conn, monkeypatch):
    s.crear_cuenta(conn, "Nómina")
    s.crear_cuenta(conn, "Ahorro")
    monkeypatch.setenv(tg.VARIABLE_CUENTA, "Cripto")

    respuesta = tg.manejar(conn, "/gasto 12,34", update_id=14)

    assert "Cripto" in respuesta
    assert s.transacciones(conn) == []


def test_sin_ninguna_cuenta_no_registra_y_lo_dice(conn):
    respuesta = tg.manejar(conn, "/gasto 12,34", update_id=15)

    assert "cuenta" in respuesta
    assert s.transacciones(conn) == []


# --- S8: sólo se registra, nada de agregados ---------------------------------

def test_cada_confirmacion_es_una_sola_linea_sin_agregados(conn, cuenta):
    tg.manejar(conn, "/gasto 10", update_id=16)

    respuesta = tg.manejar(conn, "/gasto 12,34", update_id=17)

    assert respuesta == "registrado: 12,34 €"
    assert "\n" not in respuesta
    assert "saldo" not in respuesta.lower()
    assert "total" not in respuesta.lower()


# --- Despacho: Finance o captura ---------------------------------------------

def test_un_mensaje_que_no_es_gasto_no_lo_atiende_finance(conn, cuenta):
    assert tg.manejar(conn, "/libro Rayuela", update_id=18) is None
    assert tg.manejar(conn, "hola", update_id=19) is None
    assert s.transacciones(conn) == []


def test_el_comando_gasto_no_choca_con_los_de_captura():
    from modules.capture import service as cap

    assert cap.es_comando("/gasto 12,34") is False
    assert tg.es_gasto("/gasto 12,34") is True
    assert tg.es_gasto("/gastos 12,34") is False


def test_el_envio_manda_los_gastos_a_finance_y_lo_demas_a_captura():
    assert t1_telegram.destino_de("/gasto 12,34") == "finance"
    assert t1_telegram.destino_de("/libro Rayuela") == "captura"
    assert t1_telegram.destino_de("hola") == "captura"


# --- Contrato del módulo -----------------------------------------------------

def test_el_modulo_expone_el_comando_bajo_la_clave_gasto(conn, cuenta):
    from modules.finance.module import Finance

    modulo = Finance(lambda: conn)

    gasto = modulo.commands()["gasto"]
    assert gasto("/gasto 12,34", update_id=20) == "registrado: 12,34 €"
    assert len(s.transacciones(conn)) == 1


# --- /debe: deudas personales (S12) ------------------------------------------
#
# Una deuda personal es un préstamo, no un gasto compartido: no hay grupo ni
# reparto y no hace falta ninguna cuenta. El adaptador sólo apunta y confirma.

def test_el_debe_sin_concepto_confirma_solo_el_importe(conn):
    respuesta = tg.manejar_debe(conn, "/debe Abraham 7,5", update_id=21)

    assert respuesta == "apuntado: Abraham te debe 7,50 €"
    (deuda,) = s.deudas(conn)
    assert deuda.concepto == ""


def test_el_concepto_libre_conserva_las_palabras(conn):
    tg.manejar_debe(conn, "/debe Abraham 7,5 cena del sábado", update_id=22)

    assert s.deudas(conn)[0].concepto == "cena del sábado"


def test_dos_update_id_distintos_son_dos_deudas(conn):
    tg.manejar_debe(conn, "/debe Abraham 7,5 Tabanco", update_id=23)
    tg.manejar_debe(conn, "/debe Abraham 7,5 Tabanco", update_id=24)

    assert len(s.deudas(conn)) == 2


def test_un_importe_invalido_no_apunta_nada_y_responde_el_error(conn):
    respuesta = tg.manejar_debe(conn, "/debe Abraham siete", update_id=25)

    assert respuesta == "importe no válido: 'siete'. Se espera algo como '12,34' o 1234"
    assert s.deudas(conn) == []


def test_un_importe_negativo_no_se_apunta(conn):
    respuesta = tg.manejar_debe(conn, "/debe Abraham -5", update_id=26)

    assert respuesta == "el importe tiene que ser mayor que cero, no -500"
    assert s.deudas(conn) == []


def test_un_debe_sin_importe_explica_el_uso(conn):
    respuesta = tg.manejar_debe(conn, "/debe Abraham", update_id=27)

    assert respuesta == tg.USO_DEBE
    assert s.deudas(conn) == []


def test_el_debe_no_lo_atiende_el_manejador_de_gasto(conn):
    assert tg.es_gasto("/debe Abraham 7,5") is False
    assert tg.manejar(conn, "/debe Abraham 7,5", update_id=28) is None
    assert s.deudas(conn) == []
    assert s.transacciones(conn) == []


def test_un_mensaje_que_no_es_debe_no_lo_atiende_el_debe(conn):
    assert tg.manejar_debe(conn, "/gasto 12,34", update_id=29) is None
    assert tg.manejar_debe(conn, "hola", update_id=30) is None
    assert s.deudas(conn) == []


def test_el_comando_debe_no_choca_con_los_de_captura():
    from modules.capture import service as cap

    assert cap.es_comando("/debe Abraham 7,5") is False
    assert tg.es_debe("/debe Abraham 7,5") is True
    assert tg.es_debe("/debes Abraham 7,5") is False


def test_el_envio_manda_los_debe_a_finance():
    assert t1_telegram.destino_de("/debe Abraham 7,5 Tabanco") == "finance"
    assert t1_telegram.destino_de("/gasto 12,34") == "finance"
    assert t1_telegram.destino_de("/libro Rayuela") == "captura"
    assert t1_telegram.destino_de("hola") == "captura"


def test_el_modulo_expone_el_comando_bajo_la_clave_debe(conn):
    from modules.finance.module import Finance

    modulo = Finance(lambda: conn)

    debe = modulo.commands()["debe"]
    assert debe("/debe Abraham 7,5 Tabanco", update_id=31) == (
        "apuntado: Abraham te debe 7,50 € — Tabanco"
    )
    assert len(s.deudas(conn)) == 1
