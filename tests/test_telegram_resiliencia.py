"""La red del bot: el límite de Telegram, los mensajes largos y el cerrojo (S4).

Tres cosas que la verificación del 18-11 dejó abiertas y que no son de ningún
módulo, sino del transporte:

  - Un `429` no se reintenta a ciegas: se espera lo que Telegram dice en
    `retry_after` y se repite **la misma** llamada, así que el `offset` no se
    pierde ni se adelanta. En el botón, un límite es un motivo que se pinta.
  - Un mensaje de más de 4096 caracteres se trocea por párrafo, si no por línea,
    si no por palabra —nunca dentro de una palabra— y llega entero; uno corto
    sigue siendo una sola llamada.
  - El `CERROJO` protege el estado, no el envío: el 👀, la respuesta y el 👍 se
    hacen fuera, así que dos llamadas de red de 70 s no bloquean al otro hilo.

Ningún test sale a la red: `urlopen` se cambia por un doble, `time.sleep` por una
lista de esperas y `core.telegram.llamar` por un transporte de mentira.
"""

from __future__ import annotations

import io
import json
import sqlite3
import threading
import urllib.error

import pytest

from core import db
from core import telegram as bot


@pytest.fixture()
def conn(tmp_path):
    """Una base operativa de verdad, con el esquema que aplica la app."""
    conexion = db.conectar(tmp_path / "victoria.db")
    db.inicializar(conexion, [])
    yield conexion
    conexion.close()


def _update(uid: int, texto: str, user_id: int = 7) -> dict:
    return {
        "update_id": uid,
        "message": {
            "message_id": uid * 10,
            "chat": {"id": 5},
            "from": {"id": user_id},
            "text": texto,
        },
    }


def _registro(respuesta: str = "hola") -> bot.Registro:
    registro = bot.Registro()
    registro.anadir(
        bot.Comando("eco", "repite", lambda texto, update_id=None: respuesta)
    )
    return registro


# --- El límite de Telegram (429) ----------------------------------------------

class Respuesta:
    """Lo que `urlopen` devuelve: el `with` y el `read()` del cuerpo."""

    def __init__(self, carga: dict) -> None:
        self._carga = carga

    def read(self) -> bytes:
        return json.dumps(self._carga).encode()

    def __enter__(self) -> "Respuesta":
        return self

    def __exit__(self, *_excepcion) -> bool:
        return False


def _limite(retry_after: float | None = None) -> urllib.error.HTTPError:
    """Un `429` de verdad, con el cuerpo que manda Telegram."""
    carga: dict = {"ok": False, "error_code": 429, "description": "Too Many Requests"}
    if retry_after is not None:
        carga["parameters"] = {"retry_after": retry_after}
    return urllib.error.HTTPError(
        bot.API.format(token="de-mentira", metodo="getUpdates"),
        429,
        "Too Many Requests",
        {},
        io.BytesIO(json.dumps(carga).encode()),
    )


def _urlopen(monkeypatch, respuestas, pedidas=None) -> None:
    """Un `urlopen` que devuelve o levanta lo que se le dio, en orden."""
    pendientes = list(respuestas)

    def falso(url, timeout=None):
        if pedidas is not None:
            pedidas.append((url, timeout))
        siguiente = pendientes.pop(0)
        if isinstance(siguiente, Exception):
            raise siguiente
        return siguiente

    monkeypatch.setattr("urllib.request.urlopen", falso)


def test_un_429_espera_lo_que_dice_retry_after(monkeypatch):
    """El `retry_after` no es decorativo: se espera eso, no 5 s a ciegas."""
    dormido: list[float] = []
    monkeypatch.setattr(bot.time, "sleep", dormido.append)
    _urlopen(
        monkeypatch,
        [_limite(retry_after=7), Respuesta({"ok": True, "result": []})],
    )

    assert bot.llamar("token-de-mentira", "getUpdates", offset=0, timeout=0) == []

    assert dormido == [7]


