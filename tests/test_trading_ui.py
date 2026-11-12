"""UI del módulo Análisis: el informe, su coste y sus dos auditorías (T8).

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca. **Ningún test
toca la red ni llama a un LLM**: las tres fuentes externas se sustituyen por
transportes falsos —las tres aceptan `transporte=`— y el router por un doble con
guion, igual que en `tests/test_trading_modulo.py`.

Lo que se prueba es lo que puede romperse en silencio:

  - El aviso del coste está **antes** de pulsar, no después.
  - El análisis redirige con **303**: un refresco del navegador no puede volver a
    pagar la corrida.
  - Las diez secciones se pintan, y las dos auditorías van justo después del
    debate: son la razón del módulo.
  - Una etapa caída se lee como caída, no como «hoy no hay datos».
  - Un id que no existe dice qué pasa, en vez de un 500.
  - La cartera y el escalado son dos casillas apagadas por defecto, el aviso de
    lo que sale del equipo se lee **antes** de pulsar, y `escalar` sin
    `incluir_cartera` se descarta en el servidor.
  - El consejo pinta su insignia —«salió a Mistral» o «modelo local»— y no se
    pinta si el usuario no incluyó la cartera.
  - La pantalla no tiene una línea de JavaScript y su bloque de estilos no añade
    ni un color literal ni un token nuevo.
"""

import json
import os
import re
import shutil
import tempfile
import urllib.error
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-trading-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from core.router import Resultado, Uso  # noqa: E402
from modules import registry  # noqa: E402
from modules.trading import debate as d  # noqa: E402
from modules.trading import fundamentales, noticias, sentimiento  # noqa: E402
from modules.trading import service as s  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
CSS = (RAIZ / "ui" / "static" / "tokens.css").read_text(encoding="utf-8")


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


def sembrar(ticker: str = "AAPL", instrumento: str = "Apple", n: int = 60) -> None:
    """Un instrumento mapeado con `n` cierres guardados.

    Los precios suben de 0,25 en 0,25 para que el último sea 24,75, igual que en
    `tests/test_trading_modulo.py`: así se puede afirmar sobre el técnico sin
    depender de la aritmética de los indicadores.
    """
    conn = shell.abrir_conexion()
    try:
        conn.execute(
            "INSERT INTO markets_instrumento (instrumento, ticker, clase, moneda) "
            "VALUES (?,?,?,?)",
            (instrumento, ticker, "accion", "USD"),
        )
        inicio = date(2026, 1, 1)
        for i in range(n):
            precio = Decimal("10") + Decimal(i) / Decimal(4)
            conn.execute(
                "INSERT INTO markets_precio_historial "
                "(instrumento, fecha, precio, maximo, minimo) VALUES (?,?,?,?,?)",
                (
                    instrumento,
                    (inicio + timedelta(days=i)).isoformat(),
                    str(precio),
                    str(precio + 1),
                    str(precio - 1),
                ),
            )
    finally:
        conn.close()


# --- Fakes de las fuentes y del router --------------------------------------

