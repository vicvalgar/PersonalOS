"""Sentimiento de un ticker: lo que la fuente etiqueta, no lo que nosotros creemos.

Todos los tests usan un **transporte inyectado**: ninguno toca la red. La
respuesta de ejemplo tiene la forma real de
`https://api.stocktwits.com/api/2/streams/symbol/AAPL.json` (verificada el
2026-11-08), recortada a lo que el módulo lee.

Lo que se fija acá son las reglas, no el camino feliz:

  - El sentimiento es **el que etiqueta la fuente** (`entities.sentiment.basic`).
    Un mensaje sin etiqueta va a `sin_clasificar` aunque su texto opine: correr
    un clasificador propio sería inventar un dato y presentarlo como recibido.
  - Nunca se inventa un mensaje: sin fuente, lista vacía y `error` que lo dice.
  - El texto se recorta, no se reescribe.
  - El recuento suma exactamente el número de mensajes.
  - Nada lanza. Ni una red caída ni un JSON roto: `error` en español.
"""

from __future__ import annotations

import json
import urllib.error

import pytest

from modules.trading import sentimiento as s

# --- Fixture con la forma real de StockTwits ---------------------------------

# Recorte del flujo de un símbolo. `entities.sentiment.basic` viene como
# "Bullish", "Bearish", "Neutral" o `null`: es la etiqueta que puso el autor del
# mensaje, y es lo único que el módulo puede llamar sentimiento.
FLUJO = {
    "symbol": {"id": 686, "symbol": "AAPL", "title": "Apple Inc"},
    "cursor": {"more": True, "since": 668520495, "max": 668509089},
    "response": {"status": 200},
    "messages": [
        {
            "id": 668520495,
            "body": "$AAPL free cash flow",
            "created_at": "2026-11-08T20:59:38Z",
            "user": {"id": 8813141, "username": "oniv2k"},
            "entities": {"media": [], "sentiment": {"basic": "Bullish"}},
        },
        {
            "id": 668519946,
            "body": "$AAPL gonna drop so hard",
            "created_at": "2026-11-08T21:09:55Z",
            "user": {"id": 7075146, "username": "Fastruns17"},
            "entities": {"media": [], "sentiment": {"basic": "Bearish"}},
        },
        {
            "id": 668518680,
            "body": "$AAPL to be fair, seems overpriced but was always solid",
            "created_at": "2026-11-08T19:57:39Z",
            "user": {"id": 11149475, "username": "Redo22"},
            "entities": {"media": [], "sentiment": None},
        },
        {
            "id": 668518000,
            "body": "$AAPL sideways until earnings",
            "created_at": "2026-11-08T18:00:00Z",
            "user": {"id": 11149476, "username": "flatline"},
            "entities": {"media": [], "sentiment": {"basic": "Neutral"}},
        },
        {
            "id": 668517000,
            "body": "$AAPL una etiqueta que no conocemos",
            "created_at": "2026-11-08T17:00:00Z",
            "user": {"id": 11149477, "username": "rarolabel"},
            "entities": {"media": [], "sentiment": {"basic": "Euphoric"}},
        },
        {
            # Sin texto no hay mensaje que mostrar: no se rellena con "".
            "id": 668516000,
            "body": None,
            "created_at": "2026-11-08T16:00:00Z",
            "user": {"id": 11149478, "username": "sintexto"},
            "entities": {"media": [], "sentiment": {"basic": "Bullish"}},
        },
        {
            "id": 668515000,
            "body": "   ",
            "created_at": "2026-11-08T15:00:00Z",
            "user": {"id": 11149479, "username": "vacio"},
            "entities": {"media": [], "sentiment": None},
        },
        {
            "id": 668514000,
            "body": "$AAPL sin usuario ni fecha",
            "entities": None,
        },
    ],
}

# El mismo flujo, sin mensajes: es lo que devuelve un símbolo sin conversación.
FLUJO_VACIO = {
    "symbol": {"symbol": "AAPL"},
    "response": {"status": 200},
    "messages": [],
}


class TransporteFalso:
    """Transporte inyectado: devuelve el cuerpo que corresponda a la URL.

    Guarda las URLs pedidas para poder afirmar qué se llamó y qué no.
    """

    def __init__(self, respuestas: dict[str, str]):
        self.respuestas = respuestas
        self.llamadas: list[str] = []

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        self.llamadas.append(url)
        for fragmento, cuerpo in self.respuestas.items():
            if fragmento in url:
                return cuerpo
        raise AssertionError(f"URL no prevista en el test: {url}")


class TransporteQueFalla:
    """Una red caída: el módulo no puede dejarla escapar."""

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        raise OSError("sin ruta al host")


class TransporteQueRespondeHTTP:
    """La fuente contesta con un código de error, como el 403 de Cloudflare."""

    def __init__(self, codigo: int, cuerpo: str = "<html>Just a moment...</html>"):
        self.codigo = codigo
        self.cuerpo = cuerpo
        self.llamadas: list[str] = []

    def obtener(self, url: str, timeout: float = 8.0) -> str:
        self.llamadas.append(url)
        raise urllib.error.HTTPError(url, self.codigo, "Forbidden", {}, None)


