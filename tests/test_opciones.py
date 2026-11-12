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


# --- El orden de la portada y del menú (S6) ----------------------------------
#
# El usuario decide en qué orden se leen los bloques de la portada y los módulos
# de la barra, y cuáles no quiere ver. Se elige en esta pantalla, se guarda como
# el tema y se pinta en cada render; cada acción es un formulario que hace `POST`
# y redirige, sin una línea de JavaScript.

def _bloques(html: str) -> list[str]:
    """Los bloques de la rejilla, en el orden en que se pintan.

    Los seis son tarjetas de la rejilla, el del tiempo también: desde que dejó de
    ser una minisla con forma de móvil fuera de las columnas (S2 de
    `odd/tasks/portada-cielo.md`), entra en el orden configurable como cualquier
    otro. Se recorta el HTML en la rejilla para no contar la cabecera.
    """
    rejilla = re.search(r'<div class="portada(?:\s+portada-una)?">', html)
    assert rejilla, "la portada no tiene rejilla"
    return re.findall(
        r'<section class="[^"]*widget[^"]*" id="(portada-[a-z]+)"',
        html[rejilla.start():],
    )


def _menu(html: str) -> list[str]:
    """Los módulos de la barra lateral, en el orden en que se pintan."""
    barra = re.search(r'<nav class="nav-escritorio"[^>]*>(.*?)</nav>', html, re.S)
    assert barra, "la página no tiene la barra lateral de escritorio"
    return re.findall(r'<a href="/modulo/([a-z]+)"', barra.group(1))


def _filas(html: str, ruta: str) -> list[str]:
    """Las filas de una lista de orden, con los botones que ofrece cada una."""
    return [
        fila
        for fila in re.findall(r"<li[^>]*>(.*?)</li>", html, re.S)
        if f'action="{ruta}"' in fila
    ]


def _guardado(clave: str) -> str:
    """El valor que hay en la tabla de preferencias, sin pasar por el lector."""
    with shell.conexion() as conn:
        return pref.leer(conn, clave, "")


def _ordenar(cliente, accion: str, nombre: str, ruta: str = "/opciones/portada",
             campo: str = "bloque"):
    """Una acción de la pantalla: guarda y vuelve a las opciones."""
    return cliente.post(ruta, data={"accion": accion, campo: nombre},
                        follow_redirects=False)


def test_la_pantalla_ofrece_los_dos_ordenes(cliente):
    """S6: el control vive en Opciones, junto al tema y al acento."""
    html = _html(cliente, "/opciones")

    assert 'action="/opciones/portada"' in html
    assert 'action="/opciones/modulos"' in html
    for nombre in ("Ahora", "El tiempo", "Los próximos días", "Cartera",
                   "Notas sin organizar", "Pendiente de decidir"):
        assert nombre in html, f"la lista de bloques no nombra «{nombre}»"
    for modulo in shell.modulos:
        assert modulo.titulo in html, f"la lista de módulos no nombra «{modulo.titulo}»"


def test_el_primero_no_sube_y_el_ultimo_no_baja(cliente):
    """Un botón que no haría nada no se pinta: los extremos no tienen su control."""
    filas = _filas(_html(cliente, "/opciones"), "/opciones/portada")

    assert len(filas) == len(pref.BLOQUES_PORTADA)
    assert 'value="subir"' not in filas[0], "el primero ofrece subir y no puede"
    assert 'value="bajar"' in filas[0]
    assert 'value="bajar"' not in filas[-1], "el último ofrece bajar y no puede"
    assert 'value="subir"' in filas[-1]


def test_una_accion_guarda_redirige_y_ensena_el_resultado(cliente):
    """S6: la acción es un `POST` que guarda y redirige, como la apariencia."""
    r = _ordenar(cliente, "subir", "notas")

    assert r.status_code == 303, r.text
    assert r.headers["location"] == "/opciones"
    assert _guardado(pref.CLAVE_ORDEN_PORTADA) == (
        "ahora,clima,dias,notas,cartera,pendientes"
    )


def test_guardar_un_orden_cambia_el_orden_en_que_se_pinta_la_portada(cliente):
    """S6: lo guardado se lee en cada render y la portada lo respeta."""
    assert _bloques(_html(cliente)) == [
        "portada-ahora", "portada-clima",
        "portada-cartera", "portada-notas", "portada-pendientes",
    ]

    _ordenar(cliente, "subir", "notas")

    assert _bloques(_html(cliente)) == [
        "portada-ahora", "portada-clima", "portada-notas",
        "portada-cartera", "portada-pendientes",
    ]


def test_ocultar_un_bloque_lo_quita_y_se_puede_mostrar(cliente):
    """S6: ocultar quita el bloque de la portada y «mostrar» lo devuelve."""
    assert _ordenar(cliente, "ocultar", "clima").status_code == 303
    html = _html(cliente)

    assert "portada-clima" not in html
    assert "portada-cartera" in html, "ocultar uno no se lleva los demás"
    assert _guardado(pref.CLAVE_ORDEN_PORTADA) == (
        "ahora,-clima,dias,cartera,notas,pendientes"
    )

    assert _ordenar(cliente, "mostrar", "clima").status_code == 303
    assert _bloques(_html(cliente)) == [
        "portada-ahora", "portada-clima",
        "portada-cartera", "portada-notas", "portada-pendientes",
    ]


