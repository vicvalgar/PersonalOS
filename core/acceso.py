"""Puerta de acceso: autenticación por token para quien llega por la red.

La app no tenía autenticación: quien alcanzaba el puerto era la app. Con el
servidor escuchando sólo en loopback eso era defendible — el atacante ya está
dentro de la máquina. El plan de acceso remoto (`docs/propuestas/
acceso-remoto-portatil-movil.md`) abre el puerto a la LAN o al tailnet, y ahí
la frase cambia de sentido: otro dispositivo de la red es otra persona.

La regla que esta puerta aplica:

  - Una petición **desde la propia máquina** (loopback) entra sin token. Es el
    comportamiento de siempre: el dueño sentado en el PC no pega contraseña
    para abrir su portada, y los tests no necesitan cookie.
  - Una petición **venida de fuera** necesita una cookie de sesión válida, que
    sólo se consigue entregando `VICTORIA_TOKEN` en `/entrada`.
  - Si el token está vacío y la petición viene de fuera, se rechaza cerrado:
    sin token configurado, la red no entra. Nada fail-open.

La cookie deriva del token con HMAC-SHA256 y no guarda estado en el servidor:
no hay sesiones que expirar ni base que tocar. Quien tiene el token puede
calcular el valor de la cookie; quien no, no. Vale mientras valga el token:
cambiar `VICTORIA_TOKEN` en el `.env` corta todas las sesiones a la vez.

Esto no reemplaza a `core/guardia.py` ni lo guarda: la guardia cierra el POST
de *otra pestaña* del mismo navegador; esta puerta cierra a *otro cliente*.
Se suman, no se excluyen.
"""

from __future__ import annotations

import hashlib
import hmac as hmac_mod
import os

from starlette.datastructures import Headers
from starlette.responses import HTMLResponse

VARIABLE_TOKEN = "VICTORIA_TOKEN"
NOMBRE_COOKIE = "victoria_sesion"
DIAS_COOKIE = 30

# Hosts desde los que la máquina es el dueño. `testclient` es el cliente que
# inventa Starlette para las pruebas: no es una red, es un pacto de tests.
LOCAL = frozenset({"127.0.0.1", "::1", "localhost", "testclient", "testrun"})


def token_de_acceso(entorno=None) -> str:
    """El valor de `VICTORIA_TOKEN`, vacío si no está."""
    entorno = os.environ if entorno is None else entorno
    return (entorno.get(VARIABLE_TOKEN) or "").strip()


def valor_de_sesion(token: str) -> str:
    """El valor de cookie que corresponde a un token.

    HMAC con el propio token como clave: derivar el token desde la cookie exige
    fuerza bruta contra SHA-256, y comparar es `compare_digest`.
    """
    return hmac_mod.new(token.encode(), b"acceso-victoria", hashlib.sha256).hexdigest()


def sesion_valida(valor_cookie: str, token: str) -> bool:
    if not token or not valor_cookie:
        return False
    return hmac_mod.compare_digest(valor_cookie, valor_de_sesion(token))


def es_local(cliente) -> bool:
    """La petición viene de la propia máquina (o de un socket sin dirección)."""
    if cliente is None:
        return True
    host = (cliente[0] or "").lower()
    return host in LOCAL or host.startswith("127.") or host == "::ffff:127.0.0.1"


PAGINA_ENTRADA = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>VictorIA · entrada</title>
<style>
  body {{ font-family: -apple-system, system-ui, sans-serif; background: #f5f5f7;
         display: grid; place-items: center; min-height: 100vh; margin: 0; }}
  form {{ background: #fff; padding: 2rem 2.5rem; border-radius: 14px;
         box-shadow: 0 1px 4px rgba(0,0,0,.12); max-width: 320px; }}
  h1 {{ font-size: 1.1rem; margin: 0 0 1rem; }}
  input {{ width: 100%; padding: .55rem .7rem; border: 1px solid #d2d2d7;
          border-radius: 8px; font-size: 1rem; box-sizing: border-box; }}
  button {{ margin-top: .8rem; width: 100%; padding: .55rem; border: 0;
           border-radius: 8px; background: #0071e3; color: #fff; font-size: 1rem; }}
  p.aviso {{ color: #b00020; font-size: .85rem; margin: .6rem 0 0; }}
</style>
</head>
<body>
<form method="post" action="/entrada">
  <h1>VictorIA</h1>
  <input type="password" name="token" placeholder="Token de acceso" autofocus>
  <button type="submit">Entrar</button>
  <p class="aviso">{aviso}</p>
</form>
</body>
</html>"""


def pagina_entrada(aviso: str = "") -> str:
    return PAGINA_ENTRADA.format(aviso=aviso)


class PuertaDeAcceso:
    """Middleware ASGI: exige sesión a quien no viene de la propia máquina.

    ASGI crudo por la misma razón que `GuardiaDeOrigen`: decidir antes de que
    la ruta lea el cuerpo, sin la cola de `BaseHTTPMiddleware`.
    """

    def __init__(self, app, token: str | None = None, cookie: str = NOMBRE_COOKIE) -> None:
        self.app = app
        # `None` significa «lee el entorno»; `""` significa «no hay token», y
        # la red se queda fuera: fail cerrado. No confundirlos.
        self._token = token_de_acceso() if token is None else token
        self._cookie = cookie

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            ruta = scope.get("path", "")
            cliente = scope.get("client")
            # El propio formulario de entrada tiene que ser alcanzable sin sesión.
            # El /static se deja abierto: son las hojas de estilo que la propia
            # página de entrada pide.
            if ruta == "/entrada" or ruta.startswith("/static"):
                await self.app(scope, receive, send)
                return

            if es_local(cliente):
                await self.app(scope, receive, send)
                return

            # Sin token configurado, la red no entra: fail cerrado. El dueño
            # remoto corrige esto poniendo VICTORIA_TOKEN en el .env.
            if not self._token:
                await HTMLResponse(
                    "acceso cerrado: la app no tiene VICTORIA_TOKEN configurado. "
                    "Pon uno en el archivo de configuración para entrar desde otro dispositivo.",
                    status_code=403,
                )(scope, receive, send)
                return

            cabeceras = Headers(scope=scope)
            if self._bearer_valido(cabeceras.get("authorization", ""), self._token):
                await self.app(scope, receive, send)
                return

            cookie = cabeceras.get("cookie", "")
            valor = self._valor_de_cookie(cookie)
            if not sesion_valida(valor, self._token):
                await HTMLResponse(
                    pagina_entrada("token de acceso"), status_code=403
                )(scope, receive, send)
                return

        await self.app(scope, receive, send)

    @staticmethod
    def _bearer_valido(cabecera: str, token: str) -> bool:
        if not token or not cabecera:
            return False
        partes = cabecera.strip().split(None, 1)
        if len(partes) != 2 or partes[0].lower() != "bearer":
            return False
        return hmac_mod.compare_digest(partes[1].strip(), token)

    @staticmethod
    def _valor_de_cookie(texto: str) -> str:
        for pieza in texto.split(";"):
            nombre, _, valor = pieza.strip().partition("=")
            if nombre == NOMBRE_COOKIE:
                return valor
        return ""
