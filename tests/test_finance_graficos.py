"""Los gráficos de AvaricIA (A14): en qué se va el gasto y cómo va el mes.

A14: «En avaricia me falta gráficos». Dos lecturas sobre datos que ya están en la
base, las dos en HTML del servidor:

  - **Gasto por categoría**: la proporción real de cada categoría sobre lo
    gastado en su moneda. Barra apilada y leyenda, con el importe y el
    porcentaje escritos en cada fila: la barra es decoración, el número es el
    dato.
  - **Tendencia del gasto**: el gasto de cada mes de la ventana, contra los
    meses anteriores. Si la base sólo cubre un mes no se dibuja nada y se dice
    por qué, en vez de pintar una barra sola que no compara nada.

La pantalla del grupo tiene la suya: quién puso el dinero, con lo que pagó cada
persona en los gastos cerrados.

A15 no tiene tests porque no tiene código: el bot no guarda lo que llega —lo
atiende y lo confirma en el acto—, así que no hay nada pendiente que refrescar.
El informe dice qué falta para poder tenerlo.

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca.
"""

import os
import re
import shutil
import tempfile
from datetime import date, timedelta

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-finance-graficos-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402
from modules.finance import service as fin  # noqa: E402

HOY = date.today()
MES = HOY.strftime("%Y-%m")
PRIMER_DIA = HOY.replace(day=1)
# El último día del mes anterior: siempre existe y siempre es otro mes que HOY.
DIA_MES_ANTERIOR = (PRIMER_DIA - timedelta(days=1)).isoformat()
MES_ANTERIOR = DIA_MES_ANTERIOR[:7]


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


# --- Atajos de la API --------------------------------------------------------


def _cuenta(cliente, nombre: str = "Nómina", moneda: str = "EUR") -> str:
    r = cliente.post("/api/finance/cuentas", json={"nombre": nombre, "moneda": moneda})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _categoria(cliente, nombre: str, tipo: str = "gasto") -> str:
    r = cliente.post("/api/finance/categorias", json={"nombre": nombre, "tipo": tipo})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _movimiento(
    cliente,
    cuenta: str,
    importe: str,
    *,
    fecha: str | None = None,
    tipo: str = "gasto",
    categoria_id: str | None = None,
) -> None:
    cuerpo = {
        "cuenta_id": cuenta,
        "fecha": HOY.isoformat() if fecha is None else fecha,
        "tipo": tipo,
        "importe": importe,
    }
    if categoria_id is not None:
        cuerpo["categoria_id"] = categoria_id
    r = cliente.post("/api/finance/movimientos", json=cuerpo)
    assert r.status_code == 200, r.text


def _personal(cliente) -> str:
    r = cliente.get("/modulo/finance/personal")
    assert r.status_code == 200, r.text
    return r.text


def _grupo(cliente, nombre: str, *miembros: str) -> dict[str, str]:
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
            "fecha": HOY.isoformat(),
            "importe": importe,
            "concepto": concepto,
            "participantes": list(participantes),
        },
    )


def _pagina_grupo(cliente, grupo: str = "") -> str:
    url = "/modulo/finance" + (f"?grupo={grupo}" if grupo else "")
    r = cliente.get(url)
    assert r.status_code == 200, r.text
    return r.text


# --- Lectura del HTML --------------------------------------------------------


def _seccion(html: str, titulo: str) -> str:
    """El trozo de la página que va de ese `<h2>` al siguiente."""
    encontrado = re.search(rf"<h2[^>]*>{re.escape(titulo)}.*?(?=<h2)", html, re.S)
    assert encontrado, f"la página no tiene la sección «{titulo}»"
    return encontrado.group(0)


def _anchos(trozo: str) -> list[str]:
    """Los anchos de las barras, en el orden en que se pintan."""
    return re.findall(r'style="width: ([\d.]+)%"', trozo)


