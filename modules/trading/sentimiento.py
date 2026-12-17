"""Qué se dice de un ticker, según lo que **la fuente etiqueta**.

Recoge los mensajes públicos de un símbolo y cuenta cuántos vienen marcados como
alcistas, bajistas o neutrales. No interpreta: **no hay clasificador propio y no
hay LLM** (regla dura 7). Si un mensaje no trae etiqueta, va a `sin_clasificar`;
correr un analizador de texto sobre él sería inventar un dato y presentarlo como
recibido.

**Qué se probó antes de escribir esto (2026-11-08), y qué contestó:**

  - **StockTwits: responde.** `https://api.stocktwits.com/api/2/streams/symbol/
    AAPL.json` devuelve 200, sin clave y sin registro, con 30 mensajes. La forma
    es `{"symbol": {...}, "cursor": {...}, "response": {"status": 200},
    "messages": [...]}`, y cada mensaje trae `body`, `created_at`,
    `user.username` y `entities.sentiment.basic`, que vale `"Bullish"`,
    `"Bearish"`, `"Neutral"` o `null`. **Ese campo es el sentimiento**: lo puso
    el autor del mensaje, no nosotros. En una muestra de 30 mensajes de NVDA
    había 7 `Bullish`, 6 `Bearish` y 17 sin etiqueta. Es la única fuente que el
    módulo usa.
  - **Reddit: no responde.** `https://www.reddit.com/r/stocks/search.json?q=AAPL`
    devuelve **HTTP 403 Blocked**, igual que `old.reddit.com`, `api.reddit.com` y
    `/r/stocks/new.json`, y con dos `User-Agent` distintos (el del proyecto y uno
    de navegador). Hoy pide OAuth, o sea una credencial que este módulo no tiene
    y no va a pedir. **No se implementa una rama de Reddit**: sería código que
    sólo sabe fallar.
  - **Hacker News (Algolia): responde, pero no es una fuente de sentimiento.**
    `https://hn.algolia.com/api/v1/search?query=AAPL&tags=comment` contesta 200
    sin clave, y devuelve comentarios de HN, no un flujo por ticker: no hay
    etiqueta de sentimiento y la búsqueda es texto libre (1.098.111 resultados
    para «AAPL», casi todos irrelevantes). Se descarta: no aporta y mete ruido.

**StockTwits está detrás de Cloudflare.** Una petición aislada pasa; varias
seguidas en pocos segundos reciben **HTTP 403 con una página HTML** («Just a
moment...»), no un JSON. Por eso acá se hace **una sola petición por llamada**,
sin reintentos: reintentar es justo lo que dispara el desafío. Y por eso un 403
o un 429 se informan como lo que son, con su código, en vez de disfrazarse de
«JSON roto».

**Nunca se lanza.** Ni una red caída, ni un ticker que la fuente no conoce, ni
un JSON roto: se devuelve la forma de `sentimiento` con `error` en español, la
lista vacía y el recuento en ceros. Un dict vacío presentado como éxito es peor
que un error.

**No se inventa un mensaje.** Sin fuente no hay mensajes, y `error` dice por qué.
Un mensaje sin texto (`body` nulo o en blanco) no se guarda: no hay nada que
mostrar y rellenarlo con `""` sería inventarlo.

**El texto se recorta, no se reescribe.** Se guarda tal como lo publicó la
fuente —entidades HTML incluidas— y se corta en `LIMITE_TEXTO`. No se resume, no
se desescapa y no se le pega un «…»: lo que se muestra es el principio del
mensaje, literal.

**Sólo http/https.** El transporte no pide una URL con otro esquema: `urlopen`
acepta `file://` y `data:`, y un módulo que lee lo que se dice de un ticker no
tiene por qué leer un archivo local.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from typing import Protocol

__all__ = [
    "AGENTE_POR_DEFECTO",
    "LIMITE",
    "LIMITE_TEXTO",
    "PLAZO",
    "SENTIMIENTOS",
    "SIN_CLASIFICAR",
    "ErrorSentimiento",
    "Transporte",
    "TransporteHTTP",
    "sentimiento",
]

# --- Dónde vive el dato -------------------------------------------------------

# El flujo público de un símbolo. `limit` acepta como mucho 30; por encima de
# eso la fuente devuelve 30 igual, así que el módulo no pide más.
URL_STOCKTWITS = "https://api.stocktwits.com/api/2/streams/symbol/{ticker}.json?limit={limite}"

# StockTwits identifica las criptomonedas con el sufijo `.X`, no con el par de
# Yahoo: `BTC-USD` responde 404 y `BTC.X` devuelve el flujo, 30 mensajes, los
# mismos que `AAPL`. Un par de cripto es lo único que lleva guion y divisa, así
# que esta conversión no puede alcanzar a una acción.
_CRIPTO = re.compile(r"^([A-Z0-9]{2,10})-(?:USD|EUR|USDT|USDC)$")


def _simbolo(ticker: str) -> str:
    """El símbolo que StockTwits conoce: `BTC-USD` -> `BTC.X`; lo demás, igual."""
    par = _CRIPTO.match(ticker)
    return f"{par.group(1)}.X" if par else ticker

# StockTwits no pide clave, pero sí que quien llama se identifique. Este agente
# es del proyecto y no lleva datos de nadie.
AGENTE_POR_DEFECTO = "VictorIA/0.1 (proyecto personal; contacto: victoria.local)"

# Plazo corto: esto se pide al abrir una pantalla y una red colgada no puede
# dejar la página esperando.
PLAZO = 8.0

# Lo máximo que devuelve una petición al flujo de un símbolo.
LIMITE = 30

# Cuánto texto de un mensaje se guarda. Un mensaje de StockTwits puede llegar a
# 1000 caracteres y en una lista no se leen: se corta, no se resume.
LIMITE_TEXTO = 280

# Las etiquetas que publica la fuente y cómo se llaman acá. Lo que no esté en
# esta tabla —incluida la ausencia de etiqueta— es `sin_clasificar`: no se
# adivina.
SENTIMIENTOS = {
    "bullish": "alcista",
    "bearish": "bajista",
    "neutral": "neutral",
}

SIN_CLASIFICAR = "sin_clasificar"

# Las cuatro claves del recuento, en el orden en que se leen.
CUENTAS = ("alcista", "bajista", "neutral", SIN_CLASIFICAR)


class ErrorSentimiento(Exception):
    """No se pudo leer el flujo. Nunca se sustituye por mensajes de ejemplo."""


class Transporte(Protocol):
    def obtener(self, url: str, timeout: float) -> str: ...


class TransporteHTTP:
    """La única salida a la red del módulo: una petición, con su `User-Agent`."""

    def obtener(self, url: str, timeout: float = PLAZO) -> str:
        peticion = urllib.request.Request(
            url,
            headers={
                "User-Agent": AGENTE_POR_DEFECTO,
                "Accept": "application/json",
                "Accept-Encoding": "identity",
            },
        )
        with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
            return respuesta.read().decode("utf-8", errors="replace")


# --- El borde: de la red a un dict -------------------------------------------

def _es_http(url: str) -> bool:
    """Si la URL es http o https. Nada de `file://`, `data:` ni `ftp://`."""
    return urllib.parse.urlsplit(url).scheme.lower() in ("http", "https")


def _pedir(url: str, transporte: Transporte | None, timeout: float) -> str:
    """El cuerpo de una petición. Una sola, sin reintentos.

    Reintentar es lo que dispara el desafío de Cloudflare de StockTwits, así que
    un fallo se informa y se termina.
    """
    if not _es_http(url):
        esquema = urllib.parse.urlsplit(url).scheme.lower()
        raise ErrorSentimiento(
            f"sólo se piden direcciones http o https, no {esquema or 'sin esquema'}"
        )
    transporte = transporte or TransporteHTTP()
    try:
        return transporte.obtener(url, timeout)
    except urllib.error.HTTPError as exc:
        pista = (
            " (puede ser el desafío de Cloudflare o el límite de peticiones: "
            "no se reintenta)"
            if exc.code in (403, 429)
            else ""
        )
        raise ErrorSentimiento(
            f"StockTwits respondió HTTP {exc.code} para {url}{pista}"
        ) from exc
    except Exception as exc:  # noqa: BLE001 - una red caída no debe tumbar nada
        raise ErrorSentimiento(
            f"no se pudo hablar con StockTwits: {type(exc).__name__}: {exc}"
        ) from exc


def _json(crudo: str) -> dict:
    """El JSON de StockTwits, o un error que dice qué llegó."""
    try:
        datos = json.loads(crudo)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ErrorSentimiento(f"la respuesta de StockTwits no es JSON: {exc}") from exc
    if not isinstance(datos, dict):
        raise ErrorSentimiento(
            "la respuesta de StockTwits no es un objeto JSON: "
            f"llegó {type(datos).__name__}"
        )
    return datos


def _queja(datos: dict) -> str:
    """El mensaje de error que trae la propia respuesta, o `""`.

    StockTwits contesta `{"errors": [{"message": "Symbol not found"}]}` cuando no
    conoce el símbolo. Eso es información de la fuente y se muestra tal cual.
    """
    errores = datos.get("errors")
    if not isinstance(errores, list):
        return ""
    partes = [
        str(error.get("message") or "").strip()
        for error in errores
        if isinstance(error, dict)
    ]
    return "; ".join(parte for parte in partes if parte)


# --- Lectura de un mensaje ----------------------------------------------------

def _texto(crudo: object) -> str:
    """El texto del mensaje, recortado. `""` si no hay texto.

    Se recorta y se quitan los espacios de los extremos; **no** se reescribe: ni
    se resume, ni se desescapar las entidades HTML, ni se le agrega nada.
    """
    if not isinstance(crudo, str):
        return ""
    return crudo.strip()[:LIMITE_TEXTO]


def _sentimiento(crudo: dict) -> str:
    """La etiqueta que puso el autor, traducida. `sin_clasificar` si no hay.

    Se lee `entities.sentiment.basic`. Una etiqueta que no conocemos no se
    interpreta: cae en `sin_clasificar`, que es lo único honesto que se puede
    decir de ella.
    """
    entidades = crudo.get("entities")
    if not isinstance(entidades, dict):
        return SIN_CLASIFICAR
    etiqueta = entidades.get("sentiment")
    if not isinstance(etiqueta, dict):
        return SIN_CLASIFICAR
    basica = etiqueta.get("basic")
    if not isinstance(basica, str):
        return SIN_CLASIFICAR
    return SENTIMIENTOS.get(basica.strip().lower(), SIN_CLASIFICAR)


def _mensaje(crudo: object) -> dict | None:
    """Un mensaje con la forma de la salida, o `None` si no hay nada que mostrar.

    Un mensaje sin texto se descarta: no se rellena con `""` ni con el texto de
    otro. El autor y la fecha son los que dé la fuente; si no los da, quedan
    vacíos en vez de inventarse.
    """
    if not isinstance(crudo, dict):
        return None
    texto = _texto(crudo.get("body"))
    if not texto:
        return None
    usuario = crudo.get("user")
    autor = ""
    if isinstance(usuario, dict):
        nombre = usuario.get("username")
        if isinstance(nombre, str):
            autor = nombre.strip()
    publicado = crudo.get("created_at")
    return {
        "texto": texto,
        "sentimiento": _sentimiento(crudo),
        "autor": autor,
        "publicado": publicado.strip() if isinstance(publicado, str) else "",
    }


def _recuento(mensajes: list[dict]) -> dict[str, int]:
    """Cuántos mensajes hay de cada clase. Suma exactamente los mensajes.

    El invariante se afirma acá y no se confía a la pantalla: un recuento que no
    suma es un error de este módulo, no un dato que se muestra.
    """
    recuento = {cuenta: 0 for cuenta in CUENTAS}
    for mensaje in mensajes:
        recuento[mensaje["sentimiento"]] += 1
    assert sum(recuento.values()) == len(mensajes), (
        "el recuento no suma los mensajes: "
        f"{sum(recuento.values())} != {len(mensajes)}"
    )
    return recuento


def _limite(valor: object) -> int:
    """El límite pedido, validado y acotado a lo que la fuente devuelve.

    Pedir 500 no devuelve 500: StockTwits corta en 30. Se acota en vez de
    prometer de más.
    """
    if isinstance(valor, bool) or not isinstance(valor, int):
        raise ErrorSentimiento(
            f"limite tiene que ser un entero positivo, no {type(valor).__name__}"
        )
    if valor < 1:
        raise ErrorSentimiento(f"limite tiene que ser al menos 1, no {valor}")
    return min(valor, LIMITE)


def _vacio(ticker: str, error: str) -> dict:
    """El resultado de un fallo: la misma forma, sin mensajes y con el porqué.

    Es el único sitio que construye un resultado fallido, para que la pantalla no
    tenga que distinguir éxito de error para leer el dict.
    """
    return {
        "ticker": ticker,
        "fuente": "",
        "mensajes": [],
        "recuento": {cuenta: 0 for cuenta in CUENTAS},
        "error": error,
    }


# --- Lo que se usa desde fuera ------------------------------------------------

def sentimiento(ticker: str, *, limite: int = LIMITE,
                transporte: Transporte | None = None,
                timeout: float = PLAZO) -> dict:
    """Lo que se dice de un ticker, con el sentimiento que etiqueta la fuente.

    `transporte` se inyecta para poder probar sin red: recibe la URL y el plazo,
    y devuelve el cuerpo en texto. Por defecto es `TransporteHTTP`, la única
    función del módulo que abre un socket.

    `limite` es cuántos mensajes se guardan, como mucho `LIMITE` (30, que es lo
    que devuelve una petición al flujo).

    Nunca lanza. Devuelve siempre la misma forma: `ticker`, `fuente` (`"stocktwits"`
    si contestó, `""` si no), `mensajes` (cada uno con `texto`, `sentimiento`,
    `autor` y `publicado`), `recuento` (alcista, bajista, neutral,
    sin_clasificar) y `error` (`""` si todo salió bien).

    El sentimiento es **el que puso el autor del mensaje**. Si no puso ninguno,
    el mensaje va a `sin_clasificar`: el módulo no clasifica texto.
    """
    try:
        limpio = (ticker or "").strip().upper()
        if not limpio:
            raise ErrorSentimiento(
                "no se pidió ningún ticker: no hay nada que buscar en StockTwits"
            )
        cuantos = _limite(limite)
        url = URL_STOCKTWITS.format(
            ticker=urllib.parse.quote(_simbolo(limpio), safe=""), limite=cuantos
        )
        datos = _json(_pedir(url, transporte, timeout))

        queja = _queja(datos)
        if queja:
            raise ErrorSentimiento(f"StockTwits no devolvió el flujo de {limpio}: {queja}")

        crudos = datos.get("messages")
        if not isinstance(crudos, list):
            raise ErrorSentimiento(
                f"la respuesta de StockTwits para {limpio} no trae una lista de mensajes"
            )

        mensajes = [
            mensaje
            for mensaje in (_mensaje(crudo) for crudo in crudos[:cuantos])
            if mensaje is not None
        ]
        if not mensajes:
            raise ErrorSentimiento(
                f"StockTwits no tiene mensajes para {limpio} ahora mismo"
            )

        return {
            "ticker": ticker,
            "fuente": "stocktwits",
            "mensajes": mensajes,
            "recuento": _recuento(mensajes),
            "error": "",
        }
    except ErrorSentimiento as exc:
        return _vacio(ticker, str(exc))
    except Exception as exc:  # noqa: BLE001 - nada escapa de esta función
        return _vacio(
            ticker,
            f"error inesperado leyendo {ticker}: {type(exc).__name__}: {exc}",
        )
