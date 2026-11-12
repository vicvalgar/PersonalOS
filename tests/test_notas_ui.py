"""UI de Notas: el origen de lo capturado y la nota que se añade desde la pantalla.

A6 y A7 de `odd/tasks/auditoria.md`. Lo que se prueba es lo que puede romperse en
silencio:

  - **El origen se ve** (A6): cada fila dice de dónde vino —Telegram, Manual o
    Enlace—, y una nota enseña además si vive en el vault o sólo en VictorIA.
  - **Lo que no se marca no se escribe en el vault** (A6): la casilla va apagada,
    así que un enlace de leer una vez se queda en `Bandeja/.victoria/notas/`, que
    Obsidian no ve. Marcarla es lo único que escribe en `Bandeja/notas/`.
  - **La nota se añade desde la pantalla** (A7): el formulario es un POST de
    verdad y contesta 303, así que recargar no crea la nota dos veces.
  - **Lo que ya estaba sigue leyéndose** (PRESERVE): las listas y las notas del
    vault se pintan como antes, y `/api/bandeja` conserva su forma —`libros` y
    `enlaces` son listas de texto— porque nadie pidió cambiar ese contrato.

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca. El vault también:
cada test apunta el módulo a un vault vacío propio y ningún test lee el de verdad.
"""

import os
import re
import shutil
import tempfile
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-notas-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def directorio_temporal():
    """El directorio temporal se borra al terminar el módulo."""
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


@pytest.fixture
def vault(tmp_path):
    """Un vault vacío: lo que la pantalla escriba tiene que verse acá."""
    raiz = tmp_path / "vault"
    raiz.mkdir()
    return raiz


@pytest.fixture
def cliente(tmp_path, monkeypatch, vault):
    """Un cliente con base nueva y el vault de Notas apuntado al del test."""
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()

    modulo = next(m for m in shell.modulos if m.nombre == "captura")
    monkeypatch.setattr(
        modulo, "_vaults",
        (SimpleNamespace(nombre="general", ruta=vault, presente=True),),
    )
    return TestClient(shell.app)


def _notas(vault):
    """Los archivos de nota del vault, por carpeta: el que ve Obsidian y el otro."""
    return {
        "vault": sorted((vault / "Bandeja" / "notas").glob("*.md")),
        "solo_victoria": sorted((vault / "Bandeja" / ".victoria" / "notas").glob("*.md")),
    }


# --- A7: el formulario -------------------------------------------------------

def test_la_pantalla_tiene_el_formulario_para_anadir(cliente):
    """La pantalla no podía añadir nada: ahora tiene su formulario POST."""
    html = cliente.get("/modulo/captura").text

    assert '<form class="formulario" method="post" action="/modulo/captura/anadir">' in html
    assert 'name="titulo"' in html
    assert 'name="contenido"' in html
    assert "Añadir nota" in html


def test_la_casilla_de_obsidian_va_apagada(cliente):
    """A6: escribir en el vault es lo que no se deshace, así que no es lo de fábrica."""
    html = cliente.get("/modulo/captura").text

    casilla = re.search(r'<input type="checkbox" name="en_vault" value="1"[^>]*>', html)
    assert casilla, "el formulario no ofrece guardar en Obsidian"
    assert "checked" not in casilla.group(0)
    assert "Guardar en Obsidian" in html


def test_anadir_sin_marcar_la_casilla_deja_la_nota_solo_en_victoria(cliente, vault):
    """A6: un enlace de leer una vez no tiene por qué acabar en el vault."""
    respuesta = cliente.post(
        "/modulo/captura/anadir",
        data={"titulo": "Leer una vez", "contenido": "https://ejemplo.com/articulo"},
        follow_redirects=False,
    )

    assert respuesta.status_code == 303, "el POST tiene que redirigir, no pintar"
    assert respuesta.headers["location"].startswith("/modulo/captura?")

    carpetas = _notas(vault)
    assert carpetas["vault"] == [], "sin marcar la casilla no se escribe en el vault"
    assert [f.name for f in carpetas["solo_victoria"]] == ["leer-una-vez.md"]

    texto = carpetas["solo_victoria"][0].read_text(encoding="utf-8")
    assert "fuente: manual" in texto
    assert "https://ejemplo.com/articulo" in texto


