"""Preferencias de usuario: el tema y el acento (S1, S2, S3).

No es `core/config.py`: aquello es el arranque —ficheros y entorno—, y esto es
lo que el usuario elige desde la pantalla y sobrevive a recargar. Se guarda en
la base operativa, en una tabla de dos columnas, porque una preferencia es un
dato más del equipo y no un ajuste del proceso.

Sin fila guardada **el valor por defecto es el de hoy**: el tema lo decide
`prefers-color-scheme` («sistema») y el acento es el que ya estaba en
`tokens.css` («actual»). No hay un default nuevo.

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
        "nombre": "Azul actual",
        "claro": "#007AFF",
        "texto_claro": "#000000",
        "oscuro": "#0A84FF",
        "texto_oscuro": "#000000",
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
