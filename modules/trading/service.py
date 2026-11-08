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

**Nunca lanza.** Ni una etapa, ni el debate, ni el guardado: cualquier fallo
inesperado se convierte en un error en español dentro del resultado.

Sin FastAPI y sin Jinja: este archivo se prueba solo, y por eso se prueba.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_EVEN, Decimal

from . import citas, debate, fundamentales, indicadores, noticias, sentimiento
from . import verificacion

__all__ = [
    "COLUMNAS",
    "ErrorTrading",
    "SECCIONES",
    "TABLAS",
    "analizar",
    "guardar",
    "informe",
    "informes",
]

# Las diez secciones de un informe, en el orden en que se leen. Es una lista
# cerrada: `guardar` rechaza una sección que no esté acá, para que la pantalla
# nunca tenga que adivinar qué puede aparecer.
SECCIONES = (
    "tecnico",
    "fundamentales",
    "noticias",
    "sentimiento",
    "toro",
    "oso",
    "riesgo",
    "decision",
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
        error          TEXT NOT NULL DEFAULT ''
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
           error: str = "", secciones: dict | None = None) -> dict:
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
        "secciones": dict(secciones or {}),
    }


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


def _una_auditoria(textos: dict, informes: dict, *, titulo: str, campo: str,
                   etiqueta: tuple[str, str], funcion,
                   omitidas: tuple[str, str] | None = None,
                   con_otros_textos: bool = False) -> str:
    """Una auditoría sobre cada texto del debate, con su veredicto por texto.

    El detalle importa: decir «2 sin respaldo» sin decir cuáles obliga a leer el
    debate entero para encontrarlos, que es justo lo que la auditoría evita.

    `campo` es la clave de la lista en el resultado de la auditoría (`cifras`,
    `citas`) y `etiqueta` cómo se nombra en singular y en plural, para que el
    texto diga «1 cita auditada» y no «1 citas auditadas».

    `omitidas` nombra el contador de lo que no se auditó (las citas demasiado
    cortas): el lector tiene que saber que se saltaron, no que pasaron.

    `con_otros_textos` resuelve la cita interna: el oso repite una frase del toro
    y eso no es una fabricación. Pero el contexto es **las otras** secciones, no
    la propia: si se incluyera la suya, una frase inventada quedaría «respaldada»
    por el mismo texto que la inventó, y la auditoría dejaría de ver justo lo que
    existe para ver.
    """
    if not any(texto.strip() for texto in textos.values()):
        return f"{titulo}: no hay debate que auditar."

    lineas: list[str] = []
    total = sin_respaldo = saltadas = 0
    for clave, texto in textos.items():
        if not texto.strip():
            lineas.append(f"- {clave}: sin texto.")
            continue
        contexto = informes
        if con_otros_textos:
            contexto = {**informes, **{
                otra: cuerpo for otra, cuerpo in textos.items() if otra != clave
            }}
        resultado = funcion(texto, contexto)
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


def _auditar(textos: dict, informes: dict) -> tuple[str, str]:
    """Las dos auditorías sobre los textos del debate.

    `verificar` audita cifras y `verificar_citas` audita frases entrecomilladas:
    una ve el cuánto y la otra el porqué, y por eso hacen falta las dos. Las dos
    dicen «sin respaldo», nunca «falso»: no saben si un número es verdad, sólo si
    está en el material que se le dio al modelo.
    """
    cifras = _una_auditoria(
        textos, informes,
        titulo="Auditoría de cifras", campo="cifras",
        etiqueta=("cifra auditada", "cifras auditadas"),
        funcion=verificacion.verificar,
    )
    # El debate se cita a sí mismo: el oso repite una frase del toro, el gestor
    # repite una del oso. Eso no es una fabricación, es una cita interna. Se
    # resuelve contra **las otras** secciones, nunca contra la propia: si el oso
    # se citara a sí mismo, una frase inventada quedaría respaldada por quien la
    # inventó y la auditoría se volvería ciega.
    citas_ = _una_auditoria(
        textos, informes,
        titulo="Auditoría de citas", campo="citas",
        etiqueta=("cita auditada", "citas auditadas"),
        funcion=citas.verificar_citas,
        omitidas=("omitida por corta", "omitidas por cortas"),
        con_otros_textos=True,
    )
    return cifras, citas_


