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
  - **El resumen son tres lecturas guardadas** (S3): una fila por `(paper,
    nivel)`, regenerar un nivel reemplaza sólo ése, y la llamada deja su fila en
    `router_tool_call_log` con la clasificación `internal` del módulo (ADR 002,
    regla 5).
  - **La nota vive en la carpeta del módulo** (S4): el resumen se guarda como
    una nota más del vault, dentro de `Papers/`, con el nombre derivado del id
    del paper, y nada más del vault se toca (regla dura 3).

Ningún test toca la red ni un LLM: la fuente se prueba con el transporte
inyectado, el resumen con un router doble o con el router de verdad y un
transporte de mentira, y el único refresco que se prueba desde la pantalla es el
que falla.
La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca. El vault también:
la nota (T5) se prueba contra un directorio temporal, nunca contra el vault del
usuario.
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


# --- El resumen (T4) ---------------------------------------------------------
#
# Ningún test de esta sección llama a un proveedor. Cuando lo que se prueba es el
# comportamiento del módulo, el router se sustituye por un doble con guion. Cuando
# lo que se prueba es el registro (ADR 002, regla 5), se usa el router de verdad
# con un transporte de mentira: así lo que se afirma es que papers declara
# `internal` y que la llamada deja su fila, no que un doble se acuerde de haber
# sido llamado.

# La configuración del router para los tests: la misma forma que `providers.yaml`
# y una clave literal. Ningún test lee `.env` ni usa una clave real, que es la
# condición de la suite de fuga del ADR 002.
_ENTORNO = {"MISTRAL_API_KEY": "clave-de-mentira"}


def _configuracion() -> rt.ConfiguracionRouter:
    """Los dos locales y Mistral, con la forma de `providers.yaml`.

    Los locales no declaran `region_procesador`, así que `internal` no puede ir a
    ellos (ADR 002, regla 3): el único destino posible es Mistral. Eso es
    justamente lo que afirma el test del registro.
    """
    return rt.cargar_configuracion(
        {
            "preferencia_local": ["local-pc"],
            "proveedores": [
                {
                    "nombre": "local-pc",
                    "tipo": "llama_server",
                    "procesador": "local_pc",
                    "endpoint": "http://victoria-pc.local:8080",
                    "admite": ["private", "internal", "public"],
                    "modelos": {"grande": "/models/grande.gguf"},
                },
                {
                    "nombre": "mistral",
                    "tipo": "api_externa",
                    "procesador": "mistral_ai",
                    "region_procesador": "ue",
                    "endpoint": "eu",
                    "clave_env": "MISTRAL_API_KEY",
                    "admite": ["internal", "public"],
                    "modelos": ["mistral-large-latest"],
                },
            ],
        }
    )


