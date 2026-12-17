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
    """Mismo título y otro cuerpo es otra nota: nace al lado, y la primera se queda."""
    r1 = service.capturar(vault, "/nota Misma idea\nprimera versión")
    r2 = service.capturar(vault, "/nota Misma idea\nsegunda versión")
    assert r2.ruta.name == "misma-idea-2.md"
    assert not r2.duplicado
    assert "primera versión" in r1.ruta.read_text(encoding="utf-8")


def test_reenviar_la_misma_nota_no_crea_un_segundo_fichero(vault):
    """Doble clic, recarga o reentrega de Telegram: es la misma nota, no una nueva."""
    r1 = service.capturar(vault, "/nota Misma idea\nel mismo cuerpo")
    r2 = service.capturar(vault, "/nota Misma idea\nel mismo cuerpo")

    assert r2.duplicado
    assert r2.ruta == r1.ruta, "el reenvío devuelve la nota canónica, no una copia"
    assert [f.name for f in r1.ruta.parent.glob("*.md")] == ["misma-idea.md"]


def test_un_reenvio_otro_dia_sigue_siendo_el_mismo_reenvio(vault):
    """La fecha del frontmatter es cuándo se guardó, no lo que dice la nota."""
    r1 = service.capturar(vault, "/nota Misma idea\nel mismo cuerpo", cuando=date(2026, 11, 7))
    r2 = service.capturar(vault, "/nota Misma idea\nel mismo cuerpo", cuando=date(2026, 11, 8))

    assert r2.duplicado
    assert r2.ruta == r1.ruta
    assert [f.name for f in r1.ruta.parent.glob("*.md")] == ["misma-idea.md"]


def test_dos_notas_con_el_mismo_titulo_son_dos_ficheros(vault):
    """S4: la segunda nota no puede borrar la primera; el sufijo va en el nombre."""
    r1 = service.capturar(vault, "/nota Idea impresora 3D\nla primera")
    r2 = service.capturar(vault, "/nota Idea impresora 3D\nla segunda")

    assert r1.ruta.name == "idea-impresora-3d.md"
    assert r2.ruta.name == "idea-impresora-3d-2.md"
    assert sorted(f.name for f in r1.ruta.parent.glob("*.md")) == [
        "idea-impresora-3d-2.md",
        "idea-impresora-3d.md",
    ]


def test_un_titulo_que_normaliza_al_mismo_slug_tampoco_pisa(vault):
    """«impresora 3D» e «impresora-3d» acaban en el mismo slug: comparten numeración."""
    r1 = service.capturar(vault, "/nota Idea impresora 3D\nla primera")
    r2 = service.capturar(vault, "/nota idea impresora-3d\nla segunda")

    assert r2.ruta.name == "idea-impresora-3d-2.md"
    assert "la primera" in r1.ruta.read_text(encoding="utf-8")


def test_la_segunda_nota_guarda_su_propio_contenido(vault):
    """El sufijo es del archivo, no del título: dentro, cada nota es la suya."""
    service.capturar(vault, "/nota Idea impresora 3D\nla primera")
    r2 = service.capturar(vault, "/nota Idea impresora 3D\nla segunda")

    texto = r2.ruta.read_text(encoding="utf-8")
    assert "la segunda" in texto
    assert "la primera" not in texto, "la segunda nota no puede llevar el cuerpo de la primera"
    assert "# Idea impresora 3D" in texto, "el título de dentro no lleva el sufijo"
    assert not r2.duplicado, "la nota se escribió: no es un duplicado descartado"


def test_la_tercera_nota_con_el_mismo_titulo_sigue_numerando(vault):
    service.capturar(vault, "/nota Repetida\nuna")
    service.capturar(vault, "/nota Repetida\ndos")
    r3 = service.capturar(vault, "/nota Repetida\ntres")

    assert r3.ruta.name == "repetida-3.md"


def test_reenviar_una_nota_posterior_cae_en_su_version(vault):
    """Con A, B y C bajo el mismo slug, reenviar B es `-2.md`, no una cuarta copia."""
    service.capturar(vault, "/nota Repetida\ncuerpo A")
    r_b = service.capturar(vault, "/nota Repetida\ncuerpo B")
    service.capturar(vault, "/nota Repetida\ncuerpo C")
    r = service.capturar(vault, "/nota Repetida\ncuerpo B")

    assert r.duplicado
    assert r.ruta == r_b.ruta
    assert r.ruta.name == "repetida-2.md"
    assert sorted(f.name for f in r.ruta.parent.glob("*.md")) == [
        "repetida-2.md",
        "repetida-3.md",
        "repetida.md",
    ]


def test_la_escritura_no_deja_ficheros_temporales(vault):
    """El temporal vive en la misma carpeta: tiene que desaparecer al terminar."""
    r1 = service.capturar(vault, "/nota Idea impresora 3D\nla primera")
    service.capturar(vault, "/nota Idea impresora 3D\nla segunda")

    sobra = sorted(f.name for f in r1.ruta.parent.iterdir() if f.suffix == ".tmp")
    assert sobra == []


