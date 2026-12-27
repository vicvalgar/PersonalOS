"""Tests de la extracción del Reader (S2) y de la síntesis (S3).

Ninguno toca la red: el transporte del artículo y el motor de voz se inyectan.
Los PDF se construyen aquí con `pypdf`, así que no hay binarios en el repo.

Lo que se prueba es lo que puede romperse en silencio: que un fallo vuelva como
`error` y no como excepción, que no se invente texto cuando no hay, y que el
modelo de 326 MB se cargue una sola vez.
"""

from __future__ import annotations

import io
import sys
import types
import wave
from pathlib import Path

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from modules.reader import service

# Un artículo como los de verdad: con menú, pie y párrafos de longitud normal.
# Los párrafos son largos a propósito: con muy poco texto, trafilatura usa su
# extractor de reserva, que junta todo en un solo bloque.
HTML_ARTICULO = """<!doctype html>
<html lang="es">
<head><title>El faro de Trafalgar</title></head>
<body>
<nav><a href="/">Inicio</a><a href="/mar">Mar</a></nav>
<article>
<h1>El faro de Trafalgar</h1>
<p>El faro se levanta sobre una roca baja, a pocos metros del agua, y lleva encendido desde 1860 sin faltar una sola noche.</p>
<p>Su luz alcanza veinte millas y gira cada doce segundos: quien navega la costa lo busca en la oscuridad antes que ninguna otra cosa.</p>
</article>
<footer><p>Diario del Sur, 2026</p></footer>
</body></html>"""

PARRAFOS_ARTICULO = [
    "El faro se levanta sobre una roca baja, a pocos metros del agua, y lleva "
    "encendido desde 1860 sin faltar una sola noche.",
    "Su luz alcanza veinte millas y gira cada doce segundos: quien navega la "
    "costa lo busca en la oscuridad antes que ninguna otra cosa.",
]


def transporte(html: str = HTML_ARTICULO, *, falla: Exception | None = None):
    """Un transporte falso que apunta lo que le piden y no abre ningún socket."""
    llamadas: list[tuple[str, float]] = []

    def traer(url, timeout=service.PLAZO):
        llamadas.append((url, timeout))
        if falla is not None:
            raise falla
        return html.encode("utf-8")

    traer.llamadas = llamadas
    return traer


def escribir_pdf(ruta: Path, texto: str) -> Path:
    """Un PDF mínimo con capa de texto real, escrito con `pypdf`.

    Con `texto` vacío queda una página en blanco: es el caso del escaneo, que no
    tiene capa de texto y por eso no hay nada que leer.
    """
    escritor = PdfWriter()
    pagina = escritor.add_blank_page(width=595, height=842)
    fuente = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        }
    )
    pagina[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): fuente})}
    )
    if texto:
        flujo = DecodedStreamObject()
        flujo.set_data(f"BT /F1 12 Tf 72 720 Td ({texto}) Tj ET".encode("latin-1"))
        pagina[NameObject("/Contents")] = escritor._add_object(flujo)
    buffer = io.BytesIO()
    escritor.write(buffer)
    ruta.write_bytes(buffer.getvalue())
    return ruta


class MotorFalso:
    """El motor de voz, sin el modelo de 326 MB ni ONNX."""

    def __init__(self) -> None:
        self.llamadas: list[tuple[str, str, float, str]] = []

    def create(self, texto, *, voice, speed, lang):
        self.llamadas.append((texto, voice, speed, lang))
        return [0.0, 0.25, -0.25, 0.5], 24000


# --- Artículo web -------------------------------------------------------------

def test_un_articulo_bien_formado_da_titulo_y_parrafos():
    r = service.extraer_url(
        "https://www.diariodelsur.es/mar/faro", transporte=transporte()
    )

    assert r["error"] == ""
    assert r["titulo"] == "El faro de Trafalgar"
    assert r["parrafos"] == PARRAFOS_ARTICULO, (
        "el menú y el pie no son artículo, y el h1 no se lee dos veces"
    )
    assert r["fuente"] == "artículo · diariodelsur.es"
    assert r["origen"] == "https://www.diariodelsur.es/mar/faro"


def test_la_peticion_lleva_el_plazo_corto_y_la_url_pedida():
    traer = transporte()

    service.extraer_url("https://ejemplo.com/a", transporte=traer)
    service.extraer_url("https://ejemplo.com/b", transporte=traer, timeout=9.0)

    assert traer.llamadas == [
        ("https://ejemplo.com/a", 4.0),
        ("https://ejemplo.com/b", 9.0),
    ], "el plazo por defecto son 4 s: esto se pide al abrir una pantalla"


