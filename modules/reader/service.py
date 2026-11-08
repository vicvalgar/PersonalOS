"""Lector en voz alta: sacar el texto de un artículo, un PDF o una nota, y leerlo.

Decisiones que no son de estilo (specs S2 y S3 de `odd/tasks/reader-tts.md`):

  - **Tres fuentes, nada más**: URL, PDF local y nota del vault. Ni RSS, ni
    podcasts, ni EPUB.
  - **Local primero**: la única llamada que sale del equipo es `extraer_url`, con
    un plazo de 4 s y su propio `User-Agent`. La extracción y la síntesis ocurren
    en la máquina; el modelo de voz no se descarga solo.
  - **Nunca se inventa texto**: si la página no tiene artículo legible, si el PDF
    es un escaneo sin capa de texto o si la nota no existe, `parrafos` queda
    vacío y `error` dice qué pasó. Un documento vacío presentado como éxito es
    peor que un error.
  - **El PDF se lee donde está**: nunca se copia ni se mueve el archivo del
    usuario (regla dura 3).

Sin FastAPI y sin Jinja: este archivo se prueba solo, y por eso se prueba.
"""

from __future__ import annotations

import io
import json
import re
import urllib.parse
import urllib.request
import wave
from pathlib import Path

# Plazo corto a propósito: esto se pide al abrir una pantalla y una red colgada
# no puede dejar la página esperando.
PLAZO = 4.0
AGENTE = "VictorIA/0.1"

# El mismo motivo en los tres caminos en que trafilatura no encuentra artículo:
# repetirlo sería la forma de que se digan distinto sin querer.
SIN_ARTICULO = "La página no tiene un artículo legible: no hay texto que leer"

# El modelo y las voces de Kokoro viven en el repo, ya descargados. Si faltan, se
# dice: bajarlos en silencio sería una salida a la red que el usuario no pidió.
CARPETA_MODELO = Path(__file__).resolve().parents[2] / "data" / "models" / "kokoro"
MODELO = CARPETA_MODELO / "kokoro-v1.0.onnx"
VOCES = CARPETA_MODELO / "voices-v1.0.bin"

VOZ_POR_DEFECTO = "ef_dora"

# `[[destino|texto]]` o `[[destino]]`, con el `!` de las incrustaciones delante.
ENLACE_OBSIDIAN = re.compile(r"!?\[\[([^\[\]]+)\]\]")
# Marca de encabezado Markdown: `#`, `##`... y el espacio que la sigue.
ENCABEZADO = re.compile(r"^#{1,6}\s+")

# El motor de Kokoro pesa 326 MB y tarda ~1 s en cargar: se carga una vez por
# proceso y se reutiliza. `None` significa «todavía no».
_MOTOR = None


# --- La forma común de lo extraído -------------------------------------------

def _vacio(fuente: str, error: str) -> dict:
    """El resultado de un fallo: sin título, sin párrafos y con el motivo.

    Es el único sitio que construye un resultado fallido, para que los tres
    `extraer_*` devuelvan siempre la misma forma.
    """
    return {"titulo": "", "parrafos": [], "fuente": fuente, "error": error}


def _fuente(etiqueta: str, origen: str = "") -> str:
    """Etiqueta legible más el origen: `"artículo · elpais.com"`, `"PDF · a.pdf"`."""
    return f"{etiqueta} · {origen}" if origen else etiqueta


def _parrafos(texto: str, titulo: str = "") -> list[str]:
    """Líneas con texto, en orden, ya sin espacios sobrantes.

    Se cae la línea que repite el título (leerlo dos veces no aporta) y la marca
    de encabezado Markdown: un `#` leído en voz alta no es texto del documento.
    """
    limpios = []
    for linea in texto.splitlines():
        linea = ENCABEZADO.sub("", linea.strip()).strip()
        if linea and linea != titulo:
            limpios.append(linea)
    return limpios


# --- Artículo web -------------------------------------------------------------

def _traer(url: str, *, timeout: float = PLAZO) -> bytes:
    """El HTML de la URL. La única salida a la red de todo el módulo."""
    peticion = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
        return respuesta.read()


def _dominio(url: str) -> str:
    """El dominio de la URL, sin `www.`. Cadena vacía si no se puede leer."""
    try:
        return urllib.parse.urlsplit(url).netloc.removeprefix("www.")
    except ValueError:
        return ""