def test_un_bloque_oculto_ofrece_mostrar_y_no_ocultar(cliente):
    """La fila de un bloque oculto dice cómo volver a verlo."""
    _ordenar(cliente, "ocultar", "cartera")

    cartera = [
        fila for fila in _filas(_html(cliente, "/opciones"), "/opciones/portada")
        if 'value="cartera"' in fila
    ]

    assert len(cartera) == 1
    assert 'value="mostrar"' in cartera[0]
    assert 'value="ocultar"' not in cartera[0]


def test_el_menu_lateral_sigue_el_orden_guardado(cliente):
    """S6: la barra lateral se pinta en el orden elegido, sin perder ninguno."""
    antes = _menu(_html(cliente))
    assert antes[:2] == ["clima", "captura"]

    r = _ordenar(cliente, "bajar", "clima", ruta="/opciones/modulos",
                 campo="modulo")

    assert r.status_code == 303
    despues = _menu(_html(cliente))
    assert despues[:2] == ["captura", "clima"]
    assert sorted(despues) == sorted(antes), "el orden no pierde ni añade módulos"


def test_un_modulo_oculto_no_sale_en_el_menu(cliente):
    """Ocultar un módulo lo quita de la barra, no de la app."""
    _ordenar(cliente, "ocultar", "papers", ruta="/opciones/modulos", campo="modulo")

    assert "papers" not in _menu(_html(cliente))
    assert _html(cliente, "/modulo/papers").count("Papers") > 0, (
        "la pantalla del módulo sigue abriéndose"
    )


def test_un_nombre_desconocido_en_el_orden_guardado_se_ignora(cliente):
    """Una base vieja —un bloque que ya no existe— no puede romper la portada."""
    with shell.conexion() as conn:
        pref.escribir(conn, pref.CLAVE_ORDEN_PORTADA,
                      "notas,bloque-que-ya-no-existe,cartera")

    html = _html(cliente)

    assert _bloques(html) == [
        "portada-ahora", "portada-clima", "portada-notas",
        "portada-cartera", "portada-pendientes",
    ]


def test_un_bloque_que_no_esta_en_el_orden_aparece_al_final(cliente):
    """Un bloque nuevo —o una preferencia de antes— entra al final y visible."""
    with shell.conexion() as conn:
        pref.escribir(conn, pref.CLAVE_ORDEN_PORTADA, "pendientes")

    assert _bloques(_html(cliente)) == [
        "portada-ahora", "portada-clima", "portada-pendientes",
        "portada-cartera", "portada-notas",
    ]


def test_ocultar_todos_los_bloques_se_rechaza(cliente):
    """S6: una portada en blanco no se puede guardar, y lo dice."""
    for bloque in ("clima", "dias", "cartera", "notas", "pendientes"):
        assert _ordenar(cliente, "ocultar", bloque).status_code == 303
    guardado = _guardado(pref.CLAVE_ORDEN_PORTADA)
    assert _bloques(_html(cliente)) == ["portada-ahora"]

    r = _ordenar(cliente, "ocultar", "ahora")

    assert r.status_code == 200, "la acción imposible no redirige: se explica"
    assert "No se puede ocultar todo" in r.text
    assert _guardado(pref.CLAVE_ORDEN_PORTADA) == guardado, (
        "un rechazo no toca lo guardado"
    )
    assert _bloques(_html(cliente)) == ["portada-ahora"]


def test_si_una_columna_se_queda_sin_bloques_la_otra_ocupa_el_ancho(cliente):
    """Una columna vacía no deja un hueco de 300 px: la otra ocupa el ancho."""
    for bloque in ("cartera", "notas", "pendientes"):
        assert _ordenar(cliente, "ocultar", bloque).status_code == 303

    html = _html(cliente)

    assert _bloques(html) == ["portada-ahora", "portada-clima"]
    assert 'class="portada portada-una"' in html
    assert html.count('class="portada-columna"') == 1, (
        "la columna vacía se sigue pintando y deja el hueco"
    )


def test_un_bloque_que_no_existe_no_se_guarda_en_el_orden(cliente):
    """Escribir no es tolerante: se valida como el tema, con el motivo."""
    r = _ordenar(cliente, "ocultar", "inventado")

    assert r.status_code == 200
    assert "«inventado»" in r.text
    assert "no es un bloque de la portada" in r.text
    assert _guardado(pref.CLAVE_ORDEN_PORTADA) == ""


def test_una_accion_que_no_existe_no_se_guarda(cliente):
    """El formulario ofrece cuatro acciones; otra cosa es un error de la pantalla."""
    r = _ordenar(cliente, "borrar", "clima")

    assert r.status_code == 200
    assert "«borrar»" in r.text
    assert _guardado(pref.CLAVE_ORDEN_PORTADA) == ""
