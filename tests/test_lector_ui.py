"""UI web del Lector: leer en voz alta sin una línea de JavaScript (S5).

La base es de mentira: `VICTORIA_DATA_DIR` apunta a un directorio temporal antes
de importar `app`, así que `data/victoria.db` no se toca nunca. El motor de voz
también es de mentira —se inyecta en `service._MOTOR`—, así que ningún test carga
los 326 MB ni sintetiza de verdad, y la caché de audio escribe en el directorio
temporal de cada test.

Lo que se prueba es lo que puede romperse en silencio: que guardar redirija (dos
envíos del mismo formulario serían dos documentos), que un fallo de extracción no
llegue a un reproductor vacío, que el mismo párrafo no se sintetice dos veces, y
que un documento o una velocidad que no existen digan qué pasa en vez de un 500.
"""

import os
import shutil
import tempfile

import pytest

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-lector-ui-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

from fastapi.testclient import TestClient  # noqa: E402

import app as shell  # noqa: E402
from core import db, router as rt  # noqa: E402
from modules import registry  # noqa: E402
from modules.reader import service as lectura  # noqa: E402

# La nota que se lee en casi todos los tests: un encabezado que da el título y
# tres párrafos, que es lo mínimo para que «3 de 3» y el recorte tengan sentido.
NOTA = """# El faro de Trafalgar

Primer párrafo.

Segundo párrafo.

Tercero.
"""


class MotorFalso:
    """El motor de Kokoro, sin el modelo de 326 MB ni ONNX.

    Cuenta las llamadas: es la única forma de probar que la caché de audio evita
    una segunda síntesis del mismo párrafo.
    """

    def __init__(self) -> None:
        self.llamadas: list[tuple[str, str, float, str]] = []

    def create(self, texto, *, voice, speed, lang):
        self.llamadas.append((texto, voice, speed, lang))
        return [0.0, 0.25, -0.25, 0.0], 24000


@pytest.fixture(scope="module", autouse=True)
def directorio_temporal():
    """El directorio temporal se borra al terminar el módulo."""
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


@pytest.fixture
def motor(monkeypatch):
    """El motor falso en el sitio donde el servicio lo cachea por proceso."""
    falso = MotorFalso()
    monkeypatch.setattr(lectura, "_MOTOR", falso)
    return falso


@pytest.fixture
def cliente(tmp_path, monkeypatch, motor):
    """Un cliente con base nueva y su propia caché de audio, lejos del repo."""
    monkeypatch.setattr(shell, "RUTA_DB", tmp_path / "victoria.db")
    monkeypatch.setattr(shell, "CARPETA_AUDIO", tmp_path / "cache")
    conn = shell.abrir_conexion()
    try:
        db.inicializar(conn, registry.tablas_de(shell.modulos) + rt.TABLAS)
    finally:
        conn.close()
    with TestClient(shell.app) as c:
        yield c


def _una_nota(tmp_path, nombre: str = "faro.md", cuerpo: str = NOTA):
    """Una nota de verdad en el temporal del test: el camino real de lectura."""
    ruta = tmp_path / nombre
    ruta.write_text(cuerpo, encoding="utf-8")
    return ruta


def _guardar(cliente, origen, tipo: str = "nota"):
    """El POST del formulario, sin seguir el redirect para poder mirarlo."""
    return cliente.post(
        "/modulo/lector/guardar",
        data={"origen": str(origen), "tipo": tipo},
        follow_redirects=False,
    )


def _documento(cliente, tmp_path) -> str:
    """Guarda la nota y devuelve el id del documento que quedó."""
    respuesta = _guardar(cliente, _una_nota(tmp_path))
    assert respuesta.status_code == 303, respuesta.text
    return respuesta.headers["location"].rsplit("=", 1)[1]


def _pantalla(cliente, documento: str | None = None) -> str:
    """El HTML de la pantalla, con o sin documento."""
    url = "/modulo/lector" if documento is None else f"/modulo/lector?documento={documento}"
    respuesta = cliente.get(url)
    assert respuesta.status_code == 200, respuesta.text
    return respuesta.text


# --- La pantalla vacía: el formulario ---------------------------------------


def test_la_pantalla_sin_documento_ensena_el_formulario(cliente):
    html = _pantalla(cliente)

    assert 'action="/modulo/lector/guardar"' in html, "el formulario apunta a guardar"
    assert 'name="origen"' in html, "un solo campo de texto para la fuente"
    assert 'name="tipo"' in html, "y una forma explícita de decir qué es"
    for tipo in ("url", "pdf", "nota"):
        assert f'value="{tipo}"' in html, f"falta el tipo {tipo}"
    assert "Todavía no hay nada para leer" in html, "el estado vacío se dice"


