"""El puente a Google Calendar: un POST a un Apps Script, con token compartido.

S7 y T6 de `odd/tasks/recordatorios.md`. El usuario eligió —L10— un **Apps Script
publicado como aplicación web** con un token compartido, y una sola dirección:
**del PC hacia Google**. El calendario que se mira en el móvil sigue siendo el
bueno; acá sólo se apunta lo que el usuario ya creó por Telegram.

Por qué no OAuth en el PC: exige un proyecto en Cloud, una pantalla de
consentimiento y un `refresh_token` que caduca o hay que rotar, y Google ya no
admite contraseña de aplicación para CalDAV. El Apps Script es una URL y una
cadena; lo que se paga es que la credencial vive en dos sitios —el `.env` de la
máquina y las propiedades del script— y ninguno de los dos está en el
repositorio.

Este módulo no lee nada de Google y no borra nada: crear el evento es lo único
que se pide (L10 deja escrito que sincronizar en los dos sentidos no está
decidido). Por eso tampoco hay reintentos: un evento que no se apuntó hoy no se
puede distinguir después de uno que el usuario borró en el calendario.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from core import recordatorios

VARIABLE_URL = "VICTORIA_GOOGLE_CALENDAR_URL"
VARIABLE_TOKEN = "VICTORIA_GOOGLE_CALENDAR_TOKEN"

# Cuatro segundos, no diez. El POST a Google corre **dentro** del comando, que
# `core/telegram.atender_update` ejecuta bajo su cerrojo: mientras Google no
# contesta, el bot no atiende otro mensaje. Con diez, una pasada con tres
# mensajes y Google caído se quedaba medio minuto sin contestar. Calendar
# responde en menos de un segundo, así que cuatro cubren una red mala sin
# convertir un fallo en una espera.
TIEMPO_MAXIMO = 4

# El final del día que `recordatorios.momento` pone cuando la fecha se escribe
# sin hora («entrego el 12» son las 23:59). Es la única señal de «todo el día»
# que hay en la fila, y una entrega sin hora es justamente eso.
HORA_FIN_DEL_DIA = "23:59"

# Avisos popup por defecto (en minutos antes del evento) para eventos con hora:
# a la hora exacta (0) y 15 minutos antes, para que el móvil notifique siempre.
MINUTOS_AVISO_DEFECTO = (0, 15)

# Lo que se contesta cuando no hubo respuesta y no hay nada corto que decir. No
# lleva el error ni la URL: el chat no es un sitio para la traza de una conexión.
SIN_RESPUESTA = "sin respuesta"


def _entorno(entorno) -> dict:
    return os.environ if entorno is None else entorno


def _url(entorno=None) -> str:
    return (_entorno(entorno).get(VARIABLE_URL) or "").strip()


def _token(entorno=None) -> str:
    """El token compartido. Nunca se imprime ni se devuelve en un motivo."""
    return (_entorno(entorno).get(VARIABLE_TOKEN) or "").strip()


def configurado(entorno=None) -> bool:
    """Si hay a dónde mandar el evento: URL `https` y token, las dos cosas.

    Falla cerrado y en silencio: sin esto, cada `/recordar` intentaría una
    conexión y el chat diría «Google: …» a quien nunca configuró Google. Por HTTP
    no se manda nada porque el token viaja en el cuerpo.
    """
    return bool(_token(entorno)) and _url(entorno).startswith("https://")


def cuerpo(fila: dict, entorno=None) -> dict:
    """El JSON que entiende `nube/calendario/Code.gs`.

    `inicio` va en ISO local **sin zona** (`2026-12-12T18:00:00`) porque eso es
    lo que hay guardado: la hora de Madrid del usuario, sin conversión. El script
    la interpreta en su propia zona horaria; mandar UTC obligaría a las dos
    puntas a convertir y a ponerse de acuerdo, y el desacuerdo se vería como una
    entrega una o dos horas desplazada.
    """
    vence = recordatorios.momento(fila["vence_en"])
    todo_el_dia = vence.strftime("%H:%M") == HORA_FIN_DEL_DIA
    carga = {
        "token": _token(entorno),
        "titulo": str(fila["titulo"]),
        "categoria": str(fila.get("categoria") or ""),
        "inicio": vence.strftime("%Y-%m-%dT%H:%M:%S"),
        "todo_el_dia": todo_el_dia,
    }
    if not todo_el_dia:
        carga["minutos_aviso"] = list(MINUTOS_AVISO_DEFECTO)
    return carga


def enviar(fila: dict, entorno=None) -> str | None:
    """Apunta el recordatorio en Google. Devuelve `"ok"`, un motivo, o `None`.

    `None` es «no hay Google configurado» y no es un fallo: el chat no dice nada
    y la confirmación queda como siempre. Cualquier otra cosa es un motivo corto
    para añadir al final de esa confirmación.

    **No levanta nunca.** El recordatorio ya está guardado cuando se llama: un
    calendario que no contesta no puede deshacer lo que el usuario pidió, y un
    error de red que suba por acá tumbaría el comando que ya hizo su trabajo. Por
    eso el cuerpo se arma dentro del `try`: una fila con la fecha rota es un
    motivo, no una excepción.
    """
    if not configurado(entorno):
        return None
    try:
        peticion = urllib.request.Request(
            _url(entorno),
            data=json.dumps(cuerpo(fila, entorno)).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(peticion, timeout=TIEMPO_MAXIMO) as respuesta:
            crudo = respuesta.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return f"HTTP {error.code}"
    except (urllib.error.URLError, OSError):
        # Timeout, DNS, sin ruta al host: para el usuario es lo mismo, y el
        # detalle técnico no cabe en una línea del chat.
        return SIN_RESPUESTA
    except Exception:  # noqa: BLE001 - ningún fallo puede subir desde acá
        return "no se pudo enviar"
    return _resultado(crudo)


def _resultado(crudo: str) -> str:
    """Lee lo que contestó el script: `"ok"` o el motivo que él mismo dio.

    Apps Script no puede cambiar el código HTTP —siempre contesta 200—, así que
    el 403 del token viaja en el cuerpo con `ok: false` y su `motivo`.
    """
    try:
        carga = json.loads(crudo)
    except ValueError:
        return "respuesta que no se entiende"
    if not isinstance(carga, dict) or not carga.get("ok"):
        motivo = carga.get("motivo") if isinstance(carga, dict) else None
        return str(motivo or "el script dijo que no")
    return "ok"
