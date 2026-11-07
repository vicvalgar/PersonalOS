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


def test_el_modulo_se_muestra_como_notas(vault):
    class V:
        nombre = "general"
        ruta = vault
        presente = True

    m = Captura((V(),))
    assert m.titulo == "Notas"


def test_el_modulo_escribe_en_el_vault_general(vault):
    class V:
        nombre = "general"
        ruta = vault
        presente = True

    m = Captura((V(),))
    r = m.capturar("/libro Dune")
    assert r.ok
    assert r.ruta == vault / "Bandeja" / "libros.md"


# --- Enlaces: compartir desde el móvil sin escribir nada ---------------------

def test_una_url_pelada_se_captura_sin_comando(vault):
    r = service.capturar(vault, "https://x.com/alguien/status/123")
    assert r.ok
    assert r.tipo == "enlace"
    assert r.ruta.name == "para-leer.md"


def test_una_url_con_descripcion_guarda_las_dos(vault):
    r = service.capturar(vault, "/enlace https://ejemplo.com/articulo · sobre RAG")
    assert r.ok and r.tipo == "enlace"
    texto = r.ruta.read_text(encoding="utf-8")
    assert "https://ejemplo.com/articulo" in texto
    assert "sobre RAG" in texto


def test_un_enlace_repetido_no_duplica(vault):
    texto = "https://ejemplo.com/articulo"
    service.capturar(vault, texto)
    r = service.capturar(vault, texto)
    assert r.duplicado


def test_un_texto_que_no_es_url_ni_comando_no_se_captura(vault):
    assert not service.es_comando("hola qué tal")


# --- Notas: un archivo por nota ----------------------------------------------

def test_una_nota_crea_un_archivo_con_frontmatter(vault):
    r = service.capturar(vault, "/nota Idea para el TFM\nUsar series temporales para predecir demanda.")
    assert r.ok and r.tipo == "nota"
    texto = r.ruta.read_text(encoding="utf-8")
    assert texto.startswith("---\n")
    assert "tipo: nota" in texto
    assert "clasificacion: internal" in texto
    assert "fuente: telegram" in texto
    assert "Usar series temporales" in texto


def test_la_nota_va_a_la_carpeta_de_notas(vault):
    r = service.capturar(vault, "/nota Una idea")
    assert r.ruta.parent.name == "notas"
    assert r.ruta.parent.parent.name == "Bandeja"


def test_una_nota_repetida_no_pisa_el_archivo(vault):
    r1 = service.capturar(vault, "/nota Misma idea\nprimera versión")
    r2 = service.capturar(vault, "/nota Misma idea\nsegunda versión")
    assert r2.duplicado
    assert "primera versión" in r1.ruta.read_text(encoding="utf-8")


def test_el_nombre_del_archivo_sale_del_titulo(vault):
    r = service.capturar(vault, "/nota Comprar filtro de café")
    assert r.ruta.name == "comprar-filtro-de-cafe.md"


# --- Detección de tipo -------------------------------------------------------

@pytest.mark.parametrize("texto,tipo", [
    ("/libro Dune", "libro"),
    ("/leer Dune", "libro"),
    ("/enlace https://x.com/a", "enlace"),
    ("/ver https://x.com/a", "enlace"),
    ("https://x.com/a", "enlace"),
    ("/nota algo", "nota"),
    ("hola", None),
    ("/libros algo", None),
])
def test_detectar_tipo(texto, tipo):
    assert service.detectar_tipo(texto) == tipo


def test_una_nota_no_toca_las_listas(vault):
    service.capturar(vault, "/nota Solo una nota")
    assert not (vault / "Bandeja" / "libros.md").exists()
    assert not (vault / "Bandeja" / "para-leer.md").exists()


# --- Adjuntos: el PDF que llega por Telegram ---------------------------------

def test_guarda_el_adjunto_en_su_carpeta(vault):
    r = service.guardar_adjunto(vault, "Tema 3.pdf", b"%PDF-1.4 contenido", mime="application/pdf")
    assert r.ok
    assert r.ruta.parent.name == "adjuntos"
    assert r.ruta.read_bytes() == b"%PDF-1.4 contenido"


def test_el_adjunto_queda_registrado_en_la_lista(vault):
    service.guardar_adjunto(vault, "Tema 3.pdf", b"x" * 2048, mime="application/pdf")
    lista = (vault / service.LISTA_DOCUMENTOS).read_text(encoding="utf-8")
    assert "Tema 3.pdf" in lista
    assert "application/pdf" in lista


def test_el_nombre_conserva_los_acentos(vault):
    r = service.guardar_adjunto(vault, "Minería de Datos.pdf", b"x")
    assert "Minería" in r.nombre


def test_un_nombre_con_rutas_no_escapa_de_la_carpeta(vault):
    r = service.guardar_adjunto(vault, "../../etc/passwd", b"x")
    assert r.ruta.parent.name == "adjuntos"
    assert ".." not in r.ruta.name


def test_dos_adjuntos_con_el_mismo_nombre_no_se_pisan(vault):
    r1 = service.guardar_adjunto(vault, "nota.pdf", b"primero")
    r2 = service.guardar_adjunto(vault, "nota.pdf", b"segundo")
    assert r1.ruta != r2.ruta
    assert r1.ruta.read_bytes() == b"primero"
    assert r2.ruta.read_bytes() == b"segundo"


def test_sin_vault_el_adjunto_falla_con_motivo(tmp_path):
    r = service.guardar_adjunto(tmp_path / "no-existe", "x.pdf", b"x")
    assert not r.ok
    assert "vault no está" in r.error


def test_el_limite_de_telegram_esta_declarado():
    assert service.LIMITE_TELEGRAM_MB == 20, "verificado en la documentación oficial"


def test_listar_adjuntos_devuelve_lo_guardado(vault):
    service.guardar_adjunto(vault, "a.pdf", b"x" * 100)
    service.guardar_adjunto(vault, "b.pdf", b"y" * 200)
    adjuntos = service.listar_adjuntos(vault)
    assert len(adjuntos) == 2
    assert {a["nombre"] for a in adjuntos} == {"a.pdf", "b.pdf"}


def test_un_adjunto_no_toca_las_listas_de_captura(vault):
    service.guardar_adjunto(vault, "x.pdf", b"x")
    assert not (vault / "Bandeja" / "libros.md").exists()
    assert not (vault / "Bandeja" / "para-leer.md").exists()
