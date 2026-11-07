"""UI web de Finance: la página, sus formularios y sus estados vacíos.

Auditoría §8: por Telegram sólo se registra; saldos, historiales y detalles se
quedan en la web. Estos tests recorren la página como la recorre el usuario.

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca.
"""

import os
import re
import shutil
import tempfile
from datetime import date

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-finance-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402
from modules.finance import service as fin  # noqa: E402

HOY = date.today().isoformat()


@pytest.fixture(scope="module", autouse=True)
def directorio_temporal():
    """El directorio temporal se borra al terminar el módulo."""
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    """Un cliente con una base recién creada: cada test arranca de cero.

    Se apunta `RUTA_DB` a un archivo del propio test, así que ni la base real ni
    la del arranque del módulo se tocan.
    """
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()
    with TestClient(shell.app) as c:
        yield c


def _desplegable_categorias(html: str) -> str:
    """El trozo de HTML del desplegable de categoría del formulario de movimientos."""
    encontrado = re.search(r'<select name="categoria_id">(.*?)</select>', html, re.S)
    assert encontrado, "la página no tiene el desplegable de categoría"
    return encontrado.group(1)


def _resumen(html: str) -> str:
    """El trozo de HTML del resumen del mes, sin la sección siguiente."""
    encontrado = re.search(r"<h2>Resumen del mes.*?(?=<h2>Compartido)", html, re.S)
    assert encontrado, "la página no tiene el resumen del mes"
    return encontrado.group(0)


def _pendiente(html: str, nombre: str) -> str:
    """El pendiente que la página muestra para un miembro del grupo."""
    encontrado = re.search(
        r'data-miembro="' + re.escape(nombre) + r'">.*?<span class="temp">([^<]+)</span>',
        html,
        re.S,
    )
    assert encontrado, f"la página no muestra el saldo de {nombre}"
    return encontrado.group(1).strip()


# --- La página vacía ---------------------------------------------------------

def test_la_pagina_se_renderiza_sin_datos(cliente):
    r = cliente.get("/modulo/finance")

    assert r.status_code == 200
    html = r.text
    assert "Todavía no hay cuentas" in html
    assert "Todavía no hay movimientos este mes" in html
    assert "Todavía no hay grupos" in html
    assert "no salen del equipo" in html, "la página tiene que declarar que es private"


# --- Cuentas y movimientos ---------------------------------------------------

def test_crear_cuenta_la_deja_en_la_pagina_con_saldo_cero(cliente):
    r = cliente.post(
        "/api/finance/cuentas", json={"nombre": "Nómina", "tipo": "corriente", "moneda": "EUR"}
    )

    assert r.status_code == 200
    assert r.json()["ok"] is True

    html = cliente.get("/modulo/finance").text
    assert "Nómina" in html
    assert "0,00 €" in html
    assert "Todavía no hay cuentas" not in html


def test_un_gasto_de_12_34_deja_el_saldo_en_menos_12_34(cliente):
    cuenta = cliente.post("/api/finance/cuentas", json={"nombre": "Nómina"}).json()["id"]

    r = cliente.post(
        "/api/finance/movimientos",
        json={"cuenta_id": cuenta, "fecha": HOY, "tipo": "gasto", "importe": "12,34", "nota": "café"},
    )

    assert r.status_code == 200
    assert r.json()["ok"] is True

    html = cliente.get("/modulo/finance").text
    assert "-12,34 €" in html, "el saldo de la cuenta tiene que restar el gasto"
    assert "12,34 €" in html, "el movimiento del mes tiene que aparecer en su tabla"


def test_un_error_de_dominio_devuelve_400_y_no_cambia_nada(cliente):
    cuenta = cliente.post("/api/finance/cuentas", json={"nombre": "Nómina"}).json()["id"]
    antes = cliente.get("/modulo/finance").text

    cero = cliente.post(
        "/api/finance/movimientos",
        json={"cuenta_id": cuenta, "fecha": HOY, "tipo": "gasto", "importe": "0"},
    )
    assert cero.status_code == 400
    assert cero.json()["ok"] is False
    assert "mayor que cero" in cero.json()["error"]

    mal_fecha = cliente.post(
        "/api/finance/movimientos",
        json={"cuenta_id": cuenta, "fecha": "2026-13-45", "tipo": "gasto", "importe": "10"},
    )
    assert mal_fecha.status_code == 400
    assert "fecha no válida" in mal_fecha.json()["error"]

    sin_cuenta = cliente.post(
        "/api/finance/movimientos",
        json={"cuenta_id": "no-existe", "fecha": HOY, "tipo": "gasto", "importe": "10"},
    )
    assert sin_cuenta.status_code == 400
    assert "la cuenta no existe" in sin_cuenta.json()["error"]

    despues = cliente.get("/modulo/finance").text
    assert despues == antes, "un error de dominio no puede dejar rastro en la página"
    assert "Traceback" not in despues


