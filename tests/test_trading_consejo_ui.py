"""UI del consejo por posición: la cartera entera con su veredicto (T8).

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca. **Ningún test
toca la red ni llama a un LLM**: las tres fuentes externas se sustituyen por
transportes falsos y el router por un doble con guion, igual que en
`tests/test_trading_ui.py`.

Lo que se prueba es lo que puede romperse en silencio:

  - Una fila por posición, con su palabra, su motivo y la insignia de lo que la
    posición **es**: un fondo es un fondo, un índice es un índice y una materia
    es una materia (L8, L9).
  - Una posición que no se pudo analizar dice su motivo y **no** lleva veredicto:
    nunca un `mantener` por defecto.
  - Un veredicto que la auditoría no sostuvo se marca distinto de uno que sí, y
    lo dice con la palabra, no sólo con el color.
  - La sección de redes se pinta siempre y, sin datos, dice **por qué** (S3).
  - Un GET no corre nada: ni una llamada al modelo, ni una corrida guardada.
  - El POST corre el consejo, lo guarda y redirige con **303**.
  - Una base vacía dice que todavía no hay nada, sin reventar.
"""

import json
import os
import re
import shutil
import tempfile
from collections import namedtuple
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-trading-consejo-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from core.router import Resultado, Uso  # noqa: E402
from modules import registry  # noqa: E402
from modules.markets.service import (  # noqa: E402
    Operacion,
    guardar_cierres,
    guardar_precio,
    mapear,
    registrar,
)
from modules.trading import fundamentales, noticias, sentimiento  # noqa: E402
from modules.trading import service as s  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
CSS = (RAIZ / "ui" / "static" / "tokens.css").read_text(encoding="utf-8")

# Lo que `guardar_cierres` sabe guardar, con la forma del módulo Cartera.
Cierre = namedtuple("Cierre", "fecha precio maximo minimo")

# El fondo de la cartera real: su NAV se guarda bajo el ISIN y no está mapeado a
# ningún ticker (L9).
FONDO = "IE00BYX5MX67"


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


def sembrar(instrumento: str, clase: str, ticker: str = "", cierres: int = 30,
            moneda: str = "EUR") -> None:
    """Una posición real de la cartera, con su mapeo, su serie y su precio.

    Se siembra con `registrar`, `mapear` y `guardar_cierres` del módulo Cartera y
    no con SQL a mano: así el valor y el peso salen de las reglas de verdad y el
    resumen que se afirma es el que la pantalla de Cartera mostraría.

    `ticker` vacío es el caso de un fondo (L9). Un índice se siembra como una
    acción mapeada a un ticker que empieza con `^`, que es como lo reconoce
    `clasificar()`: el vocabulario de Cartera no tiene la clase `indice`.
    """
    conn = shell.abrir_conexion()
    try:
        registrar(conn, Operacion(
            fecha="2026-01-02", instrumento=instrumento, clase=clase,
            tipo="compra", cantidad=Decimal("2"), precio=Decimal("5"),
            moneda=moneda,
        ))
        if ticker:
            mapear(conn, instrumento, ticker, clase, moneda)
        if cierres:
            inicio = date(2026, 1, 1)
            guardar_cierres(conn, instrumento, [
                Cierre(
                    (inicio + timedelta(days=i)).isoformat(),
                    Decimal("10") + Decimal(i) / Decimal(4),
                    None, None,
                )
                for i in range(cierres)
            ])
        guardar_precio(conn, instrumento, Decimal("10"), moneda)
    finally:
        conn.close()


# --- Fakes de las fuentes y del router --------------------------------------

TICKERS_SEC = {"0": {"cik_str": 1045810, "ticker": "NVDA", "title": "NVIDIA Corporation"}}

HECHOS_SEC = {
    "cik": 1045810,
    "entityName": "NVIDIA Corporation",
    "facts": {
        "us-gaap": {
            "Assets": {"units": {"USD": [
                {"end": "2026-09-27", "val": 320272000000, "filed": "2026-10-31"},
            ]}},
        }
    },
}

NOTICIAS_YAHOO = {"news": [
    {"title": "Nvidia sube tras los resultados", "publisher": "Reuters",
     "link": "https://example.com/a", "providerPublishTime": 1794000000},
]}

