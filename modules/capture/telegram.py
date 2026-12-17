"""Lo que llega por Telegram se clasifica por lo que es y entra en la bandeja.

Notas no tiene bot propio: declara sus comandos y el bot compartido
(`core/telegram.py`) los despacha. Así Notas no importa a nadie y el bot no
importa a Notas (ADR 003).

Tres comandos y una puerta sin comando, todos de escritura, y todos pasan por
**el mismo camino que la captura del módulo**: `Captura.capturar`, que escribe
sólo bajo `Bandeja/` del vault general. Este archivo no inventa un destino nuevo
para Telegram, no toca `Libros.md` ni ninguna nota del usuario (regla dura 3) y
no sabe nada de rutas: si el vault no está, el módulo ya lo dice y acá se repite
su motivo.

  - `/nota <texto>` guarda una nota, que es un archivo en `Bandeja/notas/`.
  - `/enlace <url>` apunta el enlace en la lista `Bandeja/para-leer.md`.
  - `/ver <url o texto>` guarda algo para ver o leer después, en esa misma lista
    y marcado con `· para ver`.
  - **Sin comando**, el módulo decide qué es: si el mensaje trae una URL es un
    enlace, y si es texto suelto es una nota. Es la detección que evita que el
    usuario tenga que recordar comandos; `/ver` queda para cuando quiere decir
    que algo es para después.

La detección vive acá y no en `core/telegram.py`: el bot despacha y no sabe qué
es una nota; el módulo decide qué es su propio contenido y lo declara con
dos puertas, `reclama_telegram` —qué mensajes son suyos— y `clasificar_telegram`
—qué es cada uno—. El bot sólo las pregunta, en el orden del registro.

Sin LLM: reconocer un comando, separar una URL y ver que un texto no la tiene no
necesita modelo (regla dura 7).
"""

from __future__ import annotations

from core.telegram import Comando, abre_con

from . import service

__all__ = [
    "COMANDO_NOTA",
    "COMANDO_ENLACE",
    "COMANDO_VER",
    "USO_NOTA",
    "USO_ENLACE",
    "USO_VER",
    "DESCRIPCION_NOTA",
    "DESCRIPCION_ENLACE",
    "DESCRIPCION_VER",
    "es_nota",
    "es_enlace",
    "es_ver",
    "manejar_nota",
    "manejar_enlace",
    "manejar_ver",
    "manejar_suelto",
    "recibir",
    "reclama_telegram",
    "clasificar_telegram",
    "comandos",
]

COMANDO_NOTA = service.COMANDO_NOTA
COMANDO_ENLACE = "/enlace"
COMANDO_VER = service.COMANDO_VER
USO_NOTA = "uso: /nota <texto>"
USO_ENLACE = "uso: /enlace <url>"
USO_VER = "uso: /ver <url o texto>"
DESCRIPCION_NOTA = "guarda una nota en la bandeja del vault"
DESCRIPCION_ENLACE = "guarda un enlace para leerlo después"
DESCRIPCION_VER = "guarda algo para verlo o leerlo después"

# Cómo se cuenta lo guardado cuando el género lo decidió el módulo. La voz de los
# comandos explícitos no cambia: «capturado» ya está en uso y en los tests.
COMO_SE_GUARDO = {
    service.CLASE_NOTA: "Guardado como nota",
    service.CLASE_ENLACE: "Guardado como enlace",
    service.CLASE_VER: "Guardado para ver después",
}


def es_nota(texto: str) -> bool:
    """True si el mensaje abre con `/nota` y límite de palabra.

    Sin el límite, «/notas» se leería como una nota y el bot guardaría un archivo
    que nadie escribió para eso.
    """
    return abre_con(texto, COMANDO_NOTA)


def es_enlace(texto: str) -> bool:
    """True si el mensaje abre con `/enlace` y límite de palabra."""
    return abre_con(texto, COMANDO_ENLACE)


def es_ver(texto: str) -> bool:
    """True si el mensaje abre con `/ver` y límite de palabra."""
    return abre_con(texto, COMANDO_VER)


def _cuerpo(texto: str, comando: str) -> str:
    """Lo que queda del mensaje al quitarle el comando."""
    limpio = (texto or "").strip()
    if limpio.lower().startswith(comando):
        return limpio[len(comando):].strip()
    return limpio


def _respuesta(resultado, clase: str | None = None) -> str:
    """La confirmación en la voz del módulo, o el motivo por el que no se guardó.

    Con `clase`, la respuesta dice qué se guardó **y como qué** («Guardado como
    enlace»), que es lo que el usuario pidió no tener que recordar. Sin ella se
    queda «capturado», la palabra de los comandos explícitos, y el nombre del
    archivo es el que el usuario va a buscar en el vault.
    """
    if not resultado.ok:
        return f"no se guardó: {resultado.error}"
    titulo = resultado.entrada.titulo if resultado.entrada else ""
    if resultado.duplicado:
        return f"ya estaba: {titulo}"
    archivo = resultado.ruta.name if resultado.ruta else ""
    como = COMO_SE_GUARDO.get(clase or "", "capturado")
    return f"{como}: {titulo} -> {archivo}"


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


