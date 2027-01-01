"""Preferencias de usuario: el tema, el acento y el orden (S1, S2, S3, S6).

No es `core/config.py`: aquello es el arranque —ficheros y entorno—, y esto es
lo que el usuario elige desde la pantalla y sobrevive a recargar. Se guarda en
la base operativa, en una tabla de dos columnas, porque una preferencia es un
dato más del equipo y no un ajuste del proceso.

Sin fila guardada **el valor por defecto es el de hoy**: el tema lo decide
`prefers-color-scheme` («sistema») y el acento es el que ya estaba en
`tokens.css` («actual»). No hay un default nuevo. El orden de la portada y del
menú tampoco estrena uno: sin fila, los bloques y los módulos salen en el orden
en que están escritos y todos a la vista.

Los ocho presets de acento viven aquí y en `ui/static/tokens.css`, y no en un
solo sitio, porque la pantalla tiene que **imprimir** el contraste medido y el
CSS no se puede leer en tiempo de ejecución. `tests/test_opciones.py` ata las
dos copias: si un color cambia en un sitio y no en el otro, el número que se
enseña deja de ser el que se ve y el test lo dice.
"""

from __future__ import annotations

import sqlite3

CLAVE_TEMA = "tema"
CLAVE_ACENTO = "acento"

# S2: claro, oscuro o sistema. «Sistema» es el valor de hoy: el `<html>` sale sin
# `data-theme` y manda `prefers-color-scheme`. La clave y su nombre van juntos
# porque la pantalla pinta exactamente lo que el almacén acepta: una opción que
# se valida y no se puede elegir —o al revés— sería un fallo silencioso.
TEMAS = (("claro", "Claro"), ("oscuro", "Oscuro"), ("sistema", "Sistema"))
CLAVES_TEMA = tuple(clave for clave, _ in TEMAS)
TEMA_POR_DEFECTO = "sistema"

# S3: el acento actual y los siete presets medidos de la especificación.
ACENTOS = (
    "actual", "azul", "indigo", "violeta", "rosa", "verde", "ambar", "grafito",
)
ACENTO_POR_DEFECTO = "actual"

# La tabla de la especificación, con el par medido de cada tema. El texto que se
# apoya sobre el acento no es siempre el mismo: el que pasa AA depende del fondo,
# así que cada preset declara el suyo.
PRESETS = (
    {
        "clave": "actual",
        "nombre": "Verde billete",
        "claro": "#1E563B",
        "texto_claro": "#F3F5EE",
        "oscuro": "#7BC496",
        "texto_oscuro": "#0D1410",
    },
    {
        "clave": "azul",
        "nombre": "Azul",
        "claro": "#2563EB",
        "texto_claro": "#FFFFFF",
        "oscuro": "#60A5FA",
        "texto_oscuro": "#000000",
    },
    {
        "clave": "indigo",
        "nombre": "Índigo",
        "claro": "#4F46E5",
        "texto_claro": "#FFFFFF",
        "oscuro": "#818CF8",
        "texto_oscuro": "#000000",
    },
    {
        "clave": "violeta",
        "nombre": "Violeta",
        "claro": "#7C3AED",
        "texto_claro": "#FFFFFF",
        "oscuro": "#A78BFA",
        "texto_oscuro": "#000000",
    },
    {
        "clave": "rosa",
        "nombre": "Rosa",
        "claro": "#E11D48",
        "texto_claro": "#FFFFFF",
        "oscuro": "#FB7185",
        "texto_oscuro": "#000000",
    },
    {
        "clave": "verde",
        "nombre": "Verde",
        "claro": "#15803D",
        "texto_claro": "#FFFFFF",
        "oscuro": "#4ADE80",
        "texto_oscuro": "#000000",
    },
    {
        "clave": "ambar",
        "nombre": "Ámbar",
        "claro": "#B45309",
        "texto_claro": "#FFFFFF",
        "oscuro": "#FBBF24",
        "texto_oscuro": "#000000",
    },
    {
        "clave": "grafito",
        "nombre": "Grafito",
        "claro": "#475569",
        "texto_claro": "#FFFFFF",
        "oscuro": "#94A3B8",
        "texto_oscuro": "#000000",
    },
)