def _filas_leyenda(trozo: str) -> list[str]:
    """Las filas de la leyenda del reparto, una por porción."""
    return re.findall(r'<li class="reparto-fila"[^>]*>(.*?)</li>', trozo, re.S)


# --- Gasto por categoría -----------------------------------------------------


def test_el_reparto_por_categoria_pone_el_importe_y_la_proporcion_de_cada_porcion(cliente):
    cuenta = _cuenta(cliente)
    _movimiento(cliente, cuenta, "75", categoria_id=_categoria(cliente, "Comida"))
    _movimiento(cliente, cuenta, "25", categoria_id=_categoria(cliente, "Transporte"))

    reparto = _seccion(_personal(cliente), "Gasto por categoría")

    assert "Comida" in reparto
    assert "75,00 €" in reparto, "el importe de la porción va escrito, no sólo en la barra"
    assert "75,0 %" in reparto, "la proporción es sobre el gasto de la moneda"
    assert "Transporte" in reparto
    assert "25,00 €" in reparto
    assert "25,0 %" in reparto
    assert _anchos(reparto) == ["75.0", "25.0"], (
        "cada trozo de la barra mide su proporción real"
    )
    assert "100,00 €" in reparto, "el pie dice el total del que son parte"


def test_el_reparto_ordena_las_categorias_de_mayor_a_menor(cliente):
    cuenta = _cuenta(cliente)
    for importe, nombre in (("20", "Ocio"), ("50", "Comida"), ("30", "Transporte")):
        _movimiento(cliente, cuenta, importe, categoria_id=_categoria(cliente, nombre))

    reparto = _seccion(_personal(cliente), "Gasto por categoría")
    filas = _filas_leyenda(reparto)

    assert ["Comida" in filas[0], "Transporte" in filas[1], "Ocio" in filas[2]] == [
        True, True, True
    ], "la leyenda va de mayor a menor gasto"
    assert _anchos(reparto) == ["50.0", "30.0", "20.0"]
    assert ["serie-1" in filas[0], "serie-2" in filas[1], "serie-3" in filas[2]] == [
        True, True, True
    ], "cada porción lleva su número de la rampa de series"


def test_el_reparto_no_mezcla_monedas(cliente):
    _movimiento(cliente, _cuenta(cliente, "Nómina", "EUR"), "100",
                categoria_id=_categoria(cliente, "Comida"))
    _movimiento(cliente, _cuenta(cliente, "Viaje", "USD"), "50",
                categoria_id=_categoria(cliente, "Comida"))

    reparto = _seccion(_personal(cliente), "Gasto por categoría")

    assert 'data-reparto="EUR"' in reparto
    assert 'data-reparto="USD"' in reparto
    assert "100,00 €" in reparto and "50,00 USD" in reparto
    assert "100,0 %" in reparto, "cada moneda se reparte contra su propio total"
    assert "66,6" not in reparto, "las dos monedas no se reparten juntas"
    assert "33,3" not in reparto, "las dos monedas no se reparten juntas"


def test_un_gasto_sin_categoria_entra_en_el_reparto_como_sin_categoria(cliente):
    cuenta = _cuenta(cliente)
    _movimiento(cliente, cuenta, "70", categoria_id=_categoria(cliente, "Comida"))
    _movimiento(cliente, cuenta, "30")

    reparto = _seccion(_personal(cliente), "Gasto por categoría")

    assert "Sin categoría" in reparto, "el gasto sin clasificar es dinero real"
    assert "30,00 €" in reparto and "30,0 %" in reparto


def test_sin_gasto_el_reparto_dice_que_no_hay_nada_que_repartir(cliente):
    reparto = _seccion(_personal(cliente), "Gasto por categoría")

    assert "Todavía no hay gasto este mes que repartir" in reparto
    assert "reparto-barra" not in reparto, "sin datos no se dibuja una barra vacía"