def manejar_ver(modulo, texto: str, update_id: int | None = None) -> str | None:
    """Guarda lo que queda para ver o leer después y dice que es eso.

    Acepta una URL o sólo texto: no todo lo que uno se deja para después es un
    enlace. Devuelve `None` si el mensaje no es un `/ver`.
    """
    if not es_ver(texto):
        return None
    if not _cuerpo(texto, COMANDO_VER):
        return USO_VER
    return _respuesta(
        modulo.capturar(texto, clase=service.CLASE_VER), service.CLASE_VER
    )


def manejar_suelto(modulo, texto: str, update_id: int | None = None) -> str | None:
    """Lo que llega sin comando: el módulo decide qué es y lo guarda.

    El bot ya descartó los comandos, así que acá sólo hay texto suelto: si trae
    una URL es un enlace, y si no es una nota. La respuesta dice como qué se
    guardó, para que el usuario vea que el bot entendió lo que era.

    El origen distingue los dos casos que la pantalla enseña por separado (A6):
    lo que llegó como enlace pelado se marca `enlace`, y el resto `telegram`.
    """
    clase = service.clase_de_suelto(texto)
    origen = (
        service.ORIGEN_ENLACE if clase == service.CLASE_ENLACE
        else service.ORIGEN_TELEGRAM
    )
    return _respuesta(modulo.capturar(texto, clase=clase, origen=origen), clase)


def reclama_telegram(texto: str) -> bool:
    """Si el mensaje es de la captura: todo lo que no es un comando de nadie.

    El bot nunca le pasa un mensaje con barra —eso es un comando, que se resuelve
    en el registro o se contesta como desconocido—, así que en la práctica la
    captura se hace cargo de todo lo que llega suelto: una URL, un texto, el
    enlace que el usuario comparte desde el móvil.

    No se pregunta acá si el texto es un gasto o una deuda: los comandos lo son,
    y un módulo no puede importar a otro para averiguarlo (ADR 003).
    """
    return not (texto or "").strip().startswith("/")


def clasificar_telegram(texto: str) -> str | None:
    """Qué es el mensaje que la captura atiende, en el vocabulario del bot.

    `/enlace` y una URL pelada van a la lista `para-leer`, que es «leer después»;
    `/ver` es lo que el usuario dejó para ver; `/nota` y el texto suelto son una
    nota. La clase de la captura (`enlace`) y la clasificación del bot (`leer`)
    no se llaman igual porque no son lo mismo: una es el destino en el vault y la
    otra, lo que la bandeja y el panel saben leer.
    """
    if es_ver(texto):
        return "ver"
    if es_nota(texto):
        return "nota"
    if es_enlace(texto):
        return "leer"
    # Sin comando: si trae una URL es un enlace y va a la lista de leer; si no,
    # es una nota. Es la misma decisión que toma `manejar_suelto`.
    suelto = service.clase_de_suelto(texto)
    return "leer" if suelto == service.CLASE_ENLACE else "nota"


def comandos(modulo) -> tuple[Comando, ...]:
    """Lo que Notas le declara al bot: nombre, ayuda y manejador de cada uno.

    `modulo` es la instancia de `Captura`: los manejadores escriben por el camino
    del módulo, no por uno propio. El bot no sabe de vaults ni de rutas.
    """

    def nota(texto: str, update_id: int | None = None) -> str | None:
        return manejar_nota(modulo, texto, update_id=update_id)

    def enlace(texto: str, update_id: int | None = None) -> str | None:
        return manejar_enlace(modulo, texto, update_id=update_id)

    def ver(texto: str, update_id: int | None = None) -> str | None:
        return manejar_ver(modulo, texto, update_id=update_id)

    return (
        Comando(
            nombre="nota", descripcion=DESCRIPCION_NOTA, manejar=nota,
            clasificar=clasificar_telegram,
        ),
        Comando(
            nombre="enlace", descripcion=DESCRIPCION_ENLACE, manejar=enlace,
            clasificar=clasificar_telegram,
        ),
        Comando(
            nombre="ver", descripcion=DESCRIPCION_VER, manejar=ver,
            clasificar=clasificar_telegram,
        ),
    )


def recibir(modulo):
    """El mensaje suelto, atado al módulo: lo que la captura reclama.

    El bot no sabe qué es una nota: pregunta quién atiende lo que no es comando y
    le pasa el texto. La decisión de qué es vive acá, en el módulo, y viaja al
    bot por `clasificar_telegram`.
    """

    def suelto(texto: str, update_id: int | None = None) -> str | None:
        return manejar_suelto(modulo, texto, update_id=update_id)

    return suelto
