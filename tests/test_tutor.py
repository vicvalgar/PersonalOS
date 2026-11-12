"""TutorIA: el módulo, el resumen por partes y el estado sin modelo (S1-S8).

Lo que se fija acá son las specs de `odd/tasks/tutor-lector.md` y las reglas de
la casa:

  - **Vive en un módulo propio** (S8): `nombre="tutor"`, título «TutorIA», ruta
    `/modulo/tutor` y entrada en la barra lateral como los demás.
  - **Se puede borrar** (S7, ADR 003 regla 1): sin el módulo en el registro, la
    portada, el Lector y otro módulo siguen abriendo, y la ruta del tutor cae en
    el estado vacío con 200 en vez de en un 500.
  - **El resumen va por partes ordenadas, cada una con su título** (S1), y el
    pedido pide castellano aunque la fuente esté en otro idioma (S2).
  - **Sirve para cualquier texto** (S3): lo que se resume es lo que el usuario
    pega o lo que el Lector ya tiene abierto. No hay corpus ni fuente fija.
  - **El motor es el MoE local y sólo él** (S4): el pedido se declara `private`
    —el modelo corre en este equipo, así que el texto no sale— y nombra al
    proveedor local. Un local caído no degrada a Mistral.
  - **Sin modelo no se rompe** (S6): la pantalla dice el motivo y el texto que
    pegaste sigue ahí.
  - **No guarda nada** (S9, fuera de esta rebanada): el resumen se lee y se tira,
    y el módulo no declara tablas.

Ningún test toca la red ni levanta el modelo: el router se sustituye por un doble
que contesta lo que se le dio, y la comprobación de estado se hace con el router
de verdad y un transporte de mentira. La base es de mentira: `VICTORIA_DATA_DIR`
apunta a un directorio temporal antes de importar `app`, así que
`data/victoria.db` no se toca nunca.
"""

import os
import pathlib
import re
import shutil
import sqlite3
import tempfile
from contextlib import nullcontext

import pytest
import yaml

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-tutor-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from core.module import validar  # noqa: E402
from modules import registry  # noqa: E402
from modules.reader import service as lectura  # noqa: E402
from modules.tutor import service  # noqa: E402
from modules.tutor.module import Tutor  # noqa: E402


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
    """Una base en memoria con las tablas del Lector, para sembrar un documento."""
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    db.inicializar(c, lectura.TABLAS)
    yield c
    c.close()


# --- Dobles -------------------------------------------------------------------


class RouterFalso:
    """Un router con guion: contesta lo que se le dio y se acuerda del pedido.

    `peticiones` es lo que permite afirmar qué se declaró y qué se mandó: la
    clasificación, el modelo y el texto exacto que viajó.
    """

    def __init__(
        self,
        respuesta: str = "",
        *,
        ok: bool = True,
        error: str = "",
        modelo: str = "moe-local",
        completion_tokens: int = 200,
        disponibilidad: rt.Disponibilidad | None = None,
    ) -> None:
        self.respuesta = respuesta
        self.ok = ok
        self.error = error
        self.modelo = modelo
        self.uso = rt.Uso(prompt_tokens=100, completion_tokens=completion_tokens)
        self.disponibilidad = disponibilidad or rt.Disponibilidad(
            ok=True,
            proveedor=service.PROVEEDOR,
            modelo="/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf",
            url="http://127.0.0.1:8080/v1",
        )
        self.peticiones: list[rt.Peticion] = []

    def enviar(self, peticion: rt.Peticion) -> rt.Resultado:
        self.peticiones.append(peticion)
        return rt.Resultado(
            ok=self.ok,
            respuesta=self.respuesta if self.ok else "",
            uso=self.uso,
            modelo=self.modelo if self.ok else "",
            proveedor=service.PROVEEDOR if self.ok else "",
            clasificacion=peticion.clasificacion or "",
            error=self.error,
        )

    def disponible(self, peticion: rt.Peticion) -> rt.Disponibilidad:
        return self.disponibilidad


@pytest.fixture(autouse=True)
def router_por_defecto(monkeypatch):
    """Ningún test abre un socket: el router por defecto es un doble.

    La pantalla pregunta por el estado del modelo al pintarse (S6), así que sin
    este parche un `GET` intentaría hablar con `victoria-pc.local`. El doble dice
    que no hay modelo; el test que necesita uno lo cambia.
    """
    falso = RouterFalso(
        disponibilidad=rt.Disponibilidad(
            ok=False,
            motivo=(
                "el proveedor 'local-moe' no respondió al chequeo de salud "
                "(500 ms)."
            ),
        )
    )
    monkeypatch.setattr(service, "_router_por_defecto", lambda conn=None: falso)
    return falso


