"""Titulares recientes de un instrumento, desde la búsqueda de Yahoo Finance.

Todos los tests usan un **transporte inyectado**: ninguno toca la red. Las
respuestas de ejemplo tienen la forma real del endpoint de búsqueda de Yahoo
(`/v1/finance/search`), recortada a lo que el módulo lee. El sobre importa: la
respuesta trae `quotes`, `nav`, `lists` y una decena de `timeTakenFor*` que el
módulo **no** toca, y un test que sólo probara un JSON mínimo no probaría que el
módulo los ignora.

Lo que se fija acá son las reglas, no el camino feliz:

  - Un titular sin enlace http/https se descarta; no se reescribe el enlace para
    que pase. Es la lección del Reader, aplicada otra vez.
  - Sin noticias, la lista va vacía **y** con un error: «no hay noticias hoy» y
    «no se pudo leer» son afirmaciones distintas y no se pueden confundir.
  - `publicado` es una fecha ISO, o `""` si la fuente no dio marca de tiempo.
    Nunca se adivina una fecha.
  - El titular se recorta, no se resume: un titular es un titular.
  - Nada lanza. Ni una red caída ni un JSON roto: `error` en español.
"""

from __future__ import annotations

import json
import urllib.error

import pytest

from modules.trading import noticias as n

# --- Fixtures con la forma real de la búsqueda de Yahoo ----------------------

ENLACE = "https://finance.yahoo.com/markets/stocks/articles/ejemplo-195000082.html"


def item(titulo: str, marca: object = 1794171544, *,
         enlace: object = ENLACE, fuente: object = "Yahoo Finance") -> dict:
    """Un elemento de `news`, con los campos que Yahoo manda de verdad.

    `marca` es `providerPublishTime`, un epoch en segundos. Con `marca=None` el
    campo **no** se incluye, que es el caso de «la fuente no dio fecha».
    """
    bruto = {
        "uuid": "283e1bd9-349e-390b-a32b-b4ed9a9034f3",
        "title": titulo,
        "publisher": fuente,
        "link": enlace,
        "type": "STORY",
        "thumbnail": {
            "resolutions": [
                {"url": "https://media.zenfs.com/en/x.jpg", "width": 1000,
                 "height": 563, "tag": "original"},
            ]
        },
        "relatedTickers": ["MSFT", "AAPL"],
    }
    if marca is not None:
        bruto["providerPublishTime"] = marca
    return bruto


def respuesta(*noticias: dict) -> dict:
    """El sobre completo de `/v1/finance/search`, con lo que el módulo ignora."""
    return {
        "explains": [],
        "count": len(noticias),
        "quotes": [],
        "news": list(noticias),
        "nav": [],
        "lists": [],
        "researchReports": [],
        "screenerFieldResults": [],
        "totalTime": 173,
        "timeTakenForQuotes": 413,
        "timeTakenForNews": 600,
        "timeTakenForAlgowatchlist": 400,
    }


# Tres titulares con fechas distintas, ya en orden: el más nuevo primero.
TRES = respuesta(
    item("Dow Jones Futures Loom For Damaged Market", 1794171544,
         fuente="Investor's Business Daily"),
    item("This Is the Best-Performing Magnificent Seven Stock", 1794085144,
         fuente="Motley Fool"),
    item("Tesla Isn't a Mag-7 Stock. This Is.", 1793998744,
         fuente="Barrons.com"),
)


class TransporteFalso:
    """Transporte inyectado: devuelve el cuerpo que corresponda a la URL.

    Guarda las URLs pedidas para poder afirmar qué se llamó y qué no.
    """

    def __init__(self, respuestas: dict[str, str] | None = None, cuerpo: str = ""):
        self.respuestas = respuestas or {}
        self.cuerpo = cuerpo
        self.llamadas: list[str] = []

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        self.llamadas.append(url)
        for fragmento, cuerpo in self.respuestas.items():
            if fragmento in url:
                return cuerpo
        return self.cuerpo


class TransporteQueFalla:
    """Una red caída: el módulo no puede dejarla escapar."""

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        raise OSError("sin ruta al host")


