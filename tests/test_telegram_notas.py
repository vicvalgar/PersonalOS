"""Telegram de Notas: lo que llega se clasifica por lo que es y se guarda.

Lo que se prueba: que el mensaje entre por el mismo camino que la captura del
módulo —no por uno inventado para Telegram—, que la respuesta diga qué pasó, que
sin vault se conteste el motivo sin escribir nada, que un comando que falla no se
lleve el bucle por delante, que la ayuda se arme del registro de módulos, y que
cada cosa se guarde **como lo que es**: una nota, un enlace o algo para ver
después, sin que el usuario tenga que recordar comandos.

Ningún test habla con la API de Telegram ni con la base real: los manejadores se
llaman con un vault de verdad en un directorio temporal, y el despacho con el
registro que se construye de los módulos.
"""

from __future__ import annotations

import pytest

from core import config as cfg
from core import telegram as bot
from modules.capture import telegram as tg_notas
from modules.capture.module import Captura
from modules.finance.module import Finance


def _vault(ruta) -> cfg.Vault:
    """El vault general, que es el destino de las capturas personales."""
    return cfg.Vault(
        nombre="general",
        ruta=ruta,
        clasificacion="internal",
        perfil="",
        bandeja="Bandeja",
        incluir=(),
        excluir=(),
    )


@pytest.fixture()
def vault(tmp_path):
    """Un vault vacío: lo que el bot escriba tiene que verse acá."""
    raiz = tmp_path / "vault"
    raiz.mkdir()
    return raiz


# --- Las dos escrituras ------------------------------------------------------

def test_una_nota_por_telegram_se_guarda_en_la_bandeja_y_lo_dice(vault):
    modulo = Captura((_vault(vault),))

    respuesta = tg_notas.manejar_nota(modulo, "/nota comprar pan")

    assert respuesta == "capturado: comprar pan -> comprar-pan.md"
    (nota,) = list((vault / "Bandeja" / "notas").glob("*.md"))
    texto = nota.read_text(encoding="utf-8")
    assert "# comprar pan" in texto
    assert "fuente: telegram" in texto


def test_un_enlace_por_telegram_se_guarda_con_su_url(vault):
    modulo = Captura((_vault(vault),))

    respuesta = tg_notas.manejar_enlace(modulo, "/enlace https://example.com/articulo")

    assert respuesta == "capturado: https://example.com/articulo -> para-leer.md"
    lista = (vault / "Bandeja" / "para-leer.md").read_text(encoding="utf-8")
    assert "https://example.com/articulo" in lista


# --- El origen de cada canal (A6) -------------------------------------------

def test_una_nota_por_el_bot_se_marca_como_telegram(vault):
    """La nota dice de dónde vino en su frontmatter, que es donde ya lo decía."""
    registro = bot.registro_de([Captura((_vault(vault),))])

    registro.despachar("/nota comprar pan")

    nota = (vault / "Bandeja" / "notas" / "comprar-pan.md").read_text(encoding="utf-8")
    assert "fuente: telegram" in nota


def test_lo_que_el_bot_deja_para_ver_lleva_su_origen_y_su_marca(vault):
    """El origen va antes de «para ver»: la marca sigue cerrando la línea."""
    registro = bot.registro_de([Captura((_vault(vault),))])

    registro.despachar("/ver https://example.com/video")

    lista = (vault / "Bandeja" / "para-leer.md").read_text(encoding="utf-8")
    linea = next(l for l in lista.splitlines() if l.startswith("- "))
    assert "· telegram · para ver" in linea
    assert linea.endswith("· para ver")


def test_una_url_suelta_se_marca_como_enlace(vault):
    """Compartir un enlace pelado es el caso que el usuario llama «una URL»."""
    registro = bot.registro_de([Captura((_vault(vault),))])

    registro.despachar("https://example.com/articulo")

    lista = (vault / "Bandeja" / "para-leer.md").read_text(encoding="utf-8")
    linea = next(l for l in lista.splitlines() if l.startswith("- "))
    assert "· enlace" in linea


# --- Sin vault ---------------------------------------------------------------

def test_sin_vault_los_dos_comandos_contestan_el_motivo_y_no_escriben(tmp_path):
    ausente = tmp_path / "vault-que-no-esta"
    modulo = Captura((_vault(ausente),))

    nota = tg_notas.manejar_nota(modulo, "/nota comprar pan")
    enlace = tg_notas.manejar_enlace(modulo, "/enlace https://example.com")

    assert nota == (
        f"no se guardó: el vault no está en este equipo: {ausente}"
    )
    assert enlace == (
        f"no se guardó: el vault no está en este equipo: {ausente}"
    )
    # Nada se creó: ni el vault, ni la bandeja, ni un archivo suelto.
    assert not ausente.exists()
    assert list(tmp_path.iterdir()) == []

    # Sin ningún vault configurado el motivo es otro, y tampoco se escribe.
    sin_vaults = Captura(())
    assert tg_notas.manejar_nota(sin_vaults, "/nota comprar pan") == (
        "no se guardó: no hay vaults configurados"
    )
    assert tg_notas.manejar_enlace(sin_vaults, "/enlace https://example.com") == (
        "no se guardó: no hay vaults configurados"
    )


