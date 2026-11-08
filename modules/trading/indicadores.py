"""Indicadores técnicos sobre una serie de cierres.

Aritmética pura: entra una secuencia de cierres, sale un número. Sin base de
datos, sin red, sin reloj, sin azar. Los cierres vienen de
`markets_precio_historial`, que guarda **sólo el cierre** de cada instrumento y
día: `(instrumento, fecha, precio)`.

**Lo que se puede calcular con cierres**: SMA, EMA, RSI, MACD y Bollinger.
**Lo que no**: el ATR necesita máximo y mínimo de cada sesión, y el histórico no
los guarda. No se aproxima desde los cierres ni se inventa: queda fuera hasta
que se guarden datos OHLC, que es otra tarea. `NO_CALCULABLES` lo dice para que
el informe pueda explicarlo en vez de mostrar un hueco sin motivo.

Reglas monetarias, heredadas de `modules/markets/service.py` y **repetidas acá**
porque el ADR 003 prohíbe los imports cruzados entre módulos:

  - Todo es `Decimal`. **`float` está prohibido y se rechaza**: un float ya
    perdió precisión antes de llegar.
  - La aritmética intermedia va en un contexto explícito de 28 dígitos.
  - Toda función termina en `_redondear`, con exponente nombrado (`PRECIO`) y
    modo explícito (`ROUND_HALF_EVEN`). No hay exponente por defecto.
  - La raíz cuadrada de la desviación típica es `Decimal.sqrt()` dentro de ese
    contexto, nunca `math.sqrt`.

**`None` quiere decir «no alcanza»**, nunca cero y nunca «calculado con lo que
había». Una SMA de 200 sobre 65 cierres es `None`: el informe puede decir «no
alcanza» en vez de mostrar una cifra falsa.

Definiciones, que son las estándar y no una variante propia:

  - **SMA**: media aritmética de los últimos `n` cierres.
  - **EMA**: sembrada con la SMA de los primeros `n` cierres y después
    `EMA_t = cierre_t * k + EMA_{t-1} * (1 - k)`, con `k = 2 / (n + 1)`.
  - **RSI de Wilder** (`n = 14`): medias **suavizadas**, no la simple.
    La semilla es la media simple de las `n` primeras variaciones y después
    `media_t = (media_{t-1} * (n - 1) + variacion_t) / n`.
    `RSI = 100 - 100 / (1 + RS)`, con `RS = media_ganancia / media_perdida`.
  - **MACD** 12/26/9: línea = EMA(12) − EMA(26); señal = EMA(9) de la línea;
    histograma = línea − señal.
  - **Bollinger** 20 periodos a 2 desviaciones típicas **de la población**
    (dividiendo por `n`, no por `n - 1`), que es la definición original.

Sin LLM: una media no necesita modelo (regla dura 7).
"""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from typing import Sequence

__all__ = [
    "ErrorIndicador",
    "PRECIO",
    "NO_CALCULABLES",
    "sma",
    "ema",
    "rsi",
    "macd",
    "bollinger",
    "indicadores",
]

# Cuatro decimales: un indicador sobre precios no necesita más, y así el informe
# muestra cifras comparables entre sí. Es un exponente nombrado, no el del
# contexto por defecto.
PRECIO = "0.0001"

# Dígitos de la aritmética intermedia. El mismo que usan las cuentas de dinero.
PRECISION = 28

MACD_RAPIDA = 12
MACD_LENTA = 26
MACD_SENAL = 9

# Lo que el histórico no permite calcular, y por qué. No se devuelve un `None`
# por ATR: un `None` significa «no alcanzan los datos», y acá el problema es que
# el dato no existe en ninguna cantidad.
NO_CALCULABLES = {
    "atr": (
        "necesita máximo y mínimo de cada sesión (OHLC); "
        "markets_precio_historial sólo guarda el cierre"
    ),
}


class ErrorIndicador(ValueError):
    """Una serie o una ventana mal formada. Nunca se corrige en silencio."""


# --- Validación y redondeo ---------------------------------------------------

def _ventana(n: object, nombre: str = "n") -> int:
    """La ventana tiene que ser un entero positivo. Nada de 0 ni de 2.5."""
    if isinstance(n, bool) or not isinstance(n, int):
        raise ErrorIndicador(
            f"{nombre} tiene que ser un entero, no {type(n).__name__}"
        )
    if n <= 0:
        raise ErrorIndicador(f"{nombre} tiene que ser mayor que cero, y llegó {n}")
    return n


