"""Precios de mercado desde Yahoo Finance.

Gratis y sin clave. Un solo endpoint sirve para acciones, ETFs y cripto
(`BTC-USD`), y devuelve el precio actual **y** el histórico de cierres.

**Lo que sale del equipo**: sólo el ticker (`IWDA.AS`). Las cantidades, el coste
y el total nunca viajan. Aun así, el ticker revela qué se tiene: por eso la
actualización es una acción explícita del usuario, no algo que ocurra al abrir
la página.

Sin LLM: pedir un precio no necesita modelo (regla dura 7).
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Protocol

BASE = "https://query1.finance.yahoo.com/v8/finance/chart/"
AGENTE = "VictorIA/0.1 (proyecto personal)"


class ErrorDePrecio(Exception):
    """No se pudo obtener el precio. Nunca se sustituye por cero."""


@dataclass(frozen=True)
class Cierre:
    """El cierre de un día y, si la fuente lo trae, el máximo y el mínimo.

    `maximo` y `minimo` son opcionales a propósito: un `Cierre` sin ellos es
    válido y no se rellena con el precio. `None` quiere decir «no se sabe».
    """

    fecha: str
    precio: Decimal
    maximo: Decimal | None = None
    minimo: Decimal | None = None


@dataclass
class Cotizacion:
    ticker: str
    moneda: str
    actual: Decimal
    cierres: list[Cierre] = field(default_factory=list)
    aviso: str = ""
    # El nombre con el que la fuente conoce el valor —«Apple Inc.»—, que es lo
    # que se lee en la cartera en vez del ticker. Vacío si no lo trae: no se
    # rellena con el ticker, que ya se sabe y no es un nombre.
    nombre: str = ""


class Transporte(Protocol):
    def obtener(self, url: str, timeout: float) -> str: ...


class TransporteHTTP:
    def obtener(self, url: str, timeout: float = 20.0) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": AGENTE})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", errors="replace")


def url_de(ticker: str, rango: str = "3mo") -> str:
    simbolo = urllib.parse.quote(ticker.strip(), safe="")
    return f"{BASE}{simbolo}?interval=1d&range={urllib.parse.quote(rango)}"


def _decimal(valor: object) -> Decimal | None:
    """Yahoo devuelve floats. Se convierten por str para no heredar el error."""
    if valor is None:
        return None
    try:
        return Decimal(str(valor))
    except Exception:  # noqa: BLE001 - un dato raro se descarta, no rompe
        return None


def interpretar(ticker: str, crudo: str) -> Cotizacion:
    try:
        datos = json.loads(crudo)
    except json.JSONDecodeError as exc:
        raise ErrorDePrecio(f"respuesta no es JSON: {exc}") from exc

    resultado = (datos.get("chart") or {}).get("result") or []
    if not resultado:
        error = (datos.get("chart") or {}).get("error") or {}
        motivo = error.get("description") or "sin resultado"
        raise ErrorDePrecio(f"{ticker}: {motivo}")

    bloque = resultado[0]
    meta = bloque.get("meta") or {}
    actual = _decimal(meta.get("regularMarketPrice"))
    if actual is None:
        raise ErrorDePrecio(f"{ticker}: la respuesta no trae precio actual")

    moneda = str(meta.get("currency") or "EUR")
    nombre = str(meta.get("longName") or meta.get("shortName") or "").strip()
    marcas = bloque.get("timestamp") or []
    quote = ((bloque.get("indicators") or {}).get("quote") or [{}])[0]
    cierres_crudos = quote.get("close") or []
    # Yahoo trae `high` y `low` junto a `close`, alineados por índice. Pueden
    # faltar (o ser más cortos): entonces el día queda sin máximo y sin mínimo,
    # no con el del día de al lado.
    maximos_crudos = quote.get("high") or []
    minimos_crudos = quote.get("low") or []

    def _en(posicion: int, crudos: list) -> Decimal | None:
        return _decimal(crudos[posicion]) if posicion < len(crudos) else None

    cierres: list[Cierre] = []
    for i, marca in enumerate(marcas):
        precio = _decimal(cierres_crudos[i]) if i < len(cierres_crudos) else None
        if precio is None:
            continue  # Yahoo deja null en días sin cierre
        try:
            dia = datetime.fromtimestamp(int(marca), tz=timezone.utc).date().isoformat()
        except (ValueError, OSError, OverflowError):
            continue
        cierres.append(Cierre(
            fecha=dia,
            precio=precio,
            maximo=_en(i, maximos_crudos),
            minimo=_en(i, minimos_crudos),
        ))

    aviso = ""
    if not cierres:
        aviso = "sin histórico: sólo se actualizó el precio actual"

    return Cotizacion(ticker=ticker, moneda=moneda, actual=actual, cierres=cierres,
                      aviso=aviso, nombre=nombre)


def obtener(ticker: str, transporte: Transporte | None = None,
            rango: str = "3mo", timeout: float = 20.0) -> Cotizacion:
    transporte = transporte or TransporteHTTP()
    try:
        crudo = transporte.obtener(url_de(ticker, rango), timeout)
    except urllib.error.HTTPError as exc:
        raise ErrorDePrecio(f"{ticker}: HTTP {exc.code}") from exc
    except Exception as exc:  # noqa: BLE001 - red caída no debe tumbar nada
        raise ErrorDePrecio(f"{ticker}: {type(exc).__name__}: {exc}") from exc
    return interpretar(ticker, crudo)


def hoy() -> str:
    return date.today().isoformat()


# --- Divisas -----------------------------------------------------------------

ECB = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"


def tipos_ecb(transporte: Transporte | None = None, timeout: float = 4.0) -> dict[str, Decimal]:
    """Tipos de cambio del BCE: unidades de cada divisa por un euro.

    Es la fuente oficial y no necesita clave. Si falla, se devuelve un diccionario
    vacío y quien sume tiene que decidir qué hacer: nunca se asume 1:1.

    El plazo por defecto es corto a propósito: esto se pide al abrir una pantalla,
    y una red colgada no puede dejar la página esperando. Los tipos se guardan
    (`service.leer_tipos`), así que el camino normal no sale a la red.
    """
    import re

    transporte = transporte or TransporteHTTP()
    try:
        crudo = transporte.obtener(ECB, timeout)
    except Exception:  # noqa: BLE001 - sin tipos, no se inventa
        return {}

    tipos: dict[str, Decimal] = {"EUR": Decimal("1")}
    for moneda, tasa in re.findall(r'currency=[\'"]([A-Z]{3})[\'"]\s+rate=[\'"]([0-9.]+)[\'"]', crudo):
        valor = _decimal(tasa)
        if valor and valor > 0:
            tipos[moneda] = valor
    return tipos


def a_eur(importe: Decimal, moneda: str, tipos: dict[str, Decimal]) -> Decimal | None:
    """Convierte a euros. Devuelve None si no hay tipo: no se asume 1:1."""
    moneda = (moneda or "EUR").upper()
    if moneda == "EUR":
        return importe
    tasa = tipos.get(moneda)
    if not tasa:
        return None
    from decimal import localcontext

    with localcontext() as ctx:
        ctx.prec = 28
        return importe / tasa
