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

Sin dependencias nuevas y sin imports cruzados entre módulos (ADR 003): sólo
`core`, la biblioteca estándar y el router.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from core.router import Peticion, Router

__all__ = ["ANALISTAS", "RATINGS", "debate"]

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

# S1: lo único que sale es dato público. No hay ninguna posición, cantidad ni
# importe en estos prompts, y la clasificación lo declara en el punto de origen.
CLASIFICACION = "public"

# S2: Mistral por el router que ya existe. `grande` es la clave lógica; el
# nombre real del modelo lo resuelve el router y no se escribe acá.
MODELO = "grande"
PROVEEDOR = "mistral"

TIMEOUT_S = 120.0

# La línea donde el gestor declara el rating. Es la única forma de leerlo: buscar
# una de las cinco palabras sueltas por el texto sería adivinar («no es una
# Venta» contiene «Venta»).
_ETIQUETA_RATING = re.compile(
    r"^[\s>*_#\-]*(?:rating|calificaci[oó]n|recomendaci[oó]n)"
    r"[\s*_]*[:\-–][\s*_]*(.+?)[\s*_]*$",
    re.IGNORECASE | re.MULTILINE,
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


def _contexto(argumentos: list[tuple[str, list[str]]],
              bloques: Mapping[str, str]) -> str:
    """Los argumentos primero y los informes al final.

    Los informes van al final a propósito: es lo último que lee el modelo, y lo
    último que lee es lo que menos se inventa. «Los informes de abajo» del
    prompt apunta a donde están de verdad.
    """
    partes = [parte for parte in (_bloque_argumentos(argumentos),
                                  _bloque_informes(bloques)) if parte]
    return "\n\n".join(partes)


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
            max_tokens: int) -> tuple[str, str]:
    """Un pedido al router. Devuelve `(texto, error)` y suma el uso medido.

    El uso se suma **antes** de mirar si salió bien: un rechazo devuelve
    `Uso()` y sumar cero es correcto; un fallo del transporte tampoco inventa
    tokens. Lo que no se hace nunca es estimar.
    """
    salida["uso"]["llamadas"] += 1
    try:
        resultado = router.enviar(
            Peticion(
                pregunta=pregunta,
                clasificacion=CLASIFICACION,
                contexto=contexto,
                modelo=MODELO,
                proveedor=PROVEEDOR,
                max_tokens=max_tokens,
                timeout=TIMEOUT_S,
            )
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
        aviso = (
            f" y los {salida_tokens} tokens de salida se fueron en razonamiento: "
            "subí max_tokens (M1c §4.1)"
            if salida_tokens
            else ""
        )
        return "", f"el proveedor devolvió una respuesta vacía{aviso}"
    return texto, ""


def _router_por_defecto() -> Router:
    """El router real, sin `conn`: el debate no escribe en la base.

    `core.config` se importa acá y no arriba para que este módulo se pueda
    importar sin cargar `.env`, que es lo que hace `config.cargar()`.
    """
    from core import config

    return Router.desde_config(config.cargar())


# --- Lo que se usa desde fuera -----------------------------------------------


def debate(informes: dict, *, router: Any = None, rondas: int = 1,
           max_tokens: int = 1200) -> dict:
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
