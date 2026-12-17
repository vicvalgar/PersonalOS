"""El bot compartido: registro de comandos, despacho, ayuda y bucle.

Lo que se prueba es lo que el bot tiene que garantizar sin saber qué módulos
existen: que despacha por nombre y con límite de palabra, que la ayuda y el menú
salen del registro, que dos módulos no pueden reclamar el mismo comando, que un
manejador que levanta no corta el bucle, y que la lista blanca se mira antes de
escribir nada.

Ningún test habla con la API de Telegram: `core.telegram.llamar` se cambia por un
transporte de mentira que apunta lo que se le pidió. No hay token real en ningún
lado.
"""

from __future__ import annotations

import threading

import pytest

from core import telegram as bot


class Transporte:
    """La API de Telegram de mentira: apunta los pedidos y no sale a la red.

    Devuelve las tandas de updates que se le dieron y, cuando se acaban, frena el
    bucle para que el test termine sin dormir.
    """

    def __init__(self, tandas, parar):
        self._tandas = list(tandas)
        self._parar = parar
        self.llamadas: list[tuple[str, dict]] = []

    def __call__(self, _token, metodo, **parametros):
        self.llamadas.append((metodo, parametros))
        if metodo != "getUpdates":
            return True
        if self._tandas:
            return self._tandas.pop(0)
        self._parar.set()
        return []

    def enviados(self) -> list[str]:
        return [p["text"] for m, p in self.llamadas if m == "sendMessage"]

    def reacciones(self) -> list[dict]:
        return [p for m, p in self.llamadas if m == "setMessageReaction"]


def _comando(nombre: str, respuesta: str | None = None) -> bot.Comando:
    """Un comando de mentira que devuelve lo que se le diga."""

    def manejar(texto: str, update_id: int | None = None) -> str | None:
        return respuesta if respuesta is not None else texto

    return bot.Comando(nombre=nombre, descripcion=f"hace {nombre}", manejar=manejar)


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


# --- El registro -------------------------------------------------------------

def test_el_registro_despacha_por_nombre_de_comando():
    registro = bot.Registro()
    registro.anadir(_comando("eco"))

    assert registro.despachar("/eco hola") == "/eco hola"


def test_el_limite_de_palabra_no_confunde_gastos_con_gasto():
    llamado = []

    def manejar(texto: str, update_id: int | None = None) -> str | None:
        llamado.append(texto)
        return "no debería llamarse"

    registro = bot.Registro()
    registro.anadir(bot.Comando("gasto", "registra", manejar))

    assert registro.despachar("/gastos 12,34") == bot.DESCONOCIDO
    assert llamado == []


def test_un_comando_desconocido_contesta_que_no_lo_conoce():
    respuesta = bot.Registro().despachar("/loquesea")

    assert respuesta == bot.DESCONOCIDO
    # T10: lo que lee el usuario, en castellano de España y con tuteo.
    assert respuesta == "no conozco ese comando. Prueba con /ayuda"


def test_un_texto_suelto_no_se_contesta():
    registro = bot.Registro()
    registro.anadir(_comando("eco"))

    assert registro.despachar("hola") is None
    assert registro.despachar("") is None


def test_dos_modulos_no_pueden_reclamar_el_mismo_comando():
    registro = bot.Registro()
    registro.anadir(_comando("gasto"))

    with pytest.raises(ValueError, match="ya está registrado"):
        registro.anadir(_comando("gasto"))


def test_un_modulo_sin_comandos_no_aporta_ninguno():
    assert len(bot.registro_de([object()])) == 0


# --- La ayuda y el menú ------------------------------------------------------

def test_la_ayuda_sale_del_registro_y_no_de_una_lista_aparte():
    registro = bot.Registro()
    registro.anadir(_comando("gasto"))
    registro.anadir(_comando("nota"))

    ayuda = registro.ayuda()

    assert ayuda.splitlines()[0] == bot.AYUDA_CABECERA
    assert "/ayuda — lista los comandos del bot" in ayuda
    assert "/gasto — hace gasto" in ayuda
    assert "/nota — hace nota" in ayuda


def test_un_registro_vacio_solo_anuncia_la_ayuda():
    assert bot.Registro().ayuda() == (
        f"{bot.AYUDA_CABECERA}\n/ayuda — lista los comandos del bot"
    )


def test_el_menu_del_bot_sale_del_mismo_registro():
    registro = bot.Registro()
    registro.anadir(_comando("gasto"))

    assert registro.para_la_api() == [
        {"command": "ayuda", "description": "lista los comandos del bot"},
        {"command": "gasto", "description": "hace gasto"},
    ]


def test_la_ayuda_se_contesta_sin_que_ningun_modulo_la_declare():
    respuesta = bot.Registro().despachar("/ayuda")

    assert respuesta.startswith(bot.AYUDA_CABECERA)


# --- El bucle ----------------------------------------------------------------