def test_el_nombre_del_archivo_sale_del_titulo(vault):
    """PRESERVE: la primera nota sigue llamándose exactamente `<slug>.md`."""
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


# --- Origen y decisión de guardar (A6) ---------------------------------------

def test_la_linea_de_la_lista_lleva_el_origen(vault):
    r = service.capturar(vault, "/libro Dune — Frank Herbert", cuando=date(2026, 11, 7))
    assert "- **Dune** — Frank Herbert · 2026-11-07 · telegram" in r.ruta.read_text(
        encoding="utf-8"
    )


def test_el_origen_va_antes_de_la_marca_para_ver(vault):
    """«para ver» sigue cerrando la línea: es lo último que hay que hacer con ella."""
    r = service.capturar(vault, "/ver https://x.com/a", cuando=date(2026, 11, 7))
    linea = next(
        l for l in r.ruta.read_text(encoding="utf-8").splitlines() if l.startswith("- ")
    )
    assert linea == "- https://x.com/a · 2026-11-07 · telegram · para ver"


def test_la_nota_manual_dice_manual_en_el_frontmatter(vault):
    r = service.anadir_nota(vault, "Una idea", "el cuerpo")
    assert r.ok
    assert "fuente: manual" in r.ruta.read_text(encoding="utf-8")


def test_anadir_sin_marcar_no_escribe_en_la_carpeta_que_ve_obsidian(vault):
    r = service.anadir_nota(vault, "Leer una vez", "https://ejemplo.com/articulo")
    assert r.ok
    assert r.ruta == vault / "Bandeja" / ".victoria" / "notas" / "leer-una-vez.md"
    assert not (vault / "Bandeja" / "notas").exists()


def test_anadir_marcando_escribe_en_la_bandeja_del_vault(vault):
    r = service.anadir_nota(vault, "Una idea", en_vault=True)
    assert r.ruta == vault / "Bandeja" / "notas" / "una-idea.md"
    assert not (vault / "Bandeja" / ".victoria").exists()


def test_anadir_sin_titulo_falla_y_no_escribe(vault):
    r = service.anadir_nota(vault, "   ", "cuerpo")
    assert not r.ok
    assert "falta el título" in r.error
    assert not (vault / "Bandeja").exists()


def test_anadir_dos_veces_la_misma_nota_no_pisa_la_primera(vault):
    """La pantalla tampoco puede perder una segunda nota con otro cuerpo."""
    primera = service.anadir_nota(vault, "Una idea", "primera versión")
    r = service.anadir_nota(vault, "Una idea", "segunda versión")
    assert r.ruta.name == "una-idea-2.md"
    assert "segunda versión" in r.ruta.read_text(encoding="utf-8")
    assert "primera versión" in primera.ruta.read_text(encoding="utf-8")


def test_anadir_el_mismo_texto_dos_veces_no_crea_un_segundo_fichero(vault):
    """La pantalla también distingue un reenvío de una idea nueva."""
    primera = service.anadir_nota(vault, "Una idea", "el mismo cuerpo")
    r = service.anadir_nota(vault, "Una idea", "el mismo cuerpo")

    assert r.duplicado
    assert r.ruta == primera.ruta
    assert [f.name for f in primera.ruta.parent.glob("*.md")] == ["una-idea.md"]


def test_anadir_sin_vault_avisa_y_no_rompe(tmp_path):
    r = service.anadir_nota(tmp_path / "no-existe", "Una idea")
    assert not r.ok
    assert "vault no está" in r.error


def test_listar_bandeja_dice_el_origen_de_cada_cosa(vault):
    service.capturar(vault, "/libro Dune")
    service.capturar(vault, "/nota Idea\ncuerpo")
    service.anadir_nota(vault, "Manual", en_vault=True)

    datos = service.listar_bandeja(vault)
    assert datos["libros"][0]["origen"] == "Telegram"
    assert [n["origen"] for n in datos["notas"]] == ["Telegram", "Manual"]


def test_listar_bandeja_dice_cual_vive_solo_en_victoria(vault):
    service.anadir_nota(vault, "Fuera", en_vault=False)
    service.anadir_nota(vault, "Dentro", en_vault=True)

    datos = service.listar_bandeja(vault)
    assert {n["titulo"]: n["en_vault"] for n in datos["notas"]} == {
        "Fuera": False, "Dentro": True,
    }
    assert datos["total"] == 2, "las dos carpetas de notas cuentan"


def test_una_linea_guardada_antes_del_origen_se_lee_igual(vault):
    """PRESERVE: lo que escribió la versión anterior no tiene marca y se lee."""
    (vault / "Bandeja").mkdir()
    (vault / "Bandeja" / "para-leer.md").write_text(
        "# Para leer después\n\n- https://ejemplo.com/a — sobre RAG · 2026-11-07\n",
        encoding="utf-8",
    )

    (enlace,) = service.listar_bandeja(vault)["enlaces"]
    assert enlace["url"] == "https://ejemplo.com/a"
    assert enlace["descripcion"] == "sobre RAG"
    assert enlace["fecha"] == "2026-11-07"
    assert enlace["origen"] == "Telegram"