# Recorte de `company_tickers.json`: un objeto con claves numéricas, no una lista.
TICKERS_SEC = {"0": {"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}}

# Recorte de `companyfacts`, con `filed` en todos los hechos.
HECHOS_SEC = {
    "cik": 320193,
    "entityName": "Apple Inc.",
    "facts": {
        "us-gaap": {
            "Assets": {"units": {"USD": [
                {"end": "2026-09-27", "val": 320272000000, "filed": "2026-10-31"},
            ]}},
            "Liabilities": {"units": {"USD": [
                {"end": "2026-09-27", "val": 100000000000, "filed": "2026-10-31"},
            ]}},
            "StockholdersEquity": {"units": {"USD": [
                {"end": "2026-09-27", "val": 220272000000, "filed": "2026-10-31"},
            ]}},
            "RevenueFromContractWithCustomerExcludingAssessedTax": {"units": {"USD": [
                {"start": "2025-09-28", "end": "2026-09-27", "val": 400000000000,
                 "filed": "2026-10-31"},
            ]}},
            "NetIncomeLoss": {"units": {"USD": [
                {"start": "2025-09-28", "end": "2026-09-27", "val": 95000000000,
                 "filed": "2026-10-31"},
            ]}},
            "CashAndCashEquivalentsAtCarryingValue": {"units": {"USD": [
                {"end": "2026-09-27", "val": 30000000000, "filed": "2026-10-31"},
            ]}},
        }
    },
}

NOTICIAS_YAHOO = {"news": [
    {"title": "Apple sube tras los resultados", "publisher": "Reuters",
     "link": "https://example.com/a", "providerPublishTime": 1794000000},
]}

FLUJO_STOCKTWITS = {"messages": [
    {"body": "$AAPL free cash flow", "created_at": "2026-11-08T20:59:38Z",
     "user": {"username": "oniv2k"},
     "entities": {"sentiment": {"basic": "Bullish"}}},
    {"body": "$AAPL gonna drop so hard", "created_at": "2026-11-08T21:09:55Z",
     "user": {"username": "Fastruns17"},
     "entities": {"sentiment": {"basic": "Bearish"}}},
]}


class TransporteFalso:
    """Transporte inyectado: devuelve el cuerpo que corresponda a la URL."""

    def __init__(self, respuestas: dict[str, str]):
        self.respuestas = respuestas
        self.llamadas: list[str] = []

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        self.llamadas.append(url)
        for fragmento, cuerpo in self.respuestas.items():
            if fragmento in url:
                return cuerpo
        raise AssertionError(f"URL no prevista en el test: {url}")


class TransporteQueNiega:
    """La fuente contesta 403, como StockTwits detrás de Cloudflare."""

    def __init__(self, codigo: int = 403):
        self.codigo = codigo
        self.llamadas: list[str] = []

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        self.llamadas.append(url)
        raise urllib.error.HTTPError(url, self.codigo, "Forbidden", {}, None)


def ok(texto: str, entrada: int = 10, salida: int = 20,
       clasificacion: str = "public") -> Resultado:
    """Un resultado bueno, con su uso medido y quién lo generó."""
    return Resultado(
        ok=True,
        respuesta=texto,
        uso=Uso(prompt_tokens=entrada, completion_tokens=salida),
        proveedor="mistral",
        modelo="mistral-large-latest",
        clasificacion=clasificacion,
    )


def rechazo(motivo: str = "no hay ningún proveedor local disponible para 'private'",
            ) -> Resultado:
    """Un rechazo del router: `ok=False`, sin uso y con su motivo."""
    return Resultado(ok=False, error=f"RECHAZADO: {motivo}", clasificacion="private")


CONSEJO = "Con los informes y tu posición: mantené y no amplíes."


class RouterFalso:
    """Un router con guion: devuelve lo que se le dio, en orden, y se acuerda.

    Guarda también el `Escalado` de cada pedido: el consejo sobre la cartera es
    el único que puede salir del equipo, y hay que poder afirmar cuándo salió.
    """

    def __init__(self, guion: list):
        self.guion = list(guion)
        self.peticiones: list = []
        self.escalados: list = []

    def enviar(self, peticion, *, escalado=None):
        self.peticiones.append(peticion)
        self.escalados.append(escalado)
        if not self.guion:
            raise AssertionError("llamada de más al router")
        return self.guion.pop(0)

    def del_consejo(self) -> list:
        """Los pedidos del consejo: los que declaran `private` (L13)."""
        return [p for p in self.peticiones if p.clasificacion == "private"]


def debate_completo(toro: str = "El cierre sostiene el argumento alcista.",
                    oso: str = "El riesgo es real, aunque los informes no lo "
                              "cuantifican.",
                    riesgo: str = "Lo que puede salir mal es que el dato no se "
                                 "sostenga.",
                    decision: str = "La postura es esperar.\n\nRating: Mantener",
                    entrada: int = 10, salida: int = 20) -> list:
    return [
        ok(toro, entrada, salida),
        ok(oso, entrada, salida),
        ok(riesgo, entrada, salida),
        ok(decision, entrada, salida),
    ]


def instalar(monkeypatch, *, guion=None, sentimiento_transporte=None) -> RouterFalso:
    """Pone los transportes falsos y el router de mentira en su sitio.

    El router se inyecta en `_router_por_defecto`, que es lo que el debate usa
    cuando nadie le pasa uno: la ruta de la app no lo pasa, así que ésta es la
    costura por la que el test evita la red y el LLM sin tocar el ABI. Se parchea
    también el del servicio, que es el que construye el router del consejo sobre
    la cartera cuando nadie se lo pasa.
    """
    sec = TransporteFalso({
        "company_tickers.json": json.dumps(TICKERS_SEC),
        "companyfacts": json.dumps(HECHOS_SEC),
    })
    yahoo = TransporteFalso({"v1/finance/search": json.dumps(NOTICIAS_YAHOO)})
    twits = sentimiento_transporte or TransporteFalso({
        "streams/symbol": json.dumps(FLUJO_STOCKTWITS),
    })
    monkeypatch.setattr(fundamentales, "TransporteHTTP", lambda: sec)
    monkeypatch.setattr(noticias, "TransporteHTTP", lambda: yahoo)
    monkeypatch.setattr(sentimiento, "TransporteHTTP", lambda: twits)
    router = RouterFalso(debate_completo() if guion is None else guion)
    monkeypatch.setattr(d, "_router_por_defecto", lambda: router)
    monkeypatch.setattr(s, "_router_por_defecto", lambda conn=None: router)
    return router


# --- Los ayudantes de la pantalla -------------------------------------------


def _analizar(cliente, ticker: str = "AAPL"):
    """El POST del formulario, sin seguir el redirect para poder mirarlo."""
    return cliente.post(
        "/modulo/trading/analizar",
        data={"ticker": ticker},
        follow_redirects=False,
    )


def _analizar_con_cartera(cliente, ticker: str = "AAPL", *, escalar: bool = True):
    """El POST con la casilla de la posición marcada, y la del escalado si se pide."""
    campos = {"ticker": ticker, "incluir_cartera": "1"}
    if escalar:
        campos["escalar"] = "1"
    return cliente.post(
        "/modulo/trading/analizar", data=campos, follow_redirects=False
    )


def _informe_con_cartera(cliente, ticker: str = "AAPL", *,
                         escalar: bool = True) -> str:
    """Corre el análisis con la cartera incluida y devuelve su HTML."""
    respuesta = _analizar_con_cartera(cliente, ticker, escalar=escalar)
    assert respuesta.status_code == 303, respuesta.text
    return _pantalla(cliente, respuesta.headers["location"].rsplit("=", 1)[1])


def _informe(cliente, ticker: str = "AAPL") -> str:
    """Corre el análisis y devuelve el HTML del informe que quedó guardado."""
    respuesta = _analizar(cliente, ticker)
    assert respuesta.status_code == 303, respuesta.text
    return _pantalla(cliente, respuesta.headers["location"].rsplit("=", 1)[1])


def _pantalla(cliente, informe: str | None = None) -> str:
    """El HTML de la pantalla, con o sin informe."""
    url = "/modulo/trading" if informe is None else f"/modulo/trading?informe={informe}"
    respuesta = cliente.get(url)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.text


# --- La pantalla vacía: el formulario y el aviso ----------------------------


def test_la_pantalla_vacia_muestra_el_formulario_y_el_aviso(cliente):
    html = _pantalla(cliente)

    assert 'action="/modulo/trading/analizar"' in html
    assert 'name="ticker"' in html
    assert "Todavía no hay ningún informe" in html
    # El aviso: antes de pulsar, no después.
    assert "Antes de pulsar" in html
    assert "varias llamadas" in html
    assert "un minuto" in html
    assert "cuesta dinero" in html
    assert html.index("cuesta dinero") < html.index('name="ticker"')


def test_el_analisis_redirige_con_303_al_informe_nuevo(cliente, monkeypatch):
    sembrar()
    instalar(monkeypatch)

    respuesta = _analizar(cliente)

    # 303 y no 200: un refresco del navegador no puede volver a pagar la corrida.
    assert respuesta.status_code == 303
    assert respuesta.headers["location"] == "/modulo/trading?informe=1"
    html = _pantalla(cliente, "1")
    assert "AAPL" in html


def test_un_ticker_vacio_no_redirige_y_lo_dice(cliente, monkeypatch):
    instalar(monkeypatch)

    respuesta = _analizar(cliente, "   ")

    assert respuesta.status_code == 200
    assert "No se pudo completar" in respuesta.text
    assert "ticker" in respuesta.text
    # La lista sigue vacía: no se guardó un informe sin ticker.
    assert "Todavía no hay ningún informe" in respuesta.text


# --- El informe --------------------------------------------------------------


def test_el_informe_pinta_las_diez_secciones(cliente, monkeypatch):
    sembrar()
    instalar(monkeypatch)

    html = _informe(cliente)

    for titulo in (
        "Análisis técnico", "Fundamentales", "Noticias", "Sentimiento",
        "El toro", "El oso", "El riesgo", "La decisión",
        "Auditoría de cifras", "Auditoría de citas",
    ):
        assert titulo in html, f"falta la sección {titulo}"
    # El contenido de verdad, no sólo el título.
    assert "Último cierre: 24.7500" in html
    assert "Apple Inc." in html
    assert "Apple sube tras los resultados" in html
    assert "free cash flow" in html


def test_las_auditorias_van_justo_despues_del_debate(cliente, monkeypatch):
    sembrar()
    # El oso inventa una cifra y una cita que no están en ningún informe.
    instalar(monkeypatch, guion=debate_completo(
        oso="El múltiplo es 9999999 y el analista dijo «let the flush begin».",
    ))

    html = _informe(cliente)

    # El orden: debate, auditorías, y las auditorías antes del pie.
    assert html.index("La decisión") < html.index("Las auditorías")
    assert html.index("Las auditorías") < html.index("Auditoría de cifras")
    assert html.index("Auditoría de cifras") < html.index("Auditoría de citas")

    # Lo que no tiene respaldo se marca; lo que sí, se queda sin marca.
    assert "9999999" in html
    assert "let the flush begin" in html
    assert 'class="trading-auditoria-linea sin-respaldo"' in html
    assert 'class="trading-auditoria-linea"' in html
    # El número sigue escrito: el color no sustituye a la cifra.
    assert "sin respaldo" in html


def test_el_rating_es_una_palabra_y_el_coste_se_ve(cliente, monkeypatch):
    sembrar()
    instalar(monkeypatch)

    html = _informe(cliente)

    assert '<dd class="trading-rating">Mantener</dd>' in html
    assert "No es una recomendación" in html
    assert "mistral" in html
    assert "mistral-large-latest" in html
    # El coste medido: 4 pedidos al router de 10 y 20 tokens, más 4 de red.
    assert "40 entrada · 80 salida" in html
    assert ">8</dd>" in html


def test_un_sentimiento_con_403_se_ve_como_fallo(cliente, monkeypatch):
    sembrar()
    instalar(monkeypatch, sentimiento_transporte=TransporteQueNiega(403))

    html = _informe(cliente)

    # La sección dice qué pasó, con su código, en vez de quedarse vacía.
    assert "StockTwits respondió HTTP 403" in html
    assert "trading-fallo" in html
    assert "falló" in html
    assert "Lo que falló en este informe" in html
    # Y el resto del informe sigue estando: una etapa caída no borra las otras.
    assert "Último cierre: 24.7500" in html
    assert '<dd class="trading-rating">Mantener</dd>' in html


def test_un_informe_que_no_existe_lo_dice_y_no_es_un_500(cliente):
    html = _pantalla(cliente, "999")

    assert "No se pudo completar" in html
    assert "999" in html
    # La pantalla sigue con el formulario y la lista.
    assert 'name="ticker"' in html


def test_un_informe_que_no_es_un_numero_lo_dice(cliente):
    html = _pantalla(cliente, "abc")

    assert "No se pudo completar" in html
    assert "no es un número" in html


def test_la_lista_los_muestra_el_mas_nuevo_primero(cliente, monkeypatch):
    sembrar()
    instalar(monkeypatch)
    _analizar(cliente)
    _analizar(cliente)

    html = _pantalla(cliente)

    assert "/modulo/trading?informe=2" in html
    assert "/modulo/trading?informe=1" in html
    assert html.index("informe=2") < html.index("informe=1")
    # El coste total va en la lista, ya sumado por el shell.
    assert "120 tokens" in html


# --- Sin JavaScript, y sin colores nuevos -----------------------------------


def test_la_pantalla_no_tiene_javascript(cliente, monkeypatch):
    sembrar()
    instalar(monkeypatch)

    for html in (_pantalla(cliente), _informe(cliente)):
        assert "<script" not in html.lower()
        assert "javascript:" not in html.lower()
        assert "onclick" not in html.lower()


def _bloque_del_analisis() -> str:
    """El bloque de la pantalla del Análisis, de su cabecera a la siguiente.

    Antes llegaba hasta el final del fichero, así que cualquier sección añadida
    después quedaba dentro y sus tokens contaban como si fueran de Análisis: el
    test se rompía por código que no era suyo. Las secciones de `tokens.css`
    empiezan con `/* ---`, así que el bloque acaba en la siguiente.
    """
    marca = "/* --- Análisis: el informe, su coste y sus auditorías"
    assert marca in CSS, "tokens.css no tiene el bloque del Análisis"
    inicio = CSS.index(marca)
    siguiente = CSS.find("/* ---", inicio + len(marca))
    return CSS[inicio:] if siguiente == -1 else CSS[inicio:siguiente]


def test_el_bloque_de_estilos_no_añade_colores_literales():
    bloque = _bloque_del_analisis()

    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b", bloque), (
        "el bloque del Análisis usa un color literal: los colores son tokens"
    )
    assert "rgb(" not in bloque and "rgba(" not in bloque
    assert "hsl(" not in bloque and "hsla(" not in bloque


def test_el_bloque_de_estilos_no_define_ningun_token_nuevo():
    bloque = _bloque_del_analisis()

    # Ni una declaración de token propia: los que hay son los del sistema.
    assert not re.search(r"^\s*--[a-z0-9-]+\s*:", bloque, re.M)
    # Y cada token que usa está definido en la hoja.
    for nombre in sorted(set(re.findall(r"var\((--[a-z0-9-]+)\)", bloque))):
        assert re.search(rf"{re.escape(nombre)}\s*:", CSS), (
            f"el bloque del Análisis usa {nombre}, que no está en tokens.css"
        )


def test_el_bloque_de_estilos_marca_lo_que_no_tiene_respaldo():
    """La distinción es borde y tinte del sistema, y el número sigue escrito."""
    bloque = _bloque_del_analisis()

    assert ".trading-auditoria-linea.sin-respaldo" in bloque
    assert "border-left-color: var(--borde-aviso)" in bloque
    assert "background: var(--tinte-aviso)" in bloque
    assert "border-left: 3px solid var(--borde-aviso)" in bloque


# --- La cartera y el escalado: dos decisiones y un aviso ---------------------
#
# La posición del usuario es lo único que puede salir del equipo (L13). Por eso
# hay dos casillas y no una —incluirla es una decisión, mandarla afuera es otra—
# y por eso el aviso va escrito al lado, antes del botón: no es una nota al pie
# ni un tooltip, es texto que se lee antes de pulsar.


def test_el_formulario_trae_las_dos_casillas_apagadas(cliente):
    html = _pantalla(cliente)

    assert 'name="incluir_cartera"' in html
    assert 'name="escalar"' in html
    assert "Incluir mi posición en este ticker" in html
    assert "Permitir que salga a Mistral si el modelo local no está" in html
    # Apagadas por defecto: sin tocar nada, el informe es de sólo datos públicos.
    casillas = re.findall(r"<input[^>]*type=\"checkbox\"[^>]*>", html)
    assert len(casillas) == 2, casillas
    for casilla in casillas:
        assert "checked" not in casilla, casilla


def test_el_aviso_de_la_cartera_se_lee_antes_de_pulsar(cliente):
    html = _pantalla(cliente)

    inicio = html.index("trading-cartera-aviso")
    aviso = html[inicio:html.index("</div>", inicio)]

    # Qué sale: la posición, con sus cuatro cifras. No el ticker.
    for dato in ("cantidad", "coste medio", "valor actual", "peso"):
        assert dato in aviso, f"el aviso no dice que sale {dato}"
    assert "No es el ticker" in aviso
    # A dónde va, y por qué.
    assert "servidores de Mistral" in aviso
    assert "no hay un modelo local" in aviso
    # Que queda registrado, con su modo y la clasificación sobrescrita.
    for rastro in ("registro", "modo", "clasificación", "escalado"):
        assert rastro in aviso, f"el aviso no dice que queda {rastro}"
    # Y va antes del botón, no después. El botón que importa es el de **este**
    # formulario: la pantalla principal abre con el del consejo (A13), y ese no
    # es el que este aviso acompaña.
    assert inicio < html.index('type="submit"', inicio)


def test_las_dos_casillas_son_dos_decisiones_distintas(cliente):
    html = _pantalla(cliente)

    # El texto lo dice con palabras: incluir la posición no es mandarla afuera.
    assert "dos decisiones distintas" in html
    # La segunda casilla depende de la primera, y se dice.
    assert "sólo cuenta si marcás la primera" in html


def test_enviar_con_la_cartera_pasa_las_dos_banderas(cliente, monkeypatch):
    sembrar()
    instalar(monkeypatch, guion=debate_completo() + [ok(CONSEJO)])
    modulo = shell._modulo_trading()
    original = modulo.analizar
    recibidas: dict = {}

    def espia(ticker, **kw):
        recibidas["ticker"] = ticker
        recibidas.update(kw)
        return original(ticker, **kw)

    monkeypatch.setattr(modulo, "analizar", espia)

    respuesta = _analizar_con_cartera(cliente)

    assert respuesta.status_code == 303, respuesta.text
    assert recibidas["ticker"] == "AAPL"
    assert recibidas["incluir_cartera"] is True
    assert recibidas["escalar"] is True


def test_sin_la_cartera_el_escalado_no_se_activa_aunque_llegue_marcado(
    cliente, monkeypatch
):
    sembrar()
    router = instalar(monkeypatch)

    respuesta = cliente.post(
        "/modulo/trading/analizar",
        data={"ticker": "AAPL", "escalar": "1"},
        follow_redirects=False,
    )

    assert respuesta.status_code == 303, respuesta.text
    html = _pantalla(cliente, respuesta.headers["location"].rsplit("=", 1)[1])
    # El informe dice la verdad: no se pidió la cartera y nada se escaló.
    assert "no incluida" in html
    assert "no se pidió" in html
    # Y la prueba de fondo: no salió ni un pedido `private`.
    assert router.del_consejo() == []
    assert router.escalados == [None] * 4


def test_un_informe_escalado_dice_que_salio_a_mistral(cliente, monkeypatch):
    sembrar()
    # El local no está: el router rechaza el pedido `private` y el reintento
    # explícito —con su `Escalado`— sale.
    instalar(monkeypatch, guion=debate_completo() + [rechazo(), ok(CONSEJO)])

    html = _informe_con_cartera(cliente)

    # La insignia de la tarjeta y la cabecera del informe lo dicen con palabras.
    assert "salió a Mistral" in html
    assert html.count("salió a Mistral") >= 2
    assert CONSEJO in html
    # Sigue sin una línea de JavaScript.
    assert "<script" not in html.lower()


def test_un_consejo_del_modelo_local_no_dice_que_salio(cliente, monkeypatch):
    sembrar()
    instalar(monkeypatch, guion=debate_completo() + [ok(CONSEJO, clasificacion="private")])

    html = _informe_con_cartera(cliente)

    assert CONSEJO in html
    assert "modelo local" in html
    assert "salió a Mistral" not in html


def test_un_informe_sin_cartera_no_pinta_el_consejo(cliente, monkeypatch):
    sembrar()
    instalar(monkeypatch)

    html = _informe(cliente)

    # Una tarjeta de consejo vacía se leería como «el modelo no tenía nada que
    # decir», que es otra cosa: no se pinta.
    assert "El consejo sobre tu cartera" not in html
    assert "trading-consejo" not in html
    assert "modelo local" not in html


def test_la_cabecera_del_informe_dice_si_la_cartera_estuvo(cliente, monkeypatch):
    sembrar()
    instalar(monkeypatch)

    html = _informe(cliente)

    # Alguien que abre un informe viejo tiene que poder saber si sus posiciones
    # estaban dentro.
    assert "<dt>Cartera</dt>" in html
    assert "no incluida" in html
    assert "<dt>Escalado</dt>" in html
    assert "no se pidió" in html


def test_el_bloque_de_estilos_apaga_la_segunda_casilla_sin_la_primera():
    """La dependencia es CSS; el guard de verdad es del servidor."""
    bloque = _bloque_del_analisis()

    assert ":has(" in bloque
    assert 'input[name="incluir_cartera"]:not(:checked)' in bloque
    assert ".trading-casilla-dependiente" in bloque


# --- S4: la densidad por debajo de 600 px ------------------------------------
#
# El consejo es una fila por posición: el nombre, el ticker y la clase. En 328 px
# la clase, que va empujada al borde derecho, se queda sola en una segunda línea
# contra el margen. Por debajo de 600 px la fila se apila, y la clase sigue en ella:
# es lo que dice qué es la posición.

DENSIDAD = "/* --- Densidad por debajo de 600 px"


def _densidad() -> str:
    """El bloque de densidad: de su cabecera al final de la hoja."""
    assert DENSIDAD in CSS, "tokens.css no tiene el bloque de densidad de 600 px"
    return CSS[CSS.index(DENSIDAD):]


def _media_estrecha() -> str:
    """El cuerpo del `@media (max-width: 599px)` del bloque de densidad."""
    encontrado = re.search(r"@media \(max-width: 599px\) \{(.*?)\n\}", _densidad(), re.S)
    assert encontrado, "el bloque de densidad no declara la media query de 599 px"
    return encontrado.group(1)


def test_por_debajo_de_600_la_fila_de_la_posicion_se_apila_sin_perder_la_clase():
    # La regla vive en la sección del consejo, que es la última de la hoja: una
    # media query no suma especificidad y tiene que ir después de la que reemplaza.
    estrechos = re.findall(r"@media \(max-width: 599px\) \{(.*?)\n\}", CSS, re.S)
    assert estrechos, "la hoja no declara la densidad de 599 px"
    con_la_fila = [cuerpo for cuerpo in estrechos if ".consejo-posicion-cabecera" in cuerpo]
    assert con_la_fila, "la fila de la posición no se apila por debajo de 600 px"

    assert re.search(r"\.consejo-posicion-cabecera \{[^}]*display: grid;", con_la_fila[0]), (
        "la cabecera de la posición sigue en línea: la clase se empuja al borde"
    )
    assert re.search(r"\.consejo-posicion-clase \{[^}]*margin-left: 0;", con_la_fila[0])

    plantilla = (RAIZ / "ui" / "templates" / "trading.html").read_text(encoding="utf-8")
    assert '<span class="consejo-posicion-clase">' in plantilla, (
        "la fila apilada se quedó sin la clase de la posición"
    )
    assert not re.search(
        r"\.consejo-posicion-(?:nombre|ticker|clase|motivo)[^{]*\{[^}]*display:\s*none",
        _densidad(),
    ), "la fila apilada esconde un dato de la posición"


# --- Las dos lecturas de un ticker: informe y consejo -----------------------
#
# Un mismo ticker se analiza por dos caminos que no se hablan: el informe, con un
# rating de cinco niveles, y el consejo por posición, con un veredicto de tres
# palabras. La pantalla enseña las dos cuando las dos existen, cada una con su
# fecha, y marca la del `creado` posterior como la que vale hoy. No se elige, no
# se promedia y no se traduce: la desfasada ofrece volver a correrla, que es la
# única forma de resolver la contradicción.


def _guardar_informe(ticker: str = "AAPL", rating: str = "Mantener",
                     creado: str = "2026-11-08T09:00:00+00:00",
                     fecha: str = "2026-11-08") -> int:
    """Un informe guardado por la puerta pública, con su `creado` a mano."""
    conn = shell.abrir_conexion()
    try:
        return s.guardar(conn, {
            "ticker": ticker, "fecha": fecha, "creado": creado,
            "rating": rating, "proveedor": "mistral", "modelo": "modelo",
            "tokens_entrada": 1, "tokens_salida": 2, "llamadas": 3,
            "secciones": {"tecnico": "t", "decision": "d"},
        })
    finally:
        conn.close()


def _guardar_consejo(ticker: str = "AAPL", instrumento: str = "Apple",
                     veredicto: str = "comprar") -> dict:
    """Una corrida del consejo guardada por la puerta pública."""
    conn = shell.abrir_conexion()
    try:
        return s.guardar_consejo(conn, {
            "proveedor": "mistral", "modelo": "modelo", "llamadas_red": 0,
            "posiciones": [{
                "instrumento": instrumento, "ticker": ticker,
                "clase": "accion", "clase_analisis": "accion",
                "veredicto": veredicto, "motivo": "porque sí",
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


# El bloque compartido: un `section` sin `section` adentro, así que el primer
# cierre es el suyo.
_BLOQUE_CONTRADICCION = re.compile(
    r'(<section class="card trading-seccion trading-contradiccion">.*?</section>)',
    re.S,
)


def _contradiccion(html: str) -> str:
    """El bloque de las dos lecturas, para afirmar sobre él y no sobre la página."""
    encontrado = _BLOQUE_CONTRADICCION.search(html)
    assert encontrado, "la pantalla no pinta el bloque de las dos lecturas"
    return encontrado.group(1)


def _lado(bloque: str, tipo: str) -> str:
    """Un lado del bloque: el `informe` o el `consejo`, con su marca y su fecha."""
    encontrado = re.search(
        rf'<div class="trading-contradiccion-{tipo}">(.*?)</div>', bloque, re.S
    )
    assert encontrado, f"el bloque no tiene el lado {tipo}"
    return encontrado.group(1)


def test_las_dos_lecturas_se_ensenan_cada_una_con_su_fecha(cliente):
    """(a) Con las dos, se ven las dos palabras y las dos fechas."""
    corrida = _guardar_consejo(ticker="AAPL", veredicto="comprar")
    informe_id = _guardar_informe(
        ticker="AAPL", rating="Mantener",
        creado="2026-11-08T09:00:00+00:00",
    )

    bloque = _contradiccion(_pantalla(cliente, str(informe_id)))

    assert "Mantener" in _lado(bloque, "informe")
    assert "2026-11-08T09:00:00+00:00" in _lado(bloque, "informe")
    assert "comprar" in _lado(bloque, "consejo")
    assert corrida["creado"] in _lado(bloque, "consejo")


def test_la_mas_reciente_vale_hoy_y_la_otra_queda_desfasada(cliente):
    """(b) Manda el `creado` posterior; la otra se marca desfasada y ofrece rehacerla."""
    # El informe es posterior: manda el informe y el consejo queda desfasado.
    _guardar_consejo(ticker="AAPL", veredicto="comprar")
    informe_id = _guardar_informe(
        ticker="AAPL", rating="Mantener",
        creado="2099-01-01T00:00:00+00:00",
    )

    bloque = _contradiccion(_pantalla(cliente, str(informe_id)))

    assert "vale hoy" in _lado(bloque, "informe")
    assert "desfasado" in _lado(bloque, "consejo")
    assert "2099-01-01T00:00:00+00:00" in _lado(bloque, "informe")
    assert 'action="/modulo/trading/consejo"' in bloque
    assert "Volver a correr el consejo" in bloque

    # Y al revés: un informe viejo y un consejo nuevo, en la pantalla del consejo.
    _guardar_informe(ticker="MSFT", rating="Venta",
                     creado="2020-01-01T00:00:00+00:00")
    _guardar_consejo(ticker="MSFT", instrumento="Microsoft",
                     veredicto="mantener")

    bloque = _contradiccion(cliente.get("/modulo/trading/consejo").text)

    assert "vale hoy" in _lado(bloque, "consejo")
    assert "desfasado" in _lado(bloque, "informe")
    assert 'action="/modulo/trading/analizar"' in bloque
    assert 'name="ticker" value="MSFT"' in bloque


def test_una_sola_lectura_no_anade_nada(cliente):
    """(c) Sin la otra, no hay bloque ni aviso de algo que no existe."""
    informe_id = _guardar_informe(ticker="AAPL", rating="Mantener")

    assert "trading-contradiccion" not in _pantalla(cliente, str(informe_id))

    _guardar_consejo(ticker="MSFT", instrumento="Microsoft", veredicto="vender")

    assert "trading-contradiccion" not in cliente.get("/modulo/trading/consejo").text


def test_no_se_promedia_ni_se_traduce_el_rating(cliente):
    """(d) Cada escala se enseña con su palabra: ni traducción ni media."""
    _guardar_informe(ticker="AAPL", rating="Sobreponderar",
                     creado="2020-01-01T00:00:00+00:00")
    _guardar_consejo(ticker="AAPL", veredicto="vender")

    bloque = _contradiccion(cliente.get("/modulo/trading/consejo").text)

    assert "Sobreponderar" in _lado(bloque, "informe")
    assert "vender" in _lado(bloque, "consejo")
    # El rating no se convierte en una palabra del veredicto...
    for traducido in ("comprar", "mantener", "vender"):
        assert traducido not in _lado(bloque, "informe")
    # ...ni el veredicto se convierte en un nivel del rating.
    assert "Sobreponderar" not in _lado(bloque, "consejo")
    # Y no aparece una tercera palabra inventada por promediar las dos.
    assert "media" not in bloque.lower()


def test_dos_lecturas_del_mismo_dia_deciden_por_el_creado_completo(cliente):
    """Dos del mismo día no empatan por el día: manda la hora del `creado`."""
    corrida = _guardar_consejo(ticker="AAPL", veredicto="comprar")
    instante = datetime.fromisoformat(corrida["creado"])
    # Un segundo después o antes, sin cambiar de día, para que el orden sea el
    # del `creado` completo y no el del día.
    if instante.hour < 12:
        creado = (instante + timedelta(seconds=1)).isoformat()
        vigente = "informe"
    else:
        creado = (instante - timedelta(seconds=1)).isoformat()
        vigente = "consejo"
    informe_id = _guardar_informe(ticker="AAPL", rating="Mantener", creado=creado)

    bloque = _contradiccion(_pantalla(cliente, str(informe_id)))

    assert vigente == (
        "informe" if "vale hoy" in _lado(bloque, "informe") else "consejo"
    )
    assert bloque.count("vale hoy") == 1
    # La marca de desfasado va en un solo lado: el otro es el que vale hoy.
    assert ("desfasado" in _lado(bloque, "informe")) != (
        "desfasado" in _lado(bloque, "consejo")
    )


def test_sin_fecha_no_se_inventa_un_ganador(cliente):
    """Un `creado` vacío no se rellena: se dice que no consta y no hay ganador."""
    _guardar_consejo(ticker="AAPL", veredicto="comprar")
    informe_id = _guardar_informe(ticker="AAPL", rating="Mantener", creado="")

    bloque = _contradiccion(_pantalla(cliente, str(informe_id)))

    assert "fecha no consta" in _lado(bloque, "informe")
    assert "vale hoy" not in bloque
    assert "desfasado" not in bloque
    assert "No consta la fecha de las dos" in bloque