def test_el_reparto_no_cuenta_los_ingresos(cliente):
    cuenta = _cuenta(cliente)
    _movimiento(cliente, cuenta, "1000", tipo="ingreso")
    _movimiento(cliente, cuenta, "40", categoria_id=_categoria(cliente, "Comida"))

    reparto = _seccion(_personal(cliente), "Gasto por categoría")

    assert "1.000,00" not in reparto and "1000,00" not in reparto
    assert "40,00 €" in reparto and "100,0 %" in reparto, (
        "el reparto es del gasto: el ingreso no es una porción"
    )


# --- Tendencia del gasto -----------------------------------------------------


def test_la_tendencia_pone_el_importe_de_cada_mes_al_lado_de_su_barra(cliente):
    cuenta = _cuenta(cliente)
    _movimiento(cliente, cuenta, "200", fecha=DIA_MES_ANTERIOR)
    _movimiento(cliente, cuenta, "100")

    tendencia = _seccion(_personal(cliente), "Tendencia del gasto")

    assert f'data-mes="{MES_ANTERIOR}"' in tendencia
    assert f'data-mes="{MES}"' in tendencia
    assert "200,00 €" in tendencia, "el importe del mes anterior va escrito"
    assert "100,00 €" in tendencia, "el importe del mes en curso va escrito"
    assert "66,6 %" in tendencia, "la proporción es sobre toda la ventana"
    assert "33,3 %" in tendencia
    assert _anchos(tendencia) == ["100.0", "50.0"], (
        "la barra mide contra el mes mayor, no contra el total"
    )
    assert "300,00 €" in tendencia, "el pie dice el total de la ventana"


def test_la_tendencia_no_se_dibuja_con_un_solo_mes_y_dice_por_que(cliente):
    _movimiento(cliente, _cuenta(cliente), "100")

    tendencia = _seccion(_personal(cliente), "Tendencia del gasto")

    assert "Todavía no se puede dibujar la tendencia" in tendencia
    assert "Sólo hay movimientos de" in tendencia, "se dice cuál es el mes que hay"
    assert "composicion-carril" not in tendencia, (
        "con un mes no hay tendencia: no se inventa una barra"
    )


def test_la_tendencia_no_mezcla_monedas(cliente):
    _movimiento(cliente, _cuenta(cliente, "Nómina", "EUR"), "100")
    _movimiento(cliente, _cuenta(cliente, "Viaje", "USD"), "100",
                fecha=DIA_MES_ANTERIOR)

    tendencia = _seccion(_personal(cliente), "Tendencia del gasto")

    assert 'data-tendencia="EUR"' in tendencia
    assert 'data-tendencia="USD"' in tendencia
    assert "50,0 %" not in tendencia, "cada moneda se compara consigo misma"
    assert "100,0 %" in tendencia


def test_la_tendencia_no_pinta_los_meses_anteriores_al_primer_movimiento(cliente):
    _movimiento(cliente, _cuenta(cliente), "100")
    _movimiento(cliente, _cuenta(cliente), "100", fecha=DIA_MES_ANTERIOR)

    tendencia = _seccion(_personal(cliente), "Tendencia del gasto")

    # La ventana son seis meses, pero la base sólo cubre dos: los cuatro
    # anteriores no se pintan como cero, porque no consta que se gastara nada.
    assert len(re.findall(r'data-mes="', tendencia)) == 2


# --- La pantalla del grupo ---------------------------------------------------


def test_el_reparto_por_persona_dice_cuanto_puso_cada_una(cliente):
    ids = _grupo(cliente, "Piso", "Ana", "Luis")
    assert _gasto(cliente, ids["grupo"], ids["ana"], "60", "Compra",
                  [ids["ana"], ids["luis"]]).status_code == 200
    assert _gasto(cliente, ids["grupo"], ids["luis"], "40", "Cena",
                  [ids["ana"], ids["luis"]]).status_code == 200

    reparto = _seccion(_pagina_grupo(cliente, ids["grupo"]), "Quién puso el dinero")

    assert "Ana" in reparto and "60,00 €" in reparto and "60,0 %" in reparto
    assert "Luis" in reparto and "40,00 €" in reparto and "40,0 %" in reparto
    assert _anchos(reparto) == ["100.0", "66.6"], "la barra mide contra quien más puso"