class ErrorPreferencia(ValueError):
    """Un valor que no es una preferencia. Quien lo atrapa lo pinta en la pantalla."""


# --- El almacén ---------------------------------------------------------------

def leer(conn: sqlite3.Connection, clave: str, defecto: str = "") -> str:
    """El valor guardado de una clave, o el defecto si no hay fila."""
    fila = conn.execute(
        "SELECT valor FROM preferencias WHERE clave = ?", (clave,)
    ).fetchone()
    return fila["valor"] if fila else defecto


def leer_todas(conn: sqlite3.Connection) -> dict[str, str]:
    """Lee todas las preferencias en una sola consulta."""
    return {
        fila["clave"]: fila["valor"]
        for fila in conn.execute("SELECT clave, valor FROM preferencias").fetchall()
    }


def _resolver_orden_texto(
    guardado: str,
    conocidos: tuple[str, ...],
    en_cuarentena: tuple[str, ...] = (),
) -> list[tuple[str, bool]]:
    orden, _ = _leer_orden(guardado, conocidos)
    vistos = {nombre for nombre, _ in orden}
    orden.extend(
        (nombre, nombre in en_cuarentena)
        for nombre in conocidos
        if nombre not in vistos
    )
    if all(oculto for _, oculto in orden):
        return [(nombre, False) for nombre in conocidos]
    return orden


def contexto_shell(
    conn: sqlite3.Connection, nombres_modulos: list[str]
) -> tuple[dict[str, str], list[str]]:
    """Resuelve apariencia y módulos visibles en una sola lectura SQLite."""
    prefs = leer_todas(conn)
    elegido = prefs.get(CLAVE_TEMA, TEMA_POR_DEFECTO)
    if elegido not in CLAVES_TEMA:
        elegido = TEMA_POR_DEFECTO
    ac = prefs.get(CLAVE_ACENTO, ACENTO_POR_DEFECTO)
    if ac not in ACENTOS:
        ac = ACENTO_POR_DEFECTO
    apariencia_dict = {
        "tema": elegido,
        "tema_css": TEMA_CSS.get(elegido, ""),
        "acento": ac,
    }
    orden_m = _resolver_orden_texto(
        prefs.get(CLAVE_ORDEN_MODULOS, ""),
        tuple(nombres_modulos),
        MODULOS_EN_CUARENTENA,
    )
    visibles = [nombre for nombre, oculto in orden_m if not oculto]
    return apariencia_dict, visibles


def escribir(conn: sqlite3.Connection, clave: str, valor: str) -> None:
    """Guarda una clave. Elegir otra vez cambia el valor, no añade una fila."""
    conn.execute(
        "INSERT INTO preferencias (clave, valor) VALUES (?, ?) "
        "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
        (clave, valor),
    )


def tema(conn: sqlite3.Connection) -> str:
    """El tema elegido, o «sistema» si no hay ninguno válido guardado.

    Se valida también lo leído: una base editada a mano no puede pintar un
    `data-theme` que no existe en la hoja, y caer en el valor de hoy es lo que
    hace la app cuando no hay preferencia.
    """
    guardado = leer(conn, CLAVE_TEMA, TEMA_POR_DEFECTO)
    return guardado if guardado in CLAVES_TEMA else TEMA_POR_DEFECTO


def acento(conn: sqlite3.Connection) -> str:
    """El preset de acento elegido, o el actual si no hay ninguno válido guardado."""
    guardado = leer(conn, CLAVE_ACENTO, ACENTO_POR_DEFECTO)
    return guardado if guardado in ACENTOS else ACENTO_POR_DEFECTO