# --- Categorías --------------------------------------------------------------


def test_crear_una_categoria_la_deja_en_el_desplegable(cliente):
    # El desplegable vive en el formulario de movimientos, que pide una cuenta.
    cliente.post("/api/finance/cuentas", json={"nombre": "Nómina"})

    antes = cliente.get("/modulo/finance").text
    assert "Todavía no hay categorías" in antes
    assert "Comida" not in _desplegable_categorias(antes)

    r = cliente.post("/api/finance/categorias", json={"nombre": "Comida", "tipo": "gasto"})

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True

    html = cliente.get("/modulo/finance").text
    desplegable = _desplegable_categorias(html)
    assert f'value="{r.json()["id"]}">Comida</option>' in desplegable
    assert "Todavía no hay categorías" not in html


def test_una_categoria_sin_nombre_devuelve_400_y_no_cambia_nada(cliente):
    antes = cliente.get("/modulo/finance").text

    r = cliente.post("/api/finance/categorias", json={"nombre": "   ", "tipo": "gasto"})

    assert r.status_code == 400
    assert r.json()["ok"] is False
    assert "nombre" in r.json()["error"]

    despues = cliente.get("/modulo/finance").text
    assert despues == antes, "un error de dominio no puede dejar rastro en la página"
    assert "Todavía no hay categorías" in despues
    assert "Traceback" not in despues


# --- Resumen del mes ---------------------------------------------------------


def test_el_resumen_del_mes_muestra_una_linea_por_moneda(cliente):
    euros = cliente.post(
        "/api/finance/cuentas", json={"nombre": "Nómina", "moneda": "EUR"}
    ).json()["id"]
    dolares = cliente.post(
        "/api/finance/cuentas", json={"nombre": "Viaje", "moneda": "USD"}
    ).json()["id"]
    cliente.post(
        "/api/finance/movimientos",
        json={"cuenta_id": euros, "fecha": HOY, "tipo": "ingreso", "importe": "1000"},
    )
    cliente.post(
        "/api/finance/movimientos",
        json={"cuenta_id": dolares, "fecha": HOY, "tipo": "gasto", "importe": "50"},
    )

    resumen = _resumen(cliente.get("/modulo/finance").text)

    assert "1000,00 €" in resumen, "el ingreso en euros va en su línea"
    assert "50,00 USD" in resumen, "el gasto en dólares va en la suya"
    assert "950,00" not in resumen, "las dos monedas no se restan entre sí"
    assert "1050,00" not in resumen, "las dos monedas no se suman entre sí"


# --- Compartido: el caso de aceptación del módulo (S10) ----------------------

def _grupo_con_dos_miembros(cliente) -> tuple[str, str, str]:
    grupo = cliente.post("/api/finance/grupos", json={"nombre": "Piso"}).json()["id"]
    ana = cliente.post(
        "/api/finance/miembros", json={"grupo_id": grupo, "nombre": "Ana"}
    ).json()["id"]
    luis = cliente.post(
        "/api/finance/miembros", json={"grupo_id": grupo, "nombre": "Luis"}
    ).json()["id"]
    return grupo, ana, luis


def test_un_grupo_repetido_devuelve_400_y_la_pagina_sigue_en_pie(cliente):
    assert cliente.post("/api/finance/grupos", json={"nombre": "Piso"}).status_code == 200

    repetido = cliente.post("/api/finance/grupos", json={"nombre": "Piso"})

    assert repetido.status_code == 400
    assert repetido.json()["ok"] is False
    assert "ya existe" in repetido.json()["error"]
    assert cliente.get("/modulo/finance").status_code == 200


