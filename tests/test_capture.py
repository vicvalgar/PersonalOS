"""Tests de captura al vault.

Lo que se prueba: que el comando se reconozca, que el título y el autor se
separen bien, que reenviar el mismo libro no duplique, y que **nunca** se toque
un archivo que el bot no posee (regla dura 3).
"""

from __future__ import annotations

from datetime import date

import pytest

from modules.capture import service
from modules.capture.module import Captura


@pytest.fixture()
def vault(tmp_path):
    (tmp_path / "Libros.md").write_text(
        "\nRusia\n\tSiglo XXI\n\t **Putinistán, de Xavier Colás.**\n", encoding="utf-8"
    )
    return tmp_path


# --- Reconocer el comando ----------------------------------------------------

@pytest.mark.parametrize("texto", ["/libro X", "/LEER X", "  /pendiente X  "])
def test_los_comandos_se_reconocen(texto):
    assert service.es_comando(texto)


@pytest.mark.parametrize("texto", ["hola", "/libros", "", "/", "oye méteme esto"])
def test_lo_que_no_es_comando_no_se_confunde(texto):
    assert not service.es_comando(texto)


# --- Parseo ------------------------------------------------------------------

def test_separa_titulo_y_autor_con_raya():
    e = service.parsear("/libro Putinistán — Xavier Colás")
    assert e.titulo == "Putinistán"
    assert e.autor == "Xavier Colás"


def test_separa_con_guion_simple():
    e = service.parsear("/libro No tengo miedo - Alexéi Navalni")
    assert e.titulo == "No tengo miedo"
    assert e.autor == "Alexéi Navalni"


def test_separa_la_nota_con_punto_medio():
    e = service.parsear("/libro Dune — Frank Herbert · lo vi en Twitter")
    assert e.titulo == "Dune"
    assert e.autor == "Frank Herbert"
    assert e.nota == "lo vi en Twitter"


def test_sin_autor_el_titulo_es_todo():
    e = service.parsear("/libro El problema de los tres cuerpos")
    assert e.titulo == "El problema de los tres cuerpos"
    assert e.autor == ""


def test_sin_titulo_devuelve_none():
    assert service.parsear("/libro") is None
    assert service.parsear("/libro   ") is None


# --- Escritura ---------------------------------------------------------------

def test_crea_el_archivo_con_cabecera(vault):
    r = service.capturar(vault, "/libro Dune — Frank Herbert", cuando=date(2026, 11, 7))
    assert r.ok and not r.duplicado
    texto = r.ruta.read_text(encoding="utf-8")
    assert texto.startswith("# Libros pendientes de leer")
    assert "- **Dune** — Frank Herbert · 2026-11-07" in texto


def test_no_toca_libros_md(vault):
    antes = (vault / "Libros.md").read_text(encoding="utf-8")
    service.capturar(vault, "/libro Dune — Frank Herbert")
    despues = (vault / "Libros.md").read_text(encoding="utf-8")
    assert antes == despues, "el bot no puede editar notas del usuario (regla dura 3)"


def test_escribe_en_bandeja_no_en_la_raiz(vault):
    r = service.capturar(vault, "/libro Dune")
    assert r.ruta.parent.name == "Bandeja"


# --- Idempotencia ------------------------------------------------------------

def test_reenviar_el_mismo_libro_no_duplica(vault):
    service.capturar(vault, "/libro Dune — Frank Herbert")
    r = service.capturar(vault, "/libro Dune — Frank Herbert")
    assert r.ok and r.duplicado
    lineas = [l for l in r.ruta.read_text(encoding="utf-8").splitlines() if l.startswith("- ")]
    assert len(lineas) == 1


def test_la_idempotencia_ignora_acentos_y_mayusculas(vault):
    service.capturar(vault, "/libro Putinistán — Xavier Colás")
    r = service.capturar(vault, "/libro putinistan")
    assert r.duplicado, "«Putinistán» y «putinistan» son el mismo libro"


def test_la_idempotencia_ignora_el_autor(vault):
    service.capturar(vault, "/libro Dune — Frank Herbert")
    r = service.capturar(vault, "/libro Dune — Otro Autor")
    assert r.duplicado


def test_libros_distintos_no_se_confunden(vault):
    service.capturar(vault, "/libro Dune")
    r = service.capturar(vault, "/libro Fundación")
    assert not r.duplicado
    lineas = [l for l in r.ruta.read_text(encoding="utf-8").splitlines() if l.startswith("- ")]
    assert len(lineas) == 2


# --- Fallos ------------------------------------------------------------------

def test_sin_vault_avisa_y_no_rompe(tmp_path):
    r = service.capturar(tmp_path / "no-existe", "/libro Dune")
    assert not r.ok
    assert "vault no está" in r.error


def test_un_texto_normal_no_captura(vault):
    r = service.capturar(vault, "hola qué tal")
    assert not r.ok
    assert "no es un comando" in r.error


# --- Módulo ------------------------------------------------------------------

def test_el_modulo_declara_el_contrato(vault):
    from core.module import validar

    class V:
        nombre = "general"
        ruta = vault
        presente = True

    m = Captura((V(),))
    validar(m)
    assert m.clasificacion == "internal"
    assert m.necesita_llm is False
    assert "capturar" in m.commands()


def test_el_modulo_escribe_en_el_vault_general(vault):
    class V:
        nombre = "general"
        ruta = vault
        presente = True

    m = Captura((V(),))
    r = m.capturar("/libro Dune")
    assert r.ok
    assert r.ruta == vault / "Bandeja" / "libros.md"
