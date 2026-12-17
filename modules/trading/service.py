"""El informe de análisis: cuatro analistas, un debate, dos auditorías y el coste.

Orquesta lo que ya existe —no reescribe ninguno de los seis módulos de
`modules/trading/`— y guarda el resultado en dos tablas propias.

**El orden es el del análisis, no el de la comodidad**: técnico sobre los cierres
que ya tenemos, fundamentales de la SEC, titulares de Yahoo y sentimiento de
StockTwits; después el debate sobre los cuatro textos, y al final las dos
auditorías sobre lo que el debate escribió.

**Una etapa que falla es un dato, no una excepción.** Un 403 de StockTwits, una
SEC que no conoce el ticker o un histórico que no está guardado no interrumpen
nada: la sección dice qué pasó, el debate corre con lo que hay y el informe se
guarda igual. Lo que **no** se hace es pedir el debate cuando los cuatro
analistas fallaron: un rating calculado sobre cuatro mensajes de error es una
invención, y es justo la que L7 midió.

**El rating dice en qué se apoya.** Un informe de un solo ticker corre las cuatro
etapas y alguna puede faltar sin que nada esté roto: la SEC sólo registra
sociedades que presentan cuentas, así que `BTC-USD` se apoya en tres de las
cuatro. El aviso va junto al rating —`apoyo`, con las etapas que faltan y su
motivo— porque un rating que parece sólido y se apoya en tres etapas es peor que
un hueco declarado. Un informe con las cuatro etapas **no gana ningún aviso**.

**El informe dice quién lo escribió.** `proveedor` y `modelo` salen del
`Resultado` del router, no de una constante: si mañana el router degrada a otro
proveedor, el informe lo dice.

**El coste es el medido** (S3). Los tokens son la suma del `Resultado.uso` real
de cada pedido del debate, y `llamadas` cuenta las peticiones de red que
**salieron** —las envuelve un contador alrededor del transporte, así que un 403
suma uno y una etapa que no llegó a pedir nada suma cero— más los pedidos hechos
al router, incluidos los rechazados.

**El ticker tiene que estar mapeado.** El análisis técnico necesita
`markets_instrumento` para saber de qué instrumento son los cierres; sin esa
fila se dice y se corre el resto. Los otros tres analistas trabajan con el ticker
tal cual, que es dato público (S1).

**Se lee `markets_precio_historial` sin importar `modules.markets`.** El ADR 003
prohíbe los imports cruzados entre módulos, así que la consulta se repite acá con
la misma forma que devuelve `historial_precios`. Se lee con dos consultas: la
primera pide máximo y mínimo, y si la base es anterior a que se guardaran, la
segunda los deja en `None`. No se escribe en la tabla de otro módulo: el ATR se
queda sin calcular y el informe lo dice, en vez de tocar un esquema ajeno.

**El consejo sobre la cartera es la única pieza que no es de sólo datos
públicos**, y por eso no se corre salvo que se pida (`incluir_cartera=True`).
Lleva la posición del usuario —cantidad, coste medio, valor y peso— y por eso se
clasifica `private` en el punto de origen y **no se disfraza**: si el modelo local
no está, el router lo rechaza y el informe lo dice. Escalarlo a Mistral es un
acto explícito del usuario (`escalar=True`), por pedido, con
`Escalado(modo="payload_completo", confirmar=True)`; nunca un interruptor global
y nunca un fallback automático (L13).

**La cartera se lee en un solo sitio**: `posicion()`, con un import perezoso de
`modules.markets.service` para reutilizar `cartera()`, `precios()` y
`composicion()`. Es la relajación del ADR 003 que L14 dejó escrita: una función,
una dirección, y cero duplicación de las reglas del dinero.

**El consejo de la cartera entera es otro producto** (T6, S1 y S5), y por eso es
`consejo_posiciones()` y no una opción de `analizar()`: un veredicto por posición
(`comprar` / `mantener` / `vender`) y arriba un resumen que se calcula en Python.
Compone lo que ya existe —`posiciones()`, `evidencia_para()`, las etapas de
`analizar()`, `debate_lote()` y `auditar_lote()`— en vez de tener su propia copia
de cada pieza: si tuviera una, el consejo de la cartera empezaría a decir otra
cosa que el informe de un instrumento.

**Los veredictos por posición se guardan** (T7, S1), para que la pantalla los
muestre sin volver a correr el análisis. Una corrida del consejo es una corrida,
igual que un análisis es un informe: la segunda no pisa a la primera y leer
devuelve **la última entera**, con sus veredictos y su resumen, nunca un veredicto
viejo al lado de un resumen nuevo. Guardar es un acto aparte —`guardar_consejo()`,
no un efecto de `consejo_posiciones()`— porque correr el consejo y decidir que se
queda son dos decisiones distintas.

**Nunca lanza.** Ni una etapa, ni el debate, ni el consejo, ni el guardado:
cualquier fallo inesperado se convierte en un error en español dentro del
resultado.

Sin FastAPI y sin Jinja: este archivo se prueba solo, y por eso se prueba.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Mapping
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from typing import Any

from core.router import Escalado, Peticion

from . import citas, debate, fundamentales, indicadores, noticias, respaldo, sentimiento
from . import verificacion

__all__ = [
    "COLUMNAS",
    "COLUMNAS_CONSEJO",
    "ErrorTrading",
    "SECCIONES",
    "TABLAS",
    "analizar",
    "auditar_lote",
    "borrar_tesis",
    "consejo_cartera",
    "consejo_guardado",
    "consejo_posiciones",
    "detectar_eventos_criticos",
    "guardar",
    "guardar_consejo",
    "guardar_tesis",
    "informe",
    "informes",
    "leer_tesis",
    "listar_tesis",
    "posicion",
    "resumen_calibracion_tickers",
    "scorecard_consejo",
    "separar_referencias",
    "sin_fuera_de_analisis",
]

# Las secciones de un informe, en el orden en que se leen. Es una lista cerrada:
# `guardar` rechaza una sección que no esté acá, para que la pantalla nunca tenga
# que adivinar qué puede aparecer.
#
# `consejo` va después del debate y antes de las auditorías porque es lo último
# que se produce: el consejo sobre la cartera se apoya en los cuatro informes y
# en la posición. Y es la única que puede llevar datos `private` (L13).
SECCIONES = (
    "tecnico",
    "fundamentales",
    "noticias",
    "sentimiento",
    "toro",
    "oso",
    "riesgo",
    "decision",
    "consejo",
    "auditoria_cifras",
    "auditoria_citas",
)

# Las cuatro que produce un analista, en el orden en que se corren.
ANALISTAS = SECCIONES[:4]

# Las cuatro que produce el debate.
DEBATE = ("toro", "oso", "riesgo", "decision")

# Las columnas del informe, en el orden en que se guardan y se leen.
COLUMNAS = (
    "id",
    "ticker",
    "fecha",
    "creado",
    "rating",
    "proveedor",
    "modelo",
    "tokens_entrada",
    "tokens_salida",
    "llamadas",
    "error",
    # Las dos que dicen qué pasó con la cartera: si el consejo se pidió y si el
    # pedido salió del equipo. Sin ellas el informe no puede contarlo.
    "cartera_incluida",
    "escalado",
    # En qué etapas se apoya el rating, con las que faltan y su motivo. Va
    # guardada y no derivada del `error` al leer: el motivo de una etapa es un
    # dato del informe, no algo que haya que volver a adivinar partiendo texto.
    "apoyo",
)

TABLAS = [
    """
    CREATE TABLE IF NOT EXISTS trading_informe (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        ticker         TEXT NOT NULL,
        fecha          TEXT NOT NULL,      -- el día del análisis (hasta, o hoy)
        creado         TEXT NOT NULL,      -- cuándo se generó, con hora y zona
        rating         TEXT NOT NULL DEFAULT '',  -- uno de los cinco, o vacío
        proveedor      TEXT NOT NULL DEFAULT '',
        modelo         TEXT NOT NULL DEFAULT '',
        tokens_entrada INTEGER NOT NULL DEFAULT 0,
        tokens_salida  INTEGER NOT NULL DEFAULT 0,
        llamadas       INTEGER NOT NULL DEFAULT 0,
        error          TEXT NOT NULL DEFAULT '',
        -- 0/1: si el consejo sobre la cartera se pidió y si el pedido se escaló
        cartera_incluida INTEGER NOT NULL DEFAULT 0,
        escalado         INTEGER NOT NULL DEFAULT 0,
        -- en qué etapas se apoya el rating; vacío cuando no falta ninguna
        apoyo          TEXT NOT NULL DEFAULT ''
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS trading_seccion (
        informe_id INTEGER NOT NULL,
        seccion    TEXT NOT NULL,
        texto      TEXT NOT NULL,
        PRIMARY KEY (informe_id, seccion)
    );
    """,
    # --- T7: una corrida del consejo y lo que trae ---------------------------
    #
    # Cuatro tablas y no una: la corrida es una —con su resumen, que es la
    # aritmética de esa corrida— y los veredictos, las palabras y las monedas son
    # listas. Es la misma forma que `trading_informe` con sus secciones: una fila
    # por lista, no un JSON que haya que parsear para leer una palabra.
    #
    # El dinero va en columnas TEXT, como en todo el repositorio: un `Decimal`
    # guardado como `REAL` habría pasado por coma flotante, y el peso de una
    # cartera no se guarda en binario.
    """
    CREATE TABLE IF NOT EXISTS trading_consejo (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        creado         TEXT NOT NULL,      -- cuándo se guardó, con hora y zona
        proveedor      TEXT NOT NULL DEFAULT '',
        modelo         TEXT NOT NULL DEFAULT '',
        tokens_entrada INTEGER NOT NULL DEFAULT 0,
        tokens_salida  INTEGER NOT NULL DEFAULT 0,
        llamadas       INTEGER NOT NULL DEFAULT 0,
        llamadas_red   INTEGER NOT NULL DEFAULT 0,
        -- El resumen de esa corrida, aplanado: se guarda, no se recalcula.
        total          INTEGER NOT NULL DEFAULT 0,
        analizables    INTEGER NOT NULL DEFAULT 0,
        sin_analizar   INTEGER NOT NULL DEFAULT 0,
        con_veredicto  INTEGER NOT NULL DEFAULT 0,
        sin_veredicto  INTEGER NOT NULL DEFAULT 0,
        respaldados    INTEGER NOT NULL DEFAULT 0,
        sin_respaldo   INTEGER NOT NULL DEFAULT 0,
        sin_auditar    INTEGER NOT NULL DEFAULT 0,
        concentracion_instrumento TEXT NOT NULL DEFAULT '',
        concentracion_ticker      TEXT NOT NULL DEFAULT '',
        concentracion_peso        TEXT,    -- Decimal como texto; nulo sin pesos
        error          TEXT NOT NULL DEFAULT ''
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS trading_consejo_veredicto (
        consejo_id     INTEGER NOT NULL,
        posicion       INTEGER NOT NULL,   -- el orden de la cartera en esa corrida
        instrumento    TEXT NOT NULL,
        ticker         TEXT NOT NULL DEFAULT '',  -- vacío en un fondo (L9)
        clase          TEXT NOT NULL DEFAULT '',  -- lo que la posición es
        clase_analisis TEXT NOT NULL DEFAULT '',  -- o `sin_serie` si no se pudo
        veredicto      TEXT NOT NULL DEFAULT '',  -- comprar | mantener | vender
        motivo         TEXT NOT NULL DEFAULT '',
        auditado       INTEGER NOT NULL DEFAULT 0,
        respaldado     INTEGER NOT NULL DEFAULT 0,
        error          TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (consejo_id, posicion)
    );
    """,
    # Una fila por palabra y no tres columnas: las palabras son las de
    # `debate.VEREDICTOS`, y una columna por palabra obligaría a migrar el
    # esquema el día que la escala cambie, además de perder en silencio una
    # palabra que no estuviera prevista.
    """
    CREATE TABLE IF NOT EXISTS trading_consejo_palabra (
        consejo_id INTEGER NOT NULL,
        palabra    TEXT NOT NULL,
        cuantas    INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (consejo_id, palabra)
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS trading_consejo_moneda (
        consejo_id INTEGER NOT NULL,
        moneda     TEXT NOT NULL,
        posiciones INTEGER NOT NULL DEFAULT 0,
        valor      TEXT,   -- Decimal como texto; nulo si alguna no se pudo valuar
        peso       TEXT,   -- Decimal como texto; nulo si no hay tipo de cambio
        PRIMARY KEY (consejo_id, moneda)
    );
    """,
    "CREATE INDEX IF NOT EXISTS trading_informe_ticker ON trading_informe (ticker, fecha);",
    "CREATE INDEX IF NOT EXISTS trading_consejo_creado ON trading_consejo (creado DESC, id DESC);",
    """
    CREATE TABLE IF NOT EXISTS trading_tesis (
        ticker          TEXT PRIMARY KEY,
        tesis           TEXT NOT NULL,
        catalizadores   TEXT NOT NULL DEFAULT '',
        invalidacion    TEXT NOT NULL DEFAULT '',
        precio_objetivo TEXT NOT NULL DEFAULT '',
        actualizado     TEXT NOT NULL
    );
    """,
]


class ErrorTrading(ValueError):
    """Un informe que no existe o una sección que no está declarada."""


# --- El contador de peticiones -----------------------------------------------


class _Contador:
    """Cuenta las peticiones que salen de verdad, envolviendo el transporte.

    No estima: incrementa cuando el transporte se llama, así que un 403 cuenta
    —la petición se hizo— y una etapa que no llegó a pedir nada cuenta cero. Las
    tres fuentes de red aceptan `transporte=`, así que esto no necesita tocar su
    código ni su ABI.
    """

    def __init__(self, transporte) -> None:
        self._transporte = transporte
        self.llamadas = 0

    def obtener(self, url: str, timeout: float) -> str:
        self.llamadas += 1
        return self._transporte.obtener(url, timeout)


# --- La forma de la salida ---------------------------------------------------


def _forma(informe_id: int | None, ticker: str, fecha: str, creado: str, *,
           rating: str = "", proveedor: str = "", modelo: str = "",
           tokens_entrada: int = 0, tokens_salida: int = 0, llamadas: int = 0,
           error: str = "", cartera_incluida: bool = False,
           escalado: bool = False, apoyo: str = "",
           secciones: dict | None = None,
           contradiccion: dict | None = None) -> dict:
    """El informe completo, siempre con las mismas claves.

    Es el único sitio que construye la salida, para que `analizar()` y
    `informe()` devuelvan lo mismo y la pantalla no tenga que distinguir de
    dónde vino el dict.
    """
    return {
        "id": informe_id,
        "ticker": ticker,
        "fecha": fecha,
        "creado": creado,
        "rating": rating,
        "proveedor": proveedor,
        "modelo": modelo,
        "tokens_entrada": tokens_entrada,
        "tokens_salida": tokens_salida,
        "llamadas": llamadas,
        "error": error,
        "cartera_incluida": bool(cartera_incluida),
        "escalado": bool(escalado),
        "apoyo": apoyo,
        "secciones": dict(secciones or {}),
        "contradiccion": contradiccion,
    }


# Las columnas que se agregaron después de la primera versión del módulo, con su
# tipo y su valor por defecto. Las dos primeras dicen qué pasó con la cartera y
# la tercera en qué etapas se apoya el rating.
COLUMNAS_NUEVAS = (
    ("cartera_incluida", "INTEGER NOT NULL DEFAULT 0"),
    ("escalado", "INTEGER NOT NULL DEFAULT 0"),
    ("apoyo", "TEXT NOT NULL DEFAULT ''"),
)


def _asegurar_columnas_nuevas(conn: sqlite3.Connection) -> None:
    """Añade a una base anterior las columnas que se agregaron después.

    `CREATE TABLE IF NOT EXISTS` no toca una tabla que ya existe, así que una
    base anterior se quedaría sin las columnas y el guardado fallaría. Se añaden
    con su valor por defecto y **no se rellenan**: los informes que ya estaban
    son de antes, y un 0 o un vacío dice la verdad —no se pidió, no se sabe— en
    vez de inventar un valor. Es el mismo camino que usó Cartera para el máximo y
    el mínimo (L12).
    """
    columnas = {
        fila[1]  # (cid, name, type, notnull, dflt_value, pk)
        for fila in conn.execute("PRAGMA table_info(trading_informe)")
    }
    if not columnas:
        return  # la tabla todavía no existe: la crea el DDL, ya con las columnas
    for columna, tipo in COLUMNAS_NUEVAS:
        if columna not in columnas:
            conn.execute(
                f"ALTER TABLE trading_informe ADD COLUMN {columna} {tipo}"
            )


def _fecha_de_analisis(hasta: object) -> tuple[str, str]:
    """La fecha del análisis y, si `hasta` no sirve, el motivo.

    Un `hasta` ilegible no se ignora en silencio: se dice, y se analiza con la
    fecha de hoy y lo último presentado, que es lo único honesto que se puede
    hacer sin inventar una fecha.
    """
    if hasta is None:
        return date.today().isoformat(), ""
    if not isinstance(hasta, str):
        return (
            date.today().isoformat(),
            f"'hasta' tiene que ser una fecha ISO, no {type(hasta).__name__}: "
            "se usó la fecha de hoy",
        )
    try:
        return date.fromisoformat(hasta.strip()).isoformat(), ""
    except ValueError:
        return (
            date.today().isoformat(),
            f"'hasta' no es una fecha ISO (YYYY-MM-DD): {hasta!r}: "
            "se usó la fecha de hoy",
        )


def _etapa(nombre: str, fn, *args) -> tuple[str, str, int]:
    """Corre una etapa y devuelve `(texto, error, llamadas)`.

    Un fallo inesperado se convierte en texto: el contrato es que ninguna etapa
    pueda tumbar el informe.
    """
    try:
        return fn(*args)
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        motivo = f"la etapa falló con {type(exc).__name__}: {exc}"
        return f"{nombre}: {motivo}", motivo, 0


# --- El analista técnico -----------------------------------------------------


def _cierres(conn: sqlite3.Connection, instrumento: str) -> tuple[list[dict], str]:
    """Los cierres guardados del instrumento, con su máximo y mínimo si están.

    Dos consultas y no una: una base creada antes de que se guardaran el máximo y
    el mínimo no tiene esas columnas, y pedirlas fallaría. En ese caso se leen
    sólo los cierres y el ATR se queda sin calcular, que es la verdad.
    """
    try:
        filas = conn.execute(
            "SELECT fecha, precio, maximo, minimo FROM markets_precio_historial "
            "WHERE instrumento = ? ORDER BY fecha",
            (instrumento,),
        ).fetchall()
    except sqlite3.OperationalError:
        try:
            filas = conn.execute(
                "SELECT fecha, precio FROM markets_precio_historial "
                "WHERE instrumento = ? ORDER BY fecha",
                (instrumento,),
            ).fetchall()
        except sqlite3.OperationalError:
            return [], "no hay histórico de precios guardado para este instrumento"
        return [
            {"fecha": f[0], "precio": Decimal(f[1]), "maximo": None, "minimo": None}
            for f in filas
        ], ""

    return [
        {
            "fecha": f[0],
            "precio": Decimal(f[1]),
            "maximo": Decimal(f[2]) if f[2] is not None else None,
            "minimo": Decimal(f[3]) if f[3] is not None else None,
        }
        for f in filas
    ], ""


def _instrumento(conn: sqlite3.Connection, ticker: str) -> tuple[str, str]:
    """El nombre con el que el usuario mapeó el ticker, o el motivo de que no esté.

    Se busca por el ticker sin distinguir mayúsculas: el usuario escribe `aapl` y
    en `markets_instrumento` está `AAPL`. Si hay más de uno —el mismo ticker con
    dos etiquetas— se toma el primero por orden alfabético, que es determinista.
    """
    try:
        filas = conn.execute(
            "SELECT instrumento FROM markets_instrumento "
            "WHERE UPPER(ticker) = ? ORDER BY instrumento LIMIT 1",
            (ticker,),
        ).fetchall()
    except sqlite3.OperationalError:
        return "", (
            "no está mapeado: la tabla markets_instrumento no existe "
            "(¿está el módulo Cartera registrado?)"
        )
    if not filas:
        return "", (
            "no está mapeado en markets_instrumento, así que no hay cierres que "
            "analizar. Mapealo en Cartera y volvé a correr el análisis"
        )
    return str(filas[0][0]), ""


def _precio(valor: Decimal) -> Decimal:
    """El precio con el mismo exponente que los indicadores, y modo explícito.

    Los indicadores salen de `indicadores()` ya redondeados a cuatro decimales;
    el último cierre viene de la base con el exponente que se guardó. Mostrarlos
    juntos sin el mismo exponente hace que la comparación parezca otra cifra.
    """
    return valor.quantize(Decimal(indicadores.PRECIO), rounding=ROUND_HALF_EVEN)


def _ventana(nombre: str, valor: Decimal | None, n: int, total: int) -> str:
    """Una línea de indicador. `None` es «no alcanza», nunca cero."""
    if valor is None:
        return f"{nombre}: no alcanza (hay {total} cierres y hacen falta {n})"
    return f"{nombre}: {valor}"


def _texto_tecnico(ticker: str, instrumento: str, cierres: list[dict]) -> str:
    """El informe del analista técnico, corto y en español.

    Cada indicador que no se puede calcular lo dice con su motivo: la SMA de 200
    sobre 60 cierres es «no alcanza», y sin máximo ni mínimo el ATR no se
    aproxima desde los cierres.
    """
    precios = [c["precio"] for c in cierres]
    maximos = [c["maximo"] for c in cierres]
    minimos = [c["minimo"] for c in cierres]
    total = len(precios)

    lineas = [
        f"{ticker} ({instrumento}): {total} cierres, del {cierres[0]['fecha']} "
        f"al {cierres[-1]['fecha']}. Último cierre: {_precio(precios[-1])}."
    ]

    try:
        inds = indicadores.indicadores(precios, maximos, minimos)
    except Exception as exc:  # noqa: BLE001 - un indicador roto no tumba el informe
        lineas.append(
            f"No se pudieron calcular los indicadores: {type(exc).__name__}: {exc}"
        )
        return "\n".join(lineas)

    lineas.append(
        " · ".join((
            _ventana("SMA 20", inds["sma_20"], 20, total),
            _ventana("SMA 50", inds["sma_50"], 50, total),
            _ventana("SMA 200", inds["sma_200"], 200, total),
        ))
        + "."
    )
    lineas.append(
        " · ".join((
            _ventana("EMA 20", inds["ema_20"], 20, total),
            _ventana("RSI 14", inds["rsi_14"], 15, total),
        ))
        + "."
    )

    macd = inds["macd"]
    if macd is None:
        lineas.append(
            f"MACD 12/26/9: no alcanza (hay {total} cierres y hacen falta 34)."
        )
    else:
        lineas.append(
            f"MACD 12/26/9: línea {macd['macd']}, señal {macd['senal']}, "
            f"histograma {macd['histograma']}."
        )

    bollinger = inds["bollinger"]
    if bollinger is None:
        lineas.append(
            f"Bollinger 20 a 2 desviaciones: no alcanza (hay {total} cierres y "
            "hacen falta 20)."
        )
    else:
        lineas.append(
            f"Bollinger 20 a 2 desviaciones: {bollinger['inferior']} / "
            f"{bollinger['superior']} (desviación {bollinger['desviacion']})."
        )

    if inds["atr"] is not None:
        lineas.append(f"ATR 14: {inds['atr']}.")
    elif any(v is None for v in maximos + minimos):
        lineas.append(
            "ATR 14: no se puede calcular: el histórico no guarda máximo y mínimo."
        )
    else:
        lineas.append(
            f"ATR 14: no alcanza (hay {total} cierres y hacen falta 15)."
        )

    return "\n".join(lineas)


# --- Qué evidencia pide cada clase ------------------------------------------


# Las etapas que corre el análisis para cada clase. Un fondo no pide cuentas de
# la SEC ni mensajes de redes: no las tiene, y pedirlas gasta una petición para
# traer un error que ya se sabía. Un índice publica noticias pero no presenta
# cuentas; una materia prima y una cripto, lo mismo.
EVIDENCIA_POR_CLASE = {
    "accion": ("tecnico", "fundamentales", "noticias", "sentimiento"),
    "indice": ("tecnico", "noticias"),
    "fondo": ("tecnico",),
    "materia": ("tecnico", "noticias"),
    "cripto": ("tecnico", "noticias"),
}

# Por qué una etapa no se pidió, para que la sección vacía diga algo. Una sección
# en blanco no distingue «no aplica» de «falló», y son dos cosas distintas.
RAZON_NO_PEDIDO = {
    "tecnico": "no tiene serie de precios que leer",
    "fundamentales": "no presenta cuentas ante la SEC",
    "noticias": "no publica noticias que leer",
    "sentimiento": "no tiene mensajes de redes que leer",
}


def evidencia_para(clase: str | None) -> tuple[str, ...]:
    """Qué etapas corre el análisis para una clase. Función pura.

    `None` devuelve las cuatro: es el camino de siempre —`analizar()` sin clase—
    y no se toca. Una clase que no está en el mapa **también** devuelve las
    cuatro: recortar evidencia por un nombre que no se reconoce sería decidir sin
    saber, y el informe ya sabe mostrar el error de cada fuente que no tenga
    nada.
    """
    if clase is None:
        return tuple(ANALISTAS)
    return EVIDENCIA_POR_CLASE.get(clase, tuple(ANALISTAS))


def _texto_no_pedido(clave: str, clase: str) -> str:
    """La sección de una etapa que no se pidió, con el motivo a la vista."""
    razon = RAZON_NO_PEDIDO.get(clave, "esa evidencia no aplica")
    return f"No se pidió: un instrumento de clase «{clase}» {razon}."


# Las etapas como se leen dentro de una frase. El `error` del informe usa la
# clave cruda —`fundamentales: …`— porque la pantalla la compara con el nombre de
# la sección; el aviso del rating se lee como español, con su tilde.
ETAPAS_EN_PROSA = {
    "tecnico": "técnico",
    "fundamentales": "fundamentales",
    "noticias": "noticias",
    "sentimiento": "sentimiento",
}


def _enumerar(items: list[str]) -> str:
    """`a`, `a y b`, `a, b y c`. Una lista sin conjunción se lee como una cosa."""
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " y " + items[-1]


def _faltan(fallidas: list[tuple[str, str]]) -> str:
    """La frase de las etapas que faltan, con su motivo entre paréntesis.

    Singular y plural explícitos porque «Falta los fundamentales» se lee mal: el
    número lo decide la lista, no el nombre de la etapa.
    """
    piezas = [
        f"{ETAPAS_EN_PROSA.get(clave, clave)} ({motivo})"
        for clave, motivo in fallidas
    ]
    if len(piezas) == 1:
        return f"Falta la etapa de {piezas[0]}."
    return f"Faltan las etapas de {_enumerar(piezas)}."


def _apoyo(esperadas: tuple[str, ...], errores_etapa: dict[str, str]) -> str:
    """En qué etapas se apoya el rating, y cuáles faltan con su motivo.

    Vacío cuando no falta ninguna: un informe con las cuatro etapas no gana
    ningún aviso, y eso es lo que protege a una acción que sí las tiene. Cuando
    falta alguna se dice **cuáles** y **por qué** —no un «algo falló»— porque un
    rating que parece sólido y se apoya en tres etapas es peor que un hueco
    declarado.

    Las etapas que no se pidieron para la clase no cuentan como faltantes: no
    pedir los fundamentales de un fondo es una decisión, no un hueco.
    """
    if not errores_etapa:
        return ""
    corridas = [
        ETAPAS_EN_PROSA.get(clave, clave)
        for clave in esperadas
        if clave not in errores_etapa
    ]
    fallidas = [
        (clave, str(errores_etapa[clave]).strip().rstrip("."))
        for clave in esperadas
        if clave in errores_etapa
    ]
    if not corridas:
        return f"El rating no se apoya en ninguna etapa. {_faltan(fallidas)}"
    return (
        f"El rating se apoya en {len(corridas)} de las {len(esperadas)} etapas: "
        f"{_enumerar(corridas)}. {_faltan(fallidas)}"
    )


def _etapa_tecnico(conn: sqlite3.Connection, ticker: str,
                   instrumento: str = "") -> tuple[str, str, int]:
    """El análisis técnico sobre los cierres guardados. No sale a la red.

    `instrumento` es el nombre con el que la serie está guardada, y se pasa sólo
    cuando ya se sabe: una posición de la cartera lo trae. Un fondo tiene su NAV
    bajo el ISIN y **no** está mapeado a ningún ticker (L9), así que buscarlo por
    ticker lo dejaría sin serie y diría «no está mapeado» sobre una serie que sí
    existe. Vacío es el camino de `analizar()`, que sólo tiene el ticker.
    """
    if instrumento:
        nombre = instrumento
    else:
        nombre, motivo = _instrumento(conn, ticker)
        if motivo:
            return f"{ticker}: {motivo}.", motivo, 0

    cierres, error = _cierres(conn, nombre)
    if error:
        return f"{ticker} ({nombre}): {error}.", error, 0
    if not cierres:
        motivo = "no hay cierres guardados para este instrumento"
        return f"{ticker} ({nombre}): {motivo}.", motivo, 0

    return _texto_tecnico(ticker, nombre, cierres), "", 0


# --- Los otros tres analistas ------------------------------------------------


# Los nombres de las seis cifras, como se leen en un informe. Las claves son las
# de `fundamentales.CONCEPTOS`; una clave que no esté acá se escribe tal cual, con
# la primera letra en mayúscula, en vez de desaparecer.
ETIQUETAS = {
    "activos": "Activos",
    "pasivos": "Pasivos",
    "patrimonio": "Patrimonio",
    "ingresos": "Ingresos",
    "beneficio_neto": "Beneficio neto",
    "efectivo": "Efectivo",
}


def _texto_fundamentales(ticker: str, resumen: dict) -> str:
    """Las cuentas de la SEC, con su periodo y su fecha de presentación."""
    if resumen.get("error"):
        return f"Fundamentales: {resumen['error']}"

    nombre = str(resumen.get("nombre") or "").strip()
    cik = str(resumen.get("cik") or "").strip()
    cabecera = f"{ticker} — {nombre or 'sin razón social'}"
    if cik:
        cabecera += f" (CIK {cik})"
    lineas = [f"{cabecera}. Cuentas de la SEC, en USD."]

    for clave, cifra in (resumen.get("cifras") or {}).items():
        etiqueta = ETIQUETAS.get(clave, clave.capitalize())
        if not cifra:
            lineas.append(f"{etiqueta}: sin dato presentado.")
            continue
        lineas.append(
            f"{etiqueta}: {cifra['valor']} "
            f"(periodo {cifra['periodo']}, presentado {cifra['presentado']})."
        )
    return "\n".join(lineas)


# Un par de cripto es lo único que lleva guion y divisa: la misma regla de par
# que usan `noticias` y `sentimiento` para traducir el símbolo. No hay un mapa por
# moneda porque no hace falta: la forma del ticker ya dice lo que es, y una moneda
# nueva funciona sin tocar esto.
_PAR_CRIPTO = re.compile(r"^([A-Z0-9]{2,10})-(?:USD|EUR|USDT|USDC)$")


def _es_par_de_cripto(ticker: str) -> bool:
    """Si el ticker es un par de monedas (`BTC-USD`, `ETH-EUR`). Función pura."""
    return bool(_PAR_CRIPTO.match((ticker or "").strip().upper()))


def _razon_cripto(ticker: str) -> str:
    """Por qué la SEC no tiene las cuentas de un par de cripto.

    No es un ticker desconocido ni una red caída: es que una criptomoneda no
    presenta cuentas ante la SEC. El motivo lo dice así, porque un «no figura en
    la lista de la SEC» describiría mal el caso y sonaría a fallo reparable.
    """
    return (
        f"{ticker} es un par de monedas, no una sociedad: la SEC no registra "
        "cuentas de una criptomoneda, así que no hay cifras que leer"
    )


def _etapa_fundamentales(ticker: str, hasta: str | None) -> tuple[str, str, int]:
    """Las cuentas de la SEC. Dos peticiones, contadas de verdad.

    Un par de cripto no se pide: la SEC registra sociedades que presentan
    cuentas, y una criptomoneda no las presenta. Pedirlo gastaría una petición
    para traer un «no figura en la lista» que describe mal el caso. La etapa
    queda declarada como faltante, con su motivo, y el coste no suma una
    petición que no salió.
    """
    if _es_par_de_cripto(ticker):
        motivo = _razon_cripto(ticker.strip().upper())
        return _texto_fundamentales(ticker, {"error": motivo}), motivo, 0
    red = _Contador(fundamentales.TransporteHTTP())
    resumen = fundamentales.resumen(ticker, transporte=red, hasta=hasta)
    return _texto_fundamentales(ticker, resumen), str(resumen.get("error") or ""), red.llamadas


def _texto_noticias(ticker: str, datos: dict) -> str:
    """Los titulares tal como los publicó la fuente, con su enlace."""
    if datos.get("error"):
        return f"Noticias: {datos['error']}"

    noticias_ = datos.get("noticias") or []
    lineas = [f"{ticker}: {len(noticias_)} titulares, el más reciente primero."]
    for noticia in noticias_:
        partes = [noticia["publicado"] or "sin fecha"]
        if noticia["fuente"]:
            partes.append(noticia["fuente"])
        partes.append(noticia["titulo"])
        lineas.append("- " + " · ".join(partes) + f" — {noticia['enlace']}")
    return "\n".join(lineas)


def _etapa_noticias(ticker: str) -> tuple[str, str, int]:
    """Los titulares de Yahoo. Una petición."""
    red = _Contador(noticias.TransporteHTTP())
    datos = noticias.titulares(ticker, transporte=red)
    return _texto_noticias(ticker, datos), str(datos.get("error") or ""), red.llamadas


def _texto_sentimiento(ticker: str, datos: dict) -> str:
    """El sentimiento que etiqueta la fuente, con el recuento y los mensajes."""
    if datos.get("error"):
        return f"Sentimiento: {datos['error']}"

    mensajes = datos.get("mensajes") or []
    recuento = datos.get("recuento") or {}
    lineas = [
        f"StockTwits: {len(mensajes)} mensajes sobre {ticker}. "
        f"Alcistas {recuento.get('alcista', 0)}, bajistas "
        f"{recuento.get('bajista', 0)}, neutrales {recuento.get('neutral', 0)}, "
        f"sin clasificar {recuento.get('sin_clasificar', 0)}."
    ]
    for mensaje in mensajes:
        autor = mensaje["autor"] or "anónimo"
        lineas.append(f"- [{mensaje['sentimiento']}] {autor}: {mensaje['texto']}")
    return "\n".join(lineas)


def _etapa_sentimiento(ticker: str) -> tuple[str, str, int]:
    """El flujo de StockTwits. Una petición, sin reintentos."""
    red = _Contador(sentimiento.TransporteHTTP())
    datos = sentimiento.sentimiento(ticker, transporte=red)
    return _texto_sentimiento(ticker, datos), str(datos.get("error") or ""), red.llamadas


# --- El debate ---------------------------------------------------------------


def _debate_vacio(error: str) -> dict:
    """La forma de `debate()` sin ninguna llamada, para el debate no pedido."""
    return {
        "toro": "",
        "oso": "",
        "riesgo": "",
        "decision": "",
        "rating": "",
        "proveedor": "",
        "modelo": "",
        "uso": {"entrada": 0, "salida": 0, "llamadas": 0},
        "error": error,
    }


def _debate(informes: dict, router, rondas: int) -> dict:
    """El debate, con el router inyectable y sin dejar escapar una excepción."""
    try:
        return debate.debate(informes, router=router, rondas=rondas)
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        return _debate_vacio(f"el debate falló: {type(exc).__name__}: {exc}")


# --- Las dos auditorías ------------------------------------------------------


def _plural(n: int, singular: str, plural: str) -> str:
    """`1 cifra`, `2 cifras`. Un informe que dice «1 cifras» se lee mal."""
    return f"{n} {singular if n == 1 else plural}"


def _auditar_textos(textos: dict, informes: dict, *, funcion,
                    con_otros_textos: bool = False) -> dict[str, dict]:
    """Una auditoría sobre cada texto del debate, texto por texto y sin prosa.

    Está separada del texto porque T5 necesita el número y no la frase: para
    decir si el veredicto de un ticker está respaldado hay que leer
    `sin_respaldo`, y sacarlo del texto sería volver a contar lo que la
    auditoría ya contó.

    `con_otros_textos` resuelve la cita interna: el oso repite una frase del toro
    y eso no es una fabricación. Pero el contexto es **las otras** secciones, no
    la propia: si se incluyera la suya, una frase inventada quedaría «respaldada»
    por el mismo texto que la inventó, y la auditoría dejaría de ver justo lo que
    existe para ver.

    Un texto vacío no se audita y no aparece en el resultado: no hay nada que
    contrastar, y contarlo como «0 sin respaldo» sería decir que pasó.
    """
    resultados: dict[str, dict] = {}
    for clave, texto in textos.items():
        if not texto.strip():
            continue
        contexto = informes
        if con_otros_textos:
            contexto = {**informes, **{
                otra: cuerpo for otra, cuerpo in textos.items() if otra != clave
            }}
        resultados[clave] = funcion(texto, contexto)
    return resultados


def _auditar_detalle(textos: dict, informes: dict) -> dict[str, dict[str, dict]]:
    """Las dos auditorías del debate, con su resultado por texto.

    `verificar` audita cifras y `verificar_citas` audita frases entrecomilladas:
    una ve el cuánto y la otra el porqué, y por eso hacen falta las dos. Las dos
    dicen «sin respaldo», nunca «falso»: no saben si un número es verdad, sólo si
    está en el material que se le dio al modelo.

    **Es la única definición de qué se audita.** `_auditar()` la usa para
    escribir las dos secciones del informe de un instrumento y `auditar_lote()`
    para decidir si el veredicto de un ticker está respaldado. Si estuviera
    escrita dos veces, el día que entre una tercera auditoría una de las dos
    salidas quedaría vieja y el lote diría otra cosa que el informe.
    """
    return {
        "cifras": _auditar_textos(
            textos, informes, funcion=verificacion.verificar,
        ),
        # El debate se cita a sí mismo: el oso repite una frase del toro, el
        # gestor repite una del oso. Eso no es una fabricación, es una cita
        # interna. Se resuelve contra **las otras** secciones, nunca contra la
        # propia: si el oso se citara a sí mismo, una frase inventada quedaría
        # respaldada por quien la inventó y la auditoría se volvería ciega.
        "citas": _auditar_textos(
            textos, informes, funcion=citas.verificar_citas,
            con_otros_textos=True,
        ),
    }


def _texto_auditoria(textos: dict, resultados: dict, *, titulo: str, campo: str,
                     etiqueta: tuple[str, str],
                     omitidas: tuple[str, str] | None = None) -> str:
    """El texto de una auditoría: la cabecera y una línea por texto del debate.

    El detalle importa: decir «2 sin respaldo» sin decir cuáles obliga a leer el
    debate entero para encontrarlos, que es justo lo que la auditoría evita.

    `campo` es la clave de la lista en el resultado de la auditoría (`cifras`,
    `citas`) y `etiqueta` cómo se nombra en singular y en plural, para que el
    texto diga «1 cita auditada» y no «1 citas auditadas».

    `omitidas` nombra el contador de lo que no se auditó (las citas demasiado
    cortas): el lector tiene que saber que se saltaron, no que pasaron.
    """
    if not any(texto.strip() for texto in textos.values()):
        return f"{titulo}: no hay debate que auditar."

    lineas: list[str] = []
    total = sin_respaldo = saltadas = 0
    for clave, texto in textos.items():
        if not texto.strip():
            lineas.append(f"- {clave}: sin texto.")
            continue
        resultado = resultados.get(clave) or {}
        total += int(resultado.get("total") or 0)
        sin_respaldo += int(resultado.get("sin_respaldo") or 0)
        saltadas += int(resultado.get("omitidas") or 0)

        detalle = ", ".join(
            f"«{elemento['texto']}»"
            for elemento in resultado.get(campo) or []
            if not elemento["respaldada"]
        )
        linea = (
            f"- {clave}: {_plural(resultado.get('total', 0), *etiqueta)}, "
            f"{resultado.get('sin_respaldo', 0)} sin respaldo"
        )
        if detalle:
            linea += f": {detalle}"
        if resultado.get("error"):
            linea += f" ({resultado['error']})"
        lineas.append(linea + ".")

    cabecera = (
        f"{titulo}: {_plural(total, *etiqueta)} en "
        f"{_plural(len([t for t in textos.values() if t.strip()]), 'texto', 'textos')}, "
        f"{sin_respaldo} sin respaldo"
    )
    if omitidas and saltadas:
        cabecera += f"; {_plural(saltadas, *omitidas)}"
    return "\n".join([cabecera + "."] + lineas)


def _texto_auditorias(textos: dict, detalle: dict) -> tuple[str, str]:
    """Las dos secciones de auditoría, ya escritas, desde el detalle calculado.

    Se renderiza desde lo que ya se auditó y no se vuelve a auditar: el lote de
    32 posiciones no puede pagar dos veces las mismas dos auditorías por ticker.
    """
    cifras = _texto_auditoria(
        textos, detalle["cifras"],
        titulo="Auditoría de cifras", campo="cifras",
        etiqueta=("cifra auditada", "cifras auditadas"),
    )
    citas_ = _texto_auditoria(
        textos, detalle["citas"],
        titulo="Auditoría de citas", campo="citas",
        etiqueta=("cita auditada", "citas auditadas"),
        omitidas=("omitida por corta", "omitidas por cortas"),
    )
    return cifras, citas_


def _auditar(textos: dict, informes: dict) -> tuple[str, str]:
    """Las dos auditorías sobre los textos del debate, escritas.

    Una ve el cuánto y la otra el porqué, y por eso hacen falta las dos. Las dos
    dicen «sin respaldo», nunca «falso»: no saben si un número es verdad, sólo si
    está en el material que se le dio al modelo.
    """
    return _texto_auditorias(textos, _auditar_detalle(textos, informes))


# --- La auditoría del lote ---------------------------------------------------


def _auditoria_vacia_lote() -> dict:
    """La forma que devuelve `auditar_lote()`, siempre la misma. Nunca lanza."""
    return {
        "auditorias": {},
        "faltantes": [],
        "sin_auditar": [],
        "respaldados": [],
        "sin_respaldo": [],
        "total": 0,
        "error": "",
    }


def _fallo_auditoria(salida: dict, error: str) -> dict:
    """El único sitio que escribe `error` en `auditar_lote()`."""
    salida["error"] = error
    return salida


def _lote_por_ticker(lotes: Mapping) -> tuple[dict[str, Mapping], str]:
    """Los tickers del lote normalizados, o el motivo del rechazo.

    Se normaliza a mayúsculas por la misma razón que en `debate_lote()`: los
    veredictos vuelven con el ticker en mayúsculas, así que un lote escrito en
    minúsculas no encontraría los suyos y auditaría el vacío.

    La colisión se rechaza en vez de resolverse por orden de llegada: `nvda` y
    `NVDA` son el mismo instrumento, y elegir uno sería auditar un veredicto
    contra los informes del otro, que es exactamente el cruce que T5 impide.
    """
    limpios: dict[str, Mapping] = {}
    for ticker, informes in lotes.items():
        limpio = ticker.strip().upper() if isinstance(ticker, str) else ""
        if not limpio:
            return {}, (
                f"un instrumento del lote no tiene ticker: llegó {ticker!r}, y sin "
                "ticker no hay a quién atribuirle la auditoría"
            )
        if limpio in limpios:
            return {}, (
                f"el ticker {limpio} aparece dos veces en el lote: la auditoría de "
                "uno pisaría la del otro"
            )
        if not isinstance(informes, Mapping):
            return {}, (
                f"los informes de {limpio} tienen que ser un diccionario, y "
                f"llegaron {type(informes).__name__}: no hay contra qué contrastar"
            )
        limpios[limpio] = informes
    return limpios, ""


def _veredictos_por_ticker(veredictos: Mapping) -> tuple[dict[str, Mapping], str]:
    """Los veredictos del lote, con el ticker normalizado. O el motivo del fallo.

    `debate_lote()` ya devuelve los tickers en mayúsculas; se normaliza igual
    porque `auditar_lote()` se puede llamar con un resultado armado a mano, y un
    veredicto que no se puede atribuir a un instrumento no se audita: se dice.
    """
    limpios: dict[str, Mapping] = {}
    for ticker, leido in veredictos.items():
        limpio = ticker.strip().upper() if isinstance(ticker, str) else ""
        if not limpio:
            return {}, (
                f"un veredicto llegó sin ticker: llegó {ticker!r}, y sin ticker no "
                "se sabe de quién es"
            )
        if not isinstance(leido, Mapping):
            return {}, (
                f"el veredicto de {limpio} tiene que ser un diccionario, y llegó "
                f"{type(leido).__name__}: no hay nada que auditar"
            )
        limpios[limpio] = leido
    return limpios, ""


def _sin_auditar(ticker: str, motivo: str, veredicto: str = "") -> dict:
    """El veredicto que no se pudo auditar, con la forma de siempre.

    `cifras` y `citas` en `None`, no en la forma vacía: un cero es «no encontré
    nada que marcar», y decir eso de algo que no se auditó sería el «está todo
    bien» que T5 prohíbe. `auditado` y `respaldado` en `False` porque no hay
    nada que los ponga en `True`.
    """
    return {
        "ticker": ticker,
        "veredicto": veredicto,
        "motivo": "",
        "cifras": None,
        "citas": None,
        "auditoria_cifras": "",
        "auditoria_citas": "",
        "auditado": False,
        "respaldado": False,
        "error": motivo,
    }


def _auditar_veredicto(ticker: str, leido: Mapping, informes: Mapping) -> dict:
    """La auditoría de un veredicto, contra los informes de **ese** ticker.

    **La evidencia es la de este ticker y sólo la de este ticker.** Si se pasara
    el lote entero, una cifra de NVDA respaldaría el veredicto de AAPL y la
    auditoría diría que está todo en orden: es el cruce que T5 existe para
    impedir, y el motivo por el que esto no es una auditoría del lote sino una
    por instrumento.

    Lo que se audita es el **motivo**, que es donde el gestor puso las cifras y
    las citas. El veredicto en sí (`comprar`/`mantener`/`vender`) es una de tres
    palabras fijas: no tiene nada que contrastar, y meterlo en el texto auditado
    sólo agregaría una línea vacía.

    Un veredicto sin motivo no se audita y no se da por limpio: sin el porqué no
    hay nada que contrastar contra los informes, y `auditado` queda en `False`.

    `respaldado` quiere decir «las dos auditorías corrieron y no marcaron nada»,
    no «el consejo es bueno»: un veredicto sin cifras ni citas queda respaldado
    porque no hubo nada que marcar, y el `total` de cada auditoría lo dice.
    """
    motivo = str(leido.get("motivo") or "")
    textos = {"veredicto": motivo}
    detalle = _auditar_detalle(textos, informes)
    auditoria_cifras, auditoria_citas = _texto_auditorias(textos, detalle)
    cifras = detalle["cifras"].get("veredicto")
    citas_ = detalle["citas"].get("veredicto")

    errores = [
        str(resultado["error"])
        for resultado in (cifras, citas_)
        if resultado and resultado.get("error")
    ]
    auditado = bool(motivo.strip()) and not errores
    if not motivo.strip():
        error = (
            f"el veredicto de {ticker} llegó sin motivo: no hay texto que "
            "contrastar contra sus informes"
        )
    else:
        error = "; ".join(errores)

    return {
        "ticker": ticker,
        "veredicto": str(leido.get("veredicto") or ""),
        "motivo": motivo,
        "cifras": cifras,
        "citas": citas_,
        "auditoria_cifras": auditoria_cifras,
        "auditoria_citas": auditoria_citas,
        "auditado": auditado,
        "respaldado": bool(
            auditado
            and cifras is not None and citas_ is not None
            and not cifras.get("sin_respaldo")
            and not citas_.get("sin_respaldo")
        ),
        "error": error,
    }


def auditar_lote(lotes: Mapping, resultado: Mapping) -> dict:
    """Audita el veredicto de cada ticker contra **sus** informes, no el lote.

    `lotes` es `{ticker: informes}`, exactamente lo que se le pasó a
    `debate_lote()`, y `resultado` es lo que `debate_lote()` devolvió. Se piden
    los dos porque la auditoría necesita el veredicto y la evidencia, y son dos
    cosas distintas: el veredicto lo escribió el modelo, los informes los
    escribieron los analistas.

    **Por qué por instrumento y no por lote.** Un lote de 32 posiciones es una
    sola bolsa de números si se audita junto: cualquier cifra de cualquier ticker
    respaldaría cualquier veredicto, y la auditoría diría «todo respaldado»
    justo cuando el modelo cruzó los datos. La evidencia de un veredicto son los
    cuatro informes de **su** ticker y nada más.

    **La auditoría es la misma del camino de un instrumento.** No hay un segundo
    auditor: se llama a `_auditar_detalle()`, que es lo que `analizar()` usa para
    escribir `auditoria_cifras` y `auditoria_citas`. El texto de cada ticker sale
    del mismo renderizador, así que el lote y el informe de un instrumento dicen
    las mismas palabras.

    **Lo que no se auditó se informa, nunca se da por limpio.** Un ticker sin
    veredicto, un veredicto sin motivo, unos informes vacíos o una auditoría que
    falló quedan con `auditado` y `respaldado` en `False`, `cifras`/`citas` en
    `None` o con su `error`, y su motivo escrito en `error`.

    Devuelve `auditorias` (`{ticker: {...}}`, una entrada por ticker del lote más
    cualquier veredicto de un ticker que no se pidió), `faltantes` (los que no
    tienen veredicto), `sin_auditar` (los que tienen veredicto pero no se
    pudieron auditar), `respaldados`, `sin_respaldo`, `total` y `error` (`""` en
    éxito). Cada entrada lleva `ticker`, `veredicto`, `motivo`, `cifras`,
    `citas`, `auditoria_cifras`, `auditoria_citas`, `auditado`, `respaldado` y
    `error`.

    `faltantes` se deduce de los veredictos que hay, no del campo `faltantes`
    que trae el debate: un resultado armado a mano no tiene por qué traerlo, y
    contradecirlo sería auditar la lista en vez de los veredictos.

    Nunca lanza. Una entrada mal formada vuelve con la forma de siempre y el
    `error` en español.
    """
    salida = _auditoria_vacia_lote()
    try:
        if not isinstance(lotes, Mapping):
            return _fallo_auditoria(
                salida,
                "'lotes' tiene que ser un diccionario de ticker a informes, y "
                f"llegó {type(lotes).__name__}: no se audita nada",
            )
        if not isinstance(resultado, Mapping):
            return _fallo_auditoria(
                salida,
                "'resultado' tiene que ser lo que devolvió el debate, y llegó "
                f"{type(resultado).__name__}: no hay veredictos que auditar",
            )
        veredictos = resultado.get("veredictos")
        if not isinstance(veredictos, Mapping):
            return _fallo_auditoria(
                salida,
                "'resultado' no trae 'veredictos' como diccionario, y llegó "
                f"{type(veredictos).__name__}: no hay veredictos que auditar",
            )

        pedidos, invalido = _lote_por_ticker(lotes)
        if invalido:
            return _fallo_auditoria(salida, invalido)
        if not pedidos:
            return _fallo_auditoria(
                salida,
                "no se pidió ningún instrumento: un lote vacío no tiene "
                "veredictos que auditar",
            )
        leidos, invalido = _veredictos_por_ticker(veredictos)
        if invalido:
            return _fallo_auditoria(salida, invalido)

        auditorias: dict[str, dict] = {}
        for ticker, informes in pedidos.items():
            leido = leidos.get(ticker)
            if leido is None:
                auditorias[ticker] = _sin_auditar(
                    ticker,
                    "no hay veredicto que auditar: el debate no lo devolvió, y "
                    "un veredicto que no existe no está respaldado",
                )
                continue
            auditorias[ticker] = _auditar_veredicto(ticker, leido, informes)
        # Un veredicto de un ticker que no se pidió se informa en vez de
        # descartarse: el lote no tiene informes suyos, así que no hay contra qué
        # contrastarlo, y tirarlo sería tapar el único dato que hay de él.
        for ticker, leido in leidos.items():
            if ticker in pedidos:
                continue
            auditorias[ticker] = _sin_auditar(
                ticker,
                "el veredicto llegó para un ticker que no está en el lote: no hay "
                "informes suyos contra los que contrastarlo",
                veredicto=str(leido.get("veredicto") or ""),
            )

        salida["auditorias"] = auditorias
        salida["faltantes"] = [
            ticker for ticker, entrada in auditorias.items()
            if not entrada["veredicto"]
        ]
        salida["sin_auditar"] = [
            ticker for ticker, entrada in auditorias.items()
            if not entrada["auditado"]
        ]
        salida["respaldados"] = [
            ticker for ticker, entrada in auditorias.items()
            if entrada["respaldado"]
        ]
        salida["sin_respaldo"] = [
            ticker for ticker, entrada in auditorias.items()
            if entrada["auditado"] and not entrada["respaldado"]
        ]
        salida["total"] = len(auditorias)
        return salida
    except Exception as exc:  # noqa: BLE001 - el contrato es no lanzar nunca
        return _fallo_auditoria(
            salida,
            f"la auditoría del lote falló: {type(exc).__name__}: {exc}",
        )


# --- La posición del usuario ------------------------------------------------


def _posicion_vacia(ticker: str) -> dict:
    """La forma de `posicion()` cuando no hay posición. Ceros no: `None`.

    `tiene=False` con las cuatro cifras en `None` es lo que distingue «no la
    tiene» de «la tiene en cero». Un cero presentado como tenencia es una
    afirmación falsa sobre la cartera del usuario.
    """
    return {
        "ticker": ticker,
        "instrumento": "",
        "tiene": False,
        "cantidad": None,
        "coste_medio": None,
        "valor": None,
        "moneda": "",
        "peso": None,
        "error": "",
    }


def posicion(conn: sqlite3.Connection, ticker: str) -> dict:
    """La posición del usuario en `ticker`, leída de la cartera. Y **sólo acá**.

    **Qué lee.** Las tablas del módulo Cartera —`markets_operacion`,
    `markets_precio`, `markets_instrumento` y `markets_tipo_cambio`— a través de
    `modules.markets.service`, que es quien sabe derivar una posición: coste medio
    ponderado, moneda del instrumento y peso sobre el total valorado en euros. No
    se reimplementa nada de eso acá.

    **Por qué está permitido.** El ADR 003 prohíbe los imports cruzados entre
    módulos. Se relaja para este caso y sólo para éste, como quedó escrito en L14
    de `odd/tasks/trading-agents.md`: un import perezoso, en esta única función,
    en una sola dirección y sin ciclo. La alternativa —replicar la derivación—
    habría creado una **segunda** implementación de las reglas del dinero, y dos
    implementaciones se separan con el tiempo: el peso que se lee acá podría
    dejar de coincidir con el de la pantalla de Cartera. La salida correcta es un
    servicio compartido en `core/` (ADR 003, regla 2), y queda como deuda
    declarada, no como efecto secundario de agregar una función.

    **Qué devuelve.** `ticker`, `instrumento`, `tiene`, `cantidad`,
    `coste_medio`, `valor` (en `moneda`), `moneda`, `peso` (% del total valorado
    en euros) y `error`. Si el usuario no tiene el ticker, `tiene` es `False` y
    las cuatro cifras son `None`; `error` explica lo que sí faltó leer (un precio
    guardado, un tipo de cambio) en vez de callarlo.

    Nunca lanza: una cartera ilegible vuelve como `tiene=False` con su `error`.
    """
    limpio = ticker.strip().upper() if isinstance(ticker, str) else ""
    if not limpio:
        return {**_posicion_vacia(limpio), "error": "no se pidió ningún ticker"}

    try:
        # Import perezoso y en una sola dirección: ver el docstring y L14.
        from modules.markets import service as cartera

        cartera_ = cartera.cartera(conn)
        precios_ = cartera.precios(conn)
        mapeos = cartera.mapeos(conn)
        tipos, _ = cartera.leer_tipos(conn)
        reparto = cartera.composicion(cartera_, precios_, tipos, mapeos)
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        return {
            **_posicion_vacia(limpio),
            "error": f"no se pudo leer la cartera: {type(exc).__name__}: {exc}",
        }

    # La posición se busca por el ticker mapeado y, si no hay mapeo, por el nombre
    # del instrumento: el usuario escribe `nvda` y en la cartera está `NVDA`.
    encontradas = [
        pos for pos in cartera_.posiciones
        if str((mapeos.get(pos.instrumento) or {}).get("ticker") or "").strip().upper()
        == limpio
        or pos.instrumento.strip().upper() == limpio
    ]
    if not encontradas:
        return _posicion_vacia(limpio)

    pos = encontradas[0]
    valor = pos.valor(precios_.get(pos.instrumento))
    fila = next((f for f in reparto.filas if f.instrumento == pos.instrumento), None)
    peso = fila.peso if fila is not None else None

    error = ""
    if valor is None:
        error = (
            "no hay precio guardado para este instrumento, así que no hay valor "
            "actual ni peso en la cartera"
        )
    elif peso is None:
        error = (
            "no se pudo repartir el peso sobre el total de la cartera "
            "(¿falta el tipo de cambio de la moneda?)"
        )

    return {
        "ticker": limpio,
        "instrumento": pos.instrumento,
        "tiene": True,
        "cantidad": pos.cantidad,
        "coste_medio": pos.coste_medio,
        "valor": valor,
        "moneda": pos.moneda,
        "peso": peso,
        "error": error,
    }


# --- Qué se puede analizar de cada posición ---------------------------------


# Las clases de la cartera que tienen serie propia que leer. Son las de
# `markets.service.CLASES` menos las declaradas y menos las que quedan fuera del
# análisis (S4): `efectivo` no cotiza, así que no hay serie que leer.
CLASES_ANALIZABLES = ("accion", "indice", "materia", "cripto")


def _referencias_de_mercado() -> tuple[str, ...]:
    """Las referencias de mercado que entran siempre al análisis (S4).

    **La lista vive en `modules.markets.service`**, que es el módulo que descarga
    sus series: la lista de lo que hay que traer y la de lo que hay que analizar
    son la misma, y tenerla dos veces dejaría una referencia sin serie o una
    serie que nadie analiza. El import es perezoso, como el de `posiciones()`, y
    por el mismo motivo: el ADR 003 prohíbe los imports cruzados entre módulos
    —una función, una dirección y sin ciclo— y el módulo Cartera no puede
    importar el de Análisis.

    **No son posiciones**: no suman al patrimonio, no tienen cantidad ni coste, y
    la pantalla las distingue. Si el usuario ya tiene esa cripto como posición,
    manda la posición: la referencia no se duplica.
    """
    from modules.markets.service import REFERENCIAS_DE_MERCADO

    return REFERENCIAS_DE_MERCADO

# Las que el usuario declara a mano y no cotizan: su valor es el declarado.
CLASES_DECLARADAS = ("efectivo",)

# S4: «para los fondos y lo gestionado sacamos fuera de lo de analisis ya que no
# nos va a decir nada nunca». Un fondo no presenta cuentas, no tiene redes y su
# NAV lo mueve el mercado, no una tesis; lo gestionado ni cotiza. Se declaran acá
# —y no se borran del vocabulario de Cartera, que sigue sabiendo que existen—
# para que la corrida no las analice y la pantalla no las pinte.
#
# El efectivo entra por la misma puerta: «puedes retirar lo de efectivo ya que no
# es relevante». No cotiza, su valor es el declarado por el usuario, y en el
# informe sólo ocupaba una fila que decía «es una posición declarada» sin
# veredicto. Sigue contando en la composición de Cartera —es dinero—, pero no es
# una posición que se analice.
CLASES_FUERA_DE_ANALISIS = ("fondo", "gestionado", "efectivo")

# El estado de una posición que no se puede analizar. **No es una identidad**:
# la insignia muestra lo que la posición es y el motivo dice por qué no hay
# veredicto. Un fondo sin serie no es «un sin_serie», es un fondo al que todavía
# le falta la serie.
CLASE_SIN_SERIE = "sin_serie"

# La ventana más corta con la que el informe se anima a decir una tendencia: la
# de la SMA de 20 y la de Bollinger de 20. Por debajo no hay tendencia que
# afirmar —no es «plana», es «todavía no se sabe»— y el veredicto lo dice.
MINIMO_CIERRES = 20


def clasificar(clase: str, ticker: str, cierres: int) -> dict:
    """Qué es una posición y si se puede analizar. Función pura, sin base.

    **Qué devuelve.** `clase` (lo que la posición *es*), `analizable` y `motivo`.
    Cuando `analizable` es `False`, el motivo dice cuál de las cuatro razones fue:
    «no se pudo» sin decir por qué es exactamente lo que este proyecto no hace.

      - **fuera del análisis**: un fondo o lo gestionado no se analizan (S4). No
        es que les falte serie: es que el debate no les va a decir nada.
      - **declarada**: `efectivo` no cotiza. Su valor es el que el usuario
        escribió y no hay serie que leer.
      - **serie insuficiente**: hay menos de `MINIMO_CIERRES` cierres. Si además no
        hay ticker mapeado, el motivo lo agrega: sin mapeo no hay de dónde traer
        más, y el veredicto no puede prometer una serie que no va a crecer.
      - **clase no reconocida**: no se adivina. Cae sin analizar con su nombre en
        el motivo, para que el informe lo diga en voz alta en vez de etiquetarla
        de algo que no es.

    **El ticker no es requisito.** Lo que decide es la serie guardada: un fondo
    tiene sus cierres bajo el ISIN —los escribe el módulo Cartera— sin estar
    mapeado a ningún ticker. El ticker hace falta para *traer* datos nuevos, no
    para leer los que ya están.

    **El índice se reconoce por el ticker.** `indice` es la única clase que el
    vocabulario de la cartera no sabe expresar —`markets.service.CLASES` no la
    tiene y `mapear` la rechaza—, así que agregarla obligaría a tocar otro
    módulo. Yahoo marca los índices con `^` (`^GSPC`, `^IBEX`, `^NDX`), y esa es
    la convención que se lee acá: un instrumento mapeado a un ticker que empieza
    con `^` es un índice. Si algún día el usuario quiere declararlo a mano, el
    camino es agregar la clase al vocabulario de Cartera, no adivinar más.
    """
    nombre = clase if isinstance(clase, str) else ""
    limpio = ticker.strip() if isinstance(ticker, str) else ""

    if nombre not in CLASES_ANALIZABLES and nombre not in CLASES_DECLARADAS \
            and nombre not in CLASES_FUERA_DE_ANALISIS:
        return {
            "clase": nombre,
            "analizable": False,
            "motivo": f"clase no reconocida: {nombre!r}",
        }

    if nombre in CLASES_FUERA_DE_ANALISIS:
        # La clase se conserva: la composición de la cartera la sigue contando.
        # Lo que no hay es veredicto, y el motivo lo dice sin llamarlo «error».
        return {
            "clase": nombre,
            "analizable": False,
            "motivo": (
                f"fuera del análisis: {nombre} no se analiza (S4), así que no "
                "hay veredicto que dar"
            ),
        }

    if nombre in CLASES_DECLARADAS:
        return {
            "clase": nombre,
            "analizable": False,
            "motivo": (
                f"es una posición declarada ({nombre}): su valor no cotiza, así "
                "que no hay serie que analizar"
            ),
        }

    # Lo que decide es la serie guardada, no el ticker: un fondo tiene cierres
    # bajo su ISIN sin estar mapeado a ningún ticker, porque su NAV lo escribe
    # el módulo Cartera. El ticker sólo hace falta para **traer** más datos.
    if cierres < MINIMO_CIERRES:
        motivo = (
            f"serie insuficiente: {cierres} de {MINIMO_CIERRES} cierres. Una "
            "tendencia necesita ventana, y la serie se construye un cierre por día"
        )
        if not limpio:
            motivo += (
                ". No tiene ticker mapeado en Cartera, así que no hay de dónde "
                "traer más"
            )
        return {"clase": nombre, "analizable": False, "motivo": motivo}

    return {
        "clase": "indice" if limpio.startswith("^") else nombre,
        "analizable": True,
        "motivo": "",
    }


def _cuenta_cierres(conn: sqlite3.Connection) -> dict[str, int]:
    """Cuántos cierres guardados tiene cada instrumento, en una sola consulta.

    Una por instrumento serían 32 consultas para la misma pregunta. Una base sin
    la tabla devuelve un mapa vacío: ningún instrumento tiene serie, que es la
    verdad.
    """
    try:
        return {
            str(f[0]): int(f[1])
            for f in conn.execute(
                "SELECT instrumento, COUNT(*) FROM markets_precio_historial "
                "GROUP BY instrumento"
            )
        }
    except sqlite3.OperationalError:
        return {}


def posiciones(conn: sqlite3.Connection) -> dict:
    """Todas las posiciones de la cartera, cada una con su clase de análisis.

    **Qué lee.** Lo mismo que `posicion()` y por el mismo motivo: las tablas de
    Cartera a través de `modules.markets.service`, que es quien sabe derivar una
    posición. La diferencia es que acá se lee **una vez** y se arman las 32, en
    vez de releer la cartera entera por cada ticker.

    **Por qué está permitido.** Es la segunda función con el import cruzado, y la
    relajación del ADR 003 se extiende a ella con la misma disciplina que a
    `posicion()`: un import perezoso, en una sola función, en una dirección y sin
    ciclo. Ver L14 de `odd/tasks/trading-agents.md` y L9 de
    `odd/tasks/consejo-cartera.md`. El servicio compartido en `core/cartera.py`
    sigue siendo la salida correcta (1C, deuda declarada, no escondida).

    **Qué devuelve.** `{"posiciones": [...], "error": ""}`. Cada posición lleva
    `instrumento`, `clase` (lo que es), `clase_analisis` (`clase` o
    `sin_serie`), `analizable`, `motivo`, `clase_cartera` (lo que declaró el
    usuario), `ticker`, `cantidad`, `coste_medio`, `valor`, `moneda`, `peso` y
    `cierres`. Una cartera ilegible vuelve como lista vacía **con su error**,
    nunca como una cartera de ceros.

    **Los fondos y lo gestionado siguen en la lista.** S4 los saca del análisis,
    no de la cartera: la composición de la pantalla los cuenta porque son dinero
    del usuario. Quien arma la corrida los descarta con `sin_fuera_de_analisis()`;
    borrarlos acá dejaría el reparto mintiendo sobre lo que hay.

    **Lo que no hace.** No arma el informe ni pide nada a la red: sólo dice qué
    hay y qué se puede analizar de cada cosa.
    """
    try:
        # Import perezoso y en una sola dirección: ver el docstring y L9.
        from modules.markets import service as cartera

        cartera_ = cartera.cartera(conn)
        precios_ = cartera.precios(conn)
        mapeos_ = cartera.mapeos(conn)
        tipos, _ = cartera.leer_tipos(conn)
        reparto = cartera.composicion(cartera_, precios_, tipos, mapeos_)
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        return {
            "posiciones": [],
            "error": f"no se pudo leer la cartera: {type(exc).__name__}: {exc}",
        }

    pesos = {f.instrumento: f.peso for f in reparto.filas}
    cierres = _cuenta_cierres(conn)

    filas = []
    for pos in cartera_.posiciones:
        mapeo = mapeos_.get(pos.instrumento) or {}
        ticker = str(mapeo.get("ticker") or "").strip().upper()
        clase_cartera = str(pos.clase or "")
        n = cierres.get(pos.instrumento, 0)
        clasificada = clasificar(clase_cartera, ticker, n)
        filas.append({
            "instrumento": pos.instrumento,
            "clase": clasificada["clase"],
            "clase_analisis": (
                clasificada["clase"] if clasificada["analizable"]
                else CLASE_SIN_SERIE
            ),
            "analizable": clasificada["analizable"],
            "motivo": clasificada["motivo"],
            "clase_cartera": clase_cartera,
            "ticker": ticker,
            "cantidad": pos.cantidad,
            "coste_medio": pos.coste_medio,
            "valor": pos.valor(precios_.get(pos.instrumento)),
            "moneda": pos.moneda,
            "peso": pesos.get(pos.instrumento),
            "cierres": n,
        })

    return {"posiciones": filas, "error": ""}


def _texto_posicion(posicion_: Mapping) -> str:
    """La posición como líneas del prompt, sin ceros donde no hay tenencia."""
    ticker = str(posicion_.get("ticker") or "")
    if not posicion_.get("tiene"):
        lineas = [f"El usuario no tiene ninguna posición en {ticker}."]
        if posicion_.get("error"):
            lineas.append(f"No se pudo leer la cartera: {posicion_['error']}.")
        else:
            lineas.append(
                "No hay cantidad, ni coste, ni valor, ni peso: no es una posición "
                "en cero, es que no la tiene."
            )
        return "\n".join(lineas)

    moneda = str(posicion_.get("moneda") or "")
    lineas = [f"Cantidad: {posicion_['cantidad']}"]
    lineas.append(
        f"Coste medio: {posicion_['coste_medio']}" + (f" {moneda}" if moneda else "")
    )
    if posicion_.get("valor") is None:
        lineas.append("Valor actual: sin precio guardado")
    else:
        lineas.append(
            f"Valor actual: {posicion_['valor']}" + (f" {moneda}" if moneda else "")
        )
        try:
            qty = Decimal(str(posicion_["cantidad"]))
            coste = Decimal(str(posicion_["coste_medio"]))
            valor = Decimal(str(posicion_["valor"]))
        except (InvalidOperation, TypeError, ValueError, KeyError):
            qty = coste = valor = Decimal("0")
        invertido = qty * coste
        if invertido > 0:
            ganancia = valor - invertido
            pct = (ganancia / invertido) * Decimal("100")
            signo = "+" if ganancia > 0 else ""
            suf = f" {moneda}" if moneda else ""
            lineas.append(
                f"P&L latente: {signo}{ganancia:.2f}{suf} ({signo}{pct:.2f} %)"
            )
    if posicion_.get("peso") is None:
        lineas.append("Peso en la cartera: sin calcular")
    else:
        lineas.append(f"Peso en la cartera: {posicion_['peso']} %")
    if posicion_.get("error"):
        lineas.append(f"Aviso: {posicion_['error']}.")
    return "\n".join(lineas)


# --- El consejo sobre la cartera ---------------------------------------------

# L13: la posición sale del equipo **sólo** si el usuario lo pide, y se declara
# `private` para que el guard del ADR 002 la vea. No se disfraza de `internal` ni
# de `public` para que pase: eso sería mentirle al guard.
CLASIFICACION_CARTERA = "private"

# La clave lógica del modelo, no un nombre de API: lo resuelve el router. No se
# fija proveedor a propósito — `private` tiene que poder ir al local, y el
# escalado elige el externo por su cuenta.
MODELO_CONSEJO = "grande"
MAX_TOKENS_CONSEJO = 1200
TIMEOUT_CONSEJO = 120.0

_PREGUNTA_CONSEJO = (
    "Eres el asesor de cartera del usuario.\n\n"
    "Con los informes de los analistas y la posición del usuario que van al final, "
    "explica qué conviene hacer con esa posición y en qué se sostiene. Usa sólo lo "
    "que está ahí: si un dato no aparece, dilo en vez de suponerlo.\n\n"
    "No des una orden de compra ni de venta y no prometas rentabilidad: esto es una "
    "lectura razonada, no una ejecución.\n\n"
    "Responde en español, en prosa, en 200 palabras o menos."
)


def _consejo_vacio() -> dict:
    """La forma que devuelve `consejo_cartera()`, siempre la misma."""
    return {
        "texto": "",
        "escalado": False,
        "uso": {"entrada": 0, "salida": 0, "llamadas": 0},
        "error": "",
    }


def _fallo_consejo(salida: dict, error: str) -> dict:
    """El único sitio que escribe `error` en el consejo.

    El texto lleva el motivo porque la sección del informe tiene que poder leerse
    sola: una sección vacía con un error en otra columna obliga a cruzar dos
    sitios para entender que no hubo consejo.
    """
    salida["error"] = error
    salida["texto"] = f"Consejo sobre la cartera: {error}."
    return salida


def _contexto_consejo(bloques: Mapping[str, str], posicion_: Mapping) -> str:
    """Los cuatro informes verbatim y, al final, la posición del usuario.

    El mismo bloque de informes que arma el debate (`debate._bloque_informes`),
    para que el consejo lea exactamente lo que leyó el debate y no una versión
    resumida que ya no es la del analista.
    """
    cabecera = f"POSICIÓN DEL USUARIO EN {str(posicion_.get('ticker') or '').strip()}"
    return "\n\n".join((
        debate._bloque_informes(bloques),
        cabecera,
        _texto_posicion(posicion_),
    ))


def _router_por_defecto(conn: sqlite3.Connection | None = None):
    """El router real, con `conn` para que el escalado quede registrado.

    ADR 006 §1 pide **registro obligatorio** del escalado, y ese registro es lo
    único que permite auditar después una salida de datos privados. Con el router
    sin `conn` la fila no se escribía y el escalado del consejo salía sin dejar
    rastro: el informe decía `escalado=1` y nada más.

    `core.config` se importa acá y no arriba para que este módulo se pueda
    importar sin cargar `.env`, que es lo que hace `config.cargar()`.
    """
    from core import config
    from core.router import Router

    return Router.desde_config(config.cargar(), conn=conn)


def _llamar_consejo(router: Any, salida: dict, peticion: Peticion, *,
                    escalado: Any = None) -> tuple[str, str, bool]:
    """Un pedido al router. Devuelve `(texto, error, respondio_el_proveedor)`.

    `respondio_el_proveedor` distingue un **rechazo** de una respuesta vacía: un
    rechazo es «no hay modelo local» y es lo único que justifica reintentar con
    escalado. Una respuesta vacía la dio un proveedor que sí estaba, y escalar
    por eso mandaría la posición afuera por un problema de `max_tokens`.

    El uso se suma **antes** de mirar si salió bien: un rechazo devuelve `Uso()`
    y sumar cero es correcto. Lo que no se hace nunca es estimar.
    """
    salida["uso"]["llamadas"] += 1
    try:
        resultado = router.enviar(peticion, escalado=escalado)
    except Exception as exc:  # noqa: BLE001 - nunca lanza: se devuelve el motivo
        return "", f"la llamada al router falló: {type(exc).__name__}: {exc}", False

    uso = getattr(resultado, "uso", None)
    salida["uso"]["entrada"] += int(getattr(uso, "prompt_tokens", 0) or 0)
    salida["uso"]["salida"] += int(getattr(uso, "completion_tokens", 0) or 0)

    if not getattr(resultado, "ok", False):
        motivo = str(getattr(resultado, "error", "") or "").strip()
        return "", f"el router rechazó el pedido: {motivo or 'sin motivo'}", False

    texto = str(getattr(resultado, "respuesta", "") or "").strip()
    if not texto:
        salida_tokens = int(getattr(uso, "completion_tokens", 0) or 0)
        aviso = (
            f" y los {salida_tokens} tokens de salida se fueron en razonamiento: "
            "subí max_tokens (M1c §4.1)"
            if salida_tokens
            else ""
        )
        return "", f"el proveedor devolvió una respuesta vacía{aviso}", True
    return texto, "", True


def consejo_cartera(informes: dict, posicion: dict, *, router=None,
                    escalar: bool = False, usar_respaldo: bool = False) -> dict:
    """El consejo sobre la posición del usuario, por el router y en español.

    `informes` son los cuatro informes de los analistas (texto o dict, se usan
    tal cual) y `posicion` es lo que devuelve `posicion()`. El pedido se declara
    **`private`**: lleva cantidades, coste y peso, que son datos del usuario.

    **El camino preferido es el local.** Si el modelo local contesta, no se
    escala nada, ni siquiera con `escalar=True`: el escalado es un plan B, no un
    fallback automático (L13).

    **Sin `escalar`, un rechazo no se escala.** El texto lleva el rechazo del
    router y dice que escalar es una decisión del usuario. Una llamada, no dos.

    **Con `escalar`, se reintenta una vez** con el mismo `Peticion` y
    `Escalado(modo="payload_completo", confirmar=True)`, que es el mecanismo del
    ADR 006 §1: por pedido, no persistente, con el payload visible y contado. Si
    el reintento sale, `escalado` es `True`; si tampoco, `escalado` es `False` y
    el error dice qué falló en cada intento.

    Nunca lanza. Devuelve siempre `texto`, `escalado`, `uso` (medido, sumando los
    dos intentos) y `error` (`""` en éxito).
    """
    salida = _consejo_vacio()

    try:
        if not isinstance(informes, Mapping):
            return _fallo_consejo(
                salida,
                f"'informes' tiene que ser un diccionario, y llegó "
                f"{type(informes).__name__}: no se hace ninguna llamada",
            )
        if not isinstance(posicion, Mapping):
            return _fallo_consejo(
                salida,
                f"'posicion' tiene que ser un diccionario, y llegó "
                f"{type(posicion).__name__}: no se hace ninguna llamada",
            )

        bloques = {
            clave: debate._render(informes.get(clave)) for clave in debate.ANALISTAS
        }
        if not any(bloques.values()):
            return _fallo_consejo(
                salida,
                "no hay ningún informe sobre el que aconsejar: los cuatro "
                "analistas llegaron vacíos y un consejo sin datos es una invención",
            )

        if router is None:
            router = _router_por_defecto()

        peticion = Peticion(
            pregunta=_PREGUNTA_CONSEJO,
            clasificacion=CLASIFICACION_CARTERA,
            contexto=_contexto_consejo(bloques, posicion),
            modelo=MODELO_CONSEJO,
            max_tokens=MAX_TOKENS_CONSEJO,
            timeout=TIMEOUT_CONSEJO,
        )

        texto, error, respondio = _llamar_consejo(router, salida, peticion)
        if not error:
            salida["texto"] = texto
            return salida

        if respondio:
            # El proveedor estaba y contestó vacío: no es «no hay local».
            return _fallo_consejo(
                salida, f"{error}. No se escala: el proveedor contestó, aunque vacío"
            )

        if not escalar:
            return _fallo_consejo(
                salida,
                f"{error}. Escalar el pedido a un proveedor externo es una "
                "decisión del usuario: no se hace por detrás",
            )

        esc = Escalado(modo="payload_completo", confirmar=True)
        texto, error_escalado, respondio_esc = _llamar_consejo(
            router,
            salida,
            peticion,
            escalado=esc,
        )
        if not error_escalado:
            salida["texto"] = texto
            salida["escalado"] = True
            return salida
        if usar_respaldo and not respondio_esc:
            res_fb = respaldo.enviar(router, peticion, escalado=esc)
            uso_fb = getattr(res_fb, "uso", None)
            salida["uso"]["llamadas"] += len(respaldo.CADENA)
            salida["uso"]["entrada"] += int(getattr(uso_fb, "prompt_tokens", 0) or 0)
            salida["uso"]["salida"] += int(getattr(uso_fb, "completion_tokens", 0) or 0)
            txt_fb = str(getattr(res_fb, "respuesta", "") or "").strip()
            if getattr(res_fb, "ok", False) and txt_fb:
                salida["texto"] = txt_fb
                salida["escalado"] = True
                return salida
        return _fallo_consejo(
            salida, f"{error}. El escalado tampoco sirvió: {error_escalado}"
        )
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        return _fallo_consejo(
            salida, f"el consejo falló: {type(exc).__name__}: {exc}"
        )


def _consejo(informes: dict, conn: sqlite3.Connection, ticker: str,
             router, escalar: bool) -> dict:
    """El consejo con la posición leída de la cartera, sin dejar escapar nada."""
    try:
        usar_respaldo = router is None and bool(escalar)
        if router is None:
            # Con `conn`: el escalado tiene que dejar fila en el registro.
            router = _router_por_defecto(conn)
        return consejo_cartera(
            informes,
            posicion(conn, ticker),
            router=router,
            escalar=escalar,
            usar_respaldo=usar_respaldo,
        )
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        return _fallo_consejo(
            _consejo_vacio(), f"el consejo falló: {type(exc).__name__}: {exc}"
        )


# --- Las etapas de un instrumento --------------------------------------------


def _correr_etapas(conn: sqlite3.Connection, ticker: str, clase: str | None,
                   hasta: str | None, *, instrumento: str = ""
                   ) -> tuple[dict, dict, list, int]:
    """Corre las etapas que la clase pide y devuelve los cuatro informes.

    **Es la única definición de qué etapas se corren y en qué orden.**
    `analizar()` la usa para un instrumento y `consejo_posiciones()` para cada
    posición de la cartera. Si estuviera escrita dos veces, el día que cambie el
    recorte de `evidencia_para()` uno de los dos caminos seguiría pidiendo la
    evidencia vieja, y el consejo de la cartera diría otra cosa que el informe.

    `instrumento` se pasa cuando ya se sabe con qué nombre está guardada la
    serie —una posición de la cartera lo trae— y entonces el técnico no tiene que
    buscar el mapeo. Vacío es el camino de `analizar()`, que sólo tiene el ticker.

    Devuelve `(informes, errores_etapa, errores, llamadas)`: los cuatro informes
    en el orden de `ANALISTAS`, el motivo por etapa, los mismos motivos como
    líneas `etapa: motivo` —que es como los lee el `error` del informe— y las
    peticiones de red que salieron de verdad.
    """
    esperadas = evidencia_para(clase)
    informes: dict[str, str] = {}
    errores_etapa: dict[str, str] = {}
    errores: list[str] = []
    llamadas = 0

    for clave, etapa, argumentos in (
        ("tecnico", _etapa_tecnico, (conn, ticker, instrumento)),
        ("fundamentales", _etapa_fundamentales, (ticker, hasta)),
        ("noticias", _etapa_noticias, (ticker,)),
        ("sentimiento", _etapa_sentimiento, (ticker,)),
    ):
        if clave not in esperadas:
            # No se pide, y la sección lo dice: vacío no es lo mismo que falló.
            informes[clave] = _texto_no_pedido(clave, str(clase))
            continue
        texto, error, de_red = _etapa(clave, etapa, *argumentos)
        informes[clave] = texto
        llamadas += de_red
        if error:
            errores_etapa[clave] = error
            errores.append(f"{clave}: {error}")

    return ({clave: informes[clave] for clave in ANALISTAS},
            errores_etapa, errores, llamadas)


# --- Lo que se usa desde fuera -----------------------------------------------


def analizar(ticker: str, *, conn: sqlite3.Connection, router=None,
             incluir_cartera: bool = False, escalar: bool = False,
             hasta: str | None = None, rondas: int = 1,
             clase: str | None = None) -> dict:
    """Corre el análisis completo y lo guarda. Devuelve el informe guardado.

    `ticker` es el símbolo público (`AAPL`), no el nombre del instrumento en la
    cartera. `conn` es la conexión; `router` se inyecta para probar sin red y por
    defecto el debate construye el real; `hasta` es la fecha de análisis (ISO) y
    `rondas` cuántos intercambios del debate.

    `clase` decide **qué evidencia se pide**, y por defecto es `None`: las cuatro
    etapas, exactamente como antes de que existiera el parámetro. Pasarla es
    optar por el recorte de `evidencia_para()` —un fondo no pide cuentas de la
    SEC ni StockTwits— y la sección que no se pidió queda escrita con su motivo,
    no en blanco. El camino de un solo instrumento no cambia si nadie pasa la
    clase.

    `incluir_cartera` es el interruptor de la posición, y por defecto está
    apagado: sin él el módulo es de sólo datos públicos y **no se lee la
    cartera**. Encendido agrega la sección `consejo`, que lleva la posición del
    usuario y por eso se clasifica `private` (L13). `escalar` sólo tiene efecto
    con el consejo pedido: autoriza **un** reintento explícito del pedido al
    proveedor externo si el local no está. Apagar `incluir_cartera` devuelve el
    módulo a sólo datos públicos sin cambiar una línea más.

    Nunca lanza. Si el guardado falla, `id` es `None` y `error` dice por qué: no
    hay un informe que devolver, y presentar uno sin id sería mentir.
    """
    creado = datetime.now(timezone.utc).isoformat(timespec="seconds")
    fecha, aviso = _fecha_de_analisis(hasta)
    limpio = ticker.strip().upper() if isinstance(ticker, str) else ""
    if not limpio:
        return _forma(
            None, "", fecha, creado,
            error="no se pidió ningún ticker: no hay nada que analizar",
        )

    errores: list[str] = [aviso] if aviso else []
    # Las mismas etapas que corre `consejo_posiciones()`: una sola definición.
    informes, errores_etapa, errores_de_etapa, llamadas_red = _correr_etapas(
        conn, limpio, clase, hasta if not aviso else None
    )
    errores.extend(errores_de_etapa)
    esperadas = evidencia_para(clase)
    # En qué etapas se apoya el rating. Se calcula con lo que pasó de verdad: las
    # que corrieron y las que fallaron con su motivo. Vacío si no faltó ninguna.
    apoyo = _apoyo(esperadas, errores_etapa)
    textos: dict[str, str] = dict(informes)

    if esperadas and len(errores_etapa) == len(esperadas):
        # Cuatro mensajes de error no son un informe: un debate sobre ellos
        # produce un rating sin nada detrás, que es la invención de L7.
        resultado = _debate_vacio(
            "no se pidió el debate: los cuatro analistas fallaron, así que no "
            "hay nada que debatir"
        )
    else:
        resultado = _debate(informes, router, rondas)
    if resultado.get("error"):
        errores.append(f"debate: {resultado['error']}")

    textos_debate = {clave: str(resultado.get(clave) or "") for clave in DEBATE}
    textos.update(textos_debate)
    textos["auditoria_cifras"], textos["auditoria_citas"] = _auditar(
        textos_debate, informes
    )

    uso = resultado.get("uso") or {}
    tokens_entrada = int(uso.get("entrada") or 0)
    tokens_salida = int(uso.get("salida") or 0)
    llamadas = llamadas_red + int(uso.get("llamadas") or 0)

    # El consejo sobre la cartera es lo único que puede llevar datos `private`, y
    # por eso no se corre salvo que se pida. Es el único sitio de `analizar` que
    # lee la cartera: `_consejo` llama a `posicion()`.
    cartera_incluida = bool(incluir_cartera)
    escalado = False
    if cartera_incluida:
        consejo = _consejo(informes, conn, limpio, router, escalar)
        textos["consejo"] = str(consejo.get("texto") or "")
        escalado = bool(consejo.get("escalado"))
        uso_consejo = consejo.get("uso") or {}
        tokens_entrada += int(uso_consejo.get("entrada") or 0)
        tokens_salida += int(uso_consejo.get("salida") or 0)
        llamadas += int(uso_consejo.get("llamadas") or 0)
        if consejo.get("error"):
            errores.append(f"consejo: {consejo['error']}")
    else:
        textos["consejo"] = ""

    datos = {
        "ticker": limpio,
        "fecha": fecha,
        "creado": creado,
        "rating": str(resultado.get("rating") or ""),
        "proveedor": str(resultado.get("proveedor") or ""),
        "modelo": str(resultado.get("modelo") or ""),
        "tokens_entrada": tokens_entrada,
        "tokens_salida": tokens_salida,
        "llamadas": llamadas,
        "error": "; ".join(errores),
        "cartera_incluida": cartera_incluida,
        "escalado": escalado,
        "apoyo": apoyo,
        "secciones": {clave: textos.get(clave, "") for clave in SECCIONES},
    }

    try:
        informe_id = guardar(conn, datos)
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        return _forma(
            None, limpio, fecha, creado,
            rating=datos["rating"], proveedor=datos["proveedor"],
            modelo=datos["modelo"], tokens_entrada=datos["tokens_entrada"],
            tokens_salida=datos["tokens_salida"], llamadas=datos["llamadas"],
            cartera_incluida=datos["cartera_incluida"],
            escalado=datos["escalado"], apoyo=datos["apoyo"],
            error=(
                f"{datos['error']}; " if datos["error"] else ""
            ) + f"no se pudo guardar el informe: {type(exc).__name__}: {exc}",
            secciones=datos["secciones"],
        )

    return _forma(informe_id, **datos)


def guardar(conn: sqlite3.Connection, datos: dict) -> int:
    """Guarda un informe y todas sus secciones, y devuelve su id.

    `datos` es lo que devuelve `analizar()`. Las secciones que falten se guardan
    vacías —una etapa que no dejó texto es información— y una sección que no esté
    en `SECCIONES` se rechaza: la lista es cerrada.

    **No es idempotente por naturaleza**: dos corridas del análisis son dos
    informes, igual que dos extracciones del Reader son dos documentos. La spec
    no define una clave natural y no se inventa una.
    """
    if not isinstance(datos, dict):
        raise ErrorTrading(
            f"un informe tiene que ser un diccionario, y llegó {type(datos).__name__}"
        )

    secciones = datos.get("secciones") or {}
    if not isinstance(secciones, dict):
        raise ErrorTrading(
            f"'secciones' tiene que ser un diccionario, y llegó "
            f"{type(secciones).__name__}"
        )
    desconocidas = sorted(set(secciones) - set(SECCIONES))
    if desconocidas:
        raise ErrorTrading(
            f"secciones desconocidas: {', '.join(desconocidas)}. "
            f"Las secciones son {', '.join(SECCIONES)}"
        )

    # Una base creada antes del consejo no tiene las columnas nuevas.
    _asegurar_columnas_nuevas(conn)

    # SAVEPOINT y no BEGIN: vale igual si la conexión ya está en una transacción
    # (los tests comparten una en memoria) o si va en autocommit (la app), y así
    # un fallo a medio escribir no deja un informe sin secciones.
    conn.execute("SAVEPOINT trading_guardar")
    try:
        cursor = conn.execute(
            "INSERT INTO trading_informe "
            "(ticker, fecha, creado, rating, proveedor, modelo, "
            " tokens_entrada, tokens_salida, llamadas, error, "
            " cartera_incluida, escalado, apoyo) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                str(datos.get("ticker") or ""),
                str(datos.get("fecha") or ""),
                str(datos.get("creado") or ""),
                str(datos.get("rating") or ""),
                str(datos.get("proveedor") or ""),
                str(datos.get("modelo") or ""),
                int(datos.get("tokens_entrada") or 0),
                int(datos.get("tokens_salida") or 0),
                int(datos.get("llamadas") or 0),
                str(datos.get("error") or ""),
                1 if datos.get("cartera_incluida") else 0,
                1 if datos.get("escalado") else 0,
                str(datos.get("apoyo") or ""),
            ),
        )
        informe_id = int(cursor.lastrowid)
        conn.executemany(
            "INSERT INTO trading_seccion (informe_id, seccion, texto) "
            "VALUES (?,?,?)",
            [
                (informe_id, seccion, str(secciones.get(seccion) or ""))
                for seccion in SECCIONES
            ],
        )
    except Exception:
        conn.execute("ROLLBACK TO trading_guardar")
        conn.execute("RELEASE trading_guardar")
        raise
    conn.execute("RELEASE trading_guardar")
    return informe_id


def _secciones(conn: sqlite3.Connection, informe_id: int) -> dict[str, str]:
    """Las secciones de un informe, en el orden de `SECCIONES`.

    Las que falten vuelven vacías: la forma es siempre la misma, y así la
    pantalla no tiene que preguntar qué se guardó.
    """
    guardadas = {
        fila[0]: fila[1]
        for fila in conn.execute(
            "SELECT seccion, texto FROM trading_seccion WHERE informe_id = ?",
            (informe_id,),
        )
    }
    return {seccion: guardadas.get(seccion, "") for seccion in SECCIONES}


# --- Las dos lecturas de un ticker -------------------------------------------
#
# Un mismo ticker se analiza por dos caminos que no se hablan: el informe de un
# instrumento, con un `rating` de cinco niveles, y el consejo por posición, con
# un `veredicto` de tres palabras. Las dos tablas guardan `creado` (ISO con hora
# y zona), así que la antigüedad se compara de verdad. Lo que se muestra son las
# dos, sin elegir, sin promediar y sin traducir: la de fecha posterior vale hoy y
# la otra está desfasada, con su fecha y el motivo. Si falta una de las dos, no
# hay nada que decir.


def _instante(creado: Any) -> datetime | None:
    """El `creado` como instante comparable, o `None` si no consta.

    No se inventa una fecha: un texto vacío, uno que no es ISO o uno sin zona no
    se completan con el reloj de quien mira. Si no se puede leer, no consta.
    """
    texto = str(creado or "").strip()
    if not texto:
        return None
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None


def _comparar(a: datetime | None, b: datetime | None) -> int | None:
    """-1, 0 o 1 según cuál es posterior; `None` si no se pueden comparar.

    Un instante con zona y otro sin ella no se comparan: `datetime` levanta y
    suponer la zona sería inventar la fecha que se acaba de decir que no consta.
    """
    if a is None or b is None:
        return None
    if (a.tzinfo is None) != (b.tzinfo is None):
        return None
    if a == b:
        return 0
    return 1 if a > b else -1


def _lado_informe(informe: Mapping) -> dict:
    """El informe como una de las dos lecturas, con su fecha tal cual."""
    fecha = str(informe.get("creado") or "")
    return {
        "tipo": "informe",
        "palabra": str(informe.get("rating") or ""),
        "fecha": fecha,
        "fecha_consta": _instante(fecha) is not None,
        "ticker": str(informe.get("ticker") or ""),
        "id": informe.get("id"),
    }


def _lado_consejo(consejo: Mapping) -> dict:
    """El consejo como la otra lectura, con la fecha de su corrida."""
    fecha = str(consejo.get("creado") or "")
    return {
        "tipo": "consejo",
        "palabra": str(consejo.get("veredicto") or ""),
        "fecha": fecha,
        "fecha_consta": _instante(fecha) is not None,
        "ticker": str(consejo.get("ticker") or ""),
        "instrumento": str(consejo.get("instrumento") or ""),
        "consejo_id": consejo.get("consejo_id"),
    }


def _contradiccion(informe: Mapping | None,
                   consejo: Mapping | None) -> dict | None:
    """Las dos lecturas de un ticker, con cuál vale hoy. `None` si falta una.

    **No se elige, no se promedia y no se traduce.** Son cinco niveles y tres
    palabras a propósito: pasar «Sobreponderar» a «comprar» inventaría el matiz.
    Lo único que se decide es la antigüedad, y con el `creado` completo: dos
    lecturas del mismo día se ordenan por la hora que traen, y si no traen una
    fecha legible no se declara un ganador.
    """
    if not informe or not consejo:
        return None
    if not str(informe.get("rating") or "").strip():
        return None
    if not str(consejo.get("veredicto") or "").strip():
        return None

    lado_informe = _lado_informe(informe)
    lado_consejo = _lado_consejo(consejo)
    orden = _comparar(
        _instante(lado_informe["fecha"]), _instante(lado_consejo["fecha"])
    )

    vigente = desfasada = ""
    if orden is None:
        nota = ("No consta la fecha de las dos, así que no se puede decir cuál "
                "es la más reciente.")
    elif orden == 0:
        nota = ("Las dos son del mismo momento; ninguna es más reciente que la "
                "otra.")
    elif orden > 0:
        vigente, desfasada = "informe", "consejo"
        nota = ("El informe es posterior. La información cambió desde entonces: "
                "el consejo está desfasado.")
    else:
        vigente, desfasada = "consejo", "informe"
        nota = ("El consejo es posterior. La información cambió desde entonces: "
                "el informe está desfasado.")

    return {
        "ticker": lado_informe["ticker"] or lado_consejo["ticker"],
        "informe": lado_informe,
        "consejo": lado_consejo,
        "vigente": vigente,
        "desfasada": desfasada,
        "nota": nota,
    }


def _consejo_para_informe(conn: sqlite3.Connection,
                          informe: Mapping) -> dict | None:
    """El último veredicto guardado para el ticker del informe, si lo hay.

    Se busca por el ticker, que es lo único que comparten las dos tablas. Una
    posición sin veredicto no cuenta como lectura: no hay nada que contrastar.
    """
    ticker = str(informe.get("ticker") or "").strip()
    if not ticker:
        return None
    try:
        fila = conn.execute(
            "SELECT v.veredicto, v.instrumento, v.ticker, v.consejo_id, c.creado "
            "FROM trading_consejo_veredicto v "
            "JOIN trading_consejo c ON c.id = v.consejo_id "
            "WHERE v.ticker = ? AND TRIM(v.veredicto) <> '' "
            "ORDER BY c.id DESC LIMIT 1",
            (ticker,),
        ).fetchone()
    except sqlite3.Error:
        return None
    if not fila:
        return None
    return {
        "veredicto": str(fila[0]),
        "instrumento": str(fila[1]),
        "ticker": str(fila[2]),
        "consejo_id": fila[3],
        "creado": str(fila[4]),
    }


def _informes_por_ticker(conn: sqlite3.Connection) -> dict[str, dict]:
    """El último informe de cada ticker, por `creado` y luego por id.

    Una sola consulta para toda la cartera: pedir el informe de cada posición en
    su propia consulta sería releer la misma tabla treinta y dos veces.
    """
    try:
        _asegurar_columnas_nuevas(conn)
        filas = conn.execute(
            f"SELECT {', '.join(COLUMNAS)} FROM trading_informe "
            "ORDER BY creado DESC, id DESC"
        ).fetchall()
    except sqlite3.Error:
        return {}
    ultimos: dict[str, dict] = {}
    for fila in filas:
        datos = dict(zip(COLUMNAS, fila))
        ticker = str(datos.get("ticker") or "").strip()
        if ticker and ticker not in ultimos:
            ultimos[ticker] = datos
    return ultimos


def informe(conn: sqlite3.Connection, informe_id: int) -> dict:
    """Un informe con sus secciones. Falla si el id no existe.

    Levanta `ErrorTrading` (un `ValueError`) en vez de devolver un informe vacío:
    quien pinta la pantalla tiene que decir que no está, no inventarlo.
    """
    _asegurar_columnas_nuevas(conn)
    filas = conn.execute(
        f"SELECT {', '.join(COLUMNAS)} FROM trading_informe WHERE id = ?",
        (informe_id,),
    ).fetchall()
    if not filas:
        raise ErrorTrading(f"no hay ningún informe con id {informe_id}")

    datos = dict(zip(COLUMNAS, filas[0]))
    forma = _forma(
        datos["id"], datos["ticker"], datos["fecha"], datos["creado"],
        rating=datos["rating"], proveedor=datos["proveedor"],
        modelo=datos["modelo"], tokens_entrada=datos["tokens_entrada"],
        tokens_salida=datos["tokens_salida"], llamadas=datos["llamadas"],
        error=datos["error"],
        cartera_incluida=datos["cartera_incluida"],
        escalado=datos["escalado"], apoyo=datos["apoyo"],
        secciones=_secciones(conn, datos["id"]),
    )
    forma["contradiccion"] = _contradiccion(
        forma, _consejo_para_informe(conn, forma)
    )
    return forma


def informes(conn: sqlite3.Connection) -> list[dict]:
    """Los informes guardados, el más nuevo primero, sin sus secciones.

    Es la lista para la pantalla: traer las secciones de cada informe para
    pintar un índice sería trabajo que nadie lee.
    """
    _asegurar_columnas_nuevas(conn)
    return [
        _forma(
            fila[0], fila[1], fila[2], fila[3], rating=fila[4],
            proveedor=fila[5], modelo=fila[6], tokens_entrada=fila[7],
            tokens_salida=fila[8], llamadas=fila[9], error=fila[10],
            cartera_incluida=fila[11], escalado=fila[12], apoyo=fila[13],
        )
        for fila in conn.execute(
            f"SELECT {', '.join(COLUMNAS)} FROM trading_informe "
            "ORDER BY creado DESC, id DESC"
        )
    ]


# --- El consejo sobre la cartera entera --------------------------------------


def _consejo_posiciones_vacio() -> dict:
    """La forma que devuelve `consejo_posiciones()`, siempre la misma.

    Es el único sitio que la construye, igual que `_forma()` para el informe: si
    la pantalla de T8 recibe siempre las mismas claves, no tiene que preguntar de
    dónde vino el dict ni qué campos existen cuando algo falla.
    """
    return {
        "posiciones": [],
        "resumen": _resumen_vacio(),
        "proveedor": "",
        "modelo": "",
        "uso": {"entrada": 0, "salida": 0, "llamadas": 0},
        "llamadas_red": 0,
        "error": "",
    }


def _resumen_vacio() -> dict:
    """El resumen en ceros, con las tres palabras de S1 siempre presentes.

    `comprar`, `mantener` y `vender` valen 0 y no desaparecen: una palabra que
    falta se lee como «no se contó», y una que vale 0 dice la verdad.
    """
    return {
        "total": 0,
        # S4: cuántas de las entradas son referencias de mercado y no posiciones.
        "referencias": 0,
        "analizables": 0,
        "sin_analizar": 0,
        "con_veredicto": 0,
        "sin_veredicto": 0,
        "por_veredicto": {veredicto: 0 for veredicto in debate.VEREDICTOS},
        "respaldados": 0,
        "sin_respaldo": 0,
        "sin_auditar": 0,
        "concentracion": {"instrumento": "", "ticker": "", "peso": None},
        "monedas": [],
    }


def _clave_de_lote(fila: Mapping) -> str:
    """El nombre con el que el lote conoce a una posición: su ticker, o su ISIN.

    Un fondo no está mapeado a ningún ticker y su NAV se guarda bajo el ISIN
    (L9): la clave es el nombre con el que la serie existe, que es el mismo que
    el modelo ve en el rótulo de su bloque y el mismo que devuelve la auditoría.
    Se normaliza a mayúsculas porque `debate_lote()` y `auditar_lote()` lo hacen:
    dos formas de la misma clave serían dos entradas para el mismo instrumento.
    """
    return str(fila.get("ticker") or fila.get("instrumento") or "").strip().upper()


def _debatir_lote(
    lotes: Mapping,
    router: Any,
    rondas: int,
    *,
    contexto_cartera: str = "",
    contexto_memoria: str = "",
    escalado: Any = None,
) -> tuple[dict, str]:
    """El debate por lotes, sin dejar escapar una excepción.

    `debate_lote()` no lanza por contrato; esto cubre el día que deje de
    cumplirlo. Devuelve la forma vacía para que las posiciones vuelvan sin
    veredicto y con su motivo, en vez de perderse el resultado entero.
    """
    try:
        kwargs = {
            "router": router,
            "rondas": rondas,
            "contexto_cartera": contexto_cartera,
            "escalado": escalado,
        }
        if contexto_memoria:
            kwargs["contexto_memoria"] = contexto_memoria
        resultado = debate.debate_lote(lotes, **kwargs)
        # El error del debate viaja: un lote que no pudo debatirse no es un lote
        # que salió bien, y el resumen no puede decir que todo está en orden.
        return resultado, str(resultado.get("error") or "")
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        return debate._vacio_lote(), (
            f"el debate por lotes falló: {type(exc).__name__}: {exc}"
        )


def _auditar_el_lote(lotes: Mapping, resultado: Mapping) -> tuple[dict, str]:
    """La auditoría del lote, sin dejar escapar una excepción.

    `auditar_lote()` tampoco lanza por contrato. Si lo hiciera, los veredictos
    vuelven sin respaldo —que es la verdad: no se auditaron— y el motivo queda
    escrito, en vez de que un fallo de la auditoría se lleve puesto el consejo.
    """
    try:
        return auditar_lote(lotes, resultado), ""
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        return _auditoria_vacia_lote(), (
            f"la auditoría del lote falló: {type(exc).__name__}: {exc}"
        )


def _entrada_de_posicion(fila: Mapping, auditoria: Mapping,
                         sin_lote: Mapping[str, str]) -> dict:
    """Una posición con su veredicto, o con el motivo de que no lo tenga.

    **`motivo` es siempre el porqué que se le muestra al usuario**: el del
    veredicto cuando lo hay y, cuando no, el de la clasificación, el de no
    haberse debatido o el de la auditoría. Un veredicto sin motivo no se puede
    leer, y una posición sin veredicto y sin motivo es «no se pudo» sin decir por
    qué, que es exactamente lo que este proyecto no hace.

    **`error` guarda el detalle técnico** y queda vacío cuando las dos auditorías
    corrieron. `respaldado` en `False` **no es un error**: es un veredicto cuyas
    cifras o citas no están en **sus** informes (T5). La insignia la pinta la
    pantalla; acá se dice.

    Las cifras de la posición salen tal cual de `posiciones()`: no se recalculan
    acá, porque el peso y el valor son las reglas del dinero del módulo Cartera y
    una segunda versión se separaría de la primera.
    """
    entrada = {
        "instrumento": str(fila.get("instrumento") or ""),
        "ticker": str(fila.get("ticker") or ""),
        "clase": str(fila.get("clase") or ""),
        "clase_analisis": str(fila.get("clase_analisis") or ""),
        # S4: una referencia de mercado no es una posición de la cartera.
        "referencia": bool(fila.get("referencia")),
        "analizable": bool(fila.get("analizable")),
        "cantidad": fila.get("cantidad"),
        "coste_medio": fila.get("coste_medio"),
        "valor": fila.get("valor"),
        "moneda": str(fila.get("moneda") or ""),
        "peso": fila.get("peso"),
        "veredicto": "",
        "motivo": "",
        "auditado": False,
        "respaldado": False,
        "auditoria_cifras": "",
        "auditoria_citas": "",
        "error": "",
    }

    if not entrada["analizable"]:
        # Ni veredicto ni un hueco: la clase se dice y el motivo también.
        entrada["motivo"] = str(fila.get("motivo") or "")
        return entrada

    fuera = sin_lote.get(entrada["instrumento"])
    if fuera:
        entrada["motivo"] = fuera
        return entrada

    clave = _clave_de_lote(fila)
    auditada = (auditoria.get("auditorias") or {}).get(clave)
    if auditada is None:
        # La auditoría no devolvió esta clave: no se da por respaldada.
        auditada = _sin_auditar(
            clave,
            f"la auditoría no devolvió la entrada de {clave}: un veredicto sin "
            "auditoría no se da por respaldado",
        )

    entrada["veredicto"] = str(auditada.get("veredicto") or "")
    entrada["motivo"] = str(auditada.get("motivo") or auditada.get("error") or "")
    entrada["auditado"] = bool(auditada.get("auditado"))
    entrada["respaldado"] = bool(auditada.get("respaldado"))
    entrada["auditoria_cifras"] = str(auditada.get("auditoria_cifras") or "")
    entrada["auditoria_citas"] = str(auditada.get("auditoria_citas") or "")
    entrada["error"] = str(auditada.get("error") or "")
    return entrada


def _concentracion(entradas: list[Mapping]) -> dict:
    """La posición más pesada y su peso. Sin pesos no se inventa un 100 %.

    El desempate es por el nombre del instrumento y no por el orden de la
    cartera: dos corridas sobre la misma cartera tienen que decir lo mismo.
    """
    con_peso = [entrada for entrada in entradas if entrada.get("peso") is not None]
    if not con_peso:
        return {"instrumento": "", "ticker": "", "peso": None}
    mayor = min(
        con_peso,
        key=lambda entrada: (
            -entrada["peso"], str(entrada.get("instrumento") or "").lower()
        ),
    )
    return {
        "instrumento": str(mayor.get("instrumento") or ""),
        "ticker": str(mayor.get("ticker") or ""),
        "peso": mayor["peso"],
    }


def _monedas(entradas: list[Mapping]) -> list[dict]:
    """Cuánto hay en cada moneda, sin sumar monedas distintas.

    El valor de cada moneda suma **sólo** las posiciones de esa moneda, y su peso
    es la suma de los pesos, que ya vienen medidos sobre el total en euros. Sumar
    los valores de dos monedas sin tipo de cambio daría un número plausible y
    falso, así que no hay un total: cada moneda se informa por separado.

    Una moneda con una posición sin valor o sin peso queda con `valor` o `peso`
    en `None`. La suma parcial se leería como el total de esa moneda, y no lo es:
    falta una posición que no se pudo valorar.

    El orden es alfabético por moneda, no por tamaño: dos corridas sobre la misma
    cartera tienen que devolver la misma lista.
    """
    por_moneda: dict[str, dict] = {}
    for entrada in entradas:
        moneda = str(entrada.get("moneda") or "")
        acumulado = por_moneda.setdefault(moneda, {
            "moneda": moneda,
            "posiciones": 0,
            "valor": Decimal("0"),
            "peso": Decimal("0"),
            "sin_valor": False,
            "sin_peso": False,
        })
        acumulado["posiciones"] += 1
        valor = entrada.get("valor")
        if valor is None:
            acumulado["sin_valor"] = True
        else:
            acumulado["valor"] += valor
        peso = entrada.get("peso")
        if peso is None:
            acumulado["sin_peso"] = True
        else:
            acumulado["peso"] += peso

    return [
        {
            "moneda": acumulado["moneda"],
            "posiciones": acumulado["posiciones"],
            "valor": None if acumulado["sin_valor"] else acumulado["valor"],
            "peso": None if acumulado["sin_peso"] else acumulado["peso"],
        }
        for _, acumulado in sorted(por_moneda.items())
    ]


def _resumen(entradas: list[Mapping]) -> dict:
    """Las cuentas de la cartera, en Python y sin pedirle nada a un modelo.

    **Por qué aritmética y no otra llamada.** La concentración, la moneda y
    cuántas posiciones cayeron en cada veredicto ya se saben: son cuentas sobre
    datos que están en la mano. Pedirle a un modelo que las resuma sería un
    segundo lugar donde inventar, y encima uno que puede contradecir las cifras
    que él mismo acaba de dar.

    `total` cierra con `sin_analizar + sin_veredicto + con_veredicto`: una
    posición está en una y sólo una de las tres, y esa suma es lo que permite
    verificar el resumen de un vistazo en vez de creerle a un texto.

    `respaldados`, `sin_respaldo` y `sin_auditar` cuentan **veredictos**, no
    posiciones: una posición sin veredicto no está «sin auditar», está sin
    veredicto, y mezclarlas diría que la auditoría falló donde no había nada que
    auditar.

    **Las referencias de mercado no son posiciones (S4).** BTC-USD y ETH-USD
    entran al análisis porque el usuario lo pidió, pero no son dinero suyo: no
    suman al total, ni a las palabras, ni a la concentración, ni a las monedas.
    `referencias` dice cuántas entraron, para que la pantalla pueda nombrarlas sin
    contarlas como cartera.
    """
    resumen = _resumen_vacio()
    reales = [entrada for entrada in entradas if not entrada.get("referencia")]
    resumen["total"] = len(reales)
    resumen["referencias"] = len(entradas) - len(reales)

    for entrada in reales:
        if not entrada.get("analizable"):
            resumen["sin_analizar"] += 1
            continue
        resumen["analizables"] += 1
        veredicto = str(entrada.get("veredicto") or "")
        if veredicto not in resumen["por_veredicto"]:
            resumen["sin_veredicto"] += 1
            continue
        resumen["por_veredicto"][veredicto] += 1
        if entrada.get("respaldado"):
            resumen["respaldados"] += 1
        elif entrada.get("auditado"):
            resumen["sin_respaldo"] += 1
        else:
            resumen["sin_auditar"] += 1

    resumen["con_veredicto"] = sum(resumen["por_veredicto"].values())
    resumen["concentracion"] = _concentracion(reales)
    resumen["monedas"] = _monedas(reales)
    return resumen


def _ya_esta(filas: list[Mapping], ticker: str) -> bool:
    """Si esa referencia ya es una fila de la cartera, por ticker o por nombre.

    La comparación es sin mayúsculas: `btc-usd` y `BTC-USD` son el mismo
    instrumento, y una referencia duplicada serían dos filas para lo mismo.
    """
    objetivo = ticker.strip().upper()
    for fila in filas:
        if str(fila.get("ticker") or "").strip().upper() == objetivo:
            return True
        if str(fila.get("instrumento") or "").strip().upper() == objetivo:
            return True
    return False


def _fila_de_referencia(ticker: str, cierres: int) -> dict:
    """Una referencia de mercado con la forma de una fila de `posiciones()`.

    **No es una posición.** No tiene cantidad, ni coste, ni valor, ni peso: no es
    dinero del usuario, es un instrumento que se analiza porque lo pidió.
    `referencia` es lo que `_resumen()` y la pantalla leen para no contarla como
    cartera.

    **Se clasifica como una posición**, con la misma función y la misma serie: una
    referencia sin serie vuelve sin analizar y con su motivo, igual que una
    posición. Inventarle un `analizable` sería prometer un veredicto que no hay.
    """
    clasificada = clasificar("cripto", ticker, cierres)
    return {
        "instrumento": ticker,
        "clase": clasificada["clase"],
        "clase_analisis": (
            clasificada["clase"] if clasificada["analizable"] else CLASE_SIN_SERIE
        ),
        "analizable": clasificada["analizable"],
        "motivo": clasificada["motivo"],
        "clase_cartera": "cripto",
        "ticker": ticker,
        "cantidad": None,
        "coste_medio": None,
        "valor": None,
        "moneda": "USD",
        "peso": None,
        "cierres": cierres,
        "referencia": True,
    }


def _es_referencia_guardada(posicion: Mapping) -> bool:
    """Si una fila guardada es una referencia de mercado (S4).

    La corrida no guarda la marca `referencia` —la tabla de veredictos no tiene
    esa columna y agregarla obligaría a migrar la base—, así que se deriva de lo
    que sí guardó: una referencia tiene el ticker como instrumento. Una posición
    real lleva el nombre que el usuario le puso en Cartera; si se llamara igual
    que su ticker, la distingue `separar_referencias()` con la cartera en la mano.
    """
    ticker = str(posicion.get("ticker") or "").strip().upper()
    instrumento = str(posicion.get("instrumento") or "").strip().upper()
    return ticker in _referencias_de_mercado() and instrumento == ticker


def separar_referencias(posiciones: list[Mapping],
                        en_cartera: object) -> tuple[list[dict], list[dict]]:
    """Las posiciones de la cartera y, aparte, las referencias de mercado (S4).

    **La pantalla no cuenta las referencias como posiciones.** El mapa, la
    cabecera y el reparto son la foto de la cartera, y una referencia no es dinero
    del usuario: si entrara ahí, el total diría dos posiciones de más.

    `en_cartera` son los nombres de las posiciones de hoy, o `None` si la cartera
    no se pudo leer. Con la lista en la mano, una referencia es la que tiene la
    firma de `_es_referencia_guardada()` **y** no está en la cartera: si el usuario
    tiene BTC-USD como posición, manda la posición.
    """
    vivas = None if en_cartera is None else {str(nombre) for nombre in en_cartera}
    reales: list[dict] = []
    referencias: list[dict] = []
    for posicion in posiciones:
        fila = dict(posicion)
        es_referencia = _es_referencia_guardada(fila) and (
            vivas is None or str(fila.get("instrumento") or "") not in vivas
        )
        fila["referencia"] = es_referencia
        (referencias if es_referencia else reales).append(fila)
    return reales, referencias


def _contexto_cartera_lote(filas: list[dict]) -> str:
    """Resume las posiciones reales de la cartera para el debate por lotes (Q14)."""
    bloques = []
    for fila in filas:
        if fila.get("referencia") or fila.get("cantidad") is None:
            continue
        nombre = str(fila.get("instrumento") or "").strip()
        ticker = str(fila.get("ticker") or "").strip()
        cab = f"POSICIÓN EN {ticker or nombre}"
        bloques.append(f"{cab}\n{_texto_posicion({**fila, 'tiene': True})}")
    if not bloques:
        return ""
    return "CARTERA REAL DEL USUARIO (Q14):\n\n" + "\n\n".join(bloques)


def consejo_posiciones(conn: sqlite3.Connection, *, router=None,
                       rondas: int = 1, hasta: str | None = None,
                       incluir_cartera: bool = False) -> dict:
    """El consejo de la cartera entera: un veredicto por posición y el resumen.

    **Por qué esta firma.** `conn` es obligatoria por dos razones y las dos son
    de datos: la cartera se lee de la base, y el router se construye **con** ella
    para que un escalado deje su fila en `router_tool_call_log` (ADR 006 §1). Un
    escalado sin registro es una salida de datos que después nadie puede
    auditar. `router` se inyecta para probar sin red, `rondas` es el del debate
    por lotes y `hasta` la fecha de los fundamentales, igual que en `analizar()`.

    **No hay `escalar`.** Lo que se debate acá son datos públicos (S1): no hay
    posición adentro del prompt, así que no hay nada que autorizar. El escalado
    es la decisión explícita que `consejo_cartera()` pide por la posición del
    usuario (L13), y una cartera no se escala por detrás.

    **Compone T2-T5, no los reescribe.** `posiciones()` da la cartera ya
    clasificada, `evidencia_para()` decide qué etapas pide cada clase,
    `_correr_etapas()` las corre —las mismas de `analizar()`—, `debate_lote()`
    produce un veredicto por instrumento en una llamada por etapa y
    `auditar_lote()` audita cada veredicto contra **sus** informes. Si alguna de
    esas cuatro se reimplementara acá, el consejo de la cartera empezaría a decir
    otra cosa que el informe de un instrumento, y sería la segunda.

    **Una posición que no se puede analizar no se tira ni se le inventa un
    veredicto.** Vuelve con `veredicto` en `""` y su motivo: «serie insuficiente:
    1 de 20 cierres» para una clase que todavía no tiene ventana, «es una
    posición declarada» para el efectivo. El resumen las cuenta en
    `sin_analizar` y el total las incluye: son la cartera del usuario, y
    esconderlas sería mentir sobre lo que se analizó.

    **Los fondos y lo gestionado no entran (S4).** No se les pide ninguna etapa
    al modelo ni se cuentan en el resumen: el debate no les va a decir nada, y
    una posición que no se analiza no es una posición sin veredicto. La cartera
    los sigue teniendo, y la composición de la pantalla los cuenta.

    **BTC y ETH entran siempre, y no son posición (S4).** Las dos referencias de
    `REFERENCIAS_DE_MERCADO` —declaradas en `modules.markets.service`— se agregan
    después del filtro de S4, con la forma de una fila de `posiciones()` pero sin
    cantidad, coste, valor ni peso, y con `referencia` en `True`. Si el usuario ya tiene esa cripto como posición, manda
    la posición y la referencia no se duplica. El resumen las cuenta aparte y no
    las suma al total: no son dinero del usuario.

    **Lo que no se manda al modelo.** Una posición cuyas etapas esperadas
    fallaron **todas** no entra al lote: sus «sin datos» sólo le darían al modelo
    la oportunidad de rellenar el hueco (L7, L10). Vuelve sin veredicto, con el
    motivo de sus etapas. Las que fallaron en parte sí se debaten, con lo que
    hay, que es lo que hace `analizar()`.

    **La clave del lote es el ticker o, si no hay, el instrumento.** Si dos
    posiciones cayeran en la misma clave, la segunda no entra al lote y se
    informa con su motivo: un veredicto por clave no se puede atribuir a dos
    instrumentos, y elegir una sería darle el consejo de una a la otra.

    Devuelve `posiciones` (una entrada por posición, en el orden de la cartera),
    `resumen`, `proveedor` y `modelo` (los del debate), `uso` (el medido del
    router), `llamadas_red` (las peticiones a las fuentes) y `error` (`""` en
    éxito).

    **Nunca lanza.** Una cartera ilegible vuelve con la lista vacía y su `error`;
    un debate que falla deja a todas las posiciones sin veredicto y su `error`;
    una auditoría que falla deja los veredictos sin respaldo y el suyo. El resto
    del resultado vuelve igual.
    """
    salida = _consejo_posiciones_vacio()
    errores: list[str] = []

    try:
        _, aviso = _fecha_de_analisis(hasta)
        if aviso:
            errores.append(aviso)
        fecha_limite = None if aviso else hasta

        leidas = posiciones(conn)
        if leidas.get("error"):
            salida["error"] = "; ".join(errores + [str(leidas["error"])])
            return salida
        # S4: fuera antes de armar los lotes, no después de debatirlos. Un
        # fondo filtrado al final ya habría gastado sus llamadas al modelo.
        filas = [
            fila for fila in leidas.get("posiciones") or []
            if not _fuera_de_analisis(fila.get("clase_cartera"))
        ]
        # S4: las dos referencias de mercado entran siempre, y no son posición.
        # Las reales se marcan primero para que una referencia no se confunda con
        # una posición del mismo ticker: si el usuario ya tiene BTC-USD, manda su
        # posición y la referencia no se duplica.
        filas = [{**fila, "referencia": False} for fila in filas]
        cierres_de_referencia = _cuenta_cierres(conn)
        for ticker in _referencias_de_mercado():
            if not _ya_esta(filas, ticker):
                filas.append(_fila_de_referencia(
                    ticker, cierres_de_referencia.get(ticker, 0)
                ))

        lotes: dict[str, dict] = {}
        por_clave: dict[str, Mapping] = {}
        sin_lote: dict[str, str] = {}
        llamadas_red = 0

        for fila in filas:
            if not fila.get("analizable"):
                continue
            clave = _clave_de_lote(fila)
            if clave in por_clave:
                sin_lote[str(fila.get("instrumento") or "")] = (
                    f"no se debatió: la clave «{clave}» ya la usa "
                    f"{por_clave[clave].get('instrumento')}, y un veredicto por "
                    "clave no se puede atribuir a dos instrumentos"
                )
                continue

            informes, errores_etapa, errores_etapas, de_red = _correr_etapas(
                conn, clave, fila.get("clase"), fecha_limite,
                instrumento=str(fila.get("instrumento") or ""),
            )
            llamadas_red += de_red

            esperadas = evidencia_para(fila.get("clase"))
            if esperadas and len(errores_etapa) == len(esperadas):
                # Todos los analistas fallaron: no hay informe, y debatir cuatro
                # mensajes de error es la invención de L7 con otro nombre.
                sin_lote[str(fila.get("instrumento") or "")] = (
                    "no se debatió: fallaron todas las etapas que su clase pide "
                    f"({', '.join(esperadas)}): " + "; ".join(errores_etapas)
                )
                continue

            por_clave[clave] = fila
            lotes[clave] = informes

        resultado = debate._vacio_lote()
        auditoria = _auditoria_vacia_lote()
        if lotes:
            if router is None:
                # Con `conn`: el escalado tiene que dejar fila en el registro.
                router = _router_por_defecto(conn)
            contexto_cartera = _contexto_cartera_lote(filas) if incluir_cartera else ""
            contexto_memoria = resumen_calibracion_tickers(conn, list(lotes))
            esc_lote = (
                Escalado(modo="payload_completo", confirmar=True)
                if contexto_cartera
                else None
            )
            resultado, error_debate = _debatir_lote(
                lotes,
                router,
                rondas,
                contexto_cartera=contexto_cartera,
                contexto_memoria=contexto_memoria,
                escalado=esc_lote,
            )
            if error_debate:
                errores.append(f"debate: {error_debate}")
            auditoria, error_auditoria = _auditar_el_lote(lotes, resultado)
            if error_auditoria:
                errores.append(f"auditoría: {error_auditoria}")

        entradas = [
            _entrada_de_posicion(fila, auditoria, sin_lote) for fila in filas
        ]
        uso = resultado.get("uso") or {}
        salida["posiciones"] = entradas
        salida["resumen"] = _resumen(entradas)
        salida["proveedor"] = str(resultado.get("proveedor") or "")
        salida["modelo"] = str(resultado.get("modelo") or "")
        salida["uso"] = {
            "entrada": int(uso.get("entrada") or 0),
            "salida": int(uso.get("salida") or 0),
            "llamadas": int(uso.get("llamadas") or 0),
        }
        salida["llamadas_red"] = llamadas_red
        salida["error"] = "; ".join(errores)
        return salida
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        salida["error"] = "; ".join(
            errores
            + [f"el consejo de la cartera falló: {type(exc).__name__}: {exc}"]
        )
        return salida


def _fuera_de_analisis(clase: object) -> bool:
    """Si esa clase de la cartera queda fuera del análisis (S4).

    La corrida pregunta por la clase **declarada** —la que el usuario eligió en
    Cartera— y no por la clasificada: un fondo mapeado a un ticker raro sigue
    siendo un fondo. Una corrida ya guardada sólo conserva la clasificada, y para
    un fondo o un gestionado es la misma: `clasificar()` no la reescribe.
    """
    return str(clase or "").strip().lower() in CLASES_FUERA_DE_ANALISIS


def sin_fuera_de_analisis(corrida: Mapping) -> dict:
    """La corrida sin los fondos ni lo gestionado, con sus cuentas al día (S4).

    **Se filtra al leer y no al guardar.** Una corrida anterior a S4 tiene sus
    fondos y su gestionado guardados, y no se migra: se recorta al leerla, así
    que la pantalla de hoy pinta la corrida de ayer con la regla de hoy.

    **Las cuentas se recalculan de las posiciones que quedan**, no se copian del
    resumen guardado: si el total siguiera diciendo treinta y la pantalla pintara
    diecisiete, la cifra y los cuadros dirían cosas distintas. `concentracion` y
    `monedas` se quedan como se guardaron: la corrida no guarda el valor ni la
    moneda de cada veredicto, y repartir el total de una moneda sin saber de quién
    es sería inventarlo.

    Sin nada que sacar devuelve la corrida tal cual: una corrida escrita después
    de S4 se lee exactamente como se guardó.
    """
    if not isinstance(corrida, Mapping):
        return {}
    posiciones = list(corrida.get("posiciones") or [])
    excluidos = [
        p for p in posiciones
        if _fuera_de_analisis((p or {}).get("clase"))
    ]
    quedan = [
        p for p in posiciones
        if not _fuera_de_analisis((p or {}).get("clase"))
    ]
    if len(quedan) == len(posiciones):
        return dict(corrida)

    resumen = dict(corrida.get("resumen") or {})
    nombres_excluidos = {
        str((p or {}).get(clave) or "").strip().lower()
        for p in excluidos
        for clave in ("instrumento", "ticker")
        if str((p or {}).get(clave) or "").strip()
    }
    conc = dict(resumen.get("concentracion") or {})
    conc_nombre = str(conc.get("instrumento") or conc.get("ticker") or "").strip().lower()
    if conc_nombre and conc_nombre in nombres_excluidos:
        resumen["concentracion"] = {"instrumento": "", "ticker": "", "peso": None}
    palabras = {
        str(palabra): 0
        for palabra in (resumen.get("por_veredicto") or debate.VEREDICTOS)
    }
    sin_analizar = 0
    respaldados = sin_respaldo = sin_auditar = 0
    for posicion in quedan:
        # `clase_analisis` es `sin_serie` justo cuando la posición no se puede
        # analizar: es la única marca que la corrida guardó de eso.
        if str(posicion.get("clase_analisis") or "") == CLASE_SIN_SERIE:
            sin_analizar += 1
            continue
        veredicto = str(posicion.get("veredicto") or "")
        if veredicto not in palabras:
            continue
        palabras[veredicto] += 1
        if posicion.get("respaldado"):
            respaldados += 1
        elif posicion.get("auditado"):
            sin_respaldo += 1
        else:
            sin_auditar += 1

    total = len(quedan)
    resumen.update({
        "total": total,
        "analizables": total - sin_analizar,
        "sin_analizar": sin_analizar,
        "con_veredicto": sum(palabras.values()),
        "sin_veredicto": (total - sin_analizar) - sum(palabras.values()),
        "por_veredicto": palabras,
        "respaldados": respaldados,
        "sin_respaldo": sin_respaldo,
        "sin_auditar": sin_auditar,
    })
    return {**corrida, "posiciones": quedan, "resumen": resumen}


# --- Los veredictos guardados ------------------------------------------------


# Las columnas de una corrida, en el orden en que se guardan y se leen. Son las
# del resumen y las del uso, aplanadas: un contador no es un documento, y
# guardarlo como JSON obligaría a parsearlo para leer un número.
COLUMNAS_CONSEJO = (
    "id",
    "creado",
    "proveedor",
    "modelo",
    "tokens_entrada",
    "tokens_salida",
    "llamadas",
    "llamadas_red",
    "total",
    "analizables",
    "sin_analizar",
    "con_veredicto",
    "sin_veredicto",
    "respaldados",
    "sin_respaldo",
    "sin_auditar",
    "concentracion_instrumento",
    "concentracion_ticker",
    "concentracion_peso",
    "error",
)


# Lo que se guarda de cada veredicto, en el orden en que se escribe y se lee. Es
# lo que la pantalla necesita para mostrar el consejo de una posición. **No está
# el dinero de la posición** —cantidad, coste, valor, peso—: esas son las reglas
# de Cartera y una copia guardada sería una segunda versión que envejece con el
# mercado. La pantalla las lee de `posiciones()`, que es de donde salieron.
COLUMNAS_VEREDICTO = (
    "instrumento",
    "ticker",
    "clase",
    "clase_analisis",
    "veredicto",
    "motivo",
    "auditado",
    "respaldado",
    "error",
)


def _consejo_guardado_vacio() -> dict:
    """La forma de una corrida guardada, siempre la misma.

    Es la de `consejo_posiciones()` más `id` y `creado`: una corrida guardada
    tiene identidad y fecha, y la pantalla las muestra. Todo lo demás es lo que
    devolvió el consejo, para que T8 pinte una corrida guardada con el mismo
    código que una recién corrida.
    """
    salida = _consejo_posiciones_vacio()
    salida["id"] = None
    salida["creado"] = ""
    # S4: la forma vacía también dice que no hay referencias de mercado.
    salida["referencias"] = []
    return salida


def _fallo_consejo_guardado(error: str, *, consejo_id: int | None = None,
                            creado: str = "") -> dict:
    """La forma vacía con el error puesto: el único camino de salida sin datos.

    Un fallo no devuelve media corrida. Lo que no se guardó o no se pudo leer
    vuelve como la forma vacía, para que la pantalla no muestre un veredicto
    suelto como si fuera una corrida.
    """
    salida = _consejo_guardado_vacio()
    salida["id"] = consejo_id
    salida["creado"] = creado
    salida["error"] = error
    return salida


def _mapa(valor: Any, nombre: str) -> tuple[Mapping, str]:
    """Un valor que tiene que ser un diccionario, o el motivo en español."""
    if isinstance(valor, Mapping):
        return valor, ""
    return {}, (
        f"'{nombre}' tiene que ser un diccionario, y llegó {type(valor).__name__}"
    )


def _lista_de_mapas(valor: Any, nombre: str) -> tuple[list[Mapping], str]:
    """Una lista de diccionarios, o el motivo en español."""
    if isinstance(valor, list) and all(isinstance(fila, Mapping) for fila in valor):
        return valor, ""
    return [], (
        f"'{nombre}' tiene que ser una lista de diccionarios, y llegó "
        f"{type(valor).__name__}"
    )


def _texto_decimal(valor: Any) -> str | None:
    """Un `Decimal` como texto, que es como se guarda el dinero en el repositorio.

    Un `float` no entra ni de paso: `str(Decimal("0.1"))` es `"0.1"` y
    `0.1` en binario no lo es. Si llega un número que no es `Decimal` se convierte
    por su texto, nunca por su coma flotante.
    """
    if valor is None:
        return None
    if isinstance(valor, Decimal):
        return str(valor)
    return str(Decimal(str(valor)))


def _decimal(texto: Any) -> Decimal | None:
    """El `Decimal` que se guardó como texto, o `None` si no se guardó.

    `None` no es cero: un peso que no se pudo calcular no pesa 0 %.
    """
    return None if texto is None else Decimal(str(texto))


def _insertar_corrida(conn: sqlite3.Connection, fila: tuple, veredictos: list,
                      palabras: list, monedas: list) -> int:
    """Escribe la corrida, sus veredictos y sus listas, o no escribe nada.

    SAVEPOINT y no BEGIN, por lo mismo que en `guardar()`: vale igual si la
    conexión ya está en una transacción (los tests comparten una en memoria) o si
    va en autocommit (la app), y un fallo a medio escribir no deja una corrida sin
    veredictos —que se leería como una cartera sin posiciones—.
    """
    conn.execute("SAVEPOINT trading_guardar_consejo")
    try:
        cursor = conn.execute(
            "INSERT INTO trading_consejo "
            "(creado, proveedor, modelo, tokens_entrada, tokens_salida, "
            " llamadas, llamadas_red, total, analizables, sin_analizar, "
            " con_veredicto, sin_veredicto, respaldados, sin_respaldo, "
            " sin_auditar, concentracion_instrumento, concentracion_ticker, "
            " concentracion_peso, error) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            fila,
        )
        consejo_id = int(cursor.lastrowid)
        conn.executemany(
            "INSERT INTO trading_consejo_veredicto "
            "(consejo_id, posicion, instrumento, ticker, clase, clase_analisis, "
            " veredicto, motivo, auditado, respaldado, error) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            [
                (consejo_id, posicion, *datos)
                for posicion, datos in enumerate(veredictos)
            ],
        )
        conn.executemany(
            "INSERT INTO trading_consejo_palabra (consejo_id, palabra, cuantas) "
            "VALUES (?,?,?)",
            [(consejo_id, palabra, cuantas) for palabra, cuantas in palabras],
        )
        conn.executemany(
            "INSERT INTO trading_consejo_moneda "
            "(consejo_id, moneda, posiciones, valor, peso) VALUES (?,?,?,?,?)",
            [(consejo_id, *datos) for datos in monedas],
        )
    except Exception:
        try:
            conn.execute("ROLLBACK TO trading_guardar_consejo")
            conn.execute("RELEASE trading_guardar_consejo")
        except Exception:  # noqa: BLE001 - el error que importa es el de arriba
            pass
        raise
    conn.execute("RELEASE trading_guardar_consejo")
    return consejo_id


def _veredictos_guardados(conn: sqlite3.Connection, consejo_id: int,
                          creado: str = "") -> list[dict]:
    """Los veredictos de una corrida, en el orden de la cartera.

    El orden se guardó con la corrida y se lee por él: dos corridas sobre la misma
    cartera tienen que mostrar las posiciones en el mismo orden que la pantalla de
    Cartera.

    Cada posición lleva su `contradiccion` cuando ese ticker también tiene un
    informe: las dos lecturas, sin elegir ni traducir, con la posterior marcada
    como la que vale hoy. `creado` es el de la corrida y se compara con el del
    informe; sin él, no se puede decir cuál es más reciente y se dice.
    """
    ultimos = _informes_por_ticker(conn)
    posiciones = []
    for fila in conn.execute(
        f"SELECT {', '.join(COLUMNAS_VEREDICTO)} "
        "FROM trading_consejo_veredicto WHERE consejo_id = ? "
        "ORDER BY posicion",
        (consejo_id,),
    ):
        posicion = {
            "instrumento": str(fila[0]),
            "ticker": str(fila[1]),
            "clase": str(fila[2]),
            "clase_analisis": str(fila[3]),
            "veredicto": str(fila[4]),
            "motivo": str(fila[5]),
            "auditado": bool(fila[6]),
            "respaldado": bool(fila[7]),
            "error": str(fila[8]),
        }
        ticker = posicion["ticker"].strip()
        posicion["contradiccion"] = _contradiccion(
            ultimos.get(ticker), {**posicion, "creado": creado}
        )
        posiciones.append(posicion)
    return posiciones


def _palabras_guardadas(conn: sqlite3.Connection, consejo_id: int) -> dict[str, int]:
    """Cuántas posiciones cayeron en cada palabra, tal como se guardó."""
    return {
        str(fila[0]): int(fila[1])
        for fila in conn.execute(
            "SELECT palabra, cuantas FROM trading_consejo_palabra "
            "WHERE consejo_id = ? ORDER BY palabra",
            (consejo_id,),
        )
    }


def _monedas_guardadas(conn: sqlite3.Connection, consejo_id: int) -> list[dict]:
    """Cuánto hay en cada moneda, sin sumar monedas distintas.

    Se guarda por moneda y no como un total porque el total entre monedas no
    existe sin tipo de cambio: sumarlas daría un número plausible y falso.
    """
    return [
        {
            "moneda": str(fila[0]),
            "posiciones": int(fila[1]),
            "valor": _decimal(fila[2]),
            "peso": _decimal(fila[3]),
        }
        for fila in conn.execute(
            "SELECT moneda, posiciones, valor, peso FROM trading_consejo_moneda "
            "WHERE consejo_id = ? ORDER BY moneda",
            (consejo_id,),
        )
    ]


def _leer_consejo(conn: sqlite3.Connection, consejo_id: int) -> dict:
    """Una corrida entera por su id. Nunca lanza.

    La corrida y sus tres listas se leen **por el mismo `consejo_id`**: un
    veredicto de otra corrida no puede colarse al lado de este resumen porque la
    consulta no lo pide. Es lo que hace que leer la última devuelva la última
    entera y no una mezcla.
    """
    try:
        filas = conn.execute(
            f"SELECT {', '.join(COLUMNAS_CONSEJO)} FROM trading_consejo "
            "WHERE id = ?",
            (consejo_id,),
        ).fetchall()
        if not filas:
            return _fallo_consejo_guardado(
                f"no hay ninguna corrida del consejo con id {consejo_id}",
                consejo_id=consejo_id,
            )
        datos = dict(zip(COLUMNAS_CONSEJO, filas[0]))
        posiciones = _veredictos_guardados(
            conn, consejo_id, str(datos["creado"])
        )
        resumen = _resumen_vacio()
        resumen.update({
            "total": int(datos["total"]),
            "analizables": int(datos["analizables"]),
            "sin_analizar": int(datos["sin_analizar"]),
            "con_veredicto": int(datos["con_veredicto"]),
            "sin_veredicto": int(datos["sin_veredicto"]),
            "por_veredicto": _palabras_guardadas(conn, consejo_id),
            "respaldados": int(datos["respaldados"]),
            "sin_respaldo": int(datos["sin_respaldo"]),
            "sin_auditar": int(datos["sin_auditar"]),
            "concentracion": {
                "instrumento": str(datos["concentracion_instrumento"]),
                "ticker": str(datos["concentracion_ticker"]),
                "peso": _decimal(datos["concentracion_peso"]),
            },
            "monedas": _monedas_guardadas(conn, consejo_id),
            # La marca `referencia` no se guarda: se deriva de las filas, que sí
            # llevan el ticker y el instrumento con los que se reconoce (S4).
            "referencias": sum(
                1 for posicion in posiciones if _es_referencia_guardada(posicion)
            ),
        })
        return {
            "id": int(datos["id"]),
            "creado": str(datos["creado"]),
            "posiciones": posiciones,
            "resumen": resumen,
            "proveedor": str(datos["proveedor"]),
            "modelo": str(datos["modelo"]),
            "uso": {
                "entrada": int(datos["tokens_entrada"]),
                "salida": int(datos["tokens_salida"]),
                "llamadas": int(datos["llamadas"]),
            },
            "llamadas_red": int(datos["llamadas_red"]),
            "error": str(datos["error"]),
        }
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        return _fallo_consejo_guardado(
            f"no se pudo leer la corrida {consejo_id}: "
            f"{type(exc).__name__}: {exc}",
            consejo_id=consejo_id,
        )


def guardar_consejo(conn: sqlite3.Connection, datos: Mapping) -> dict:
    """Guarda una corrida del consejo y devuelve la corrida tal como quedó.

    `datos` es lo que devuelve `consejo_posiciones()`: las posiciones con su
    veredicto, el resumen, el proveedor, el modelo, el uso y el error.

    **Una corrida es una corrida.** Dos corridas del consejo son dos corridas,
    igual que dos análisis son dos informes (`guardar()`): la spec no define una
    clave natural y no se inventa una. La segunda no pisa a la primera, y leer
    devuelve **la última entera** —sus veredictos y su resumen—, nunca un
    veredicto de una corrida vieja al lado del resumen de una nueva.

    **Por qué devuelve la corrida y no un id.** Lo que se guardó es lo que se
    puede mostrar. Devolver sólo el id obligaría a la pantalla a pedir la corrida
    otra vez para saber qué quedó escrito; se lee de la base después de escribir,
    así lo que vuelve es lo que hay y no lo que se creía estar guardando.

    **Qué guarda de cada posición.** Instrumento, ticker (vacío en un fondo, L9),
    clase, clase de análisis, la palabra del veredicto, el motivo, si se auditó,
    si se respaldó y su error. No guarda cantidad, coste, valor ni peso: son las
    reglas del dinero del módulo Cartera, y una copia guardada sería una segunda
    versión que envejece con el mercado.

    **No valida la palabra del veredicto.** Una palabra que no esté en
    `debate.VEREDICTOS` se guarda tal cual: tirar la corrida entera —32
    posiciones— por una palabra sería perder el consejo que sí se produjo, y lo
    que hay que mostrar es lo que el modelo dijo. `RATINGS` y `VEREDICTOS` son
    escalas distintas y acá no se mapea ninguna (L11).

    **Nunca lanza.** Un `datos` que no tiene la forma, una base que no se puede
    escribir o una tabla que falta vuelven con la forma vacía y el `error` en
    español. Lo que no se guardó no se inventa: `id` queda en `None`.
    """
    if not isinstance(datos, Mapping):
        return _fallo_consejo_guardado(
            "un consejo tiene que ser un diccionario, y llegó "
            f"{type(datos).__name__}"
        )

    posiciones, motivo = _lista_de_mapas(
        datos.get("posiciones") or [], "posiciones"
    )
    if motivo:
        return _fallo_consejo_guardado(motivo)
    resumen, motivo = _mapa(datos.get("resumen") or {}, "resumen")
    if motivo:
        return _fallo_consejo_guardado(motivo)
    uso, motivo = _mapa(datos.get("uso") or {}, "uso")
    if motivo:
        return _fallo_consejo_guardado(motivo)
    palabras, motivo = _mapa(
        resumen.get("por_veredicto") or {}, "resumen.por_veredicto"
    )
    if motivo:
        return _fallo_consejo_guardado(motivo)
    concentracion, motivo = _mapa(
        resumen.get("concentracion") or {}, "resumen.concentracion"
    )
    if motivo:
        return _fallo_consejo_guardado(motivo)
    monedas, motivo = _lista_de_mapas(
        resumen.get("monedas") or [], "resumen.monedas"
    )
    if motivo:
        return _fallo_consejo_guardado(motivo)

    # El `creado` es el de la corrida guardada: `consejo_posiciones()` no devuelve
    # fecha, y ponerle una de origen sería un segundo reloj que después no cierra
    # con el orden en que se guardaron las corridas.
    creado = datetime.now(timezone.utc).isoformat(timespec="seconds")
    fila = (
        creado,
        str(datos.get("proveedor") or ""),
        str(datos.get("modelo") or ""),
        int(uso.get("entrada") or 0),
        int(uso.get("salida") or 0),
        int(uso.get("llamadas") or 0),
        int(datos.get("llamadas_red") or 0),
        int(resumen.get("total") or 0),
        int(resumen.get("analizables") or 0),
        int(resumen.get("sin_analizar") or 0),
        int(resumen.get("con_veredicto") or 0),
        int(resumen.get("sin_veredicto") or 0),
        int(resumen.get("respaldados") or 0),
        int(resumen.get("sin_respaldo") or 0),
        int(resumen.get("sin_auditar") or 0),
        str(concentracion.get("instrumento") or ""),
        str(concentracion.get("ticker") or ""),
        _texto_decimal(concentracion.get("peso")),
        str(datos.get("error") or ""),
    )
    veredictos = [
        (
            str(posicion.get("instrumento") or ""),
            str(posicion.get("ticker") or ""),
            str(posicion.get("clase") or ""),
            str(posicion.get("clase_analisis") or ""),
            str(posicion.get("veredicto") or ""),
            str(posicion.get("motivo") or ""),
            1 if posicion.get("auditado") else 0,
            1 if posicion.get("respaldado") else 0,
            str(posicion.get("error") or ""),
        )
        for posicion in posiciones
    ]
    lista_palabras = [
        (str(palabra), int(cuantas or 0)) for palabra, cuantas in palabras.items()
    ]
    lista_monedas = [
        (
            str(moneda.get("moneda") or ""),
            int(moneda.get("posiciones") or 0),
            _texto_decimal(moneda.get("valor")),
            _texto_decimal(moneda.get("peso")),
        )
        for moneda in monedas
    ]

    try:
        consejo_id = _insertar_corrida(
            conn, fila, veredictos, lista_palabras, lista_monedas
        )
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        return _fallo_consejo_guardado(
            f"no se pudo guardar el consejo: {type(exc).__name__}: {exc}",
            creado=creado,
        )

    return _leer_consejo(conn, consejo_id)


def consejo_guardado(conn: sqlite3.Connection,
                     consejo_id: int | None = None) -> dict:
    """La última corrida guardada, entera. Sin corridas, la forma vacía.

    **La última es la última que se guardó, no la de fecha más alta.** El orden es
    el `id`, que es el orden de las corridas: dos corridas en el mismo segundo son
    dos corridas, y un reloj que se atrasa no puede reordenar la historia.

    **Con `consejo_id` se lee ésa.** La pantalla no lo pasa —quiere la última—,
    pero una corrida vieja sigue existiendo y negarlo sería mentir sobre lo que
    hay guardado.

    **Sin corridas no es un error.** Una base con el esquema al día y ninguna
    corrida devuelve la forma vacía con `error` en `""`: no hay nada que mostrar,
    y eso no es un problema. Una base **sin la tabla** sí lo dice, porque ahí
    falta el esquema y callarlo taparía un problema real con una cartera vacía.

    **Nunca lanza.**
    """
    if consejo_id is not None:
        return _leer_consejo(conn, consejo_id)
    try:
        fila = conn.execute("SELECT MAX(id) FROM trading_consejo").fetchone()
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        return _fallo_consejo_guardado(
            "no se pudo leer la última corrida del consejo: "
            f"{type(exc).__name__}: {exc}"
        )
    ultimo = fila[0] if fila else None
    if ultimo is None:
        return _consejo_guardado_vacio()
    return _leer_consejo(conn, int(ultimo))


def _tabla_existe(conn: sqlite3.Connection, nombre: str) -> bool:
    fila = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (nombre,),
    ).fetchone()
    return fila is not None


def _a_decimal_positivo(crudo: object) -> Decimal | None:
    if crudo is None:
        return None
    try:
        val = Decimal(str(crudo).strip())
    except InvalidOperation:
        return None
    return val if val > 0 else None


def scorecard_consejo(
    conn: sqlite3.Connection,
    *,
    umbral_acierto_pct: Decimal = Decimal("1.0"),
    limite_corridas: int = 30,
) -> dict:
    """Evalúa los veredictos pasados del consejo contra la evolución posterior de precios."""
    from decimal import ROUND_HALF_UP

    por_veredicto = {
        "comprar": {"total": 0, "evaluados": 0, "aciertos": 0},
        "mantener": {"total": 0, "evaluados": 0, "aciertos": 0},
        "vender": {"total": 0, "evaluados": 0, "aciertos": 0},
    }
    vacio = {
        "total_veredictos": 0,
        "evaluados": 0,
        "aciertos": 0,
        "tasa_acierto_pct": None,
        "por_veredicto": por_veredicto,
        "ultimos": [],
    }
    if not (
        _tabla_existe(conn, "trading_consejo")
        and _tabla_existe(conn, "trading_consejo_veredicto")
    ):
        return vacio

    tiene_hist = _tabla_existe(conn, "markets_precio_historial")
    tiene_mp = _tabla_existe(conn, "markets_precio")
    if not (tiene_hist or tiene_mp):
        return vacio

    corridas = conn.execute(
        "SELECT id, creado FROM trading_consejo ORDER BY creado DESC, id DESC LIMIT ?",
        (max(1, int(limite_corridas)),),
    ).fetchall()
    if not corridas:
        return vacio

    fecha_por_corrida = {int(c["id"]): str(c["creado"] or "")[:10] for c in corridas}
    placeholders = ",".join("?" for _ in corridas)
    filas = conn.execute(
        f"SELECT consejo_id, instrumento, ticker, LOWER(TRIM(veredicto)) AS veredicto "
        f"FROM trading_consejo_veredicto "
        f"WHERE consejo_id IN ({placeholders}) "
        f"AND LOWER(TRIM(veredicto)) IN ('comprar', 'mantener', 'vender') "
        f"AND TRIM(instrumento) <> '' "
        f"ORDER BY consejo_id DESC, posicion ASC",
        [int(c["id"]) for c in corridas],
    ).fetchall()

    total_veredictos = 0
    evaluados = 0
    aciertos = 0
    ultimos: list[dict] = []

    for f in filas:
        cid = int(f["consejo_id"])
        inst = str(f["instrumento"])
        ticker = str(f["ticker"] or "")
        ver = str(f["veredicto"])
        fecha_consejo = fecha_por_corrida.get(cid, "")
        if not fecha_consejo:
            continue

        total_veredictos += 1
        por_veredicto[ver]["total"] += 1

        precio_base = None
        if tiene_hist:
            row_b = conn.execute(
                "SELECT precio FROM markets_precio_historial "
                "WHERE instrumento = ? AND fecha <= ? "
                "ORDER BY fecha DESC LIMIT 1",
                (inst, fecha_consejo),
            ).fetchone()
            if row_b:
                precio_base = _a_decimal_positivo(row_b["precio"])
        if precio_base is None:
            continue

        precio_actual = None
        fecha_actual = ""
        if tiene_hist:
            row_a = conn.execute(
                "SELECT precio, fecha FROM markets_precio_historial "
                "WHERE instrumento = ? ORDER BY fecha DESC LIMIT 1",
                (inst,),
            ).fetchone()
            if row_a:
                precio_actual = _a_decimal_positivo(row_a["precio"])
                fecha_actual = str(row_a["fecha"] or "")[:10]

        if tiene_mp and (
            precio_actual is None or fecha_actual <= fecha_consejo
        ):
            row_mp = conn.execute(
                "SELECT precio, substr(actualizado, 1, 10) AS fecha "
                "FROM markets_precio WHERE instrumento = ?",
                (inst,),
            ).fetchone()
            if row_mp:
                p_mp = _a_decimal_positivo(row_mp["precio"])
                f_mp = str(row_mp["fecha"] or "")[:10]
                if p_mp is not None and f_mp > fecha_consejo:
                    precio_actual = p_mp
                    fecha_actual = f_mp

        if precio_actual is None or fecha_actual <= fecha_consejo:
            continue

        retorno_dec = (
            (precio_actual - precio_base) / precio_base * Decimal("100")
        ).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)

        if ver == "comprar":
            ok = retorno_dec >= umbral_acierto_pct
        elif ver == "vender":
            ok = retorno_dec <= -umbral_acierto_pct
        else:
            ok = abs(retorno_dec) <= Decimal("5.0")

        evaluados += 1
        por_veredicto[ver]["evaluados"] += 1
        if ok:
            aciertos += 1
            por_veredicto[ver]["aciertos"] += 1

        if len(ultimos) < 12:
            ultimos.append({
                "fecha": fecha_consejo,
                "instrumento": inst,
                "ticker": ticker,
                "veredicto": ver,
                "precio_base": str(precio_base),
                "precio_actual": str(precio_actual),
                "fecha_actual": fecha_actual,
                "retorno_pct": float(retorno_dec),
                "acierto": ok,
            })

    tasa = (
        float(
            (Decimal(aciertos * 100) / Decimal(evaluados)).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
        )
        if evaluados > 0
        else None
    )
    return {
        "total_veredictos": total_veredictos,
        "evaluados": evaluados,
        "aciertos": aciertos,
        "tasa_acierto_pct": tasa,
        "por_veredicto": por_veredicto,
        "ultimos": ultimos,
    }


def _asegurar_tabla_tesis(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS trading_tesis (
            ticker          TEXT PRIMARY KEY,
            tesis           TEXT NOT NULL,
            catalizadores   TEXT NOT NULL DEFAULT '',
            invalidacion    TEXT NOT NULL DEFAULT '',
            precio_objetivo TEXT NOT NULL DEFAULT '',
            actualizado     TEXT NOT NULL
        );
        """
    )


def _fila_tesis_a_dict(fila: sqlite3.Row) -> dict:
    return {
        "ticker": fila["ticker"],
        "tesis": fila["tesis"],
        "catalizadores": fila["catalizadores"],
        "invalidacion": fila["invalidacion"],
        "precio_objetivo": fila["precio_objetivo"],
        "actualizado": fila["actualizado"],
    }


def guardar_tesis(
    conn: sqlite3.Connection,
    ticker: str,
    tesis: str,
    *,
    catalizadores: str = "",
    invalidacion: str = "",
    precio_objetivo: str = "",
) -> dict:
    """Guarda o actualiza la tesis viva de un activo."""
    _asegurar_tabla_tesis(conn)
    tk = str(ticker or "").strip().upper()
    if not tk:
        raise ErrorTrading("falta el ticker de la tesis")
    txt = str(tesis or "").strip()
    if not txt:
        raise ErrorTrading("falta el texto de la tesis")
    cat = str(catalizadores or "").strip()
    inv = str(invalidacion or "").strip()
    obj = str(precio_objetivo or "").strip().replace(",", ".")
    if obj:
        if _a_decimal_positivo(obj) is None:
            raise ErrorTrading(f"precio objetivo no válido: {precio_objetivo!r}")
    ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute(
        """
        INSERT INTO trading_tesis (ticker, tesis, catalizadores, invalidacion, precio_objetivo, actualizado)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(ticker) DO UPDATE SET
            tesis=excluded.tesis,
            catalizadores=excluded.catalizadores,
            invalidacion=excluded.invalidacion,
            precio_objetivo=excluded.precio_objetivo,
            actualizado=excluded.actualizado
        """,
        (tk, txt, cat, inv, obj, ahora),
    )
    conn.commit()
    return leer_tesis(conn, tk) or {
        "ticker": tk,
        "tesis": txt,
        "catalizadores": cat,
        "invalidacion": inv,
        "precio_objetivo": obj,
        "actualizado": ahora,
    }


def leer_tesis(conn: sqlite3.Connection, ticker: str) -> dict | None:
    """Lee la tesis viva de un ticker o devuelve `None`."""
    _asegurar_tabla_tesis(conn)
    tk = str(ticker or "").strip().upper()
    if not tk:
        return None
    fila = conn.execute(
        "SELECT ticker, tesis, catalizadores, invalidacion, precio_objetivo, actualizado "
        "FROM trading_tesis WHERE ticker = ?",
        (tk,),
    ).fetchone()
    return _fila_tesis_a_dict(fila) if fila else None


def listar_tesis(conn: sqlite3.Connection) -> list[dict]:
    """Devuelve todas las tesis ordenadas alfabéticamente por ticker."""
    _asegurar_tabla_tesis(conn)
    filas = conn.execute(
        "SELECT ticker, tesis, catalizadores, invalidacion, precio_objetivo, actualizado "
        "FROM trading_tesis ORDER BY ticker ASC"
    ).fetchall()
    return [_fila_tesis_a_dict(f) for f in filas]


def borrar_tesis(conn: sqlite3.Connection, ticker: str) -> bool:
    """Elimina la tesis de un ticker. Devuelve True si existía."""
    _asegurar_tabla_tesis(conn)
    tk = str(ticker or "").strip().upper()
    if not tk:
        return False
    cur = conn.execute("DELETE FROM trading_tesis WHERE ticker = ?", (tk,))
    conn.commit()
    return cur.rowcount > 0


def resumen_calibracion_tickers(conn: sqlite3.Connection, tickers: list[str] | tuple[str, ...]) -> str:
    """Construye un resumen compacto de tesis vivas + scorecard para inyectar en el debate."""
    objetivos = [str(t).strip().upper() for t in tickers if str(t).strip()]
    if not objetivos:
        return ""

    lineas: list[str] = []
    if _tabla_existe(conn, "trading_tesis"):
        placeholders = ",".join("?" for _ in objetivos)
        filas = conn.execute(
            f"SELECT ticker, tesis, invalidacion, precio_objetivo "
            f"FROM trading_tesis WHERE ticker IN ({placeholders}) ORDER BY ticker ASC",
            objetivos,
        ).fetchall()
        for f in filas:
            tesis_c = str(f["tesis"] or "").replace("\n", " ").strip()[:180]
            inv_c = str(f["invalidacion"] or "").replace("\n", " ").strip()[:100] or "—"
            obj_c = str(f["precio_objetivo"] or "").strip() or "—"
            lineas.append(f"TESIS {f['ticker']}: {tesis_c} | Invalidación: {inv_c} | Obj: {obj_c}")

    try:
        sc = scorecard_consejo(conn)
    except Exception:
        sc = {"evaluados": 0}
    if sc.get("evaluados", 0) > 0 and sc.get("tasa_acierto_pct") is not None:
        obj_set = set(objetivos)
        detalles_tk = []
        for u in sc.get("ultimos") or []:
            clave_u = str(u.get("ticker") or u.get("instrumento") or "").strip().upper()
            if clave_u in obj_set:
                marca = "acierto" if u.get("acierto") else "fallo"
                detalles_tk.append(f"{clave_u} {u['veredicto']} {u['retorno_pct']:+.1f}% ({marca})")
        extra = f" · Recientes: {'; '.join(detalles_tk[:4])}" if detalles_tk else ""
        lineas.append(
            f"CALIBRACIÓN HISTÓRICA: acierto global {sc['tasa_acierto_pct']}% ({sc['evaluados']} evaluados){extra}"
        )

    if not lineas:
        return ""
    return "MEMORIA Y CALIBRACIÓN:\n" + "\n".join(lineas)


def detectar_eventos_criticos(
    conn: sqlite3.Connection,
    *,
    umbral_drawdown_52s_pct: Decimal = Decimal("15.0"),
    umbral_desvio_sma20_pct: Decimal = Decimal("10.0"),
) -> list[dict]:
    """Detecta eventos técnicos o de tesis sin LLM (100% Decimal)."""
    from decimal import ROUND_HALF_UP

    if not (
        _tabla_existe(conn, "markets_operacion")
        and _tabla_existe(conn, "markets_precio_historial")
    ):
        return []

    leidas = posiciones(conn)
    if leidas.get("error"):
        return []

    tesis_map: dict[str, dict] = {}
    if _tabla_existe(conn, "trading_tesis"):
        for t in listar_tesis(conn):
            tesis_map[t["ticker"]] = t

    eventos: list[dict] = []
    for fila in leidas.get("posiciones") or []:
        if _fuera_de_analisis(fila.get("clase_cartera")):
            continue
        inst = str(fila.get("instrumento") or "").strip()
        if not inst:
            continue
        ticker = str(fila.get("ticker") or inst).strip().upper()

        rows = conn.execute(
            "SELECT fecha, precio FROM markets_precio_historial "
            "WHERE instrumento = ? ORDER BY fecha DESC LIMIT 252",
            (inst,),
        ).fetchall()
        if len(rows) < 5 and ticker != inst:
            rows = conn.execute(
                "SELECT fecha, precio FROM markets_precio_historial "
                "WHERE instrumento = ? ORDER BY fecha DESC LIMIT 252",
                (ticker,),
            ).fetchall()
        if len(rows) < 5:
            continue

        crono = list(reversed(rows))
        serie: list[tuple[str, Decimal]] = []
        for r in crono:
            p = _a_decimal_positivo(r["precio"])
            if p is not None:
                serie.append((str(r["fecha"]), p))
        if len(serie) < 5:
            continue

        cierres = [p for _, p in serie]
        fecha_ult, ultimo = serie[-1]
        max_p = max(cierres)

        if max_p > 0:
            dd_pct = ((max_p - ultimo) / max_p * Decimal("100")).quantize(
                Decimal("0.1"), rounding=ROUND_HALF_UP
            )
            if dd_pct >= umbral_drawdown_52s_pct:
                sev = "alta" if dd_pct >= Decimal("25.0") else "media"
                eventos.append({
                    "tipo": "caida_maximo",
                    "severidad": sev,
                    "instrumento": inst,
                    "ticker": ticker,
                    "fecha": fecha_ult,
                    "valor_pct": float(-dd_pct),
                    "titulo": f"{ticker}: caída del {dd_pct}% desde máximo reciente",
                    "detalle": f"Último cierre {ultimo} frente a máximo {max_p} ({fecha_ult}).",
                })

        if len(cierres) >= 20 and ultimo >= max_p:
            eventos.append({
                "tipo": "maximo_periodo",
                "severidad": "info",
                "instrumento": inst,
                "ticker": ticker,
                "fecha": fecha_ult,
                "valor_pct": 0.0,
                "titulo": f"{ticker}: en máximo del periodo ({ultimo})",
                "detalle": f"Alcanzó su máximo de los últimos {len(cierres)} cierres el {fecha_ult}.",
            })

        if len(cierres) >= 20:
            sma20 = sum(cierres[-20:]) / Decimal("20")
            if sma20 > 0:
                desvio = ((ultimo - sma20) / sma20 * Decimal("100")).quantize(
                    Decimal("0.1"), rounding=ROUND_HALF_UP
                )
                if desvio <= -umbral_desvio_sma20_pct:
                    eventos.append({
                        "tipo": "bajo_sma20",
                        "severidad": "media",
                        "instrumento": inst,
                        "ticker": ticker,
                        "fecha": fecha_ult,
                        "valor_pct": float(desvio),
                        "titulo": f"{ticker}: {abs(desvio)}% bajo su media de 20 sesiones",
                        "detalle": f"Cierre {ultimo} frente a SMA20 {sma20.quantize(Decimal('0.01'))} ({fecha_ult}).",
                    })

        tesis_tk = tesis_map.get(ticker)
        if tesis_tk and tesis_tk.get("precio_objetivo"):
            obj = _a_decimal_positivo(tesis_tk["precio_objetivo"])
            if obj is not None and ultimo >= obj:
                eventos.append({
                    "tipo": "objetivo_alcanzado",
                    "severidad": "info",
                    "instrumento": inst,
                    "ticker": ticker,
                    "fecha": fecha_ult,
                    "valor_pct": float(((ultimo - obj) / obj * Decimal("100")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)),
                    "titulo": f"{ticker}: alcanzó precio objetivo de tesis ({obj})",
                    "detalle": f"Cierre {ultimo} >= objetivo {obj} ({fecha_ult}).",
                })

    orden_sev = {"alta": 0, "media": 1, "info": 2}
    eventos.sort(key=lambda e: (orden_sev.get(e["severidad"], 9), e["instrumento"], e["tipo"]))
    return eventos