def test_el_gasto_compartido_repartido_igual_llega_a_la_pagina(cliente):
    """120 € entre dos, a partes iguales: 60 cada uno, y 60 pendientes."""
    grupo, ana, luis = _grupo_con_dos_miembros(cliente)

    gasto = cliente.post(
        "/api/finance/gastos",
        json={"grupo_id": grupo, "pagador_id": luis, "fecha": HOY, "importe": "120"},
    )
    assert gasto.status_code == 200, gasto.text
    assert sum(gasto.json()["reparto"]) == 12000, "el reparto suma el importe exacto (S2)"

    html = cliente.get("/modulo/finance").text
    assert _pendiente(html, "Luis") == "60,00 €", "Luis adelantó 120 y le toca 60"
    assert _pendiente(html, "Ana") == "-60,00 €", "Ana debe su mitad"

    liquidacion = cliente.post(
        "/api/finance/liquidaciones",
        json={"grupo_id": grupo, "de_id": ana, "a_id": luis, "fecha": HOY, "importe": "60"},
    )
    assert liquidacion.status_code == 200, liquidacion.text

    html = cliente.get("/modulo/finance").text
    assert _pendiente(html, "Luis") == "0,00 €"
    assert _pendiente(html, "Ana") == "0,00 €"


def test_el_caso_de_120_30_90_de_la_auditoria_se_ve_en_la_pagina(cliente):
    """S10 literal: Ana adelanta 120, su parte son 30 y Luis le debe 90.

    El formulario de la página reparte a partes iguales, así que un reparto 30/90
    no sale de la página: se carga por el servicio. Lo que se comprueba acá es
    que la página muestra el caso de la auditoría tal cual y que una liquidación
    de 90 € lo deja en paz.
    """
    grupo, ana, luis = _grupo_con_dos_miembros(cliente)

    with shell.conexion() as conn:
        gasto = fin.crear_gasto_compartido(conn, grupo, ana, HOY, "120")
        fin.repartir_gasto(conn, gasto, {ana: 3000, luis: 9000})
        fin.cerrar_gasto(conn, gasto)

    html = cliente.get("/modulo/finance").text
    assert _pendiente(html, "Ana") == "90,00 €", "adelantó 120 y su parte son 30"
    assert _pendiente(html, "Luis") == "-90,00 €", "debe su parte de 90"

    liquidacion = cliente.post(
        "/api/finance/liquidaciones",
        json={"grupo_id": grupo, "de_id": luis, "a_id": ana, "fecha": HOY, "importe": "90"},
    )
    assert liquidacion.status_code == 200, liquidacion.text

    html = cliente.get("/modulo/finance").text
    assert _pendiente(html, "Ana") == "0,00 €"
    assert _pendiente(html, "Luis") == "0,00 €"


# --- Deudas personales (S12, S13) --------------------------------------------
#
# Una deuda personal es un préstamo, no un gasto compartido: el formulario no
# pide grupo ni miembros, y la tabla agrupa por persona con su subtotal.
# Saldar y quitar son acciones distintas: la saldada sigue visible, la quitada
# desaparece porque se cargó mal.

def _seccion_deudas(html: str) -> str:
    """El trozo de HTML de la sección de deudas, sin la sección siguiente."""
    encontrado = re.search(r"<h2>Deudas.*?(?=<h2>Compartido)", html, re.S)
    assert encontrado, "la página no tiene la sección de deudas"
    return encontrado.group(0)


def _subtotal_deudas(html: str, persona: str) -> str:
    """El subtotal que la página muestra para una persona deudora."""
    encontrado = re.search(
        r'data-persona="' + re.escape(persona) + r'">.*?Subtotal ([^<]+)</span>',
        html,
        re.S,
    )
    assert encontrado, f"la página no muestra el subtotal de {persona}"
    return encontrado.group(1).strip()


def _apuntar_deuda(cliente, persona="Abraham", importe="7,5", concepto="Tabanco", **extra):
    return cliente.post(
        "/api/finance/deudas",
        json={"persona": persona, "importe": importe, "concepto": concepto, "fecha": HOY, **extra},
    )


def test_la_seccion_de_deudas_tiene_su_formulario_y_su_estado_vacio(cliente):
    seccion = _seccion_deudas(cliente.get("/modulo/finance").text)

    assert "No hay deudas pendientes" in seccion
    assert 'data-api="/api/finance/deudas"' in seccion
    for campo in ("persona", "importe", "concepto", "fecha"):
        assert f'name="{campo}"' in seccion, f"el formulario de deudas no pide {campo}"


