"""Papers: el contrato, la fuente y el feed (T1, T2 y T3 de `odd/tasks/papers.md`).

Lo que se fija acá son las reglas del ADR 003 y de las specs:

  - **El contrato se cumple**: clasificación `internal`, tablas con prefijo
    `papers_` y `ruta_sin_llm`, porque el resumen necesita modelo (regla dura 7).
  - **Se puede borrar** (ADR 003, regla 1; S6): sin el módulo en el registro, la
    portada y otro módulo siguen abriendo, y la ruta de papers cae en el estado
    vacío con 200 en vez de en un 500.
  - **El vacío lleva motivo** (S5): una lista vacía sin razón es indistinguible
    de un módulo roto.
  - **El feed se recorre de uno en uno** (S2): una tarjeta por paper, el título
    es la puerta al paper y el abstract se pinta una sola vez.

Ningún test toca la red ni un LLM: la fuente se prueba con el transporte
inyectado y el único refresco que se prueba desde la pantalla es el que falla.
La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca.
"""

import json
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import nullcontext

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-papers-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from core.module import validar  # noqa: E402
from modules import registry  # noqa: E402
from modules.papers import service  # noqa: E402
from modules.papers.module import Papers  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def directorio_temporal():
    """El directorio temporal se borra al terminar el módulo."""
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    """Un cliente con una base recién creada: cada test arranca de cero."""
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()
    with TestClient(shell.app) as c:
        yield c


@pytest.fixture
def conn():
    """Una base en memoria con las tablas del módulo, recién creada."""
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, service.TABLAS)
    yield c
    c.close()


@pytest.fixture
def modulo(conn):
    """El módulo con una base en memoria.

    El feed se lee de la tabla, así que la prueba pasa por el mismo camino que la
    pantalla y no por un diccionario de mentira.
    """
    return Papers(lambda: nullcontext(conn))


def test_el_contrato_se_cumple():
    """`validar` no lanza y lo declarado es lo que el registro exige.

    `internal` y no `private`: el resumen manda el abstract a un proveedor
    externo (T4), así que el dato sale del equipo y `private` mentiría
    (ADR 002, regla 1). El nombre de cada tabla se lee del DDL en vez de buscar
    el prefijo en el texto: un `papers_` dentro de un comentario no es una tabla.
    """
    modulo = Papers(lambda: None)
    validar(modulo)

    assert modulo.clasificacion == "internal"
    assert modulo.necesita_llm is True
    assert modulo.ruta_sin_llm, "declara necesitar LLM y no dice qué queda sin él"

    nombres = re.findall(
        r"CREATE TABLE IF NOT EXISTS (\w+)", " ".join(modulo.tablas)
    )
    assert nombres, "un módulo sin tablas no guarda nada de lo que lee"
    for nombre in nombres:
        assert nombre.startswith("papers_")


def test_el_modulo_esta_registrado():
    """Una línea en `registry.py` y el módulo existe: es el único archivo que se toca."""
    assert "papers" in [m.nombre for m in registry.construir(lambda: None)]


def test_la_ruta_responde_con_el_titulo(cliente):
    """`/modulo/papers` abre, dice «Papers» y la barra lo marca como la actual."""
    respuesta = cliente.get("/modulo/papers")

    assert respuesta.status_code == 200
    assert "Papers" in respuesta.text
    assert 'aria-current="page"' in respuesta.text


def test_el_modulo_se_puede_borrar(cliente, monkeypatch):
    """ADR 003, regla 1 y S6: sin el módulo, el dashboard sigue entero.

    Se hace por el camino real —construir el registro y filtrar el módulo— y no
    leyendo `app.py`: lo que hay que probar es que el shell no lo necesita, no
    que el código tenga un `if`. Se reconstruye con el proveedor de conexión de
    la app, que es el que usan las demás pantallas, para que el test demuestre
    que el resto sigue sirviendo datos y no sólo que responde 200. La ruta del
    módulo ausente tiene que caer en `vacio.html` con 200, no en un 500.
    """
    sin_papers = [
        m for m in registry.construir(shell.conexion, shell.config)
        if m.nombre != "papers"
    ]
    monkeypatch.setattr(shell, "modulos", sin_papers)

    assert cliente.get("/").status_code == 200
    assert cliente.get("/modulo/clima").status_code == 200

    respuesta = cliente.get("/modulo/papers")
    assert respuesta.status_code == 200
    assert "Sin módulos activos" in respuesta.text