def _resumir(cliente, **campos):
    return cliente.post("/modulo/tutor/resumir", data=campos)


def _sembrar_documento(conn, titulo: str = "Kill Team, reglas básicas") -> int:
    """Un documento del Lector, guardado por su servicio y no a mano."""
    return lectura.guardar(
        conn,
        {
            "titulo": titulo,
            "fuente": "nota",
            "origen": "vault/Kill Team.md",
            "parrafos": [
                "Kill Team es un juego de escaramuzas con equipos pequeños.",
                "Cada operativo se mueve, dispara y lucha por turnos.",
            ],
        },
    )


# --- El contrato (S8, S7) -----------------------------------------------------


def test_el_contrato_se_cumple():
    """`validar` no lanza y lo declarado es lo que el registro exige.

    La clasificación es `private` y no `internal`: el modelo corre en este equipo
    (S4), así que el texto que se resume no sale de los dispositivos del usuario
    (ADR 007 §2). `internal` diría que puede ir a un procesador de la UE, y con
    el MoE caído eso mandaría lo que estás leyendo a Mistral, que es justo lo que
    S4 prohíbe. Sin tablas: el resumen no se guarda (S9 es de otra rebanada).
    """
    modulo = Tutor(lambda: None)
    validar(modulo)

    assert modulo.nombre == "tutor"
    assert modulo.titulo == "TutorIA"
    assert modulo.clasificacion == "private"
    assert modulo.necesita_llm is True
    assert modulo.ruta_sin_llm, "declara necesitar LLM y no dice qué queda sin él"
    assert modulo.tablas == [], "esta rebanada no guarda nada (S9)"

    assert set(modulo.queries()) == {"estado"}
    assert set(modulo.commands()) == {"resumir"}


def test_el_modulo_esta_registrado():
    """Una línea en `registry.py` y el módulo existe: es el único archivo que se toca."""
    assert "tutor" in [m.nombre for m in registry.construir(lambda: None)]


def test_la_ruta_responde_con_el_titulo(cliente):
    """`/modulo/tutor` abre, dice «TutorIA» y la barra lo marca como la actual."""
    respuesta = cliente.get("/modulo/tutor")

    assert respuesta.status_code == 200
    assert "TutorIA" in respuesta.text
    assert 'aria-current="page"' in respuesta.text


def test_la_barra_lateral_tiene_la_entrada(cliente):
    """S8: la entrada de la barra la pone el registro, no la plantilla."""
    html = cliente.get("/").text
    barra = re.search(r'<nav class="nav-escritorio".*?</nav>', html, re.S)
    assert barra, "la barra de escritorio no está en la página"
    assert 'href="/modulo/tutor"' in barra.group(0)
    assert "TutorIA" in barra.group(0)


def test_el_modulo_se_puede_borrar(cliente, monkeypatch):
    """S7 y ADR 003, regla 1: sin el módulo, el dashboard sigue entero.

    Se hace por el camino real —construir el registro y filtrar el módulo— y no
    leyendo `app.py`: lo que hay que probar es que el shell no lo necesita, no
    que el código tenga un `if`. La ruta del módulo ausente tiene que caer en
    `vacio.html` con 200, no en un 500.
    """
    sin_tutor = [
        m for m in registry.construir(shell.conexion, shell.config)
        if m.nombre != "tutor"
    ]
    monkeypatch.setattr(shell, "modulos", sin_tutor)

    assert cliente.get("/").status_code == 200
    assert cliente.get("/modulo/lector").status_code == 200

    respuesta = cliente.get("/modulo/tutor")
    assert respuesta.status_code == 200, "un módulo ausente no es un 500"
    assert "Sin módulos activos" in respuesta.text


# --- El resumen por partes (S1, S2, S3) ---------------------------------------


def test_un_texto_se_resume_en_partes_ordenadas_con_titulo(cliente, router_por_defecto):
    """S1: no un párrafo denso. Tres partes, cada una con su título y en orden."""
    router_por_defecto.respuesta = (
        "## Qué se juega\n\nUn juego de escaramuzas con equipos pequeños.\n\n"
        "## Cómo se juega\n\nCada operativo se mueve, dispara y lucha por turnos.\n\n"
        "## Por qué importa\n\nSe monta en una mesa chica y dura una hora."
    )

    respuesta = _resumir(cliente, texto="Kill Team es un juego de escaramuzas.")

    assert respuesta.status_code == 200
    html = respuesta.text
    assert html.count('class="card tutor-parte"') == 3, "una parte por sección"
    titulos = ["Qué se juega", "Cómo se juega", "Por qué importa"]
    posiciones = [html.index(titulo) for titulo in titulos]
    assert posiciones == sorted(posiciones), "las partes van en el orden del texto"
    assert "Cada operativo se mueve, dispara y lucha por turnos." in html
    assert "3 partes" in html, "la pantalla dice cuántas partes tiene el resumen"


