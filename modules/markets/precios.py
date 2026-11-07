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
    fecha: str
    precio: Decimal


@dataclass
class Cotizacion:
    ticker: str
    moneda: str
    actual: Decimal
    cierres: list[Cierre] = field(default_factory=list)
    aviso: str = ""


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
    marcas = bloque.get("timestamp") or []
    cierres_crudos = ((bloque.get("indicators") or {}).get("quote") or [{}])[0].get("close") or []

    cierres: list[Cierre] = []
    for marca, valor in zip(marcas, cierres_crudos):
        precio = _decimal(valor)
        if precio is None:
            continue  # Yahoo deja null en días sin cierre
        try:
            dia = datetime.fromtimestamp(int(marca), tz=timezone.utc).date().isoformat()
        except (ValueError, OSError, OverflowError):
            continue
        cierres.append(Cierre(fecha=dia, precio=precio))

    aviso = ""
    if not cierres:
        aviso = "sin histórico: sólo se actualizó el precio actual"

    return Cotizacion(ticker=ticker, moneda=moneda, actual=actual, cierres=cierres, aviso=aviso)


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
