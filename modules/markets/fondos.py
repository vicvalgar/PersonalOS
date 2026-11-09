"""Valor liquidativo de fondos desde quefondos.com.

Yahoo no conoce los ISIN de fondos europeos, así que los fondos necesitan otra
fuente. quefondos publica el valor liquidativo diario de fondos españoles,
luxemburgueses, irlandeses y noruegos.

**Lo que sale del equipo**: sólo el ISIN. Ni participaciones ni importes.

**Cómo se valora un fondo**: el valor liquidativo es el precio **por
participación**, no el valor de la posición. Para saber cuánto vale hace falta:

    valor = participaciones x valor liquidativo

El usuario conoce el valor, no las participaciones. Por eso `participaciones()`
las deriva una sola vez a partir de un valor declarado y un NAV conocidos, y a
partir de ahí el valor se recalcula solo con cada NAV nuevo.

Sin LLM: leer un número de una página no necesita modelo (regla dura 7).
"""

from __future__ import annotations

import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

BASE = "https://www.quefondos.com/es/fondos/ficha/index.html?isin="
AGENTE = "Mozilla/5.0 (compatible; VictorIA/0.1)"

# El HTML trae: Valor liquidativo: </span><span class="floatright">124,490000 EUR</span>
# Se tolera cualquier cosa entre la etiqueta y el número, porque la maqueta cambia.
PATRON = re.compile(r"Valor liquidativo:[\s\S]{0,200}?(\d{1,6},\d{2,6})")
PATRON_FECHA = re.compile(r"(\d{2}/\d{2}/\d{4})")


class ErrorDeFondo(Exception):
    """No se pudo obtener el valor liquidativo."""


@dataclass(frozen=True)
class ValorLiquidativo:
    isin: str
    valor: Decimal
    fecha: str = ""


class Transporte:
    def obtener(self, url: str, timeout: float = 20.0) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": AGENTE})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", errors="replace")


def url_de(isin: str) -> str:
    return BASE + isin.strip()


def interpretar(isin: str, html: str) -> ValorLiquidativo:
    m = PATRON.search(html)
    if not m:
        raise ErrorDeFondo(f"{isin}: la página no trae valor liquidativo")

    crudo = m.group(1).replace(".", "").replace(",", ".")
    try:
        valor = Decimal(crudo)
    except InvalidOperation as exc:
        raise ErrorDeFondo(f"{isin}: valor no interpretable: {m.group(1)!r}") from exc

    if valor <= 0:
        raise ErrorDeFondo(f"{isin}: valor liquidativo no positivo: {valor}")

    fecha = ""
    fm = PATRON_FECHA.search(html[m.end():m.end() + 400])
    if fm:
        fecha = fm.group(1)

    return ValorLiquidativo(isin=isin, valor=valor, fecha=fecha)


def fecha_iso(fecha: str) -> str:
    """La fecha de quefondos (dd/mm/aaaa) en ISO, o "" si no se entiende.

    El histórico guarda ISO porque ordena y compara como texto. Una fecha que no
    se puede leer no se adivina: se devuelve vacío y quien la use decide qué
    hacer, que nunca es inventarse el día.
    """
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", (fecha or "").strip())
    if not m:
        return ""
    dia, mes, anio = m.groups()
    return f"{anio}-{mes}-{dia}"


def obtener(isin: str, transporte: Transporte | None = None,
            timeout: float = 20.0) -> ValorLiquidativo:
    transporte = transporte or Transporte()
    try:
        html = transporte.obtener(url_de(isin), timeout)
    except urllib.error.HTTPError as exc:
        raise ErrorDeFondo(f"{isin}: HTTP {exc.code}") from exc
    except Exception as exc:  # noqa: BLE001 - la red no debe tumbar nada
        raise ErrorDeFondo(f"{isin}: {type(exc).__name__}: {exc}") from exc
    return interpretar(isin, html)


def participaciones(valor_declarado: Decimal, nav: Decimal) -> Decimal:
    """Deriva las participaciones de un valor declarado y un NAV.

    Se hace **una sola vez** por fondo. Después, el valor sale de multiplicar por
    el NAV del día.
    """
    if nav <= 0:
        raise ErrorDeFondo("el valor liquidativo tiene que ser positivo")
    from decimal import localcontext

    with localcontext() as ctx:
        ctx.prec = 28
        return (valor_declarado / nav).quantize(Decimal("0.000001"))


def valor_de(participaciones_: Decimal, nav: Decimal) -> Decimal:
    from decimal import localcontext

    with localcontext() as ctx:
        ctx.prec = 28
        return (participaciones_ * nav).quantize(Decimal("0.01"))
