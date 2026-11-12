"""`/nota` y `/enlace` por Telegram: el mensaje entra en la bandeja del vault.

Notas no tiene bot propio: declara sus comandos y el bot compartido
(`core/telegram.py`) los despacha. Así Notas no importa a nadie y el bot no
importa a Notas (ADR 003).

Dos comandos, los dos de escritura, y los dos pasan por **el mismo camino que la
captura del módulo**: `Captura.capturar`, que escribe sólo bajo `Bandeja/` del
vault general. Este archivo no inventa un destino nuevo para Telegram, no toca
`Libros.md` ni ninguna nota del usuario (regla dura 3) y no sabe nada de rutas:
si el vault no está, el módulo ya lo dice y acá se repite su motivo.

  - `/nota <texto>` guarda una nota, que es un archivo en `Bandeja/notas/`.
  - `/enlace <url>` apunta el enlace en la lista `Bandeja/para-leer.md`.

Sin LLM: reconocer un comando y separar una URL no necesita modelo (regla dura
7). `/papers` y la clasificación no están acá todavía: qué significa «clasificar»
es una decisión abierta, y el registro queda listo para cuando se tome.
"""

from __future__ import annotations

from core.telegram import Comando, abre_con

from . import service

__all__ = [
    "COMANDO_NOTA",
    "COMANDO_ENLACE",
    "USO_NOTA",
    "USO_ENLACE",
    "DESCRIPCION_NOTA",
    "DESCRIPCION_ENLACE",
    "es_nota",
    "es_enlace",
    "manejar_nota",
    "manejar_enlace",
    "comandos",
]

COMANDO_NOTA = service.COMANDO_NOTA
COMANDO_ENLACE = "/enlace"
USO_NOTA = "uso: /nota <texto>"
USO_ENLACE = "uso: /enlace <url>"
DESCRIPCION_NOTA = "guarda una nota en la bandeja del vault"
DESCRIPCION_ENLACE = "guarda un enlace para leerlo después"


def es_nota(texto: str) -> bool:
    """True si el mensaje abre con `/nota` y límite de palabra.

    Sin el límite, «/notas» se leería como una nota y el bot guardaría un archivo
    que nadie escribió para eso.
    """
    return abre_con(texto, COMANDO_NOTA)


def es_enlace(texto: str) -> bool:
    """True si el mensaje abre con `/enlace` y límite de palabra."""
    return abre_con(texto, COMANDO_ENLACE)


def _cuerpo(texto: str, comando: str) -> str:
    """Lo que queda del mensaje al quitarle el comando."""
    limpio = (texto or "").strip()
    if limpio.lower().startswith(comando):
        return limpio[len(comando):].strip()
    return limpio


def _respuesta(resultado) -> str:
    """La confirmación en la voz del módulo, o el motivo por el que no se guardó.

    «capturado» es la palabra que ya usa la captura, y el nombre del archivo es
    el que el usuario va a buscar en el vault.
    """
    if not resultado.ok:
        return f"no se guardó: {resultado.error}"
    titulo = resultado.entrada.titulo if resultado.entrada else ""
    if resultado.duplicado:
        return f"ya estaba: {titulo}"
    archivo = resultado.ruta.name if resultado.ruta else ""
    return f"capturado: {titulo} -> {archivo}"


def manejar_nota(modulo, texto: str, update_id: int | None = None) -> str | None:
    """Guarda la nota y devuelve la confirmación para el chat.

    Devuelve `None` si el mensaje no es un `/nota`. `update_id` no se usa: una
    nota es un archivo y no se pisa, así que reenviar el mismo mensaje ya es
    idempotente por sí solo.
    """
    if not es_nota(texto):
        return None
    if not _cuerpo(texto, COMANDO_NOTA):
        return USO_NOTA
    return _respuesta(modulo.capturar(texto))


def manejar_enlace(modulo, texto: str, update_id: int | None = None) -> str | None:
    """Apunta el enlace y devuelve la confirmación para el chat.

    Devuelve `None` si el mensaje no es un `/enlace`. La URL se busca con el
    predicado del módulo (`service.es_url`, que ya exige `http`/`https`), así que
    la regla de qué es un enlace vive en un solo sitio.
    """
    if not es_enlace(texto):
        return None
    cuerpo = _cuerpo(texto, COMANDO_ENLACE)
    if not any(service.es_url(palabra) for palabra in cuerpo.split()):
        return USO_ENLACE
    return _respuesta(modulo.capturar(texto))


def comandos(modulo) -> tuple[Comando, ...]:
    """Lo que Notas le declara al bot: nombre, ayuda y manejador de cada uno.

    `modulo` es la instancia de `Captura`: los manejadores escriben por el camino
    del módulo, no por uno propio. El bot no sabe de vaults ni de rutas.
    """

    def nota(texto: str, update_id: int | None = None) -> str | None:
        return manejar_nota(modulo, texto, update_id=update_id)

    def enlace(texto: str, update_id: int | None = None) -> str | None:
        return manejar_enlace(modulo, texto, update_id=update_id)

    return (
        Comando(nombre="nota", descripcion=DESCRIPCION_NOTA, manejar=nota),
        Comando(nombre="enlace", descripcion=DESCRIPCION_ENLACE, manejar=enlace),
    )