def test_la_descarga_real_lleva_el_agente_del_proyecto(monkeypatch):
    visto = {}

    class Respuesta:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b"<html></html>"

    def urlopen(peticion, timeout=None):
        visto["cabeceras"] = {k.lower(): v for k, v in peticion.headers.items()}
        visto["timeout"] = timeout
        return Respuesta()

    monkeypatch.setattr(service.urllib.request, "urlopen", urlopen)

    service._traer("https://ejemplo.com/a")

    assert visto["cabeceras"]["user-agent"] == "VictorIA/0.1"
    assert visto["timeout"] == 4.0


def test_si_el_transporte_falla_hay_error_y_no_excepcion():
    r = service.extraer_url(
        "https://ejemplo.com/a", transporte=transporte(falla=OSError("sin red"))
    )

    assert r["parrafos"] == []
    assert r["titulo"] == ""
    assert "No se pudo descargar" in r["error"]
    assert r["fuente"] == "artículo · ejemplo.com", "el origen se sabe aunque falle"


def test_una_pagina_sin_articulo_legible_no_inventa_texto():
    r = service.extraer_url(
        "https://ejemplo.com/vacia",
        transporte=transporte("<html><body><div></div></body></html>"),
    )

    assert r["parrafos"] == []
    assert r["error"] != ""
    assert "artículo legible" in r["error"]


def test_una_pagina_vacia_es_un_error_dicho():
    r = service.extraer_url("https://ejemplo.com/a", transporte=transporte(""))

    assert r["parrafos"] == []
    assert r["error"] == "La página llegó vacía"


# --- PDF ----------------------------------------------------------------------

def test_un_pdf_con_texto_da_parrafos(tmp_path):
    ruta = escribir_pdf(tmp_path / "faro.pdf", "El faro se ve desde la playa.")

    r = service.extraer_pdf(ruta)

    assert r["error"] == ""
    assert r["parrafos"] == ["El faro se ve desde la playa."]
    assert r["fuente"] == "PDF · faro.pdf"
    assert r["titulo"] == "", "sin metadatos no hay título, y no se inventa uno"


def test_un_pdf_escaneado_es_un_error_y_no_un_exito_vacio(tmp_path):
    ruta = escribir_pdf(tmp_path / "escaneo.pdf", "")

    r = service.extraer_pdf(ruta)

    assert r["parrafos"] == []
    assert "escaneo" in r["error"], "un escaneo no es un documento vacío: se dice"


def test_un_pdf_que_no_existe_es_un_error(tmp_path):
    r = service.extraer_pdf(tmp_path / "no-esta.pdf")

    assert r["parrafos"] == []
    assert r["error"] == "No existe el PDF: no-esta.pdf"


def test_el_pdf_se_lee_donde_esta_y_no_se_mueve(tmp_path):
    ruta = escribir_pdf(tmp_path / "faro.pdf", "El faro se ve desde la playa.")

    service.extraer_pdf(ruta)

    assert ruta.is_file(), "el archivo del usuario no se copia ni se mueve"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["faro.pdf"]


# --- Nota del vault -----------------------------------------------------------

NOTA = """---
titulo: El faro
etiquetas: [mar, costa]
---

# El faro de Trafalgar

El faro se levanta sobre una roca baja.

Lo llaman [[Bandeja/notas/la linterna|la linterna]] los pescadores de la zona.

Ver también [[faro]].
"""


def test_una_nota_con_frontmatter_y_enlaces_queda_limpia(tmp_path):
    ruta = tmp_path / "faro.md"
    ruta.write_text(NOTA, encoding="utf-8")

    r = service.extraer_nota(ruta)

    assert r["error"] == ""
    assert r["titulo"] == "El faro de Trafalgar"
    assert r["parrafos"] == [
        "El faro se levanta sobre una roca baja.",
        "Lo llaman la linterna los pescadores de la zona.",
        "Ver también faro.",
    ], "sin frontmatter, sin corchetes y sin líneas vacías"
    assert r["fuente"] == "nota · faro.md"


def test_una_nota_sin_encabezado_usa_el_nombre_del_archivo(tmp_path):
    ruta = tmp_path / "puerto.md"
    ruta.write_text("El puerto abre a las seis.\n", encoding="utf-8")

    r = service.extraer_nota(ruta)

    assert r["titulo"] == "puerto"
    assert r["parrafos"] == ["El puerto abre a las seis."]


def test_una_nota_que_no_existe_es_un_error(tmp_path):
    r = service.extraer_nota(tmp_path / "no-esta.md")

    assert r["parrafos"] == []
    assert r["error"] == "No existe la nota: no-esta.md"