class TransporteConHTTPError:
    """Yahoo contestando 429, que es lo que hace sin un `User-Agent` propio."""

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", None, None)


def transporte(datos: dict = TRES) -> TransporteFalso:
    return TransporteFalso(cuerpo=json.dumps(datos))


# --- El camino que funciona --------------------------------------------------

def test_devuelve_los_titulares_en_orden_con_sus_campos():
    r = n.titulares("AAPL", transporte=transporte())

    assert r["error"] == ""
    assert r["ticker"] == "AAPL"
    assert r["noticias"] == [
        {
            "titulo": "Dow Jones Futures Loom For Damaged Market",
            "fuente": "Investor's Business Daily",
            "publicado": "2026-11-08",
            "enlace": ENLACE,
        },
        {
            "titulo": "This Is the Best-Performing Magnificent Seven Stock",
            "fuente": "Motley Fool",
            "publicado": "2026-11-07",
            "enlace": ENLACE,
        },
        {
            "titulo": "Tesla Isn't a Mag-7 Stock. This Is.",
            "fuente": "Barrons.com",
            "publicado": "2026-11-06",
            "enlace": ENLACE,
        },
    ]


def test_cada_noticia_tiene_exactamente_los_cuatro_campos():
    r = n.titulares("AAPL", transporte=transporte())
    for noticia in r["noticias"]:
        assert set(noticia) == {"titulo", "fuente", "publicado", "enlace"}
        assert all(isinstance(valor, str) for valor in noticia.values())


def test_la_forma_es_la_misma_siempre():
    # La pantalla no tiene que distinguir éxito de fallo para leer el dict.
    bueno = n.titulares("AAPL", transporte=transporte())
    malo = n.titulares("AAPL", transporte=TransporteQueFalla())
    for r in (bueno, malo):
        assert set(r) == {"ticker", "noticias", "error"}
        assert isinstance(r["ticker"], str)
        assert isinstance(r["noticias"], list)
        assert isinstance(r["error"], str)


def test_el_publicado_es_la_fecha_iso_del_epoch():
    # 1794171544 es 2026-11-08T20:59:04Z. Se informa el día, en ISO.
    r = n.titulares("AAPL", transporte=transporte(respuesta(item("Algo", 1794171544))))
    assert r["noticias"][0]["publicado"] == "2026-11-08"


def test_un_epoch_imposible_deja_el_publicado_vacio():
    # No se adivina una fecha: si la marca no se puede convertir, va vacío.
    r = n.titulares(
        "AAPL",
        transporte=transporte(respuesta(item("Algo", 99999999999999999999))),
    )
    assert r["error"] == ""
    assert r["noticias"][0]["publicado"] == ""


# --- Orden -------------------------------------------------------------------

def test_el_mas_reciente_va_primero_aunque_la_fuente_venga_al_reves():
    al_reves = respuesta(
        item("Viejo", 1793998744),
        item("Nuevo", 1794171544),
        item("Medio", 1794085144),
    )
    r = n.titulares("AAPL", transporte=transporte(al_reves))
    assert [x["titulo"] for x in r["noticias"]] == ["Nuevo", "Medio", "Viejo"]


def test_sin_fechas_se_respeta_el_orden_de_la_fuente():
    # Sin marca de tiempo no hay forma de ordenar por fecha, y reordenar por
    # nada sería inventar un orden. Se deja el que dio la fuente.
    sin_fechas = respuesta(
        item("Primero", None),
        item("Segundo", None),
        item("Tercero", None),
    )
    r = n.titulares("AAPL", transporte=transporte(sin_fechas))
    assert r["error"] == ""
    assert [x["titulo"] for x in r["noticias"]] == ["Primero", "Segundo", "Tercero"]
    assert all(x["publicado"] == "" for x in r["noticias"])


# --- Sin noticias no es lo mismo que sin error -------------------------------

def test_una_respuesta_sin_noticias_da_lista_vacia_y_error():
    # Una lista vacía sin error se leería como «hoy no hay noticias», que es
    # otra afirmación. Tiene que decir por qué está vacía.
    r = n.titulares("AAPL", transporte=transporte(respuesta()))

    assert r["noticias"] == []
    assert r["error"] != ""
    assert "AAPL" in r["error"]