def test_el_feed_vacio_lleva_su_motivo(modulo):
    """S5: sin nada que enseñar se dice por qué, nunca una pantalla en blanco."""
    consultas = modulo.queries()

    assert consultas["feed"]() == []
    motivo = consultas["estado"]()
    assert isinstance(motivo, str)
    assert motivo.strip(), "el estado vacío tiene que traer su motivo"


# --- La fuente: arXiv (T2) ---------------------------------------------------
#
# Ningún test de esta sección sale a la red: el transporte se inyecta, igual que
# el `buscador` del Clima. La fixture es un Atom de verdad, recortado a dos
# entradas, con los saltos de línea duros que arXiv mete en el título y en el
# abstract —los que rompen el feed si no se colapsan.

ATOM = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>ArXiv Query: search_query=cat:cs.AI</title>
  <entry>
    <id>http://arxiv.org/abs/2401.01234v2</id>
    <published>2024-01-02T18:00:00Z</published>
    <title>Escalar
      el feed: un paper
      por vez</title>
    <summary>  Un resumen   con
      saltos de línea.</summary>
    <author><name>Ada Lovelace</name></author>
    <author><name>Alan Turing</name></author>
    <link href="http://arxiv.org/abs/2401.01234v2" rel="alternate" type="text/html"/>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2402.05678v1</id>
    <published>2024-02-09T12:00:00Z</published>
    <title>El segundo</title>
    <summary>Otro resumen.</summary>
    <author><name>Grace Hopper</name></author>
    <link href="http://arxiv.org/abs/2402.05678v1" rel="alternate" type="text/html"/>
  </entry>