def test_una_nota_sin_texto_es_un_error(tmp_path):
    ruta = tmp_path / "vacia.md"
    ruta.write_text("---\ntitulo: vacía\n---\n\n", encoding="utf-8")

    r = service.extraer_nota(ruta)

    assert r["parrafos"] == []
    assert r["error"] == "La nota no tiene texto que leer"


# --- Síntesis -----------------------------------------------------------------

def test_sintetizar_devuelve_un_wav_completo():
    motor = MotorFalso()

    wav, frecuencia = service.sintetizar("Hola.", motor=motor)

    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"
    assert frecuencia == 24000
    with wave.open(io.BytesIO(wav)) as leido:
        assert leido.getnchannels() == 1
        assert leido.getsampwidth() == 2
        assert leido.getframerate() == 24000
        assert leido.getnframes() == 4
    assert motor.llamadas == [("Hola.", "ef_dora", 1.0, "es")]


def test_la_voz_y_la_velocidad_llegan_al_motor():
    motor = MotorFalso()

    service.sintetizar("  Hola.  ", voz="em_alex", velocidad=0.9, motor=motor)

    assert motor.llamadas == [("Hola.", "em_alex", 0.9, "es")], (
        "el texto va limpio y la voz elegida no se cambia por la de defecto"
    )


def test_sin_texto_no_se_sintetiza():
    with pytest.raises(ValueError):
        service.sintetizar("   ", motor=MotorFalso())


@pytest.fixture()
def modelo_falso(tmp_path, monkeypatch):
    """Un `kokoro_onnx` de mentira en `sys.modules`, con el modelo ya «descargado»."""
    modelo = tmp_path / "kokoro-v1.0.onnx"
    modelo.write_bytes(b"modelo")
    voces = tmp_path / "voices-v1.0.bin"
    voces.write_bytes(b"voces")
    monkeypatch.setattr(service, "MODELO", modelo)
    monkeypatch.setattr(service, "VOCES", voces)
    monkeypatch.setattr(service, "_MOTOR", None)

    class KokoroFalso:
        cargas = 0

        def __init__(self, ruta_modelo, ruta_voces):
            type(self).cargas += 1
            self.rutas = (ruta_modelo, ruta_voces)

        def create(self, texto, *, voice, speed, lang):
            return [0.0, 0.5], 24000

    modulo = types.ModuleType("kokoro_onnx")
    modulo.Kokoro = KokoroFalso
    monkeypatch.setitem(sys.modules, "kokoro_onnx", modulo)
    return KokoroFalso


def test_el_modelo_se_carga_una_sola_vez_entre_dos_llamadas(modelo_falso):
    service.sintetizar("Uno.")
    service.sintetizar("Dos.")

    assert modelo_falso.cargas == 1, "326 MB no se cargan dos veces por proceso"


def test_sin_modelo_la_sintesis_dice_que_hay_que_descargarlo(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "MODELO", tmp_path / "kokoro-v1.0.onnx")
    monkeypatch.setattr(service, "VOCES", tmp_path / "voices-v1.0.bin")
    monkeypatch.setattr(service, "_MOTOR", None)

    with pytest.raises(RuntimeError) as fallo:
        service.sintetizar("Hola.")

    assert "descargarlo primero" in str(fallo.value)
    assert "kokoro-v1.0.onnx" in str(fallo.value)
    assert "voices-v1.0.bin" in str(fallo.value)

def test_una_url_que_no_es_http_no_lee_el_disco():
    """`urlopen` acepta `file://`: una caja de texto no puede leer el disco.

    Sin esta guarda, `extraer_url("file:///C:/Windows/win.ini")` devolvería el
    archivo como si fuera un artículo. No es una hipótesis: `urlopen` lo acepta.
    """
    llamadas = []

    def transporte(*args, **kwargs):
        llamadas.append(args)
        return b"<html><body><p>no deberia llegar</p></body></html>"

    for url in ("file:///C:/Windows/win.ini", "data:text/html,<p>hola</p>", "ftp://x/y"):
        datos = service.extraer_url(url, transporte=transporte)
        assert datos["parrafos"] == [], url
        assert "http" in datos["error"], url

    assert llamadas == [], "el transporte no se llama con un esquema que no es http"


# --- Lo que no es prosa no se lee en voz alta --------------------------------

def test_la_tabla_de_un_articulo_no_se_lee():
    """El infobox no es prosa: leerlo en voz alta es ruido, no contenido."""
    html = b"""<html><body><article>
      <table>
        <tr><td>Obsidiana</td><td></td></tr>
        <tr><td>Categoria</td><td>Mineraloide</td></tr>
        <tr><td>Dureza</td><td>5-6 Mohs</td></tr>
      </table>
      <p>La obsidiana es un vidrio volcanico que se forma al enfriarse la lava muy
      rapido, tanto que los atomos no alcanzan a ordenarse en cristales.</p>
      <p>Su color es oscuro, aunque puede variar segun las impurezas que tenga
      dentro, del verde muy oscuro al claro y hasta el rojizo.</p>
    </article></body></html>"""
    datos = service.extraer_url(
        "https://ejemplo.test/obsidiana", transporte=lambda *a, **k: html)

    assert datos["error"] == ""
    assert len(datos["parrafos"]) == 2, datos["parrafos"]
    assert all("|" not in p for p in datos["parrafos"]), datos["parrafos"]