def test_anadir_marcando_la_casilla_escribe_en_el_vault(cliente, vault):
    """La otra mitad de la decisión: marcarla es lo único que escribe en Obsidian."""
    respuesta = cliente.post(
        "/modulo/captura/anadir",
        data={"titulo": "Idea para el TFM", "contenido": "Series temporales", "en_vault": "1"},
        follow_redirects=False,
    )

    assert respuesta.status_code == 303
    carpetas = _notas(vault)
    assert [f.name for f in carpetas["vault"]] == ["idea-para-el-tfm.md"]
    assert carpetas["solo_victoria"] == []
    assert "Series temporales" in carpetas["vault"][0].read_text(encoding="utf-8")


def test_recargar_despues_de_anadir_no_duplica(cliente, vault):
    """303 y no 200: el navegador vuelve a pedir la pantalla, no a repetir el POST."""
    datos = {"titulo": "Una idea", "contenido": "cuerpo"}

    primera = cliente.post("/modulo/captura/anadir", data=datos, follow_redirects=False)
    segunda = cliente.post("/modulo/captura/anadir", data=datos, follow_redirects=False)

    assert primera.status_code == segunda.status_code == 303
    aviso = parse_qs(urlparse(segunda.headers["location"]).query)["anadida"][0]
    assert aviso == "ya estaba: Una idea"
    assert len(_notas(vault)["solo_victoria"]) == 1


def test_la_pantalla_cuenta_que_se_anadio_y_donde_vive(cliente):
    """La vuelta dice qué pasó: una nota que se guarda en silencio no se sabe si existe."""
    respuesta = cliente.post(
        "/modulo/captura/anadir",
        data={"titulo": "Leer una vez", "contenido": "https://ejemplo.com/articulo"},
        follow_redirects=True,
    )

    assert "añadida sólo en VictorIA: Leer una vez" in respuesta.text


def test_sin_titulo_no_escribe_nada_y_lo_dice(cliente, vault):
    """El título es lo único obligatorio: sin él no hay nombre de archivo."""
    respuesta = cliente.post(
        "/modulo/captura/anadir", data={"titulo": "   "}, follow_redirects=True
    )

    assert "no se añadió: falta el título" in respuesta.text
    assert not (vault / "Bandeja").exists()


def test_la_nota_anadida_aparece_en_la_pantalla_con_su_origen(cliente):
    """A6 y A7 juntos: lo que se añade se lee, con su origen y dónde vive."""
    cliente.post(
        "/modulo/captura/anadir",
        data={"titulo": "Leer una vez", "contenido": "https://ejemplo.com/articulo"},
        follow_redirects=True,
    )

    html = cliente.get("/modulo/captura").text
    assert "Leer una vez" in html
    assert "Sólo en VictorIA" in html
    assert "Manual" in html


def test_una_nota_que_es_solo_una_url_se_abre_como_enlace(cliente):
    """El enlace de leer una vez se puede abrir desde la pantalla, no es texto muerto."""
    cliente.post(
        "/modulo/captura/anadir",
        data={"titulo": "Artículo", "contenido": "https://ejemplo.com/articulo"},
    )

    html = cliente.get("/modulo/captura").text
    assert '<a href="https://ejemplo.com/articulo"' in html


# --- A6: el origen de lo que ya estaba --------------------------------------

