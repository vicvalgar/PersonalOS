"""Titulares recientes de un instrumento, desde la búsqueda de Yahoo Finance.

**De dónde sale.** Del endpoint de búsqueda que el proyecto ya usa para hablar
con Yahoo (`/v1/finance/search`), no de un scraper. Verificado con llamadas
reales antes de escribir esto:

  - `https://query1.finance.yahoo.com/v1/finance/search?q=AAPL&newsCount=10`
    contesta **200** y trae una lista `news`, cada elemento con `title`,
    `publisher`, `link`, `providerPublishTime` (epoch en segundos, UTC) y
    `relatedTickers`. Es lo que se lee acá.
  - `https://feeds.finance.yahoo.com/rss/2.0/headline?s=AAPL&region=US&lang=en-US`
    también contesta 200 y trae lo mismo en RSS. **No se usa**: el JSON ya
    viene ordenado, con epoch numérico y sin parsear XML a mano. Queda anotado
    como plan B por si el JSON desaparece.
  - **Sin `User-Agent` propio, Yahoo contesta HTTP 429.** Verificado: `curl`
    pelado y `curl/8` dan 429; con el agente de abajo, 200. Por eso
    `TransporteHTTP` manda uno y no es cosmético.
  - `newsCount` se respeta exacto hasta **50**; pedir 100 devuelve 50. Por eso
    `MAXIMO_PEDIDO`.

**Lo que este módulo no hace.** No resume, no interpreta, no puntúa y no pide
un LLM (regla dura 7). Un titular es un titular: se recorta si es larguísimo y
se muestra tal cual.

**Las reglas, que son las que importan:**

  - **Nunca se inventa un titular.** Si la fuente no devuelve nada, `noticias`
    va vacía **y** `error` dice por qué. Una lista vacía sin error se leería
    como «hoy no hay noticias», que es una afirmación distinta de «no se pudo
    leer».
  - **`publicado` es una fecha ISO o `""`.** Si la fuente da `providerPublishTime`
    se convierte a la fecha UTC; si no lo da, o no se puede convertir, queda
    vacío. No se adivina una fecha.
  - **Orden: el más reciente primero**, por la marca de tiempo de la fuente. Si
    **algún** titular viene sin fecha utilizable no se ordena nada y se respeta
    el orden de la fuente: ordenar por una fecha que falta sería inventar un
    orden, y ordenar media lista deja un orden que no es ni uno ni otro. El
    endpoint devuelve hoy ya en orden descendente, así que en la práctica el
    orden es el de la fuente y el ordenamiento es una garantía, no un cambio.
  - **El titular se recorta, no se resume.** Más de `MAXIMO_TITULO` caracteres
    se cortan y se cierra con `…`. El principio del texto es el original.
  - **Sólo enlaces `http`/`https` con host.** Un `javascript:`, un `data:`, un
    `ftp:` o un `//host/ruta` sin esquema se descartan con el titular entero: es
    la lección del Reader, aplicada otra vez. Un titular descartado **no** se
    reemplaza por otro: se devuelven menos, no otros.
  - **Una petición por llamada**, con plazo corto, porque esto se pide al abrir
    una pantalla y una red colgada no puede dejar la página esperando.

**Nunca se lanza.** Ni una red caída, ni un 429, ni un JSON roto, ni un `limite`
absurdo: se devuelve la misma forma con `error` en español.

**Sobre `Decimal`.** El resto de `modules/trading/` convierte a `Decimal` en el
borde porque lo que cruza son **cifras monetarias**. Acá no cruza ninguna: la
única magnitud numérica es `providerPublishTime`, un epoch en segundos que es un
entero exacto y no una cantidad, y no se publica (se publica su fecha). Por eso
este módulo no importa `Decimal`: no hay nada que redondear ni que pueda llegar
como `float` con error binario. Si algún día se agrega un precio o un volumen a
la noticia, entra por `Decimal(str(...))` como en `fundamentales.py`.

Sin imports cruzados entre módulos (ADR 003): sólo `urllib`, `json` y `datetime`.
"""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Protocol

__all__ = [
    "AGENTE",
    "BASE",
    "ErrorNoticias",
    "MAXIMO_PEDIDO",
    "MAXIMO_TITULO",
    "PLAZO",
    "Transporte",
    "TransporteHTTP",
    "titulares",
    "url_de",
]