FLUJO_STOCKTWITS = {"messages": [
    {"body": "$NVDA free cash flow", "created_at": "2026-11-08T20:59:38Z",
     "user": {"username": "oniv2k"},
     "entities": {"sentiment": {"basic": "Bullish"}}},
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


def ok(texto: str, entrada: int = 10, salida: int = 20) -> Resultado:
    """Un resultado bueno, con su uso medido y quién lo generó."""
    return Resultado(
        ok=True,
        respuesta=texto,
        uso=Uso(prompt_tokens=entrada, completion_tokens=salida),
        proveedor="mistral",
        modelo="mistral-large-latest",
        clasificacion="public",
    )


class RouterFalso:
    """Un router con guion: devuelve lo que se le dio, en orden, y se acuerda.

    Si el guion se acaba, revienta: una llamada de más es un fallo de la
    pantalla, no algo que el doble deba tapar. `peticiones` es lo que permite
    afirmar que un GET no llamó a nadie.
    """

    def __init__(self, guion: list):
        self.guion = list(guion)
        self.peticiones: list = []

    def enviar(self, peticion, *, escalado=None):
        self.peticiones.append(peticion)
        if not self.guion:
            raise AssertionError(
                f"llamada de más al router: van {len(self.peticiones)}"
            )
        return self.guion.pop(0)


def debate(decision: str) -> list:
    """Las cuatro etapas del debate de un lote: toro, oso, riesgo y gestor."""
    return [
        ok("El argumento alcista sale de los informes del lote."),
        ok("El argumento bajista también, y rebate al alcista."),
        ok("El riesgo está en lo que los informes no dicen."),
        ok(decision),
    ]


def instalar(monkeypatch, *, guion=None) -> tuple:
    """Pone los transportes falsos y el router de mentira en su sitio.

    El router se inyecta en `_router_por_defecto` del servicio, que es lo que
    `consejo_posiciones()` usa cuando nadie le pasa uno: la ruta de la app no le
    pasa ninguno, así que ésta es la costura por la que el test evita la red y el
    LLM sin tocar el ABI.
    """
    sec = TransporteFalso({
        "company_tickers.json": json.dumps(TICKERS_SEC),
        "companyfacts": json.dumps(HECHOS_SEC),
    })
    yahoo = TransporteFalso({"v1/finance/search": json.dumps(NOTICIAS_YAHOO)})
    twits = TransporteFalso({"streams/symbol": json.dumps(FLUJO_STOCKTWITS)})
    monkeypatch.setattr(fundamentales, "TransporteHTTP", lambda: sec)
    monkeypatch.setattr(noticias, "TransporteHTTP", lambda: yahoo)
    monkeypatch.setattr(sentimiento, "TransporteHTTP", lambda: twits)
    router = RouterFalso(
        debate("NVDA: mantener — el cierre no cambió de tendencia.") if guion is None
        else guion
    )
    monkeypatch.setattr(s, "_router_por_defecto", lambda conn=None: router)
    return router, sec, yahoo, twits


# --- Los ayudantes de la pantalla -------------------------------------------

# Una fila de la tabla de posiciones, con su etiqueta de apertura adentro: la
# marca de «sin respaldo» es una clase de la fila, no un texto de su contenido.
# Las filas no llevan `div` adentro, así que el corte es seguro y no hace falta un
# parser de HTML en el test.
# Las filas de un bloque de veredicto. La cabecera del bloque no es una fila:
# el veredicto vive ahí, no en cada posición.
_FILA = re.compile(r'(<article class="consejo-posicion">.*?</article>)', re.S)


def _bloque_de(html: str, instrumento: str) -> str:
    """La palabra del veredicto del bloque que contiene esa posición.

    El veredicto dejó de ser un chip por fila y pasó a ser la sección: afirmar
    sobre él es afirmar sobre el bloque, no sobre la fila.
    """
    for trozo in html.split('class="consejo-seccion"')[1:]:
        if instrumento in trozo:
            encontrado = re.search(r'consejo-seccion-titulo">([^<]+)<', trozo)
            return encontrado.group(1).lower() if encontrado else ""
    return ""


def _pantalla(cliente) -> str:
    """El HTML de la pantalla del consejo."""
    respuesta = cliente.get("/modulo/trading/consejo")
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.text


def _filas(html: str) -> list[str]:
    """Las filas de posición de todos los bloques de veredicto."""
    return _FILA.findall(html)


def _fila_de(html: str, instrumento: str) -> str:
    """La fila de una posición, para afirmar sobre ella y no sobre la página."""
    for fila in _FILA.findall(html):
        if instrumento in fila:
            return fila
    raise AssertionError(f"no hay ninguna fila para {instrumento}")


def _correr(cliente):
    """El POST del formulario, sin seguir el redirect para poder mirarlo."""
    return cliente.post("/modulo/trading/consejo", follow_redirects=False)


def _corrida(cliente, monkeypatch, *, guion=None) -> tuple:
    """Corre el consejo y devuelve `(html de la pantalla, router, transportes)`."""
    router, sec, yahoo, twits = instalar(monkeypatch, guion=guion)
    respuesta = _correr(cliente)
    assert respuesta.status_code == 303, respuesta.text
    return _pantalla(cliente), router, (sec, yahoo, twits)


# --- Una fila por posición ---------------------------------------------------


def test_una_fila_por_posicion_con_su_veredicto_y_su_insignia(cliente, monkeypatch):
    """S1: cada posición de la cartera sale con su palabra y su clase.

    La insignia dice lo que la posición **es**: un fondo es un fondo, un índice es
    un índice y una materia es una materia (L8). Colapsarlas en «otro» sería una
    mentira en la única etiqueta que el usuario lee de un vistazo.
    """
    sembrar("NVDA", "accion", "NVDA")
    sembrar(FONDO, "fondo")
    sembrar("Platino", "materia", "PL=F")
    sembrar("SP500", "accion", "^GSPC")

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: vender — el margen se comprime.\n"
        f"{FONDO}: comprar — la tendencia de su serie acompaña.\n"
        "PL=F: mantener — el precio no cambió de tendencia.\n"
        "^GSPC: comprar — el cierre sostiene la suba."
    ))

    # Una fila por posición, repartidas en sus bloques.
    assert len(_filas(html)) == 4

    for instrumento, clase, veredicto in (
        ("NVDA", "accion", "vender"),
        (FONDO, "fondo", "comprar"),
        ("Platino", "materia", "mantener"),
        ("SP500", "indice", "comprar"),
    ):
        fila = _fila_de(html, instrumento)
        assert f'<span class="consejo-posicion-clase">{clase}</span>' in fila, (
            f"{instrumento} no lleva su insignia de clase {clase}"
        )
        # El veredicto es la sección: cada posición cae en el bloque de la suya.
        assert _bloque_de(html, instrumento) == veredicto, (
            f"{instrumento} no está en el bloque de {veredicto}"
        )

    # El motivo de cada uno, en su fila y no en la del vecino.
    assert "el margen se comprime" in _fila_de(html, "NVDA")
    assert "la tendencia de su serie acompaña" in _fila_de(html, FONDO)
    assert "el margen se comprime" not in _fila_de(html, FONDO)
    # El resumen es el que se guardó: cuatro veredictos, todos respaldados.
    assert "4 respaldados · 0 sin respaldo · 0 sin auditar" in html


