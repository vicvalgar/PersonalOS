"""TutorIA: lo que estás leyendo, explicado en castellano y por partes.

Decisiones que no son de estilo (specs S1-S6 de `odd/tasks/tutor-lector.md`):

  - **Por partes ordenadas, no un párrafo denso** (S1). El modelo contesta con un
    encabezado `## Título` por parte y el servicio lo parte en una lista. La
    pantalla pinta esa lista en orden; no hay una segunda pasada para ordenarla.
  - **Todo en castellano** (S2). No es una preferencia del prompt: es la regla
    que se le pide al modelo, y por eso el texto de la pregunta la nombra dos
    veces —el resumen y los títulos—. El servicio no traduce nada por su cuenta:
    no sabe idiomas, sabe pedirlos.
  - **Cualquier texto** (S3). La entrada es un `str` y nada más. No hay corpus,
    ni fuente privilegiada, ni un caso especial: lo que el Lector pueda abrir es
    material del tutor, y quien lo abre es el shell, no este archivo.
  - **El motor es el MoE local y sólo él** (S4). El pedido se declara `private`
    —el modelo corre en este equipo, así que el texto no sale de los
    dispositivos del usuario (ADR 007 §2)— y nombra al proveedor local. Un local
    caído **no** degrada a la API: `private` no puede ir a un procesador externo,
    y el router falla cerrado con el motivo (S6).
  - **Una sola pasada** (S10). Este archivo hace un pedido y devuelve lo que
    vino. No encadena pasadas, no resume el resumen y no guarda nada (S9).

Sin FastAPI y sin Jinja: este archivo se prueba solo, y por eso se prueba.
"""

from __future__ import annotations

import re

from core.router import Peticion

# --- Qué se pide y a quién ----------------------------------------------------

# `private`: el texto que el usuario está leyendo se queda en sus dispositivos.
# El MoE corre en este equipo (S4), así que declararlo `internal` sería mentira en
# la dirección peligrosa: `internal` sí puede ir a un procesador de la UE, y con
# el modelo caído el router mandaría lo que estás leyendo a Mistral, que es
# exactamente lo que S4 prohíbe. `private` no tiene esa puerta.
CLASIFICACION = "private"

# El proveedor local se nombra a propósito, al revés que en papers. S4 no dice
# «un modelo local cualquiera»: dice el MoE de este equipo, y la API de Mistral no
# se usa para esto. Fijarlo es lo que convierte esa frase en una propiedad del
# código y no en una esperanza: si el proveedor no está configurado o no responde,
# el tutor lo dice (S6) en vez de contestar con otro modelo.
PROVEEDOR = "local-moe"

# La clave lógica del modelo, no un nombre de API: la resuelve el router.
MODELO = "grande"

# El router lanza `PresupuestoSalidaInsuficiente` si un proveedor local recibe
# menos de 2500 tokens de salida (M1c §4.1): un modelo de razonamiento con poco
# presupuesto devuelve `content` vacío sin error. Un resumen por partes es largo,
# así que 2500 es el suelo y no un número redondo.
MAX_TOKENS = 2500

# El plazo sale de la medición de T4: 396 tok/s de prefill y 36 tok/s de
# generación. Un texto de 30k tokens son ~76 s de prefill y 2500 tokens de salida
# son ~69 s, así que 240 s deja margen y sigue cortando un proveedor colgado.
TIMEOUT = 240.0

# Cuánto texto entra en la pasada. T4 mide que un paper entero (~40k tokens) cabe
# en una sola pasada; 120.000 caracteres son ~30k tokens y dejan sitio al prompt.
# Se acota en caracteres porque es lo que se puede medir antes de enviar.
MAX_ENTRADA = 120_000

# El módulo no guarda nada en esta rebanada: el resumen se lee y se tira (S9).
# La lista existe porque el contrato de módulo la pide y porque vacía es una
# afirmación: este módulo no tiene tablas.
TABLAS: list[str] = []