def test_el_pedido_va_en_castellano_por_partes_y_al_modelo_local(
    cliente, router_por_defecto
):
    """S2 y S4: lo que viaja pide castellano por partes y no sale del equipo.

    La clasificación es `private` y el proveedor es el local, así que el router no
    puede mandarlo a Mistral ni aunque el MoE esté caído. El texto va etiquetado
    con su fuente (ADR 006 §3), o el modelo se inventa de dónde salió.
    """
    _resumir(cliente, texto="The quick brown fox jumps over the lazy dog.")

    peticion = router_por_defecto.peticiones[0]
    assert peticion.clasificacion == "private"
    assert peticion.proveedor == service.PROVEEDOR, "el MoE local, no la API"
    assert peticion.modelo == service.MODELO
    assert peticion.max_tokens >= rt.MIN_TOKENS_LOCAL, (
        "un local con menos presupuesto devuelve content vacío (M1c §4.1)"
    )
    assert "castellano" in peticion.pregunta
    assert "partes" in peticion.pregunta
    assert "título" in peticion.pregunta
    assert "[TEXTO]" in peticion.contexto
    assert "The quick brown fox jumps over the lazy dog." in peticion.contexto


def test_una_respuesta_sin_titulos_no_se_pierde(cliente, router_por_defecto):
    """Un modelo que contesta en prosa sigue sirviendo: una parte, con su título.

    Se prefiere una parte a cero: tirar la respuesta porque no trajo encabezados
    sería convertir un formato flojo en una pantalla vacía.
    """
    router_por_defecto.respuesta = "Kill Team es un juego de escaramuzas."

    html = _resumir(cliente, texto="Kill Team es un juego de escaramuzas.").text

    assert html.count('class="card tutor-parte"') == 1
    assert ">Resumen</h2>" in html
    assert "Kill Team es un juego de escaramuzas." in html


def test_el_texto_largo_se_acota_y_se_avisa(cliente, router_por_defecto):
    """El prefill se paga: el texto se acota y el recorte se dice, no se esconde."""
    largo = "palabra " * 40000

    _resumir(cliente, texto=largo)

    contexto = router_por_defecto.peticiones[0].contexto
    assert len(contexto) < len(largo), "el texto entero no viaja"
    assert "recortado" in contexto, "un corte en silencio deja al modelo adivinando"
    assert "palabra" in contexto


def test_se_resume_lo_que_esta_abierto_en_el_lector(cliente, router_por_defecto):
    """S3: lo que el Lector tiene guardado es material del tutor, sin copiar y pegar.

    El shell lee el documento por la query pública del Lector y le pasa el texto
    al tutor: un módulo no importa a otro (ADR 003).
    """
    router_por_defecto.respuesta = "## Una parte\n\nEl cuerpo."
    with shell.conexion() as conn:
        documento_id = _sembrar_documento(conn)

    respuesta = _resumir(cliente, documento=str(documento_id))

    assert respuesta.status_code == 200
    contexto = router_por_defecto.peticiones[0].contexto
    assert "Kill Team es un juego de escaramuzas con equipos pequeños." in contexto
    assert "Cada operativo se mueve, dispara y lucha por turnos." in contexto
    assert "Lector · Kill Team, reglas básicas" in respuesta.text, (
        "el resumen dice de qué texto salió"
    )


def test_un_documento_que_no_existe_no_es_un_500(cliente):
    """Un id que no está es un motivo en la pantalla, no un error del servidor."""
    respuesta = _resumir(cliente, documento="999")

    assert respuesta.status_code == 200
    assert "No se pudo resumir" in respuesta.text
    assert "no existe" in respuesta.text


def test_sin_texto_lo_dice_y_no_llama_al_modelo(cliente, router_por_defecto):
    """Un formulario vacío no gasta una pasada: se dice qué falta."""
    respuesta = _resumir(cliente, texto="   ")

    assert respuesta.status_code == 200
    assert "No se pudo resumir" in respuesta.text
    assert "No hay texto" in respuesta.text
    assert router_por_defecto.peticiones == [], "no se manda un texto vacío"


