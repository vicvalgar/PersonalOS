#!/usr/bin/env python3
"""Puerta T1 de F5 · una corrida real contra Mistral con datos públicos.

Esto **no es un módulo**: es la puerta que decide si `modules/trading/` llega a
existir (`odd/tasks/trading-agents.md`, S6). Una corrida, un informe, su coste.
Si el informe no es mejor que leer el precio y el histórico, se borra la idea.

Qué hace, en orden:

1. Abre la base en **sólo lectura** y toma **tres tickers**. Nada más.
2. Arma un contexto público por ticker: **nombre y mercado** (del `meta` de
   Yahoo), precio actual, variación sobre el histórico disponible; y la
   **serie** del EUR/USD del BCE (primero, último, fechas y variación), no un
   solo tipo.
3. Manda un pedido por el **router** (`core.router`), con
   `clasificacion="public"` y `proveedor="mistral"`.
4. Imprime el informe, los tokens, la latencia, el proveedor y el modelo que el
   router eligió de verdad, y el coste en euros **sólo si** hay un precio por
   millón de tokens con fuente. Si no lo hay, dice `coste: desconocido`.

S1 — sólo datos públicos. El prompt lleva tickers, **el nombre y el mercado que
publica Yahoo**, precios, variaciones y la serie del tipo de cambio. **No lleva
ni una posición, ni una cantidad, ni un céntimo del usuario, ni el nombre con el
que el usuario bautizó sus instrumentos**: el nombre de la empresa lo da la
fuente pública, no la base del usuario, y no se pide al modelo que traduzca un
ticker a una empresa (en la primera corrida lo tradujo mal: ASPI no es Aspira
Women's Health). La tabla
`markets_operacion` (cantidades, coste, comisiones) no se consulta en ningún
punto de este archivo: no hay una sola consulta que la nombre. El nombre del
instrumento se usa únicamente como clave de join dentro de SQLite (`i.instrumento
= p.instrumento`), nunca se selecciona, nunca se imprime y nunca entra al prompt.
El prompt que se envía se imprime en pantalla para que la afirmación sea
verificable, no una promesa.

S2 — se habla con el router, nunca con el proveedor. Este script no importa
`urllib`, no construye ninguna URL de proveedor de IA, no habla HTTP con el
proveedor y **no lee, imprime ni registra ninguna clave**: la clave la resuelve
`Router` desde el entorno, y aquí no se toca. Para el dato público (Yahoo y BCE)
se reutiliza el transporte que ya existe en `modules/markets/precios.py`.

S3 — la medición es el punto. Una corrida sin tokens y sin latencia no es un
resultado, así que se imprimen siempre, también cuando el router rechaza.

Sin dependencias nuevas: sólo la biblioteca estándar y lo que ya está en el repo.

Uso:
    python scripts/puerta_trading.py
    python scripts/puerta_trading.py --tickers NVDA,AAPL,CVX
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from decimal import Decimal, localcontext
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

from core import config, db  # noqa: E402
from core.router import Peticion, Router  # noqa: E402
from modules.markets import precios  # noqa: E402
from modules.markets.service import mapeos  # noqa: E402

# --- Parámetros de la corrida ------------------------------------------------

TICKERS_A_LEER = 3
MAX_TOKENS = 800          # una nota de <300 palabras no necesita más
TIMEOUT_S = 120.0
MODELO = "grande"         # clave lógica: el router la resuelve a un modelo real
PROVEEDOR = "mistral"
CLASIFICACION = "public"  # S1: lo único que sale es dato público

# Precio en **dólares** por millón de tokens: `modelo -> (entrada, salida, fuente)`.
#
# Un coste inventado es peor que un coste desconocido: el criterio de abandono
# de S6 se apoya en este número. Sólo se rellena con un precio que ya esté
# verificado y anotado en el repo, con su fuente. Si el modelo no está aquí, la
# corrida imprime `coste: desconocido` y no adivina.
#
# `mistral-large-latest` NO está, y no es un olvido: `docs/experimentos/
# M1b-contexto-grande-y-mistral.md` §2 lo deja literalmente «sin verificar».
# Para tener una corrida con coste en euros, usar `--modelo zai-glm-5-3-flash`,
# que es el único precio verificado de ese experimento.
PRECIOS_POR_MILLON: dict[str, tuple[Decimal, Decimal, str]] = {
    "zai-glm-5-3-flash": (
        Decimal("0.15"),
        Decimal("0.50"),
        "docs/experimentos/M1b-contexto-grande-y-mistral.md §2 «Coste» "
        "(0,15 $/M entrada, 0,50 $/M salida)",
    ),
}

MICROEURO = "0.000001"

# Serie de 90 días del BCE. No es un tipo: es el histórico, que es lo que
# permite decir una variación. Un solo tipo no sostiene ninguna frase sobre
# tendencia (en la primera corrida el modelo rellenó ese hueco y se equivocó).
ECB_HISTORICO = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
TIMEOUT_DATOS_S = 20.0


# --- Base de datos: sólo lectura, sólo tickers -------------------------------


def abrir_lectura(ruta: Path) -> sqlite3.Connection:
    """Conexión del proyecto con la escritura prohibida a nivel de SQLite.

    Se usa `core.db.conectar` porque es el helper del repo (WAL, `busy_timeout`,
    `row_factory`), y encima se pone `query_only`: a partir de aquí cualquier
    `INSERT`/`UPDATE`/`DELETE` de este script falla en vez de tocar la base del
    usuario. Una puerta no escribe.
    """
    conn = db.conectar(ruta)
    conn.execute("PRAGMA query_only=ON")
    return conn


def tickers_publicos(conn: sqlite3.Connection, limite: int) -> list[str]:
    """Los tickers de `mapeos(conn)`, y nada más que los tickers.

    `mapeos` devuelve `{instrumento: {...}}`. Del diccionario se toma **sólo el
    valor `ticker`**: el nombre del instrumento lo puso el usuario y no es un
    dato público, así que no se guarda ni se propaga. Orden alfabético para que
    la corrida sea reproducible y no se elijan los nombres que queden mejor.
    """
    mapa = mapeos(conn)
    tickers = sorted(
        str(info.get("ticker") or "").strip()
        for info in mapa.values()
        if str(info.get("ticker") or "").strip()
    )
    return tickers[:limite]


def datos_publicos(conn: sqlite3.Connection, ticker: str) -> dict:
    """Precio actual y cierres del histórico de un ticker.

    Se consulta por ticker con un join, en vez de usar `precios(conn)`, porque
    esas funciones devuelven diccionarios **indexados por el nombre del
    instrumento**: usarlas metería los nombres del usuario en memoria y en
    pantalla. Aquí el nombre sólo existe dentro de SQLite.

    El histórico de cierres de cada instrumento es `markets_precio_historial`.
    No se usa `service.historial(conn)`: esa función devuelve la serie de
    valoración de la cartera (`valor_total`, `coste_total`), que es un total
    privado y S1 lo prohíbe.
    """
    actual = conn.execute(
        """
        SELECT p.precio AS precio, p.moneda AS moneda
        FROM markets_precio p
        JOIN markets_instrumento i ON i.instrumento = p.instrumento
        WHERE i.ticker = ?
        """,
        (ticker,),
    ).fetchone()

    cierres = conn.execute(
        """
        SELECT h.fecha AS fecha, h.precio AS precio
        FROM markets_precio_historial h
        JOIN markets_instrumento i ON i.instrumento = h.instrumento
        WHERE i.ticker = ?
        ORDER BY h.fecha
        """,
        (ticker,),
    ).fetchall()

    primero = Decimal(cierres[0]["precio"]) if cierres else None
    ultimo = Decimal(cierres[-1]["precio"]) if cierres else None
    precio = Decimal(actual["precio"]) if actual else ultimo

    variacion: Decimal | None = None
    if primero is not None and precio is not None and primero > 0:
        with localcontext() as ctx:
            ctx.prec = 28
            variacion = (precio - primero) / primero * 100

    return {
        "ticker": ticker,
        "precio": precio,
        "moneda": (actual["moneda"] if actual else "") or "",
        "variacion": variacion,
        "cierres": len(cierres),
        "desde": cierres[0]["fecha"] if cierres else "",
        "hasta": cierres[-1]["fecha"] if cierres else "",
    }


def identidad_yahoo(ticker: str, transporte=None) -> dict:
    """Nombre, mercado y tipo de instrumento, del `meta` de Yahoo.

    Un ticker es un identificador opaco: pedirle al modelo que lo traduzca a una
    empresa es pedirle que adivine, y en la primera corrida adivinó mal. El
    nombre lo da la fuente, nunca el modelo.

    Si Yahoo no contesta se devuelve vacío y el prompt dice que falta; no se
    rellena con el ticker ni con suposiciones.
    """
    transporte = transporte or precios.TransporteHTTP()
    vacio = {"nombre": "", "mercado": "", "tipo": ""}
    try:
        crudo = transporte.obtener(precios.url_de(ticker), TIMEOUT_DATOS_S)
        resultado = (json.loads(crudo).get("chart") or {}).get("result") or []
        meta = (resultado[0].get("meta") or {}) if resultado else {}
    except Exception:  # noqa: BLE001 - sin identidad se dice, no se inventa
        return vacio
    return {
        "nombre": str(meta.get("longName") or meta.get("shortName") or "").strip(),
        "mercado": str(meta.get("fullExchangeName") or "").strip(),
        "tipo": str(meta.get("instrumentType") or "").strip(),
    }


def _cierres_ecb(crudo: str) -> list[tuple[str, Decimal]]:
    """(fecha, USD por euro) de cada día del XML de 90 días del BCE.

    El XML anida un `<Cube time="...">` por día con un `<Cube currency=...>` por
    divisa. Se corta por el delimitador del día, así que el USD que se toma es
    el del bloque de esa fecha y nunca el del día siguiente.
    """
    serie: list[tuple[str, Decimal]] = []
    for trozo in crudo.split('<Cube time="')[1:]:
        fecha, _, resto = trozo.partition('"')
        encontrado = re.search(
            r'currency=[\'"]([A-Z]{3})[\'"]\s+rate=[\'"]([0-9.]+)[\'"]', resto
        )
        if not encontrado or encontrado.group(1) != "USD":
            continue
        try:
            valor = Decimal(encontrado.group(2))
        except Exception:  # noqa: BLE001 - un dato raro se descarta, no rompe
            continue
        if valor > 0:
            serie.append((fecha, valor))
    serie.sort()
    return serie


def serie_ecb_usd(transporte=None) -> dict | None:
    """Serie del EUR/USD del BCE: primero, último, fechas y variación.

    `None` si el BCE no contestó o si no hay al menos dos puntos: sin serie no
    hay variación, y no se asume 1:1 (igual que `a_eur`).
    """
    transporte = transporte or precios.TransporteHTTP()
    try:
        crudo = transporte.obtener(ECB_HISTORICO, TIMEOUT_DATOS_S)
    except Exception:  # noqa: BLE001 - sin serie, se dice
        return None
    serie = _cierres_ecb(crudo)
    if len(serie) < 2:
        return None
    (desde, primero), (hasta, ultimo) = serie[0], serie[-1]
    with localcontext() as ctx:
        ctx.prec = 28
        variacion = (ultimo - primero) / primero * 100
    return {
        "desde": desde,
        "primero": primero,
        "hasta": hasta,
        "ultimo": ultimo,
        "dias": len(serie),
        "variacion": variacion,
    }


# --- Prompt ------------------------------------------------------------------


def _porcentaje(valor: Decimal | None) -> str:
    if valor is None:
        return "sin histórico suficiente"
    with localcontext() as ctx:
        ctx.prec = 28
        return f"{valor.quantize(Decimal('0.01')):+} %"


def _precio(valor: Decimal | None, moneda: str) -> str:
    if valor is None:
        return "sin precio"
    return f"{valor.normalize():f} {moneda}".strip()


def _identidad(dato: dict) -> str:
    """«Apple Inc. (NasdaqGS, EQUITY)» o, si Yahoo no contestó, que falta."""
    partes = [
        dato.get("nombre") or "",
        dato.get("mercado") or "",
        dato.get("tipo") or "",
    ]
    partes = [parte for parte in partes if parte]
    if not partes:
        return "identidad no disponible en esta corrida (no la deduzcas del ticker)"
    if len(partes) == 1:
        return partes[0]
    return f"{partes[0]} ({', '.join(partes[1:])})"


def _serie(serie: dict | None) -> str:
    """La serie del BCE en una línea, con sus dos extremos y su variación."""
    if serie is None:
        return "no disponible en esta corrida"
    return (
        f"1 EUR = {serie['primero'].normalize():f} USD el {serie['desde']}, "
        f"{serie['ultimo'].normalize():f} USD el {serie['hasta']}; "
        f"{_porcentaje(serie['variacion'])} en {serie['dias']} sesiones"
    )


def construir_contexto(publicos: list[dict], serie: dict | None) -> str:
    """El bloque de datos públicos. Es lo único que el modelo ve del usuario."""
    lineas = ["DATOS PÚBLICOS (no hay ninguna posición, cantidad ni importe aquí):"]
    for dato in publicos:
        if dato["cierres"]:
            tramo = f"{dato['cierres']} cierres, {dato['desde']} a {dato['hasta']}"
        else:
            tramo = "sin histórico"
        lineas.append(
            f"- {dato['ticker']} · {_identidad(dato)}: "
            f"precio {_precio(dato['precio'], dato['moneda'])}; "
            f"variación desde el primer cierre disponible {_porcentaje(dato['variacion'])}; "
            f"{tramo}"
        )
    lineas.append(f"- Tipo de cambio EUR/USD (BCE): {_serie(serie)}")
    return "\n".join(lineas)


def construir_pregunta(publicos: list[dict]) -> str:
    tickers = ", ".join(dato["ticker"] for dato in publicos)
    return (
        f"Escribe una nota de mercado breve, de menos de 300 palabras, sobre estos "
        f"instrumentos: {tickers}.\n\n"
        "Reglas:\n"
        f"1. Usa sólo los datos públicos de abajo. Si algo no está, dilo; no "
        f"inventes noticias, resultados ni fundamentales.\n"
        "2. La empresa y el mercado de cada ticker ya están en los datos: no los "
        "deduzcas del ticker ni los nombres por tu cuenta.\n"
        "3. Di qué muestran el precio y su variación en el tramo disponible, y qué "
        "convendría mirar a continuación en los datos.\n"
        "4. Nada de recomendaciones de compra o venta, ni predicciones de precio.\n"
        "5. Español, prosa corrida, sin tablas y sin repetir los datos en bruto.\n"
        "6. LÍMITE: las únicas cifras que puedes usar son las de DATOS PÚBLICOS. "
        "No añadas ninguna cifra, fecha ni hecho que no esté ahí; si falta un "
        "dato, escribe que no está en los datos en vez de rellenarlo."
    )


# --- Coste -------------------------------------------------------------------


def coste_estimado(
    modelo: str, prompt_tokens: int, completion_tokens: int, tasa: Decimal | None
) -> tuple[Decimal | None, str]:
    """Coste en euros, o `None` con el motivo. Nunca se estima a ojo.

    El precio se guarda en dólares porque así está publicado y así está anotado
    en el repo; a euros se pasa con el tipo del BCE de esta misma corrida. Sin
    tipo no se convierte: se devuelve el importe en dólares y se dice.
    """
    precio = PRECIOS_POR_MILLON.get(modelo)
    if precio is None:
        return None, (
            f"no hay precio por millón de tokens verificado para '{modelo}'. "
            f"Se rellena en PRECIOS_POR_MILLON con la fuente del precio; no se estima."
        )
    por_entrada, por_salida, fuente = precio
    with localcontext() as ctx:
        ctx.prec = 28
        dolares = (
            Decimal(prompt_tokens) * por_entrada
            + Decimal(completion_tokens) * por_salida
        ) / Decimal(1_000_000)
        dolares = dolares.quantize(Decimal(MICROEURO))
        if tasa is None or tasa <= 0:
            return None, (
                f"{dolares:f} USD, sin pasar a euros: no hay tipo del BCE en esta "
                f"corrida. {fuente}"
            )
        euros = (dolares / tasa).quantize(Decimal(MICROEURO))
    return euros, f"{dolares:f} USD al tipo del BCE; precio: {fuente}"


# --- Salida ------------------------------------------------------------------


def imprimir_cabecera(publicos: list[dict], serie: dict | None) -> None:
    print("=== Puerta T1b · F5 TradingAgents ===")
    print("Esto es un texto generado, no una recomendación.")
    print()
    print("Datos públicos leídos de la base (sólo tickers, precios e histórico):")
    for dato in publicos:
        print(
            f"  {dato['ticker']:<10} {_precio(dato['precio'], dato['moneda']):>18}   "
            f"{_porcentaje(dato['variacion']):>9}   {dato['cierres']} cierres"
        )
    print()
    print("Identidad pública (Yahoo, `meta` del mismo endpoint del precio):")
    for dato in publicos:
        print(f"  {dato['ticker']:<10} {_identidad(dato)}")
    print()
    print(f"EUR/USD, serie del BCE: {_serie(serie)}")
    print()


def imprimir_medicion(
    resultado, segundos: float, coste: Decimal | None, motivo_coste: str
) -> None:
    print()
    print("--- MEDICIÓN ---")
    print(f"prompt_tokens:     {resultado.uso.prompt_tokens}")
    print(f"completion_tokens: {resultado.uso.completion_tokens}")
    print(f"total_tokens:      {resultado.uso.prompt_tokens + resultado.uso.completion_tokens}")
    print(f"latencia:          {segundos:.2f} s")
    print(f"proveedor:         {resultado.proveedor or '(ninguno)'}")
    print(f"modelo:            {resultado.modelo or '(ninguno)'}")
    print(f"clasificacion:     {resultado.clasificacion}")
    if coste is None:
        print(f"coste:             desconocido ({motivo_coste})")
    else:
        print(f"coste:             {coste:f} EUR ({motivo_coste})")
    if resultado.hash_payload:
        print(f"hash del payload:  {resultado.hash_payload}")


def imprimir_rechazo(resultado) -> None:
    print()
    print("--- RECHAZO DEL ROUTER ---")
    print(f"motivo: {resultado.error}")
    for intento in resultado.intentos:
        print(f"  probado {intento.proveedor}: {intento.motivo}")
    print()
    print("Un rechazo es un resultado: no se envía nada y no se inventa un informe.")


# --- main --------------------------------------------------------------------


def leer_tickers_de_argumento(valor: str | None) -> list[str] | None:
    if not valor:
        return None
    tickers = [parte.strip() for parte in valor.split(",") if parte.strip()]
    return tickers or None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Puerta T1 de F5: una corrida real contra Mistral por el router, con "
            "datos públicos de tres tickers, midiendo tokens y latencia."
        )
    )
    parser.add_argument(
        "--tickers",
        default=None,
        help="Tickers separados por coma. Por defecto, los tres primeros de la base.",
    )
    parser.add_argument(
        "--modelo",
        default=MODELO,
        help=(
            "Clave lógica o nombre exacto del modelo de Mistral. Por defecto "
            "'grande'. 'zai-glm-5-3-flash' es el único con precio verificado."
        ),
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=MAX_TOKENS,
        help=(
            "Presupuesto de salida. Un modelo de razonamiento con poco presupuesto "
            "devuelve content vacío sin error (M1c §4.1): con esos modelos, no "
            "bajar de 2500."
        ),
    )
    args = parser.parse_args(argv)

    cfg = config.cargar()
    ruta_db = cfg.datos / "victoria.db"
    if not ruta_db.is_file():
        print(f"No existe la base: {ruta_db}", file=sys.stderr)
        return 1

    # La base se abre, se lee y se cierra antes de llamar a nadie: nada del
    # usuario queda abierto mientras el pedido sale a la red.
    conn = abrir_lectura(ruta_db)
    try:
        pedidos = leer_tickers_de_argumento(args.tickers)
        tickers = pedidos or tickers_publicos(conn, TICKERS_A_LEER)
        if not tickers:
            print(
                "No hay tickers mapeados en la base: no hay nada público que analizar.",
                file=sys.stderr,
            )
            return 1
        publicos = [datos_publicos(conn, ticker) for ticker in tickers]
    finally:
        conn.close()

    # Ya con la base cerrada: la identidad y la serie son públicas y salen a la
    # red, así que no se piden con la base del usuario abierta.
    transporte = precios.TransporteHTTP()
    for dato in publicos:
        dato.update(identidad_yahoo(dato["ticker"], transporte))

    serie = serie_ecb_usd(transporte)
    tasa = serie["ultimo"] if serie else None
    imprimir_cabecera(publicos, serie)

    contexto = construir_contexto(publicos, serie)
    peticion = Peticion(
        pregunta=construir_pregunta(publicos),
        clasificacion=CLASIFICACION,
        contexto=contexto,
        modelo=args.modelo,
        proveedor=PROVEEDOR,
        max_tokens=args.max_tokens,
        timeout=TIMEOUT_S,
    )

    # Sin `conn`: esta puerta no escribe en la base del usuario. El registro
    # del router (`router_tool_call_log`) es para el producto, no para una
    # corrida de medición. La medición se imprime acá.
    router = Router.desde_config(cfg)

    arranque = time.monotonic()
    resultado = router.enviar(peticion)
    segundos = time.monotonic() - arranque

    if not resultado.ok:
        imprimir_rechazo(resultado)
        # Un rechazo no midió nada: no hay tokens ni latencia que mostrar.
        print()
        print(f"latencia hasta el rechazo: {segundos:.2f} s")
        return 1

    print("--- PROMPT ENVIADO (verificación de S1: no hay ningún dato privado) ---")
    print(resultado.texto_enviado)
    print()
    print("--- INFORME ---")
    print(resultado.respuesta or "(el modelo devolvió una respuesta vacía)")
    if not resultado.respuesta and resultado.razonamiento:
        # Fallo silencioso conocido (M1c §4.1): el presupuesto se gastó pensando
        # y `content` volvió vacío sin ningún error. Se dice, no se disimula.
        print()
        print(
            f"aviso: la respuesta vino vacía y el razonamiento no. Los "
            f"{resultado.uso.completion_tokens} tokens de salida se fueron en pensar: "
            f"subí --max-tokens (M1c §4.1)."
        )

    coste, motivo_coste = coste_estimado(
        resultado.modelo,
        resultado.uso.prompt_tokens,
        resultado.uso.completion_tokens,
        tasa,
    )
    imprimir_medicion(resultado, segundos, coste, motivo_coste)
    return 0


if __name__ == "__main__":
    sys.exit(main())