# --- Dónde vive el dato -------------------------------------------------------

BASE = "https://query1.finance.yahoo.com/v1/finance/search"

# El mismo agente que usa `modules/markets/precios.py`. Acá no es cosmético:
# sin un `User-Agent` propio, Yahoo contesta HTTP 429.
AGENTE = "VictorIA/0.1 (proyecto personal)"

# Plazo corto: esto se pide al abrir una pantalla y una red colgada no puede
# dejar la página esperando.
PLAZO = 8.0

# Yahoo devuelve como mucho 50 titulares aunque se le pidan 100 (verificado).
# Pedir más no trae más, así que no se pide.
MAXIMO_PEDIDO = 50

# Un titular de verdad ronda los 100 caracteres. Por encima de esto se recorta:
# no se resume, se corta.
MAXIMO_TITULO = 300

# Los únicos esquemas que se aceptan en un enlace. `javascript:`, `data:` y
# `ftp:` quedan fuera por la misma razón que en el Reader.
ESQUEMAS = ("http", "https")


class ErrorNoticias(Exception):
    """No se pudo leer el titular. Nunca se sustituye por una suposición."""


class Transporte(Protocol):
    def obtener(self, url: str, timeout: float) -> str: ...


class TransporteHTTP:
    """La única salida a la red del módulo: una petición, con su `User-Agent`."""

    def obtener(self, url: str, timeout: float = PLAZO) -> str:
        peticion = urllib.request.Request(
            url,
            headers={
                "User-Agent": AGENTE,
                "Accept-Encoding": "identity",
            },
        )
        with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
            return respuesta.read().decode("utf-8", errors="replace")


# --- Conversión en el borde ---------------------------------------------------

def _fecha(valor: object) -> str:
    """La fecha UTC de un epoch de Yahoo, en ISO, o `""` si no se puede.

    `providerPublishTime` son segundos desde la época. Se guarda el **día**, no
    la hora: la pantalla muestra cuándo se publicó, no un instante.

    Un `bool` no es una marca de tiempo aunque Python lo deje usar como entero.
    Un epoch fuera de rango tampoco: se devuelve `""` en vez de una fecha
    inventada.
    """
    if isinstance(valor, bool) or not isinstance(valor, int):
        return ""
    try:
        return datetime.fromtimestamp(valor, tz=timezone.utc).date().isoformat()
    except (ValueError, OSError, OverflowError):
        return ""


def _titulo(valor: object) -> str:
    """El titular, recortado si hace falta. Nunca resumido.

    Se quitan los espacios de los extremos y nada más: el texto es el de la
    fuente. Si se pasa de `MAXIMO_TITULO`, se corta y se cierra con `…`, de modo
    que el resultado nunca excede el máximo y el principio sigue siendo el
    original.
    """
    if not isinstance(valor, str):
        return ""
    limpio = valor.strip()
    if len(limpio) <= MAXIMO_TITULO:
        return limpio
    return limpio[: MAXIMO_TITULO - 1].rstrip() + "…"


def _enlace(valor: object) -> str:
    """El enlace, si es `http`/`https` y tiene host. `""` en cualquier otro caso.

    No se reescribe ni se completa: un enlace que no sirve se descarta. Un
    `https://` sin host tampoco sirve, aunque el esquema sea el correcto.
    """
    if not isinstance(valor, str):
        return ""
    limpio = valor.strip()
    try:
        partes = urllib.parse.urlsplit(limpio)
    except ValueError:
        return ""
    if partes.scheme.lower() not in ESQUEMAS:
        return ""
    if not partes.netloc:
        return ""
    return limpio


def _fuente(valor: object) -> str:
    """El medio que publica. `""` si la fuente no lo dice.

    Un titular sin medio sigue siendo un titular, así que esto no descarta la
    noticia: sólo deja el campo vacío.
    """
    return valor.strip() if isinstance(valor, str) else ""


