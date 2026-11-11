"""La pantalla de opciones: el tema y el acento se eligen, se guardan y se pintan.

Dirección 03, «Vista previa» (`design/opciones/03-vista-previa.html`). La app es
cero-JS: elegir una opción es un `POST` que guarda y redirige, y el servidor
pinta el resultado. Lo que se prueba es lo que puede romperse en silencio: que
sin preferencia guardada el `<html>` salga como hoy —sin `data-theme`, para que
mande `prefers-color-scheme`—, que la elección sobreviva a cambiar de pantalla,
que un valor que no existe no se guarde y que cada preset de acento pase AA en
los dos temas, medido sobre el CSS de verdad y no sobre el número de un comentario.

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca.
"""

import os
import re
import shutil
import tempfile

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-opciones-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, preferencias as pref, router as rt  # noqa: E402
from modules import registry  # noqa: E402

CSS = (shell.UI / "static" / "tokens.css").read_text(encoding="utf-8")


@pytest.fixture(scope="module", autouse=True)
def directorio_temporal():
    """El directorio temporal se borra al terminar el módulo."""
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    """Un cliente con base nueva: cada test arranca sin ninguna preferencia."""
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()
    with TestClient(shell.app) as c:
        yield c


# --- Leer el CSS de verdad ----------------------------------------------------

def _bloque(selector: str) -> str:
    """El cuerpo de una regla de la hoja, desde su `{` hasta su `}`."""
    encontrado = re.search(re.escape(selector) + r"\s*\{(.*?)\}", CSS, re.S)
    assert encontrado, f"tokens.css no tiene el bloque {selector!r}"
    return encontrado.group(1)


def _token(cuerpo: str, nombre: str) -> str:
    encontrado = re.search(rf"{re.escape(nombre)}\s*:\s*(#[0-9A-Fa-f]{{6}})", cuerpo)
    assert encontrado, f"el bloque no define {nombre}"
    return encontrado.group(1)


def _lineal(canal: int) -> float:
    c = canal / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _luminancia(color: str) -> float:
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * _lineal(r) + 0.7152 * _lineal(g) + 0.0722 * _lineal(b)


def _contraste(uno: str, otro: str) -> float:
    a, b = _luminancia(uno), _luminancia(otro)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def _par(clave: str, tema: str) -> tuple[str, str]:
    """El par (acento, texto) que el navegador aplica a un preset en un tema."""
    if tema == "claro":
        cuerpo = _bloque(f'html[data-acento="{clave}"]')
    elif tema == "oscuro":
        cuerpo = _bloque(f'html[data-theme="dark"][data-acento="{clave}"]')
    else:  # el oscuro del sistema, sin `data-theme` en el `<html>`
        cuerpo = _bloque(f'html:not([data-theme="light"])[data-acento="{clave}"]')
    return _token(cuerpo, "--accent"), _token(cuerpo, "--texto-sobre-acento")


def _medida(valor: float) -> str:
    """El número como lo pinta la pantalla: dos decimales y coma decimal."""
    return f"{valor:.2f}".replace(".", ",") + ":1"


def _apertura(html: str) -> str:
    encontrado = re.search(r"<html[^>]*>", html)
    assert encontrado, "la página no tiene la etiqueta <html>"
    return encontrado.group(0)


def _html(cliente, ruta: str = "/") -> str:
    r = cliente.get(ruta)
    assert r.status_code == 200, r.text
    return r.text


def _marcado(html: str, nombre: str, valor: str) -> bool:
    """El radio de ese nombre y ese valor sale marcado."""
    patron = (
        rf'<input[^>]*name="{nombre}"[^>]*value="{valor}"[^>]*\bchecked\b'
    )
    return re.search(patron, html) is not None


# --- La pantalla y la navegación (S1) ----------------------------------------