def test_el_reparto_por_persona_cuenta_solo_los_gastos_cerrados(cliente):
    ids = _grupo(cliente, "Piso", "Ana", "Luis")
    # Las dos rutas de alta reparten y cierran de una vez, así que un borrador
    # sólo se puede dejar por el servicio, que es donde vive la regla.
    conn = shell.abrir_conexion()
    try:
        fin.crear_gasto_compartido(
            conn, ids["grupo"], ids["ana"], HOY.isoformat(), "100", nota="Sin cerrar"
        )
    finally:
        conn.close()

    reparto = _seccion(_pagina_grupo(cliente, ids["grupo"]), "Quién puso el dinero")

    assert "Todavía no hay gastos cerrados que repartir" in reparto
    assert "100,00 €" not in reparto, "un borrador no es un gasto"


def test_el_reparto_por_persona_incluye_a_quien_no_puso_nada(cliente):
    ids = _grupo(cliente, "Piso", "Ana", "Luis")
    assert _gasto(cliente, ids["grupo"], ids["ana"], "100", "Compra",
                  [ids["ana"], ids["luis"]]).status_code == 200

    reparto = _seccion(_pagina_grupo(cliente, ids["grupo"]), "Quién puso el dinero")

    assert "0,00 €" in reparto, "«no puso nada» es un dato del grupo"
    assert "0,0 %" in reparto


# --- Lo que no cambia --------------------------------------------------------


def test_los_graficos_no_cambian_el_resumen_ni_el_presupuesto(cliente):
    cuenta = _cuenta(cliente)
    _movimiento(cliente, cuenta, "1000", tipo="ingreso")
    _movimiento(cliente, cuenta, "40", categoria_id=_categoria(cliente, "Comida"))

    html = _personal(cliente)

    resumen = _seccion(html, "Resumen del mes")
    assert "1000,00 €" in resumen and "40,00 €" in resumen and "960,00 €" in resumen
    presupuesto = _seccion(html, "Presupuesto")
    assert "Todavía no hay presupuestos este mes" in presupuesto


def test_la_pantalla_del_grupo_sigue_mostrando_el_total_y_las_transferencias(cliente):
    ids = _grupo(cliente, "Piso", "Ana", "Luis")
    assert _gasto(cliente, ids["grupo"], ids["ana"], "100", "Compra",
                  [ids["ana"], ids["luis"]]).status_code == 200

    html = _pagina_grupo(cliente, ids["grupo"])

    assert "100,00 €" in html, "el total del grupo sigue en la cabecera"
    assert f'data-transferencia="{ids["luis"]}:{ids["ana"]}"' in html, (
        "quién debe a quién sigue calculándose"
    )


def test_los_graficos_son_html_del_servidor_sin_javascript(cliente):
    cuenta = _cuenta(cliente)
    _movimiento(cliente, cuenta, "200", fecha=DIA_MES_ANTERIOR)
    _movimiento(cliente, cuenta, "100", categoria_id=_categoria(cliente, "Comida"))
    ids = _grupo(cliente, "Piso", "Ana", "Luis")
    assert _gasto(cliente, ids["grupo"], ids["ana"], "100", "Compra",
                  [ids["ana"], ids["luis"]]).status_code == 200

    for seccion in (
        _seccion(_personal(cliente), "Gasto por categoría"),
        _seccion(_personal(cliente), "Tendencia del gasto"),
        _seccion(_pagina_grupo(cliente, ids["grupo"]), "Quién puso el dinero"),
    ):
        assert "<script" not in seccion, "el gráfico se pinta en el servidor"
        assert "<canvas" not in seccion, "no hay dibujo que dependa de JavaScript"