def test_una_posicion_sin_analizar_lleva_su_clase_y_su_motivo_sin_veredicto(
    cliente, monkeypatch
):
    """Un fondo con un cierre no recibe un «mantener»: recibe su motivo (L9)."""
    sembrar("NVDA", "accion", "NVDA")
    sembrar(FONDO, "fondo", cierres=1)

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia."
    ))

    # No es una fila: está agrupada por motivo, con su cuenta y su nombre.
    assert _bloque_de(html, FONDO) == "sin analizar"
    assert "serie insuficiente: 1 de 20 cierres" in html
    assert FONDO in html
    # Y ninguna de las tres palabras de S1 la toca: no se rellena el hueco.
    for fila in _FILA.findall(html):
        if FONDO in fila:
            raise AssertionError("un fondo sin serie no puede tener fila de veredicto")
    # El resumen la cuenta como no analizada, no como «sin veredicto».
    assert "Sin analizar" in html
    assert "1 respaldados · 0 sin respaldo · 0 sin auditar" in html


def test_un_veredicto_sin_respaldo_se_marca_distinto_de_uno_respaldado(
    cliente, monkeypatch
):
    """T5: lo que la auditoría no sostuvo no se lee igual que lo que sí.

    La cifra inventada no está en los informes de NVDA, así que su veredicto
    queda sin respaldo. Se marca en el borde y en el tinte del sistema **y** con
    la palabra: el color no sustituye al texto.
    """
    sembrar("NVDA", "accion", "NVDA")
    sembrar("MSFT", "accion", "MSFT")

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: vender — el múltiplo es 9999999.\n"
        "MSFT: comprar — el flujo de caja libre sostiene el múltiplo."
    ))

    sin_respaldo = _fila_de(html, "NVDA")
    respaldado = _fila_de(html, "MSFT")

    # La fila marcada lleva la clase del aviso y lo dice con la palabra.
    assert "consejo-posicion-aviso" in sin_respaldo
    assert 'class="consejo-posicion-aviso">' in sin_respaldo
    # La respaldada no lleva ni la marca ni la clase.
    assert "consejo-posicion-aviso" not in respaldado
    assert "sin respaldo" not in respaldado
    # El veredicto sigue escrito en su bloque: no se esconde, se marca.
    assert _bloque_de(html, "NVDA") == "vender"
    assert _bloque_de(html, "MSFT") == "comprar"
    # Y el resumen lo cuenta aparte.
    assert "1 respaldados · 1 sin respaldo · 0 sin auditar" in html


