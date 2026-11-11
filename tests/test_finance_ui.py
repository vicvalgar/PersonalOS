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
from pathlib import Path

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-finance-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402
from modules.finance import service as fin  # noqa: E402

HOY = date.today().isoformat()
MES = date.today().strftime("%Y-%m")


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
    encontrado = re.search(r"<h2>Resumen del mes.*?(?=<h2>)", html, re.S)
    assert encontrado, "la página no tiene el resumen del mes"
    return encontrado.group(0)


def _seccion_presupuesto(html: str) -> str:
    """El trozo de HTML de la sección de presupuesto, sin la sección siguiente."""
    encontrado = re.search(r"<h2>Presupuesto.*?(?=<h2>Deudas)", html, re.S)
    assert encontrado, "la página no tiene la sección de presupuesto"
    return encontrado.group(0)


# --- La página vacía ---------------------------------------------------------

def test_la_pagina_personal_se_renderiza_sin_datos(cliente):
    r = cliente.get("/modulo/finance/personal")

    assert r.status_code == 200
    html = r.text
    assert "Todavía no hay cuentas" in html
    assert "Todavía no hay movimientos este mes" in html
    assert "no salen del equipo" in html, "la página tiene que declarar que es private"


# --- Cuentas y movimientos ---------------------------------------------------

def test_crear_cuenta_la_deja_en_la_pagina_con_saldo_cero(cliente):
    r = cliente.post(
        "/api/finance/cuentas", json={"nombre": "Nómina", "tipo": "corriente", "moneda": "EUR"}
    )

    assert r.status_code == 200
    assert r.json()["ok"] is True

    html = cliente.get("/modulo/finance/personal").text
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

    html = cliente.get("/modulo/finance/personal").text
    assert "-12,34 €" in html, "el saldo de la cuenta tiene que restar el gasto"
    assert "12,34 €" in html, "el movimiento del mes tiene que aparecer en su tabla"


def test_un_error_de_dominio_devuelve_400_y_no_cambia_nada(cliente):
    cuenta = cliente.post("/api/finance/cuentas", json={"nombre": "Nómina"}).json()["id"]
    antes = cliente.get("/modulo/finance/personal").text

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

    despues = cliente.get("/modulo/finance/personal").text
    assert despues == antes, "un error de dominio no puede dejar rastro en la página"
    assert "Traceback" not in despues


# --- Categorías --------------------------------------------------------------


def test_crear_una_categoria_la_deja_en_el_desplegable(cliente):
    # El desplegable vive en el formulario de movimientos, que pide una cuenta.
    cliente.post("/api/finance/cuentas", json={"nombre": "Nómina"})

    antes = cliente.get("/modulo/finance/personal").text
    assert "Todavía no hay categorías" in antes
    assert "Comida" not in _desplegable_categorias(antes)

    r = cliente.post("/api/finance/categorias", json={"nombre": "Comida", "tipo": "gasto"})

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True

    html = cliente.get("/modulo/finance/personal").text
    desplegable = _desplegable_categorias(html)
    assert f'value="{r.json()["id"]}">Comida</option>' in desplegable
    assert "Todavía no hay categorías" not in html


def test_una_categoria_sin_nombre_devuelve_400_y_no_cambia_nada(cliente):
    antes = cliente.get("/modulo/finance/personal").text

    r = cliente.post("/api/finance/categorias", json={"nombre": "   ", "tipo": "gasto"})

    assert r.status_code == 400
    assert r.json()["ok"] is False
    assert "nombre" in r.json()["error"]

    despues = cliente.get("/modulo/finance/personal").text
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

    resumen = _resumen(cliente.get("/modulo/finance/personal").text)

    assert "1000,00 €" in resumen, "el ingreso en euros va en su línea"
    assert "50,00 USD" in resumen, "el gasto en dólares va en la suya"
    assert "950,00" not in resumen, "las dos monedas no se restan entre sí"
    assert "1050,00" not in resumen, "las dos monedas no se suman entre sí"