def test_una_deuda_apuntada_aparece_con_su_persona_y_su_importe(cliente):
    r = _apuntar_deuda(cliente)

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True

    seccion = _seccion_deudas(cliente.get("/modulo/finance").text)
    assert "Abraham" in seccion
    assert "Tabanco" in seccion
    assert "7,50 €" in seccion
    assert "No hay deudas pendientes" not in seccion


def test_dos_deudas_de_la_misma_persona_se_agrupan_con_su_subtotal(cliente):
    _apuntar_deuda(cliente, importe="7,5", concepto="Tabanco")
    _apuntar_deuda(cliente, importe="12", concepto="Cena")

    html = cliente.get("/modulo/finance").text
    seccion = _seccion_deudas(html)

    assert _subtotal_deudas(html, "Abraham") == "19,50 €"
    assert seccion.count('data-deuda="') == 2, "una fila por deuda, no por persona"


def test_saldar_la_deuda_la_saca_de_pendientes_y_la_deja_en_saldadas(cliente):
    ident = _apuntar_deuda(cliente).json()["id"]

    r = cliente.post("/api/finance/deudas/saldar", json={"id": ident})

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True

    html = cliente.get("/modulo/finance").text
    assert "No hay deudas pendientes" in _seccion_deudas(html)
    assert f'data-deuda-saldada="{ident}"' in html, "una deuda saldada no desaparece"
    assert "7,50 €" in html


def test_quitar_la_deuda_la_hace_desaparecer(cliente):
    ident = _apuntar_deuda(cliente).json()["id"]

    r = cliente.post("/api/finance/deudas/borrar", json={"id": ident})

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True

    html = cliente.get("/modulo/finance").text
    assert ident not in html
    assert "No hay deudas pendientes" in _seccion_deudas(html)


def test_saldar_dos_veces_devuelve_400_y_no_cambia_nada(cliente):
    ident = _apuntar_deuda(cliente).json()["id"]
    assert cliente.post("/api/finance/deudas/saldar", json={"id": ident}).status_code == 200
    antes = cliente.get("/modulo/finance").text

    repetido = cliente.post("/api/finance/deudas/saldar", json={"id": ident})

    assert repetido.status_code == 400
    assert repetido.json()["ok"] is False
    assert "saldada" in repetido.json()["error"]
    assert cliente.get("/modulo/finance").text == antes


def test_quitar_dos_veces_devuelve_400_y_no_cambia_nada(cliente):
    ident = _apuntar_deuda(cliente).json()["id"]
    assert cliente.post("/api/finance/deudas/borrar", json={"id": ident}).status_code == 200
    antes = cliente.get("/modulo/finance").text

    repetido = cliente.post("/api/finance/deudas/borrar", json={"id": ident})

    assert repetido.status_code == 400
    assert repetido.json()["ok"] is False
    assert "quitada" in repetido.json()["error"]
    assert cliente.get("/modulo/finance").text == antes


def test_una_deuda_sin_persona_devuelve_400_y_no_cambia_nada(cliente):
    antes = cliente.get("/modulo/finance").text

    r = cliente.post("/api/finance/deudas", json={"persona": "   ", "importe": "7,5"})

    assert r.status_code == 400
    assert r.json()["ok"] is False
    assert "persona" in r.json()["error"]

    despues = cliente.get("/modulo/finance").text
    assert despues == antes, "un error de dominio no puede dejar rastro en la página"
    assert "Traceback" not in despues


def test_el_por_cobrar_muestra_una_linea_por_moneda(cliente):
    _apuntar_deuda(cliente, importe="7,5", concepto="Tabanco")
    _apuntar_deuda(cliente, persona="Marta", importe="10", concepto="Taxi", moneda="USD")

    seccion = _seccion_deudas(cliente.get("/modulo/finance").text)

    assert "7,50 €" in seccion
    assert "10,00 USD" in seccion
    assert "17,50" not in seccion, "las dos monedas no se suman entre sí"


def test_cada_deuda_pendiente_tiene_los_botones_de_saldar_y_quitar(cliente):
    _apuntar_deuda(cliente)

    seccion = _seccion_deudas(cliente.get("/modulo/finance").text)

    assert 'data-api="/api/finance/deudas/saldar"' in seccion
    assert 'data-api="/api/finance/deudas/borrar"' in seccion
    assert ">saldar</button>" in seccion
    assert ">quitar</button>" in seccion