# El título de la parte que no trajo encabezado. Un modelo que contesta en prosa
# sigue sirviendo; tirar la respuesta por el formato sería peor que el formato.
TITULO_SIN_ENCABEZADO = "Resumen"

# El encabezado de una parte: `## Título`, de `#` a `######`, con el espacio que
# Markdown exige. Sin el espacio, `#hashtag` sería un título y no lo es.
_ENCABEZADO = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$")

# La pregunta. Las reglas están en imperativo y son las de la casa: castellano
# aunque la fuente esté en otro idioma (S2), partes con título (S1) y la regla de
# ignorancia —un dato que no está se dice, no se inventa— (regla dura 6).
_PREGUNTA = (
    "Eres el tutor del usuario: le explicas lo que está leyendo.\n\n"
    "Al final va el texto, entre las marcas [TEXTO] y [/TEXTO]. Explícamelo en "
    "partes ordenadas, de la primera a la última, para que se entienda de una "
    "pasada.\n\n"
    "Formato exacto, y nada más:\n"
    "## Título de la primera parte\n"
    "El cuerpo de la primera parte, en uno o dos párrafos separados por una "
    "línea en blanco.\n"
    "## Título de la segunda parte\n"
    "El cuerpo de la segunda parte.\n\n"
    "Reglas:\n"
    "- Entre tres y seis partes. Ni una sola tirada ni veinte migajas.\n"
    "- Cada parte lleva su título, y el título dice de qué va esa parte.\n"
    "- El orden es el del texto: no reordenes las ideas.\n"
    "- Todo en castellano, aunque el texto esté en otro idioma. Los títulos "
    "también van en castellano.\n"
    "- Usa sólo lo que está en el texto. Si un dato no aparece, dilo en vez de "
    "suponerlo: no inventes cifras, nombres ni citas.\n"
    "- No repitas el texto: explícalo.\n"
)


def _router_por_defecto(conn=None):
    """El router real, con la configuración del proyecto.

    `core.config` se importa acá y no arriba para que el módulo se pueda importar
    sin cargar `.env`, que es lo que hace `config.cargar()`.

    Sin `conn` no se registra nada, y eso es lo correcto para `estado()`: mirar si
    el modelo está levantado no es una llamada que auditar. La pasada sí lo es, y
    por eso `resumir` pasa la conexión cuando la tiene.
    """
    from core import config
    from core.router import Router

    return Router.desde_config(config.cargar(), conn=conn)


# --- La forma del resultado ---------------------------------------------------


def fallo(motivo: str, *, fuente: str = "") -> dict:
    """La forma del resumen cuando no hay resumen, con su motivo en castellano.

    Siempre la misma forma —`ok`, `partes`, `motivo`, `modelo`, `fuente`,
    `clasificacion`— para que quien pinte la pantalla no tenga que preguntar si
    hubo resumen antes de leer `partes`. Vive acá y no en el shell porque es la
    forma del comando, y así el servicio y la ruta no pueden discrepar.
    """
    return {
        "ok": False,
        "partes": [],
        "motivo": motivo,
        "modelo": "",
        "fuente": fuente,
        "clasificacion": CLASIFICACION,
    }


# --- La entrada ---------------------------------------------------------------


def acotar(texto: str) -> tuple[str, bool]:
    """El texto que entra en la pasada, y si se recortó.

    El recorte se devuelve como dato y no se aplica en silencio: un texto cortado
    a mitad de frase, sin avisar, deja al modelo razonando sobre algo que no está
    (ADR 006 §3). Quien lo pinta lo dice.
    """
    limpio = str(texto or "").strip()
    if len(limpio) <= MAX_ENTRADA:
        return limpio, False
    return limpio[:MAX_ENTRADA].rstrip(), True