def test_las_listas_de_enlaces_no_se_leen():
    """Las listas de «Anexo:», «Industria lítica» y compañía no son el artículo."""
    html = b"""<html><body><article>
      <p>La obsidiana se ha usado desde la prehistoria para fabricar herramientas
      cortantes, y su comercio movio rutas enteras durante milenios.</p>
      <ul>
        <li>Anexo:Tipos de rocas</li>
        <li>Industria litica</li>
        <li>Talla litica experimental</li>
      </ul>
    </article></body></html>"""
    datos = service.extraer_url(
        "https://ejemplo.test/x", transporte=lambda *a, **k: html)

    assert len(datos["parrafos"]) == 1, datos["parrafos"]
    assert datos["parrafos"][0].startswith("La obsidiana")


def test_una_marca_de_referencia_no_se_lee():
    """La flecha de vuelta de una nota al pie se leería como «flecha arriba»."""
    datos = service.extraer_url(
        "https://ejemplo.test/y",
        transporte=lambda *a, **k: (
            b"<html><body><article><p>La obsidiana es un vidrio natural de origen "
            b"volcanico que se rompe con fractura concoidea.</p></article></body></html>"),
    )
    assert len(datos["parrafos"]) == 1

    # Y la marca suelta, que trafilatura deja en su propio renglón.
    assert service._parrafos("Una frase real del articulo.\n\u2191\n- \u2191 Technics. oswaldsmillaudio.com") == [
        "Una frase real del articulo."
    ]


def test_una_vineta_con_prosa_se_queda_sin_la_vineta():
    """La sección «en la cultura popular» viene como lista y es contenido.

    Mirar sólo la longitud de la viñeta borraba esa sección entera: 63 renglones
    del artículo de la obsidiana, con Minecraft y Juego de Tronos dentro.
    """
    limpios = service._parrafos(
        "La obsidiana es un vidrio volcanico.\n"
        "- En el videojuego Minecraft, la obsidiana es uno de los materiales mas duros.\n"
        "- Anexo:Tipos de rocas\n"
        "- En la aplicacion de idiomas Duolingo, es una de las ligas alcanzables.\n"
        "- \u2191 D Harper. obsidian. Etymology online. 2012-06-17\n"
        "- 1 2 Obsidian. Mindat.org"
    )

    assert limpios == [
        "La obsidiana es un vidrio volcanico.",
        "En el videojuego Minecraft, la obsidiana es uno de los materiales mas duros.",
        "En la aplicacion de idiomas Duolingo, es una de las ligas alcanzables.",
    ]


def test_rate_edge_y_sintetizar_edge_recogen_mp3():
    assert service._rate_edge(1.0) == "+0%"
    assert service._rate_edge(1.15) == "+15%"
    assert service._rate_edge(0.90) == "-10%"

    class ComunicadorFalso:
        async def stream(self):
            yield {"type": "WordBoundary", "text": "Hola"}
            yield {"type": "audio", "data": b"MP3-1-"}
            yield {"type": "audio", "data": b"MP3-2"}

    audio = service.sintetizar_edge("Hola mundo.", comunicador=ComunicadorFalso())
    assert audio == b"MP3-1-MP3-2"


def test_audio_cacheado_usa_edge_si_falta_kokoro(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "_MOTOR", None)
    monkeypatch.setattr(service, "MODELO", tmp_path / "kokoro-v1.0.onnx")
    monkeypatch.setattr(service, "VOCES", tmp_path / "voices-v1.0.bin")

    class ComunicadorFalso:
        calls = 0

        async def stream(self):
            type(self).calls += 1
            yield {"type": "audio", "data": b"MP3-BYTES"}

    a1, mime1 = service.audio_cacheado(
        "Párrafo uno.", velocidad="1.05", carpeta=tmp_path, comunicador=ComunicadorFalso()
    )
    a2, mime2 = service.audio_cacheado(
        "Párrafo uno.", velocidad="1.05", carpeta=tmp_path, comunicador=ComunicadorFalso()
    )

    assert mime1 == mime2 == "audio/mpeg"
    assert a1 == a2 == b"MP3-BYTES"
    assert ComunicadorFalso.calls == 1