# El valor que entiende la hoja de estilos. La preferencia se guarda en
# castellano («claro», «oscuro») y el CSS pregunta por `light` y `dark`, así que
# sin este mapa el `<html>` salía con `data-theme="claro"`, ninguna regla lo
# reconocía y **mandaba siempre el tema del sistema**: elegir claro en Opciones
# no hacía nada en un Windows en oscuro, y elegir oscuro no hacía nada en uno en
# claro. El mapa vive aquí y no en la plantilla porque es la traducción entre
# dos vocabularios, y en la plantilla se podía olvidar.
TEMA_CSS = {"claro": "light", "oscuro": "dark"}


def apariencia(conn: sqlite3.Connection) -> dict[str, str]:
    """Lo que el `<html>` necesita para pintarse: tema y acento, ya validados.

    `tema_css` es el valor que va en `data-theme`, o vacío con «sistema»: ahí no
    se pone atributo a propósito, para que decida `prefers-color-scheme`.
    """
    elegido = tema(conn)
    return {
        "tema": elegido,
        "tema_css": TEMA_CSS.get(elegido, ""),
        "acento": acento(conn),
    }


def guardar_tema(conn: sqlite3.Connection, valor: str) -> str:
    """Guarda el tema, o lo rechaza con el motivo en español.

    No se recorta en silencio: un valor que no está en `TEMAS` es un error de la
    pantalla, y guardarlo dejaría el `<html>` con un atributo que no pinta nada.
    """
    if valor not in CLAVES_TEMA:
        raise ErrorPreferencia(
            f"«{valor}» no es un tema: elige claro, oscuro o sistema."
        )
    escribir(conn, CLAVE_TEMA, valor)
    return valor


def guardar_acento(conn: sqlite3.Connection, valor: str) -> str:
    """Guarda el preset de acento, o lo rechaza con el motivo en español."""
    if valor not in ACENTOS:
        raise ErrorPreferencia(
            f"«{valor}» no es un acento: elige uno de los ocho presets."
        )
    escribir(conn, CLAVE_ACENTO, valor)
    return valor


# --- El orden de la portada y del menú (S6) -----------------------------------
#
# El usuario decide en qué orden se leen los bloques de la portada y los módulos
# de la barra, y cuáles no quiere ver. Es una preferencia más y se guarda como el
# tema: una fila, un valor de texto, y la pantalla pintando lo que el almacén
# acepta.
#
# El valor es la lista de nombres separada por comas, en el orden elegido, y un
# nombre oculto lleva un guion delante: «ahora,clima,-dias». El orden y lo que se
# ve viajan en un solo valor porque son la misma decisión; una segunda clave para
# los ocultos podría contradecir al orden y no habría forma de saber cuál manda.
#
# Leer es tolerante y escribir no. Un nombre que ya no existe —un bloque que se
# quitó de la plantilla, una base de antes de esta pantalla— se ignora al pintar,
# para que no rompa la página; al guardar se rechaza con el motivo en español,
# como un tema que no está en `TEMAS`.

CLAVE_ORDEN_PORTADA = "orden_portada"
CLAVE_ORDEN_MODULOS = "orden_modulos"

# Los bloques de la portada, en el orden de hoy. La clave es la que lleva el `id`
# del bloque en la plantilla (`portada-<clave>`) y el nombre es lo que se lee en
# Opciones. La lista va aquí y no en la plantilla porque es lo que se valida al
# guardar: lo que se puede elegir es exactamente lo que se puede guardar.
BLOQUES_PORTADA = (
    ("ahora", "Ahora"),
    ("clima", "El tiempo"),
    ("dias", "Los próximos días"),
    ("cartera", "Cartera"),
    ("notas", "Notas sin organizar"),
    ("pendientes", "Pendiente de decidir"),
)
CLAVES_BLOQUE = tuple(clave for clave, _ in BLOQUES_PORTADA)

# El prefijo de un nombre oculto en el valor guardado. Los nombres son los del
# registro y los de la plantilla —minúsculas y sin guiones—, así que no hay
# ninguno que empiece por guion y la marca no se confunde con un nombre.
MARCA_OCULTO = "-"
ACCIONES_ORDEN = ("subir", "bajar", "ocultar", "mostrar")