def test_una_respuesta_sin_la_clave_news_dice_lo_que_dijo_yahoo():
    # La forma de error de Yahoo no es la de éxito: envuelve todo en `finance`.
    error_yahoo = {
        "finance": {
            "result": None,
            "error": {"code": "Bad Request",
                      "description": "Missing required query parameter=q"},
        }
    }
    r = n.titulares("AAPL", transporte=transporte(error_yahoo))

    assert r["noticias"] == []
    assert "Missing required query parameter=q" in r["error"]


# --- Enlaces ----------------------------------------------------------------

@pytest.mark.parametrize("enlace", [
    "javascript:alert(1)",
    "ftp://ftp.ejemplo.test/x.html",
    "mailto:alguien@ejemplo.test",
    "data:text/html,<h1>x</h1>",
    "//ejemplo.test/x.html",   # sin esquema: no se puede saber si es http
    "",
])
def test_un_enlace_que_no_es_http_se_descarta(enlace):
    datos = respuesta(
        item("Con enlace roto", 1794171544, enlace=enlace),
        item("Con enlace bueno", 1794085144),
    )
    r = n.titulares("AAPL", transporte=transporte(datos))

    assert r["error"] == ""
    assert [x["titulo"] for x in r["noticias"]] == ["Con enlace bueno"]


def test_un_enlace_http_sin_cifrar_se_conserva():
    # http y https valen los dos; lo que se descarta es otro esquema.
    datos = respuesta(item("Algo", 1794171544, enlace="http://ejemplo.test/x.html"))
    r = n.titulares("AAPL", transporte=transporte(datos))
    assert r["noticias"][0]["enlace"] == "http://ejemplo.test/x.html"


def test_si_todos_los_enlaces_son_invalidos_hay_error():
    # Descartar todo deja la lista vacía, y eso otra vez necesita explicación.
    datos = respuesta(
        item("Uno", 1794171544, enlace="javascript:alert(1)"),
        item("Dos", 1794085144, enlace="ftp://x.test/y"),
    )
    r = n.titulares("AAPL", transporte=transporte(datos))

    assert r["noticias"] == []
    assert r["error"] != ""


# --- Titulares ---------------------------------------------------------------

def test_el_titular_se_recorta_y_no_se_resume():
    largo = "A" * 400
    r = n.titulares("AAPL", transporte=transporte(respuesta(item(largo))))
    titulo = r["noticias"][0]["titulo"]

    assert len(titulo) <= n.MAXIMO_TITULO
    assert titulo == "A" * (n.MAXIMO_TITULO - 1) + "…"
    assert titulo.startswith("A" * 100)  # el principio es el original, no un resumen


def test_un_titular_corto_no_se_toca():
    corto = "Apple sube tras los resultados"
    r = n.titulares("AAPL", transporte=transporte(respuesta(item(corto))))
    assert r["noticias"][0]["titulo"] == corto


def test_un_titular_vacio_se_descarta():
    datos = respuesta(
        item("", 1794171544),
        item("   ", 1794085144),
        item("Bueno", 1793998744),
    )
    r = n.titulares("AAPL", transporte=transporte(datos))
    assert [x["titulo"] for x in r["noticias"]] == ["Bueno"]


# --- Limite ------------------------------------------------------------------

def test_el_limite_se_respeta():
    cinco = respuesta(*[
        item(f"Titular {i}", 1794171544 - i * 86400)
        for i in range(5)
    ])
    r = n.titulares("AAPL", limite=3, transporte=transporte(cinco))

    assert len(r["noticias"]) == 3
    # Y son los tres más nuevos, no los tres primeros que aparezcan.
    assert [x["titulo"] for x in r["noticias"]] == [
        "Titular 0", "Titular 1", "Titular 2",
    ]


def test_el_limite_viaja_en_la_url():
    t = transporte()
    n.titulares("AAPL", limite=7, transporte=t)
    assert "newsCount=7" in t.llamadas[0]


def test_el_limite_no_pide_mas_de_lo_que_la_fuente_da():
    # Yahoo devuelve como mucho 50 aunque se le pidan 100. Se pide el tope.
    t = transporte()
    n.titulares("AAPL", limite=500, transporte=t)
    assert "newsCount=50" in t.llamadas[0]