# --- La sección de redes, siempre y con su motivo ----------------------------


def test_la_seccion_de_redes_dice_por_que_no_hay_datos(cliente, monkeypatch):
    """S3: la lectura de redes no se descarta, y una sección vacía no se explica.

    La corrida guarda nueve campos por posición y el informe de redes no es uno
    de ellos (L14), así que no hay texto que pintar. Lo que la pantalla no puede
    hacer es dejar la sección en blanco: tiene que decir por qué.
    """
    sembrar("NVDA", "accion", "NVDA")
    sembrar(FONDO, "fondo")

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia.\n"
        f"{FONDO}: comprar — la tendencia de su serie acompaña."
    ))

    assert "La lectura de redes" in html
    assert "Sin datos, y este es el motivo." in html
    # El motivo de verdad: el texto no se guardó, la lectura sí se pidió.
    assert "el informe de redes no es uno de ellos" in html
    assert "Falta el texto, no la lectura" in html
    # Y a quién se le pidió: la acción sí, el fondo no, y se dice cuántos son.
    assert "Piden lectura de redes" in html
    assert "1 de 2" in html
    assert "(accion)" in html
    assert "Sin mensajes que leer" in html
    assert "fondo (1)" in html


def test_la_seccion_de_redes_se_pinta_tambien_sin_ninguna_corrida(cliente):
    """S3 no depende de que haya una corrida: la sección está y dice por qué."""
    html = _pantalla(cliente)

    assert "La lectura de redes" in html
    assert "Sin datos, y este es el motivo." in html
    assert "Todavía no hay ninguna corrida guardada" in html


# --- Mirar no corre nada, y correr es un POST -------------------------------


def test_un_get_no_corre_el_consejo_ni_guarda_una_corrida(cliente, monkeypatch):
    """Mirar no cuesta dinero: sin corrida guardada, el GET no llama a nadie."""
    sembrar("NVDA", "accion", "NVDA")
    router, sec, yahoo, twits = instalar(monkeypatch)

    html = _pantalla(cliente)

    # Ni una llamada al modelo, ni una petición a las fuentes.
    assert router.peticiones == []
    assert (sec.llamadas, yahoo.llamadas, twits.llamadas) == ([], [], [])
    # Y nada guardado: la pantalla ofrece correrlo.
    assert "Todavía no hay ninguna corrida del consejo" in html
    assert "Correr el consejo" in html
    assert "Corrida 1" not in html


def test_el_post_corre_el_consejo_lo_guarda_y_redirige_con_303(cliente, monkeypatch):
    """303 y no 200: un refresco del navegador no puede pagar otra corrida."""
    sembrar("NVDA", "accion", "NVDA")
    router, _, _, _ = instalar(monkeypatch)

    respuesta = _correr(cliente)

    assert respuesta.status_code == 303
    assert respuesta.headers["location"] == "/modulo/trading/consejo"
    # El debate de un lote de uno: una llamada por etapa (S4).
    assert len(router.peticiones) == 4

    html = _pantalla(cliente)
    assert "Corrida 1" in html
    assert _bloque_de(html, "NVDA") == "mantener"

    # Un refresco del GET no crea una segunda corrida.
    otra_vez = _pantalla(cliente)
    assert "Corrida 1" in otra_vez
    assert "Corrida 2" not in otra_vez
    assert len(router.peticiones) == 4


def test_el_post_sin_posiciones_no_guarda_una_corrida_vacia(cliente, monkeypatch):
    """Una cartera vacía no es una corrida de cero: es un motivo, y no se guarda."""
    instalar(monkeypatch)

    respuesta = _correr(cliente)

    assert respuesta.status_code == 200
    assert "No se pudo completar" in respuesta.text
    assert "ninguna posición" in respuesta.text
    # La pantalla sigue ofreciendo correrlo, sin una corrida de mentira.
    assert "Todavía no hay ninguna corrida del consejo" in respuesta.text