def test_el_formulario_no_adivina_el_tipo_por_la_extension(cliente):
    html = _pantalla(cliente)

    assert "Artículo web" in html and "PDF" in html and "Nota del vault" in html
    assert "no adivina" in html, "la pantalla dice que el tipo lo elige el usuario"


# --- Guardar: extraer, guardar y redirigir -----------------------------------


def test_guardar_una_nota_redirige_y_el_reproductor_ensena_el_titulo_y_el_parrafo(
    cliente, tmp_path
):
    respuesta = _guardar(cliente, _una_nota(tmp_path))

    assert respuesta.status_code == 303, "guardar no es idempotente: redirige"
    destino = respuesta.headers["location"]
    assert destino.startswith("/modulo/lector?documento=")

    html = cliente.get(destino).text
    assert "El faro de Trafalgar" in html, "el título sale del encabezado de la nota"
    assert "Primer párrafo." in html
    assert "Segundo párrafo." not in html, "el reproductor enseña el párrafo actual"
    assert "1 de 3" in html, "el contador dice dónde estás"
    assert "nota · faro.md" in html, "y de dónde salió el texto"
    assert "<audio" in html and "autoplay" in html, "el audio se pide solo"
    assert 'src="/api/lector/audio?documento=1&amp;parrafo=0"' in html


def test_el_reproductor_avisa_que_el_primer_audio_tarda(cliente, tmp_path):
    html = _pantalla(cliente, _documento(cliente, tmp_path))

    assert "puede tardar" in html, "un reproductor mudo sin explicación parece roto"


def test_una_extraccion_que_falla_ensena_el_error_y_no_redirige(cliente, tmp_path):
    respuesta = _guardar(cliente, tmp_path / "no-existe.md")

    assert respuesta.status_code == 200, "un fallo no redirige a ningún reproductor"
    assert "No existe la nota" in respuesta.text
    assert "<audio" not in respuesta.text, "sin texto no hay nada que reproducir"
    assert "Todavía no hay nada para leer" in respuesta.text, "no se guardó nada"


def test_una_direccion_que_no_es_http_se_dice_sin_salir_a_la_red(cliente):
    respuesta = _guardar(cliente, "file:///C:/secreto.txt", tipo="url")

    assert respuesta.status_code == 200
    assert "Sólo se leen direcciones http o https" in respuesta.text


def test_sin_fuente_se_dice_que_falta(cliente):
    respuesta = _guardar(cliente, "")

    assert respuesta.status_code == 200
    assert "Falta la dirección o la ruta" in respuesta.text


def test_un_tipo_desconocido_se_dice_en_vez_de_caer_a_url(cliente):
    respuesta = _guardar(cliente, "algo", tipo="podcast")

    assert respuesta.status_code == 200
    assert "No sé leer" in respuesta.text


# --- El audio: WAV de verdad y sintetizado una sola vez ----------------------


def test_el_audio_es_un_wav(cliente, tmp_path, motor):
    documento = _documento(cliente, tmp_path)

    respuesta = cliente.get(f"/api/lector/audio?documento={documento}&parrafo=0")

    assert respuesta.status_code == 200
    assert respuesta.headers["content-type"] == "audio/wav"
    assert respuesta.content[:4] == b"RIFF"
    assert respuesta.content[8:12] == b"WAVE"
    assert len(motor.llamadas) == 1


def test_el_mismo_parrafo_no_se_sintetiza_dos_veces(cliente, tmp_path, motor):
    documento = _documento(cliente, tmp_path)

    primera = cliente.get(f"/api/lector/audio?documento={documento}&parrafo=0")
    segunda = cliente.get(f"/api/lector/audio?documento={documento}&parrafo=0")

    assert segunda.content == primera.content, "la caché devuelve el mismo WAV"
    assert len(motor.llamadas) == 1, "el mismo párrafo no se sintetiza dos veces"

    otro = cliente.get(f"/api/lector/audio?documento={documento}&parrafo=1")
    assert otro.status_code == 200
    assert len(motor.llamadas) == 2, "un párrafo distinto sí es otra síntesis"


def test_la_velocidad_guardada_es_la_que_se_sintetiza(cliente, tmp_path, motor):
    documento = _documento(cliente, tmp_path)

    cambio = cliente.post(
        "/modulo/lector/velocidad",
        data={"documento": documento, "velocidad": "1.20"},
        follow_redirects=False,
    )
    assert cambio.status_code == 303
    assert "1,20" in _pantalla(cliente, documento)

    cliente.get(f"/api/lector/audio?documento={documento}&parrafo=0")

    assert motor.llamadas[-1][2] == 1.2, "la velocidad del estado llega al motor"