def test_el_bucle_reacciona_atiende_y_sigue_tras_un_comando_que_falla(monkeypatch):
    def rompe(texto: str, update_id: int | None = None) -> str | None:
        raise RuntimeError("se rompió")

    registro = bot.Registro()
    registro.anadir(bot.Comando("rompe", "siempre falla", rompe))
    registro.anadir(_comando("eco", "hola"))

    parar = threading.Event()
    transporte = Transporte([[_update(1, "/rompe"), _update(2, "/eco")]], parar)
    monkeypatch.setattr(bot, "llamar", transporte)

    # La lista blanca va explícita: sin ella el bot no atiende a nadie, y este
    # test es del despacho, no de la autorización.
    bot.bucle("token-de-mentira", registro, whitelist=(7,), parar=parar)

    assert transporte.enviados() == ["/rompe falló: RuntimeError: se rompió", "hola"]
    assert len(transporte.reacciones()) == 2


def test_el_update_id_llega_al_manejador_como_clave_de_idempotencia(monkeypatch):
    visto = {}

    def manejar(texto: str, update_id: int | None = None) -> str | None:
        visto["update_id"] = update_id
        return "apuntado"

    registro = bot.Registro()
    registro.anadir(bot.Comando("apunta", "apunta algo", manejar))

    parar = threading.Event()
    transporte = Transporte([[_update(41, "/apunta algo")]], parar)
    monkeypatch.setattr(bot, "llamar", transporte)

    bot.bucle("token-de-mentira", registro, whitelist=(7,), parar=parar)

    assert visto["update_id"] == 41


def test_la_lista_blanca_descarta_a_quien_no_esta(monkeypatch):
    registro = bot.Registro()
    registro.anadir(_comando("eco", "hola"))

    parar = threading.Event()
    transporte = Transporte([[_update(1, "/eco", user_id=99)]], parar)
    monkeypatch.setattr(bot, "llamar", transporte)

    bot.bucle("token-de-mentira", registro, whitelist=(7,), parar=parar)

    assert transporte.enviados() == []
    assert transporte.reacciones() == []


def test_un_documento_no_se_atiende_por_texto(monkeypatch):
    registro = bot.Registro()
    registro.anadir(_comando("eco", "hola"))

    parar = threading.Event()
    documento = {
        "update_id": 3,
        "message": {
            "message_id": 30,
            "chat": {"id": 5},
            "from": {"id": 7},
            "document": {"file_id": "abc", "file_name": "algo.pdf"},
        },
    }
    transporte = Transporte([[documento]], parar)
    monkeypatch.setattr(bot, "llamar", transporte)

    bot.bucle("token-de-mentira", registro, parar=parar)

    assert transporte.enviados() == []


# --- Lo que se lee del entorno -----------------------------------------------

def test_el_bot_no_arranca_si_no_se_pide():
    assert bot.pedido({}) is False
    assert bot.pedido({bot.VARIABLE_BOT: "0"}) is False
    assert bot.pedido({bot.VARIABLE_BOT: "1"}) is True


def test_sin_token_el_bot_no_arranca_hilo():
    un_bot = bot.Bot("", bot.Registro())

    un_bot.arrancar()

    assert un_bot._hilo is None


def test_la_lista_blanca_se_lee_del_entorno_y_lo_que_no_es_numero_se_ignora():
    assert bot.permitidos({bot.VARIABLE_LISTA: "7, 8, no"}) == (7, 8)
    assert bot.permitidos({}) == ()


# --- Fail-closed: sin lista blanca no atiende a nadie -----------------------
#
# El bot escribe en la base y en el vault. Una lista vacía no puede significar
# «todos»: significa que la configuración falta, y eso se trata como un error,
# no como permiso.


def test_la_lista_blanca_vacia_rechaza_a_cualquiera():
    assert bot.autorizado(7, ()) is False
    assert bot.autorizado(7, (7,)) is True
    assert bot.autorizado(8, (7,)) is False
    # `0` es un id posible: el conjunto lo distingue de «no hay lista».
    assert bot.autorizado(0, (0,)) is True


def test_sin_token_no_hay_nada_que_avisar():
    assert bot.problema_lista_blanca({}) is None


def test_con_token_y_sin_lista_blanca_hay_un_problema():
    problema = bot.problema_lista_blanca({bot.VARIABLE_TOKEN: "abc"})

    assert problema is not None
    assert bot.VARIABLE_LISTA in problema


def test_una_entrada_que_no_parsea_es_un_problema_y_no_un_silencio():
    problema = bot.problema_lista_blanca(
        {bot.VARIABLE_TOKEN: "abc", bot.VARIABLE_LISTA: "7, no"}
    )

    assert problema is not None
    assert "no" in problema


def test_una_lista_valida_no_es_un_problema():
    entorno = {bot.VARIABLE_TOKEN: "abc", bot.VARIABLE_LISTA: "7, 8"}

    assert bot.problema_lista_blanca(entorno) is None