# --- Sin modelo no se rompe (S6) ----------------------------------------------


def test_sin_modelo_la_pantalla_dice_el_motivo_y_conserva_el_texto(
    cliente, router_por_defecto
):
    """S6: el tutor devuelve su estado con el motivo y no se lleva nada por delante."""
    router_por_defecto.ok = False
    router_por_defecto.error = (
        "RECHAZADO: el proveedor 'local-moe' no respondió al chequeo de salud "
        "(500 ms)."
    )

    respuesta = _resumir(cliente, texto="Kill Team es un juego de escaramuzas.")

    assert respuesta.status_code == 200, "un modelo caído no es un 500"
    assert "No se pudo resumir" in respuesta.text
    assert "no respondió al chequeo de salud" in respuesta.text
    assert "Kill Team es un juego de escaramuzas." in respuesta.text, (
        "lo que el usuario pegó no se pierde"
    )


def test_el_estado_del_modelo_se_lee_antes_de_pedir_nada(cliente, router_por_defecto):
    """S6: la pantalla dice si el MoE está levantado, sin esperar a que falle."""
    html = cliente.get("/modulo/tutor").text

    assert "El tutor no puede resumir ahora" in html
    assert "no respondió al chequeo de salud" in html


def test_con_el_modelo_levantado_el_estado_dice_quien_contesta(
    cliente, router_por_defecto
):
    """Y cuando está, lo dice con el proveedor y la dirección, no con un «ok»."""
    router_por_defecto.disponibilidad = rt.Disponibilidad(
        ok=True,
        proveedor=service.PROVEEDOR,
        modelo="/models/Qwen3.6-35B-A3B-UD-Q4_K_M.gguf",
        url="http://127.0.0.1:8080/v1",
    )

    html = cliente.get("/modulo/tutor").text

    assert "Disponible" in html
    assert service.PROVEEDOR in html
    assert "http://127.0.0.1:8080/v1" in html
    assert "El tutor no puede resumir ahora" not in html


def test_sin_proveedores_configurados_el_motivo_es_el_del_router(cliente, monkeypatch):
    """El estado se apoya en el router de verdad, con un transporte de mentira.

    Es la diferencia entre «no hay modelo» y «el módulo no sabe»: el motivo lo
    escribe el router que decide, no la plantilla.
    """
    sin_nada = rt.Router(
        rt.cargar_configuracion({}),
        transporte=_TransporteQueNoResponde(),
        entorno={},
    )
    monkeypatch.setattr(service, "_router_por_defecto", lambda conn=None: sin_nada)

    html = cliente.get("/modulo/tutor").text

    assert "no hay proveedores configurados" in html


class _TransporteQueNoResponde:
    """El transporte del router: ningún local contesta y nada sale a la red."""

    def salud(self, url: str, timeout: float, clave) -> bool:
        return False

    def completar(self, solicitud):  # pragma: no cover - no se llega a enviar
        raise AssertionError("no se envía nada para mirar el estado")


# --- El MoE local declarado en `providers.yaml` (S4) --------------------------
#
# La entrada del proveedor vive en `providers.yaml` y el router es el único que la
# lee. Estos dos tests usan el archivo de verdad con un transporte de mentira: lo
# que afirman es que el tutor apunta al puerto de esta máquina y que `internal` no
# puede llegar ahí, que es la garantía de S4.

_RUTA_PROVEEDORES = pathlib.Path(__file__).resolve().parents[1] / "providers.yaml"


def _configuracion_real():
    """La configuración de `providers.yaml`, que no es un secreto."""
    return rt.cargar_configuracion(
        yaml.safe_load(_RUTA_PROVEEDORES.read_text(encoding="utf-8"))
    )


class _TransporteLocal:
    """El transporte del router: el MoE contesta y nada sale a la red."""

    def __init__(self, texto: str = "## Una parte\n\nEl cuerpo.") -> None:
        self.texto = texto
        self.salud_llamadas: list[str] = []
        self.peticiones: list[rt.Solicitud] = []

    def salud(self, url: str, timeout: float, clave) -> bool:
        self.salud_llamadas.append(url)
        return url == "http://127.0.0.1:8080/health"

    def completar(self, solicitud: rt.Solicitud) -> dict:
        self.peticiones.append(solicitud)
        return {
            "choices": [{"message": {"content": self.texto}}],
            "usage": {"prompt_tokens": 900, "completion_tokens": 300},
        }


