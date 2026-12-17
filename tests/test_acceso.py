"""La puerta de acceso: loopback entra, la red necesita la cookie (plan remoto)."""

from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from core import acceso


# --- Artilugios para llamar al middleware con cliente fingido ----------------


def construir(token: str = "secreto-largo"):
    """Puerta sobre una app muda: si la petición pasa, `llego` lo cuenta."""
    llego: dict[str, bool] = {}
    async def mudo(scope, receive, send) -> None:
        llego["ok"] = True
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})
    return acceso.PuertaDeAcceso(mudo, token=token), llego


def llamar(puerta, path: str = "/", cliente=None, cookie: str = ""):
    memoria: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(mensaje):
        memoria.append(mensaje)

    cabeceras: list[tuple[bytes, bytes]] = []
    if cookie:
        cabeceras.append((b"cookie", cookie.encode()))

    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": cabeceras,
        "query_string": b"",
        "client": cliente,
    }
    asyncio.run(puerta(scope, receive, send))
    estado = next(m["status"] for m in memoria if m["type"] == "http.response.start")
    return estado, memoria


# --- Local vs red ------------------------------------------------------------


def test_loopback_entra_sin_sesion():
    puerta, llego = construir()
    estado, _ = llamar(puerta, cliente=("127.0.0.1", 53211))
    assert estado == 200 and llego.get("ok")


def test_ipv6_loopback_entra_sin_sesion():
    puerta, llego = construir()
    estado, _ = llamar(puerta, cliente=("::1", 53211))
    assert estado == 200 and llego.get("ok")


def test_sin_direccion_entra_socket_unix():
    puerta, llego = construir()
    estado, _ = llamar(puerta, cliente=None)
    assert estado == 200 and llego.get("ok")


def test_red_sin_token_configurado_se_rechaza_cerrada():
    puerta, llego = construir(token="")
    estado, mensajes = llamar(puerta, cliente=("192.168.1.50", 41320))
    assert estado == 403
    cuerpo = mensajes[-1]["body"].decode()
    assert "VICTORIA_TOKEN" in cuerpo
    assert not llego, "la app muda no debe ver peticiones de fuera sin token"


def test_red_sin_sesion_recibe_el_formulario():
    puerta, llego = construir()
    estado, mensajes = llamar(puerta, cliente=("192.168.1.50", 41320))
    assert estado == 403
    cuerpo = mensajes[-1]["body"].decode()
    assert 'name="token"' in cuerpo
    assert not llego


def test_red_con_sesion_valida_entra():
    puerta, llego = construir()
    cookie = f"{acceso.NOMBRE_COOKIE}={acceso.valor_de_sesion('secreto-largo')}"
    estado, _ = llamar(
        puerta, cliente=("192.168.1.50", 41320), cookie=cookie
    )
    assert estado == 200 and llego.get("ok")


def test_red_con_sesion_falsa_no_entra():
    puerta, llego = construir()
    cookie = f"{acceso.NOMBRE_COOKIE}={'a' * 64}"
    estado, _ = llamar(puerta, cliente=("192.168.1.50", 41320), cookie=cookie)
    assert estado == 403 and not llego


def test_la_puerta_administra_otra_cookie_sin_ruido():
    puerta, llego = construir()
    estado, _ = llamar(
        puerta,
        cliente=("192.168.1.50", 41320),
        cookie="otra=cosa; y_lista=vacia",
    )
    assert estado == 403 and not llego


# --- Coladeros que deben quedarse abiertos y cerrados ------------------------


def test_entrada_se_alcanza_sin_sesion():
    puerta, llego = construir()
    estado, _ = llamar(puerta, path="/entrada", cliente=("192.168.1.50", 41320))
    assert estado == 200 and llego.get("ok")


def test_hoja_estatica_se_alcanza_sin_sesion():
    puerta, llego = construir()
    estado, _ = llamar(puerta, path="/static/tokens.css", cliente=("192.168.1.50", 41320))
    assert estado == 200 and llego.get("ok")


# --- Derivación de la cookie -------------------------------------------------


def test_el_valor_de_sesion_deriva_determinista_del_token():
    assert acceso.valor_de_sesion("abc") == acceso.valor_de_sesion("abc")
    assert acceso.valor_de_sesion("abc") != acceso.valor_de_sesion("abd")
    # No es el token en claro: leer la cookie no enseña el secreto.
    assert "abc" not in acceso.valor_de_sesion("abc")


def test_sesion_valida_con_token_vacio_es_falso():
    assert not acceso.sesion_valida(acceso.valor_de_sesion("x"), "")


def test_token_de_acceso_quita_espacios():
    assert acceso.token_de_acceso({acceso.VARIABLE_TOKEN: "  s3cr3to  "}) == "s3cr3to"


# --- Las rutas de /entrada sobre la app real ---------------------------------


def test_post_entrada_con_token_bueno_deja_la_cookie_y_sale_a_la_portada(monkeypatch):
    from app import app

    monkeypatch.setenv(acceso.VARIABLE_TOKEN, "secreto-de-test")
    cliente = TestClient(app)
    respuesta = cliente.post(
        "/entrada", data={"token": "secreto-de-test"}, follow_redirects=False
    )
    assert respuesta.status_code == 303
    assert respuesta.headers["location"] == "/"
    galleta = respuesta.headers["set-cookie"]
    assert acceso.NOMBRE_COOKIE in galleta
    assert "httponly" in galleta.lower()
    assert "samesite=strict" in galleta.lower()
    assert acceso.valor_de_sesion("secreto-de-test") in galleta


def test_post_entrada_con_token_malo_vuelve_con_403(monkeypatch):
    from app import app

    monkeypatch.setenv(acceso.VARIABLE_TOKEN, "secreto-de-test")
    cliente = TestClient(app)
    respuesta = cliente.post("/entrada", data={"token": "otra-cosa"})
    assert respuesta.status_code == 403
    assert 'name="token"' in respuesta.text


def test_post_entrada_sin_token_configurado_revela_el_quie(monkeypatch):
    from app import app

    monkeypatch.setenv(acceso.VARIABLE_TOKEN, "")
    cliente = TestClient(app)
    respuesta = cliente.post("/entrada", data={"token": "lo que sea"})
    assert respuesta.status_code == 403
    assert "VICTORIA_TOKEN" in respuesta.text


def test_get_entrada_muestra_el_formulario():
    from app import app

    cliente = TestClient(app)
    respuesta = cliente.get("/entrada")
    assert respuesta.status_code == 200
    assert 'name="token"' in respuesta.text