def test_la_pantalla_de_opciones_se_abre_desde_la_navegacion(cliente):
    """S1: una pantalla accesible desde la navegación, no una URL a mano."""
    assert 'href="/opciones"' in _html(cliente)
    html = _html(cliente, "/opciones")
    assert "<h1>Opciones</h1>" in html
    assert "Apariencia" in html
    for valor in ("claro", "oscuro", "sistema"):
        assert re.search(
            rf'<input[^>]*type="radio"[^>]*name="tema"[^>]*value="{valor}"', html
        ), f"falta el radio de tema «{valor}»"


def test_la_pantalla_de_opciones_no_tiene_javascript(cliente):
    """S4: cero JavaScript. Elegir es un POST, no un `onchange`."""
    html = _html(cliente, "/opciones")
    assert "<script" not in html.lower()
    assert "onchange" not in html.lower()


# --- El tema (S2) -------------------------------------------------------------

def test_sin_preferencia_guardada_el_html_sale_como_hoy(cliente):
    """Sin fila, el tema lo decide `prefers-color-scheme`: no hay `data-theme`."""
    apertura = _apertura(_html(cliente))
    assert "data-theme" not in apertura
    assert 'data-acento="actual"' in apertura
    html = _html(cliente, "/opciones")
    assert _marcado(html, "tema", "sistema")
    assert _marcado(html, "acento", "actual")


def test_elegir_oscuro_guarda_redirige_y_pinta_el_atributo(cliente):
    """S2 y S4: el POST guarda y redirige; el servidor pinta el resultado."""
    r = cliente.post(
        "/opciones/apariencia", data={"tema": "oscuro"}, follow_redirects=False
    )
    assert r.status_code == 303, r.text
    assert r.headers["location"] == "/opciones"

    assert _marcado(_html(cliente, "/opciones"), "tema", "oscuro")
    assert 'data-theme="dark"' in _apertura(_html(cliente))


def test_el_tema_elegido_se_lee_en_otra_pantalla(cliente):
    """La elección es una preferencia de servidor: viaja entre pantallas."""
    cliente.post("/opciones/apariencia", data={"tema": "claro"})
    for ruta in ("/", "/modulo/lector"):
        assert 'data-theme="light"' in _apertura(_html(cliente, ruta)), ruta


def test_elegir_sistema_quita_el_atributo(cliente):
    """Con «sistema» no se pone atributo: manda `prefers-color-scheme`."""
    cliente.post("/opciones/apariencia", data={"tema": "oscuro"})
    assert 'data-theme="dark"' in _apertura(_html(cliente))

    cliente.post("/opciones/apariencia", data={"tema": "sistema"})
    assert "data-theme" not in _apertura(_html(cliente))


def test_un_tema_que_no_existe_no_se_guarda(cliente):
    """Un valor inventado se rechaza en la pantalla y no toca lo guardado."""
    cliente.post("/opciones/apariencia", data={"tema": "oscuro"})
    r = cliente.post("/opciones/apariencia", data={"tema": "morado"})
    assert r.status_code == 200
    assert "«morado»" in r.text
    assert "claro, oscuro o sistema" in r.text
    assert 'data-theme="dark"' in _apertura(_html(cliente))


# --- El acento (S3) -----------------------------------------------------------

def test_el_acento_elegido_se_guarda_y_sale_en_el_html(cliente):
    r = cliente.post(
        "/opciones/apariencia", data={"acento": "grafito"}, follow_redirects=False
    )
    assert r.status_code == 303, r.text
    assert r.headers["location"] == "/opciones"
    assert 'data-acento="grafito"' in _apertura(_html(cliente))
    assert _marcado(_html(cliente, "/opciones"), "acento", "grafito")


def test_un_acento_que_no_es_preset_no_se_guarda(cliente):
    r = cliente.post("/opciones/apariencia", data={"acento": "fucsia"})
    assert r.status_code == 200
    assert "«fucsia»" in r.text
    assert 'data-acento="actual"' in _apertura(_html(cliente))


# --- Los ocho presets medidos (S3) -------------------------------------------

