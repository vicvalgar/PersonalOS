"""Guardia de origen: cierra los POST contra CSRF y DNS rebinding.

La app escucha en loopback y no tiene autenticación propia: la sesión que la
red necesita vive en `core/acceso.py` (plan de acceso remoto). Esta guardia es
otra cosa, y siguió siendo necesaria: dos caminos que no pasan por el teclado
del dueño ni por la puerta:

  - **CSRF.** Cualquier página abierta en el mismo navegador puede mandarle un
    POST a `127.0.0.1:8000`. No puede leer la respuesta (el navegador no la
    entrega sin CORS), pero el efecto ya ocurrió: `/modulo/captura/anadir`
    escribe en el vault, y el vault lo replica Syncthing a los otros equipos.
  - **DNS rebinding.** Un dominio del atacante resuelve a 127.0.0.1, así que el
    navegador lo considera el mismo sitio y manda el POST con todas las de la
    ley.

Los dos se cierran mirando cabeceras que pone el navegador y que una página no
puede falsificar:

  - `Host` fuera de la lista permitida es DNS rebinding.
  - `Origin` o `Sec-Fetch-Site` que dicen «otro sitio» es CSRF.

Un cliente que no es un navegador —curl, un script, los tests— no manda esas
cabeceras y se deja pasar: el ataque que esto cierra necesita un navegador
víctima, y quien puede elegir sus propias cabeceras ya puede hacer cualquier
cosa contra loopback sin pasar por acá.

Esto no reemplaza una lista blanca de rutas ni autenticación: es la barrera que
impide que *otra pestaña* use la sesión del dueño.
"""

from __future__ import annotations

import os

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse

# Un GET no escribe. Si algún día una lectura escribe, tiene que dejar de ser
# GET: el guardia no la va a cubrir.
METODOS_QUE_ESCRIBEN = frozenset({"POST", "PUT", "PATCH", "DELETE"})

HOSTS_POR_DEFECTO = ("127.0.0.1", "localhost", "[::1]", "::1")

VARIABLE_HOSTS = "VICTORIA_HOSTS"

SITIOS_DE_OTRO = frozenset({"cross-site", "same-site"})


def hosts_permitidos(entorno=None) -> tuple[str, ...]:
    """Loopback más lo que agregue `VICTORIA_HOSTS`, separado por comas.

    Existe para el día que la app se sirva en la LAN: el portátil entra por la
    IP del PC y ese `Host` hay que declararlo. Ampliar nunca saca el loopback.
    """
    entorno = os.environ if entorno is None else entorno
    extra = (entorno.get(VARIABLE_HOSTS) or "").replace(";", ",").split(",")
    vistos = list(HOSTS_POR_DEFECTO)
    for host in extra:
        host = host.strip().lower()
        if host and host not in vistos:
            vistos.append(host)
    return tuple(vistos)


def host_de(cabeceras) -> str:
    """El `Host` sin puerto y en minúsculas. `[::1]:8000` da `[::1]`."""
    crudo = (cabeceras.get("host") or "").strip().lower()
    if not crudo:
        return ""
    if crudo.startswith("["):
        cierre = crudo.find("]")
        return crudo[: cierre + 1] if cierre != -1 else crudo
    return crudo.split(":")[0]


def _origen_permitido(origen: str, hosts: tuple[str, ...]) -> bool:
    """`http://127.0.0.1:8000` es del mismo sitio si su host está permitido.

    El puerto no cuenta: el mismo host en otro puerto sigue siendo el dueño de
    la máquina, y rechazarlo rompería a quien sirve la app en el 8080.
    """
    resto = origen.split("://", 1)[-1]
    return host_de({"host": resto}) in hosts


def motivo_de_rechazo(metodo: str, cabeceras, hosts: tuple[str, ...]) -> str | None:
    """Por qué hay que rechazar esta petición, o None si se deja pasar."""
    if metodo.upper() not in METODOS_QUE_ESCRIBEN:
        return None

    host = host_de(cabeceras)
    if host not in hosts:
        return f"host no permitido: {host or '(sin Host)'}"

    sitio = (cabeceras.get("sec-fetch-site") or "").strip().lower()
    if sitio in SITIOS_DE_OTRO:
        return f"petición de otro sitio ({sitio})"

    origen = (cabeceras.get("origin") or "").strip().lower()
    if origen and (origen == "null" or not _origen_permitido(origen, hosts)):
        return f"origen no permitido: {origen}"

    return None


class GuardiaDeOrigen:
    """Middleware ASGI: contesta 403 a lo que `motivo_de_rechazo` marque.

    Es ASGI crudo y no `BaseHTTPMiddleware` a propósito: el rechazo tiene que
    ocurrir antes de que la ruta lea el cuerpo, y `BaseHTTPMiddleware` envuelve
    el `receive` en una cola que hace justo lo contrario.
    """

    def __init__(self, app, hosts=None) -> None:
        self.app = app
        self._hosts = tuple(hosts) if hosts is not None else hosts_permitidos()

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            motivo = motivo_de_rechazo(
                scope.get("method", ""), Headers(scope=scope), self._hosts
            )
            if motivo:
                await PlainTextResponse(
                    f"rechazado: {motivo}", status_code=403
                )(scope, receive, send)
                return
        await self.app(scope, receive, send)