def _serie(cierres: Sequence[Decimal]) -> tuple[Decimal, ...]:
    """Copia la serie a Decimal, rechazando lo que ya perdió precisión.

    Se acepta `Decimal` y `int` (que es exacto). Se rechaza `float` porque un
    float ya perdió precisión antes de llegar, y `str` porque convertir texto a
    precio es trabajo de quien lee la base, no de quien calcula.
    """
    limpios: list[Decimal] = []
    for i, cierre in enumerate(cierres):
        if isinstance(cierre, bool):
            raise ErrorIndicador(f"el cierre {i} es un booleano, no un precio")
        if isinstance(cierre, float):
            raise ErrorIndicador(
                f"float prohibido en el cierre {i} ({cierre!r}): usá Decimal. "
                "Un float ya perdió precisión."
            )
        if isinstance(cierre, Decimal):
            limpios.append(cierre)
        elif isinstance(cierre, int):
            limpios.append(Decimal(cierre))
        else:
            raise ErrorIndicador(
                f"el cierre {i} es {type(cierre).__name__}: "
                "la serie tiene que llegar en Decimal"
            )
    return tuple(limpios)


def _redondear(valor: Decimal) -> Decimal:
    """Redondeo explícito al final. Sin exponente por defecto: no se inventa precisión."""
    with localcontext() as ctx:
        # Contexto derivado del tamaño del operando: no depende del llamante.
        ctx.prec = max(
            PRECISION,
            len(valor.as_tuple().digits) + abs(valor.as_tuple().exponent) + 8,
        )
        ctx.rounding = ROUND_HALF_EVEN
        return valor.quantize(Decimal(PRECIO))


def _media(valores: Sequence[Decimal]) -> Decimal:
    """Media aritmética en el contexto explícito de trabajo."""
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return sum(valores, Decimal("0")) / len(valores)


def _ema_serie(valores: Sequence[Decimal], n: int) -> list[Decimal]:
    """Serie de EMA sembrada con la SMA de los primeros `n`, en orden.

    `salida[i]` corresponde a `valores[n - 1 + i]`. Devuelve una lista vacía si
    no alcanzan los datos, para que quien llame decida entre `None` y seguir.
    """
    if len(valores) < n:
        return []
    with localcontext() as ctx:
        ctx.prec = PRECISION
        k = Decimal(2) / Decimal(n + 1)
        anterior = sum(valores[:n], Decimal("0")) / n
        salida = [anterior]
        for valor in valores[n:]:
            anterior = valor * k + anterior * (Decimal(1) - k)
            salida.append(anterior)
    return salida


# --- Indicadores -------------------------------------------------------------

def sma(cierres: Sequence[Decimal], n: int) -> Decimal | None:
    """Media simple de los últimos `n` cierres. `None` si hay menos de `n`."""
    n = _ventana(n)
    serie = _serie(cierres)
    if len(serie) < n:
        return None
    return _redondear(_media(serie[-n:]))


def ema(cierres: Sequence[Decimal], n: int) -> Decimal | None:
    """EMA de toda la serie, con `k = 2 / (n + 1)`.

    La semilla es la SMA de los primeros `n` cierres (no el primer cierre: eso
    daría una EMA distinta según dónde empiece la serie). Hacen falta al menos
    `n` cierres; `None` si no alcanzan.
    """
    n = _ventana(n)
    serie = _serie(cierres)
    valores = _ema_serie(serie, n)
    if not valores:
        return None
    return _redondear(valores[-1])


def rsi(cierres: Sequence[Decimal], n: int = 14) -> Decimal | None:
    """RSI de Wilder sobre toda la serie. `None` si hay menos de `n + 1` cierres.

    Hacen falta `n + 1` cierres porque el RSI se calcula sobre `n` variaciones.

    Los dos extremos están definidos: sin pérdidas el RSI es 100 y sin ganancias
    es 0. Una serie **plana** deja `0 / 0`, que no está definido; se devuelve 50,
    el neutro. Es una convención, no un cálculo, y por eso queda escrita acá.
    """
    n = _ventana(n)
    serie = _serie(cierres)
    if len(serie) < n + 1:
        return None

    with localcontext() as ctx:
        ctx.prec = PRECISION
        variaciones = [serie[i] - serie[i - 1] for i in range(1, len(serie))]
        ganancias = [v if v > 0 else Decimal("0") for v in variaciones]
        perdidas = [-v if v < 0 else Decimal("0") for v in variaciones]

        # Semilla de Wilder: media simple de las n primeras variaciones.
        media_ganancia = sum(ganancias[:n], Decimal("0")) / n
        media_perdida = sum(perdidas[:n], Decimal("0")) / n
        # Y después suavizado, que es lo que lo distingue del RSI simple.
        for i in range(n, len(variaciones)):
            media_ganancia = (media_ganancia * (n - 1) + ganancias[i]) / n
            media_perdida = (media_perdida * (n - 1) + perdidas[i]) / n

        if media_perdida == 0:
            if media_ganancia == 0:
                return _redondear(Decimal("50"))  # serie plana: 0/0
            return _redondear(Decimal("100"))     # sólo sube
        if media_ganancia == 0:
            return _redondear(Decimal("0"))       # sólo baja

        rs = media_ganancia / media_perdida
        return _redondear(Decimal("100") - (Decimal("100") / (Decimal("1") + rs)))