def contexto(texto: str, *, truncado: bool = False) -> str:
    """El texto etiquetado con su fuente, que es lo que viaja.

    ADR 006 §3: todo fragmento que entra en el contexto va etiquetado, o el modelo
    se inventa de dónde salió. Acá la fuente es el texto mismo, y las marcas
    `[TEXTO]` son las que la pregunta nombra.
    """
    partes = ["[TEXTO]", texto, "[/TEXTO]"]
    if truncado:
        partes.append(
            f"[AVISO: el texto venía más largo y está recortado a {MAX_ENTRADA} "
            f"caracteres; lo que sigue después del corte no está aquí]"
        )
    return "\n".join(partes)


# --- La respuesta -------------------------------------------------------------


def _titulo(crudo: str) -> str:
    """El título de una parte, sin la decoración de Markdown que no se lee.

    No se reescribe ni se capitaliza: el título es del modelo, y cambiarlo sería
    atribuirle palabras que no escribió. Sólo se le quitan los asteriscos, las
    comillas invertidas y los dos puntos del final, que en pantalla sobran.
    """
    limpio = str(crudo or "").strip().strip("*_`").strip().rstrip(":").strip()
    return limpio or TITULO_SIN_ENCABEZADO


def _parrafos(lineas: list[str]) -> list[str]:
    """Los párrafos de una parte: una línea en blanco separa, un salto no.

    Los modelos envuelven las líneas al escribir, así que un salto suelto no es un
    párrafo nuevo: unirlo es lo que evita una parte con veinte renglones de una
    frase cada uno.
    """
    parrafos: list[str] = []
    actual: list[str] = []
    for linea in lineas:
        if linea.strip():
            actual.append(linea.strip())
        elif actual:
            parrafos.append(" ".join(actual))
            actual = []
    if actual:
        parrafos.append(" ".join(actual))
    return parrafos


def partes_de(respuesta: str) -> list[dict]:
    """Parte la respuesta del modelo en partes ordenadas, cada una con su título.

    S1: lo que el usuario pidió es un resumen estructurado por partes, no un
    párrafo denso. El formato se pide en `_PREGUNTA` y se lee acá; si el modelo no
    lo respeta, la respuesta no se tira: lo que haya antes del primer encabezado
    es la primera parte, y se titula «Resumen». Una parte sin cuerpo no se pinta
    —un título suelto no explica nada—, y por eso una respuesta de sólo títulos
    devuelve una lista vacía en vez de una pantalla con seis encabezados.
    """
    bloques: list[dict] = []
    actual: dict | None = None
    for linea in str(respuesta or "").splitlines():
        coincide = _ENCABEZADO.match(linea)
        if coincide:
            actual = {"titulo": _titulo(coincide.group(1)), "lineas": []}
            bloques.append(actual)
            continue
        if actual is None:
            if not linea.strip():
                continue
            actual = {"titulo": TITULO_SIN_ENCABEZADO, "lineas": []}
            bloques.append(actual)
        actual["lineas"].append(linea)

    partes: list[dict] = []
    for bloque in bloques:
        parrafos = _parrafos(bloque["lineas"])
        if parrafos:
            partes.append({"titulo": bloque["titulo"], "parrafos": parrafos})
    return partes


# --- Los dos verbos -----------------------------------------------------------