# --- Una base vacía y una pantalla sin JavaScript ---------------------------


def test_una_base_vacia_dice_que_todavia_no_hay_nada(cliente):
    """Sin cartera y sin corridas la página se pinta: no hay 500."""
    html = _pantalla(cliente)

    assert "Todavía no hay ninguna corrida del consejo" in html
    assert 'action="/modulo/trading/consejo"' in html
    # El aviso del coste, antes de pulsar y no después.
    # El aviso de coste va junto al boton, antes de pulsar.
    assert "cuesta unos 0,21 USD" in html
    assert html.index("cuesta dinero") < html.index('type="submit"')


def test_la_pantalla_del_consejo_no_tiene_javascript(cliente, monkeypatch):
    sembrar("NVDA", "accion", "NVDA")

    for html in (_pantalla(cliente), _corrida(cliente, monkeypatch)[0]):
        assert "<script" not in html.lower()
        assert "javascript:" not in html.lower()
        assert "onclick" not in html.lower()


# --- El bloque de estilos ----------------------------------------------------


def _bloque_del_consejo() -> str:
    """El bloque de la pantalla del consejo, desde su cabecera hasta el final."""
    marca = "/* --- El consejo por posición: la cartera entera con su veredicto"
    assert marca in CSS, "tokens.css no tiene el bloque del consejo"
    return CSS[CSS.index(marca):]


def test_el_bloque_del_consejo_no_añade_colores_literales():
    bloque = _bloque_del_consejo()

    assert not re.search(r"#[0-9A-Fa-f]{3,8}\b", bloque), (
        "el bloque del consejo usa un color literal: los colores son tokens"
    )
    assert "rgb(" not in bloque and "rgba(" not in bloque
    assert "hsl(" not in bloque and "hsla(" not in bloque


def test_el_bloque_del_consejo_no_define_ningun_token_nuevo():
    bloque = _bloque_del_consejo()

    assert not re.search(r"^\s*--[a-z0-9-]+\s*:", bloque, re.M)
    for nombre in sorted(set(re.findall(r"var\((--[a-z0-9-]+)\)", bloque))):
        assert re.search(rf"{re.escape(nombre)}\s*:", CSS), (
            f"el bloque del consejo usa {nombre}, que no está en tokens.css"
        )


def test_el_bloque_del_consejo_marca_lo_que_no_tiene_respaldo():
    """La distinción es borde y tinte del sistema, y la palabra sigue escrita."""
    bloque = _bloque_del_consejo()

    assert ".trading-fila-sin-respaldo" in bloque
    assert "border-left-color: var(--borde-aviso)" in bloque
    assert "background: var(--tinte-aviso)" in bloque


# --- Lo que se agregó al rediseñar la pantalla ------------------------------


def test_el_panel_dice_lo_que_tienes_por_clase_y_en_vivo(cliente, monkeypatch):
    """La composición se lee de la cartera, no de la corrida.

    Qué tienes es un hecho sobre la cartera: si saliera de la corrida, abrir la
    pantalla un lunes mostraría la cartera del viernes.
    """
    sembrar("NVDA", "accion", "NVDA")
    sembrar(FONDO, "fondo")
    sembrar("Platino", "materia", "PL=F")

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia."
    ))

    assert "Lo que tienes" in html
    # Una entrada de leyenda por clase, con su nombre y su cuenta.
    for clase in ("accion", "fondo", "materia"):
        assert f'<b>{clase}</b>' in html
    assert "consejo-barra" in html


def test_lo_que_no_se_pudo_analizar_se_agrupa_por_motivo(cliente, monkeypatch):
    """Dos fondos con el mismo motivo son una línea con un dos.

    Trece filas idénticas hay que saltearlas una por una; una línea con el
    trece se lee de un vistazo y dice lo mismo.
    """
    sembrar("NVDA", "accion", "NVDA")
    sembrar("IE00BYX5MX67", "fondo", cierres=1)
    sembrar("ES0173311103", "fondo", cierres=1)

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia."
    ))

    assert _bloque_de(html, "IE00BYX5MX67") == "sin analizar"
    # Un solo grupo con las dos, no dos grupos de una.
    grupos = html.split('class="consejo-grupo"')[1:]
    assert len(grupos) == 1, f"esperaba un grupo por motivo, hay {len(grupos)}"
    assert '<span class="consejo-grupo-cuenta">2</span>' in grupos[0]
    assert "IE00BYX5MX67" in grupos[0]
    assert "ES0173311103" in grupos[0]