</feed>
"""


def _cache(conn) -> list[tuple[int, str]]:
    """La caché como filas comparables: el id de cada paper y su `obtenido_en`."""
    return [
        (fila["id"], fila["obtenido_en"])
        for fila in conn.execute(
            "SELECT id, obtenido_en FROM papers_paper ORDER BY id"
        )
    ]


def _transporte(atom: str = ATOM, urls: list | None = None):
    """El transporte de pruebas: devuelve el Atom guardado y no abre un socket."""

    def traer(url, timeout=service.PLAZO):
        if urls is not None:
            urls.append(url)
        return atom

    return traer


def test_el_atom_se_parsea_con_titulo_y_autores():
    """El Atom de arXiv se convierte en papers con su id, su título y sus autores.

    Se pasa por `consultar` con el transporte inyectado: así el test prueba el
    mismo camino que el refresco —URL, transporte, parseo— sin tocar la red. El
    id pierde la versión (`v2`) porque `v1` y `v2` son el mismo paper y la clave
    natural `(fuente, id_externo)` tiene que verlos igual. El título y el
    abstract pierden los saltos de línea: arXiv los parte en líneas duras y sin
    colapsar la tarjeta muestra un título cortado a la mitad.
    """
    urls: list[str] = []

    resultado = service.consultar(transporte=_transporte(urls=urls))

    papers = resultado["papers"]
    assert len(papers) == 2
    assert resultado["motivo"] == "", "con papers no hay motivo de vacío"
    assert urls and urls[0].startswith(service.API), "la consulta va a la API de arXiv"

    primero = papers[0]
    assert primero["fuente"] == "arxiv"
    assert primero["id_externo"] == "arXiv:2401.01234"
    assert primero["titulo"] == "Escalar el feed: un paper por vez"
    assert primero["abstract"] == "Un resumen con saltos de línea."
    assert json.loads(primero["autores"]) == ["Ada Lovelace", "Alan Turing"]
    assert primero["url"] == "http://arxiv.org/abs/2401.01234v2"
    assert primero["publicado"] == "2024-01-02T18:00:00Z"


def test_guardar_dos_veces_no_duplica_ni_pierde_obtenido_en(conn):
    """La clave natural es `(fuente, id_externo)`: guardar dos veces es actualizar.

    `obtenido_en` es cuándo lo trajo este equipo la primera vez. Pisarlo en cada
    refresco convertiría la caché en un «todo es de ahora» y la fecha dejaría de
    decir nada.
    """
    papers = service.consultar(transporte=_transporte())["papers"]

    primero = service.guardar(conn, papers)
    antes = _cache(conn)

    segundo = service.guardar(conn, papers)
    despues = _cache(conn)

    assert primero["nuevos"] == 2
    assert segundo["nuevos"] == 0
    assert len(despues) == 2, "el segundo guardado no duplica filas"
    assert despues == antes, "ni reescribe el id ni el obtenido_en original"


def test_guardar_solo_agrega_el_paper_nuevo(conn):
    """Un segundo lote con un paper conocido y uno nuevo suma uno, no dos."""
    papers = service.consultar(transporte=_transporte())["papers"]
    service.guardar(conn, papers)

    nuevo = dict(papers[0], id_externo="arXiv:2403.99999", titulo="El que faltaba")
    resultado = service.guardar(conn, [papers[0], nuevo])

    assert resultado["nuevos"] == 1
    assert resultado["total"] == 3
    filas = conn.execute("SELECT id_externo FROM papers_paper ORDER BY id").fetchall()
    assert [fila["id_externo"] for fila in filas] == [
        "arXiv:2401.01234",
        "arXiv:2402.05678",
        "arXiv:2403.99999",
    ]


def test_sin_red_refrescar_devuelve_el_motivo_y_no_toca_la_cache(modulo):
    """S5: sin red el módulo no se rompe, dice por qué y no escribe nada.

    El transporte levanta como lo haría un plazo vencido. Ninguna excepción puede
    escapar del comando: la ruta que lo llame tiene que seguir respondiendo.
    """

    def transporte_roto(url, timeout=service.PLAZO):
        raise TimeoutError("arxiv no contesta")

    resultado = modulo.commands()["refrescar"](transporte=transporte_roto)

    assert resultado["ok"] is False
    assert resultado["motivo"].startswith("No se pudo consultar arXiv")
    assert resultado["recibidos"] == 0
    assert modulo.queries()["feed"]() == [], "un fallo de red no escribe en la caché"


def test_estado_calla_el_motivo_cuando_hay_papers(modulo, conn):
    """El estado vacío es el motivo del vacío; con papers, dice qué hay.

    T1 devolvía siempre el motivo del vacío y mentía en cuanto hubiera un paper:
    una pantalla llena explicando que no hay nada es peor que no explicar nada.
    """
    estado = modulo.queries()["estado"]
    assert estado() == service.MOTIVO_VACIO, "sin caché, el motivo del vacío"

    service.guardar(conn, service.consultar(transporte=_transporte())["papers"])

    despues = estado()
    assert despues != service.MOTIVO_VACIO, "con papers, el vacío ya no es la verdad"
    assert "2" in despues, "dice cuántos hay"
    assert "guardado" in despues


# --- El feed: tarjetas y el botón que las llena (T3) -------------------------
#
# Los papers se siembran con `guardar`, que es lo que hace el refresco de verdad:
# el feed se lee de la tabla, así que la pantalla se prueba contra el mismo camino
# que usa en producción y no contra un diccionario de mentira. Ningún test de esta
# sección abre un socket.


def _sembrar_cache() -> list[dict]:
    """Dos papers en la caché de la app, por `consultar` y `guardar`.

    Usa `shell.conexion()`, la misma que abre la ruta, para que el test lea la
    base que la pantalla va a leer. Devuelve los papers sembrados: sus títulos y
    su URL son lo que las tarjetas tienen que enseñar.
    """
    papers = service.consultar(transporte=_transporte())["papers"]
    with shell.conexion() as conn:
        service.guardar(conn, papers)
    return papers


def _cache_de_la_app() -> list[tuple[int, str]]:
    """La caché de la app como filas comparables: id y `obtenido_en`."""
    with shell.conexion() as conn:
        return _cache(conn)


def test_el_feed_pinta_una_tarjeta_por_paper(cliente):
    """S2: una tarjeta por paper guardado, y cada título a la vista.

    Dos papers en la caché son dos tarjetas, no una lista ni una tarjeta por
    tema: el feed es lo que quedó guardado, y su orden lo decide la consulta
    (el más nuevo primero).
    """
    papers = _sembrar_cache()

    respuesta = cliente.get("/modulo/papers")

    assert respuesta.status_code == 200
    assert respuesta.text.count('class="card feed-tarjeta"') == 2
    for paper in papers:
        assert paper["titulo"] in respuesta.text


def test_el_abstract_se_pinta_una_vez_y_el_titulo_lleva_al_paper(cliente):
    """La tarjeta enseña el abstract una vez y el título es la puerta al paper.

    El abstract se pinta una sola vez: dos copias del mismo texto en una tarjeta
    se leen como dos papers distintos. El enlace abre en otra pestaña y con
    `rel="noopener"`: el destino es un sitio de fuera y la pestaña nueva no
    tiene por qué poder tocar la de la app.
    """
    papers = _sembrar_cache()
    primero = papers[0]

    respuesta = cliente.get("/modulo/papers")

    assert respuesta.text.count(primero["abstract"]) == 1
    enlace = re.search(
        rf'<a[^>]*href="{re.escape(primero["url"])}"[^>]*>', respuesta.text
    )
    assert enlace, "el título no enlaza al paper"
    assert 'target="_blank"' in enlace.group(0)
    assert 'rel="noopener"' in enlace.group(0)


def test_el_feed_vacio_pinta_el_motivo_y_ninguna_tarjeta(cliente):
    """S5: sin papers la pantalla dice por qué, y no inventa una tarjeta vacía.

    El motivo es el del servicio, no una frase de la plantilla: la pantalla no
    puede decir una cosa y el módulo otra.
    """
    respuesta = cliente.get("/modulo/papers")

    assert 'class="vacio"' in respuesta.text
    assert service.MOTIVO_VACIO in respuesta.text
    assert "feed-tarjeta" not in respuesta.text


def test_el_refresco_sin_red_redirige_y_no_toca_la_cache(cliente, monkeypatch):
    """S5: un refresco que falla no es un 500, y no escribe en la caché.

    El transporte de verdad es el que levanta: se sustituye `urlopen`, que es la
    única salida a la red del módulo, así que el test recorre el camino real de
    `consultar` sin abrir un socket.

    El POST redirige con 303 —un refresco del navegador sobre el POST no puede
    volver a pedirle la lista a arXiv— y el motivo se lee en la pantalla
    siguiente, en vez de perderse en un traceback.
    """
    _sembrar_cache()
    antes = _cache_de_la_app()

    def urlopen_roto(*args, **kwargs):
        raise TimeoutError("arxiv no contesta")

    monkeypatch.setattr("urllib.request.urlopen", urlopen_roto)

    respuesta = cliente.post("/modulo/papers/refrescar", follow_redirects=False)

    assert respuesta.status_code == 303
    assert _cache_de_la_app() == antes, "un fallo de red no escribe en la caché"

    siguiente = cliente.get(respuesta.headers["location"])
    assert siguiente.status_code == 200
    assert "No se pudo consultar arXiv" in siguiente.text


def test_la_pantalla_no_lleva_script(cliente):
    """El feed es CSS: sin JavaScript, sin CDN y sin una segunda descarga.

    El recorrido de uno en uno lo hace `scroll-snap` (tokens.css) y el refresco
    es un `<form method="post">` normal, así que la pantalla no necesita un
    script para nada. Un `<script>` sería la primera excepción de la casa y
    tendría que justificarse aparte.
    """
    _sembrar_cache()

    respuesta = cliente.get("/modulo/papers")

    assert "<script" not in respuesta.text.lower()