def test_el_moe_local_declara_el_endpoint_de_esta_maquina(monkeypatch):
    """S4: el proveedor del tutor es el MoE de `127.0.0.1:8080`, no la API.

    Se lee `providers.yaml` de verdad, así que una entrada borrada o con el puerto
    cambiado rompe este test y no la pantalla del usuario. El estado y la pasada
    salen del mismo router, que es lo que hace que la pantalla no pueda decir una
    cosa y mandar el texto a otra.
    """
    transporte = _TransporteLocal()
    router = rt.Router(
        _configuracion_real(),
        transporte=transporte,
        entorno={"VICTORIA_MODELS_DIR": "C:/models"},
    )
    monkeypatch.setattr(service, "_router_por_defecto", lambda conn=None: router)

    estado = service.estado()
    assert estado["ok"] is True
    assert estado["proveedor"] == service.PROVEEDOR
    assert estado["endpoint"] == "http://127.0.0.1:8080/v1"
    assert estado["modelo"].endswith("Qwen3.6-35B-A3B-UD-Q4_K_M.gguf")

    resultado = service.resumir("Kill Team es un juego de escaramuzas.")
    assert resultado["ok"] is True
    assert [parte["titulo"] for parte in resultado["partes"]] == ["Una parte"]
    assert transporte.peticiones[0].url == "http://127.0.0.1:8080/v1/chat/completions"
    assert transporte.peticiones[0].modelo.endswith("Qwen3.6-35B-A3B-UD-Q4_K_M.gguf")


def test_internal_no_puede_ir_al_moe_local():
    """S4: la entrada no declara `region_procesador: ue`, así que `internal` no llega.

    Es la garantía de que un MoE caído no manda lo que estás leyendo a Mistral: si
    el proveedor local pudiera recibir `internal`, el router lo sondearía, fallaría
    y seguiría con el siguiente procesador de la UE. `private` no tiene esa puerta.
    """
    transporte = _TransporteLocal()
    router = rt.Router(
        _configuracion_real(),
        transporte=transporte,
        entorno={"VICTORIA_MODELS_DIR": "C:/models"},
    )

    resultado = router.enviar(
        rt.Peticion(
            pregunta="x",
            clasificacion="internal",
            proveedor=service.PROVEEDOR,
            modelo=service.MODELO,
        )
    )

    assert resultado.ok is False
    assert "no puede recibir 'internal'" in resultado.error
    assert "No se degrada" in resultado.error
    assert transporte.peticiones == [], "nada sale del equipo"


# --- El resumen no se guarda (S9, fuera de esta rebanada) ---------------------


def test_el_resumen_no_se_guarda(cliente, router_por_defecto):
    """S9: sin la orden de guardar, el resumen se lee y se tira.

    No hay tabla, no hay archivo y la pantalla lo dice: guardar en el vault es la
    rebanada siguiente.
    """
    router_por_defecto.respuesta = "## Una parte\n\nEl cuerpo."

    html = _resumir(cliente, texto="Kill Team es un juego de escaramuzas.").text

    assert "no se guarda" in html
    assert service.TABLAS == []
    with shell.conexion() as conn:
        tablas = {
            fila["name"]
            for fila in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert not [tabla for tabla in tablas if tabla.startswith("tutor_")]


# --- El servicio, sin HTTP ----------------------------------------------------


def test_el_servicio_no_levanta_cuando_el_router_revienta():
    """Una excepción del router es un motivo en español, no una traza."""

    class _RouterQueRevienta:
        def enviar(self, peticion):
            raise RuntimeError("el socket se cerró")

    resultado = service.resumir("Kill Team", router=_RouterQueRevienta())

    assert resultado["ok"] is False
    assert resultado["partes"] == []
    assert "RuntimeError" in resultado["motivo"]
    assert "el socket se cerró" in resultado["motivo"]


def test_una_respuesta_vacia_dice_por_que_y_si_se_fue_en_razonamiento():
    """M1c §4.1: un modelo de razonamiento con poco presupuesto contesta vacío.

    El aviso distingue las dos causas —presupuesto corto o modelo que no supo— y
    nombra el arreglo, que es otro `max_tokens` y no otro modelo.
    """
    router = RouterFalso(respuesta="", completion_tokens=2500)

    resultado = service.resumir("Kill Team", router=router)

    assert resultado["ok"] is False
    assert "respuesta vacía" in resultado["motivo"]
    assert "razonamiento" in resultado["motivo"]
    assert "2500" in resultado["motivo"]