def test_el_audio_de_un_documento_que_no_existe_es_un_404(cliente):
    respuesta = cliente.get("/api/lector/audio?documento=999&parrafo=0")

    assert respuesta.status_code == 404
    assert "el documento no existe" in respuesta.json()["error"]


def test_sin_el_modelo_el_audio_lo_dice_y_no_devuelve_un_wav_vacio(
    cliente, tmp_path, monkeypatch
):
    """El modelo de 326 MB no se baja solo (S3): si falta, se dice."""
    documento = _documento(cliente, tmp_path)
    monkeypatch.setattr(lectura, "_MOTOR", None)
    monkeypatch.setattr(lectura, "MODELO", tmp_path / "kokoro-v1.0.onnx")
    monkeypatch.setattr(lectura, "VOCES", tmp_path / "voices-v1.0.bin")

    respuesta = cliente.get(f"/api/lector/audio?documento={documento}&parrafo=0")

    assert respuesta.status_code == 503
    assert "descargarlo primero" in respuesta.json()["error"]


def test_el_audio_de_un_parrafo_que_no_existe_es_un_404(cliente, tmp_path):
    documento = _documento(cliente, tmp_path)

    respuesta = cliente.get(f"/api/lector/audio?documento={documento}&parrafo=99")

    assert respuesta.status_code == 404
    assert "no tiene un párrafo 100" in respuesta.json()["error"]


# --- Avanzar y velocidad -----------------------------------------------------


def test_avanzar_mueve_el_parrafo_y_se_queda_en_el_ultimo(cliente, tmp_path):
    documento = _documento(cliente, tmp_path)

    respuesta = cliente.post(
        "/modulo/lector/avanzar",
        data={"documento": documento, "delta": "1"},
        follow_redirects=False,
    )
    assert respuesta.status_code == 303
    html = cliente.get(respuesta.headers["location"]).text
    assert "2 de 3" in html
    assert "Segundo párrafo." in html

    for _ in range(4):
        respuesta = cliente.post(
            "/modulo/lector/avanzar",
            data={"documento": documento, "delta": "1"},
            follow_redirects=False,
        )
    html = cliente.get(respuesta.headers["location"]).text
    assert "3 de 3" in html, "en el último párrafo se queda, no se sale"
    assert "Tercero." in html


def test_retroceder_tampoco_se_sale_del_documento(cliente, tmp_path):
    documento = _documento(cliente, tmp_path)

    for _ in range(3):
        respuesta = cliente.post(
            "/modulo/lector/avanzar",
            data={"documento": documento, "delta": "-1"},
            follow_redirects=False,
        )

    html = cliente.get(respuesta.headers["location"]).text
    assert "1 de 3" in html
    assert "Primer párrafo." in html


def test_una_velocidad_invalida_ensena_el_error_y_no_rompe(cliente, tmp_path):
    documento = _documento(cliente, tmp_path)

    fuera = cliente.post(
        "/modulo/lector/velocidad",
        data={"documento": documento, "velocidad": "9.99"},
        follow_redirects=False,
    )
    assert fuera.status_code == 200, "un error de dominio no es un 500"
    assert "velocidad fuera de rango" in fuera.text
    assert "1 de 3" in fuera.text, "el párrafo no se pierde por un error de velocidad"

    texto = cliente.post(
        "/modulo/lector/velocidad",
        data={"documento": documento, "velocidad": "rápido"},
        follow_redirects=False,
    )
    assert texto.status_code == 200
    assert "velocidad no válida" in texto.text


# --- Un documento que no existe ----------------------------------------------


def test_un_documento_que_no_existe_ensena_el_error_y_no_rompe(cliente):
    html = _pantalla(cliente, "999")

    assert "el documento no existe" in html
    assert "<audio" not in html, "no se inventa un reproductor vacío"


def test_un_documento_que_no_es_un_numero_ensena_el_error(cliente):
    html = _pantalla(cliente, "abc")

    assert "no es un número de documento" in html


# --- Sin JavaScript, y sin romper lo que ya estaba ---------------------------


def test_la_pantalla_no_tiene_javascript(cliente, tmp_path):
    vacia = _pantalla(cliente)
    reproductor = _pantalla(cliente, _documento(cliente, tmp_path))

    for html in (vacia, reproductor):
        assert "<script" not in html
        assert "javascript:" not in html
        assert "onclick" not in html


def test_el_lector_aparece_en_el_nav_de_todos_los_modulos(cliente):
    html = _pantalla(cliente)

    assert 'href="/modulo/lector"' in html, "el módulo está en el nav del shell"
    assert 'aria-current="page"' in html, "y se marca como la pantalla actual"


def test_la_portada_y_el_estado_siguen_abriendo(cliente):
    """El shell no cambia: las rutas de siempre responden igual."""
    assert cliente.get("/").status_code == 200
    assert cliente.get("/estado").status_code == 200