def test_el_origen_declarado_por_la_nota_se_ensena_tal_cual(vault):
    """`fuente:` admite una ruta o una URL: ése es el origen y no se traduce."""
    (vault / "Bandeja" / "notas").mkdir(parents=True)
    (vault / "Bandeja" / "notas" / "de-un-pdf.md").write_text(
        "---\ntipo: nota\nfuente: https://ejemplo.com/paper.pdf\n---\n\n# De un PDF\n",
        encoding="utf-8",
    )

    (nota,) = service.listar_bandeja(vault)["notas"]
    assert nota["origen"] == "https://ejemplo.com/paper.pdf"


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


# --- Resolución post-lectura (A19) -------------------------------------------

def test_a19_integrar_enlace_crea_nota_y_lo_retira_de_para_leer(vault):
    service.capturar(
        vault,
        "/enlace Diseño de índices B-Tree https://ejemplo.com/btree",
        cuando=date(2026, 11, 25),
    )
    bandeja = service.listar_bandeja(vault)
    assert len(bandeja["enlaces"]) == 1
    clave = bandeja["enlaces"][0]["clave"]

    res = service.resolver_post_lectura(
        vault, "enlace", clave, "integrar", carpeta="Conceptos", cuando=date(2026, 11, 26)
    )
    assert res.ok
    assert res.ruta_rel.startswith("Conceptos/")
    assert res.ruta.is_file()
    contenido = res.ruta.read_text(encoding="utf-8")
    assert "status: leido" in contenido
    assert "https://ejemplo.com/btree" in contenido
    assert service.listar_bandeja(vault)["enlaces"] == []


def test_a19_integrar_nota_de_victoria_la_mueve_al_vault_sin_pisar_existentes(vault):
    (vault / "Conceptos").mkdir()
    existente = vault / "Conceptos" / "apuntes-sql.md"
    existente.write_text("# Apuntes SQL\n\nYa existente\n", encoding="utf-8")

    service.anadir_nota(vault, "Apuntes SQL", "Contenido nuevo", en_vault=False)
    bandeja = service.listar_bandeja(vault)
    clave = bandeja["notas"][0]["clave"]

    res = service.resolver_post_lectura(vault, "nota", clave, "integrar", carpeta="Conceptos")
    assert res.ok
    assert res.ruta_rel == "Conceptos/apuntes-sql-2.md"
    assert existente.read_text(encoding="utf-8") == "# Apuntes SQL\n\nYa existente\n"
    assert "status: leido" in res.ruta.read_text(encoding="utf-8")
    assert service.listar_bandeja(vault)["notas"] == []


def test_a19_quitar_enlace_y_nota_de_bandeja(vault):
    service.capturar(vault, "https://ejemplo.com/borrar")
    service.anadir_nota(vault, "Borrador efimero", "texto", en_vault=False)
    bandeja = service.listar_bandeja(vault)

    r1 = service.resolver_post_lectura(vault, "enlace", bandeja["enlaces"][0]["clave"], "quitar")
    r2 = service.resolver_post_lectura(vault, "nota", bandeja["notas"][0]["clave"], "quitar")
    assert r1.ok and r2.ok
    assert service.listar_bandeja(vault)["total"] == 0


def test_a19_rechaza_carpeta_fuera_de_lista_blanca_y_clave_inexistente(vault):
    service.anadir_nota(vault, "Idea", "texto", en_vault=False)
    clave = service.listar_bandeja(vault)["notas"][0]["clave"]

    r_bad_dir = service.resolver_post_lectura(vault, "nota", clave, "integrar", carpeta="../secreto")
    r_bad_key = service.resolver_post_lectura(vault, "nota", "no-existe", "quitar")
    assert not r_bad_dir.ok and "carpeta no permitida" in r_bad_dir.error
    assert not r_bad_key.ok and "no encontrada" in r_bad_key.error


def test_a19_lista_notas_pendientes_de_bandeja_raiz_y_omite_leidas(vault):
    bandeja_dir = vault / "Bandeja"
    bandeja_dir.mkdir()
    (bandeja_dir / "2026-11-25-articulo.md").write_text(
        "---\ntitle: Artículo pendiente\nsource: https://ejemplo.com/art\nstatus: para-leer\n---\n\n# Artículo pendiente\n",
        encoding="utf-8",
    )
    (bandeja_dir / "2026-11-24-ya-leido.md").write_text(
        "---\ntitle: Ya leído\nstatus: leido\n---\n\n# Ya leído\n",
        encoding="utf-8",
    )

    bandeja = service.listar_bandeja(vault)
    assert [n["titulo"] for n in bandeja["notas"]] == ["Artículo pendiente"]
    assert bandeja["notas"][0]["url"] == "https://ejemplo.com/art"
