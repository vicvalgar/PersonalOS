"""Fundamentales de una empresa, desde SEC EDGAR.

Las cuentas que una empresa **presenta** ante el regulador estadounidense:
activos, pasivos, patrimonio, ingresos, beneficio neto y efectivo. Sin clave de
API, sin scraper y sin LLM (regla dura 7): son datos que la empresa firma.

**Por qué EDGAR y no un scraper.** Cada hecho de EDGAR trae la fecha en que se
**presentó** (`filed`), no sólo el periodo que cubre. Eso es lo que hace posible
el *point-in-time*: al analizar el 2025-01-01, un balance presentado el
2025-10-31 **no existía todavía** y no se puede usar. `resumen(..., hasta=...)`
filtra por fecha de presentación. Un scraper devuelve siempre «lo último», que es
mirar el futuro.

**Las reglas de la SEC, que son parte del contrato:**

  - **Sin clave**, pero la petición tiene que identificarse: la SEC rechaza un
    `User-Agent` sin dirección de contacto. Se lee `SEC_EDGAR_USER_AGENT` del
    entorno; si no está, se usa `AGENTE_POR_DEFECTO`, que identifica al proyecto
    pero **no es una dirección de contacto real**. Para usarlo de verdad, exportá
    `SEC_EDGAR_USER_AGENT="VictorIA/0.1 (tu@correo)"`.
  - **Diez peticiones por segundo como máximo.** Acá se hace una por vez, sin
    paralelismo, y `TransporteHTTP` espera `INTERVALO` entre peticiones: queda
    muy por debajo del límite y no hay reintentos que lo martillen.
  - Un resumen son **dos** peticiones (`company_tickers.json` y el
    `companyfacts` de la empresa). No se cachean a propósito: el estado no
    sobrevive entre llamadas y un test no puede quedar contaminado por otro.

**Nunca se lanza.** Ni una red caída, ni un ticker que la SEC no conoce, ni un
JSON roto: se devuelve la forma de `resumen` con `error` en español y las seis
cifras en `None`. Un dict vacío presentado como éxito es peor que un error.

**Sin CIK no hay cuentas.** Una empresa extranjera o un fondo puede no presentar
ante la SEC; entonces no hay cifras que dar. No se rellena con ceros ni con
«parecido»: se dice que no hay.

Reglas monetarias, heredadas de `modules/markets/service.py` y **repetidas acá**
porque el ADR 003 prohíbe los imports cruzados entre módulos:

  - Todo es `Decimal`. EDGAR devuelve números JSON, que se convierten en el
    borde con `Decimal(str(...))`: nunca se deja entrar un `float`.
  - La aritmética va en un contexto explícito de 28 dígitos y termina en
    `_redondear`, con exponente nombrado (`CIFRA`) y modo explícito.
  - `None` quiere decir «no hay dato presentado», nunca cero.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation, localcontext
from typing import Protocol

__all__ = [
    "AGENTE_POR_DEFECTO",
    "CONCEPTOS",
    "ErrorEdgar",
    "Transporte",
    "TransporteHTTP",
    "cik_de",
    "hechos",
    "resumen",
]

# --- Dónde vive el dato -------------------------------------------------------

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
HECHOS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

# La SEC pide identificarse con una dirección de contacto. Este valor por defecto
# identifica al proyecto pero no es un correo real: si esto se usa en serio,
# exportá `SEC_EDGAR_USER_AGENT` con el tuyo.
AGENTE_POR_DEFECTO = "VictorIA/0.1 (proyecto personal; contacto: victoria.local)"

# 10 peticiones por segundo es el techo que publica la SEC. Se espera bastante
# más de lo necesario: una petición cada 150 ms son ~6,6 por segundo.
INTERVALO = 0.15

# Plazo corto: esto se pide al abrir una pantalla y una red colgada no puede
# dejar la página esperando.
PLAZO = 10.0

# --- Qué se lee de `companyfacts` --------------------------------------------

# Los nombres de los conceptos son los de la taxonomía `us-gaap`, en inglés
# porque así los publica la SEC. Se prueban en orden: el primero que tenga un
# hecho presentado gana, y si dos conceptos tienen hechos, gana el presentado más
# recientemente. Por eso `Revenues` —que muchas empresas dejaron de usar en
# 2018— no le gana a la etiqueta actual de ingresos.
CONCEPTOS: dict[str, tuple[str, ...]] = {
    "activos": ("Assets",),
    "pasivos": ("Liabilities",),
    "patrimonio": (
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ),
    "ingresos": (
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "SalesRevenueNet",
    ),
    "beneficio_neto": ("NetIncomeLoss",),
    "efectivo": (
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
    ),
}

# Todo se informa en dólares. Las demás unidades de un hecho (`shares`,
# `USD/shares`) son otra cosa y no se mezclan con las cuentas.
UNIDAD = "USD"

# Un flujo (ingresos, beneficio) puede venir de un trimestre o de un ejercicio, y
# las dos cifras no se comparan. Se prefiere el periodo anual cuando existe; si
# no hay ninguno presentado, se usa el que haya y el `periodo` lo dice.
DIAS_ANUAL_MIN = 330
DIAS_ANUAL_MAX = 400

# Dos decimales: la SEC informa unidades enteras de dólar, así que fijar el
# exponente no cambia ningún valor y hace comparables las cifras entre sí.
CIFRA = "0.01"

PRECISION = 28

# Última petición, para no pasar del límite de la SEC. Vive en el transporte
# HTTP, que es el único que sale a la red: los transportes inyectados en los
# tests no esperan nada.
_ULTIMA_PETICION = 0.0


class ErrorEdgar(Exception):
    """No se pudo leer el dato. Nunca se sustituye por cero ni por una suposición."""


class Transporte(Protocol):
    def obtener(self, url: str, timeout: float) -> str: ...


class TransporteHTTP:
    """La única salida a la red del módulo: una petición, con su `User-Agent`."""

    def obtener(self, url: str, timeout: float = PLAZO) -> str:
        global _ULTIMA_PETICION
        espera = INTERVALO - (time.monotonic() - _ULTIMA_PETICION)
        if espera > 0:
            time.sleep(espera)
        _ULTIMA_PETICION = time.monotonic()
        peticion = urllib.request.Request(
            url,
            headers={
                "User-Agent": _agente(),
                "Accept-Encoding": "identity",
            },
        )
        with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
            return respuesta.read().decode("utf-8", errors="replace")


def _agente() -> str:
    """El `User-Agent` con el que nos identificamos ante la SEC.

    `SEC_EDGAR_USER_AGENT` manda si está: es la forma de poner un contacto real
    sin tocar el código.
    """
    return os.environ.get("SEC_EDGAR_USER_AGENT", "").strip() or AGENTE_POR_DEFECTO


# --- Conversión en el borde ---------------------------------------------------

def _fecha(valor: object) -> date | None:
    """Una fecha ISO de EDGAR, o `None` si no lo es. No se adivina el formato."""
    if not isinstance(valor, str):
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError:
        return None


def _decimal(valor: object) -> Decimal | None:
    """Un número de EDGAR en `Decimal`, o `None` si no es un número.

    Se convierte por `str` para no heredar el error binario de un float. Un
    booleano no es un número aunque Python lo deje sumar.
    """
    if isinstance(valor, bool) or not isinstance(valor, (int, float, str)):
        return None
    try:
        numero = Decimal(str(valor))
    except (InvalidOperation, ValueError):
        return None
    if not numero.is_finite():
        return None
    return numero


def _redondear(valor: Decimal) -> Decimal:
    """Redondeo explícito al final. Sin exponente por defecto: no se inventa precisión."""
    with localcontext() as ctx:
        ctx.prec = max(
            PRECISION,
            len(valor.as_tuple().digits) + abs(valor.as_tuple().exponent) + 8,
        )
        ctx.rounding = ROUND_HALF_EVEN
        return valor.quantize(Decimal(CIFRA))


# --- Peticiones ---------------------------------------------------------------

def _pedir(url: str, transporte: Transporte | None, timeout: float) -> str:
    transporte = transporte or TransporteHTTP()
    try:
        return transporte.obtener(url, timeout)
    except urllib.error.HTTPError as exc:
        raise ErrorEdgar(f"la SEC respondió HTTP {exc.code} para {url}") from exc
    except Exception as exc:  # noqa: BLE001 - una red caída no debe tumbar nada
        raise ErrorEdgar(
            f"no se pudo hablar con la SEC: {type(exc).__name__}: {exc}"
        ) from exc


def _json(crudo: str, etiqueta: str) -> dict:
    """El JSON de la SEC, o un error que dice qué llegó."""
    try:
        datos = json.loads(crudo)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ErrorEdgar(f"la respuesta de la SEC ({etiqueta}) no es JSON: {exc}") from exc
    if not isinstance(datos, dict):
        raise ErrorEdgar(
            f"la respuesta de la SEC ({etiqueta}) no es un objeto JSON: "
            f"llegó {type(datos).__name__}"
        )
    return datos


def _cik(ticker: str, transporte: Transporte | None, timeout: float) -> tuple[str, str]:
    """`(cik de diez dígitos, razón social)`. Lanza `ErrorEdgar` si no está."""
    limpio = (ticker or "").strip().upper()
    if not limpio:
        raise ErrorEdgar("no se pidió ningún ticker: no hay nada que buscar en la SEC")

    datos = _json(_pedir(TICKERS_URL, transporte, timeout), "company_tickers.json")

    # El archivo es `{"0": {...}, "1": {...}}`, con claves correlativas. Se
    # acepta también una lista por si la SEC cambia la forma, sin suponerla.
    entradas = datos.values() if isinstance(datos, dict) else datos
    for entrada in entradas:
        if not isinstance(entrada, dict):
            continue
        if str(entrada.get("ticker") or "").strip().upper() != limpio:
            continue
        crudo = entrada.get("cik_str")
        if isinstance(crudo, bool) or not isinstance(crudo, int):
            continue
        return f"{crudo:010d}", str(entrada.get("title") or "")

    raise ErrorEdgar(
        f"{limpio}: no figura en la lista de la SEC, así que no hay CIK ni cuentas "
        "que leer (¿es una empresa extranjera o un fondo?)"
    )


# --- Lectura de los hechos ----------------------------------------------------

def _candidatos(us_gaap: dict, conceptos: tuple[str, ...], hasta: date | None) -> list[dict]:
    """Todos los hechos utilizables de un concepto, ya filtrados por fecha.

    Un hecho sirve si trae `end` y `filed` como fechas ISO, si su valor es un
    número y si se presentó **antes o el mismo día** de `hasta`. Lo que no
    cumple se descarta en silencio: es un dato que no se puede usar, no un error
    de la consulta.
    """
    salida: list[dict] = []
    for indice, concepto in enumerate(conceptos):
        bloque = us_gaap.get(concepto)
        if not isinstance(bloque, dict):
            continue
        unidades = bloque.get("units")
        if not isinstance(unidades, dict):
            continue
        for unidad, lista in unidades.items():
            if unidad != UNIDAD or not isinstance(lista, list):
                continue
            for hecho in lista:
                if not isinstance(hecho, dict):
                    continue
                presentado = _fecha(hecho.get("filed"))
                periodo = _fecha(hecho.get("end"))
                if presentado is None or periodo is None:
                    continue
                if hasta is not None and presentado > hasta:
                    continue  # todavía no se había presentado: no se usa
                valor = _decimal(hecho.get("val"))
                if valor is None:
                    continue
                salida.append({
                    "valor": valor,
                    "periodo": periodo,
                    "presentado": presentado,
                    "dias": _dias(hecho),
                    "indice": indice,
                })
    return salida


def _dias(hecho: dict) -> int | None:
    """Cuántos días cubre el hecho. `None` en un saldo, que es instantáneo."""
    inicio = _fecha(hecho.get("start"))
    fin = _fecha(hecho.get("end"))
    if inicio is None or fin is None:
        return None
    return (fin - inicio).days


def _elegir(candidatos: list[dict]) -> dict | None:
    """El hecho más reciente que se conocía, con su periodo y su presentación.

    Entre los presentados gana el de presentación más nueva; a igual
    presentación, el periodo más nuevo (un 10-K informa dos ejercicios a la vez).
    Y si hay periodos anuales, se prefiere el anual: un trimestre y un año no son
    la misma cifra.
    """
    if not candidatos:
        return None
    anuales = [
        c for c in candidatos
        if c["dias"] is not None and DIAS_ANUAL_MIN <= c["dias"] <= DIAS_ANUAL_MAX
    ]
    mejor = max(
        anuales or candidatos,
        key=lambda c: (c["presentado"], c["periodo"], -c["indice"]),
    )
    return {
        "valor": _redondear(mejor["valor"]),
        "periodo": mejor["periodo"].isoformat(),
        "presentado": mejor["presentado"].isoformat(),
    }


def _limite(hasta: str | None) -> date | None:
    """La fecha de análisis, validada. Un `hasta` ilegible no se ignora en silencio."""
    if hasta is None:
        return None
    if not isinstance(hasta, str):
        raise ErrorEdgar(f"hasta tiene que ser una fecha ISO, no {type(hasta).__name__}")
    limite = _fecha(hasta.strip())
    if limite is None:
        raise ErrorEdgar(f"hasta no es una fecha ISO (YYYY-MM-DD): {hasta!r}")
    return limite


def _vacio(ticker: str, error: str) -> dict:
    """El resultado de un fallo: la misma forma, las seis cifras en `None`.

    Es el único sitio que construye un resumen fallido, para que la pantalla no
    tenga que distinguir éxito de error para leer el dict.
    """
    return {
        "ticker": ticker,
        "cik": "",
        "nombre": "",
        "cifras": {nombre: None for nombre in CONCEPTOS},
        "error": error,
    }


# --- Lo que se usa desde fuera ------------------------------------------------

def cik_de(ticker: str, *, transporte: Transporte | None = None,
           timeout: float = PLAZO) -> str | None:
    """El CIK de la SEC para un ticker, con diez dígitos. `None` si no está.

    Diez dígitos porque así lo pide la URL de `companyfacts`. `None` —no `""`—
    cuando el ticker no figura: es «no hay dato», no «hay una cadena vacía».
    """
    try:
        return _cik(ticker, transporte, timeout)[0]
    except ErrorEdgar:
        return None


def hechos(ticker: str, *, transporte: Transporte | None = None,
           timeout: float = PLAZO) -> dict:
    """El `companyfacts` crudo de una empresa, o `{}` si no se pudo leer.

    Es el JSON tal como lo publica la SEC: sirve para mirar conceptos que
    `resumen` no cubre sin volver a bajar el archivo.
    """
    try:
        cik, _ = _cik(ticker, transporte, timeout)
        return _json(
            _pedir(HECHOS_URL.format(cik=cik), transporte, timeout),
            f"companyfacts de {ticker}",
        )
    except ErrorEdgar:
        return {}


def resumen(ticker: str, *, transporte: Transporte | None = None,
            timeout: float = PLAZO, hasta: str | None = None) -> dict:
    """Las seis cifras de una empresa, con su periodo y su fecha de presentación.

    `hasta` es la fecha de análisis (ISO): **ningún hecho presentado después se
    usa**. Sin `hasta` se usa lo último presentado, que es lo correcto para «hoy».
    Si al límite no había nada presentado, la cifra es `None`: no hay dato, y eso
    es distinto de cero.

    Nunca lanza. Devuelve siempre la misma forma: `ticker`, `cik`, `nombre`,
    `cifras` (las seis claves, cada una un dict o `None`) y `error` (`""` si todo
    salió bien).
    """
    try:
        limite = _limite(hasta)
        cik, nombre_lista = _cik(ticker, transporte, timeout)
        datos = _json(
            _pedir(HECHOS_URL.format(cik=cik), transporte, timeout),
            f"companyfacts de {ticker}",
        )
        us_gaap = (datos.get("facts") or {}).get("us-gaap") or {}
        if not isinstance(us_gaap, dict):
            us_gaap = {}
        cifras = {
            nombre: _elegir(_candidatos(us_gaap, conceptos, limite))
            for nombre, conceptos in CONCEPTOS.items()
        }
        return {
            "ticker": ticker,
            "cik": cik,
            # La razón social que informa la SEC; si el archivo no la trae, la de
            # la lista de tickers, que es la misma fuente.
            "nombre": str(datos.get("entityName") or nombre_lista or ""),
            "cifras": cifras,
            "error": "",
        }
    except ErrorEdgar as exc:
        return _vacio(ticker, str(exc))
    except Exception as exc:  # noqa: BLE001 - nada escapa de esta función
        return _vacio(ticker, f"error inesperado leyendo {ticker}: {type(exc).__name__}: {exc}")