def macd(cierres: Sequence[Decimal]) -> dict | None:
    """MACD 12/26/9: `{"macd", "senal", "histograma"}`, todo `Decimal`.

    `None` si hay menos de 34 cierres: 26 para la EMA lenta y 9 más para la
    señal, que es la EMA de la línea MACD.

    El histograma se calcula sobre la línea y la señal **ya redondeadas**, para
    que la resta que muestra el informe cuadre exactamente. La diferencia con
    restar en precisión completa es menor que el último decimal.
    """
    serie = _serie(cierres)
    if len(serie) < MACD_LENTA + MACD_SENAL - 1:
        return None

    rapida = _ema_serie(serie, MACD_RAPIDA)
    lenta = _ema_serie(serie, MACD_LENTA)
    if not rapida or not lenta:
        return None

    # `rapida[i]` es el cierre 11 + i y `lenta[i]` el 25 + i: hay que alinear.
    desfase = MACD_LENTA - MACD_RAPIDA
    with localcontext() as ctx:
        ctx.prec = PRECISION
        linea = [rapida[i + desfase] - lenta[i] for i in range(len(lenta))]

    senal = _ema_serie(linea, MACD_SENAL)
    if not senal:
        return None

    valor_macd = _redondear(linea[-1])
    valor_senal = _redondear(senal[-1])
    return {
        "macd": valor_macd,
        "senal": valor_senal,
        "histograma": _redondear(valor_macd - valor_senal),
    }


def bollinger(cierres: Sequence[Decimal], n: int = 20,
              desviaciones: Decimal = Decimal("2")) -> dict | None:
    """Bandas de Bollinger: `{"media", "superior", "inferior", "desviacion"}`.

    La banda central es la SMA de `n` y las bandas están a `desviaciones`
    desviaciones típicas **de la población** (dividiendo por `n`). La raíz se
    hace con `Decimal.sqrt()` en el contexto explícito, nunca con `math.sqrt`.

    `None` si hay menos de `n` cierres.
    """
    n = _ventana(n)
    if isinstance(desviaciones, bool) or isinstance(desviaciones, float):
        raise ErrorIndicador(
            f"desviaciones tiene que ser Decimal, no {type(desviaciones).__name__}: "
            "un float ya perdió precisión"
        )
    if not isinstance(desviaciones, Decimal):
        raise ErrorIndicador(
            f"desviaciones tiene que ser Decimal, no {type(desviaciones).__name__}"
        )
    if desviaciones < 0:
        raise ErrorIndicador("las desviaciones no pueden ser negativas")

    serie = _serie(cierres)
    if len(serie) < n:
        return None

    ventana = serie[-n:]
    with localcontext() as ctx:
        ctx.prec = PRECISION
        ctx.rounding = ROUND_HALF_EVEN
        media = sum(ventana, Decimal("0")) / n
        varianza = sum(((v - media) ** 2 for v in ventana), Decimal("0")) / n
        desviacion = varianza.sqrt()
        ancho = desviaciones * desviacion
        return {
            "media": _redondear(media),
            "superior": _redondear(media + ancho),
            "inferior": _redondear(media - ancho),
            "desviacion": _redondear(desviacion),
        }


def indicadores(cierres: Sequence[Decimal]) -> dict:
    """Todo lo anterior de una vez, con `None` donde no alcance.

    Las ventanas son las que se leen en un informe: SMA de 20, 50 y 200, EMA de
    20, RSI de 14, MACD 12/26/9 y Bollinger de 20 a 2 desviaciones. Un informe
    puede decir «no alcanza» de cada cosa por separado, que es justo lo que un
    `None` permite y un cero no.

    El ATR no aparece acá: no es que falten datos, es que el histórico no los
    tiene (ver `NO_CALCULABLES`). Devolver `None` lo confundiría con «no alcanza».
    """
    serie = _serie(cierres)
    return {
        "sma_20": sma(serie, 20),
        "sma_50": sma(serie, 50),
        "sma_200": sma(serie, 200),
        "ema_20": ema(serie, 20),
        "rsi_14": rsi(serie, 14),
        "macd": macd(serie),
        "bollinger": bollinger(serie, 20, Decimal("2")),
    }