def _noticia(cruda: object) -> tuple[dict, int | None] | None:
    """Una noticia de Yahoo como `(dict público, epoch para ordenar)`.

    `None` si el elemento no sirve: no es un objeto, no tiene titular o no tiene
    un enlace utilizable. El segundo valor es `None` cuando la marca de tiempo
    falta o no se puede convertir, que es lo que hace que el orden caiga al de
    la fuente.
    """
    if not isinstance(cruda, dict):
        return None
    titulo = _titulo(cruda.get("title"))
    enlace = _enlace(cruda.get("link"))
    if not titulo or not enlace:
        return None
    marca = cruda.get("providerPublishTime")
    publicado = _fecha(marca)
    return (
        {
            "titulo": titulo,
            "fuente": _fuente(cruda.get("publisher")),
            "publicado": publicado,
            "enlace": enlace,
        },
        # Sólo se ordena por una marca que se pudo convertir: si no se pudo leer
        # la fecha, tampoco se puede ordenar por ella.
        marca if publicado else None,
    )


# --- Peticiones ---------------------------------------------------------------

# Yahoo indexa las noticias por **nombre**, no por el símbolo de cotización:
# `q=BTC-USD` devuelve cero titulares y `q=bitcoin` devuelve diez. El mapa cubre
# las cripto conocidas; para el resto se busca por la base del par, que al menos
# no arrastra el `-USD` y sí aparece en el índice.
_CRIPTO = re.compile(r"^([A-Z0-9]{2,10})-(?:USD|EUR|USDT|USDC)$")

_NOMBRES_CRIPTO = {
    "BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana", "XRP": "ripple",
    "ADA": "cardano", "DOGE": "dogecoin", "DOT": "polkadot",
    "AVAX": "avalanche", "LINK": "chainlink", "MATIC": "polygon",
    "LTC": "litecoin", "BCH": "bitcoin cash",
}


def _termino(ticker: str) -> str:
    """Lo que se le pide a Yahoo. Un par de cripto se busca por su nombre."""
    par = _CRIPTO.match(ticker.strip().upper())
    if not par:
        return ticker
    base = par.group(1)
    return _NOMBRES_CRIPTO.get(base, base)


def url_de(ticker: str, limite: int) -> str:
    """La URL de búsqueda para un ticker, pidiendo sólo noticias.

    `quotesCount=0` porque acá no se quieren cotizaciones: el mismo endpoint
    devuelve también `quotes` y pedirlas sería traer datos que no se usan.

    El término no es siempre el ticker: un par de cripto viaja como su nombre
    (`BTC-USD` -> `bitcoin`), porque Yahoo indexa por nombre y el símbolo del par
    no aparece en su índice de noticias.
    """
    pedido = min(limite, MAXIMO_PEDIDO)
    return (
        f"{BASE}?q={urllib.parse.quote(_termino(ticker), safe='')}"
        f"&newsCount={pedido}&quotesCount=0"
    )


def _pedir(url: str, transporte: Transporte | None, timeout: float) -> str:
    transporte = transporte or TransporteHTTP()
    try:
        return transporte.obtener(url, timeout)
    except urllib.error.HTTPError as exc:
        raise ErrorNoticias(f"Yahoo respondió HTTP {exc.code} para {url}") from exc
    except Exception as exc:  # noqa: BLE001 - una red caída no debe tumbar nada
        raise ErrorNoticias(
            f"no se pudo hablar con Yahoo: {type(exc).__name__}: {exc}"
        ) from exc


def _json(crudo: str, etiqueta: str) -> dict:
    """El JSON de Yahoo, o un error que dice qué llegó."""
    try:
        datos = json.loads(crudo)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ErrorNoticias(
            f"la respuesta de Yahoo ({etiqueta}) no es JSON: {exc}"
        ) from exc
    if not isinstance(datos, dict):
        raise ErrorNoticias(
            f"la respuesta de Yahoo ({etiqueta}) no es un objeto JSON: "
            f"llegó {type(datos).__name__}"
        )
    return datos


def _motivo_yahoo(datos: dict) -> str:
    """La descripción del error que da Yahoo, si la da.

    Yahoo tiene dos formas: `{"error": {...}}` y, cuando la petición está mal
    formada, `{"finance": {"result": null, "error": {...}}}`. Se miran las dos
    y se devuelve lo que diga, porque es más útil que un «no trae noticias».
    """
    candidatos = [datos.get("error")]
    finanzas = datos.get("finance")
    if isinstance(finanzas, dict):
        candidatos.append(finanzas.get("error"))
    for error in candidatos:
        if not isinstance(error, dict):
            continue
        descripcion = error.get("description")
        if isinstance(descripcion, str) and descripcion.strip():
            return descripcion.strip()
    return ""