# --- Presupuesto por categoría ----------------------------------------------
#
# Un presupuesto es de una categoría y de una moneda: mide el gasto de esa
# categoría en esa divisa. El porcentaje se muestra entero y la barra se corta
# en 100 para el ancho, pero el número real se lee al lado: pasarse tiene que
# verse, no esconderse.


def _categoria_gasto(cliente, nombre: str = "Comida") -> str:
    r = cliente.post("/api/finance/categorias", json={"nombre": nombre, "tipo": "gasto"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _gastar(cliente, importe: str, categoria_id: str, moneda: str = "EUR") -> None:
    cuenta = cliente.post(
        "/api/finance/cuentas", json={"nombre": f"Cuenta {moneda}", "moneda": moneda}
    ).json()["id"]
    r = cliente.post(
        "/api/finance/movimientos",
        json={
            "cuenta_id": cuenta,
            "fecha": HOY,
            "tipo": "gasto",
            "importe": importe,
            "categoria_id": categoria_id,
        },
    )
    assert r.status_code == 200, r.text


def _fijar_presupuesto(cliente, categoria_id: str, importe: str, periodo: str = MES):
    return cliente.post(
        "/api/finance/presupuestos",
        json={"categoria_id": categoria_id, "periodo": periodo, "importe": importe},
    )


def test_la_seccion_de_presupuesto_tiene_su_estado_vacio(cliente):
    seccion = _seccion_presupuesto(cliente.get("/modulo/finance/personal").text)

    assert "Todavía no hay presupuestos este mes" in seccion


def test_sin_categorias_de_gasto_la_seccion_explica_que_falta(cliente):
    cliente.post("/api/finance/categorias", json={"nombre": "Nómina", "tipo": "ingreso"})

    seccion = _seccion_presupuesto(cliente.get("/modulo/finance/personal").text)

    assert "hace falta una categoría de gasto" in seccion
    assert 'data-api="/api/finance/presupuestos"' not in seccion


def test_el_formulario_de_presupuesto_solo_ofrece_categorias_de_gasto(cliente):
    _categoria_gasto(cliente, "Comida")
    cliente.post("/api/finance/categorias", json={"nombre": "Nómina", "tipo": "ingreso"})

    seccion = _seccion_presupuesto(cliente.get("/modulo/finance/personal").text)
    desplegable = re.search(
        r'<select name="categoria_id"[^>]*>(.*?)</select>', seccion, re.S
    ).group(1)

    assert "Comida" in desplegable
    assert "Nómina" not in desplegable, "un presupuesto sólo mide gasto"


def test_el_periodo_del_formulario_viene_el_mes_actual(cliente):
    _categoria_gasto(cliente)

    seccion = _seccion_presupuesto(cliente.get("/modulo/finance/personal").text)

    assert f'value="{MES}"' in seccion


def test_un_presupuesto_creado_muestra_limite_gastado_y_restante(cliente):
    categoria = _categoria_gasto(cliente)
    _gastar(cliente, "120", categoria)

    r = _fijar_presupuesto(cliente, categoria, "300")

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True

    seccion = _seccion_presupuesto(cliente.get("/modulo/finance/personal").text)
    assert "Comida" in seccion
    assert "300,00 €" in seccion, "el límite"
    assert "120,00 €" in seccion, "lo gastado"
    assert "180,00 €" in seccion, "lo que queda"
    assert "40 %" in seccion, "el porcentaje va entero"
    assert "Todavía no hay presupuestos este mes" not in seccion


def test_pasarse_del_limite_muestra_el_porcentaje_real_y_la_barra_llena(cliente):
    categoria = _categoria_gasto(cliente)
    _gastar(cliente, "150", categoria)
    _fijar_presupuesto(cliente, categoria, "100")

    seccion = _seccion_presupuesto(cliente.get("/modulo/finance/personal").text)

    assert "150 %" in seccion, "el número real de un exceso se lee, no se recorta"
    assert "te pasaste por 50,00 €" in seccion
    assert "width: 100%" in seccion, "la barra se corta en 100 para el ancho"


def test_el_presupuesto_no_cuenta_el_gasto_de_otra_moneda(cliente):
    categoria = _categoria_gasto(cliente)
    _gastar(cliente, "50", categoria, moneda="USD")
    _fijar_presupuesto(cliente, categoria, "100")

    seccion = _seccion_presupuesto(cliente.get("/modulo/finance/personal").text)

    assert "0,00 €" in seccion, "50 USD no es gasto en euros"
    assert "100,00 €" in seccion, "el límite y el restante no se mueven"
    assert "50,00 USD" not in seccion


def test_quitar_un_presupuesto_lo_hace_desaparecer(cliente):
    categoria = _categoria_gasto(cliente)
    ident = _fijar_presupuesto(cliente, categoria, "300").json()["id"]

    r = cliente.post("/api/finance/presupuestos/borrar", json={"id": ident})

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True

    seccion = _seccion_presupuesto(cliente.get("/modulo/finance/personal").text)
    assert "Todavía no hay presupuestos este mes" in seccion
    assert ident not in seccion


def test_un_presupuesto_repetido_devuelve_400_y_no_cambia_nada(cliente):
    categoria = _categoria_gasto(cliente)
    _fijar_presupuesto(cliente, categoria, "300")
    antes = cliente.get("/modulo/finance/personal").text

    repetido = _fijar_presupuesto(cliente, categoria, "500")

    assert repetido.status_code == 400
    assert repetido.json()["ok"] is False
    assert "ya hay un presupuesto" in repetido.json()["error"]
    assert cliente.get("/modulo/finance/personal").text == antes


def test_un_presupuesto_para_una_categoria_de_ingreso_devuelve_400(cliente):
    nomina = cliente.post(
        "/api/finance/categorias", json={"nombre": "Nómina", "tipo": "ingreso"}
    ).json()["id"]

    r = _fijar_presupuesto(cliente, nomina, "300")

    assert r.status_code == 400
    assert r.json()["ok"] is False
    assert "ingreso" in r.json()["error"]
    assert "Traceback" not in cliente.get("/modulo/finance/personal").text


# --- La pantalla principal: gastos compartidos (S1, S2, S5, S6, S7) ---------
#
# `/modulo/finance` es el grupo: quién está, qué se ha gastado y quién debe a
# quién, con el menor número de transferencias. Lo personal vive en
# `/modulo/finance/personal` (S8).


def _pagina(cliente, grupo: str = "") -> str:
    """La pantalla principal, opcionalmente con un grupo elegido."""
    url = "/modulo/finance" + (f"?grupo={grupo}" if grupo else "")
    r = cliente.get(url)
    assert r.status_code == 200, r.text
    return r.text


def _grupo(cliente, nombre: str, *miembros: str) -> dict[str, str]:
    """Crea el grupo y sus miembros por la API y devuelve sus ids por nombre."""
    grupo = cliente.post("/api/finance/grupos", json={"nombre": nombre}).json()["id"]
    ids = {
        miembro.lower(): cliente.post(
            "/api/finance/miembros", json={"grupo_id": grupo, "nombre": miembro}
        ).json()["id"]
        for miembro in miembros
    }
    return {"grupo": grupo, **ids}


def _gasto(cliente, grupo: str, pagador: str, importe: str, concepto: str, participantes):
    return cliente.post(
        "/api/finance/gastos/participantes",
        json={
            "grupo_id": grupo,
            "pagador_id": pagador,
            "fecha": HOY,
            "importe": importe,
            "concepto": concepto,
            "participantes": list(participantes),
        },
    )


def _transferencia(html: str, de_id: str, a_id: str) -> str:
    """El importe que la página muestra para una transferencia concreta."""
    encontrado = re.search(
        r'data-transferencia="'
        + re.escape(de_id)
        + ":"
        + re.escape(a_id)
        + r'">.*?<span class="importe-sm">([^<]+)</span>',
        html,
        re.S,
    )
    assert encontrado, "la página no muestra esa transferencia"
    return encontrado.group(1).strip()


def _cada_uno(html: str, gasto_id: str) -> str:
    """La línea de «cada uno paga» de un gasto concreto."""
    encontrado = re.search(
        r'data-gasto="' + re.escape(gasto_id) + r'">.*?<span class="cada-uno">([^<]+)</span>',
        html,
        re.S,
    )
    assert encontrado, "la página no muestra el reparto por persona de ese gasto"
    return encontrado.group(1).strip()


# --- Estados vacíos ----------------------------------------------------------


def test_la_pantalla_principal_sin_grupos_pide_crear_uno(cliente):
    html = _pagina(cliente)

    assert "Todavía no hay ningún grupo" in html
    assert 'data-api="/api/finance/grupos"' in html
    assert 'name="nombre"' in html, "el formulario de alta pide el nombre del grupo"
    assert "no salen del equipo" in html, "la página tiene que declarar que es private"


def test_lo_personal_sigue_en_su_pagina_con_sus_secciones(cliente):
    # El formulario de movimientos necesita una cuenta, como antes.
    cliente.post("/api/finance/cuentas", json={"nombre": "Nómina"})

    r = cliente.get("/modulo/finance/personal")

    assert r.status_code == 200
    html = r.text
    assert "Cuentas y presupuesto" in html
    assert 'data-api="/api/finance/cuentas"' in html
    assert 'data-api="/api/finance/movimientos"' in html
    assert 'data-api="/api/finance/categorias"' in html
    assert "<h2>Presupuesto" in html
    assert "<h2>Deudas</h2>" in html
    assert 'href="/modulo/finance"' in html, "la página personal enlaza de vuelta"


def test_un_grupo_sin_gastos_tiene_su_estado_vacio(cliente):
    _grupo(cliente, "Piso", "Ana", "Luis")

    html = _pagina(cliente)

    assert "Todavía no hay gastos" in html
    assert "No hay nada pendiente" in html


def test_un_grupo_con_una_sola_persona_dice_que_no_se_puede_repartir(cliente):
    _grupo(cliente, "Piso", "Ana")

    html = _pagina(cliente)

    assert "una sola persona" in html, "un gasto no se reparte entre uno"
    assert 'data-api="/api/finance/gastos/participantes"' not in html
    assert 'data-api="/api/finance/miembros"' in html, "hay que poder añadir la segunda"


# --- El grupo en pantalla ----------------------------------------------------


def test_un_grupo_con_dos_miembros_los_hace_elegibles(cliente):
    c = _grupo(cliente, "Piso", "Ana", "Luis")

    html = _pagina(cliente)

    assert "<h1>Piso</h1>" in html
    assert "2 personas" in html
    assert f'name="pagador_id" value="{c["ana"]}"' in html
    assert f'name="pagador_id" value="{c["luis"]}"' in html
    assert f'name="participantes" value="{c["ana"]}"' in html
    assert f'name="participantes" value="{c["luis"]}"' in html


def test_la_cabecera_del_grupo_muestra_las_personas_y_el_total(cliente):
    c = _grupo(cliente, "Cuadrilla", "Ana", "Luis", "Marta", "Abraham")
    todos = [c["ana"], c["luis"], c["marta"], c["abraham"]]
    assert _gasto(cliente, c["grupo"], c["marta"], "58,30", "Luz", todos).status_code == 200
    assert _gasto(cliente, c["grupo"], c["abraham"], "7,50", "Café", [c["abraham"], c["ana"]]).status_code == 200

    html = _pagina(cliente)

    assert "<h1>Cuadrilla</h1>" in html
    assert "4 personas" in html
    assert "65,80 €" in html, "58,30 + 7,50: el total del grupo, sin floats"


def test_con_dos_grupos_el_selector_recuerda_el_elegido(cliente):
    _grupo(cliente, "Piso", "Ana", "Luis")
    oficina = _grupo(cliente, "Oficina", "Eva", "Pablo")

    assert 'name="grupo"' in _pagina(cliente)

    elegido = _pagina(cliente, oficina["grupo"])
    assert "<h1>Oficina</h1>" in elegido
    assert "<h1>Piso</h1>" not in elegido, "el grupo elegido manda en la página"


def test_un_grupo_repetido_devuelve_400_y_la_pagina_sigue_en_pie(cliente):
    assert cliente.post("/api/finance/grupos", json={"nombre": "Piso"}).status_code == 200

    repetido = cliente.post("/api/finance/grupos", json={"nombre": "Piso"})

    assert repetido.status_code == 400
    assert repetido.json()["ok"] is False
    assert "ya existe" in repetido.json()["error"]
    assert cliente.get("/modulo/finance").status_code == 200


# --- Añadir un gasto: quién pagó y quiénes participan (S6) -------------------


def test_un_gasto_con_un_pagador_y_dos_de_tres_participantes_se_reparte_solo_entre_esos_dos(cliente):
    c = _grupo(cliente, "Piso", "Ana", "Luis", "Marta")

    r = _gasto(cliente, c["grupo"], c["luis"], "60", "Cena Tabanco", [c["ana"], c["luis"]])

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True

    with shell.conexion() as conn:
        gasto = fin.gasto_compartido(conn, r.json()["id"])
        partes = fin.partes(conn, gasto.id)

    assert gasto.estado == "cerrado", "el alta reparte y cierra en el mismo envío"
    assert [(p.nombre, p.importe) for p in partes] == [("Ana", 3000), ("Luis", 3000)]
    assert sum(p.importe for p in partes) == gasto.importe
    assert all(p.miembro_id != c["marta"] for p in partes), "Marta no cenó"


def test_el_alta_antigua_sigue_repartiendo_entre_todos_los_miembros(cliente):
    """El endpoint de antes no cambia: reparte entre todo el grupo.

    La pantalla nueva usa el de participantes (S6), pero `/api/finance/gastos`
    sigue siendo el alta de siempre y no se toca.
    """
    c = _grupo(cliente, "Piso", "Ana", "Luis")

    r = cliente.post(
        "/api/finance/gastos",
        json={"grupo_id": c["grupo"], "pagador_id": c["luis"], "fecha": HOY, "importe": "120"},
    )

    assert r.status_code == 200, r.text
    assert sum(r.json()["reparto"]) == 12000
    with shell.conexion() as conn:
        partes = fin.partes(conn, r.json()["id"])
    assert [(p.nombre, p.importe) for p in partes] == [("Ana", 6000), ("Luis", 6000)]


def test_la_lista_de_gastos_dice_quien_pago_y_quienes_comparten(cliente):
    c = _grupo(cliente, "Piso", "Ana", "Luis", "Marta")
    assert _gasto(cliente, c["grupo"], c["luis"], "60", "Cena Tabanco", [c["ana"], c["luis"]]).status_code == 200

    html = _pagina(cliente)

    assert "Cena Tabanco" in html
    assert "Pagó Luis" in html
    assert "participan Ana, Luis" in html
    assert "60,00 €" in html
    assert "Total del grupo" in html


def test_un_reparto_desigual_muestra_la_aproximacion_y_uno_igual_no(cliente):
    """S4: el céntimo se redondea en pantalla, nunca en el dato."""
    c = _grupo(cliente, "Cuadrilla", "Ana", "Luis", "Marta", "Abraham")
    todos = [c["ana"], c["luis"], c["marta"], c["abraham"]]
    desigual = _gasto(cliente, c["grupo"], c["marta"], "58,30", "Luz", todos).json()["id"]
    igual = _gasto(cliente, c["grupo"], c["ana"], "60", "Cena", [c["ana"], c["luis"]]).json()["id"]

    html = _pagina(cliente)

    assert _cada_uno(html, desigual) == "≈ 14,58 € cada uno"
    assert _cada_uno(html, igual) == "30,00 € cada uno"

    # El dato guardado sigue siendo exacto y suma el importe: la aproximación es
    # sólo de la vista.
    with shell.conexion() as conn:
        partes = fin.partes(conn, desigual)
    # Por nombre: Abraham, Ana, Luis y Marta. Los dos céntimos del mayor resto
    # caen en Ana y Luis, que son los dos primeros participantes de la lista.
    assert [p.importe for p in partes] == [1457, 1458, 1458, 1457]
    assert sum(p.importe for p in partes) == 5830


# --- Quién debe a quién (S7) -------------------------------------------------


def test_quien_debe_a_quien_muestra_transferencias_y_no_saldos(cliente):
    c = _grupo(cliente, "Piso", "Ana", "Luis")
    assert _gasto(cliente, c["grupo"], c["luis"], "120", "Compra", [c["ana"], c["luis"]]).status_code == 200

    html = _pagina(cliente)

    assert _transferencia(html, c["ana"], c["luis"]) == "60,00 €"
    assert "Ana" in html and "Luis" in html
    assert "data-miembro=" not in html, "la pantalla nueva no enseña saldos por persona"
    assert "le debe" not in html


def test_dar_por_hecha_una_transferencia_la_deja_en_cero(cliente):
    c = _grupo(cliente, "Piso", "Ana", "Luis")
    assert _gasto(cliente, c["grupo"], c["luis"], "120", "Compra", [c["ana"], c["luis"]]).status_code == 200

    r = cliente.post(
        "/api/finance/liquidaciones/transferencia",
        json={"grupo_id": c["grupo"], "de_id": c["ana"], "a_id": c["luis"]},
    )

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    assert r.json()["importe"] == 6000, "el importe sale del servicio, no del botón"

    html = _pagina(cliente)
    assert "No hay nada pendiente" in html
    assert f'data-transferencia="{c["ana"]}:{c["luis"]}"' not in html
    with shell.conexion() as conn:
        assert fin.liquidacion_minima(conn, c["grupo"]) == []


def test_el_caso_de_120_30_90_de_la_auditoria_se_ve_en_la_pagina(cliente):
    """S10 literal: Ana adelanta 120, su parte son 30 y Luis le debe 90.

    La pantalla nueva no enseña saldos por persona (S7): enseña la transferencia
    que deja el grupo a cero, que en este caso es Luis → Ana 90 €.
    """
    c = _grupo(cliente, "Piso", "Ana", "Luis")

    with shell.conexion() as conn:
        gasto = fin.crear_gasto_compartido(conn, c["grupo"], c["ana"], HOY, "120")
        fin.repartir_gasto(conn, gasto, {c["ana"]: 3000, c["luis"]: 9000})
        fin.cerrar_gasto(conn, gasto)

    assert _transferencia(_pagina(cliente), c["luis"], c["ana"]) == "90,00 €"

    liquidacion = cliente.post(
        "/api/finance/liquidaciones/transferencia",
        json={"grupo_id": c["grupo"], "de_id": c["luis"], "a_id": c["ana"]},
    )
    assert liquidacion.status_code == 200, liquidacion.text
    assert "No hay nada pendiente" in _pagina(cliente)


# --- Un error de dominio no deja rastro --------------------------------------


def test_un_error_de_dominio_en_la_pantalla_nueva_devuelve_400_y_no_cambia_nada(cliente):
    c = _grupo(cliente, "Piso", "Ana", "Luis")
    antes = _pagina(cliente)

    cero = _gasto(cliente, c["grupo"], c["ana"], "0", "Cena", [c["ana"], c["luis"]])
    assert cero.status_code == 400
    assert cero.json()["ok"] is False
    assert "mayor que cero" in cero.json()["error"]

    sin_participantes = _gasto(cliente, c["grupo"], c["ana"], "10", "Cena", [])
    assert sin_participantes.status_code == 400
    assert "participante" in sin_participantes.json()["error"]

    inventada = cliente.post(
        "/api/finance/liquidaciones/transferencia",
        json={"grupo_id": c["grupo"], "de_id": c["ana"], "a_id": c["luis"]},
    )
    assert inventada.status_code == 400
    assert "ya no está pendiente" in inventada.json()["error"]

    despues = _pagina(cliente)
    assert despues == antes, "un error de dominio no puede dejar rastro en la página"
    assert "Traceback" not in despues


# --- Deudas personales (S12, S13) --------------------------------------------
#
# Una deuda personal es un préstamo, no un gasto compartido: el formulario no
# pide grupo ni miembros, y la tabla agrupa por persona con su subtotal.
# Saldar y quitar son acciones distintas: la saldada sigue visible, la quitada
# desaparece porque se cargó mal.

def _seccion_deudas(html: str) -> str:
    """El trozo de HTML de la sección de deudas, sin la sección siguiente."""
    encontrado = re.search(r'<h2>Deudas.*?(?=<p class="meta">)', html, re.S)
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
    seccion = _seccion_deudas(cliente.get("/modulo/finance/personal").text)

    assert "No hay deudas pendientes" in seccion
    assert 'data-api="/api/finance/deudas"' in seccion
    for campo in ("persona", "importe", "concepto", "fecha"):
        assert f'name="{campo}"' in seccion, f"el formulario de deudas no pide {campo}"


def test_una_deuda_apuntada_aparece_con_su_persona_y_su_importe(cliente):
    r = _apuntar_deuda(cliente)

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True

    seccion = _seccion_deudas(cliente.get("/modulo/finance/personal").text)
    assert "Abraham" in seccion
    assert "Tabanco" in seccion
    assert "7,50 €" in seccion
    assert "No hay deudas pendientes" not in seccion


def test_dos_deudas_de_la_misma_persona_se_agrupan_con_su_subtotal(cliente):
    _apuntar_deuda(cliente, importe="7,5", concepto="Tabanco")
    _apuntar_deuda(cliente, importe="12", concepto="Cena")

    html = cliente.get("/modulo/finance/personal").text
    seccion = _seccion_deudas(html)

    assert _subtotal_deudas(html, "Abraham") == "19,50 €"
    assert seccion.count('data-deuda="') == 2, "una fila por deuda, no por persona"


def test_saldar_la_deuda_la_saca_de_pendientes_y_la_deja_en_saldadas(cliente):
    ident = _apuntar_deuda(cliente).json()["id"]

    r = cliente.post("/api/finance/deudas/saldar", json={"id": ident})

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True

    html = cliente.get("/modulo/finance/personal").text
    assert "No hay deudas pendientes" in _seccion_deudas(html)
    assert f'data-deuda-saldada="{ident}"' in html, "una deuda saldada no desaparece"
    assert "7,50 €" in html


def test_quitar_la_deuda_la_hace_desaparecer(cliente):
    ident = _apuntar_deuda(cliente).json()["id"]

    r = cliente.post("/api/finance/deudas/borrar", json={"id": ident})

    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True

    html = cliente.get("/modulo/finance/personal").text
    assert ident not in html
    assert "No hay deudas pendientes" in _seccion_deudas(html)


def test_saldar_dos_veces_devuelve_400_y_no_cambia_nada(cliente):
    ident = _apuntar_deuda(cliente).json()["id"]
    assert cliente.post("/api/finance/deudas/saldar", json={"id": ident}).status_code == 200
    antes = cliente.get("/modulo/finance/personal").text

    repetido = cliente.post("/api/finance/deudas/saldar", json={"id": ident})

    assert repetido.status_code == 400
    assert repetido.json()["ok"] is False
    assert "saldada" in repetido.json()["error"]
    assert cliente.get("/modulo/finance/personal").text == antes


def test_quitar_dos_veces_devuelve_400_y_no_cambia_nada(cliente):
    ident = _apuntar_deuda(cliente).json()["id"]
    assert cliente.post("/api/finance/deudas/borrar", json={"id": ident}).status_code == 200
    antes = cliente.get("/modulo/finance/personal").text

    repetido = cliente.post("/api/finance/deudas/borrar", json={"id": ident})

    assert repetido.status_code == 400
    assert repetido.json()["ok"] is False
    assert "quitada" in repetido.json()["error"]
    assert cliente.get("/modulo/finance/personal").text == antes


def test_una_deuda_sin_persona_devuelve_400_y_no_cambia_nada(cliente):
    antes = cliente.get("/modulo/finance/personal").text

    r = cliente.post("/api/finance/deudas", json={"persona": "   ", "importe": "7,5"})

    assert r.status_code == 400
    assert r.json()["ok"] is False
    assert "persona" in r.json()["error"]

    despues = cliente.get("/modulo/finance/personal").text
    assert despues == antes, "un error de dominio no puede dejar rastro en la página"
    assert "Traceback" not in despues


def test_el_por_cobrar_muestra_una_linea_por_moneda(cliente):
    _apuntar_deuda(cliente, importe="7,5", concepto="Tabanco")
    _apuntar_deuda(cliente, persona="Marta", importe="10", concepto="Taxi", moneda="USD")

    seccion = _seccion_deudas(cliente.get("/modulo/finance/personal").text)

    assert "7,50 €" in seccion
    assert "10,00 USD" in seccion
    assert "17,50" not in seccion, "las dos monedas no se suman entre sí"


def test_cada_deuda_pendiente_tiene_los_botones_de_saldar_y_quitar(cliente):
    _apuntar_deuda(cliente)

    seccion = _seccion_deudas(cliente.get("/modulo/finance/personal").text)

    assert 'data-api="/api/finance/deudas/saldar"' in seccion
    assert 'data-api="/api/finance/deudas/borrar"' in seccion
    assert ">saldar</button>" in seccion
    assert ">quitar</button>" in seccion


# --- S4: la densidad por debajo de 600 px ------------------------------------
#
# En 328 px el gasto compartido —punto, concepto con su reparto e importe— deja el
# concepto en dos palabras por línea. Por debajo de 600 px la fila se apila, y no
# se pierde ninguna de las tres piezas: el importe es lo que se decide.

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


def _filas_de_gastos(html: str) -> list[str]:
    """Las filas de la lista de gastos: un `<li class="gasto">` por gasto."""
    return re.findall(r'<li class="gasto [^"]*"[^>]*>(.*?)</li>', html, re.S)


def test_por_debajo_de_600_el_gasto_se_apila_y_conserva_concepto_reparto_e_importe(cliente):
    ids = _grupo(cliente, "Piso", "Ana", "Luis")
    assert _gasto(
        cliente, ids["grupo"], ids["ana"], "47,20", "Compra del súper",
        [ids["ana"], ids["luis"]],
    ).status_code == 200

    filas = _filas_de_gastos(_pagina(cliente, ids["grupo"]))

    assert len(filas) == 1
    assert "Compra del súper" in filas[0], "la fila apilada pierde el concepto"
    assert "Pagó Ana" in filas[0], "la fila apilada pierde el reparto"
    assert "47,20 €" in filas[0], "la fila apilada pierde el importe"

    estrecho = _media_estrecha()
    assert re.search(r"\.gasto \{[^}]*grid-template-columns: minmax\(0, 1fr\);", estrecho), (
        "el gasto sigue en tres columnas por debajo de 600 px"
    )
    for pieza in (".gasto .concepto", ".gasto .partes", ".gasto .importe"):
        assert not re.search(rf"{re.escape(pieza)}\s*\{{[^}}]*display:\s*none", _densidad()), (
            f"{pieza} se esconde en la fila apilada"
        )