# En cuarentena: fuera de la barra, fuera del scope, dentro del proyecto.
# TutorIA quedó fuera del scope por decisión del usuario. No se pinta en el
# menú, pero sigue en el registro y en Opciones, así que encenderlo es una
# acción suya y no un cambio de código. Es la **ausencia de preferencia**, no una
# lista negra: en cuanto el usuario guarda un orden, lo guardado manda y esta
# tupla deja de decidir nada.
MODULOS_EN_CUARENTENA = ("tutor",)


def _leer_orden(
    guardado: str, conocidos: tuple[str, ...]
) -> tuple[list[tuple[str, bool]], list[str]]:
    """El valor guardado ya limpio, y los nombres que no existen.

    Cada pareja es (nombre, oculto): el segundo valor es el guion del valor
    guardado, no la visibilidad, para que no haya dos negaciones que se puedan
    contradecir. Devuelve el orden sin repetidos y sin los desconocidos, y aparte
    los desconocidos: pintar los ignora y guardar los nombra en el motivo.
    """
    orden: list[tuple[str, bool]] = []
    desconocidos: list[str] = []
    vistos: set[str] = set()
    for trozo in guardado.split(","):
        trozo = trozo.strip()
        oculto = trozo.startswith(MARCA_OCULTO)
        nombre = trozo[len(MARCA_OCULTO):].strip() if oculto else trozo
        if not nombre:
            continue
        if nombre not in conocidos:
            if nombre not in desconocidos:
                desconocidos.append(nombre)
            continue
        if nombre in vistos:
            continue
        vistos.add(nombre)
        orden.append((nombre, oculto))
    return orden, desconocidos


def _orden_efectivo(
    conn: sqlite3.Connection,
    clave: str,
    conocidos: tuple[str, ...],
    en_cuarentena: tuple[str, ...] = (),
) -> list[tuple[str, bool]]:
    """El orden que se pinta: lo guardado y, al final, lo que no estaba."""
    return _resolver_orden_texto(leer(conn, clave, ""), conocidos, en_cuarentena)


def _texto_orden(orden: list[tuple[str, bool]]) -> str:
    """El valor que se guarda: los nombres en orden, con guion los ocultos."""
    return ",".join(
        f"{MARCA_OCULTO if oculto else ''}{nombre}" for nombre, oculto in orden
    )


def _guardar_orden(
    conn: sqlite3.Connection,
    clave: str,
    valor: str,
    conocidos: tuple[str, ...],
    que: str,
) -> str:
    """Guarda un orden, o lo rechaza con el motivo en español.

    No se recorta en silencio: un nombre que no existe es un error de la
    pantalla, y guardarlo dejaría un bloque que no se pinta en la lista.
    """
    orden, desconocidos = _leer_orden(valor, conocidos)
    if desconocidos:
        raise ErrorPreferencia(
            f"«{desconocidos[0]}» no es un {que}: elige uno de los que hay."
        )
    if all(oculto for _, oculto in orden):
        raise ErrorPreferencia(
            f"No se puede ocultar todo: deja al menos un {que} a la vista."
        )
    texto = _texto_orden(orden)
    escribir(conn, clave, texto)
    return texto


def _mover(
    orden: list[tuple[str, bool]], accion: str, nombre: str, que: str
) -> list[tuple[str, bool]]:
    """El orden con «subir», «bajar», «ocultar» o «mostrar» aplicado.

    Un movimiento imposible —el primero no sube, el último no baja— no cambia
    nada: la pantalla no pinta ese botón, y si llega igual no hay error que
    enseñar.
    """
    if accion not in ACCIONES_ORDEN:
        raise ErrorPreferencia(
            f"«{accion}» no es una acción: elige subir, bajar, ocultar o mostrar."
        )
    nombres = [clave for clave, _ in orden]
    if nombre not in nombres:
        raise ErrorPreferencia(
            f"«{nombre}» no es un {que}: elige uno de los que hay."
        )
    posicion = nombres.index(nombre)
    if accion == "subir" and posicion > 0:
        orden[posicion - 1], orden[posicion] = orden[posicion], orden[posicion - 1]
    elif accion == "bajar" and posicion < len(orden) - 1:
        orden[posicion], orden[posicion + 1] = orden[posicion + 1], orden[posicion]
    elif accion in ("ocultar", "mostrar"):
        orden[posicion] = (nombre, accion == "ocultar")
    return orden