class _TransporteFalso:
    """El transporte del router: contesta lo que se le dio y no abre un socket."""

    def __init__(self, texto: str = "Una síntesis del paper.", error=None) -> None:
        self.texto = texto
        self.error = error
        self.peticiones: list = []

    def salud(self, url: str, timeout: float, clave) -> bool:
        return False  # ningún local: `internal` no va a uno

    def completar(self, solicitud):
        self.peticiones.append(solicitud)
        if self.error is not None:
            raise self.error
        return {
            "choices": [{"message": {"content": self.texto}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 40},
        }


def _router_real(conn, *, transporte=None, configuracion=None):
    """El router de verdad, con el registro en `conn` y un transporte de mentira."""
    return rt.Router(
        configuracion if configuracion is not None else _configuracion(),
        conn=conn,
        transporte=transporte if transporte is not None else _TransporteFalso(),
        entorno=_ENTORNO,
    )


class RouterFalso:
    """Un router con guion: devuelve lo que se le dio, en orden, y se acuerda.

    Si el guion se acaba, revienta: una llamada de más es un fallo de la pantalla,
    no algo que el doble deba tapar. `peticiones` es lo que permite afirmar qué se
    declaró y qué se mandó.
    """

    def __init__(self, guion: list):
        self.guion = list(guion)
        self.peticiones: list = []

    def enviar(self, peticion, *, escalado=None):
        self.peticiones.append(peticion)
        if not self.guion:
            raise AssertionError(f"llamada de más al router: van {len(self.peticiones)}")
        return self.guion.pop(0)


def sintesis(texto: str, modelo: str = "mistral-large-latest") -> rt.Resultado:
    """Un resultado bueno del router, con el modelo que escribió la síntesis."""
    return rt.Resultado(
        ok=True,
        respuesta=texto,
        uso=rt.Uso(prompt_tokens=120, completion_tokens=40),
        proveedor="mistral",
        modelo=modelo,
        clasificacion=service.CLASIFICACION_RESUMEN,
    )


def _papers_guardados() -> list[dict]:
    """Los papers de la caché de la app, con su id: es lo que el POST manda."""
    with shell.conexion() as conn:
        return service.leer_feed(conn)


def _filas_resumen() -> list[sqlite3.Row]:
    """Las filas de `papers_resumen` de la base de la app."""
    with shell.conexion() as conn:
        return conn.execute("SELECT * FROM papers_resumen ORDER BY id").fetchall()


def _resumir(cliente, paper_id: int, nivel: str = ""):
    """El POST de «Pedir <nivel>», sin seguir el redirect para poder mirarlo.

    Sin nivel el formulario manda sólo el id, como el de antes de los niveles: el
    servicio lo lee como básico, y así el test del formulario viejo sigue
    cubriendo el camino de verdad.
    """
    datos = {"paper_id": paper_id}
    if nivel:
        datos["nivel"] = nivel
    return cliente.post(
        "/modulo/papers/resumir",
        data=datos,
        follow_redirects=False,
    )


# Una tarjeta del feed. Las tarjetas no llevan `article` adentro, así que el corte
# es seguro y no hace falta un parser de HTML en el test.
_TARJETA = re.compile(r'(<article class="card feed-tarjeta">.*?</article>)', re.S)


def _tarjeta_de(html: str, titulo: str) -> str:
    """La tarjeta de un paper, para afirmar sobre ella y no sobre la página."""
    for tarjeta in _TARJETA.findall(html):
        if titulo in tarjeta:
            return tarjeta
    raise AssertionError(f"no hay ninguna tarjeta para «{titulo}»")


def test_resumir_guarda_una_fila_y_la_tarjeta_lo_muestra(cliente, monkeypatch):
    """S3: una lectura se guarda con su nivel y su modelo, y la tarjeta la enseña.

    El POST redirige con 303 —como el refresco— y la lectura se lee en la
    tarjeta, que es donde vive: la URL sólo lleva quién la escribió, no el
    párrafo. La tarjeta deja de ofrecer el nivel que ya tiene y sigue ofreciendo
    los otros dos, que es lo que distingue tres lecturas de un solo resumen.
    """
    _sembrar_cache()
    primero = _papers_guardados()[0]
    texto = "El paper propone un feed de un paper por vez y mide su efecto."
    monkeypatch.setattr(
        service, "_router_por_defecto", lambda conn=None: RouterFalso([sintesis(texto)])
    )

    respuesta = _resumir(cliente, primero["id"])

    assert respuesta.status_code == 303
    filas = _filas_resumen()
    assert len(filas) == 1, "una lectura es una fila"
    assert filas[0]["paper_id"] == primero["id"]
    assert filas[0]["nivel"] == "basico", "sin nivel en el formulario, el básico"
    assert filas[0]["texto"] == texto
    assert filas[0]["modelo"] == "mistral-large-latest"

    pantalla = cliente.get(respuesta.headers["location"])
    assert pantalla.status_code == 200
    tarjeta = _tarjeta_de(pantalla.text, primero["titulo"])
    assert texto in tarjeta, "la lectura se lee en su tarjeta"
    assert primero["abstract"] in tarjeta, "y el abstract sigue ahí, no lo reemplaza"
    assert "Básico" in tarjeta, "la lectura lleva el nombre de su nivel"
    assert 'name="nivel" value="basico"' not in tarjeta, "ya no ofrece el básico"
    assert 'name="nivel" value="avanzado"' in tarjeta, "y sí ofrece el avanzado"
    assert 'name="nivel" value="experto"' in tarjeta, "y el experto"

    otra = _papers_guardados()[1]
    assert 'action="/modulo/papers/resumir"' in _tarjeta_de(pantalla.text, otra["titulo"])


def test_resumir_dos_veces_deja_una_fila_y_gana_el_segundo(cliente, monkeypatch):
    """`UNIQUE (paper_id, nivel)`: regenerar un nivel reemplaza, no acumula dos.

    Dos lecturas del mismo nivel son dos versiones del mismo texto, y guardar las
    dos dejaría a la tarjeta eligiendo cuál enseñar. La segunda pisa a la primera
    y `modelo` dice quién escribió la que se lee.
    """
    _sembrar_cache()
    primero = _papers_guardados()[0]
    router = RouterFalso(
        [
            sintesis("La primera lectura del paper."),
            sintesis("La segunda lectura, con otro modelo.", modelo="zai-glm-5-3-flash"),
        ]
    )
    monkeypatch.setattr(service, "_router_por_defecto", lambda conn=None: router)

    _resumir(cliente, primero["id"])
    respuesta = _resumir(cliente, primero["id"])

    filas = _filas_resumen()
    assert len(filas) == 1, "resumir dos veces no duplica la fila"
    assert filas[0]["texto"] == "La segunda lectura, con otro modelo."
    assert filas[0]["modelo"] == "zai-glm-5-3-flash"

    pantalla = cliente.get(respuesta.headers["location"])
    assert "La segunda lectura, con otro modelo." in pantalla.text
    assert "La primera lectura del paper." not in pantalla.text, "la vieja se fue"


def test_un_fallo_del_proveedor_devuelve_el_motivo_y_no_escribe(cliente, monkeypatch):
    """Un proveedor caído no es un 500 ni un resumen inventado.

    Se usa el router de verdad con un transporte que levanta, que es lo que pasa
    cuando la API no contesta: el router devuelve el motivo, el módulo lo cuenta
    y `papers_resumen` se queda sin fila. La tarjeta vuelve a ofrecer el botón,
    así que el fallo no deja el paper a medias.
    """
    _sembrar_cache()
    primero = _papers_guardados()[0]
    transporte = _TransporteFalso(error=TimeoutError("la API no contesta"))
    monkeypatch.setattr(
        service,
        "_router_por_defecto",
        lambda conn=None: _router_real(conn, transporte=transporte),
    )

    respuesta = _resumir(cliente, primero["id"])

    assert respuesta.status_code == 303, "un fallo del proveedor no es un 500"
    assert _filas_resumen() == [], "sin síntesis no hay fila que enseñar"

    pantalla = cliente.get(respuesta.headers["location"])
    assert pantalla.status_code == 200
    assert "No se pudo resumir" in pantalla.text
    assert "TimeoutError" in pantalla.text, "el motivo dice qué falló"
    assert 'action="/modulo/papers/resumir"' in pantalla.text, "se puede reintentar"


def test_la_llamada_queda_registrada_con_la_clasificacion_del_modulo(cliente, monkeypatch):
    """ADR 002, regla 5: el abstract sale del equipo y deja su fila.

    Es lo que hace auditable una salida de datos: a quién fue, con qué
    clasificación, el hash del payload —nunca el texto— y cómo salió. Se usa el
    router de verdad con un transporte de mentira, así que lo que se prueba es
    que papers declara `internal` (y no `public` para que pase) y que el registro
    se escribe en la misma llamada, no en otra.
    """
    _sembrar_cache()
    primero = _papers_guardados()[0]
    monkeypatch.setattr(
        service, "_router_por_defecto", lambda conn=None: _router_real(conn)
    )

    respuesta = _resumir(cliente, primero["id"])

    assert respuesta.status_code == 303
    with shell.conexion() as conn:
        filas = conn.execute(
            "SELECT * FROM router_tool_call_log ORDER BY id"
        ).fetchall()
    assert len(filas) == 1, "una llamada, una fila"
    fila = dict(filas[0])
    assert fila["clasificacion"] == "internal", "el nivel declarado en el origen"
    assert fila["resultado"] == "ok"
    assert fila["proveedor"] == "mistral", "internal sólo va a un procesador de la UE"
    assert fila["hash_payload"], "el payload se registra como hash"
    assert primero["abstract"] not in str(fila), "el payload no se guarda en claro"


def test_sin_llm_el_feed_sigue_pintando_las_tarjetas(cliente, monkeypatch):
    """Regla dura 7: sin modelo el feed sigue, y sólo falta la síntesis.

    Es la promesa de `ruta_sin_llm`. Con el router sin proveedores configurados
    —que es lo que hay en un equipo sin modelo— el feed lista los papers y el
    botón contesta con el motivo, en la misma pantalla. Ni un 500 ni una tarjeta
    que desaparece.
    """
    papers = _sembrar_cache()
    sin_proveedores = rt.cargar_configuracion({})
    monkeypatch.setattr(
        service,
        "_router_por_defecto",
        lambda conn=None: _router_real(conn, configuracion=sin_proveedores),
    )

    feed = cliente.get("/modulo/papers")
    assert feed.status_code == 200
    assert feed.text.count('class="card feed-tarjeta"') == 2
    for paper in papers:
        assert paper["titulo"] in feed.text

    respuesta = _resumir(cliente, _papers_guardados()[0]["id"])
    assert respuesta.status_code == 303
    assert _filas_resumen() == []

    pantalla = cliente.get(respuesta.headers["location"])
    assert pantalla.status_code == 200
    assert "No se pudo resumir" in pantalla.text
    assert "no hay proveedores configurados" in pantalla.text
    assert pantalla.text.count('class="card feed-tarjeta"') == 2, "el feed sigue"


# --- Las tres lecturas: básico, avanzado y experto ---------------------------
#
# El usuario pidió tres niveles y no un párrafo denso: básico para alguien de
# fuera, avanzado para alguien con base y experto para cuando el paper importa de
# verdad. Lo que se fija acá es que cada nivel es su propia fila y su propio
# pedido, que regenerar uno no toca los otros, que la base vieja se migra en el
# sitio y que un fallo en un nivel no se lleva por delante los demás. Ningún test
# llama a un proveedor: el router se sustituye por un doble con guion.


class _RouterQueFallaEnExperto:
    """Un router doble que contesta dos niveles y falla en el tercero.

    El nivel se reconoce por la pregunta, que es lo único que distingue un pedido
    de otro: así el test prueba que cada nivel lleva su propio pedido y no que el
    doble se acuerde del orden.
    """

    def __init__(self) -> None:
        self.peticiones: list = []

    def enviar(self, peticion, *, escalado=None):
        self.peticiones.append(peticion)
        if "lectura experta" in peticion.pregunta:
            return rt.Resultado(ok=False, error="el proveedor no contesta")
        if "lectura básica" in peticion.pregunta:
            return sintesis("La lectura básica.")
        return sintesis("La lectura avanzada.")


def test_pedir_un_nivel_guarda_esa_fila_y_la_tarjeta_la_ensena(cliente, monkeypatch):
    """Pedir el avanzado guarda una fila de ese nivel y la tarjeta la muestra.

    El nivel viaja en el formulario y se guarda con la fila: la tarjeta enseña la
    lectura bajo su nombre y sigue ofreciendo el básico y el experto, que son las
    que faltan.
    """
    _sembrar_cache()
    primero = _papers_guardados()[0]
    texto = "El método: un feed de un paper por vez, medido sobre dos semanas."
    monkeypatch.setattr(
        service, "_router_por_defecto", lambda conn=None: RouterFalso([sintesis(texto)])
    )

    respuesta = _resumir(cliente, primero["id"], "avanzado")

    assert respuesta.status_code == 303
    filas = _filas_resumen()
    assert len(filas) == 1, "un nivel pedido es una fila"
    assert filas[0]["paper_id"] == primero["id"]
    assert filas[0]["nivel"] == "avanzado"
    assert filas[0]["texto"] == texto

    pantalla = cliente.get(respuesta.headers["location"])
    tarjeta = _tarjeta_de(pantalla.text, primero["titulo"])
    assert texto in tarjeta
    assert "Avanzado" in tarjeta, "la lectura lleva el nombre de su nivel"
    assert "Pedir básico" in tarjeta
    assert "Pedir experto" in tarjeta


def test_pedir_los_tres_niveles_guarda_tres_filas_y_la_tarjeta_las_ensena(
    cliente, monkeypatch
):
    """Los tres niveles son tres filas del mismo paper y la tarjeta enseña las tres.

    Es la diferencia con un solo resumen: la base guarda una fila por
    `(paper, nivel)` y la tarjeta las pinta juntas, cada una con su nombre, sin
    que una tape a la otra.
    """
    _sembrar_cache()
    primero = _papers_guardados()[0]
    textos = {
        "basico": "Para alguien de fuera: el problema y la propuesta.",
        "avanzado": "Para alguien con base: el método y los resultados.",
        "experto": "Para cuando te apasiona: los límites y lo que no demuestra.",
    }
    router = RouterFalso([sintesis(texto) for texto in textos.values()])
    monkeypatch.setattr(service, "_router_por_defecto", lambda conn=None: router)

    for nivel in textos:
        assert _resumir(cliente, primero["id"], nivel).status_code == 303

    filas = _filas_resumen()
    assert len(filas) == 3, "tres niveles son tres filas, no una"
    assert {fila["nivel"] for fila in filas} == set(textos)
    assert {fila["texto"] for fila in filas} == set(textos.values())
    assert len({fila["paper_id"] for fila in filas}) == 1, "las tres son del mismo paper"

    pantalla = cliente.get("/modulo/papers")
    tarjeta = _tarjeta_de(pantalla.text, primero["titulo"])
    for nivel in service.NIVELES:
        assert nivel["nombre"] in tarjeta
    for texto in textos.values():
        assert texto in tarjeta
    assert 'action="/modulo/papers/resumir"' not in tarjeta, "ya no falta ningún nivel"


def test_regenerar_un_nivel_reemplaza_solo_esa_fila(cliente, monkeypatch):
    """Regenerar el básico reemplaza el básico y no toca el avanzado ni el experto.

    Es la propiedad que hace útiles a los tres niveles: son lecturas distintas y
    no tres versiones de la misma, así que volver a pedir una no puede borrar las
    otras dos.
    """
    _sembrar_cache()
    primero = _papers_guardados()[0]
    router = RouterFalso(
        [
            sintesis("Básico uno."),
            sintesis("Avanzado uno."),
            sintesis("Experto uno."),
            sintesis("Básico dos."),
        ]
    )
    monkeypatch.setattr(service, "_router_por_defecto", lambda conn=None: router)

    for nivel in ("basico", "avanzado", "experto"):
        _resumir(cliente, primero["id"], nivel)
    respuesta = _resumir(cliente, primero["id"], "basico")

    assert respuesta.status_code == 303
    filas = {fila["nivel"]: fila["texto"] for fila in _filas_resumen()}
    assert filas == {
        "basico": "Básico dos.",
        "avanzado": "Avanzado uno.",
        "experto": "Experto uno.",
    }

    pantalla = cliente.get(respuesta.headers["location"])
    tarjeta = _tarjeta_de(pantalla.text, primero["titulo"])
    assert "Básico dos." in tarjeta
    assert "Básico uno." not in tarjeta, "la versión vieja del nivel se fue"
    assert "Avanzado uno." in tarjeta, "el otro nivel sigue intacto"
    assert "Experto uno." in tarjeta


# La forma vieja de la tabla, escrita a mano: un resumen por paper y sin columna
# `nivel`. Es la base que el usuario ya tiene en su equipo, y la migración tiene
# que llevarla a la nueva sin perder la fila.
_DDL_VIEJO = """
CREATE TABLE papers_paper (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    fuente      TEXT NOT NULL,
    id_externo  TEXT NOT NULL,
    titulo      TEXT NOT NULL,
    abstract    TEXT NOT NULL DEFAULT '',
    autores     TEXT NOT NULL DEFAULT '',
    publicado   TEXT NOT NULL,
    url         TEXT NOT NULL,
    obtenido_en TEXT NOT NULL
);
CREATE UNIQUE INDEX papers_paper_fuente ON papers_paper (fuente, id_externo);
CREATE TABLE papers_resumen (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id INTEGER NOT NULL REFERENCES papers_paper (id) ON DELETE CASCADE,
    texto    TEXT NOT NULL,
    modelo   TEXT NOT NULL,
    creado   TEXT NOT NULL
);
CREATE UNIQUE INDEX papers_resumen_paper ON papers_resumen (paper_id);
"""


def test_la_migracion_lleva_una_base_vieja_a_tres_niveles(tmp_path):
    """Una base con un solo resumen se migra en el sitio, conserva su fila y sigue.

    `CREATE TABLE IF NOT EXISTS` no toca una tabla que ya existe, así que la base
    del usuario se quedaría sin `nivel`. La migración añade la columna, cae el
    índice que sólo dejaba un resumen por paper y crea el de `(paper_id, nivel)`.
    La fila que ya estaba pasa a ser el básico —que es el pedido con el que se
    escribió— y el módulo sigue funcionando después, incluso corrida dos veces.
    """
    conn = sqlite3.connect(tmp_path / "vieja.db")
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(_DDL_VIEJO)
        conn.execute(
            "INSERT INTO papers_paper (fuente, id_externo, titulo, abstract, "
            "autores, publicado, url, obtenido_en) VALUES (?,?,?,?,?,?,?,?)",
            (
                "arxiv",
                "arXiv:2405.00001",
                "El paper de antes",
                "Un abstract cualquiera.",
                json.dumps(["Ada Lovelace"]),
                "2024-05-01T00:00:00Z",
                "http://arxiv.org/abs/2405.00001",
                "2024-05-02T00:00:00+00:00",
            ),
        )
        conn.execute(
            "INSERT INTO papers_resumen (paper_id, texto, modelo, creado) "
            "VALUES (1, 'La lectura vieja.', 'mistral-large-latest', "
            "'2024-05-02T00:00:00+00:00')"
        )
        # El DDL nuevo se aplica como en el arranque: no toca la tabla vieja.
        db.inicializar(conn, service.TABLAS)

        modulo = Papers(lambda: nullcontext(conn))
        tarjetas = modulo.queries()["tarjetas"]()

        assert len(tarjetas) == 1
        assert tarjetas[0]["resumenes"]["basico"]["texto"] == "La lectura vieja."
        columnas = {
            fila[1] for fila in conn.execute("PRAGMA table_info(papers_resumen)")
        }
        assert "nivel" in columnas
        indices = {
            fila[1] for fila in conn.execute("PRAGMA index_list(papers_resumen)")
        }
        assert "papers_resumen_paper" not in indices, "el índice de uno por paper se fue"
        assert "papers_resumen_paper_nivel" in indices

        # Y el módulo sigue funcionando: se puede pedir otro nivel.
        resultado = modulo.commands()["resumir"](
            1, nivel="avanzado", router=RouterFalso([sintesis("La lectura nueva.")])
        )
        assert resultado["ok"] is True
        filas = conn.execute(
            "SELECT nivel, texto FROM papers_resumen ORDER BY id"
        ).fetchall()
        assert [(fila["nivel"], fila["texto"]) for fila in filas] == [
            ("basico", "La lectura vieja."),
            ("avanzado", "La lectura nueva."),
        ]

        # Correrla otra vez no falla ni pierde nada.
        service._asegurar_niveles(conn)
        service._asegurar_niveles(conn)
        assert conn.execute("SELECT COUNT(*) FROM papers_resumen").fetchone()[0] == 2
    finally:
        conn.close()


def test_un_fallo_en_un_nivel_deja_intactos_los_otros_dos(cliente, monkeypatch):
    """Un proveedor caído en el experto no borra el básico ni el avanzado.

    El fallo vuelve como motivo en la pantalla —con el nivel que falló— y las dos
    lecturas que ya estaban siguen en su tarjeta. Sin texto no se escribe nada,
    así que el experto se puede reintentar sin dejar una fila a medias.
    """
    _sembrar_cache()
    primero = _papers_guardados()[0]
    monkeypatch.setattr(
        service, "_router_por_defecto", lambda conn=None: _RouterQueFallaEnExperto()
    )

    _resumir(cliente, primero["id"], "basico")
    _resumir(cliente, primero["id"], "avanzado")
    respuesta = _resumir(cliente, primero["id"], "experto")

    assert respuesta.status_code == 303, "un fallo del proveedor no es un 500"
    filas = {fila["nivel"]: fila["texto"] for fila in _filas_resumen()}
    assert filas == {
        "basico": "La lectura básica.",
        "avanzado": "La lectura avanzada.",
    }, "el nivel que falló no escribe y los otros dos siguen"

    pantalla = cliente.get(respuesta.headers["location"])
    assert "No se pudo resumir el nivel experto" in pantalla.text
    assert "el proveedor no contesta" in pantalla.text, "el motivo dice qué falló"
    tarjeta = _tarjeta_de(pantalla.text, primero["titulo"])
    assert "La lectura básica." in tarjeta
    assert "La lectura avanzada." in tarjeta
    assert "Pedir experto" in tarjeta, "se puede reintentar"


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



# --- La nota en el vault (T5) ------------------------------------------------
#
# Ningún test de esta sección escribe en el vault de verdad: el vault es un
# directorio temporal, igual que la base. El módulo recibe sus vaults por el
# constructor —como Captura y el Designer—, así que el test sustituye la lista de
# módulos del shell en vez de tocar `vaults.yaml`.


class _Vault:
    """Un vault con la forma que el módulo lee: nombre, ruta y si está presente."""

    def __init__(self, ruta, nombre: str = "general") -> None:
        self.nombre = nombre
        self.ruta = ruta
        self.presente = ruta.is_dir()


@pytest.fixture
def vault(tmp_path):
    """La raíz de un vault temporal vacío, no la carpeta del módulo."""
    raiz = tmp_path / "vault"
    raiz.mkdir()
    return raiz


def _shell_con_vault(monkeypatch, vaults) -> None:
    """Sustituye el módulo papers del shell por uno con estos vaults.

    Se reemplaza la lista de módulos —como en el test de borrado— porque es el
    registro quien le pasa los vaults al constructor: así el test recorre el
    mismo camino que la app sin tocar `vaults.yaml` ni el vault del usuario.
    """
    monkeypatch.setattr(
        shell,
        "modulos",
        [
            Papers(shell.conexion, vaults) if m.nombre == "papers" else m
            for m in shell.modulos
        ],
    )


def _guardar_nota(cliente, paper_id: int):
    """El POST del botón «Guardar en el vault», sin seguir el redirect."""
    return cliente.post(
        "/modulo/papers/guardar_nota",
        data={"paper_id": paper_id},
        follow_redirects=False,
    )


def _resumir_el_primero(cliente, monkeypatch, texto: str) -> dict:
    """Resume el paper más nuevo con un router doble y devuelve su fila."""
    monkeypatch.setattr(
        service,
        "_router_por_defecto",
        lambda conn=None: RouterFalso([sintesis(texto)]),
    )
    primero = _papers_guardados()[0]
    _resumir(cliente, primero["id"])
    return primero


def test_guardar_la_nota_escribe_una_nota_en_la_carpeta_del_modulo(
    cliente, monkeypatch, vault
):
    """S4: la síntesis queda como una nota más del vault, en la carpeta del módulo.

    La nota lleva lo que la hace útil dentro de Obsidian —el título, la URL, la
    síntesis y el modelo que la escribió— y vive en `Papers/`, que es del módulo
    y no del usuario (regla dura 3). La vuelta es un `303` y la tarjeta pasa a
    decir dónde quedó: el resultado se lee en la pantalla siguiente.
    """
    _sembrar_cache()
    _shell_con_vault(monkeypatch, (_Vault(vault),))
    texto = "El paper propone un feed de un paper por vez y mide su efecto."
    primero = _resumir_el_primero(cliente, monkeypatch, texto)

    respuesta = _guardar_nota(cliente, primero["id"])

    assert respuesta.status_code == 303
    carpeta = vault / service.CARPETA_VAULT
    notas = sorted(carpeta.glob("*.md"))
    assert len(notas) == 1, "una síntesis, una nota"
    nota = notas[0]
    assert nota.parent == carpeta, "la nota vive en la carpeta del módulo"
    contenido = nota.read_text(encoding="utf-8")
    assert primero["titulo"] in contenido
    assert primero["url"] in contenido
    assert texto in contenido
    assert "mistral-large-latest" in contenido, "dice quién escribió la síntesis"

    pantalla = cliente.get(respuesta.headers["location"])
    assert pantalla.status_code == 200
    assert f"{service.CARPETA_VAULT}/{nota.name}" in pantalla.text, (
        "la tarjeta dice dónde quedó la nota"
    )


def test_guardar_dos_veces_deja_una_nota_con_el_ultimo_resumen(
    cliente, monkeypatch, vault
):
    """El nombre sale del id: guardar dos veces actualiza la misma nota.

    Regenerar el resumen y volver a guardar tiene que dejar la nota al día y no
    una segunda: dos archivos del mismo paper serían dos verdades en el vault.
    """
    _sembrar_cache()
    _shell_con_vault(monkeypatch, (_Vault(vault),))
    router = RouterFalso(
        [
            sintesis("La primera lectura del paper."),
            sintesis("La segunda lectura, corregida."),
        ]
    )
    monkeypatch.setattr(service, "_router_por_defecto", lambda conn=None: router)
    primero = _papers_guardados()[0]

    _resumir(cliente, primero["id"])
    _guardar_nota(cliente, primero["id"])
    _resumir(cliente, primero["id"])
    respuesta = _guardar_nota(cliente, primero["id"])

    assert respuesta.status_code == 303
    notas = sorted((vault / service.CARPETA_VAULT).glob("*.md"))
    assert len(notas) == 1, "guardar dos veces deja una nota, no dos"
    contenido = notas[0].read_text(encoding="utf-8")
    assert "La segunda lectura, corregida." in contenido
    assert "La primera lectura del paper." not in contenido, "la vieja se fue"


def test_un_titulo_con_barras_y_comillas_no_escapa_de_la_carpeta(
    cliente, monkeypatch, vault
):
    """El nombre de la nota sale del id, no del título.

    Un título lo escribe arXiv y puede traer barras, dos puntos o comillas: si el
    nombre saliera de ahí, `../../evil` escribiría fuera del vault. El id es único
    y ya viene normalizado, así que el nombre es el mismo siempre y el título sólo
    se lee dentro del archivo.
    """
    hostil = '../../evil: "nota" / de otro'
    with shell.conexion() as conn:
        service.guardar(
            conn,
            [
                {
                    "fuente": "arxiv",
                    "id_externo": "arXiv:2404.00001",
                    "titulo": hostil,
                    "abstract": "Un abstract cualquiera.",
                    "autores": json.dumps(["Ada Lovelace"]),
                    "publicado": "2024-04-01T00:00:00Z",
                    "url": "http://arxiv.org/abs/2404.00001",
                }
            ],
        )
    _shell_con_vault(monkeypatch, (_Vault(vault),))
    monkeypatch.setattr(
        service,
        "_router_por_defecto",
        lambda conn=None: RouterFalso([sintesis("Una síntesis.")]),
    )
    paper = next(p for p in _papers_guardados() if p["id_externo"] == "arXiv:2404.00001")
    _resumir(cliente, paper["id"])

    respuesta = _guardar_nota(cliente, paper["id"])

    assert respuesta.status_code == 303
    carpeta = vault / service.CARPETA_VAULT
    notas = sorted(carpeta.glob("*.md"))
    assert len(notas) == 1
    nombre = notas[0].name
    assert nombre == "arXiv-2404.00001.md", "el nombre sale del id, saneado"
    for prohibido in ("/", "\\", ":", '"'):
        assert prohibido not in nombre
    assert sorted(p.name for p in vault.iterdir()) == [service.CARPETA_VAULT], (
        "nada fuera de la carpeta del módulo"
    )
    assert hostil in notas[0].read_text(encoding="utf-8"), (
        "el título se lee dentro del archivo, no en el nombre"
    )


def test_sin_vault_la_nota_devuelve_el_motivo_y_no_escribe(
    cliente, monkeypatch, tmp_path
):
    """S5: sin vault configurado no hay 500, no hay nota y sí un motivo.

    El comando devuelve el motivo y la ruta sigue respondiendo: el botón se puede
    pulsar en un equipo sin vault y lo que se lee es por qué no se guardó, no un
    traceback. Y no se escribe nada en ninguna parte.
    """
    _sembrar_cache()
    _shell_con_vault(monkeypatch, ())
    primero = _resumir_el_primero(
        cliente, monkeypatch, "Una síntesis que no llegará al vault."
    )

    resultado = shell._modulo("papers").commands()["guardar_nota"](primero["id"])

    assert resultado["ok"] is False
    assert "vaults" in resultado["motivo"]
    assert resultado["ruta"] is None

    respuesta = _guardar_nota(cliente, primero["id"])
    assert respuesta.status_code == 303, "sin vault no es un 500"
    pantalla = cliente.get(respuesta.headers["location"])
    assert pantalla.status_code == 200
    assert "no hay vaults configurados" in pantalla.text
    assert list(tmp_path.rglob("*.md")) == [], "sin vault no se escribe nada"


def test_nada_se_escribe_fuera_de_la_carpeta_del_modulo(cliente, monkeypatch, vault):
    """Regla dura 3: el vault del usuario no se toca.

    La nota va a `Papers/` y a ningún otro sitio: la nota que el usuario tiene en
    la raíz del vault sigue igual, y lo único nuevo es la carpeta del módulo con
    su archivo dentro.
    """
    del_usuario = vault / "Libros.md"
    del_usuario.write_text("# Mis libros\n\n- Dune\n", encoding="utf-8")
    antes = sorted(p.relative_to(vault).as_posix() for p in vault.rglob("*"))
    _sembrar_cache()
    _shell_con_vault(monkeypatch, (_Vault(vault),))
    primero = _resumir_el_primero(cliente, monkeypatch, "Una síntesis que sí llega.")

    respuesta = _guardar_nota(cliente, primero["id"])

    assert respuesta.status_code == 303
    despues = sorted(p.relative_to(vault).as_posix() for p in vault.rglob("*"))
    nuevos = [ruta for ruta in despues if ruta not in antes]
    assert nuevos == [
        service.CARPETA_VAULT,
        f"{service.CARPETA_VAULT}/{service.nombre_nota(primero['id_externo'])}",
    ], "el único archivo nuevo es el de la carpeta del módulo"
    assert del_usuario.read_text(encoding="utf-8") == "# Mis libros\n\n- Dune\n"
  


def test_la_nota_lleva_cada_nivel_con_su_encabezado(cliente, monkeypatch, vault):
    """La nota escribe las lecturas que existen, cada una bajo su encabezado.

    Con tres niveles la nota no puede elegir uno en silencio: lleva el básico y el
    avanzado bajo sus encabezados y el frontmatter dice cuáles son. El experto,
    que no existe, no aparece ni en el cuerpo ni en el frontmatter.
    """
    _sembrar_cache()
    _shell_con_vault(monkeypatch, (_Vault(vault),))
    router = RouterFalso(
        [sintesis("La lectura básica."), sintesis("La lectura avanzada.")]
    )
    monkeypatch.setattr(service, "_router_por_defecto", lambda conn=None: router)
    primero = _papers_guardados()[0]
    _resumir(cliente, primero["id"], "basico")
    _resumir(cliente, primero["id"], "avanzado")

    respuesta = _guardar_nota(cliente, primero["id"])

    assert respuesta.status_code == 303
    notas = sorted((vault / service.CARPETA_VAULT).glob("*.md"))
    assert len(notas) == 1, "una nota por paper, con todas sus lecturas dentro"
    contenido = notas[0].read_text(encoding="utf-8")
    assert "niveles: [basico, avanzado]" in contenido, (
        "el frontmatter dice qué niveles lleva"
    )
    assert "## Básico" in contenido
    assert "## Avanzado" in contenido
    assert "## Experto" not in contenido, "el nivel que no existe no se inventa"
    assert "La lectura básica." in contenido
    assert "La lectura avanzada." in contenido


def test_el_registro_le_pasa_los_vaults_al_modulo():
    """El cableado de producción, que ningún test de arriba veía.

    Los tests construyen `Papers` con los vaults a mano, así que un registro que
    se los olvide pasa la suite entera y falla sólo en la app de verdad: el botón
    de guardar contestaría «no hay vaults configurados» para siempre. Se comprueba
    sobre el registro, que es el único sitio donde se cablea.
    """
    import modules.registry as registry
    from pathlib import Path

    from core.config import Vault

    general = Vault(
        nombre="general",
        ruta=Path("/tmp/vault-de-prueba"),
        clasificacion="private",
        perfil="general",
        bandeja="Bandeja",
        incluir=(),
        excluir=(),
    )

    class Config:
        vaults = (general,)

    papers = next(m for m in registry.construir(lambda: None, Config()) if m.nombre == "papers")
    assert papers._vault() is general, (
        "el registro no le pasa los vaults a papers: en producción el módulo se "
        "queda sin vault y no puede guardar notas"
    )
