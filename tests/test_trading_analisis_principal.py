"""A13: el consejo de la cartera es lo principal de Análisis.

El usuario lo pidió con estas palabras: «En análisis falta el poder analizar mi
cartera facilmente del tiron, y debería de ser opcion principal, no un enlace
como está ahora en http://127.0.0.1:8000/modulo/trading/consejo. Debe de ser algo
vivo en análisis, ya que es lo principal.»

De ahí salen cuatro reglas, y esto es lo que se prueba acá:

  - `/modulo/trading` abre con el consejo de la cartera ya pintado: sin pulsar
    nada y sin redirigir a otra URL.
  - El formulario de un instrumento sigue en la **misma** pantalla, debajo: el
    usuario sigue queriendo analizar un ticker, y no se le esconde.
  - Un GET no corre nada. La corrida cuesta llamadas al modelo y la escribe el
    POST; sin corrida guardada la pantalla lo dice y ofrece correrla.
  - `?informe=N` sigue siendo el único estado del informe, y la URL vieja del
    consejo sigue funcionando: redirige con 302 a la pantalla principal, que es
    donde el consejo vive ahora.

La base es de mentira (`VICTORIA_DATA_DIR` a un directorio temporal antes de
importar `app`) y **ningún test toca la red ni llama a un LLM**: las corridas se
siembran por la puerta pública del servicio y, donde importa que un GET no corra
nada, el router y las tres fuentes externas se sustituyen por dobles que
revientan si alguien los usa.
"""

import os
import shutil
import tempfile

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-trading-analisis-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402
from modules.trading import fundamentales, noticias, sentimiento  # noqa: E402
from modules.trading import service as s  # noqa: E402


# --- La base de mentira ------------------------------------------------------


@pytest.fixture(scope="module", autouse=True)
def directorio_temporal():
    """El directorio temporal se borra al terminar el módulo."""
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    """Un cliente con base nueva, lejos del repo y de `data/victoria.db`."""
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()
    with TestClient(shell.app) as c:
        yield c


def _guardar_consejo(veredicto: str = "comprar", instrumento: str = "Apple",
                     ticker: str = "AAPL") -> dict:
    """Una corrida del consejo guardada por la puerta pública del servicio."""
    conn = shell.abrir_conexion()
    try:
        return s.guardar_consejo(conn, {
            "proveedor": "mistral", "modelo": "modelo", "llamadas_red": 0,
            "posiciones": [{
                "instrumento": instrumento, "ticker": ticker,
                "clase": "accion", "clase_analisis": "accion",
                "veredicto": veredicto, "motivo": "porque el cierre sostiene la suba",
                "auditado": True, "respaldado": True, "error": "",
            }],
            "resumen": {
                "total": 1, "analizables": 1, "sin_analizar": 0,
                "con_veredicto": 1, "sin_veredicto": 0,
                "respaldados": 1, "sin_respaldo": 0, "sin_auditar": 0,
                "por_veredicto": {veredicto: 1}, "concentracion": {},
                "monedas": [],
            },
            "uso": {"entrada": 1, "salida": 2, "llamadas": 3},
        })
    finally:
        conn.close()


def _guardar_informe(ticker: str = "AAPL", rating: str = "Mantener") -> int:
    """Un informe de un instrumento guardado por la puerta pública."""
    conn = shell.abrir_conexion()
    try:
        return s.guardar(conn, {
            "ticker": ticker, "fecha": "2026-11-08",
            "creado": "2026-11-08T09:00:00+00:00",
            "rating": rating, "proveedor": "mistral", "modelo": "modelo",
            "tokens_entrada": 1, "tokens_salida": 2, "llamadas": 3,
            "secciones": {"tecnico": "t", "decision": "d"},
        })
    finally:
        conn.close()


# --- Dobles que revientan si un GET corre algo ------------------------------


class _TransporteQueNiega:
    """Una fuente externa que no se puede tocar: un GET no sale a la red."""

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        raise AssertionError(f"un GET no sale a la red: {url}")


class _RouterQueNiega:
    """Un router que no se puede tocar: un GET no le pide nada al modelo."""

    def __init__(self):
        self.peticiones: list = []

    def enviar(self, peticion, *, escalado=None):
        self.peticiones.append(peticion)
        raise AssertionError("un GET no corre el consejo: no debe llegar al modelo")


def _sin_red(monkeypatch) -> _RouterQueNiega:
    """Deja la red y el modelo inalcanzables, y devuelve el router espía."""
    router = _RouterQueNiega()
    monkeypatch.setattr(s, "_router_por_defecto", lambda conn=None: router)
    for modulo in (fundamentales, noticias, sentimiento):
        monkeypatch.setattr(modulo, "TransporteHTTP", lambda: _TransporteQueNiega())
    return router


# --- El consejo es lo primero de Análisis ----------------------------------


