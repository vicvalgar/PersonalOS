"""Deudas personales: un préstamo, no un gasto compartido (S12, S13, S14).

S12: «Una deuda personal es un préstamo, no un gasto compartido». Yo pagué por
otra persona y ella me debe el importe entero: no hay grupo, no hay reparto y yo
no tengo parte.

S13: quitar y saldar son acciones distintas y ninguna borra historia.

S14: la deuda no toca el reparto. Los tests de acá comprueban que las tablas del
gasto compartido siguen vacías después de apuntar, saldar y quitar deudas.

Ninguno habla con Telegram ni con la base real: conexión en memoria y un string.
"""

import sqlite3
from datetime import date

import pytest

from modules.finance import service as s
from modules.finance import telegram as tg


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    for ddl in s.TABLAS:
        c.execute(ddl)
    yield c
    c.close()


# --- Apuntar y listar --------------------------------------------------------

def test_una_deuda_apuntada_aparece_en_la_lista(conn):
    ident = s.crear_deuda(conn, "Abraham", "Tabanco", "7,5", fecha="2026-11-07")

    (deuda,) = s.deudas(conn)
    assert deuda.id == ident
    assert deuda.persona == "Abraham"
    assert deuda.concepto == "Tabanco"
    assert deuda.importe == 750, "el importe se guarda en unidades menores (S1)"
    assert deuda.moneda == "EUR"
    assert deuda.fecha == "2026-11-07"
    assert deuda.saldada_at is None


def test_la_fecha_por_defecto_es_hoy(conn):
    s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")

    assert s.deudas(conn)[0].fecha == date.today().isoformat()


def test_el_concepto_puede_estar_vacio(conn):
    s.crear_deuda(conn, "Abraham", "", "7,5")

    assert s.deudas(conn)[0].concepto == ""


def test_las_deudas_se_ordenan_por_persona_y_fecha(conn):
    s.crear_deuda(conn, "Marta", "Taxi", "3", fecha="2026-11-01")
    s.crear_deuda(conn, "Abraham", "Cena", "12", fecha="2026-11-05")
    s.crear_deuda(conn, "Abraham", "Tabanco", "7,5", fecha="2026-11-02")

    assert [(d.persona, d.fecha) for d in s.deudas(conn)] == [
        ("Abraham", "2026-11-02"),
        ("Abraham", "2026-11-05"),
        ("Marta", "2026-11-01"),
    ]


def test_deudas_de_devuelve_solo_las_pendientes_de_esa_persona(conn):
    s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")
    saldada = s.crear_deuda(conn, "Abraham", "Cena", "12")
    s.crear_deuda(conn, "Marta", "Taxi", "3")
    s.saldar_deuda(conn, saldada)

    (deuda,) = s.deudas_de(conn, "Abraham")
    assert deuda.concepto == "Tabanco"


# --- Agregados por persona ---------------------------------------------------

def test_los_deudores_agrupan_por_persona_con_su_total(conn):
    s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")
    s.crear_deuda(conn, "Abraham", "Cena", "12")
    s.crear_deuda(conn, "Marta", "Taxi", "3")

    assert [(d.persona, d.total, d.cuantas) for d in s.deudores(conn)] == [
        ("Abraham", 1950, 2),
        ("Marta", 300, 1),
    ], "ordenado por total descendente"


def test_una_deuda_saldada_no_cuenta_para_el_deudor(conn):
    s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")
    saldada = s.crear_deuda(conn, "Abraham", "Cena", "12")
    s.saldar_deuda(conn, saldada)

    (deudor,) = s.deudores(conn)
    assert (deudor.total, deudor.cuantas) == (750, 1)


def test_una_deuda_quitada_no_cuenta_para_el_deudor(conn):
    s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")
    quitada = s.crear_deuda(conn, "Abraham", "Cena", "12")
    s.borrar_deuda(conn, quitada)

    (deudor,) = s.deudores(conn)
    assert (deudor.total, deudor.cuantas) == (750, 1)


