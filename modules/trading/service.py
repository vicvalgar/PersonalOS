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

**Nunca lanza.** Ni una etapa, ni el debate, ni el consejo, ni el guardado:
cualquier fallo inesperado se convierte en un error en español dentro del
resultado.

Sin FastAPI y sin Jinja: este archivo se prueba solo, y por eso se prueba.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from core.router import Escalado, Peticion

from . import citas, debate, fundamentales, indicadores, noticias, sentimiento
from . import verificacion

__all__ = [
    "COLUMNAS",
    "ErrorTrading",
    "SECCIONES",
    "TABLAS",
    "analizar",
    "auditar_lote",
    "consejo_cartera",
    "guardar",
    "informe",
    "informes",
    "posicion",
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
        escalado         INTEGER NOT NULL DEFAULT 0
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
           escalado: bool = False, secciones: dict | None = None) -> dict:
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
        "secciones": dict(secciones or {}),
    }


# Las dos columnas que se agregaron después de la primera versión del módulo.
COLUMNAS_CARTERA = ("cartera_incluida", "escalado")


def _asegurar_columnas_cartera(conn: sqlite3.Connection) -> None:
    """Añade `cartera_incluida` y `escalado` a una base creada antes de existir.

    `CREATE TABLE IF NOT EXISTS` no toca una tabla que ya existe, así que una
    base anterior se quedaría sin las columnas y el guardado fallaría. Se añaden
    con `DEFAULT 0` y **no se rellenan**: los informes que ya estaban son de
    antes del consejo, y un 0 dice la verdad —no se pidió— en vez de inventar un
    valor. Es el mismo camino que usó Cartera para el máximo y el mínimo (L12).
    """
    columnas = {
        fila[1]  # (cid, name, type, notnull, dflt_value, pk)
        for fila in conn.execute("PRAGMA table_info(trading_informe)")
    }
    if not columnas:
        return  # la tabla todavía no existe: la crea el DDL, ya con las columnas
    for columna in COLUMNAS_CARTERA:
        if columna not in columnas:
            conn.execute(
                f"ALTER TABLE trading_informe ADD COLUMN {columna} "
                "INTEGER NOT NULL DEFAULT 0"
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


def _etapa_tecnico(conn: sqlite3.Connection, ticker: str) -> tuple[str, str, int]:
    """El análisis técnico sobre los cierres guardados. No sale a la red."""
    instrumento, motivo = _instrumento(conn, ticker)
    if motivo:
        return f"{ticker}: {motivo}.", motivo, 0

    cierres, error = _cierres(conn, instrumento)
    if error:
        return f"{ticker} ({instrumento}): {error}.", error, 0
    if not cierres:
        motivo = "no hay cierres guardados para este instrumento"
        return f"{ticker} ({instrumento}): {motivo}.", motivo, 0

    return _texto_tecnico(ticker, instrumento, cierres), "", 0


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


def _etapa_fundamentales(ticker: str, hasta: str | None) -> tuple[str, str, int]:
    """Las cuentas de la SEC. Dos peticiones, contadas de verdad."""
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
# `markets.service.CLASES` menos las declaradas: `efectivo` y `gestionado` no
# cotizan, así que no hay serie que leer.
CLASES_ANALIZABLES = ("accion", "indice", "fondo", "materia", "cripto")

# Las que el usuario declara a mano y no cotizan: su valor es el declarado.
CLASES_DECLARADAS = ("efectivo", "gestionado")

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
    Cuando `analizable` es `False`, el motivo dice cuál de las tres razones fue:
    «no se pudo» sin decir por qué es exactamente lo que este proyecto no hace.

      - **declarada**: `efectivo` o `gestionado` no cotizan. Su valor es el que el
        usuario escribió y no hay serie que leer.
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

    if nombre not in CLASES_ANALIZABLES and nombre not in CLASES_DECLARADAS:
        return {
            "clase": nombre,
            "analizable": False,
            "motivo": f"clase no reconocida: {nombre!r}",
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
                    escalar: bool = False) -> dict:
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

        texto, error_escalado, _ = _llamar_consejo(
            router,
            salida,
            peticion,
            escalado=Escalado(modo="payload_completo", confirmar=True),
        )
        if not error_escalado:
            salida["texto"] = texto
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
        if router is None:
            # Con `conn`: el escalado tiene que dejar fila en el registro.
            router = _router_por_defecto(conn)
        return consejo_cartera(
            informes, posicion(conn, ticker), router=router, escalar=escalar
        )
    except Exception as exc:  # noqa: BLE001 - nunca lanza
        return _fallo_consejo(
            _consejo_vacio(), f"el consejo falló: {type(exc).__name__}: {exc}"
        )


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
    textos: dict[str, str] = {}
    errores_etapa: dict[str, str] = {}
    llamadas_red = 0

    esperadas = evidencia_para(clase)
    for clave, etapa, argumentos in (
        ("tecnico", _etapa_tecnico, (conn, limpio)),
        ("fundamentales", _etapa_fundamentales, (limpio, hasta if not aviso else None)),
        ("noticias", _etapa_noticias, (limpio,)),
        ("sentimiento", _etapa_sentimiento, (limpio,)),
    ):
        if clave not in esperadas:
            # No se pide, y la sección lo dice: vacío no es lo mismo que falló.
            textos[clave] = _texto_no_pedido(clave, str(clase))
            continue
        texto, error, llamadas = _etapa(clave, etapa, *argumentos)
        textos[clave] = texto
        llamadas_red += llamadas
        if error:
            errores_etapa[clave] = error
            errores.append(f"{clave}: {error}")

    informes = {clave: textos[clave] for clave in ANALISTAS}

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
            escalado=datos["escalado"],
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

    # Una base creada antes del consejo no tiene las dos columnas nuevas.
    _asegurar_columnas_cartera(conn)

    # SAVEPOINT y no BEGIN: vale igual si la conexión ya está en una transacción
    # (los tests comparten una en memoria) o si va en autocommit (la app), y así
    # un fallo a medio escribir no deja un informe sin secciones.
    conn.execute("SAVEPOINT trading_guardar")
    try:
        cursor = conn.execute(
            "INSERT INTO trading_informe "
            "(ticker, fecha, creado, rating, proveedor, modelo, "
            " tokens_entrada, tokens_salida, llamadas, error, "
            " cartera_incluida, escalado) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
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


def informe(conn: sqlite3.Connection, informe_id: int) -> dict:
    """Un informe con sus secciones. Falla si el id no existe.

    Levanta `ErrorTrading` (un `ValueError`) en vez de devolver un informe vacío:
    quien pinta la pantalla tiene que decir que no está, no inventarlo.
    """
    _asegurar_columnas_cartera(conn)
    filas = conn.execute(
        f"SELECT {', '.join(COLUMNAS)} FROM trading_informe WHERE id = ?",
        (informe_id,),
    ).fetchall()
    if not filas:
        raise ErrorTrading(f"no hay ningún informe con id {informe_id}")

    datos = dict(zip(COLUMNAS, filas[0]))
    return _forma(
        datos["id"], datos["ticker"], datos["fecha"], datos["creado"],
        rating=datos["rating"], proveedor=datos["proveedor"],
        modelo=datos["modelo"], tokens_entrada=datos["tokens_entrada"],
        tokens_salida=datos["tokens_salida"], llamadas=datos["llamadas"],
        error=datos["error"],
        cartera_incluida=datos["cartera_incluida"],
        escalado=datos["escalado"],
        secciones=_secciones(conn, datos["id"]),
    )


def informes(conn: sqlite3.Connection) -> list[dict]:
    """Los informes guardados, el más nuevo primero, sin sus secciones.

    Es la lista para la pantalla: traer las secciones de cada informe para
    pintar un índice sería trabajo que nadie lee.
    """
    _asegurar_columnas_cartera(conn)
    return [
        _forma(
            fila[0], fila[1], fila[2], fila[3], rating=fila[4],
            proveedor=fila[5], modelo=fila[6], tokens_entrada=fila[7],
            tokens_salida=fila[8], llamadas=fila[9], error=fila[10],
            cartera_incluida=fila[11], escalado=fila[12],
        )
        for fila in conn.execute(
            f"SELECT {', '.join(COLUMNAS)} FROM trading_informe "
            "ORDER BY creado DESC, id DESC"
        )
    ]
