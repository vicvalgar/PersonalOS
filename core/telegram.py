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
    cuenta de ellos en la ayuda y qué hacen; y también si se hace cargo de un
    mensaje sin comando y qué es lo que atiende.

`/ayuda` y `setMyCommands` se construyen **del registro**, no de una lista
escrita a mano: un comando nuevo aparece en la ayuda sin tocar este archivo.

Un mensaje **sin** comando no es de nadie en particular: los módulos declaran
`reclama_telegram` y el registro los consulta en su orden. El primero que lo
reclama se queda el mensaje y dice qué es con `clasificar_telegram`, porque sólo
el módulo sabe qué es su propio contenido. Si nadie lo reclama, el mensaje queda
sin destino —pendiente y visible— en vez de que el bot le adivine un dueño.

La regla que hace que esto escale es la misma del dashboard (ADR 003, regla 1):
un módulo comentado en el registro de módulos se lleva sus comandos y su reparto,
y el bot arranca igual. Por eso este archivo no importa ningún módulo: recibe la
lista de módulos activos y les pregunta, con `getattr`, quién declara comandos.

Tres cosas que no son obvias y están aquí a propósito:

  - **Un comando que falla no tumba el bucle.** El manejador se llama dentro de
    un `try`: si levanta, se contesta el error en una línea y se sigue
    escuchando. Un bot que muere por un mensaje raro deja de recibir los buenos.
  - **La reacción es best-effort.** El 👀 dice «lo vi» y no es información: si
    la API no lo acepta (un chat viejo, un permiso que falta), se ignora en
    silencio. La respuesta del comando es lo que importa.
  - **El `CERROJO` protege el estado, no la red.** Existe para que el bucle y la
    pasada a mano no despachen el mismo update dos veces, y eso se decide y se
    escribe en la base: guardar, comprobar repetido, resolver y marcar. El 👀, la
    respuesta y el 👍 son llamadas de red con 70 s de límite cada una y se hacen
    **fuera**, así que un Telegram lento no deja al otro hilo esperando por un
    problema que no es suyo.

Sin LLM en ningún punto: reconocer un comando es comparar texto (regla dura 7).

Telegram entrega *al menos una vez*, así que el `update_id` viaja hasta el
manejador como clave de idempotencia; quien escribe decide qué hace con ella.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable

__all__ = [
    "API",
    "REACCION",
    "REACCION_INGERIDO",
    "SIN_CLASIFICAR",
    "CLASIFICACIONES",
    "ETIQUETAS",
    "clasificar",
    "por_clasificacion",
    "conteo_por_clasificacion",
    "VARIABLE_TOKEN",
    "VARIABLE_LISTA",
    "VARIABLE_BOT",
    "COMANDO_AYUDA",
    "DESCONOCIDO",
    "Comando",
    "Receptor",
    "Registro",
    "Bot",
    "abre_con",
    "registro_de",
    "describir",
    "atender_update",
    "bucle",
    "LimiteDeTelegram",
    "LIMITE_MENSAJE",
    "trocear",
    "llamar",
    "responder",
    "reaccionar",
    "enviar_foto",
    "ESPERA_LIMITE",
    "publicar_comandos",
    "token",
    "pedido",
    "autorizado",
    "permitidos",
    "problema_lista_blanca",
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

# «Entró». Se pone cuando el update quedó **ingerido**, encima del 👀. Un update
# que quedó pendiente se queda con el 👀: no entró, y decir lo contrario sería
# mentirle al usuario justo cuando la bandeja es lo que lo salva.
#
# Los dos salen de la lista cerrada de reacciones que Telegram acepta. Los emojis
# obvios para leer y para ver no están en esa lista y la API los rechaza.
REACCION_INGERIDO = "👍"

# --- La clasificación primaria ------------------------------------------------
#
# `destino` dice a qué módulo fue un update; esto dice **qué es**. Son dos ejes
# distintos: un enlace a un paper y un texto suelto van los dos al módulo de
# captura y no son lo mismo.

SIN_CLASIFICAR = "sin_clasificar"

# Vocabulario cerrado (S2). `obsidian`, `borrar` y `posicion` no se deducen del
# mensaje: son decisiones del usuario desde el panel.
CLASIFICACIONES = (
    "leer",
    "ver",
    "obsidian",
    "borrar",
    "deuda",
    "posicion",
    "gasto",
    "nota",
    SIN_CLASIFICAR,
)

# La deducción de **respaldo**: si el módulo que atendió no declaró qué es su
# mensaje, el nombre del comando ya lo dice. `/enlace` escribe en la lista
# `para-leer`, que es «leer después». Lo que declara el módulo manda sobre esto.
_POR_DESTINO = {
    "nota": "nota",
    "enlace": "leer",
    "ver": "ver",
    "gasto": "gasto",
    "debe": "deuda",
}

# Cómo se llama cada clasificación cuando la lee una persona. La clave es lo que
# se guarda; esto es lo que se pinta, para que el panel no muestre
# `sin_clasificar` ni `posicion` sin tilde.
ETIQUETAS = {
    "leer": "para leer",
    "ver": "para ver",
    "obsidian": "Obsidian",
    "borrar": "borrar",
    "deuda": "deudas",
    "posicion": "posiciones",
    "gasto": "gastos",
    "nota": "notas",
    SIN_CLASIFICAR: "sin clasificar",
}

COMANDO_AYUDA = "ayuda"
DESCRIPCION_AYUDA = "lista los comandos del bot"
AYUDA_CABECERA = "comandos:"

# Lo que se contesta cuando el mensaje abre con una barra y no es de nadie. El
# silencio ante un `/gastos` mal escrito deja al usuario sin saber si el bot está
# vivo; una línea lo manda a la ayuda.
DESCONOCIDO = "no conozco ese comando. Prueba con /ayuda"

# El destino que se anota en la bandeja cuando contestó el intérprete.
INTERPRETE = "asistente"


@dataclass(frozen=True)
class Comando:
    """Un comando del bot: cómo se llama, qué se cuenta de él y qué hace.

    `manejar` recibe el mensaje entero (con la barra y el nombre) y el
    `update_id` como clave de idempotencia. Devuelve la respuesta para el chat, o
    `None` si no hay nada que contestar.

    `clasificar` es la puerta opcional del módulo que lo declara: dice qué es el
    mensaje, con el vocabulario de `CLASIFICACIONES`. Sin ella queda la deducción
    por nombre de comando, que es el respaldo de siempre.
    """

    nombre: str
    descripcion: str
    manejar: Callable[..., str | None]
    clasificar: Callable[[str], str | None] | None = None

    # Nombres alternativos que también llegan a este comando y que **no** se
    # publican en el menú: `/recordatorio` es como se lo escribe naturalmente,
    # `/recordar` es el que existe. El menú quedaría con dos entradas iguales.
    alias: tuple[str, ...] = ()
def _abre_el_comando(texto: str, comando: "Comando") -> bool:
    """Si el mensaje es de este comando, por su nombre o por un alias.

    Los alias no van al menú: existen para que el nombre que el usuario escribe
    naturalmente («/recordatorio») llegue al comando que sí está («/recordar») en
    vez de morir en «no conozco ese comando».
    """
    if abre_con(texto, comando.nombre):
        return True
    return any(abre_con(texto, alias) for alias in comando.alias)


def abre_con(texto: str, nombre: str) -> bool:
    """True si el mensaje abre con `/nombre` y límite de palabra.

    Sin el límite, «/gastos» se leería como «/gasto» y el bot registraría un
    importe que nadie escribió para eso. Es la misma regla que ya usaba Finance,
    ahora en un solo sitio para todos los comandos.
    """
    comando = "/" + (nombre or "").strip().lower().lstrip("/")
    limpio = (texto or "").strip().lower()
    return limpio == comando or limpio.startswith(comando + " ")


@dataclass(frozen=True)
class Atencion:
    """Qué pasó con un mensaje: a quién fue, qué se contestó y si falló.

    Es lo que la bandeja necesita y lo que `despachar` no podía decir. Un
    mensaje que nadie atendió sale con `destino` vacío y sin respuesta: eso es
    exactamente lo que se marca como pendiente de clasificar.
    """

    destino: str | None = None
    respuesta: str | None = None
    motivo: str | None = None
    # Qué es el mensaje, si el módulo lo sabe. Un módulo que lo declara manda
    # sobre la deducción genérica: sólo él sabe qué es su propio contenido
    # (ADR 003, regla 1). Ya viene validado contra `CLASIFICACIONES`.
    clasificacion: str | None = None
    # Si la respuesta incluye una imagen (ruta local), se envía como foto
    foto: str | Path | None = None


@dataclass(frozen=True)
class Receptor:
    """Un módulo que se hace cargo de lo que llega **sin** comando.

    `reclama` es la puerta declarada: sólo el módulo sabe si el mensaje es suyo,
    así que el bot le pregunta en vez de deducirle un dueño. Un módulo sin
    `reclama` —declara `recibir_telegram` y nada más— se hace cargo de lo que
    nadie reclamó antes que él, que es lo que hacía el reparto viejo.

    `clasificar` dice qué es lo que atiende, en el vocabulario de
    `CLASIFICACIONES`; sin ella queda la deducción de respaldo.
    """

    nombre: str
    manejar: Callable[..., str | None]
    reclama: Callable[[str], bool] | None = None
    clasificar: Callable[[str], str | None] | None = None


class Registro:
    """Los comandos que declaran los módulos activos, en el orden en que llegan.

    El orden es el del registro de módulos y se conserva: la ayuda y el menú del
    bot se leen como se lee la barra lateral.
    """

    def __init__(self) -> None:
        self._comandos: dict[str, Comando] = {}
        # En el orden en que se registran: es el orden en que se les pregunta
        # quién reclama un mensaje sin comando.
        self._receptores: dict[str, Receptor] = {}
        # Manejadores de reacciones, por nombre de módulo: reciben el dict de
        # `describir_reaccion` y devuelven la respuesta o `None` si no era suyo.
        self._reacciones: dict[str, Callable[..., str | None]] = {}
        # El intérprete de lenguaje natural (S1 de `telegram-interprete.md`). Es
        # un puerto y no una dependencia: el bot no sabe que existe un modelo, y
        # sin nadie enchufado todo sigue por los comandos y la captura.
        self._interprete: Callable[..., str | None] | None = None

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

    def anadir_interprete(self, interprete: Callable[..., str | None]) -> None:
        """Enchufa el intérprete de mensajes sueltos.

        Su firma es `(texto, update_id, chat_id) -> str | None`: la respuesta que
        hay que mandar, o `None` si el mensaje no era una orden suya y tiene que
        seguir su camino (en este bot, la captura).
        """
        self._interprete = interprete

    @property
    def interprete(self) -> Callable[..., str | None] | None:
        return self._interprete

    def comandos(self) -> tuple[Comando, ...]:
        """Los comandos de los módulos, sin `/ayuda`, que es del bot."""
        return tuple(self._comandos.values())

    def anadir_receptor_reaccion(
        self, nombre: str, manejar: Callable[..., str | None]
    ) -> None:
        """Suma un módulo que entiende reacciones a sus propios mensajes.

        Una reacción no trae texto: lo único que dice es «esto» y sobre qué
        `message_id`. El bot no sabe qué significaba ese mensaje —lo mandó un
        módulo—, así que pregunta en el orden del registro y el primero que
        reconoce el `message_id` contesta.
        """
        if nombre:
            self._reacciones[nombre] = manejar

    def reaccion(self, datos: dict) -> str | None:
        """Le pasa la reacción a los módulos hasta que uno la reconozca."""
        for manejar in self._reacciones.values():
            respuesta = manejar(datos)
            if respuesta:
                return respuesta
        return None

    def anadir_receptor(
        self,
        nombre: str,
        manejar: Callable[..., str | None],
        *,
        reclama: Callable[[str], bool] | None = None,
        clasificar: Callable[[str], str | None] | None = None,
    ) -> None:
        """Suma un módulo que atiende lo que **no** es un comando.

        El nombre es el del módulo: un mensaje suelto no tiene nombre de comando
        que buscar en el registro, así que queda como destino lo que el módulo
        declara llamarse. Dos módulos no pueden reclamar el mismo nombre, por el
        mismo motivo que dos comandos no pueden llamarse igual.

        `reclama` es la puerta con la que el módulo dice si el mensaje es suyo, y
        `clasificar` la que dice qué es. Las dos son opcionales para que un
        módulo pueda seguir declarando sólo `recibir_telegram`.
        """
        limpio = (nombre or "").strip().lower()
        if not limpio:
            raise ValueError("un receptor sin nombre no se registra")
        if limpio in self._receptores:
            raise ValueError(f"el módulo {limpio} ya tiene receptor")
        self._receptores[limpio] = Receptor(
            nombre=limpio,
            manejar=manejar,
            reclama=reclama,
            clasificar=clasificar,
        )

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
        al primer módulo que lo reclama; si ninguno lo hace, el bot no contesta y
        el mensaje queda pendiente.
        """
        return self.resolver(texto, update_id=update_id).respuesta

    def resolver(
        self, texto: str, update_id: int | None = None
    ) -> "Atencion":
        """Lo mismo que `despachar`, pero diciendo qué pasó y a quién.

        La bandeja necesita distinguir tres cosas que `despachar` confundía en
        un solo `None` o un string: quién se hizo cargo, qué se contestó y si
        falló. Sin eso no se puede marcar un mensaje como pendiente, capturado o
        fallido, y un mensaje que nadie atendió se perdería en silencio.
        """
        limpio = (texto or "").strip()
        if not limpio:
            return Atencion()

        if abre_con(limpio, COMANDO_AYUDA):
            return Atencion(destino=COMANDO_AYUDA, respuesta=self.ayuda())

        for comando in self._comandos.values():
            if not _abre_el_comando(limpio, comando):
                continue
            try:
                respuesta = comando.manejar(limpio, update_id=update_id)
            except Exception as error:  # noqa: BLE001 - un comando no tumba el bucle
                motivo = f"/{comando.nombre} falló: {type(error).__name__}: {error}"
                return Atencion(
                    destino=comando.nombre, respuesta=motivo, motivo=motivo
                )
            return Atencion(
                destino=comando.nombre,
                respuesta=None if respuesta is None else str(respuesta),
                clasificacion=_declarada(comando.clasificar, limpio),
            )

        if limpio.startswith("/"):
            return Atencion(respuesta=DESCONOCIDO)
        return self._resolver_suelto(limpio, update_id)

    def _resolver_suelto(self, texto: str, update_id: int | None) -> "Atencion":
        """Un mensaje sin comando: el primer módulo que lo reclama se lo queda.

        El bot no sabe qué es una nota: recorre los receptores en el orden del
        registro y le pregunta a cada uno si el mensaje es suyo. Sin reclamante
        no hay destino y el mensaje queda pendiente —visible— en vez de que el
        bot le adivine un dueño.
        """
        for receptor in self._receptores.values():
            if not _reclama(receptor, texto):
                continue
            try:
                respuesta = receptor.manejar(texto, update_id=update_id)
            except Exception as error:  # noqa: BLE001 - un módulo no tumba el bucle
                motivo = (
                    f"{receptor.nombre} falló: {type(error).__name__}: {error}"
                )
                return Atencion(
                    destino=receptor.nombre, respuesta=motivo, motivo=motivo
                )
            return Atencion(
                destino=receptor.nombre,
                respuesta=None if respuesta is None else str(respuesta),
                clasificacion=_declarada(receptor.clasificar, texto),
            )
        return Atencion()

    def _atender_suelto(self, texto: str, update_id: int | None) -> str | None:
        """Sólo la respuesta del camino suelto. Se queda por compatibilidad."""
        return self._resolver_suelto(texto, update_id).respuesta

    def __len__(self) -> int:
        return len(self._comandos)


def _declarada(
    clasificar_: Callable[[str], str | None] | None, texto: str
) -> str | None:
    """Lo que el módulo declara que es el mensaje, si es una clasificación válida.

    Un valor fuera de `CLASIFICACIONES` se descarta: un módulo no puede meter en
    la base ni en el panel una etiqueta que ninguno de los dos conoce. Una puerta
    que levanta tampoco puede llevarse el mensaje, que ya está atendido: queda la
    deducción de respaldo.
    """
    if clasificar_ is None:
        return None
    try:
        valor = clasificar_(texto)
    except Exception:  # noqa: BLE001 - declarar no puede tumbar el despacho
        return None
    return valor if valor in CLASIFICACIONES else None


def _reclama(receptor: "Receptor", texto: str) -> bool:
    """Si el módulo se hace cargo del mensaje. Sin puerta declarada, sí.

    Una puerta que levanta cuenta como «no es mío»: el mensaje sigue su camino y,
    si nadie más lo reclama, queda pendiente y visible en vez de perderse en un
    error del reparto.
    """
    if receptor.reclama is None:
        return True
    try:
        return bool(receptor.reclama(texto))
    except Exception:  # noqa: BLE001 - una puerta rota no se lleva el mensaje
        return False


def clasificar(texto: str, atencion: "Atencion") -> str:
    """Qué es este mensaje, con el vocabulario cerrado de `CLASIFICACIONES`.

    Dos capas, en este orden:

      1. Lo que el módulo declaró en `Atencion.clasificacion`. Es lo único que
         sabe de verdad qué es su contenido, y gana sobre la deducción. Un valor
         fuera del vocabulario se ignora: un módulo no puede meter una etiqueta
         que la base y el panel no conocen.
      2. La deducción de respaldo: el nombre del comando que lo atendió. Así un
         `/debe` es una deuda aunque su módulo no declare nada.

    Lo que no se pudo atender, o falló, queda `sin_clasificar`: inventarle una
    etiqueta sería decidir por el usuario justo lo que él pidió decidir. Lo mismo
    vale para el módulo que reclama un mensaje y no declara qué es: no hay
    deducción que inventar si el mensaje no tiene nombre de comando.
    """
    declarada = getattr(atencion, "clasificacion", None)
    if declarada in CLASIFICACIONES:
        return declarada
    if atencion.motivo or not atencion.destino:
        return SIN_CLASIFICAR
    directa = _POR_DESTINO.get(atencion.destino)
    if directa is not None:
        return directa
    return SIN_CLASIFICAR


def registro_de(modulos: Iterable[object]) -> Registro:
    """Junta los comandos que declaran los módulos activos.

    Un módulo que no declara `comandos_telegram` no aporta ninguno, y eso no es
    un error: el bot no conoce a ningún módulo por su nombre (ADR 003, regla 1).
    Lo mismo vale para `recibir_telegram`, `reclama_telegram` y
    `clasificar_telegram`, que son las puertas de lo que llega sin comando.
    Si un módulo se comenta en el registro de módulos, sus comandos y su reparto
    desaparecen con él y el bot sigue arrancando.
    """
    registro = Registro()
    for modulo in modulos:
        declarar = getattr(modulo, "comandos_telegram", None)
        if declarar is not None:
            for comando in declarar():
                registro.anadir(comando)
        # Un módulo puede además hacerse cargo de lo que llega sin comando, y
        # decir si el mensaje es suyo y qué es. Las tres son opcionales: un
        # módulo que sólo declara `recibir_telegram` atiende lo que nadie reclamó.
        reaccion = getattr(modulo, "recibir_reaccion", None)
        if reaccion is not None:
            registro.anadir_receptor_reaccion(
                getattr(modulo, "nombre", ""), reaccion()
            )
        recibir = getattr(modulo, "recibir_telegram", None)
        if recibir is not None:
            registro.anadir_receptor(
                getattr(modulo, "nombre", ""),
                recibir(),
                reclama=getattr(modulo, "reclama_telegram", None),
                clasificar=getattr(modulo, "clasificar_telegram", None),
            )
    return registro


# --- El límite de Telegram ---------------------------------------------------
#
# Telegram no dice «no» cuando se le pide demasiado: dice «esperá N segundos» y
# lo dice en el cuerpo del `429` (`parameters.retry_after`). Reintentar a ciegas
# cada 5 s —lo que hacía el bucle— es martillar la puerta y alarga el castigo.
# Esperar lo que pide la API y repetir la **misma** llamada es lo que un cliente
# tiene que hacer, y es seguro: el `offset` no se toca hasta que el update se
# atendió, así que el reintento no pierde ni adelanta nada.

# Lo que se espera cuando el cuerpo no dice cuánto. Es el `sleep(5)` de siempre,
# sólo que ahora se sabe que era un límite y no un fallo cualquiera.
ESPERA_LIMITE = 5.0

# Un límite que no cede no puede dejar el bucle reintentando para siempre.
INTENTOS_LIMITE = 3


class LimiteDeTelegram(RuntimeError):
    """Telegram pidió esperar antes de volver a preguntar.

    `retry_after` son los segundos que dijo el cuerpo, o `None` si no los dijo;
    `metodo` es la llamada que se topó con el límite. El bucle espera y sigue; la
    pantalla lo pinta en vez de mostrar un 500.
    """

    def __init__(self, metodo: str, retry_after: float | None = None) -> None:
        self.metodo = metodo
        self.retry_after = retry_after
        self.segundos = ESPERA_LIMITE if retry_after is None else retry_after
        super().__init__(f"Telegram pidió esperar {_con_segundos(self.segundos)}")


def _con_segundos(valor: float) -> str:
    """«7 s» y no «7.0 s»: lo que se pinta lo lee una persona."""
    entero = int(valor)
    return f"{entero} s" if entero == valor else f"{valor} s"


def _motivo_limite(error: "LimiteDeTelegram") -> str:
    """Lo que se pinta cuando el límite no se fue solo. Nunca un 500."""
    return f"{error}: reintenta la pasada en un rato"


def _espera_del_cuerpo(carga: dict) -> float:
    """Los segundos que pide un `429` que vino en el cuerpo, no en el estado."""
    parametros = carga.get("parameters") or {}
    try:
        return float(parametros.get("retry_after", ESPERA_LIMITE))
    except (TypeError, ValueError):
        return ESPERA_LIMITE


def _espera_pedida(error: Exception) -> float | None:
    """Cuántos segundos pidió Telegram, o `None` si el error no es un límite.

    Un `429` con un cuerpo ilegible sigue siendo un límite: se espera
    `ESPERA_LIMITE` en vez de tratarlo como un fallo opaco.
    """
    if getattr(error, "code", None) != 429:
        return None
    try:
        return _espera_del_cuerpo(json.loads(error.read().decode()))
    except Exception:  # noqa: BLE001 - sin cuerpo legible sigue siendo un 429
        return ESPERA_LIMITE


# --- La API de Telegram ------------------------------------------------------

def _multipart(
    campos: dict, fichero: tuple[str, bytes, str]
) -> tuple[bytes, str]:
    """Un cuerpo `multipart/form-data` a mano: `sendPhoto` no acepta otra cosa.

    Telegram no lee un fichero de una URL con parámetros, así que la foto viaja
    como POST con partes separadas por una frontera. Se arma con la biblioteca
    estándar porque una dependencia nueva para tres cabeceras no se paga (S9).

    La frontera es aleatoria para que no pueda aparecer dentro de los bytes del
    fichero: una constante elegida a mano sí podría, y el cuerpo se cortaría en
    el sitio equivocado. Devuelve también el `Content-Type` que la anuncia, que
    es el que tiene que viajar en la petición.
    """
    frontera = os.urandom(8).hex()
    partes: list[bytes] = []
    for nombre, valor in campos.items():
        partes.append(
            (
                f"--{frontera}\r\n"
                f'Content-Disposition: form-data; name="{nombre}"\r\n\r\n'
                f"{valor}\r\n"
            ).encode("utf-8")
        )
    nombre_fichero, datos, mime = fichero
    partes.append(
        (
            f"--{frontera}\r\n"
            f'Content-Disposition: form-data; name="photo"; '
            f'filename="{nombre_fichero}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode("utf-8")
        + datos
        + b"\r\n"
    )
    partes.append(f"--{frontera}--\r\n".encode("utf-8"))
    return b"".join(partes), f"multipart/form-data; boundary={frontera}"


def llamar(
    token_: str,
    metodo: str,
    *,
    _adjunto: tuple[str, bytes, str] | None = None,
    **parametros,
) -> object:
    """La única salida a la red del bot.

    Todo lo demás se prueba sin token y sin red: los tests cambian esta función
    por una de mentira y miran qué se le pidió. También la foto sale por acá:
    con `_adjunto` la misma llamada viaja como POST multipart (`_multipart`),
    porque `sendPhoto` no acepta el fichero en el querystring.

    Un `429` no es un error: se espera lo que Telegram pide en `retry_after` y se
    repite la misma llamada, con los mismos parámetros. Si el límite sigue
    después de `INTENTOS_LIMITE` intentos levanta `LimiteDeTelegram`, y quien
    llama decide —el bucle espera y vuelve, el botón lo pinta—.
    """
    url = API.format(token=token_, metodo=metodo)
    if _adjunto is not None:
        cuerpo, tipo = _multipart(parametros, _adjunto)
        peticion = urllib.request.Request(
            url, data=cuerpo, headers={"Content-Type": tipo}
        )
    else:
        if parametros:
            url += "?" + urllib.parse.urlencode(parametros)
        peticion = url
    intento = 0
    while True:
        intento += 1
        causa = None
        try:
            with urllib.request.urlopen(peticion, timeout=70) as respuesta:
                carga = json.loads(respuesta.read().decode())
        except urllib.error.HTTPError as error:
            espera = _espera_pedida(error)
            if espera is None:
                raise
            causa = error
        else:
            if carga.get("error_code") == 429:
                # Un proxy puede devolver el límite con un 200: el cuerpo manda.
                espera = _espera_del_cuerpo(carga)
            elif not carga.get("ok"):
                raise RuntimeError(f"{metodo}: {carga}")
            else:
                return carga["result"]
        if intento >= INTENTOS_LIMITE:
            raise LimiteDeTelegram(metodo, espera) from causa
        time.sleep(espera)


def webhook_de(token_: str) -> str:
    """La URL del webhook registrado, o "" si el canal sigue siendo `getUpdates`.

    Es la única forma honesta de saber quién es el dueño del canal (S1 de
    `buzon-nube.md`): `getUpdates` y el webhook son excluyentes, y si Telegram
    empuja al Worker, el bot preguntando no recibe nada —contesta `409`—. Lo
    decide Telegram, no una variable de entorno que se puede quedar mintiendo.

    Una respuesta que no sea un diccionario cuenta como «no hay webhook»: el
    modo conservador es el que ya estaba.
    """
    info = llamar(token_, "getWebhookInfo")
    if not isinstance(info, dict):
        return ""
    return str(info.get("url") or "").strip()


# --- Los mensajes largos ------------------------------------------------------#
#
# Telegram rechaza un mensaje de más de 4096 caracteres. Mandarlo entero es no
# mandar nada: la API contesta error y el usuario se queda sin la respuesta (la
# ayuda con veinte comandos, un listado largo). Se trocea por el último corte que
# entra, de más a menos: párrafo, línea, palabra.
LIMITE_MENSAJE = 4096


def trocear(texto: str, limite: int = LIMITE_MENSAJE) -> list[str]:
    """Parte el texto en trozos que Telegram acepta, en orden y sin perder nada.

    Un texto que entra en un mensaje vuelve como una lista de uno: el caso
    normal —la respuesta corta— sigue siendo una sola llamada.
    """
    if len(texto) <= limite:
        return [texto]
    trozos: list[str] = []
    resto = texto
    while len(resto) > limite:
        corte = _corte(resto, limite)
        trozos.append(resto[:corte])
        resto = resto[corte:]
    if resto:
        trozos.append(resto)
    return trozos


def _corte(resto: str, limite: int) -> int:
    """Dónde terminar el trozo: lo más cerca del límite sin partir una palabra.

    Se prefiere el final de un párrafo, después el de una línea y después un
    espacio. Un corte que dejaría el trozo a menos de la mitad de su capacidad no
    es un corte sino un trozo diminuto —un párrafo al principio y 4090 caracteres
    de castigo—: en ese caso se baja de nivel. Si el texto es una sola palabra
    más larga que el límite no hay nada que respetar y se corta donde entra.
    """
    finales = [
        _tras(resto, "\n\n", limite),
        _tras(resto, "\n", limite),
        _tras(resto, " ", limite),
    ]
    minimo = limite // 2
    for final in finales:
        if final and final >= minimo:
            return final
    return max(finales) or limite


def _tras(resto: str, separador: str, limite: int) -> int:
    """La posición justo después del último `separador` que entra, o 0."""
    indice = resto.rfind(separador, 0, limite)
    return 0 if indice < 0 else indice + len(separador)


def responder(token_: str, chat_id, texto: str) -> None:
    """Manda la respuesta al chat, en los mensajes que hagan falta.

    Un texto que entra en un mensaje es una sola llamada, como siempre; uno más
    largo se trocea (`trocear`) y se manda en orden, porque Telegram rechaza más
    de `LIMITE_MENSAJE` caracteres y una respuesta larga no puede quedarse sin
    llegar. Un fallo de red no puede tumbar el bucle: se cuenta en la salida de
    error y se sigue con el trozo siguiente, que puede entrar igual.
    """
    trozos = trocear(texto)
    for numero, trozo in enumerate(trozos, start=1):
        try:
            llamar(token_, "sendMessage", chat_id=chat_id, text=trozo)
        except Exception as error:  # noqa: BLE001 - el bucle no muere por red
            cual = "" if len(trozos) == 1 else f" (trozo {numero} de {len(trozos)})"
            print(
                f"telegram: no se pudo responder{cual} "
                f"({type(error).__name__}: {error})",
                file=sys.stderr,
            )


def enviar_foto(token_: str, chat_id, ruta, pie: str = "") -> int | None:
    """Manda una imagen al chat y devuelve su `message_id`, o `None`.

    La agenda del día es una sola foto y no diez mensajes (S9): lo que el
    usuario pidió es abrir el móvil y ver el día entero de una vez. El pie es
    opcional, y cuando viene vacío no se manda `caption` —una clave vacía deja
    el mensaje con un pie en blanco en vez de sin pie—.

    Sin token o sin fichero no se llama a la API: no hay nada que mandar y la
    red no hace falta para saberlo. Cualquier otra cosa —red, JSON raro— se
    cuenta en la salida de error y devuelve `None`, igual que `responder`: el
    bucle del bot no puede morir por no poder mandar una foto.
    """
    if not (token_ or "").strip():
        return None
    camino = Path(ruta)
    if not camino.is_file():
        return None
    try:
        datos = camino.read_bytes()
        parametros: dict = {"chat_id": chat_id}
        if pie:
            parametros["caption"] = pie
        resultado = llamar(
            token_,
            "sendPhoto",
            _adjunto=(camino.name, datos, _mime(camino)),
            **parametros,
        )
    except Exception as error:  # noqa: BLE001 - el bucle no muere por no mandar
        print(
            f"telegram: no se pudo mandar la foto "
            f"({type(error).__name__}: {error})",
            file=sys.stderr,
        )
        return None
    try:
        return int(resultado["message_id"])
    except (KeyError, TypeError, ValueError):
        # Una respuesta sin `message_id` no es un fallo que haya que contar dos
        # veces: la foto puede haber llegado y lo único que falta es el id.
        return None


def _mime(camino: Path) -> str:
    """El tipo por extensión; lo desconocido viaja como binario.

    Telegram no deduce el tipo de un `sendPhoto`: si manda `octet-stream` lo
    trata como documento y la foto deja de verse en el chat.
    """
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
    }.get(camino.suffix.lower(), "application/octet-stream")


def reaccionar(token_: str, chat_id, message_id, emoji: str = REACCION) -> None:
    """La reacción al mensaje. Best-effort: si la API no la acepta, no pasa nada.

    `👀` al recibir y `👍` al quedar ingerido. Telegram sólo acepta su lista
    cerrada de emojis como reacción, así que una que no esté ahí no es un error
    del bot: es una reacción que se pierde, y el registro no depende de ella.
    """
    if message_id is None:
        return
    try:
        llamar(
            token_,
            "setMessageReaction",
            chat_id=chat_id,
            message_id=message_id,
            reaction=json.dumps([{"type": "emoji", "emoji": emoji}]),
        )
    except Exception:  # noqa: BLE001 - la reacción es cortesía, no información
        pass


def publicar_comandos(token_: str, registro: Registro) -> None:
    """`setMyCommands`: el menú del bot sale del registro, no de una lista aparte.

    Se lee de vuelta en vez de confiar en que salió: un `setMyCommands` que falla
    deja al usuario con el menú viejo y sin manera de saber por qué. Pasó de
    verdad —la agenda existía, contestaba, y en el menú del chat no estaba— y la
    única pista era un `print` en la salida de error que nadie mira.

    Un reintento, no un bucle: si Telegram no acepta el menú dos veces, no lo va
    a aceptar la tercera, y el bot sigue contestando igual sin él.
    """
    querido = registro.para_la_api()
    for _ in (1, 2):
        try:
            llamar(token_, "setMyCommands", commands=json.dumps(querido))
        except Exception as error:  # noqa: BLE001 - sin menú el bot sigue contestando
            print(f"telegram: no se publicó el menú ({type(error).__name__}: {error})",
                  file=sys.stderr)
            continue
        if _menu_publicado(token_, querido):
            return
        print("telegram: el menú no quedó como se pidió; se reintenta",
              file=sys.stderr)
    print("telegram: el menú del bot quedó incompleto", file=sys.stderr)


def _menu_publicado(token_: str, querido: list[dict]) -> bool:
    """Si Telegram tiene exactamente los comandos que se le pidieron.

    Se comparan los nombres como conjunto y no la lista entera: el orden y las
    descripciones los puede normalizar Telegram, y un menú con los comandos
    correctos en otro orden no es un menú roto.
    """
    try:
        resultado = llamar(token_, "getMyCommands")
    except Exception:  # noqa: BLE001 - no poder verificar no es mentir
        return False
    # `llamar` devuelve el `result` pelado (una lista) cuando el método contesta
    # una lista; se aceptan las dos formas para no depender de eso.
    if isinstance(resultado, dict):
        resultado = resultado.get("result") or []
    actual = {str(c.get("command")) for c in (resultado or [])}
    return actual == {str(c["command"]) for c in querido}


# Los dos adjuntos que el bot guarda (S4). El valor es el que queda en
# `telegram_update.adjunto_tipo`, que es lo que la pantalla mira para decidir si
# pinta miniatura o ficha de documento.
ADJUNTO_FOTO = "photo"
ADJUNTO_DOCUMENTO = "document"


def describir(update: dict) -> dict:
    """Lo que el bot necesita de un update, sin bajar ningún archivo.

    `adjunto` es `None` si el mensaje no trae ninguno y, si no, un dict con
    `tipo`, `file_id`, `nombre`, `mime` y `bytes` (S4). `file_id` es lo único
    que permite volver a pedir el archivo —con `getFile`—, así que se guarda
    aunque el archivo no se descargue desde acá: caduca, y por eso se pide al
    pintar y no se copia a disco.

    `texto` es lo que escribió la persona y, en un adjunto, su pie (`caption`):
    una foto con pie tiene texto y adjunto, y una foto sin pie sigue teniendo
    adjunto aunque no tenga texto. No se descarga nada: describir sólo lee.
    """
    mensaje = update.get("message") or update.get("edited_message") or {}
    chat = mensaje.get("chat") or {}
    remitente = mensaje.get("from") or {}
    texto = mensaje.get("text")
    if texto is None:
        # El pie es el texto del mensaje cuando no hay `text` propio: es lo que
        # la persona escribió en el mismo mensaje, y perderlo dejaría la fila
        # como «sin texto» aunque el usuario vea su frase en Telegram.
        texto = mensaje.get("caption") or ""
    return {
        "update_id": update.get("update_id"),
        "chat_id": chat.get("id"),
        "user_id": remitente.get("id"),
        "message_id": mensaje.get("message_id"),
        "texto": (texto or "").strip(),
        "adjunto": _adjunto(mensaje),
    }


def describir_reaccion(update: dict) -> dict | None:
    """Lo que el bot necesita de un `message_reaction`, o `None` si no lo es.

    Una reacción es un update distinto: no trae `message`, trae el `message_id`
    del mensaje reaccionado y la lista de reacciones nuevas. `reaccion` es el
    emoji de la primera —o cadena vacía cuando el usuario la quitó—, y el
    `user_id` es de quien reaccionó, que es a quien hay que autorizar.
    """
    reaccion = update.get("message_reaction") or {}
    if not reaccion:
        return None
    chat = reaccion.get("chat") or {}
    usuario = reaccion.get("user") or {}
    emojis = [
        nueva.get("emoji") or ""
        for nueva in (reaccion.get("new_reaction") or [])
        if (nueva or {}).get("type") == "emoji"
    ]
    return {
        "update_id": update.get("update_id"),
        "chat_id": chat.get("id"),
        "user_id": usuario.get("id"),
        "message_id": reaccion.get("message_id"),
        "reaccion": (emojis[0] if emojis else "").strip(),
    }


def _adjunto(mensaje: dict) -> dict | None:
    """El adjunto del mensaje en la forma que se guarda, o `None` si no trae.

    Una foto llega como la lista de tamaños del **mismo** archivo, de menor a
    mayor: el `file_id` del último es el de más resolución, y es el que sirve
    para pedir la miniatura. Los demás se tiran porque son la misma foto más
    chica y no hay nada que elegir.

    Un documento llega entero y se copia tal cual, sin inventar los campos que
    el mensaje no traiga: un `nombre` vacío dice que Telegram no lo mandó, y
    rellenarlo con el `file_id` haría pasar un identificador por un nombre.
    """
    foto = mensaje.get("photo") or ()
    if foto:
        ultimo = foto[-1] or {}
        return {
            "tipo": ADJUNTO_FOTO,
            "file_id": ultimo.get("file_id") or "",
            "nombre": "",
            "mime": "",
            "bytes": 0,
        }
    documento = mensaje.get("document") or {}
    if documento:
        return {
            "tipo": ADJUNTO_DOCUMENTO,
            "file_id": documento.get("file_id") or "",
            "nombre": documento.get("file_name") or "",
            "mime": documento.get("mime_type") or "",
            "bytes": int(documento.get("file_size") or 0),
        }
    return None


# --- La bandeja (A15) ---------------------------------------------------------
#
# Lo que llega se guarda **antes** de despacharse y se marca **después**. En ese
# orden, un proceso que muere en medio deja el mensaje como `pendiente` —visible
# y reclasificable a mano— en vez de perderlo. Al revés se perdería para
# siempre: el `offset` de Telegram ya lo habría confirmado.
#
# El `offset` durable es la otra mitad. Sin él, al reiniciar el bucle vuelve a
# pedir desde cero y Telegram reentrega lo último; con él, ni se repite ni se
# salta nada. Va en `telegram_estado` y no en `preferencias` porque no es algo
# que el usuario elija desde la pantalla.

ESTADO_PENDIENTE = "pendiente"
ESTADO_CAPTURADO = "capturado"
ESTADO_FALLO = "fallo"
ESTADO_IGNORADO = "ignorado"

# Los motivos que escribe el propio bot. Van aquí y no en la pantalla porque son
# el contrato entre lo que se guarda y lo que se lee: si cambia el texto, cambia
# en un sitio y la pantalla deja de reconocerlo.
MOTIVO_SIN_TEXTO = "sin texto: adjunto no soportado"
MOTIVO_SIN_RECEPTOR = "nadie lo atendió"
MOTIVO_NO_AUTORIZADO = "remitente fuera de la lista blanca"

CLAVE_OFFSET = "offset"

# El bucle del bot y la pasada a mano corren en hilos distintos del mismo
# proceso y comparten la bandeja. Sin este cerrojo los dos pueden leer el mismo
# update como `pendiente` —el bucle todavía no confirmó el `offset`— y
# despacharlo cada uno: la nota escrita dos veces, el gasto insertado dos veces.
# El cerrojo es del proceso y no de la base porque no hay nada que bloquear en
# SQLite sin abrir una transacción larga que estorbaría a la web.
CERROJO = threading.Lock()

# Los updates que un hilo tiene tomados ahora mismo. Va bajo el mismo `CERROJO`
# que el estado y no lo sustituye: el cerrojo se suelta mientras corre la red —el
# 👀, la respuesta, el 👍—, y en esa ventana la fila sigue `pendiente` en la
# bandeja, así que otro hilo la vería como suya. Esta marca es la que cierra esa
# ventana sin retener el cerrojo durante dos llamadas de 70 s.
EN_CURSO: set = set()


def guardar_update(conn: sqlite3.Connection, datos: dict) -> bool:
    """Guarda un update en la bandeja. Devuelve si era nuevo.

    `INSERT OR IGNORE` y no `INSERT`: Telegram entrega *al menos una vez*, así
    que el mismo `update_id` puede volver, y no puede duplicarse ni pisar lo que
    ya se decidió sobre él.

    El adjunto (S4) va en cinco columnas de `telegram_update`, que es lo que
    necesita el shell para volver a pedirlo:

      - `adjunto_tipo`: `photo` o `document`.
      - `adjunto_file_id`: el `file_id` que se le pasa a `getFile` para pedir el
        archivo o su miniatura. De una foto, el del tamaño mayor.
      - `adjunto_nombre`: el `file_name` del documento.
      - `adjunto_mime`: su `mime_type`.
      - `adjunto_bytes`: su `file_size`.

    Un mensaje sin adjunto las deja vacías y en `0`, no en `NULL`: no traer
    adjunto es un dato sabido, no uno que falte, y así la pantalla no tiene que
    distinguir dos ausencias que significan lo mismo. Las que son del documento
    quedan vacías en una foto, que no tiene nombre ni tipo propio.
    """
    adjunto = datos.get("adjunto") or {}
    cursor = conn.execute(
        "INSERT OR IGNORE INTO telegram_update "
        "(update_id, chat_id, user_id, message_id, texto, "
        "adjunto_tipo, adjunto_file_id, adjunto_nombre, adjunto_mime, "
        "adjunto_bytes, recibido_at, estado) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now', 'localtime'), ?)",
        (
            datos.get("update_id"),
            datos.get("chat_id"),
            datos.get("user_id"),
            datos.get("message_id"),
            datos.get("texto") or "",
            adjunto.get("tipo") or "",
            adjunto.get("file_id") or "",
            adjunto.get("nombre") or "",
            adjunto.get("mime") or "",
            int(adjunto.get("bytes") or 0),
            ESTADO_PENDIENTE,
        ),
    )
    return cursor.rowcount > 0


def marcar(
    conn: sqlite3.Connection,
    update_id,
    estado: str,
    *,
    destino: str | None = None,
    respuesta: str | None = None,
    motivo: str | None = None,
    clasificacion: str | None = None,
    sugerida: str | None = None,
    revisado: bool = False,
) -> None:
    """Dice qué pasó con un update. Un id que no está no es un error.

    La clasificación se escribe acá y no al guardar: al guardar todavía no se
    despachó nada, así que nadie sabe qué es. Una fila que murió antes de
    despacharse se queda con `NULL`, que se lee como `sin_clasificar` —que es la
    verdad— en vez de con una etiqueta adivinada.

    `sugerida` es la apuesta del bot y la escribe **una sola vez** el que dedujo
    la etiqueta: el `COALESCE` hace que la primera gane, así que corregirla desde
    el panel no borra qué había deducido el bot. La diferencia entre las dos es
    el único dato que dice dónde están mal las reglas de deducción.

    `revisado` es la **acción manual** del usuario, y es lo que saca la fila de
    la bandeja (S6). El bot nunca lo pasa: ingerir y clasificar es trabajo suyo,
    y un mensaje que el usuario no miró sigue esperándolo aunque el bot ya lo
    haya guardado.
    """
    conn.execute(
        "UPDATE telegram_update SET "
        "estado = ?, destino = COALESCE(?, destino), "
        "respuesta = COALESCE(?, respuesta), motivo = COALESCE(?, motivo), "
        "clasificacion = COALESCE(?, clasificacion), "
        "clasificacion_sugerida = COALESCE(clasificacion_sugerida, ?), "
        "revisado_at = CASE WHEN ? THEN COALESCE(revisado_at, datetime('now', 'localtime')) "
        "ELSE revisado_at END "
        "WHERE update_id = ?",
        (
            estado,
            destino,
            respuesta,
            motivo,
            clasificacion,
            sugerida,
            1 if revisado else 0,
            update_id,
        ),
    )


def offset_guardado(conn: sqlite3.Connection) -> int | None:
    """El último `offset` confirmado, o `None` si es la primera vez.

    Un valor ilegible —una base editada a mano— se trata como si no hubiera: el
    bucle vuelve a pedir desde cero y Telegram reentrega. Preferimos un
    duplicado, que la bandeja absorbe, a un mensaje perdido.
    """
    fila = conn.execute(
        "SELECT valor FROM telegram_estado WHERE clave = ?", (CLAVE_OFFSET,)
    ).fetchone()
    if fila is None:
        return None
    try:
        return int(fila["valor"])
    except (TypeError, ValueError):
        return None


def guardar_offset(conn: sqlite3.Connection, valor: int) -> None:
    """Confirma hasta dónde se atendió. Se pisa: no se acumulan filas."""
    conn.execute(
        "INSERT INTO telegram_estado (clave, valor) VALUES (?, ?) "
        "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
        (CLAVE_OFFSET, str(int(valor))),
    )


def pendientes(conn: sqlite3.Connection, limite: int = 50) -> list[dict]:
    """Lo que llegó y todavía no tuvo una acción manual, lo más nuevo primero.

    Lo que decide no es `estado` sino `revisado_at` (S6): un mensaje que el bot
    ya ingirió y clasificó sigue en la lista hasta que el usuario lo toque, que
    es lo que el usuario entiende por «pendiente». Los `fallo` entran por la
    misma puerta, sin nombrarlos: no consta que el usuario los haya mirado.

    Lo `ignorado` —un remitente fuera de la lista blanca— no es asunto del
    usuario y no aparece, ni siquiera sin revisar.

    El adjunto viaja con la fila (S4): sin sus cinco columnas el shell no puede
    pintar la miniatura de una foto ni el nombre de un documento, y la fila
    vuelve a parecer un mensaje que llegó vacío.
    """
    filas = conn.execute(
        "SELECT update_id, chat_id, user_id, message_id, texto, recibido_at, "
        "estado, destino, motivo, "
        "adjunto_tipo, adjunto_file_id, adjunto_nombre, adjunto_mime, "
        "adjunto_bytes, "
        "COALESCE(clasificacion, ?) AS clasificacion "
        "FROM telegram_update WHERE revisado_at IS NULL AND estado <> ? "
        "ORDER BY update_id DESC LIMIT ?",
        (SIN_CLASIFICAR, ESTADO_IGNORADO, limite),
    ).fetchall()
    return [dict(fila) for fila in filas]


def por_clasificacion(
    conn: sqlite3.Connection, clasificacion: str, limite: int = 50
) -> list[dict]:
    """Los updates de una clasificación que esperan una acción manual.

    Es el filtro del panel (S4): una vista, no un cambio de estado. Una fila sin
    clasificar cuenta como `sin_clasificar`, no desaparece del listado.

    Con el mismo predicado que el conteo del chip y que la tarjeta (S6): si la
    lista trajera también lo que el usuario ya decidió, el chip diría «2» y
    habría tres renglones, que es justo lo que el usuario no podía entender.

    Trae las mismas columnas que `pendientes`, adjunto incluido: una foto
    filtrada por su clasificación se pinta igual que en la lista de siempre.
    """
    filas = conn.execute(
        "SELECT update_id, chat_id, user_id, message_id, texto, recibido_at, "
        "estado, destino, motivo, "
        "adjunto_tipo, adjunto_file_id, adjunto_nombre, adjunto_mime, "
        "adjunto_bytes, "
        "COALESCE(clasificacion, ?) AS clasificacion "
        "FROM telegram_update WHERE COALESCE(clasificacion, ?) = ? "
        "AND revisado_at IS NULL AND estado <> ? "
        "ORDER BY update_id DESC LIMIT ?",
        (SIN_CLASIFICAR, SIN_CLASIFICAR, clasificacion, ESTADO_IGNORADO, limite),
    ).fetchall()
    return [dict(fila) for fila in filas]


def conteo_por_clasificacion(conn: sqlite3.Connection) -> dict[str, int]:
    """Cuántos hay de cada clasificación, con las cinco del vocabulario a cero.

    Devolver las claves vacías y no sólo las que tienen filas evita que el panel
    invente el vocabulario por su cuenta: las pinta porque existen.

    Cuenta lo que espera una acción manual, no el historial (S6): la suma de los
    chips tiene que dar el número de la tarjeta. Contando todo, el chip decía
    «para leer 2» con una sola cosa esperando al usuario.
    """
    cuenta = {clasificacion: 0 for clasificacion in CLASIFICACIONES}
    filas = conn.execute(
        "SELECT COALESCE(clasificacion, ?) AS c, COUNT(*) AS n "
        "FROM telegram_update WHERE revisado_at IS NULL AND estado <> ? "
        "GROUP BY c",
        (SIN_CLASIFICAR, ESTADO_IGNORADO),
    ).fetchall()
    for fila in filas:
        if fila["c"] in cuenta:
            cuenta[fila["c"]] = fila["n"]
    return cuenta


def contar_pendientes(conn: sqlite3.Connection) -> int:
    """Cuántos esperan una acción manual, sin el tope de `pendientes`.

    El mismo predicado que `pendientes`, para que la tarjeta y la lista no
    puedan decir cosas distintas.
    """
    return conn.execute(
        "SELECT COUNT(*) AS n FROM telegram_update "
        "WHERE revisado_at IS NULL AND estado <> ?",
        (ESTADO_IGNORADO,),
    ).fetchone()["n"]


def estado_de(conn: sqlite3.Connection, update_id) -> str | None:
    """En qué quedó un update, o `None` si no está en la bandeja."""
    fila = conn.execute(
        "SELECT estado FROM telegram_update WHERE update_id = ?", (update_id,)
    ).fetchone()
    return fila["estado"] if fila else None


def total_de(conn: sqlite3.Connection) -> int:
    """Cuántos updates se han guardado en total."""
    return conn.execute("SELECT COUNT(*) AS n FROM telegram_update").fetchone()["n"]


def pasada(
    token_: str,
    registro: Registro,
    *,
    whitelist: Iterable[int] = (),
    conn: sqlite3.Connection | None = None,
) -> dict:
    """Una sola pasada a Telegram: pide, guarda, atiende y confirma.

    Es lo que hace el botón de refrescar (S1). Tres cosas la hacen segura al
    lado del bucle:

      - `timeout=0`: sin sonda larga, el botón contesta ya en vez de esperar 50
        segundos a que alguien escriba.
      - Comparte el `offset` durable con el bucle, así que pide desde donde el
        bucle se quedó.
      - Un update que ya está en la bandeja en estado terminal **no se vuelve a
        despachar**: los dos leen el mismo offset y Telegram entrega al menos
        una vez, y repetir el efecto duplicaría la nota o el gasto.

    Devuelve un resumen para la pantalla. Nunca levanta: un fallo de red o un
    token que falta son un motivo que se pinta, no un 500.
    """
    resumen = {
        "ok": False,
        "recibidos": 0,
        "nuevos": 0,
        "pendientes": 0,
        "motivo": None,
    }
    if conn is None:
        resumen["motivo"] = "no hay base: no se puede guardar lo que llegue"
        return resumen

    resumen["pendientes"] = contar_pendientes(conn)
    limpio = (token_ or "").strip()
    if not limpio:
        resumen["motivo"] = (
            "falta el token del bot: no hay a quién preguntar"
        )
        return resumen

    antes = total_de(conn)
    offset = offset_guardado(conn)
    try:
        updates = llamar(
            limpio,
            "getUpdates",
            offset=offset or 0,
            timeout=0,
            allowed_updates=json.dumps(["message"]),
        )
    except LimiteDeTelegram as error:
        # Un límite no es un 500: es un motivo que la pantalla pinta.
        resumen["motivo"] = _motivo_limite(error)
        return resumen
    except Exception as error:  # noqa: BLE001 - la pantalla pinta el motivo
        resumen["motivo"] = f"Telegram no contestó: {type(error).__name__}: {error}"
        return resumen

    recibidos = list(updates or ())
    fallos = 0
    limite = None
    for update in recibidos:
        siguiente = (update.get("update_id") or 0) + 1
        try:
            atender_update(limpio, registro, update, whitelist, conn=conn)
            guardar_offset(conn, siguiente)
        except LimiteDeTelegram as error:
            # La red de este update se topó con el límite: no es un mensaje
            # perdido ni un 500, es un motivo que se pinta.
            limite = error
            fallos += 1
        except Exception:  # noqa: BLE001 - el botón nunca revienta
            # `pasada` promete no levantar: si la base falla, se cuenta y se
            # sigue, y el motivo se pinta en la pantalla en vez de un 500.
            fallos += 1

    try:
        resumen.update(
            ok=fallos == 0,
            recibidos=len(recibidos),
            nuevos=total_de(conn) - antes,
            pendientes=contar_pendientes(conn),
        )
    except Exception as error:  # noqa: BLE001 - la pantalla pinta el motivo
        resumen["motivo"] = f"la base no respondió: {type(error).__name__}: {error}"
        return resumen

    if limite is not None:
        resumen["motivo"] = _motivo_limite(limite)
    elif fallos:
        resumen["motivo"] = (
            f"{fallos} de {len(recibidos)} mensajes no se pudieron guardar"
        )
    return resumen


def atender_update(
    token_: str,
    registro: Registro,
    update: dict,
    whitelist: Iterable[int] = (),
    *,
    conn: sqlite3.Connection | None = None,
) -> str | None:
    """Atiende un update: guarda, reacciona, despacha, contesta y marca.

    El orden importa y es lo que hace que un mensaje no se pierda: **se guarda
    antes de despachar** y se marca después. Si el proceso muere en medio, la
    fila queda `pendiente` y el usuario la ve; al revés, el `offset` de Telegram
    ya la habría confirmado y se perdería para siempre.

    La lista blanca se mira después de guardar: un remitente no autorizado queda
    `ignorado` con su motivo, no desaparece. Sin ella no atiende a nadie: los
    comandos escriben en el vault y en la base, así que una lista vacía es una
    configuración que falta y no un permiso abierto.

    `conn` es opcional para que el despacho se pueda probar sin base. Con base,
    la bandeja es lo que garantiza S2.

    Con base, el `CERROJO` se toma para el **estado** —guardar, comprobar
    repetido, resolver y marcar— y se suelta para la red: el 👀, la respuesta y
    el 👍 son llamadas de 70 s de límite y no pueden tener al bucle y al botón
    esperándose entre ellos. Que el mismo update no se despache dos veces lo
    garantiza `EN_CURSO`, que se toma y se suelta bajo el mismo cerrojo.
    """
    if update.get("message_reaction"):
        return _atender_reaccion(token_, registro, update, whitelist)
    if conn is None:
        return _atender_sin_bandeja(token_, registro, update, whitelist)

    datos = describir(update)
    with CERROJO:
        if not _se_atiende(conn, datos, whitelist):
            return None
        EN_CURSO.add(datos["update_id"])
    try:
        # El 👀 sale ya, y fuera del cerrojo: es una llamada de red y el mensaje
        # ya está guardado, así que el usuario sabe que el bot lo tiene aunque
        # el comando tarde.
        reaccionar(token_, datos["chat_id"], datos["message_id"])
        # El intérprete va acá, **fuera del cerrojo y antes del despacho**: piensa
        # en segundos, y hacerlo bajo el cerrojo deja el bot mudo mientras tanto
        # (S8 de `telegram-interprete.md`). Si no reclama el mensaje, el camino
        # de siempre sigue exactamente igual.
        atencion = _atencion_del_interprete(registro, datos)
        if atencion is None:
            with CERROJO:
                atencion = registro.resolver(
                    datos["texto"], update_id=datos["update_id"]
                )
        if atencion.foto:
            enviar_foto(token_, datos["chat_id"], atencion.foto, pie=atencion.respuesta or "")
        elif atencion.respuesta:
            responder(token_, datos["chat_id"], atencion.respuesta)
        with CERROJO:
            estado = _marcar_atencion(conn, datos, atencion)
        if estado == ESTADO_CAPTURADO:
            # Ya está registrado en la bandeja: recién ahora hay un «entró» que
            # acusar. Se pide después de `marcar` —y fuera del cerrojo— para que
            # una reacción que tarde no retrase el registro de los demás.
            reaccionar(
                token_, datos["chat_id"], datos["message_id"], REACCION_INGERIDO
            )
        return atencion.respuesta
    finally:
        with CERROJO:
            EN_CURSO.discard(datos["update_id"])


def _atender_reaccion(
    token_: str,
    registro: Registro,
    update: dict,
    whitelist: Iterable[int],
) -> str | None:
    """Una reacción: la entiende el módulo que mandó el mensaje reaccionado.

    No se guarda en la bandeja ni se clasifica: no es un mensaje, no tiene texto
    y no hay nada que el usuario quiera releer. Lo que sí se mira es quién
    reaccionó: una reacción marca una entrega como entregada, y eso es una
    escritura que sólo puede hacer su dueño.
    """
    datos = describir_reaccion(update)
    if datos is None or not datos["reaccion"]:
        return None
    if not autorizado(datos["user_id"], whitelist):
        return None
    respuesta = registro.reaccion(datos)
    if respuesta:
        responder(token_, datos["chat_id"], respuesta)
    return respuesta


def _se_atiende(
    conn: sqlite3.Connection, datos: dict, whitelist: Iterable[int]
) -> bool:
    """La parte de estado: guardar, ver si ya se atendió, quién es y qué trae.

    Corre bajo `CERROJO` y devuelve si hay algo que despachar. Lo que no se
    despacha —un remitente fuera de la lista, un adjunto sin texto— sale ya
    marcado y con su motivo, para que el usuario lo vea en la bandeja en vez de
    que desaparezca en silencio.
    """
    nuevo = guardar_update(conn, datos)
    if not nuevo and estado_de(conn, datos["update_id"]) != ESTADO_PENDIENTE:
        # Ya se atendió. El bucle y la pasada a mano comparten `offset`, y
        # Telegram entrega *al menos una vez*: repetir el efecto duplicaría la
        # nota o el gasto. Un `pendiente` sí se reintenta —nunca llegó a
        # despacharse, o nadie lo atendió—.
        return False
    if datos["update_id"] in EN_CURSO:
        # Otro hilo lo está despachando ahora mismo. La fila sigue `pendiente`
        # porque todavía no se marcó, así que sin esta marca el bucle y el botón
        # lo despacharían los dos: la nota escrita dos veces, el gasto insertado
        # dos veces.
        return False
    if not autorizado(datos["user_id"], whitelist):
        marcar(
            conn, datos["update_id"], ESTADO_IGNORADO,
            motivo=MOTIVO_NO_AUTORIZADO,
        )
        return False
    if not datos["texto"]:
        marcar(
            conn, datos["update_id"], ESTADO_PENDIENTE, motivo=MOTIVO_SIN_TEXTO
        )
        return False
    return True


def _marcar_atencion(
    conn: sqlite3.Connection, datos: dict, atencion: "Atencion"
) -> str:
    """Escribe cómo quedó el update y devuelve su estado. Bajo `CERROJO`."""
    if atencion.motivo:
        estado, motivo = ESTADO_FALLO, atencion.motivo
    elif atencion.destino is None and atencion.respuesta is None:
        estado, motivo = ESTADO_PENDIENTE, MOTIVO_SIN_RECEPTOR
    else:
        estado, motivo = ESTADO_CAPTURADO, None
    etiqueta = clasificar(datos["texto"], atencion)
    marcar(
        conn, datos["update_id"], estado,
        destino=atencion.destino,
        respuesta=atencion.respuesta,
        motivo=motivo,
        clasificacion=etiqueta,
        # Lo que dedujo el bot es su apuesta, y se guarda aparte para que una
        # corrección del usuario no borre de dónde venía (S6).
        sugerida=etiqueta,
    )
    return estado


def _atencion_del_interprete(registro: Registro, datos: dict) -> "Atencion | None":
    """Le pregunta al intérprete si el mensaje es una orden suya.

    Sin intérprete enchufado, `None` y el despacho de siempre. Un texto que abre
    con `/` no se le pasa: los comandos ya tienen quien los atienda y no hay nada
    que interpretar en una sintaxis exacta.

    Un intérprete que falla —modelo apagado, respuesta rara— devuelve `None` con
    su aviso por la salida de error: el mensaje sigue su camino y no se pierde.
    """
    interprete = registro.interprete
    if interprete is None:
        return None
    texto = (datos.get("texto") or "").strip()
    if not texto or texto.startswith("/"):
        return None
    try:
        respuesta = interprete(
            texto, update_id=datos["update_id"], chat_id=datos["chat_id"]
        )
    except Exception as error:  # noqa: BLE001 - el intérprete no tumba el bot
        print(
            f"telegram: el intérprete falló ({type(error).__name__}: {error})",
            file=sys.stderr,
        )
        return None
    if respuesta is None:
        return None
    foto_ruta = None
    texto_resp = respuesta
    if isinstance(respuesta, dict):
        foto_ruta = respuesta.get("foto")
        texto_resp = respuesta.get("texto") or respuesta.get("respuesta") or ""
    elif isinstance(respuesta, (tuple, list)) and len(respuesta) == 2:
        texto_resp, foto_ruta = respuesta
    return Atencion(destino=INTERPRETE, respuesta=str(texto_resp), foto=foto_ruta)


def _atender_sin_bandeja(
    token_: str,
    registro: Registro,
    update: dict,
    whitelist: Iterable[int],
) -> str | None:
    """El camino sin base: no hay nada que guardar ni que marcar.

    Sin bandeja no hay cerrojo ni marca de «entró»: sólo el despacho, que es lo
    que se prueba sin abrir una base.
    """
    datos = describir(update)
    if not autorizado(datos["user_id"], whitelist):
        return None
    if not datos["texto"]:
        return None
    reaccionar(token_, datos["chat_id"], datos["message_id"])
    atencion = _atencion_del_interprete(registro, datos) or registro.resolver(
        datos["texto"], update_id=datos["update_id"]
    )
    if atencion.foto:
        enviar_foto(token_, datos["chat_id"], atencion.foto, pie=atencion.respuesta or "")
    elif atencion.respuesta:
        responder(token_, datos["chat_id"], atencion.respuesta)
    return atencion.respuesta


def bucle(
    token_: str,
    registro: Registro,
    *,
    whitelist: Iterable[int] = (),
    parar: threading.Event | None = None,
    conn: sqlite3.Connection | None = None,
) -> None:
    """La sonda larga: pide updates, atiende y confirma con el `offset`.

    El `offset` es lo único que confirma la entrega, así que se guarda en disco
    después de cada update: sin eso, un reinicio vuelve a pedir desde cero y
    Telegram reentrega lo último. Con eso, ni se repite ni se salta nada.

    Un límite de Telegram (`429`) no se espera acá: lo espera `llamar`, que
    reintenta la misma llamada con el mismo `offset` tantas veces como Telegram
    pida. El `sleep(5)` de abajo es para la red que falla sin decir cuándo
    volver, y tampoco mueve el `offset`: eso sólo pasa cuando el update se
    atendió.

    El orden sigue siendo atender y después confirmar: al revés, un fallo en el
    medio perdería el mensaje para siempre. Y si el proceso muere antes de
    confirmar, el mensaje vuelve —de ahí que los comandos sean idempotentes y
    reciban el `update_id`, y que la bandeja ignore el repetido.

    `parar` es el freno que usa la app al apagarse; sin él el bucle no termina.
    `conn` es la base del hilo del bot, que no puede ser la de la web (sqlite3 no
    comparte conexión entre hilos). Sin `conn` el bucle es el de antes.
    """
    offset = offset_guardado(conn) if conn is not None else None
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
            offset = (update.get("update_id") or 0) + 1
            try:
                atender_update(token_, registro, update, whitelist, conn=conn)
                if conn is not None:
                    guardar_offset(conn, offset)
            except Exception as error:  # noqa: BLE001 - un update no tumba el bucle
                # Una base que falla —disco lleno, cerrojo que no cede— no puede
                # llevarse el bot. Ese mensaje se pierde, sí, pero un bucle que
                # muere deja de recibir todos los demás. El `offset` avanza
                # igual: sin eso, el mismo update volvería en cada vuelta y el
                # bucle se quedaría martillando a Telegram con él.
                print(
                    f"telegram: update {update.get('update_id')}: "
                    f"{type(error).__name__}: {error}",
                    file=sys.stderr,
                )


class Bot:
    """El bot en su propio hilo: arranca con la app y se para con ella.

    El dashboard no puede depender de él (ADR 003, regla 1): si Telegram no está
    o falla, la web sigue. Por eso el hilo es `daemon` y los errores se cuentan
    en la salida de error en vez de propagarse.
    """

    def __init__(
        self,
        token_: str,
        registro: Registro,
        whitelist: Iterable[int] = (),
        ruta_db=None,
    ) -> None:
        self._token = (token_ or "").strip()
        self._registro = registro
        self._whitelist = tuple(whitelist)
        # La ruta y no la conexión: sqlite3 no deja usar una conexión desde otro
        # hilo, y el bucle vive en el suyo. El hilo abre la suya y la cierra al
        # salir; WAL y `busy_timeout` hacen el resto.
        self._ruta_db = ruta_db
        self._parar = threading.Event()
        self._hilo: threading.Thread | None = None
        self._webhook = ""

    def arrancar(self) -> None:
        """Publica el menú y empieza a escuchar. Sin token no hace nada.

        Antes de abrir el hilo se le pregunta a Telegram quién es el dueño del
        canal (S1 de `buzon-nube.md`). Con un webhook registrado, el PC no
        pregunta: los mensajes los recibe la nube y el PC los lee del buzón.

        El menú se publica en los dos modos. Mientras el buzón sólo escribía
        filas no había quien atendiera los comandos que el menú anuncia, y por
        eso no se publicaba; con el despacho de S9 los atiende la pasada del
        buzón, así que ocultarlos era dejar al usuario escribiendo a ciegas.

        Si no se puede preguntar —un arranque sin red— se sigue con el canal de
        siempre: apagar el único camino que hay por no poder confirmar el otro
        sería peor que preguntar de más.
        """
        if not self._token:
            return
        try:
            self._webhook = webhook_de(self._token)
        except Exception as error:  # noqa: BLE001 - la web no puede morir por esto
            self._webhook = ""
            print(
                "telegram: no se pudo leer el webhook "
                f"({type(error).__name__}: {error})",
                file=sys.stderr,
            )
        # En los dos modos: el menú es de Telegram, no del hilo (S9).
        publicar_comandos(self._token, self._registro)
        if self._webhook:
            return
        self._hilo = threading.Thread(
            target=self._escuchar, name="telegram", daemon=True
        )
        self._hilo.start()

    @property
    def en_la_nube(self) -> bool:
        """Si Telegram entrega en el Worker y el PC no pregunta (S1).

        La pantalla lo lee para decir la verdad en el modo en que no hay hilo:
        `escuchando` es falso, pero no es un fallo —los mensajes llegan igual, a
        la nube— y contarlo como «no arrancó» sería mentir al revés.
        """
        return bool(self._webhook)

    @property
    def escuchando(self) -> bool:
        """Si el hilo del bucle existe y sigue vivo.

        La pantalla lo lee para no fingir que hay alguien escuchando (S4): que
        el usuario haya pedido el bot no significa que el hilo esté vivo, y una
        tarjeta que dice «escuchando» sin nadie detrás es peor que el silencio.
        Un hilo que ya terminó —porque el bucle murió— tampoco escucha.
        """
        return self._hilo is not None and self._hilo.is_alive()

    def _escuchar(self) -> None:
        from core import db

        conn = None
        try:
            if self._ruta_db is not None:
                conn = db.conectar(self._ruta_db)
            bucle(
                self._token,
                self._registro,
                whitelist=self._whitelist,
                parar=self._parar,
                conn=conn,
            )
        except Exception as error:  # noqa: BLE001 - el hilo no tumba la app
            print(f"telegram: el bucle se detuvo ({type(error).__name__}: {error})",
                  file=sys.stderr)
        finally:
            if conn is not None:
                conn.close()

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


def _crudo_lista(entorno) -> str:
    """El texto de la lista blanca, tal cual venga del entorno."""
    return (
        _entorno(entorno).get(VARIABLE_LISTA)
        or _entorno(entorno).get("TELEGRAM_WHITELIST")
        or ""
    )


def _trozos_lista(crudo: str) -> list[str]:
    """Las entradas no vacías de la lista, ya sin espacios."""
    return [t.strip() for t in crudo.replace(";", ",").split(",") if t.strip()]


def autorizado(user_id: int, whitelist: Iterable[int]) -> bool:
    """Si este remitente puede usar el bot. Falla cerrado.

    Sin lista blanca no hay nadie autorizado: el bot escribe en la base y en el
    vault, así que una lista vacía es una configuración que falta, no un permiso
    abierto. Es el cambio de criterio respecto del script viejo, que avisaba por
    la salida de error y seguía contestando a cualquiera.
    """
    permitidos = set(whitelist)
    return bool(permitidos) and user_id in permitidos


def permitidos(entorno=None) -> tuple[int, ...]:
    """Los `user_id` que pueden hablarle al bot, del .env.

    Sin lista devuelve vacío, y vacío no autoriza a nadie (`autorizado`). Lo que
    no parsea se descarta acá y lo reporta `problema_lista_blanca` al arrancar,
    que es donde se puede avisar en vez de fallar en silencio.
    """
    salida: list[int] = []
    for trozo in _trozos_lista(_crudo_lista(entorno)):
        try:
            salida.append(int(trozo))
        except ValueError:
            continue
    return tuple(salida)


def problema_lista_blanca(entorno=None) -> str | None:
    """Qué impide arrancar el bot por la lista blanca, o None si está bien.

    Se comprueba al arrancar para que el fallo se vea en la salida de error y no
    como un bot mudo que no obedece a su dueño. Sin token no hay bot que
    arrancar y no hay nada que avisar.
    """
    if not token(entorno):
        return None
    crudo = _crudo_lista(entorno)
    if not crudo.strip():
        return (
            f"falta {VARIABLE_LISTA} en el .env: sin lista blanca el bot no "
            f"atiende a nadie. Pon tu user_id de Telegram."
        )
    malas = [t for t in _trozos_lista(crudo) if not _es_entero(t)]
    if malas:
        return (
            f"{VARIABLE_LISTA} tiene entradas que no son un user_id: "
            f"{', '.join(malas)}. Un comentario al final de la línea también "
            f"cuenta: dejalo en su propia línea."
        )
    return None


def _es_entero(trozo: str) -> bool:
    try:
        int(trozo)
    except ValueError:
        return False
    return True