def test_dos_monedas_no_se_suman_en_total_por_cobrar(conn):
    s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")
    s.crear_deuda(conn, "Marta", "Taxi", "10", moneda="USD")

    assert s.total_por_cobrar(conn) == {"EUR": 750, "USD": 1000}


def test_un_deudor_con_dos_monedas_aparece_en_dos_lineas(conn):
    """Sumar 7,50 EUR con 10 USD daría un número que no es dinero de nadie."""
    s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")
    s.crear_deuda(conn, "Abraham", "Hotel", "10", moneda="USD")

    assert {(d.persona, d.moneda, d.total) for d in s.deudores(conn)} == {
        ("Abraham", "EUR", 750),
        ("Abraham", "USD", 1000),
    }


def test_sin_deudas_no_hay_nada_que_cobrar(conn):
    assert s.total_por_cobrar(conn) == {}
    assert s.deudores(conn) == []


# --- Saldar y quitar son cosas distintas (S13) -------------------------------

def test_saldar_la_saca_de_pendientes_y_la_deja_en_el_historial(conn):
    ident = s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")

    assert s.saldar_deuda(conn, ident) is True

    assert s.deudas(conn) == [], "una deuda saldada ya no está pendiente"
    (saldada,) = s.deudas(conn, incluir_saldadas=True)
    assert saldada.id == ident
    assert saldada.saldada_at is not None
    assert s.total_por_cobrar(conn) == {}


def test_quitar_la_esconde_sin_borrar_la_fila(conn):
    ident = s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")

    assert s.borrar_deuda(conn, ident) is True

    assert s.deudas(conn) == []
    assert s.deudas(conn, incluir_saldadas=True) == []
    fila = conn.execute(
        "SELECT deleted_at, rev FROM finance_deuda WHERE id=?", (ident,)
    ).fetchone()
    assert fila["deleted_at"] is not None, "quitar marca deleted_at, no borra"
    assert fila["rev"] == 2


def test_saldar_dos_veces_devuelve_false(conn):
    ident = s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")

    assert s.saldar_deuda(conn, ident) is True
    assert s.saldar_deuda(conn, ident) is False

    fila = conn.execute(
        "SELECT saldada_at, rev FROM finance_deuda WHERE id=?", (ident,)
    ).fetchone()
    assert fila["saldada_at"] is not None
    assert fila["rev"] == 2, "el segundo intento no puede dejar rastro"


def test_quitar_dos_veces_devuelve_false(conn):
    ident = s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")

    assert s.borrar_deuda(conn, ident) is True
    assert s.borrar_deuda(conn, ident) is False

    fila = conn.execute(
        "SELECT rev FROM finance_deuda WHERE id=?", (ident,)
    ).fetchone()
    assert fila["rev"] == 2


def test_una_deuda_quitada_no_se_puede_saldar(conn):
    ident = s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")
    s.borrar_deuda(conn, ident)

    assert s.saldar_deuda(conn, ident) is False


def test_una_deuda_que_no_existe_no_se_salda_ni_se_quita(conn):
    assert s.saldar_deuda(conn, "no-existe") is False
    assert s.borrar_deuda(conn, "no-existe") is False


# --- Validación --------------------------------------------------------------

def test_una_persona_vacia_se_rechaza(conn):
    with pytest.raises(s.ErrorFinanzas, match="persona"):
        s.crear_deuda(conn, "   ", "Tabanco", "7,5")
    assert s.deudas(conn) == []


def test_un_importe_no_positivo_se_rechaza(conn):
    with pytest.raises(s.ErrorFinanzas, match="mayor que cero"):
        s.crear_deuda(conn, "Abraham", "Tabanco", "0")
    with pytest.raises(s.ErrorFinanzas, match="mayor que cero"):
        s.crear_deuda(conn, "Abraham", "Tabanco", "-5")
    assert s.deudas(conn) == []