def test_si_la_fuente_trae_menos_que_el_limite_se_devuelve_lo_que_hay():
    r = n.titulares("AAPL", limite=10, transporte=transporte(respuesta(item("Sólo uno"))))
    assert r["error"] == ""
    assert len(r["noticias"]) == 1


@pytest.mark.parametrize("limite", [0, -1, 2.5, "3", True, None])
def test_un_limite_que_no_es_un_entero_positivo_da_error(limite):
    t = transporte()
    r = n.titulares("AAPL", limite=limite, transporte=t)

    assert r["noticias"] == []
    assert "limite" in r["error"]
    assert t.llamadas == []  # no se sale a la red con una petición mal formada


# --- Nada lanza --------------------------------------------------------------

def test_un_transporte_que_falla_devuelve_error():
    r = n.titulares("AAPL", transporte=TransporteQueFalla())
    assert "sin ruta al host" in r["error"] or "OSError" in r["error"]
    assert r["noticias"] == []


def test_un_http_error_devuelve_error_con_el_codigo():
    r = n.titulares("AAPL", transporte=TransporteConHTTPError())
    assert "429" in r["error"]
    assert r["noticias"] == []


def test_json_malformado_devuelve_error():
    r = n.titulares("AAPL", transporte=TransporteFalso(cuerpo="{esto no es json"))
    assert "JSON" in r["error"]
    assert r["noticias"] == []


@pytest.mark.parametrize("cuerpo", ["[]", "null", '"texto"', "3"])
def test_un_json_que_no_es_un_objeto_devuelve_error(cuerpo):
    r = n.titulares("AAPL", transporte=TransporteFalso(cuerpo=cuerpo))
    assert r["error"] != ""
    assert r["noticias"] == []


def test_news_que_no_es_una_lista_devuelve_error():
    r = n.titulares("AAPL", transporte=transporte({"news": "no soy una lista"}))
    assert r["error"] != ""
    assert r["noticias"] == []


# --- Ticker y petición -------------------------------------------------------

@pytest.mark.parametrize("ticker", ["", "   "])
def test_un_ticker_vacio_no_pide_nada(ticker):
    t = transporte()
    r = n.titulares(ticker, transporte=t)

    assert r["error"] != ""
    assert r["noticias"] == []
    assert t.llamadas == []


def test_la_url_es_la_busqueda_de_yahoo_con_el_ticker():
    t = transporte()
    n.titulares("AAPL", transporte=t)
    url = t.llamadas[0]

    assert url.startswith("https://query1.finance.yahoo.com/v1/finance/search")
    assert "q=AAPL" in url


def test_el_ticker_se_codifica_en_la_url():
    # Un índice empieza por `^` y un ticker europeo lleva punto: los dos tienen
    # que viajar codificados o la URL se rompe.
    t = transporte()
    n.titulares("^GSPC", transporte=t)
    assert "q=%5EGSPC" in t.llamadas[0]


def test_se_hace_una_sola_peticion():
    t = transporte()
    n.titulares("AAPL", transporte=t)
    assert len(t.llamadas) == 1


# --- Identificación ----------------------------------------------------------

def test_el_transporte_manda_su_propio_agente(monkeypatch):
    # No es cosmético: sin un `User-Agent` propio, Yahoo contesta 429.
    capturado: dict[str, str] = {}

    class Respuesta:
        def __enter__(self):
            return self

        def __exit__(self, *excepcion):
            return False

        def read(self) -> bytes:
            return b'{"news": []}'

    def urlopen_falso(peticion, timeout=None):
        cabeceras = {clave.lower(): valor for clave, valor in peticion.headers.items()}
        capturado["agente"] = cabeceras.get("user-agent", "")
        capturado["url"] = peticion.full_url
        return Respuesta()

    monkeypatch.setattr(n.urllib.request, "urlopen", urlopen_falso)
    n.TransporteHTTP().obtener("https://ejemplo.test/x", 1.0)

    assert capturado["agente"] == n.AGENTE
    assert "VictorIA" in capturado["agente"]