def test_la_pantalla_ensena_el_origen_de_cada_cosa(cliente, vault):
    """Cada fila dice de dónde vino: Telegram, Manual o Enlace."""
    (vault / "Bandeja" / "notas").mkdir(parents=True)
    (vault / "Bandeja" / "notas" / "del-bot.md").write_text(
        "---\ntipo: nota\nfuente: telegram\n---\n\n# Del bot\n\ncuerpo\n", encoding="utf-8"
    )
    (vault / "Bandeja" / "notas" / "a-mano.md").write_text(
        "---\ntipo: nota\nfuente: manual\n---\n\n# A mano\n\ncuerpo\n", encoding="utf-8"
    )
    (vault / "Bandeja" / "para-leer.md").write_text(
        "# Para leer después\n\n"
        "- https://ejemplo.com/uno · 2026-11-07 · enlace\n",
        encoding="utf-8",
    )

    html = cliente.get("/modulo/captura").text

    assert html.count("Telegram") >= 1
    assert "Manual" in html
    assert "Enlace" in html


def test_una_linea_sin_marca_se_atribuye_al_bot(cliente, vault):
    """Lo guardado antes de que existiera el origen se lee, no se deja en blanco."""
    (vault / "Bandeja").mkdir(parents=True)
    (vault / "Bandeja" / "libros.md").write_text(
        "# Libros pendientes de leer\n\n- **Dune** — Frank Herbert · 2026-11-07\n",
        encoding="utf-8",
    )

    html = cliente.get("/modulo/captura").text

    assert "Dune" in html
    assert "Telegram" in html


# --- PRESERVE: lo que ya estaba sigue pintándose -----------------------------

def test_la_pantalla_sigue_ensenando_lo_que_ya_estaba(cliente, vault):
    """Las tres secciones de siempre, con el enlace abrible y el título de la nota."""
    (vault / "Bandeja" / "notas").mkdir(parents=True)
    (vault / "Bandeja" / "libros.md").write_text(
        "# Libros pendientes de leer\n\n- **Dune** — Frank Herbert · 2026-11-07\n",
        encoding="utf-8",
    )
    (vault / "Bandeja" / "para-leer.md").write_text(
        "# Para leer después\n\n- https://ejemplo.com/articulo — sobre RAG · 2026-11-07\n",
        encoding="utf-8",
    )
    (vault / "Bandeja" / "notas" / "una-idea.md").write_text(
        "---\ntipo: nota\nfuente: telegram\n---\n\n# Una idea\n\ncuerpo\n", encoding="utf-8"
    )

    html = cliente.get("/modulo/captura").text

    assert "Para leer después" in html
    assert '<a href="https://ejemplo.com/articulo"' in html
    assert "sobre RAG" in html
    assert "Libros pendientes" in html
    assert "Dune" in html
    assert "Frank Herbert" in html
    assert "Una idea" in html
    assert "una-idea.md" in html


def test_la_bandeja_vacia_lo_dice_y_ofrece_el_formulario(cliente):
    """Sin datos no hay cáscara: el vacío dice qué hacer y el formulario sigue ahí."""
    html = cliente.get("/modulo/captura").text

    assert "La bandeja está vacía" in html
    assert "/modulo/captura/anadir" in html


# --- El contrato del JSON ----------------------------------------------------

def test_api_bandeja_conserva_las_listas_de_texto(cliente, vault):
    """`libros` y `enlaces` eran listas de texto y lo siguen siendo."""
    (vault / "Bandeja").mkdir(parents=True)
    (vault / "Bandeja" / "libros.md").write_text(
        "# Libros pendientes de leer\n\n"
        "- **Dune** — Frank Herbert · 2026-11-07 · telegram\n",
        encoding="utf-8",
    )
    (vault / "Bandeja" / "para-leer.md").write_text(
        "# Para leer después\n\n"
        "- https://ejemplo.com/articulo — sobre RAG · 2026-11-07 · enlace\n",
        encoding="utf-8",
    )

    datos = cliente.get("/api/bandeja").json()

    assert datos["libros"] == ["**Dune** — Frank Herbert · 2026-11-07 · telegram"]
    assert datos["enlaces"] == [
        "https://ejemplo.com/articulo — sobre RAG · 2026-11-07 · enlace"
    ]
    assert datos["total"] == 2
    assert datos["notas"] == []