def resumir(texto: str, *, router=None, fuente: str = "") -> dict:
    """Una pasada sobre el texto, y la explicación por partes.

    **Nunca levanta.** Un texto vacío, un rechazo del router, un proveedor caído,
    una respuesta vacía o una excepción del transporte vuelven como `motivo` en
    castellano, y la pantalla sigue respondiendo (S6, ADR 003 regla 1).

    **Una sola pasada** (S10): un pedido, una respuesta. Si el usuario después
    pregunta algo, eso será otro pedido explícito y otra pasada; acá no hay
    encadenamiento ni memoria entre llamadas.

    Devuelve `{"ok", "partes", "motivo", "modelo", "fuente", "clasificacion"}`.
    `partes` es una lista ordenada de `{"titulo", "parrafos"}`, y `modelo` es el
    que contestó de verdad, para que la explicación no se lea como si la hubiera
    escrito el texto.
    """
    limpio = str(texto or "").strip()
    if not limpio:
        return fallo(
            "No hay texto que resumir: pegá el texto o elegí algo del Lector",
            fuente=fuente,
        )

    recortado, truncado = acotar(limpio)
    try:
        if router is None:
            router = _router_por_defecto()
        resultado = router.enviar(
            Peticion(
                pregunta=_PREGUNTA,
                clasificacion=CLASIFICACION,
                contexto=contexto(recortado, truncado=truncado),
                modelo=MODELO,
                max_tokens=MAX_TOKENS,
                timeout=TIMEOUT,
                proveedor=PROVEEDOR,
            )
        )
    except Exception as exc:  # noqa: BLE001 - nunca lanza: se devuelve el motivo
        return fallo(
            f"No se pudo resumir: {type(exc).__name__}: {exc}", fuente=fuente
        )

    if not getattr(resultado, "ok", False):
        motivo = str(getattr(resultado, "error", "") or "").strip() or "sin motivo"
        return fallo(f"No se pudo resumir: {motivo}", fuente=fuente)

    respuesta = str(getattr(resultado, "respuesta", "") or "").strip()
    if not respuesta:
        # Una respuesta vacía no es un rechazo: el proveedor estaba y contestó.
        # Si gastó tokens de salida, se fueron en razonamiento (M1c §4.1) y el
        # aviso lo dice, porque el arreglo es otro `max_tokens` y no otro modelo.
        gastados = int(
            getattr(getattr(resultado, "uso", None), "completion_tokens", 0) or 0
        )
        aviso = (
            f" y los {gastados} tokens de salida se fueron en razonamiento: "
            "subí max_tokens (M1c §4.1)"
            if gastados
            else ""
        )
        return fallo(
            f"No se pudo resumir: el modelo devolvió una respuesta vacía{aviso}",
            fuente=fuente,
        )

    partes = partes_de(respuesta)
    if not partes:
        return fallo(
            "No se pudo resumir: el modelo contestó sin nada que leer", fuente=fuente
        )

    return {
        "ok": True,
        "partes": partes,
        "motivo": "",
        "modelo": str(getattr(resultado, "modelo", "") or "").strip() or MODELO,
        "fuente": fuente,
        "clasificacion": CLASIFICACION,
    }


def estado(*, router=None) -> dict:
    """Si el tutor puede resumir ahora mismo, y si no, por qué (S6).

    Se apoya en `Router.disponible`, que hace la misma selección que un envío
    —incluido el chequeo de salud de los locales (ADR 007 §3)— y no manda nada:
    mirar si el modelo está levantado no puede costar una pasada ni dejar una fila
    en el registro.

    **Nunca levanta.** Una configuración rota o un transporte que revienta
    devuelven el motivo, porque esta consulta es la que pinta la pantalla.
    """
    salida = {"ok": False, "proveedor": "", "modelo": "", "endpoint": "", "motivo": ""}
    try:
        if router is None:
            router = _router_por_defecto()
        disponible = router.disponible(
            Peticion(
                pregunta="",
                clasificacion=CLASIFICACION,
                modelo=MODELO,
                proveedor=PROVEEDOR,
            )
        )
    except Exception as exc:  # noqa: BLE001 - la pantalla no puede caerse por esto
        return {
            **salida,
            "motivo": f"No se pudo comprobar el modelo: {type(exc).__name__}: {exc}",
        }

    if not getattr(disponible, "ok", False):
        motivo = str(getattr(disponible, "motivo", "") or "").strip()
        return {**salida, "motivo": motivo or "el modelo local no está disponible"}

    return {
        "ok": True,
        "proveedor": str(getattr(disponible, "proveedor", "") or ""),
        "modelo": str(getattr(disponible, "modelo", "") or ""),
        "endpoint": str(getattr(disponible, "url", "") or ""),
        "motivo": "",
    }
