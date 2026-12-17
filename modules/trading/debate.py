"""El debate: alcista, bajista, riesgo y gestor, sobre los cuatro informes.

Cuatro etapas, cada una un pedido al **router** (`core.router`). Ninguna habla
con el proveedor por su cuenta y ninguna lee, imprime ni registra una clave:
la clave la resuelve `Router` desde el entorno (S2).

  - **Toro**: el mejor argumento a favor que permitan los informes.
  - **Oso**: el mejor argumento en contra, y rebate al toro.
  - **Riesgo**: qué supuestos sostiene cada posición y qué puede salir mal.
  - **Gestor**: la postura final y el `rating`, uno de los cinco valores.

`rondas` es cuántos intercambios toro/oso: `rondas=1` es uno de cada uno, y
`rondas=2` es una réplica por lado. El número de pedidos es `2 * rondas + 2`.

**La lección de L7, que es la razón de cómo están escritos los prompts.** En
TradingAgents el debate inventó cifras que ningún analista había producido, y
una regla que enumeraba las categorías prohibidas —cuota de mercado, múltiplos,
productos, clientes— las **primó**: `Blackwell` pasó de 3 a 15 menciones y
aparecieron cifras nuevas. Por eso acá no hay ninguna lista de lo prohibido.
Hay un principio, una vez, en cada prompt: «usa sólo los informes de abajo». Y
nada más. La invención no se arregla con el prompt: se audita después, cifra por
cifra, en la verificación (T6). Este módulo **produce** el debate; no lo juzga.

Los informes van al prompt **verbatim**: si se resumieran acá, habría un segundo
lugar donde se pierde información y la auditoría de T6 contrastaría contra un
texto que ya no es el del analista.

**Nunca lanza.** Un rechazo del router, una respuesta vacía o un proveedor caído
devuelven la misma forma con un `error` en español y los campos que sí salieron.
Si el toro salió y el oso no, el toro se conserva y el error dice qué falló.

**El `rating` no se adivina.** Se parsea de la respuesta del gestor; si no está,
es `""` y el error lo dice. Y si falla cualquiera de las tres etapas anteriores,
la decisión **no se pide**: un rating calculado sobre un debate incompleto es
peor que ningún rating.

**El uso es el medido, no el estimado** (S3). `uso` suma el `Resultado.uso` real
de cada pedido; `llamadas` cuenta los pedidos hechos al router, incluidos los
rechazados, porque un rechazo también es una llamada que el lector tiene que
poder ver.

**El debate dice quién lo escribió.** `proveedor` y `modelo` salen del
`Resultado` del router, no de una constante: si el router degrada a otro
proveedor, el informe lo muestra en vez de atribuirlo al que se pidió. Se guarda
el del último pedido que contestó bien; si ninguno lo hizo, los dos son `""`.

**El lote (T4, S4).** `debate_lote()` corre el mismo debate sobre N instrumentos
en una llamada por etapa, y cierra con un veredicto por ticker. Cada instrumento
va en **su** bloque rotulado, con sus cuatro informes adentro, y el formato de la
respuesta es fijo y se parsea en Python: una línea por ticker con `comprar`,
`mantener` o `vender` y el motivo. Un ticker sin línea queda en `faltantes` y no
se inventa: ni `mantener` por defecto, ni un veredicto vacío que parezca
presente. El debate de un solo instrumento no cambia: el lote es un camino
aparte, no una opción del mismo.

Sin dependencias nuevas y sin imports cruzados entre módulos (ADR 003): sólo
`core`, la biblioteca estándar y el router.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from core.router import Peticion, Router

from . import respaldo

__all__ = ["ANALISTAS", "RATINGS", "VEREDICTOS", "debate", "debate_lote"]

# Los cuatro informes, en el orden en que se leen. Las claves son las del
# contrato de `debate()`.
ANALISTAS = ("tecnico", "fundamentales", "noticias", "sentimiento")

TITULOS = {
    "tecnico": "Analista técnico",
    "fundamentales": "Analista de fundamentales",
    "noticias": "Analista de noticias",
    "sentimiento": "Analista de sentimiento",
}

# Los cinco valores admitidos de `rating`. Ni uno más: cualquier otra cosa es
# `""`, porque un rating inventado es una recomendación inventada.
RATINGS = ("Compra", "Sobreponderar", "Mantener", "Infraponderar", "Venta")

# Los tres veredictos del lote, que son las palabras de S1 («vender NVDA, comprar
# Apple, mantener Palantir»). Ni un nivel más, y no se traducen desde `RATINGS`:
# la escala de cinco es del debate de un instrumento y traducirla inventaría un
# matiz —«Sobreponderar»— que el usuario no pidió.
VEREDICTOS = ("comprar", "mantener", "vender")

# S1: lo único que sale es dato público. No hay ninguna posición, cantidad ni
# importe en estos prompts, y la clasificación lo declara en el punto de origen.
# `max_tokens` es un techo, no un gasto: una llamada que sale bien termina cuando
# el modelo termina, y subir el techo no cuesta un token más. Con 1.200 el modelo
# se quedaba sin margen después de razonar y devolvía vacío —el usuario lo vio en
# vivo: «el argumento alcista (ronda 1): el proveedor devolvió una respuesta vacía
# y los 1200 tokens de salida se fueron en razonamiento»—. 4.096 deja aire para el
# razonamiento más la respuesta sin cambiar el coste de las llamadas que ya
# funcionaban.
CLASIFICACION = "public"

# S2: Mistral por el router que ya existe.
#
# El modelo va por su **nombre concreto** y no por la clave lógica `grande`, que
# resuelve al primero de la lista. Medido con `scripts/puerta_debate.py`, el 13
# de noviembre de 2026, con el mismo pedido y 200 tokens de techo:
#
#   mistral-large-latest       VACÍO — los 200 se fueron en razonamiento
#   zai-glm-5-3-flash          VACÍO — los 200 se fueron en razonamiento
#   deepseek-v4-1-flash-1017   CONTESTA — 14 tokens de salida
#
# O sea: subir `max_tokens` no arreglaba nada, porque dos de los tres modelos no
# llegan a contestar por mucho techo que se les dé. El debate usa el único que
# contesta.
#
# `deepseek-v4-1-flash-1017` está en Public Preview y `providers.yaml` avisa de
# no construir dependencia sobre él. Acá se puede asumir: el debate **nunca
# lanza** y su fallo no se lleva el consejo —se pinta el motivo y el resto de la
# pantalla sigue—. Si mañana desaparece, se vuelve a medir con la misma puerta.
#
# Desde S8 el debate no elige un proveedor de pago: va por la cadena gratuita de
# `modules/trading/respaldo.py` (Groq → OpenRouter → Gemini), con el orden y los
# motivos explicados ahí. El tope de `max_tokens` y el riesgo de `content` vacío
# con un modelo de razonamiento siguen siendo la puerta que se mide: si el
# primero de la cadena contesta vacío, hay que volver a medir, no adivinar.

TIMEOUT_S = 120.0

# La línea donde el gestor declara el rating. Es la única forma de leerlo: buscar
# una de las cinco palabras sueltas por el texto sería adivinar («no es una
# Venta» contiene «Venta»).
_ETIQUETA_RATING = re.compile(
    r"^[\s>*_#\-]*(?:rating|calificaci[oó]n|recomendaci[oó]n)"
    r"[\s*_]*[:\-–][\s*_]*(.+?)[\s*_]*$",
    re.IGNORECASE | re.MULTILINE,
)

# La línea del veredicto del lote: el ticker, el separador, una de las tres
# palabras y el motivo. El ticker no se valida acá sino contra los que se
# pidieron, así que el patrón puede ser generoso con el adorno: `**NVDA**:
# vender — …` es la misma línea que `NVDA: vender — …`. El `\b` final impide que
# `comprando` pase por `comprar`: no se corrige por parecido, igual que el rating.
_LINEA_VEREDICTO = re.compile(
    r"^[\s>*_#\-•]*"
    r"(?P<ticker>[A-Za-z0-9.^=_]+(?:-[A-Za-z0-9.^=_]+)*)"
    r"[\s*_`]*[:\-–—][\s*_`]*"
    r"(?P<veredicto>comprar|mantener|vender)\b"
    r"[\s*_`]*(?:[—–\-:]\s*)?"
    r"(?P<motivo>.*)$",
    re.IGNORECASE,
)


# --- La forma de la salida ---------------------------------------------------


def _vacio() -> dict:
    """La forma que devuelve `debate()`, siempre la misma. Nunca lanza."""
    return {
        "toro": "",
        "oso": "",
        "riesgo": "",
        "decision": "",
        "rating": "",
        "proveedor": "",
        "modelo": "",
        "uso": {"entrada": 0, "salida": 0, "llamadas": 0},
        "error": "",
    }


def _fallo(salida: dict, error: str) -> dict:
    """El único sitio que escribe `error`: así no hay dos formatos de fallo."""
    salida["error"] = error
    return salida


# --- Validación --------------------------------------------------------------


def _validar_rondas(rondas: object) -> str:
    """`rondas` tiene que ser un entero de al menos 1. Nada de 0 ni de 1.5.

    Un booleano es un entero en Python (`True == 1`), así que se rechaza aparte:
    `rondas=True` no es una decisión, es un error de quien llama.
    """
    if isinstance(rondas, bool) or not isinstance(rondas, int):
        return (
            f"'rondas' tiene que ser un entero, y llegó {type(rondas).__name__}: "
            "no se hace ninguna llamada"
        )
    if rondas < 1:
        return (
            f"'rondas' tiene que ser al menos 1, y llegó {rondas}: "
            "no se hace ninguna llamada"
        )
    return ""


# --- Los informes, legibles y verbatim ---------------------------------------


def _lineas(datos: Mapping, sangria: int = 0) -> list[str]:
    """Un dict en líneas `clave: valor`, con los anidados indentados.

    No se resume nada: se cambia la forma, no el contenido. Un `None` se escribe
    «sin dato», que es lo que significa en los cuatro analistas —`None` es «no
    hay dato presentado», nunca cero—.
    """
    prefijo = "  " * sangria
    salida: list[str] = []
    for clave, valor in datos.items():
        nombre = str(clave)
        if isinstance(valor, Mapping):
            if valor:
                salida.append(f"{prefijo}{nombre}:")
                salida.extend(_lineas(valor, sangria + 1))
            else:
                salida.append(f"{prefijo}{nombre}: sin dato")
        elif isinstance(valor, (list, tuple)):
            if not valor:
                salida.append(f"{prefijo}{nombre}: sin dato")
                continue
            salida.append(f"{prefijo}{nombre}:")
            for elemento in valor:
                if isinstance(elemento, Mapping):
                    salida.append(f"{prefijo}  -")
                    salida.extend(_lineas(elemento, sangria + 2))
                else:
                    salida.append(f"{prefijo}  - {_texto(elemento)}")
        else:
            salida.append(f"{prefijo}{nombre}: {_texto(valor)}")
    return salida


def _texto(valor: object) -> str:
    if valor is None:
        return "sin dato"
    if isinstance(valor, str):
        return valor.strip() or "sin dato"
    return str(valor)


def _render(informe: object) -> str:
    """Un informe como texto, con la forma que traiga.

    Acepta `str` (se usa tal cual, sólo sin espacios de los extremos) y `dict`
    (se renderiza legible). Cualquier otra cosa se convierte a texto en vez de
    reventar: el debate es la última etapa, no el lugar donde se valida el
    formato de los analistas.
    """
    if informe is None:
        return ""
    if isinstance(informe, str):
        return informe.strip()
    if isinstance(informe, Mapping):
        return "\n".join(_lineas(informe)).strip()
    if isinstance(informe, (list, tuple)):
        partes = [_render(elemento) for elemento in informe]
        return "\n".join(parte for parte in partes if parte).strip()
    return str(informe).strip()


def _bloque_informes(bloques: Mapping[str, str]) -> str:
    """Los cuatro informes, cada uno con su título, tal como llegaron.

    Un informe vacío se escribe «sin datos» en vez de desaparecer: que el
    sentimiento no respondió es información, y el debate tiene que poder decir
    que no la tiene en vez de rellenar el hueco.
    """
    lineas = ["INFORMES DE LOS ANALISTAS", ""]
    for clave in ANALISTAS:
        lineas.append(f"--- {TITULOS[clave]} ---")
        lineas.append(bloques.get(clave) or "sin datos")
        lineas.append("")
    return "\n".join(lineas).rstrip()


def _bloque_argumentos(argumentos: list[tuple[str, list[str]]]) -> str:
    """Lo ya argumentado, por ronda. Vacío si es la primera etapa."""
    lineas: list[str] = []
    for titulo, textos in argumentos:
        for numero, texto in enumerate(textos, 1):
            lineas.append(f"--- {titulo}, ronda {numero} ---")
            lineas.append(texto)
            lineas.append("")
    if not lineas:
        return ""
    return "\n".join(["DEBATE HASTA AHORA", ""] + lineas).rstrip()


def _contexto_con(argumentos: list[tuple[str, list[str]]],
                  informes: str) -> str:
    """Los argumentos primero y los informes —ya renderizados— al final.

    Existe separado de `_contexto()` para que el lote pueda poner su propio
    bloque rotulado sin un segundo lugar donde se decida el orden: el orden es
    el mismo para un instrumento y para N, y está escrito una sola vez.
    """
    partes = [parte for parte in (_bloque_argumentos(argumentos),
                                  informes) if parte]
    return "\n\n".join(partes)


def _contexto(argumentos: list[tuple[str, list[str]]],
              bloques: Mapping[str, str]) -> str:
    """Los argumentos primero y los informes al final.

    Los informes van al final a propósito: es lo último que lee el modelo, y lo
    último que lee es lo que menos se inventa. «Los informes de abajo» del
    prompt apunta a donde están de verdad.
    """
    return _contexto_con(argumentos, _bloque_informes(bloques))


def _bloque_lote(lotes: Mapping[str, Mapping[str, str]]) -> str:
    """Un bloque rotulado por instrumento, con los cuatro informes adentro.

    El rótulo va **afuera** de `_bloque_informes()` y no adentro: así el formato
    de los cuatro informes es uno solo —el mismo del debate de un instrumento— y
    no hay un segundo formateador que se pueda desincronizar. Lo que el rótulo
    garantiza es que un número de un ticker no pueda leerse como si fuera del
    vecino, que es el cruce que T5 audita después.
    """
    partes: list[str] = []
    for ticker, bloques in lotes.items():
        partes.append(f"=== INSTRUMENTO {ticker} ===")
        partes.append("")
        partes.append(_bloque_informes(bloques))
        partes.append("")
    return "\n".join(partes).rstrip()


# --- Los prompts -------------------------------------------------------------

# Una sola frase de principio, la misma en las cuatro etapas, y ninguna lista de
# lo prohibido: en L7 nombrar las categorías prohibidas las primó.

_PRINCIPIO = (
    "Usa sólo los informes de los analistas que van al final: si un dato no está "
    "en ellos, no lo afirmes."
)

_ESPANOL = "Responde en español, en prosa, en 200 palabras o menos."


def _pregunta_toro(ronda: int) -> str:
    encargo = (
        "Construye el mejor argumento alcista que permitan los informes."
        if ronda == 1
        else "Rebate el argumento bajista anterior y refuerza el argumento alcista."
    )
    return (
        "Eres el investigador alcista de un debate de inversión.\n\n"
        f"{encargo} {_PRINCIPIO}\n\n"
        f"{_ESPANOL} No repitas los informes."
    )


def _pregunta_oso(ronda: int) -> str:
    encargo = (
        "Construye el mejor argumento bajista que permitan los informes y rebate "
        "el argumento alcista."
        if ronda == 1
        else "Rebate la réplica alcista anterior y refuerza el argumento bajista."
    )
    return (
        "Eres el investigador bajista del mismo debate.\n\n"
        f"{encargo} {_PRINCIPIO}\n\n"
        f"{_ESPANOL} No repitas los informes."
    )


def _pregunta_riesgo() -> str:
    return (
        "Eres el analista de riesgo del mismo debate.\n\n"
        "Discute el riesgo de las dos posiciones: qué supone cada una, qué puede "
        "salir mal en cada caso y qué queda por saber. "
        f"{_PRINCIPIO}\n\n"
        f"{_ESPANOL}"
    )


def _pregunta_gestor() -> str:
    valores = ", ".join(RATINGS[:-1]) + " o " + RATINGS[-1]
    return (
        "Eres el gestor que cierra el debate.\n\n"
        "Con los argumentos y los informes de abajo, decide la postura y explica "
        f"en qué se sostiene. {_PRINCIPIO}\n\n"
        f"{_ESPANOL} Termina con una única línea con este formato:\n\n"
        "Rating: Mantener\n\n"
        f"donde el valor es exactamente una de estas cinco palabras: {valores}."
    )


def _pregunta_gestor_lote(tickers: list[str]) -> str:
    """El cierre del lote: una línea por instrumento, con el formato fijo.

    El ejemplo usa el primer ticker del lote y no uno inventado: un ejemplo con
    un ticker que no está en los bloques invita a que el modelo conteste por ese,
    y el lote devolvería un veredicto que nadie pidió.
    """
    ejemplo = f"{tickers[0]}: mantener — el motivo, en una frase"
    return (
        "Eres el gestor que cierra el debate sobre varios instrumentos a la vez.\n\n"
        "Cada instrumento tiene su bloque rotulado, con los informes de sus cuatro "
        "analistas. Decide la postura de cada instrumento por separado, sin cruzar "
        f"los datos de un bloque con el veredicto de otro. {_PRINCIPIO}\n\n"
        f"Los instrumentos son: {', '.join(tickers)}.\n\n"
        f"{_ESPANOL} Termina con una única línea por instrumento, con este formato "
        "exacto:\n\n"
        f"{ejemplo}\n\n"
        "donde el ticker es el del rótulo de su bloque, el veredicto es exactamente "
        "una de estas tres palabras: comprar, mantener o vender, y después del "
        "guion va el motivo en una frase. Una línea por instrumento, ni una más."
    )


# --- El rating ---------------------------------------------------------------


def _limpiar(valor: str) -> str:
    """Saca el adorno de markdown y la puntuación de los extremos."""
    limpio = valor.strip().strip("*_`\"'“”«»").strip()
    return limpio.rstrip(".;,:·-–").strip()


def _rating(texto: str) -> str:
    """El rating declarado en la respuesta del gestor, o `""`.

    Sólo se acepta la línea etiquetada (`Rating:`, `Calificación:`,
    `Recomendación:`). Se toma la **última**, que es la conclusión. El valor
    tiene que ser uno de los cinco, o empezar por uno de ellos seguido de algo
    que no sea una letra (`Compra (con reservas)` vale; `Comprar` no, porque no
    es uno de los cinco y no se corrige por parecido).
    """
    encontrados = _ETIQUETA_RATING.findall(texto or "")
    if not encontrados:
        return ""
    valor = _limpiar(encontrados[-1])
    if not valor:
        return ""
    minusculas = valor.lower()
    for rating in RATINGS:
        patron = rating.lower()
        if minusculas == patron:
            return rating
        if minusculas.startswith(patron) and not minusculas[len(patron)].isalpha():
            return rating
    return ""


# --- La llamada --------------------------------------------------------------


def _llamar(router: Any, salida: dict, *, pregunta: str, contexto: str,
            max_tokens: int, clasificacion: str = CLASIFICACION,
            escalado: Any = None, rotacion: int = 0) -> tuple[str, str]:
    """Un pedido al router. Devuelve `(texto, error)` y suma el uso medido.

    El uso se suma **antes** de mirar si salió bien: un rechazo devuelve
    `Uso()` y sumar cero es correcto; un fallo del transporte tampoco inventa
    tokens. Lo que no se hace nunca es estimar.
    """
    salida["uso"]["llamadas"] += 1
    try:
        resultado = respaldo.enviar(
            router,
            Peticion(
                pregunta=pregunta,
                clasificacion=clasificacion,
                contexto=contexto,
                max_tokens=max_tokens,
                timeout=TIMEOUT_S,
            ),
            escalado=escalado,
            inicio=rotacion,
        )
    except Exception as exc:  # noqa: BLE001 - nunca lanza: se devuelve el motivo
        return "", f"la llamada al router falló: {type(exc).__name__}: {exc}"

    uso = getattr(resultado, "uso", None)
    salida["uso"]["entrada"] += int(getattr(uso, "prompt_tokens", 0) or 0)
    salida["uso"]["salida"] += int(getattr(uso, "completion_tokens", 0) or 0)

    if getattr(resultado, "ok", False):
        # Quién generó el texto, tal como lo informa el router: el informe tiene
        # que poder decir de dónde salió. Se guarda el último que contestó bien;
        # una llamada fallida no borra el proveedor que sí respondió, y si
        # ninguna contesta las dos claves se quedan en "".
        proveedor = str(getattr(resultado, "proveedor", "") or "").strip()
        modelo = str(getattr(resultado, "modelo", "") or "").strip()
        if proveedor:
            salida["proveedor"] = proveedor
        if modelo:
            salida["modelo"] = modelo

    if not getattr(resultado, "ok", False):
        motivo = str(getattr(resultado, "error", "") or "").strip()
        return "", f"el router rechazó el pedido: {motivo or 'sin motivo'}"

    texto = str(getattr(resultado, "respuesta", "") or "").strip()
    if not texto:
        salida_tokens = int(getattr(uso, "completion_tokens", 0) or 0)
        # El aviso decía «subí max_tokens», y eso ya se hizo: de 1.200 a 4.096,
        # y el modelo se gastó los 4.096 razonando y no llegó a contestar. Subir
        # el techo otra vez es la misma apuesta que ya se perdió, así que el
        # mensaje dice lo que de verdad pasa y qué hace falta.
        aviso = (
            f" y los {salida_tokens} tokens de salida se fueron en razonamiento: "
            "el modelo no llegó a contestar. Subir el techo no lo arregla —ya se "
            "probó con 4.096 y volvió a pasar—: hace falta un modelo que "
            "responda sin razonar"
            if salida_tokens
            else ""
        )
        return "", f"el proveedor devolvió una respuesta vacía{aviso}"
    return texto, ""


def _vacio_lote() -> dict:
    """La forma que devuelve `debate_lote()`, siempre la misma. Nunca lanza."""
    return {
        "veredictos": {},
        "faltantes": [],
        "toro": "",
        "oso": "",
        "riesgo": "",
        "decision": "",
        "proveedor": "",
        "modelo": "",
        "uso": {"entrada": 0, "salida": 0, "llamadas": 0},
        "error": "",
    }


def _validar_lote(lotes: Mapping) -> tuple[dict[str, Mapping], str]:
    """Los tickers normalizados con sus informes, o el motivo del rechazo.

    Un ticker se normaliza a mayúsculas porque `nvda` y `NVDA` son el mismo
    instrumento: si las dos claves entraran, los informes de una pisarían los de
    la otra y el lote devolvería un veredicto con los datos equivocados. Por eso
    la colisión se rechaza en vez de resolverse por orden de llegada.
    """
    pedidos: dict[str, Mapping] = {}
    for ticker, informes in lotes.items():
        limpio = ticker.strip().upper() if isinstance(ticker, str) else ""
        if not limpio:
            return {}, (
                f"un instrumento del lote no tiene ticker: llegó {ticker!r}, y sin "
                "ticker no hay a quién atribuirle el veredicto"
            )
        if limpio in pedidos:
            return {}, (
                f"el ticker {limpio} aparece dos veces en el lote: los informes de "
                "uno pisarían los del otro"
            )
        if not isinstance(informes, Mapping):
            return {}, (
                f"los informes de {limpio} tienen que ser un diccionario, y "
                f"llegaron {type(informes).__name__}: no se hace ninguna llamada"
            )
        pedidos[limpio] = informes
    return pedidos, ""


def _leer_veredictos(texto: str, pedidos: list[str]) -> dict[str, dict]:
    """Los veredictos declarados, por ticker pedido. Lo que no está, no está.

    Se toma la **última** línea de cada ticker, que es la conclusión, igual que
    `_rating()`. Una línea de un ticker que no se pidió se descarta: el lote no
    lo preguntó, y aceptarla sería dejar que el modelo agregue instrumentos a la
    cartera del usuario.
    """
    conocidos = {ticker.upper(): ticker for ticker in pedidos}
    leidos: dict[str, dict] = {}
    for linea in (texto or "").splitlines():
        encontrado = _LINEA_VEREDICTO.match(linea)
        if not encontrado:
            continue
        ticker = conocidos.get(encontrado.group("ticker").strip().upper())
        if ticker is None:
            continue
        leidos[ticker] = {
            "veredicto": encontrado.group("veredicto").lower(),
            "motivo": _limpiar(encontrado.group("motivo")),
        }
    return leidos


def _router_por_defecto() -> Router:
    """El router real, sin `conn`: el debate no escribe en la base.

    `core.config` se importa acá y no arriba para que este módulo se pueda
    importar sin cargar `.env`, que es lo que hace `config.cargar()`.
    """
    from core import config

    return Router.desde_config(config.cargar())


# --- Lo que se usa desde fuera -----------------------------------------------


def debate(informes: dict, *, router: Any = None, rondas: int = 1,
           max_tokens: int = 4096) -> dict:
    """Corre el debate sobre los cuatro informes y devuelve la forma de siempre.

    `informes` es `{"tecnico", "fundamentales", "noticias", "sentimiento"}`, y
    cada valor puede ser un `str` (se usa tal cual) o un `dict` (se renderiza
    legible). Las claves que falten se dicen «sin datos» en el prompt; no se
    rellenan.

    `router` se inyecta para poder probar sin red: cualquier objeto con
    `.enviar(Peticion)`. Por defecto se construye con `config.cargar()` y
    `Router.desde_config`, sin conexión, así que no escribe en la base.

    `rondas` es cuántos intercambios toro/oso; `2 * rondas + 2` pedidos.

    Nunca lanza. Devuelve `toro`, `oso`, `riesgo`, `decision`, `rating` (uno de
    los cinco o `""`), `proveedor` y `modelo` (los del último `Resultado` que
    contestó bien, `""` si ninguno), `uso` (medido, sumado por pedido) y `error`
    (`""` en éxito). Si falla cualquiera de las tres primeras etapas, la decisión
    no se pide y el `rating` queda en `""`.
    """
    salida = _vacio()
    errores: list[str] = []

    try:
        if not isinstance(informes, Mapping):
            return _fallo(
                salida,
                f"'informes' tiene que ser un diccionario, y llegó "
                f"{type(informes).__name__}: no se hace ninguna llamada",
            )

        motivo = _validar_rondas(rondas)
        if motivo:
            return _fallo(salida, motivo)

        bloques = {clave: _render(informes.get(clave)) for clave in ANALISTAS}
        if not any(bloques.values()):
            return _fallo(
                salida,
                "no hay ningún informe que debatir: los cuatro analistas "
                "llegaron vacíos y un debate sin datos es una invención",
            )

        if router is None:
            router = _router_por_defecto()

        toro: list[str] = []
        oso: list[str] = []

        for ronda in range(1, rondas + 1):
            texto, error = _llamar(
                router, salida,
                pregunta=_pregunta_toro(ronda),
                contexto=_contexto([("Argumento alcista", toro),
                                    ("Argumento bajista", oso)], bloques),
                max_tokens=max_tokens,
            )
            if error:
                errores.append(f"el argumento alcista (ronda {ronda}): {error}")
                break
            toro.append(texto)

            texto, error = _llamar(
                router, salida,
                pregunta=_pregunta_oso(ronda),
                contexto=_contexto([("Argumento alcista", toro),
                                    ("Argumento bajista", oso)], bloques),
                max_tokens=max_tokens,
            )
            if error:
                errores.append(f"el argumento bajista (ronda {ronda}): {error}")
                break
            oso.append(texto)

        salida["toro"] = "\n\n".join(toro)
        salida["oso"] = "\n\n".join(oso)

        # Un debate al que le falta un lado no sostiene una recomendación: sin
        # las tres etapas no se pide la decisión, y el rating se queda en "".
        if not errores:
            texto, error = _llamar(
                router, salida,
                pregunta=_pregunta_riesgo(),
                contexto=_contexto([("Argumento alcista", toro),
                                    ("Argumento bajista", oso)], bloques),
                max_tokens=max_tokens,
            )
            if error:
                errores.append(f"la discusión de riesgo: {error}")
            else:
                salida["riesgo"] = texto

        if not errores:
            texto, error = _llamar(
                router, salida,
                pregunta=_pregunta_gestor(),
                contexto=_contexto([("Argumento alcista", toro),
                                    ("Argumento bajista", oso),
                                    ("Discusión de riesgo", [salida["riesgo"]])],
                                   bloques),
                max_tokens=max_tokens,
            )
            if error:
                errores.append(f"la decisión del gestor: {error}")
            else:
                salida["decision"] = texto
                salida["rating"] = _rating(texto)
                if not salida["rating"]:
                    errores.append(
                        "no se encontró el rating en la respuesta del gestor: se "
                        "esperaba una línea «Rating: " + "|".join(RATINGS) + "»"
                    )

        return _fallo(salida, "; ".join(errores))
    except Exception as exc:  # noqa: BLE001 - el contrato es no lanzar nunca
        return _fallo(salida, f"el debate falló: {type(exc).__name__}: {exc}")


# Límite aproximado de caracteres por tanda (~2.500-3.500 tokens con prompt
# compactado) para que las 4 etapas quepan bajo los 8.000 TPM gratuitos de Groq.
MAX_CARACTERES_TANDA = 10_000

_URL_NOTICIA = re.compile(r"\s+—\s+https?://\S+")
_MAX_TITULARES_COMPACTOS = 6
_MAX_MENSAJES_SENTIMIENTO = 4
_UMBRAL_COMPACTAR = 700
_MAX_SECCION_COMPACTA = 1_200


def _compactar_seccion(clave: str, texto: str) -> str:
    """Reduce ruido (URLs largas y decenas de mensajes de StockTwits) sin perder cifras.

    Los textos cortos (<= _UMBRAL_COMPACTAR) pasan intactos verbatim.
    """
    limpio = (texto or "").strip()
    if len(limpio) <= _UMBRAL_COMPACTAR:
        return limpio

    lineas = [l.rstrip() for l in limpio.splitlines() if l.strip()]
    if not lineas:
        return limpio

    if clave == "noticias":
        cabeza = lineas[0]
        titulares = [_URL_NOTICIA.sub("", l) for l in lineas[1:]][:_MAX_TITULARES_COMPACTOS]
        return "\n".join([cabeza] + titulares)

    if clave == "sentimiento":
        cabeza = lineas[0]
        mensajes = [l for l in lineas[1:] if l.lstrip().startswith("-")]
        clasificados = [
            l for l in mensajes
            if "[alcista]" in l.lower() or "[bajista]" in l.lower()
        ]
        elegidos = (clasificados or mensajes)[:_MAX_MENSAJES_SENTIMIENTO]
        recortados = [
            (l[:157].rstrip() + "…") if len(l) > 160 else l
            for l in elegidos
        ]
        return "\n".join([cabeza] + recortados)

    salida: list[str] = []
    total = 0
    for linea in lineas:
        if total and total + len(linea) + 1 > _MAX_SECCION_COMPACTA:
            break
        salida.append(linea)
        total += len(linea) + 1
    return "\n".join(salida)


def _compactar_lote(
    con_informes: Mapping[str, Mapping[str, str]],
) -> dict[str, dict[str, str]]:
    """Compacta cada sección verbal del lote para ahorrar tokens en las 4 etapas."""
    return {
        ticker: {
            clave: _compactar_seccion(clave, texto)
            for clave, texto in bloques.items()
        }
        for ticker, bloques in con_informes.items()
    }


def _partir_en_tandas(
    con_informes: Mapping[str, Mapping[str, str]],
    max_caracteres: int | None = None,
) -> list[dict[str, Mapping[str, str]]]:
    """Agrupa instrumentos en tandas acotadas por tamaño de prompt."""
    limite = MAX_CARACTERES_TANDA if max_caracteres is None else max_caracteres
    tandas: list[dict[str, Mapping[str, str]]] = []
    actual: dict[str, Mapping[str, str]] = {}
    tam_actual = 0

    for ticker, bloques in con_informes.items():
        tam = len(_bloque_lote({ticker: bloques}))
        if actual and tam_actual + tam > limite:
            tandas.append(actual)
            actual = {}
            tam_actual = 0
        actual[ticker] = bloques
        tam_actual += tam

    if actual:
        tandas.append(actual)
    return tandas


def _contexto_cartera_tanda(contexto_cartera: str, tickers: list[str]) -> str:
    """Recorta Q14 a los tickers de la tanda para no hinchar los prompts."""
    texto = (contexto_cartera or "").strip()
    cabecera = "CARTERA REAL DEL USUARIO (Q14):"
    if not texto.startswith(cabecera):
        return contexto_cartera

    objetivos = {t.strip().upper() for t in tickers if t.strip()}
    bloques = [b.strip() for b in texto[len(cabecera):].split("\n\n") if b.strip()]
    propios: list[str] = []
    for bloque in bloques:
        primera = bloque.splitlines()[0].strip()
        if not primera.startswith("POSICIÓN EN "):
            return contexto_cartera
        clave = primera[len("POSICIÓN EN "):].strip().upper()
        if clave in objetivos:
            propios.append(bloque)
    if not propios:
        return ""
    return f"{cabecera}\n\n" + "\n\n".join(propios)


def _contexto_memoria_tanda(contexto_memoria: str, tickers: list[str]) -> str:
    """Filtra las líneas de tesis por los tickers de la tanda manteniendo la calibración global."""
    texto = (contexto_memoria or "").strip()
    if not texto:
        return ""
    objetivos = {t.strip().upper() for t in tickers if t.strip()}
    mantener: list[str] = []
    for linea in texto.splitlines():
        s = linea.strip()
        if s.startswith("TESIS "):
            clave = s[len("TESIS "):].split(":", 1)[0].strip().upper()
            if clave in objetivos:
                mantener.append(linea)
        elif s.startswith("CALIBRACIÓN HISTÓRICA:") or s.startswith("MEMORIA Y CALIBRACIÓN:"):
            mantener.append(linea)
    if not any(l.strip().startswith(("TESIS ", "CALIBRACIÓN HISTÓRICA:")) for l in mantener):
        return ""
    return "\n".join(mantener)


def _debatir_tanda(
    con_informes: Mapping[str, Mapping[str, str]],
    *,
    router: Any,
    rondas: int,
    max_tokens: int,
    contexto_cartera: str,
    contexto_memoria: str = "",
    escalado: Any,
    rotacion: int,
) -> tuple[dict, list[str]]:
    """Ejecuta un debate completo sobre una tanda concreta."""
    salida = _vacio_lote()
    errores: list[str] = []
    tickers = list(con_informes)
    informes_texto = _bloque_lote(con_informes)
    clasif_lote = (
        "private" if (contexto_cartera or escalado is not None) else CLASIFICACION
    )
    if contexto_memoria:
        informes_texto = f"{informes_texto}\n\n{contexto_memoria.strip()}"
    if contexto_cartera:
        informes_texto = f"{informes_texto}\n\n{contexto_cartera.strip()}"

    toro: list[str] = []
    oso: list[str] = []

    for ronda in range(1, rondas + 1):
        texto, error = _llamar(
            router, salida,
            pregunta=_pregunta_toro(ronda),
            contexto=_contexto_con([("Argumento alcista", toro),
                                    ("Argumento bajista", oso)],
                                   informes_texto),
            max_tokens=max_tokens,
            clasificacion=clasif_lote,
            escalado=escalado,
            rotacion=rotacion,
        )
        if error:
            errores.append(f"el argumento alcista (ronda {ronda}): {error}")
            break
        toro.append(texto)

        texto, error = _llamar(
            router, salida,
            pregunta=_pregunta_oso(ronda),
            contexto=_contexto_con([("Argumento alcista", toro),
                                    ("Argumento bajista", oso)],
                                   informes_texto),
            max_tokens=max_tokens,
            clasificacion=clasif_lote,
            escalado=escalado,
            rotacion=rotacion,
        )
        if error:
            errores.append(f"el argumento bajista (ronda {ronda}): {error}")
            break
        oso.append(texto)

    salida["toro"] = "\n\n".join(toro)
    salida["oso"] = "\n\n".join(oso)

    if not errores:
        texto, error = _llamar(
            router, salida,
            pregunta=_pregunta_riesgo(),
            contexto=_contexto_con([("Argumento alcista", toro),
                                    ("Argumento bajista", oso)],
                                   informes_texto),
            max_tokens=max_tokens,
            clasificacion=clasif_lote,
            escalado=escalado,
            rotacion=rotacion,
        )
        if error:
            errores.append(f"la discusión de riesgo: {error}")
        else:
            salida["riesgo"] = texto

    if not errores:
        texto, error = _llamar(
            router, salida,
            pregunta=_pregunta_gestor_lote(tickers),
            contexto=_contexto_con([("Argumento alcista", toro),
                                    ("Argumento bajista", oso),
                                    ("Discusión de riesgo",
                                     [salida["riesgo"]])],
                                   informes_texto),
            max_tokens=max_tokens,
            clasificacion=clasif_lote,
            escalado=escalado,
            rotacion=rotacion,
        )
        if error:
            errores.append(f"la decisión del gestor: {error}")
        else:
            salida["decision"] = texto
            salida["veredictos"] = _leer_veredictos(texto, tickers)
            if not salida["veredictos"]:
                errores.append(
                    "la respuesta del gestor no trajo ningún veredicto: se "
                    "esperaba una línea por instrumento con el formato "
                    f"«{tickers[0]}: mantener — el motivo»"
                )

    return salida, errores


def debate_lote(lotes: Mapping[str, Mapping], *, router: Any = None,
                rondas: int = 1, max_tokens: int = 4096,
                contexto_cartera: str = "", contexto_memoria: str = "",
                escalado: Any = None) -> dict:
    """El mismo debate, sobre N instrumentos, con un veredicto por ticker.

    `lotes` es `{ticker: informes}`, y `informes` es exactamente lo que consume
    `debate()` para un instrumento: `{"tecnico", "fundamentales", "noticias",
    "sentimiento"}`, cada valor `str` (se usa tal cual) o `dict` (se renderiza
    legible). Los tickers se normalizan a mayúsculas y el lote se debate en el
    orden en que llegó.

    **Tandas acotadas y rotación de APIs gratuitas**: cuando el lote supera
    `MAX_CARACTERES_TANDA`, se divide automáticamente en tandas consecutivas y
    cada tanda rota el proveedor inicial en `respaldo.enviar` para respetar los
    límites TPM/cuota de las APIs gratuitas sin perder veredictos.

    Nunca lanza. Devuelve `veredictos` (`{ticker: {"veredicto", "motivo"}}`),
    `faltantes` (los tickers sin veredicto, en el orden en que se pidieron),
    `toro`, `oso`, `riesgo`, `decision`, `proveedor`, `modelo`, `uso` (medido,
    sumado por pedido) y `error` (`""` en éxito).
    """
    salida = _vacio_lote()
    errores: list[str] = []
    avisos: list[str] = []

    try:
        if not isinstance(lotes, Mapping):
            return _fallo(
                salida,
                f"'lotes' tiene que ser un diccionario de ticker a informes, y "
                f"llegó {type(lotes).__name__}: no se hace ninguna llamada",
            )

        motivo = _validar_rondas(rondas)
        if motivo:
            return _fallo(salida, motivo)

        pedidos, invalido = _validar_lote(lotes)
        if invalido:
            return _fallo(salida, invalido)
        if not pedidos:
            return _fallo(
                salida,
                "no se pidió ningún instrumento: un lote vacío no es un debate",
            )

        renderizados = {
            ticker: {clave: _render(informes.get(clave)) for clave in ANALISTAS}
            for ticker, informes in pedidos.items()
        }
        con_informes = {
            ticker: bloques
            for ticker, bloques in renderizados.items()
            if any(bloques.values())
        }
        sin_informes = [ticker for ticker in pedidos if ticker not in con_informes]
        salida["faltantes"] = list(pedidos)

        if not con_informes:
            return _fallo(
                salida,
                "no hay ningún informe que debatir: los cuatro analistas "
                "llegaron vacíos en todos los instrumentos del lote, y un debate "
                "sin datos es una invención",
            )
        if sin_informes:
            avisos.append(
                "no se debatió " + ", ".join(sin_informes) + ": sus cuatro "
                "informes llegaron vacíos"
            )

        if router is None:
            router = _router_por_defecto()

        tandas = _partir_en_tandas(_compactar_lote(con_informes))
        partes_toro: list[str] = []
        partes_oso: list[str] = []
        partes_riesgo: list[str] = []
        partes_decision: list[str] = []

        for idx, tanda in enumerate(tandas):
            ctx_tanda = (
                _contexto_cartera_tanda(contexto_cartera, list(tanda))
                if len(tandas) > 1
                else contexto_cartera
            )
            ctx_mem_tanda = (
                _contexto_memoria_tanda(contexto_memoria, list(tanda))
                if len(tandas) > 1
                else contexto_memoria
            )
            parcial, errs = _debatir_tanda(
                tanda,
                router=router,
                rondas=rondas,
                max_tokens=max_tokens,
                contexto_cartera=ctx_tanda,
                contexto_memoria=ctx_mem_tanda,
                escalado=escalado,
                rotacion=idx,
            )
            salida["uso"]["entrada"] += parcial["uso"]["entrada"]
            salida["uso"]["salida"] += parcial["uso"]["salida"]
            salida["uso"]["llamadas"] += parcial["uso"]["llamadas"]
            if parcial["proveedor"]:
                salida["proveedor"] = parcial["proveedor"]
            if parcial["modelo"]:
                salida["modelo"] = parcial["modelo"]
            salida["veredictos"].update(parcial["veredictos"])

            prefijo = f"[Tanda {idx + 1}: {', '.join(tanda)}]\n" if len(tandas) > 1 else ""
            if parcial["toro"]:
                partes_toro.append(prefijo + parcial["toro"])
            if parcial["oso"]:
                partes_oso.append(prefijo + parcial["oso"])
            if parcial["riesgo"]:
                partes_riesgo.append(prefijo + parcial["riesgo"])
            if parcial["decision"]:
                partes_decision.append(prefijo + parcial["decision"])
            if errs:
                etiqueta = f"tanda {idx + 1} ({', '.join(tanda)}): " if len(tandas) > 1 else ""
                errores.extend(etiqueta + e for e in errs)

        salida["toro"] = "\n\n".join(partes_toro)
        salida["oso"] = "\n\n".join(partes_oso)
        salida["riesgo"] = "\n\n".join(partes_riesgo)
        salida["decision"] = "\n\n".join(partes_decision)

        salida["faltantes"] = [
            ticker for ticker in pedidos if ticker not in salida["veredictos"]
        ]
        sin_motivo = [
            ticker for ticker, leido in salida["veredictos"].items()
            if not leido["motivo"]
        ]
        if sin_motivo:
            errores.append(
                "el veredicto de " + ", ".join(sin_motivo) + " llegó sin motivo: "
                "se conserva el veredicto y se dice que falta el porqué"
            )

        return _fallo(salida, "; ".join(avisos + errores))
    except Exception as exc:  # noqa: BLE001 - el contrato es no lanzar nunca
        return _fallo(
            salida, f"el debate por lotes falló: {type(exc).__name__}: {exc}"
        )