def transporte(flujo: dict = FLUJO) -> TransporteFalso:
    return TransporteFalso({"streams/symbol/AAPL": json.dumps(flujo)})


# --- Lo que la fuente dice ---------------------------------------------------

def test_extrae_los_mensajes_con_su_texto_autor_y_fecha():
    r = s.sentimiento("AAPL", transporte=transporte())

    assert r["error"] == ""
    assert r["fuente"] == "stocktwits"
    assert r["ticker"] == "AAPL"
    assert r["mensajes"][0] == {
        "texto": "$AAPL free cash flow",
        "sentimiento": "alcista",
        "autor": "oniv2k",
        "publicado": "2026-11-08T20:59:38Z",
    }


def test_el_sentimiento_es_el_que_etiqueta_la_fuente():
    r = s.sentimiento("AAPL", transporte=transporte())

    etiquetas = [m["sentimiento"] for m in r["mensajes"]]
    assert etiquetas == [
        "alcista",          # Bullish
        "bajista",          # Bearish
        "sin_clasificar",   # sin etiqueta
        "neutral",          # Neutral
        "sin_clasificar",   # etiqueta desconocida: no se adivina
        "sin_clasificar",   # sin `entities`
    ]


def test_un_mensaje_sin_etiqueta_va_a_sin_clasificar_aunque_el_texto_opine():
    # El texto dice «bullish» tres veces y no trae etiqueta. Correr un
    # clasificador propio sería inventar el dato: va a `sin_clasificar`.
    flujo = {
        "response": {"status": 200},
        "messages": [{
            "id": 1,
            "body": "$AAPL bullish bullish buy buy bullish",
            "created_at": "2026-11-08T20:00:00Z",
            "user": {"username": "optimista"},
            "entities": {"sentiment": None},
        }],
    }
    r = s.sentimiento("AAPL", transporte=transporte(flujo))

    assert r["mensajes"][0]["sentimiento"] == "sin_clasificar"
    assert r["recuento"] == {
        "alcista": 0, "bajista": 0, "neutral": 0, "sin_clasificar": 1,
    }


def test_un_mensaje_sin_autor_ni_fecha_no_se_inventa():
    r = s.sentimiento("AAPL", transporte=transporte())
    ultimo = r["mensajes"][-1]

    assert ultimo["texto"] == "$AAPL sin usuario ni fecha"
    assert ultimo["autor"] == ""
    assert ultimo["publicado"] == ""


# --- El recuento -------------------------------------------------------------

def test_el_recuento_suma_el_numero_de_mensajes():
    r = s.sentimiento("AAPL", transporte=transporte())

    assert len(r["mensajes"]) == 6
    assert r["recuento"] == {
        "alcista": 1, "bajista": 1, "neutral": 1, "sin_clasificar": 3,
    }
    assert sum(r["recuento"].values()) == len(r["mensajes"])


def test_el_recuento_tambien_suma_cuando_no_hay_mensajes():
    r = s.sentimiento("AAPL", transporte=transporte(FLUJO_VACIO))

    assert r["mensajes"] == []
    assert sum(r["recuento"].values()) == 0


# --- Sin mensajes no hay sentimiento -----------------------------------------

def test_sin_mensajes_devuelve_lista_vacia_y_error():
    r = s.sentimiento("AAPL", transporte=transporte(FLUJO_VACIO))

    assert r["mensajes"] == []
    assert r["error"] != ""
    assert r["fuente"] == ""


def test_la_fuente_que_se_queja_se_informa():
    # StockTwits contesta `{"errors": [{"message": "Symbol not found"}]}`.
    flujo = {
        "errors": [{"message": "Symbol not found"}],
        "response": {"status": 404},
    }
    r = s.sentimiento("NOEXISTE", transporte=TransporteFalso(
        {"streams/symbol/NOEXISTE": json.dumps(flujo)}))

    assert r["mensajes"] == []
    assert "Symbol not found" in r["error"]


# --- Nada lanza --------------------------------------------------------------

def test_un_transporte_que_falla_devuelve_error():
    r = s.sentimiento("AAPL", transporte=TransporteQueFalla())

    assert r["mensajes"] == []
    assert "sin ruta al host" in r["error"] or "OSError" in r["error"]


def test_json_malformado_devuelve_error():
    roto = TransporteFalso({"streams/symbol/AAPL": "{esto no es json"})
    r = s.sentimiento("AAPL", transporte=roto)

    assert r["mensajes"] == []
    assert "JSON" in r["error"]


def test_un_http_403_es_un_error_y_no_una_excepcion():
    # Verificado en vivo: StockTwits está detrás de Cloudflare y contesta 403
    # con una página HTML cuando se piden varios flujos seguidos.
    r = s.sentimiento("AAPL", transporte=TransporteQueRespondeHTTP(403))

    assert r["mensajes"] == []
    assert "403" in r["error"]