def test_el_consejo_es_lo_primero_de_analisis_sin_pulsar_nada(cliente):
    """Abrir Análisis enseña el consejo ya pintado: sin clic y sin redirect."""
    _guardar_consejo()

    respuesta = cliente.get("/modulo/trading", follow_redirects=False)

    # Sin redirect: la pantalla principal es la que pinta el consejo.
    assert respuesta.status_code == 200, respuesta.text
    assert "location" not in respuesta.headers

    html = respuesta.text
    assert "El consejo de tu cartera" in html
    # La corrida guardada, con su veredicto y su motivo, ya está en la página.
    assert "Corrida 1" in html
    assert 'class="consejo-seccion"' in html
    assert "comprar" in html
    assert "porque el cierre sostiene la suba" in html
    # Y va antes que el formulario de un instrumento: el consejo manda.
    assert html.index("El consejo de tu cartera") < html.index('name="ticker"')
    assert html.index('class="consejo-seccion"') < html.index('name="ticker"')


def test_el_formulario_de_un_instrumento_sigue_en_la_misma_pantalla(cliente):
    """El consejo es lo principal, y analizar un ticker sigue estando ahí."""
    _guardar_consejo()

    html = cliente.get("/modulo/trading").text

    assert "Analizar un instrumento" in html
    assert 'action="/modulo/trading/analizar"' in html
    assert 'name="ticker"' in html
    assert 'name="incluir_cartera"' in html
    # El aviso del coste del análisis, antes de pulsar.
    assert html.index("varias llamadas") < html.index('name="ticker"')


def test_sin_corrida_guardada_lo_dice_y_ofrece_correrla(cliente):
    """Sin corrida no se inventa nada: se dice y se ofrece correrla por POST."""
    html = cliente.get("/modulo/trading").text

    assert "Todavía no hay ninguna corrida del consejo" in html
    assert 'action="/modulo/trading/consejo"' in html
    assert ">Correr el consejo<" in html
    assert "Corrida 1" not in html
    # El aviso del coste de la corrida, antes de pulsar.
    assert "cuesta unos 0,21 USD" in html
    assert html.index("cuesta dinero") < html.index('type="submit"')


def test_un_get_de_la_pantalla_principal_no_corre_el_consejo(cliente, monkeypatch):
    """Mirar no cuesta dinero: el GET no llama al modelo ni guarda una corrida."""
    router = _sin_red(monkeypatch)

    respuesta = cliente.get("/modulo/trading")

    assert respuesta.status_code == 200, respuesta.text
    assert router.peticiones == []
    with shell.conexion() as conn:
        assert s.consejo_guardado(conn)["id"] is None


def test_la_pantalla_principal_no_tiene_javascript(cliente):
    """Todo lo que hace la pantalla es un formulario que hace POST y enlaces."""
    _guardar_consejo()

    html = cliente.get("/modulo/trading").text

    assert "<script" not in html.lower()
    assert "javascript:" not in html.lower()
    assert "onclick" not in html.lower()


# --- La URL vieja del consejo sigue funcionando -----------------------------


def test_la_url_vieja_del_consejo_redirige_a_analisis_con_302(cliente):
    """La URL marcada no se rompe: redirige a la pantalla donde el consejo vive."""
    respuesta = cliente.get("/modulo/trading/consejo", follow_redirects=False)

    assert respuesta.status_code == 302
    assert respuesta.headers["location"] == "/modulo/trading"

    # Y siguiendo el redirect se llega al consejo, no a un vacío.
    html = cliente.get("/modulo/trading/consejo").text
    assert "El consejo de tu cartera" in html
    assert "Todavía no hay ninguna corrida del consejo" in html


# --- ?informe=N sigue siendo el único estado del informe --------------------


def test_el_informe_sigue_siendo_el_unico_estado_del_informe(cliente):
    """El informe no arrastra el consejo de la cartera: es otra pregunta."""
    _guardar_consejo()
    informe_id = _guardar_informe()

    html = cliente.get(f"/modulo/trading?informe={informe_id}").text

    assert f"Informe {informe_id}" in html
    assert '<dd class="trading-rating">Mantener</dd>' in html
    # El consejo de la cartera no se cuela en el informe, y el formulario
    # tampoco: el informe es el único estado de esa vista. El `name="ticker"`
    # que sí queda es el `hidden` del bloque de las dos lecturas, no el campo.
    assert "El consejo de tu cartera" not in html
    assert 'id="trading-ticker"' not in html


def test_un_informe_que_no_existe_sigue_diciendolo_con_el_formulario(cliente):
    """PRESERVE: un id que no existe no es un 500 ni una pantalla en blanco."""
    html = cliente.get("/modulo/trading?informe=999").text

    assert "No se pudo completar" in html
    assert "999" in html
    assert 'name="ticker"' in html
    assert "El consejo de tu cartera" not in html