def test_el_reintento_pide_lo_mismo_y_no_adelanta_el_offset(monkeypatch):
    """El update no se pierde ni se salta: el reintento es la misma llamada."""
    monkeypatch.setattr(bot.time, "sleep", lambda _segundos: None)
    pedidas: list[tuple] = []
    _urlopen(
        monkeypatch,
        [_limite(retry_after=2), Respuesta({"ok": True, "result": []})],
        pedidas,
    )

    bot.llamar("token-de-mentira", "getUpdates", offset=42, timeout=0)

    assert len(pedidas) == 2
    assert pedidas[0] == pedidas[1]
    assert "offset=42" in pedidas[0][0]


def test_un_429_sin_retry_after_espera_lo_de_siempre(monkeypatch):
    """Un cuerpo sin `parameters` sigue siendo un límite, no un fallo opaco."""
    dormido: list[float] = []
    monkeypatch.setattr(bot.time, "sleep", dormido.append)
    _urlopen(monkeypatch, [_limite(), Respuesta({"ok": True, "result": []})])

    bot.llamar("token-de-mentira", "getUpdates")

    assert dormido == [bot.ESPERA_LIMITE]


def test_un_429_que_no_cede_se_rinde_diciendo_cuanto_esperar(monkeypatch):
    """Un límite que no se va no puede dejar el bucle reintentando para siempre."""
    dormido: list[float] = []
    monkeypatch.setattr(bot.time, "sleep", dormido.append)
    # Un `429` nuevo por intento: el cuerpo de un `HTTPError` se lee una vez.
    _urlopen(
        monkeypatch, [_limite(retry_after=9) for _ in range(bot.INTENTOS_LIMITE)]
    )

    with pytest.raises(bot.LimiteDeTelegram) as error:
        bot.llamar("token-de-mentira", "getUpdates")

    assert error.value.retry_after == 9
    assert error.value.metodo == "getUpdates"
    assert "9" in str(error.value)
    assert len(dormido) == bot.INTENTOS_LIMITE - 1


def test_la_pasada_pinta_el_limite_en_vez_de_reventar(conn, monkeypatch):
    """El botón promete un motivo, no un 500: un límite es un motivo."""

    def limite(*_args, **_kwargs):
        raise bot.LimiteDeTelegram("getUpdates", 30)

    monkeypatch.setattr(bot, "llamar", limite)

    resumen = bot.pasada("token-de-mentira", bot.Registro(), whitelist=(7,), conn=conn)

    assert resumen["ok"] is False
    assert "30" in resumen["motivo"]
    assert "LimiteDeTelegram" not in resumen["motivo"]


# --- Los mensajes largos -------------------------------------------------------

def _apunta(monkeypatch) -> list[dict]:
    """Un transporte que apunta los envíos y no sale a la red."""
    enviados: list[dict] = []

    def falso(_token, metodo, **parametros):
        enviados.append({"metodo": metodo, **parametros})
        return True

    monkeypatch.setattr(bot, "llamar", falso)
    return enviados


def test_una_respuesta_corta_es_una_sola_llamada(monkeypatch):
    """El caso normal no cambia: una respuesta que entra es un solo mensaje."""
    enviados = _apunta(monkeypatch)

    bot.responder("token-de-mentira", 5, "hola")

    assert [p["text"] for p in enviados] == ["hola"]
    assert [p["metodo"] for p in enviados] == ["sendMessage"]


def test_justo_en_el_limite_es_una_sola_llamada(monkeypatch):
    """4096 entra; el borde del límite no es un troceo."""
    enviados = _apunta(monkeypatch)
    texto = "a" * bot.LIMITE_MENSAJE

    bot.responder("token-de-mentira", 5, texto)

    assert [p["text"] for p in enviados] == [texto]


def test_una_respuesta_larga_llega_entera_y_troceada(monkeypatch):
    """Telegram rechaza más de 4096: el usuario tiene que recibir todo igual."""
    enviados = _apunta(monkeypatch)
    parrafos = [" ".join([f"p{numero:02d}"] * 60) for numero in range(20)]
    texto = "\n\n".join(parrafos)
    assert len(texto) > bot.LIMITE_MENSAJE

    bot.responder("token-de-mentira", 5, texto)

    trozos = [p["text"] for p in enviados]
    assert len(trozos) == 2
    assert "".join(trozos) == texto
    assert all(len(trozo) <= bot.LIMITE_MENSAJE for trozo in trozos)
    assert all(p["chat_id"] == 5 for p in enviados if p["metodo"] == "sendMessage")