def test_una_moneda_que_no_es_codigo_se_rechaza(conn):
    with pytest.raises(s.ErrorFinanzas, match="moneda"):
        s.crear_deuda(conn, "Abraham", "Tabanco", "7,5", moneda="euros")
    assert s.deudas(conn) == []


def test_una_fecha_que_no_existe_se_rechaza(conn):
    with pytest.raises(s.ErrorFinanzas, match="fecha"):
        s.crear_deuda(conn, "Abraham", "Tabanco", "7,5", fecha="2026-13-45")
    assert s.deudas(conn) == []


def test_la_misma_clave_no_apunta_dos_veces(conn):
    primera = s.crear_deuda(conn, "Abraham", "Tabanco", "7,5", clave="tg:1")
    segunda = s.crear_deuda(conn, "Abraham", "Tabanco", "7,5", clave="tg:1")

    assert primera is not None
    assert segunda is None
    assert len(s.deudas(conn)) == 1


def test_sin_clave_dos_deudas_iguales_son_dos_deudas(conn):
    s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")
    s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")

    assert len(s.deudas(conn)) == 2


# --- S14: la deuda no toca el reparto ---------------------------------------

def test_la_deuda_no_crea_gasto_compartido_ni_reparto_ni_liquidacion(conn):
    ident = s.crear_deuda(conn, "Abraham", "Tabanco", "7,5")
    s.saldar_deuda(conn, ident)
    s.crear_deuda(conn, "Marta", "Taxi", "3")

    for tabla in (
        "finance_gasto_compartido",
        "finance_reparto",
        "finance_liquidacion",
        "finance_transaccion",
        "finance_grupo",
        "finance_miembro",
    ):
        assert conn.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()[0] == 0, (
            f"una deuda personal no escribe en {tabla} (S14)"
        )


# --- Telegram: /debe ---------------------------------------------------------
#
# El resto del adaptador (errores de parseo, despacho y contrato del módulo) se
# prueba en `test_finance_telegram.py`, junto al de `/gasto`.

def test_el_debe_apunta_y_confirma(conn):
    respuesta = tg.manejar_debe(conn, "/debe Abraham 7,5 Tabanco", update_id=1)

    assert respuesta == "apuntado: Abraham te debe 7,50 € — Tabanco"
    (deuda,) = s.deudas(conn)
    assert (deuda.persona, deuda.concepto, deuda.importe) == ("Abraham", "Tabanco", 750)
    assert deuda.fecha == date.today().isoformat()


def test_el_mismo_update_id_apunta_una_sola_deuda(conn):
    primera = tg.manejar_debe(conn, "/debe Abraham 7,5 Tabanco", update_id=4)
    segunda = tg.manejar_debe(conn, "/debe Abraham 7,5 Tabanco", update_id=4)

    assert primera == "apuntado: Abraham te debe 7,50 € — Tabanco"
    assert segunda == "ya estaba apuntado"
    assert len(s.deudas(conn)) == 1


def test_ninguna_respuesta_del_debe_lleva_un_agregado(conn):
    """S8 sigue en pie: el bot confirma, no informa de saldos ni de totales."""
    respuestas = [
        tg.manejar_debe(conn, "/debe Abraham 7,5 Tabanco", update_id=10),
        tg.manejar_debe(conn, "/debe Abraham 7,5 Tabanco", update_id=10),
        tg.manejar_debe(conn, "/debe Marta 3", update_id=11),
        tg.manejar_debe(conn, "/debe Abraham siete", update_id=12),
        tg.manejar_debe(conn, "/debe Abraham", update_id=13),
    ]

    for respuesta in respuestas:
        assert respuesta
        assert "\n" not in respuesta, "una confirmación es una línea"
        bajo = respuesta.lower()
        for palabra in ("total", "saldo", "pendiente", "resumen", "deudor", "por cobrar"):
            assert palabra not in bajo, f"«{palabra}» no puede salir por el bot (S8)"