@pytest.mark.parametrize("clave", [p["clave"] for p in pref.PRESETS])
def test_el_preset_pasa_aa_en_los_dos_temas(clave):
    """AA pide 4,5:1 para texto normal, medido sobre los valores del CSS.

    Cada preset trae su propio color de texto porque el que pasa depende del
    fondo: el blanco sobre el azul actual da 4,02:1 y el negro 5,23:1.
    """
    for tema in ("claro", "oscuro"):
        acento, texto = _par(clave, tema)
        medido = _contraste(texto, acento)
        assert medido >= 4.5, (
            f"el preset «{clave}» en {tema}: {texto} sobre {acento} da "
            f"{medido:.2f}:1, por debajo del 4,5:1 de AA"
        )


def test_el_oscuro_del_sistema_y_el_oscuro_elegido_dan_el_mismo_par():
    """Dos caminos al tema oscuro (`data-theme` y `prefers-color-scheme`) que no
    pueden dar colores distintos, o el acento cambiaría al elegir el tema."""
    for preset in pref.PRESETS:
        assert _par(preset["clave"], "oscuro") == _par(preset["clave"], "sistema")


def test_el_css_y_la_tabla_de_presets_coinciden():
    """La pantalla imprime el número de la tabla; el CSS aplica el del bloque.

    Dos fuentes del mismo dato sólo valen si un test las ata: si alguien cambia
    un color en `tokens.css` y no en la tabla —o al revés—, el contraste que se
    enseña deja de ser el que se ve.
    """
    for preset in pref.PRESETS:
        claro, texto_claro = _par(preset["clave"], "claro")
        oscuro, texto_oscuro = _par(preset["clave"], "oscuro")
        assert (claro, texto_claro) == (preset["claro"], preset["texto_claro"])
        assert (oscuro, texto_oscuro) == (preset["oscuro"], preset["texto_oscuro"])


def test_la_pantalla_ensena_el_contraste_medido_de_cada_preset(cliente):
    """S3: el contraste va a la vista junto a cada muestra, y es el medido."""
    html = _html(cliente, "/opciones")
    for preset in pref.PRESETS:
        for tema in ("claro", "oscuro"):
            acento, texto = _par(preset["clave"], tema)
            assert _medida(_contraste(texto, acento)) in html, (
                f"la pantalla no enseña el contraste del preset "
                f"«{preset['clave']}» en {tema}"
            )
        assert preset["nombre"] in html


def test_la_muestra_ensena_el_color_y_el_texto_que_va_encima(cliente):
    """La muestra no es un adorno: lleva el par que el preset declara."""
    html = _html(cliente, "/opciones")
    for preset in pref.PRESETS:
        assert (
            f'--muestra-claro: {preset["claro"]}; '
            f'--muestra-oscuro: {preset["oscuro"]}; '
            f'--texto-muestra-claro: {preset["texto_claro"]}; '
            f'--texto-muestra-oscuro: {preset["texto_oscuro"]}'
        ) in html, f"la muestra del preset «{preset['clave']}» no lleva su par"


def test_el_tema_elegido_llega_a_la_hoja_con_el_nombre_que_entiende(cliente):
    """Elegir tema en Opciones tiene que cambiar algo, y durante un tiempo no lo hizo.

    La preferencia se guarda en castellano («claro», «oscuro») y la hoja de
    estilos pregunta por `light` y `dark`. El `<html>` salía con
    `data-theme="claro"`, ninguna regla lo reconocía y mandaba siempre el tema
    del sistema: en un Windows en oscuro, elegir «claro» no hacía nada.
    """
    for guardado, en_la_hoja in (("claro", "light"), ("oscuro", "dark")):
        cliente.post("/opciones/apariencia", data={"tema": guardado})
        html = cliente.get("/").text
        assert f'data-theme="{en_la_hoja}"' in html, (
            f"con el tema «{guardado}» el <html> no lleva data-theme=\"{en_la_hoja}\": "
            "la hoja de estilos no lo reconoce y manda el del sistema"
        )

    cliente.post("/opciones/apariencia", data={"tema": "sistema"})
    assert "data-theme" not in cliente.get("/").text, (
        "con «sistema» no se pone data-theme a propósito: ahí decide el navegador"
    )