def test_una_respuesta_larga_sin_parrafos_se_corta_por_palabra(monkeypatch):
    """Sin párrafos ni líneas se corta por palabra, nunca dentro de una palabra."""
    enviados = _apunta(monkeypatch)
    texto = " ".join(["palabra"] * 700)
    assert len(texto) > bot.LIMITE_MENSAJE

    bot.responder("token-de-mentira", 5, texto)

    trozos = [p["text"] for p in enviados]
    assert len(trozos) == 2
    assert "".join(trozos) == texto
    assert all(len(trozo) <= bot.LIMITE_MENSAJE for trozo in trozos)
    for antes, despues in zip(trozos, trozos[1:]):
        assert antes.endswith(" ")
        assert despues[0].isalnum()


# --- El cerrojo y la red -------------------------------------------------------

def test_ninguna_llamada_de_red_se_hace_con_el_cerrojo_tomado(conn, monkeypatch):
    """El cerrojo es del estado: la reacción y la respuesta salen fuera."""
    visto: list[tuple[str, bool]] = []

    def transporte(_token, metodo, **_parametros):
        visto.append((metodo, bot.CERROJO.locked()))
        return True

    monkeypatch.setattr(bot, "llamar", transporte)

    respuesta = bot.atender_update(
        "token-de-mentira", _registro(), _update(1, "/eco"), whitelist=(7,), conn=conn
    )

    assert respuesta == "hola"
    assert [metodo for metodo, _ in visto] == [
        "setMessageReaction",
        "sendMessage",
        "setMessageReaction",
    ]
    assert [tomado for _, tomado in visto] == [False, False, False]


def test_el_despacho_si_corre_bajo_el_cerrojo(conn, monkeypatch):
    """Lo que el cerrojo sí protege: el despacho no se solapa entre hilos."""
    tomado: dict[str, bool] = {}

    def mira(texto: str, update_id: int | None = None) -> str | None:
        tomado["cerrojo"] = bot.CERROJO.locked()
        return "ok"

    registro = bot.Registro()
    registro.anadir(bot.Comando("mira", "mira", mira))
    monkeypatch.setattr(bot, "llamar", lambda *_args, **_kwargs: True)

    bot.atender_update(
        "token-de-mentira", registro, _update(1, "/mira"), whitelist=(7,), conn=conn
    )

    assert tomado["cerrojo"] is True


def test_otro_hilo_entra_al_cerrojo_mientras_se_envia(tmp_path, monkeypatch):
    """Si la red sostuviera el cerrojo, el bucle y el botón se esperarían entre
    ellos por un problema de Telegram y no por el estado."""
    en_red = threading.Event()
    seguir = threading.Event()

    def transporte(_token, metodo, **_parametros):
        if metodo == "sendMessage":
            en_red.set()
            seguir.wait(2)
        return True

    monkeypatch.setattr(bot, "llamar", transporte)

    conexion = sqlite3.connect(
        tmp_path / "hilos.db", isolation_level=None, check_same_thread=False
    )
    conexion.row_factory = sqlite3.Row
    db.inicializar(conexion, [])

    hilo = threading.Thread(
        target=bot.atender_update,
        args=("token-de-mentira", _registro(), _update(1, "/eco"), (7,)),
        kwargs={"conn": conexion},
        name="atiende",
        daemon=True,
    )
    hilo.start()
    try:
        assert en_red.wait(2), "la respuesta no llegó a la red"
        assert bot.CERROJO.acquire(timeout=1), "el cerrojo estaba tomado en el envío"
        bot.CERROJO.release()
    finally:
        seguir.set()
        hilo.join(5)
        conexion.close()

    assert not hilo.is_alive()