def orden_portada(conn: sqlite3.Connection) -> list[tuple[str, bool]]:
    """Los bloques de la portada en el orden elegido, con si están ocultos."""
    return _orden_efectivo(conn, CLAVE_ORDEN_PORTADA, CLAVES_BLOQUE)


def bloques_portada(conn: sqlite3.Connection) -> list[str]:
    """Los bloques que se pintan, en orden: los ocultos no están."""
    return [nombre for nombre, oculto in orden_portada(conn) if not oculto]


def guardar_orden_portada(conn: sqlite3.Connection, valor: str) -> str:
    """Guarda el orden de la portada, o lo rechaza con el motivo en español."""
    return _guardar_orden(
        conn, CLAVE_ORDEN_PORTADA, valor, CLAVES_BLOQUE, "bloque de la portada"
    )


def cambiar_portada(conn: sqlite3.Connection, accion: str, nombre: str) -> str:
    """Aplica una acción a un bloque de la portada y guarda el resultado."""
    orden = _mover(orden_portada(conn), accion, nombre, "bloque de la portada")
    return guardar_orden_portada(conn, _texto_orden(orden))


# Los módulos no viven aquí: el registro los construye y puede cambiar sin tocar
# este archivo. Por eso los nombres conocidos llegan como argumento y el almacén
# sólo se ocupa del orden.

def orden_modulos(
    conn: sqlite3.Connection, conocidos) -> list[tuple[str, bool]]:
    """Los módulos del menú en el orden elegido, con si están ocultos."""
    return _orden_efectivo(
        conn, CLAVE_ORDEN_MODULOS, tuple(conocidos), MODULOS_EN_CUARENTENA
    )


def modulos_visibles(conn: sqlite3.Connection, conocidos) -> list[str]:
    """Los módulos que se pintan en la barra, en orden: los ocultos no están."""
    return [nombre for nombre, oculto in orden_modulos(conn, conocidos) if not oculto]


def guardar_orden_modulos(conn: sqlite3.Connection, valor: str, conocidos) -> str:
    """Guarda el orden del menú, o lo rechaza con el motivo en español."""
    return _guardar_orden(
        conn, CLAVE_ORDEN_MODULOS, valor, tuple(conocidos), "módulo"
    )


def cambiar_modulos(
    conn: sqlite3.Connection, accion: str, nombre: str, conocidos
) -> str:
    """Aplica una acción a un módulo del menú y guarda el resultado."""
    orden = _mover(orden_modulos(conn, conocidos), accion, nombre, "módulo")
    return guardar_orden_modulos(conn, _texto_orden(orden), conocidos)


# --- La medida del contraste --------------------------------------------------

def _lineal(canal: int) -> float:
    """La curva de WCAG 2.1 sobre un canal de 0 a 255."""
    c = canal / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _luminancia(color: str) -> float:
    """La luminancia relativa de un `#RRGGBB`."""
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * _lineal(r) + 0.7152 * _lineal(g) + 0.0722 * _lineal(b)


def contraste(uno: str, otro: str) -> float:
    """El contraste entre dos colores: (L mayor + 0,05) / (L menor + 0,05).

    AA pide 4,5:1 para texto normal. Es la cuenta que la pantalla imprime al
    lado de cada muestra, así que no puede ser una tabla de números copiados.
    """
    a, b = _luminancia(uno), _luminancia(otro)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def presets_medidos() -> list[dict]:
    """Los ocho presets con su contraste medido en cada tema.

    Devuelve copias: la pantalla pinta el número y no toca la tabla.
    """
    return [
        {
            **preset,
            "contraste_claro": contraste(preset["texto_claro"], preset["claro"]),
            "contraste_oscuro": contraste(preset["texto_oscuro"], preset["oscuro"]),
        }
        for preset in PRESETS
    ]
