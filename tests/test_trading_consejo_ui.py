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
  - Análisis va justo debajo de Cartera en las dos barras de navegación (S1).
  - Lo que tienes se lee en una lista seguida, antes de las secciones por
    veredicto, y sólo con lo que sigue en la cartera (S2).
  - El botón que corre el consejo está en la cabecera, con su aviso de coste, y
    la cabecera dice si la última corrida es de hoy y a qué hora (S3, S4).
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
from datetime import date, datetime, timedelta, timezone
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
    """El bloque de la pantalla del consejo, de su cabecera a la siguiente.

    Antes llegaba hasta el final del fichero, así que cualquier sección añadida
    después quedaba dentro y sus tokens contaban como si fueran del consejo: el
    test se rompía por código que no era suyo. Las secciones de `tokens.css`
    empiezan con `/* ---`, así que el bloque acaba en la siguiente.
    """
    marca = "/* --- El consejo por posición: la cartera entera con su veredicto"
    assert marca in CSS, "tokens.css no tiene el bloque del consejo"
    inicio = CSS.index(marca)
    siguiente = CSS.find("/* ---", inicio + len(marca))
    return CSS[inicio:] if siguiente == -1 else CSS[inicio:siguiente]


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


# --- S1: Análisis, justo debajo de Cartera -----------------------------------


def _barras(html: str) -> list[list[str]]:
    """Los enlaces de cada barra de navegación, en el orden en que se pintan.

    La macro `navegacion()` se pinta dos veces —el `<details>` de móvil y la
    barra de escritorio—, así que el orden se afirma en las dos: arreglarlo en
    una sola dejaría la otra mintiendo.
    """
    barras = re.findall(r"<nav[^>]*>(.*?)</nav>", html, re.S)
    assert len(barras) == 2, f"esperaba dos barras de navegación, hay {len(barras)}"
    return [re.findall(r'href="([^"]+)"', barra) for barra in barras]


def test_analisis_va_justo_despues_de_cartera_en_las_dos_barras(cliente):
    """S1: «el análisis debe estar como módulo debajo de la cartera».

    El orden vive en el registro de módulos, no en la macro: la macro recorre el
    registro y se pinta dos veces desde el mismo sitio.
    """
    html = _pantalla(cliente)

    for enlaces in _barras(html):
        assert "/modulo/cartera" in enlaces, "la barra no tiene Cartera"
        posicion = enlaces.index("/modulo/cartera")
        assert enlaces[posicion + 1] == "/modulo/trading", (
            f"Análisis no va justo después de Cartera: {enlaces}"
        )


# --- S2: lo que tienes, en una lista seguida ---------------------------------

_LISTA = re.compile(r'<ul class="consejo-lista">(.*?)</ul>', re.S)


def _lista(html: str) -> str:
    """El trozo de HTML de la lista de posiciones."""
    encontrado = _LISTA.search(html)
    assert encontrado, "la pantalla del consejo no tiene la lista de posiciones"
    return encontrado.group(1)


def _filas_lista(html: str) -> list[str]:
    """Una entrada por posición de la lista, en el orden en que se leen."""
    return re.findall(
        r'<li class="consejo-lista-fila">(.*?)</li>', _lista(html), re.S
    )


def test_lo_que_tienes_se_lee_en_una_lista_seguida_despues_de_los_veredictos(
    cliente, monkeypatch
):
    """S2: instrumento, ticker, clase y veredicto, de un tirón.

    Las secciones por veredicto contestan «qué hacer»; la lista contesta «qué
    tengo». La lista iba **antes** de los veredictos y el usuario dijo que el
    consejo es lo que se viene a leer y que lo suyo no es el titular: ahora la
    lista es la evidencia que va debajo.
    """
    sembrar("NVDA", "accion", "NVDA")
    sembrar(FONDO, "fondo", cierres=1)

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia."
    ))

    filas = _filas_lista(html)
    assert len(filas) == 2, f"esperaba una fila por posición, hay {len(filas)}"
    # La lista va después de las secciones por veredicto: el consejo manda.
    assert html.index('class="consejo-seccion"') < html.index('class="consejo-lista"')

    nvda = next(fila for fila in filas if "NVDA" in fila)
    assert '<span class="consejo-lista-ticker">NVDA</span>' in nvda
    assert '<span class="consejo-lista-clase">accion</span>' in nvda
    assert '<span class="consejo-lista-veredicto">mantener</span>' in nvda

    fondo = next(fila for fila in filas if FONDO in fila)
    assert '<span class="consejo-lista-clase">fondo</span>' in fondo
    # Sin veredicto no se rellena con una de las tres palabras: se dice.
    assert '<span class="consejo-lista-veredicto">sin veredicto</span>' in fondo