def test_solo_se_piden_direcciones_http(monkeypatch):
    # `urlopen` acepta `file://` y `data:`. Este módulo no lee archivos locales.
    monkeypatch.setattr(s, "URL_STOCKTWITS", "file:///tmp/{ticker}.json?limit={limite}")
    t = transporte()
    r = s.sentimiento("AAPL", transporte=t)

    assert t.llamadas == []
    assert r["mensajes"] == []
    assert "http" in r["error"]


@pytest.mark.parametrize("ticker", ["", "   "])
def test_un_ticker_vacio_no_pide_nada(ticker):
    t = transporte()
    r = s.sentimiento(ticker, transporte=t)

    assert r["error"] != ""
    assert r["mensajes"] == []
    assert t.llamadas == []


@pytest.mark.parametrize("limite", [0, -1, 2.5, "30", True])
def test_un_limite_que_no_es_un_entero_positivo_devuelve_error(limite):
    t = transporte()
    r = s.sentimiento("AAPL", limite=limite, transporte=t)

    assert "limite" in r["error"]
    assert r["mensajes"] == []
    assert t.llamadas == []


# --- El límite ---------------------------------------------------------------

def test_limite_se_respeta():
    r = s.sentimiento("AAPL", limite=2, transporte=transporte())

    assert len(r["mensajes"]) == 2
    assert sum(r["recuento"].values()) == 2


def test_el_limite_viaja_en_la_peticion():
    t = transporte()
    s.sentimiento("AAPL", limite=5, transporte=t)

    assert len(t.llamadas) == 1
    assert "limit=5" in t.llamadas[0]


def test_el_limite_no_pasa_del_maximo_de_la_fuente():
    # StockTwits devuelve como mucho 30 mensajes por petición: pedir 500 no
    # devuelve 500, y el módulo no lo finge.
    t = transporte()
    s.sentimiento("AAPL", limite=500, transporte=t)

    assert "limit=30" in t.llamadas[0]


# --- El texto se recorta, no se reescribe ------------------------------------

def test_un_texto_largo_se_recorta_sin_reescribirse():
    largo = "a" * 1000
    flujo = {
        "response": {"status": 200},
        "messages": [{
            "id": 1,
            "body": largo,
            "created_at": "2026-11-08T20:00:00Z",
            "user": {"username": "largo"},
            "entities": {"sentiment": {"basic": "Bullish"}},
        }],
    }
    r = s.sentimiento("AAPL", transporte=transporte(flujo))
    texto = r["mensajes"][0]["texto"]

    assert len(texto) == s.LIMITE_TEXTO
    assert texto == largo[:s.LIMITE_TEXTO]
    assert not texto.endswith("…")


def test_un_texto_corto_no_se_toca():
    # Las entidades HTML son cómo publicó el autor su texto: desescaparlas
    # sería reescribirlo.
    flujo = {
        "response": {"status": 200},
        "messages": [{
            "id": 1,
            "body": "$AAPL don&#39;t sell &amp; hold",
            "created_at": "2026-11-08T20:00:00Z",
            "user": {"username": "crudo"},
            "entities": {"sentiment": None},
        }],
    }
    r = s.sentimiento("AAPL", transporte=transporte(flujo))

    assert r["mensajes"][0]["texto"] == "$AAPL don&#39;t sell &amp; hold"


# --- La petición -------------------------------------------------------------

def test_la_peticion_lleva_el_ticker_en_mayusculas_y_una_sola_vez():
    t = transporte()
    s.sentimiento(" aapl ", transporte=t)

    assert t.llamadas == [
        "https://api.stocktwits.com/api/2/streams/symbol/AAPL.json?limit=30",
    ]


def test_la_forma_es_la_misma_siempre():
    for r in (s.sentimiento("AAPL", transporte=transporte()),
              s.sentimiento("AAPL", transporte=transporte(FLUJO_VACIO)),
              s.sentimiento("AAPL", transporte=TransporteQueFalla())):
        assert set(r) == {"ticker", "fuente", "mensajes", "recuento", "error"}
        assert set(r["recuento"]) == {
            "alcista", "bajista", "neutral", "sin_clasificar",
        }
        for mensaje in r["mensajes"]:
            assert set(mensaje) == {"texto", "sentimiento", "autor", "publicado"}


def test_el_agente_es_propio(monkeypatch):
    # StockTwits no pide clave, pero sí que nos identifiquemos.
    assert "VictorIA" in s.AGENTE_POR_DEFECTO

    visto: dict = {}

    class Respuesta:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self) -> bytes:
            return b'{"messages": []}'

    def urlopen(peticion, timeout=None):
        visto["url"] = peticion.full_url
        visto["agente"] = peticion.get_header("User-agent")
        visto["timeout"] = timeout
        return Respuesta()

    monkeypatch.setattr(s.urllib.request, "urlopen", urlopen)
    crudo = s.TransporteHTTP().obtener("https://api.stocktwits.com/api/2/x.json", 3.0)

    assert json.loads(crudo) == {"messages": []}
    assert visto["agente"] == s.AGENTE_POR_DEFECTO
    assert visto["timeout"] == 3.0
