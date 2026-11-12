"""El bot de Telegram del producto: el bucle vive aquí, los comandos los pone cada módulo.

Por qué está en `core/` y no en un módulo: un bot que sólo sirve a Finance obliga
a Notas a importar Finance para tener voz, y ADR 003 prohíbe los imports cruzados
entre módulos («si dos necesitan hablarse, lo que falta es un servicio en
`core/`»). Lo compartido va al core; lo que es de un módulo se queda en el
módulo y se declara.

El reparto es este:

  - **Acá** se habla con la API de Telegram, se sostiene la sonda larga, se
    reacciona al mensaje con 👀, se contesta y se publica el menú del bot.
  - **En cada módulo** se declara qué comandos tiene, cómo se llaman, qué se
    cuenta de ellos en la ayuda y qué hacen. `Finance` declara `/gasto` y
    `/debe`; Notas declara `/nota`, `/enlace` y `/ver`.

`/ayuda` y `setMyCommands` se construyen **del registro**, no de una lista
escrita a mano: un comando nuevo aparece en la ayuda sin tocar este archivo.

Un mensaje **sin** comando no es de nadie en particular: `destino_de` dice a qué
módulo pertenece y el registro busca quién lo atiende, porque sólo el módulo
sabe qué es su propio contenido. Notas declara `recibir_telegram` y decide que
un texto suelto es una nota y una URL es un enlace; el bot no opina.

La regla que hace que esto escale es la misma del dashboard (ADR 003, regla 1):
un módulo comentado en `modules/registry.py` se lleva sus comandos y el bot
arranca igual. Por eso este archivo no importa ningún módulo: recibe la lista de
módulos activos y les pregunta, con `getattr`, quién declara comandos.

Dos cosas que no son obvias y están aquí a propósito:

  - **Un comando que falla no tumba el bucle.** El manejador se llama dentro de
    un `try`: si levanta, se contesta el error en una línea y se sigue
    escuchando. Un bot que muere por un mensaje raro deja de recibir los buenos.
  - **La reacción es best-effort.** El 👀 dice «lo vi» y no es información: si
    la API no lo acepta (un chat viejo, un permiso que falta), se ignora en
    silencio. La respuesta del comando es lo que importa.

Sin LLM en ningún punto: reconocer un comando es comparar texto (regla dura 7).

Telegram entrega *al menos una vez*, así que el `update_id` viaja hasta el
manejador como clave de idempotencia; quien escribe decide qué hace con ella.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from typing import Callable, Iterable

__all__ = [
    "API",
    "REACCION",
    "VARIABLE_TOKEN",
    "VARIABLE_LISTA",
    "VARIABLE_BOT",
    "COMANDO_AYUDA",
    "DESCONOCIDO",
    "Comando",
    "Registro",
    "Bot",
    "abre_con",
    "registro_de",
    "describir",
    "atender_update",
    "bucle",
    "llamar",
    "responder",
    "reaccionar",
    "publicar_comandos",
    "token",
    "pedido",
    "permitidos",
]

API = "https://api.telegram.org/bot{token}/{metodo}"

# El token y la lista blanca viven en el .env, como el resto de las claves de la
# máquina (`docs/CONFIGURACION.md`). Nunca se imprimen: un token en un log es un
# token filtrado.
VARIABLE_TOKEN = "TELEGRAM_BOT_TOKEN"
VARIABLE_LISTA = "ALLOWED_USER_ID"
# Arrancar el bot con la app es una decisión del usuario, no un efecto colateral
# de tener el token en el .env: el dashboard se importa en los tests y abrir un
# socket a Telegram al importarlo sería una prueba que sale a la red.
VARIABLE_BOT = "VICTORIA_TELEGRAM_BOT"

# «Lo vi». Se pone al recibir el mensaje, antes de atenderlo: si el comando tarda
# o falla, el usuario ya sabe que el bot lo tiene.
REACCION = "👀"

COMANDO_AYUDA = "ayuda"
DESCRIPCION_AYUDA = "lista los comandos del bot"
AYUDA_CABECERA = "comandos:"

# Lo que se contesta cuando el mensaje abre con una barra y no es de nadie. El
# silencio ante un `/gastos` mal escrito deja al usuario sin saber si el bot está
# vivo; una línea lo manda a la ayuda.
DESCONOCIDO = "no conozco ese comando. Probá con /ayuda"


@dataclass(frozen=True)
class Comando:
    """Un comando del bot: cómo se llama, qué se cuenta de él y qué hace.

    `manejar` recibe el mensaje entero (con la barra y el nombre) y el
    `update_id` como clave de idempotencia. Devuelve la respuesta para el chat, o
    `None` si no hay nada que contestar.
    """

    nombre: str
    descripcion: str
    manejar: Callable[..., str | None]


def abre_con(texto: str, nombre: str) -> bool:
    """True si el mensaje abre con `/nombre` y límite de palabra.

    Sin el límite, «/gastos» se leería como «/gasto» y el bot registraría un
    importe que nadie escribió para eso. Es la misma regla que ya usaba Finance,
    ahora en un solo sitio para todos los comandos.
    """
    comando = "/" + (nombre or "").strip().lower().lstrip("/")
    limpio = (texto or "").strip().lower()
    return limpio == comando or limpio.startswith(comando + " ")


class Registro:
    """Los comandos que declaran los módulos activos, en el orden en que llegan.

    El orden es el del registro de módulos y se conserva: la ayuda y el menú del
    bot se leen como se lee la barra lateral.
    """

    def __init__(self) -> None:
        self._comandos: dict[str, Comando] = {}
        self._receptores: dict[str, Callable[..., str | None]] = {}

    def anadir(self, comando: Comando) -> None:
        """Suma un comando. Dos módulos no pueden reclamar el mismo nombre.

        Un nombre repetido es un error de programación, no una preferencia: si
        ganara el último, el comando del otro módulo desaparecería sin que nadie
        se entere.
        """
        nombre = (comando.nombre or "").strip().lower().lstrip("/")
        if not nombre:
            raise ValueError("un comando sin nombre no se registra")
        if nombre in self._comandos:
            raise ValueError(f"el comando /{nombre} ya está registrado")
        self._comandos[nombre] = replace(comando, nombre=nombre)

    def comandos(self) -> tuple[Comando, ...]:
        """Los comandos de los módulos, sin `/ayuda`, que es del bot."""
        return tuple(self._comandos.values())

    def anadir_receptor(self, nombre: str, manejar: Callable[..., str | None]) -> None:
        """Suma un módulo que atiende lo que **no** es un comando.

        El nombre es el del módulo, que es lo que devuelve `destino_de`: un
        mensaje suelto no tiene nombre de comando que buscar en el registro. Dos
        módulos no pueden reclamar el mismo nombre, por el mismo motivo que dos
        comandos no pueden llamarse igual.
        """
        limpio = (nombre or "").strip().lower()
        if not limpio:
            raise ValueError("un receptor sin nombre no se registra")
        if limpio in self._receptores:
            raise ValueError(f"el módulo {limpio} ya tiene receptor")
        self._receptores[limpio] = manejar

    def ayuda(self) -> str:
        """La ayuda, armada del registro: un comando nuevo aparece solo."""
        lineas = [AYUDA_CABECERA, f"/{COMANDO_AYUDA} — {DESCRIPCION_AYUDA}"]
        lineas.extend(
            f"/{comando.nombre} — {comando.descripcion}"
            for comando in self._comandos.values()
        )
        return "\n".join(lineas)

    def para_la_api(self) -> list[dict]:
        """El menú de `setMyCommands`, del mismo registro que la ayuda."""
        entradas = [
            {"command": COMANDO_AYUDA, "description": DESCRIPCION_AYUDA},
        ]
        entradas.extend(
            {"command": comando.nombre, "description": comando.descripcion}
            for comando in self._comandos.values()
        )
        return entradas

    def despachar(self, texto: str, update_id: int | None = None) -> str | None:
        """A quién le toca el mensaje, y qué contesta.

        Devuelve `None` cuando nadie lo atiende y no hay nada que decir. Un
        mensaje que abre con barra y no es de nadie sí se contesta, para que el
        usuario sepa que el bot está vivo y cómo pedir ayuda. Un texto suelto va
        al módulo que `destino_de` señala; si ese módulo no declaró receptor, el
        bot no contesta, como antes de que existiera esa puerta.
        """
        limpio = (texto or "").strip()
        if not limpio:
            return None

        if abre_con(limpio, COMANDO_AYUDA):
            return self.ayuda()

        for comando in self._comandos.values():
            if not abre_con(limpio, comando.nombre):
                continue
            try:
                respuesta = comando.manejar(limpio, update_id=update_id)
            except Exception as error:  # noqa: BLE001 - un comando no tumba el bucle
                return f"/{comando.nombre} falló: {type(error).__name__}: {error}"
            return None if respuesta is None else str(respuesta)

        if limpio.startswith("/"):
            return DESCONOCIDO
        return self._atender_suelto(limpio, update_id)

    def _atender_suelto(self, texto: str, update_id: int | None) -> str | None:
        """Un mensaje sin comando: `destino_de` dice a qué módulo va.

        El bot no sabe qué es una nota: pregunta quién se hace cargo de ese
        mensaje y le pasa el texto. Un módulo que no declaró receptor deja el
        mensaje sin contestar, como antes de que existiera esta puerta.
        """
        destino = destino_de(texto)
        manejar = self._receptores.get(destino)
        if manejar is None:
            return None
        try:
            respuesta = manejar(texto, update_id=update_id)
        except Exception as error:  # noqa: BLE001 - un módulo no tumba el bucle
            return f"{destino} falló: {type(error).__name__}: {error}"
        return None if respuesta is None else str(respuesta)

    def __len__(self) -> int:
        return len(self._comandos)


def destino_de(texto: str) -> str:
    """A qué módulo va un mensaje suelto: `finance` o `captura`.

    Es el enrutado del bot viejo, que vivía en `scripts/t1_telegram.py`. Se mudó
    aquí al retirar ese script: el script tenía su propio bucle y su propio
    despacho, y si corría junto a la app los dos pedían updates con el mismo
    token y se los robaban. Un solo bot, un solo enrutado.

    `/gasto` y `/debe` van a Finance; todo lo demás sigue el camino de captura.
    """
    from modules.finance import telegram as fin_tg

    if fin_tg.es_gasto(texto) or fin_tg.es_debe(texto):
        return "finance"
    return "captura"


def registro_de(modulos: Iterable[object]) -> Registro:
    """Junta los comandos que declaran los módulos activos.

    Un módulo que no declara `comandos_telegram` no aporta ninguno, y eso no es
    un error: el bot no conoce a ningún módulo por su nombre (ADR 003, regla 1).
    Lo mismo vale para `recibir_telegram`, que es la puerta de lo que llega sin
    comando.
    Si un módulo se comenta en `modules/registry.py`, sus comandos desaparecen
    con él y el bot sigue arrancando.
    """
    registro = Registro()
    for modulo in modulos:
        declarar = getattr(modulo, "comandos_telegram", None)
        if declarar is not None:
            for comando in declarar():
                registro.anadir(comando)
        # Un módulo puede además hacerse cargo de lo que llega sin comando. El
        # nombre es el del módulo porque es lo que resuelve `destino_de`.
        recibir = getattr(modulo, "recibir_telegram", None)
        if recibir is not None:
            registro.anadir_receptor(getattr(modulo, "nombre", ""), recibir())
    return registro


# --- La API de Telegram ------------------------------------------------------

def llamar(token_: str, metodo: str, **parametros) -> object:
    """La única salida a la red del bot.

    Todo lo demás se prueba sin token y sin red: los tests cambian esta función
    por una de mentira y miran qué se le pidió.
    """
    url = API.format(token=token_, metodo=metodo)
    if parametros:
        url += "?" + urllib.parse.urlencode(parametros)
    with urllib.request.urlopen(url, timeout=70) as respuesta:
        carga = json.loads(respuesta.read().decode())
    if not carga.get("ok"):
        raise RuntimeError(f"{metodo}: {carga}")
    return carga["result"]


def responder(token_: str, chat_id, texto: str) -> None:
    """Manda la respuesta al chat. Un fallo de red no puede tumbar el bucle."""
    try:
        llamar(token_, "sendMessage", chat_id=chat_id, text=texto)
    except Exception as error:  # noqa: BLE001 - el bucle no muere por red
        print(f"telegram: no se pudo responder ({type(error).__name__}: {error})",
              file=sys.stderr)


def reaccionar(token_: str, chat_id, message_id) -> None:
    """El 👀 de «lo vi». Best-effort: si la API no lo acepta, no pasa nada."""
    if message_id is None:
        return
    try:
        llamar(
            token_,
            "setMessageReaction",
            chat_id=chat_id,
            message_id=message_id,
            reaction=json.dumps([{"type": "emoji", "emoji": REACCION}]),
        )
    except Exception:  # noqa: BLE001 - la reacción es cortesía, no información
        pass


def publicar_comandos(token_: str, registro: Registro) -> None:
    """`setMyCommands`: el menú del bot sale del registro, no de una lista aparte."""
    try:
        llamar(token_, "setMyCommands", commands=json.dumps(registro.para_la_api()))
    except Exception as error:  # noqa: BLE001 - sin menú el bot sigue contestando
        print(f"telegram: no se publicó el menú ({type(error).__name__}: {error})",
              file=sys.stderr)


def describir(update: dict) -> dict:
    """Lo que el bot necesita de un update, sin bajar ningún archivo.

    `texto` viene vacío para un documento o una foto: el bot sólo atiende texto
    por ahora, y un adjunto no se descarga desde acá.
    """
    mensaje = update.get("message") or update.get("edited_message") or {}
    chat = mensaje.get("chat") or {}
    remitente = mensaje.get("from") or {}
    return {
        "update_id": update.get("update_id"),
        "chat_id": chat.get("id"),
        "user_id": remitente.get("id"),
        "message_id": mensaje.get("message_id"),
        "texto": (mensaje.get("text") or "").strip(),
    }


def atender_update(
    token_: str, registro: Registro, update: dict, whitelist: Iterable[int] = ()
) -> str | None:
    """Atiende un update: reacciona, despacha y contesta. Devuelve la respuesta.

    La lista blanca se mira primero: sin ella el bot contesta a cualquiera que
    encuentre su nombre, y los comandos escriben en el vault y en la base.
    """
    datos = describir(update)
    permitidos = set(whitelist)
    if permitidos and datos["user_id"] not in permitidos:
        return None
    if not datos["texto"]:
        return None

    reaccionar(token_, datos["chat_id"], datos["message_id"])
    respuesta = registro.despachar(datos["texto"], update_id=datos["update_id"])
    if respuesta:
        responder(token_, datos["chat_id"], respuesta)
    return respuesta


def bucle(
    token_: str,
    registro: Registro,
    *,
    whitelist: Iterable[int] = (),
    parar: threading.Event | None = None,
) -> None:
    """La sonda larga: pide updates, atiende y confirma con el `offset`.

    El `offset` es lo único que confirma la entrega, y no es un acuse duradero:
    si el proceso muere después de escribir y antes de confirmar, el mensaje
    vuelve. Por eso los comandos son idempotentes y reciben el `update_id`.

    `parar` es el freno que usa la app al apagarse; sin él el bucle no termina.
    """
    offset = None
    while not (parar is not None and parar.is_set()):
        try:
            updates = llamar(
                token_,
                "getUpdates",
                offset=offset or 0,
                timeout=50,
                allowed_updates=json.dumps(["message"]),
            )
        except Exception as error:  # noqa: BLE001 - el bucle no muere por red
            print(f"telegram: {type(error).__name__}: {error}", file=sys.stderr)
            time.sleep(5)
            continue

        for update in updates or ():
            # Primero se atiende, después se confirma: al revés, un fallo en el
            # medio perdería el mensaje para siempre.
            atender_update(token_, registro, update, whitelist)
            offset = (update.get("update_id") or 0) + 1


class Bot:
    """El bot en su propio hilo: arranca con la app y se para con ella.

    El dashboard no puede depender de él (ADR 003, regla 1): si Telegram no está
    o falla, la web sigue. Por eso el hilo es `daemon` y los errores se cuentan
    en la salida de error en vez de propagarse.
    """

    def __init__(
        self, token_: str, registro: Registro, whitelist: Iterable[int] = ()
    ) -> None:
        self._token = (token_ or "").strip()
        self._registro = registro
        self._whitelist = tuple(whitelist)
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None

    def arrancar(self) -> None:
        """Publica el menú y empieza a escuchar. Sin token no hace nada."""
        if not self._token:
            return
        publicar_comandos(self._token, self._registro)
        self._hilo = threading.Thread(
            target=self._escuchar, name="telegram", daemon=True
        )
        self._hilo.start()

    def _escuchar(self) -> None:
        try:
            bucle(
                self._token,
                self._registro,
                whitelist=self._whitelist,
                parar=self._parar,
            )
        except Exception as error:  # noqa: BLE001 - el hilo no tumba la app
            print(f"telegram: el bucle se detuvo ({type(error).__name__}: {error})",
                  file=sys.stderr)

    def parar(self) -> None:
        """Pide al bucle que termine. La sonda larga puede tardar en soltar."""
        self._parar.set()


# --- Lo que se lee del entorno -----------------------------------------------

def _entorno(entorno) -> dict:
    return os.environ if entorno is None else entorno


def token(entorno=None) -> str:
    """El token del bot, o cadena vacía. Nunca se imprime."""
    return (_entorno(entorno).get(VARIABLE_TOKEN) or "").strip()


def pedido(entorno=None) -> bool:
    """Si el usuario pidió arrancar el bot con la app (`VICTORIA_TELEGRAM_BOT`).

    Por defecto no: el dashboard se importa en los tests y en cualquier script, y
    arrancar un socket a Telegram al importarlo sería un efecto colateral que
    nadie pidió.
    """
    valor = (_entorno(entorno).get(VARIABLE_BOT) or "").strip().lower()
    return valor in ("1", "si", "sí", "true", "yes", "on")


def permitidos(entorno=None) -> tuple[int, ...]:
    """Los `user_id` que pueden hablarle al bot, del .env.

    Sin lista devuelve vacío, y el bot contesta a cualquiera: es lo que ya hacía
    el script, que avisa por la salida de error cuando falta.
    """
    crudo = (
        _entorno(entorno).get(VARIABLE_LISTA)
        or _entorno(entorno).get("TELEGRAM_WHITELIST")
        or ""
    )
    salida: list[int] = []
    for trozo in crudo.replace(";", ",").split(","):
        trozo = trozo.strip()
        if not trozo:
            continue
        try:
            salida.append(int(trozo))
        except ValueError:
            continue
    return tuple(salida)