# --- Lo que se usa desde fuera -----------------------------------------------


def analizar(ticker: str, *, conn: sqlite3.Connection, router=None,
             hasta: str | None = None, rondas: int = 1) -> dict:
    """Corre el análisis completo y lo guarda. Devuelve el informe guardado.

    `ticker` es el símbolo público (`AAPL`), no el nombre del instrumento en la
    cartera. `conn` es la conexión; `router` se inyecta para probar sin red y por
    defecto el debate construye el real; `hasta` es la fecha de análisis (ISO) y
    `rondas` cuántos intercambios del debate.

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

    for clave, etapa, argumentos in (
        ("tecnico", _etapa_tecnico, (conn, limpio)),
        ("fundamentales", _etapa_fundamentales, (limpio, hasta if not aviso else None)),
        ("noticias", _etapa_noticias, (limpio,)),
        ("sentimiento", _etapa_sentimiento, (limpio,)),
    ):
        texto, error, llamadas = _etapa(clave, etapa, *argumentos)
        textos[clave] = texto
        llamadas_red += llamadas
        if error:
            errores_etapa[clave] = error
            errores.append(f"{clave}: {error}")

    informes = {clave: textos[clave] for clave in ANALISTAS}

    if len(errores_etapa) == len(ANALISTAS):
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
    datos = {
        "ticker": limpio,
        "fecha": fecha,
        "creado": creado,
        "rating": str(resultado.get("rating") or ""),
        "proveedor": str(resultado.get("proveedor") or ""),
        "modelo": str(resultado.get("modelo") or ""),
        "tokens_entrada": int(uso.get("entrada") or 0),
        "tokens_salida": int(uso.get("salida") or 0),
        "llamadas": llamadas_red + int(uso.get("llamadas") or 0),
        "error": "; ".join(errores),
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
            error=(
                f"{datos['error']}; " if datos["error"] else ""
            ) + f"no se pudo guardar el informe: {type(exc).__name__}: {exc}",
            secciones=datos["secciones"],
        )

    return _forma(informe_id, **datos)


def guardar(conn: sqlite3.Connection, datos: dict) -> int:
    """Guarda un informe y sus diez secciones, y devuelve su id.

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

    # SAVEPOINT y no BEGIN: vale igual si la conexión ya está en una transacción
    # (los tests comparten una en memoria) o si va en autocommit (la app), y así
    # un fallo a medio escribir no deja un informe sin secciones.
    conn.execute("SAVEPOINT trading_guardar")
    try:
        cursor = conn.execute(
            "INSERT INTO trading_informe "
            "(ticker, fecha, creado, rating, proveedor, modelo, "
            " tokens_entrada, tokens_salida, llamadas, error) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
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
    """Las diez secciones de un informe, en el orden de `SECCIONES`.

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
    """Un informe con sus diez secciones. Falla si el id no existe.

    Levanta `ErrorTrading` (un `ValueError`) en vez de devolver un informe vacío:
    quien pinta la pantalla tiene que decir que no está, no inventarlo.
    """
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
        secciones=_secciones(conn, datos["id"]),
    )


def informes(conn: sqlite3.Connection) -> list[dict]:
    """Los informes guardados, el más nuevo primero, sin sus secciones.

    Es la lista para la pantalla: traer las diez secciones de cada informe para
    pintar un índice sería trabajo que nadie lee.
    """
    return [
        _forma(
            fila[0], fila[1], fila[2], fila[3], rating=fila[4],
            proveedor=fila[5], modelo=fila[6], tokens_entrada=fila[7],
            tokens_salida=fila[8], llamadas=fila[9], error=fila[10],
        )
        for fila in conn.execute(
            f"SELECT {', '.join(COLUMNAS)} FROM trading_informe "
            "ORDER BY creado DESC, id DESC"
        )
    ]