# --- Validación y forma -------------------------------------------------------

def _limite(limite: object) -> int:
    """El límite tiene que ser un entero positivo. Nada de 0, 2.5 ni «3»."""
    if isinstance(limite, bool) or not isinstance(limite, int):
        raise ErrorNoticias(
            f"limite tiene que ser un entero, no {type(limite).__name__}"
        )
    if limite <= 0:
        raise ErrorNoticias(f"limite tiene que ser mayor que cero, y llegó {limite}")
    return limite


def _eco(ticker: object) -> str:
    """El ticker tal como se pidió, sin espacios. `""` si no es texto."""
    return ticker.strip() if isinstance(ticker, str) else ""


def _vacio(ticker: object, error: str) -> dict:
    """El resultado de un fallo: la misma forma, la lista vacía.

    Es el único sitio que construye un resultado fallido, para que la pantalla
    no tenga que distinguir éxito de error para leer el dict.
    """
    return {"ticker": _eco(ticker), "noticias": [], "error": error}


# --- Lo que se usa desde fuera ------------------------------------------------

def titulares(ticker: str, *, limite: int = 10, transporte: Transporte | None = None,
              timeout: float = PLAZO) -> dict:
    """Los últimos `limite` titulares de un instrumento, el más reciente primero.

    Devuelve siempre la misma forma: `ticker`, `noticias` (lista de dicts con
    `titulo`, `fuente`, `publicado` y `enlace`) y `error` (`""` si todo salió
    bien).

    `publicado` es una fecha ISO (`2026-11-08`) o `""` si la fuente no dio una
    marca de tiempo utilizable. **Nunca se adivina.**

    **El orden es el más reciente primero**, según `providerPublishTime`. Si
    algún titular viene sin fecha utilizable, no se ordena nada y se respeta el
    orden que dio la fuente: no hay con qué ordenar y ordenar media lista sería
    inventar un orden. El endpoint devuelve hoy ya en orden descendente, así que
    en la práctica el orden es el de la fuente.

    Los titulares sin enlace `http`/`https` con host se descartan y **no** se
    reemplazan por otros: se devuelven menos. Si eso deja la lista vacía, hay
    error, igual que si la fuente no devolvió nada.

    Nunca lanza.
    """
    try:
        limpio = _eco(ticker)
        if not limpio:
            raise ErrorNoticias("no se pidió ningún ticker: no hay nada que buscar")
        tope = _limite(limite)

        datos = _json(_pedir(url_de(limpio, tope), transporte, timeout), limpio)

        if "news" not in datos:
            motivo = _motivo_yahoo(datos)
            raise ErrorNoticias(
                f"la respuesta de Yahoo ({limpio}) no trae la lista de noticias"
                + (f": {motivo}" if motivo else "")
            )

        crudas = datos["news"]
        if not isinstance(crudas, list):
            raise ErrorNoticias(
                f"la respuesta de Yahoo ({limpio}) trae `news` como "
                f"{type(crudas).__name__}, no como una lista"
            )
        if not crudas:
            raise ErrorNoticias(
                f"Yahoo no devolvió ningún titular para {limpio}: la búsqueda "
                "no trae noticias"
            )

        pares = [par for par in map(_noticia, crudas) if par is not None]
        if not pares:
            raise ErrorNoticias(
                f"Yahoo devolvió {len(crudas)} titulares para {limpio} y ninguno "
                "tenía un título y un enlace http/https utilizables"
            )

        # Ordenar sólo si **todas** tienen fecha. `sorted` es estable, así que a
        # igual marca de tiempo se conserva el orden de la fuente.
        if all(marca is not None for _, marca in pares):
            pares = sorted(pares, key=lambda par: par[1], reverse=True)

        return {
            "ticker": limpio,
            "noticias": [noticia for noticia, _ in pares[:tope]],
            "error": "",
        }
    except ErrorNoticias as exc:
        return _vacio(ticker, str(exc))
    except Exception as exc:  # noqa: BLE001 - nada escapa de esta función
        return _vacio(
            ticker,
            f"error inesperado leyendo titulares de {ticker}: "
            f"{type(exc).__name__}: {exc}",
        )