def test_la_lista_no_incluye_una_posicion_que_ya_no_esta_en_la_cartera(
    cliente, monkeypatch
):
    """S2: «una posición que no está en la cartera no entra en esa lista».

    La corrida es una foto. Si la posición salió de la cartera después, la lista
    de lo que tienes no la sigue mostrando como propia —aunque su veredicto siga
    en la corrida, que es el registro de lo que se analizó ese día—.
    """
    sembrar("NVDA", "accion", "NVDA")
    sembrar("MSFT", "accion", "MSFT")

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia.\n"
        "MSFT: comprar — el cierre sostiene la tendencia."
    ))
    assert "MSFT" in _lista(html)

    # MSFT sale de la cartera después de la corrida.
    with shell.conexion() as conn:
        conn.execute(
            "DELETE FROM markets_operacion WHERE instrumento = ?", ("MSFT",)
        )

    html = _pantalla(cliente)

    assert "NVDA" in _lista(html)
    assert "MSFT" not in _lista(html)
    # La corrida no se toca: el veredicto de MSFT sigue en su sección.
    assert _bloque_de(html, "MSFT") == "comprar"


def test_la_lista_no_le_pone_veredicto_a_lo_que_entro_despues_de_la_corrida(
    cliente, monkeypatch
):
    """S2: una posición comprada después no tiene veredicto, y no se inventa."""
    sembrar("NVDA", "accion", "NVDA")

    _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia."
    ))
    sembrar("MSFT", "accion", "MSFT")

    html = _pantalla(cliente)

    assert "NVDA" in _lista(html)
    assert "MSFT" not in _lista(html)


# --- S3 y S4: el botón en la cabecera y el aviso de la corrida de hoy --------


def _creado() -> str:
    """El `creado` de la última corrida guardada, tal como se guardó."""
    with shell.conexion() as conn:
        return s.consejo_guardado(conn)["creado"]


def _hora_local(creado: str) -> str:
    """La hora del equipo a la que se guardó la corrida, como la lee el usuario."""
    instante = datetime.fromisoformat(creado.replace("Z", "+00:00"))
    return instante.astimezone().strftime("%H:%M")


def test_el_boton_que_corre_el_consejo_va_en_la_cabecera_con_su_aviso(
    cliente, monkeypatch
):
    """S3: el botón arriba, y el coste antes de pulsarlo."""
    sembrar("NVDA", "accion", "NVDA")

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia."
    ))

    assert html.index('action="/modulo/trading/consejo"') < html.index(
        'class="consejo-seccion"'
    ), "el botón sigue al final del documento"
    # El aviso de lo que cuesta, antes de pulsar.
    assert html.index("cuesta dinero") < html.index('type="submit"')
    assert "0,21 USD" in html


def test_la_cabecera_avisa_si_la_ultima_corrida_es_de_hoy_y_con_su_hora(
    cliente, monkeypatch
):
    """S4: «con un aviso si ya se ha hecho en el día», y el botón es una nueva."""
    sembrar("NVDA", "accion", "NVDA")

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia."
    ))

    hora = _hora_local(_creado())
    assert f"La última corrida es de hoy, a las {hora}" in html
    # El aviso va en la cabecera, no al pie.
    assert html.index("La última corrida es de hoy") < html.index(
        'class="consejo-seccion"'
    )
    # El botón se lee como una corrida nueva, no como la primera.
    assert ">Actualizar ahora<" in html
    assert ">Correr el consejo<" not in html


def test_la_cabecera_no_avisa_de_hoy_si_la_corrida_es_de_ayer(cliente, monkeypatch):
    """S4: el aviso es de hoy, no de «hay una corrida»."""
    sembrar("NVDA", "accion", "NVDA")

    _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia."
    ))
    ayer = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(
        timespec="seconds"
    )
    with shell.conexion() as conn:
        conn.execute("UPDATE trading_consejo SET creado = ?", (ayer,))

    html = _pantalla(cliente)

    assert "La última corrida es de hoy" not in html
    # La corrida sigue estando, y el botón sigue siendo una corrida nueva.
    assert "Corrida 1" in html
    assert ">Actualizar ahora<" in html


# --- El rediseño: el consejo primero, con su foto y su botón ----------------
#
# El usuario lo pidió con estas palabras: «El Consejo sobre mi cartera está muy
# pequeño y además me he metido y no está actualizado con el del día de hoy, así
# que no me gusta como está planteado ahora mismo la sección de análisis. Además
# con el propio análisis que devuelva debería de ser más visual, y no dejarlo
# abajo sobre lo que tengo». Y eligió cómo: «pudiendo hacerlo varias veces en el
# día solo si yo quiero (nadie más)».
#
# De ahí salen las cuatro reglas que se prueban acá: el consejo manda y lo que
# tienes es la evidencia, la foto dice de cuándo es, actualizar es un acto del
# usuario —sin guardia, sin espera y sin automatismo— y la aritmética es una
# barra con sus cifras en vez de una frase.


def _fecha_en_palabras(instante: datetime) -> str:
    """La fecha de una corrida en las palabras del usuario: «9 de noviembre».

    Se calcula acá y no se copia del módulo a propósito: la regla que se afirma
    es «el día y el mes en castellano, en la hora del equipo», y una prueba que
    copiara el código que la produce no probaría nada.
    """
    meses = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
             "agosto", "septiembre", "octubre", "noviembre", "diciembre")
    local = instante.astimezone()
    return f"{local.day} de {meses[local.month - 1]}"