# --- El bucle no se cae ------------------------------------------------------

class _Roto:
    """Un módulo de mentira cuyo único comando siempre levanta."""

    nombre = "roto"
    titulo = "Roto"
    clasificacion = "internal"
    necesita_llm = False
    tablas: list[str] = []

    def queries(self):
        return {}

    def commands(self):
        return {}

    def comandos_telegram(self):
        def rompe(texto: str, update_id: int | None = None) -> str | None:
            raise RuntimeError("se rompió")

        return (bot.Comando(nombre="rompe", descripcion="siempre falla", manejar=rompe),)


def test_un_comando_que_falla_no_corta_el_bucle(vault):
    modulo = Captura((_vault(vault),))
    registro = bot.registro_de([_Roto(), modulo])

    primera = registro.despachar("/rompe")
    segunda = registro.despachar("/nota comprar pan")

    assert primera == "/rompe falló: RuntimeError: se rompió"
    assert segunda == "capturado: comprar pan -> comprar-pan.md"
    assert (vault / "Bandeja" / "notas" / "comprar-pan.md").is_file()


# --- La ayuda sale del registro ----------------------------------------------

def test_la_ayuda_lista_los_comandos_de_los_modulos_registrados(vault):
    modulo = Captura((_vault(vault),))
    finanzas = Finance(lambda: None)

    ayuda = bot.registro_de([modulo, finanzas]).ayuda()

    for comando in ("/gasto", "/debe", "/nota", "/enlace"):
        assert comando in ayuda

    # Un módulo que no está en el registro no aparece, y el bot sigue armando la
    # ayuda: es la misma regla que la barra lateral (ADR 003, regla 1).
    solo_notas = bot.registro_de([modulo]).ayuda()
    assert "/nota" in solo_notas
    assert "/enlace" in solo_notas
    assert "/gasto" not in solo_notas
    assert "/debe" not in solo_notas


# --- Clasificar por lo que es, sin comandos ----------------------------------

def test_una_url_suelta_se_guarda_como_enlace(vault):
    """Compartir un enlace no debería exigir escribir nada."""
    registro = bot.registro_de([Captura((_vault(vault),))])

    respuesta = registro.despachar("https://example.com/articulo")

    assert respuesta == (
        "Guardado como enlace: https://example.com/articulo -> para-leer.md"
    )
    lista = (vault / "Bandeja" / "para-leer.md").read_text(encoding="utf-8")
    assert "https://example.com/articulo" in lista


def test_un_texto_suelto_se_guarda_como_nota(vault):
    """Lo que el usuario escribe suelto es una nota, no un comando perdido."""
    registro = bot.registro_de([Captura((_vault(vault),))])

    respuesta = registro.despachar("comprar pan")

    assert respuesta == "Guardado como nota: comprar pan -> comprar-pan.md"
    (nota,) = list((vault / "Bandeja" / "notas").glob("*.md"))
    assert "# comprar pan" in nota.read_text(encoding="utf-8")


def test_ver_con_una_url_se_guarda_para_ver_despues(vault):
    """`/ver` es el comando de lo que queda pendiente de ver o de leer."""
    registro = bot.registro_de([Captura((_vault(vault),))])

    respuesta = registro.despachar("/ver https://example.com/video")

    assert respuesta == (
        "Guardado para ver después: https://example.com/video -> para-leer.md"
    )
    lista = (vault / "Bandeja" / "para-leer.md").read_text(encoding="utf-8")
    assert "https://example.com/video" in lista
    assert "· para ver" in lista


def test_ver_con_texto_tambien_se_acepta(vault):
    """No todo lo que se deja para después tiene URL."""
    registro = bot.registro_de([Captura((_vault(vault),))])

    respuesta = registro.despachar("/ver la charla de Karpathy")

    assert respuesta == (
        "Guardado para ver después: la charla de Karpathy -> para-leer.md"
    )
    lista = (vault / "Bandeja" / "para-leer.md").read_text(encoding="utf-8")
    assert "la charla de Karpathy" in lista
    assert "· para ver" in lista


def test_los_tres_generos_se_distinguen_en_el_vault(vault):
    """Lo que se guarda dice qué es: la nota en su frontmatter, la lista en la marca."""
    registro = bot.registro_de([Captura((_vault(vault),))])

    registro.despachar("/nota comprar pan")
    registro.despachar("https://example.com/articulo")
    registro.despachar("/ver https://example.com/video")

    nota = (vault / "Bandeja" / "notas" / "comprar-pan.md").read_text(encoding="utf-8")
    assert "tipo: nota" in nota

    lista = (vault / "Bandeja" / "para-leer.md").read_text(encoding="utf-8")
    lineas = [l for l in lista.splitlines() if l.startswith("- ")]
    enlace = next(l for l in lineas if "articulo" in l)
    para_ver = next(l for l in lineas if "video" in l)
    assert "para ver" not in enlace
    assert para_ver.endswith("· para ver")