def extraer_url(url: str, *, transporte=None, timeout: float = PLAZO) -> dict:
    """El artículo de una URL, ya en párrafos.

    `transporte` se inyecta para poder probar sin red: recibe la URL y el plazo,
    y devuelve el HTML en bytes o en texto. Por defecto es `_traer`, que es la
    única función del módulo que abre un socket.

    Nunca levanta: un fallo de red, un HTML roto o una página sin artículo
    legible vuelven como `error` en español y `parrafos` vacío.
    """
    fuente = _fuente("artículo", _dominio(url))
    traer = transporte or _traer
    try:
        crudo = traer(url, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - sin red, se dice y se sigue
        return _vacio(fuente, f"No se pudo descargar el artículo: {type(exc).__name__}")

    if isinstance(crudo, bytes):
        try:
            html = crudo.decode("utf-8", errors="replace")
        except Exception as exc:  # noqa: BLE001 - una codificación rara no rompe
            return _vacio(fuente, f"No se pudo leer el HTML: {type(exc).__name__}")
    else:
        html = crudo if isinstance(crudo, str) else ""

    if not html.strip():
        return _vacio(fuente, "La página llegó vacía")

    try:
        # `trafilatura` decide qué es artículo y qué es menú, cabecera o pie.
        import trafilatura

        crudo_json = trafilatura.extract(
            html, output_format="json", with_metadata=True
        )
    except Exception as exc:  # noqa: BLE001 - una página hostil no rompe la app
        return _vacio(fuente, f"No se pudo extraer el texto: {type(exc).__name__}")

    if not crudo_json:
        return _vacio(fuente, SIN_ARTICULO)

    try:
        datos = json.loads(crudo_json)
    except (TypeError, ValueError):
        return _vacio(fuente, SIN_ARTICULO)

    if not isinstance(datos, dict):
        return _vacio(fuente, SIN_ARTICULO)

    titulo = datos.get("title") or ""
    titulo = titulo.strip() if isinstance(titulo, str) else ""
    texto = datos.get("text") or ""
    parrafos = _parrafos(texto if isinstance(texto, str) else "", titulo)
    if not parrafos:
        return _vacio(fuente, SIN_ARTICULO)

    return {"titulo": titulo, "parrafos": parrafos, "fuente": fuente, "error": ""}


# --- PDF ----------------------------------------------------------------------

def _titulo_pdf(lector) -> str:
    """El título de los metadatos del PDF, o `""`. Nunca levanta."""
    try:
        metadatos = lector.metadata
        titulo = getattr(metadatos, "title", None)
    except Exception:  # noqa: BLE001 - metadatos rotos son habituales
        return ""
    return titulo.strip() if isinstance(titulo, str) else ""


def extraer_pdf(ruta: Path) -> dict:
    """El texto de un PDF local, leído **donde está**: no se copia ni se mueve.

    Un PDF escaneado no tiene capa de texto y no hay nada que leer: eso es un
    error dicho en español, no un documento vacío que parece haber funcionado.
    """
    ruta = Path(ruta)
    fuente = _fuente("PDF", ruta.name)
    if not ruta.is_file():
        return _vacio(fuente, f"No existe el PDF: {ruta.name}")

    try:
        from pypdf import PdfReader

        lector = PdfReader(str(ruta))
        titulo = _titulo_pdf(lector)
        paginas = [pagina.extract_text() or "" for pagina in lector.pages]
    except Exception as exc:  # noqa: BLE001 - un PDF roto no rompe la app
        return _vacio(fuente, f"No se pudo leer el PDF: {type(exc).__name__}")

    parrafos = _parrafos("\n".join(paginas), titulo)
    if not parrafos:
        return _vacio(
            fuente,
            "El PDF no tiene texto: parece un escaneo de imágenes y no hay nada "
            "que leer sin OCR",
        )
    return {"titulo": titulo, "parrafos": parrafos, "fuente": fuente, "error": ""}


# --- Nota del vault -----------------------------------------------------------

def _sin_frontmatter(texto: str) -> str:
    """El cuerpo de la nota, sin el bloque YAML de arriba.

    Sólo se quita si el archivo **empieza** por `---` y hay una línea de cierre:
    si no hay cierre, no era frontmatter y se deja tal cual.
    """
    lineas = texto.lstrip("\ufeff").splitlines()
    if not lineas or lineas[0].strip() != "---":
        return "\n".join(lineas)
    for i, linea in enumerate(lineas[1:], start=1):
        if linea.strip() in ("---", "..."):
            return "\n".join(lineas[i + 1:])
    return "\n".join(lineas)


def _texto_enlace(bloque: str) -> str:
    """`destino|texto` -> `texto`; `destino#sección` -> `destino`.

    Se queda lo que se lee: el alias si lo hay, y si no el destino sin la
    sección ni la extensión.
    """
    destino, _, alias = bloque.partition("|")
    if alias.strip():
        return alias.strip()
    return destino.split("#")[0].strip().removesuffix(".md")


def _sin_enlaces(texto: str) -> str:
    """Cambia cada `[[enlace]]` por su texto, dejando el resto igual."""
    return ENLACE_OBSIDIAN.sub(lambda m: _texto_enlace(m.group(1)), texto)


def _titulo_nota(cuerpo: str, ruta: Path) -> str:
    """El primer encabezado de nivel 1, o el nombre del archivo si no hay."""
    for linea in cuerpo.splitlines():
        limpia = linea.strip()
        if limpia.startswith("# "):
            return limpia[2:].strip()
    return ruta.stem


def extraer_nota(ruta: Path) -> dict:
    """El texto de una nota de Obsidian, sin frontmatter y sin enlaces.

    `[[enlaces]]` se quedan en su texto y las líneas vacías se caen: lo que
    devuelve esto es lo que se lee en voz alta, no el Markdown.
    """
    ruta = Path(ruta)
    fuente = _fuente("nota", ruta.name)
    if not ruta.is_file():
        return _vacio(fuente, f"No existe la nota: {ruta.name}")

    try:
        crudo = ruta.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return _vacio(fuente, f"No se pudo leer la nota: {type(exc).__name__}")

    cuerpo = _sin_frontmatter(crudo)
    titulo = _titulo_nota(cuerpo, ruta)
    parrafos = _parrafos(_sin_enlaces(cuerpo), titulo)
    if not parrafos:
        return _vacio(fuente, "La nota no tiene texto que leer")
    return {"titulo": titulo, "parrafos": parrafos, "fuente": fuente, "error": ""}


# --- Síntesis ----------------------------------------------------------------

def _cargar_motor():
    """El motor de Kokoro, cargado una sola vez por proceso.

    Si falta el modelo o las voces, se dice y se para: bajarlos en silencio sería
    una salida a la red que el usuario no pidió (S3).
    """
    global _MOTOR
    if _MOTOR is None:
        faltan = [ruta.name for ruta in (MODELO, VOCES) if not ruta.is_file()]
        if faltan:
            raise RuntimeError(
                f"Falta el modelo de voz de Kokoro ({', '.join(faltan)}). "
                f"Hay que descargarlo primero en {CARPETA_MODELO}: el lector no "
                f"lo baja solo."
            )
        from kokoro_onnx import Kokoro

        _MOTOR = Kokoro(str(MODELO), str(VOCES))
    return _MOTOR


def _wav(muestras, frecuencia: int) -> bytes:
    """Muestras float (-1..1) en un WAV PCM de 16 bits, mono, en memoria."""
    import numpy as np

    pcm = (np.asarray(muestras, dtype="float32") * 32767).astype("int16").tobytes()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as salida:
        salida.setnchannels(1)
        salida.setsampwidth(2)
        salida.setframerate(int(frecuencia))
        salida.writeframes(pcm)
    return buffer.getvalue()


def sintetizar(
    texto: str,
    *,
    voz: str = VOZ_POR_DEFECTO,
    velocidad: float = 1.0,
    motor=None,
) -> tuple[bytes, int]:
    """Texto a voz con Kokoro. Devuelve `(wav, frecuencia)`, no una ruta.

    El WAV completo viaja en memoria porque quien lo sirve es una respuesta HTTP
    y quien lo guarda decide dónde: este módulo no escribe archivos del usuario.

    `motor` se inyecta para probar sin el modelo de 326 MB. Sin él se carga el de
    Kokoro, una sola vez por proceso, y se reutiliza en las llamadas siguientes.

    Levanta `ValueError` si no hay texto y `RuntimeError` si falta el modelo: son
    fallos del programa, no del documento, y quien llama tiene que enterarse.
    """
    limpio = (texto or "").strip()
    if not limpio:
        raise ValueError("No hay texto para sintetizar")

    motor = motor if motor is not None else _cargar_motor()
    muestras, frecuencia = motor.create(limpio, voice=voz, speed=velocidad, lang="es")
    return _wav(muestras, frecuencia), int(frecuencia)