def _mover_la_corrida(creado: str) -> None:
    """Mueve la última corrida a otro instante: la foto, sin volver a correrla."""
    with shell.conexion() as conn:
        conn.execute("UPDATE trading_consejo SET creado = ?", (creado,))


def test_el_consejo_va_antes_que_mis_posiciones(cliente, monkeypatch):
    """El consejo es la razón de la pantalla; «Mis posiciones» es la evidencia.

    La pantalla abría con la lista de lo que tienes y el consejo quedaba debajo,
    en 22 px: se leía como una nota al pie de la cartera.
    """
    sembrar("NVDA", "accion", "NVDA")
    sembrar(FONDO, "fondo")

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia."
    ))

    posiciones = html.index("Mis posiciones")

    assert html.index('class="consejo-resumen"') < posiciones, (
        "el resumen del consejo sigue debajo de lo que tienes"
    )
    assert html.index('class="consejo-seccion"') < posiciones, (
        "el consejo por posición sigue debajo de lo que tienes"
    )


def test_la_foto_dice_de_cuando_es_y_no_se_calla_la_fecha(cliente, monkeypatch):
    """La pantalla lee la última corrida: tiene que decir de cuándo es.

    «me he metido y no está actualizado con el del día de hoy»: la foto de hoy
    se anuncia como de hoy y no lleva una fecha de otro día; la de otro día dice
    qué día fue, en las palabras del usuario.
    """
    sembrar("NVDA", "accion", "NVDA")

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia."
    ))

    # De hoy: se dice que es de hoy, y no se le inventa una fecha pasada.
    assert "La última corrida es de hoy" in html
    assert "Esta foto es del" not in html

    # De otro día: la fecha en palabras, y el aviso de hoy desaparece.
    vieja = datetime(2024, 3, 15, 9, 0, tzinfo=timezone.utc)
    _mover_la_corrida(vieja.isoformat(timespec="seconds"))

    html = _pantalla(cliente)

    assert f"Esta foto es del {_fecha_en_palabras(vieja)}" in html
    assert "La última corrida es de hoy" not in html


def test_el_boton_es_un_formulario_post_y_nada_corre_solo(cliente, monkeypatch):
    """Actualizar es un acto del usuario: sin guardia, sin espera, sin automatismo.

    «pudiendo hacerlo varias veces en el día solo si yo quiero (nadie más)»: el
    formulario hace POST, el botón no tiene tope ni enfriamiento, y no hay nada
    en el documento que dispare la corrida por su cuenta.
    """
    sembrar("NVDA", "accion", "NVDA")

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia."
    ))

    assert '<form method="post" action="/modulo/trading/consejo">' in html
    assert (
        '<button class="btn primary" type="submit">Actualizar ahora</button>' in html
    )

    # Nada lo dispara solo: ni script, ni temporizador, ni recarga de la página.
    for disparo in ("<script", "onload", "onclick", "setinterval", "settimeout",
                    'http-equiv="refresh"'):
        assert disparo not in html.lower(), (
            f"la pantalla se dispara sola: {disparo}"
        )


def test_el_resumen_lleva_sus_cifras_al_lado_de_la_barra(cliente, monkeypatch):
    """La aritmética es una barra con sus cuentas, no una frase que hay que leer."""
    sembrar("NVDA", "accion", "NVDA")
    sembrar("MSFT", "accion", "MSFT")
    sembrar("Platino", "materia", "PL=F")

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: vender — el margen se comprime.\n"
        "MSFT: comprar — el cierre sostiene la tendencia.\n"
        "PL=F: mantener — el precio no cambió de tendencia."
    ))

    barra = html.index('class="consejo-barra-veredicto"')
    cifras = html.index('class="consejo-resumen-cifras"')
    assert barra < cifras, "las cifras no están al lado de la barra"

    # Una cifra por veredicto, en el orden de la decisión y con su cuenta.
    assert re.findall(
        r'<span class="consejo-resumen-n">(\d+)</span>\s*'
        r'<span class="consejo-resumen-q">([^<]+)</span>',
        html[cifras:],
    ) == [("1", "vender"), ("1", "comprar"), ("1", "mantener")]


def test_el_consejo_no_lleva_script_dentro_de_su_seccion(cliente, monkeypatch):
    """El resto de la app puede tener su JavaScript; el consejo no lo necesita.

    Todo lo que hace la pantalla es un formulario que hace POST y enlaces. Un
    `<script>` acá sería algo que corre sin que el usuario lo pida.
    """
    sembrar("NVDA", "accion", "NVDA")

    html, _, _ = _corrida(cliente, monkeypatch, guion=debate(
        "NVDA: mantener — el cierre no cambió de tendencia."
    ))

    inicio = html.index("<h1>El consejo de tu cartera</h1>")
    seccion = html[inicio:html.index("</main>", inicio)]

    assert seccion, "no se encontró la sección del consejo"
    assert "<script" not in seccion.lower()
    assert "javascript:" not in seccion.lower()
    assert "onclick" not in seccion.lower()
