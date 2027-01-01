"""Lector en voz alta: sacar el texto de un artículo, un PDF o una nota, y leerlo.

Decisiones que no son de estilo (specs S2, S3 y S4 de `odd/tasks/reader-tts.md`):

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
  - **El estado vive en SQLite, no en el navegador** (S4): el párrafo y la
    velocidad sobreviven a cerrar la app. La velocidad es texto de dos
    decimales, nunca `float`, por el mismo motivo que el dinero: un float ya
    perdió precisión antes de llegar.

Sin FastAPI y sin Jinja: este archivo se prueba solo, y por eso se prueba.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import io
import json
import re
import sqlite3
import urllib.parse
import urllib.request
import wave
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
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
VOZ_EDGE_POR_DEFECTO = "es-ES-ElviraNeural"

# El WAV de cada párrafo se guarda aquí, al lado del modelo y dentro de `data/`
# (ignorado por git): es caché, no fuente. La app pasa su propia carpeta, sacada
# de `config.datos`, para que otro equipo o un test no escriban en el repo.
CACHE = CARPETA_MODELO / "cache"

# Un WAV siempre lleva 44 bytes de cabecera. Un archivo más corto es una escritura
# a medias: se trata como si no estuviera en vez de servir medio segundo mudo.
MINIMO_WAV = 44

# La velocidad de lectura se guarda como texto de dos decimales, nunca como
# `float`: es la misma regla que el dinero (S4). Los límites se comparan en
# `Decimal`, así que `"1.20"` es exactamente el máximo y no un poco menos.
VELOCIDAD_POR_DEFECTO = "1.00"
VELOCIDAD_MINIMA = "0.90"
VELOCIDAD_MAXIMA = "1.20"
_DOS_DECIMALES = Decimal("0.01")

# `[[destino|texto]]` o `[[destino]]`, con el `!` de las incrustaciones delante.
ENLACE_OBSIDIAN = re.compile(r"!?\[\[([^\[\]]+)\]\]")
# Marca de encabezado Markdown: `#`, `##`... y el espacio que la sigue.
ENCABEZADO = re.compile(r"^#{1,6}\s+")
# `trafilatura` deja las listas como renglones con viñeta. Una viñeta puede ser
# dos cosas muy distintas y hay que separarlas: prosa («- En el videojuego
# Minecraft, la obsidiana es...») o ruido («- Anexo:Tipos de rocas»).
VINETA = re.compile(r"^[-*•]\s+")
# Referencia al pie: la flecha de vuelta o la numeración «1 2 Autor...».
REFERENCIA = re.compile(r"^(?:\u2191|\d+\s+\d+\s)")
# Un renglón que termina una frase es prosa; uno que no, es una etiqueta.
FIN_DE_FRASE = re.compile(r"[.!?…:]\s*$")
# Debajo de esto, una viñeta sin punto final es navegación, no contenido.
CORTO = 60

# El motor de Kokoro pesa 326 MB y tarda ~1 s en cargar: se carga una vez por
# proceso y se reutiliza. `None` significa «todavía no».
_MOTOR = None


# --- El estado de la cola (S4) ------------------------------------------------

TABLAS = [
    """
    CREATE TABLE IF NOT EXISTS reader_documento (
        id     INTEGER PRIMARY KEY AUTOINCREMENT,
        titulo TEXT NOT NULL,
        fuente TEXT NOT NULL,
        origen TEXT NOT NULL,   -- la URL o la ruta de la que salió, si se sabe
        creado TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS reader_parrafo (
        documento_id INTEGER NOT NULL,
        orden        INTEGER NOT NULL,   -- 0 es el primero, como `parrafo`
        texto        TEXT NOT NULL,
        PRIMARY KEY (documento_id, orden)
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS reader_estado (
        documento_id INTEGER PRIMARY KEY,
        parrafo      INTEGER NOT NULL,
        velocidad    TEXT NOT NULL,      -- dos decimales, nunca float
        actualizado  TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS reader_resumen (
        documento_id  INTEGER PRIMARY KEY,
        resumen       TEXT NOT NULL,
        proveedor     TEXT NOT NULL DEFAULT '',
        modelo        TEXT NOT NULL DEFAULT '',
        clasificacion TEXT NOT NULL DEFAULT 'private',
        creado        TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS reader_cita (
        id             INTEGER PRIMARY KEY AUTOINCREMENT,
        documento_id   INTEGER NOT NULL,
        parrafo_indice INTEGER NOT NULL,
        texto          TEXT NOT NULL,
        nota           TEXT NOT NULL DEFAULT '',
        creado         TEXT NOT NULL
    );
    """,
]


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
        if not linea or linea == titulo:
            continue
        if linea.startswith("\u2191"):
            continue

        vineta = VINETA.match(linea)
        if vineta:
            resto = linea[vineta.end():].strip()
            if REFERENCIA.match(resto):
                continue
            # Una viñeta corta y sin punto final es una etiqueta de navegación.
            # Una viñeta con prosa se queda, sin la viñeta: la sección «en la
            # cultura popular» de un artículo viene así y es contenido de verdad.
            # Mirar sólo la longitud borraría esa sección entera.
            if len(resto) < CORTO and not FIN_DE_FRASE.search(resto):
                continue
            linea = resto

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
    esquema = urllib.parse.urlsplit(url).scheme.lower()
    if esquema not in ("http", "https"):
        # `urlopen` acepta `file://` y `data:`. Un lector de artículos no tiene
        # por qué leer un archivo local ni decodificar un `data:` que le pasen
        # como si fuera una página: eso convierte una caja de texto en una
        # lectura arbitraria del disco.
        return _vacio(
            fuente,
            f"Sólo se leen direcciones http o https, no {esquema or 'sin esquema'}",
        )

    traer = transporte or _traer
    try:
        crudo = traer(url, timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - sin red, se dice y se sigue
        motivo = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
        return _vacio(fuente, f"No se pudo descargar el artículo: {motivo}")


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

        # `favor_precision` y `include_tables=False` no son preferencias: son la
        # diferencia entre leer un artículo y leer su infobox. En un artículo de
        # Wikipedia bajan de 129 párrafos a 86, y los de menos de 60 caracteres
        # de 54 a 11. El resto lo quita `_parrafos`.
        crudo_json = trafilatura.extract(
            html,
            output_format="json",
            with_metadata=True,
            include_tables=False,
            favor_precision=True,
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

    return {"titulo": titulo, "parrafos": parrafos, "fuente": fuente, "origen": url, "error": ""}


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
    try:
        import numpy as np

        pcm = (np.asarray(muestras, dtype="float32") * 32767).astype("int16").tobytes()
    except ImportError:
        from array import array

        pcm = array(
            "h",
            (max(-32768, min(32767, int(float(x) * 32767))) for x in muestras),
        ).tobytes()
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


def clave_audio(texto: str, voz: str, velocidad: str) -> str:
    """El nombre del WAV: el hash de (texto, voz, velocidad).

    La velocidad entra como texto, que es su forma canónica en este proyecto
    (S4), y se normaliza antes de hashear: `"1.1"` y `"1.10"` son el mismo
    número, suenan igual y comparten archivo. El texto se limpia igual que en
    `sintetizar`, para que la clave sea la del texto que se lee de verdad.
    """
    exacta = _velocidad_texto(velocidad)
    carga = json.dumps([(texto or "").strip(), voz, exacta], ensure_ascii=False)
    return hashlib.sha256(carga.encode("utf-8")).hexdigest()


def sintetizar_cacheado(
    texto: str,
    *,
    voz: str = VOZ_POR_DEFECTO,
    velocidad: str = VELOCIDAD_POR_DEFECTO,
    motor=None,
    carpeta: Path | None = None,
) -> bytes:
    """El WAV del texto, sintetizado sólo la primera vez.

    La síntesis es lo caro (RTF ~5 en este equipo, o sea cinco segundos de CPU
    por cada segundo de audio): el mismo párrafo, a la misma voz y la misma
    velocidad, no se vuelve a sintetizar. El archivo se escribe con otro nombre
    y se renombra, así una respuesta nunca sirve un WAV a medio escribir.

    La velocidad entra como texto de dos decimales, igual que en el estado (S4),
    y se normaliza antes de hashear y antes de pasarla al motor: una velocidad
    fuera de rango o un `float` se rechazan con `ErrorLector`, no se recortan.

    `carpeta` se inyecta para que la app y los tests elijan dónde va la caché;
    por defecto es `CACHE`, al lado del modelo. Levanta lo mismo que
    `sintetizar`: `ValueError` si no hay texto y `RuntimeError` si falta el
    modelo, porque son fallos del programa y quien llama tiene que enterarse.
    """
    limpio = (texto or "").strip()
    if not limpio:
        raise ValueError("No hay texto para sintetizar")

    destino = Path(carpeta) if carpeta is not None else CACHE
    ruta = destino / f"{clave_audio(limpio, voz, velocidad)}.wav"
    if ruta.is_file() and ruta.stat().st_size > MINIMO_WAV:
        return ruta.read_bytes()

    wav, _ = sintetizar(
        limpio, voz=voz, velocidad=float(_velocidad_texto(velocidad)), motor=motor
    )
    destino.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_bytes(wav)
    temporal.replace(ruta)
    return wav


def _edge_disponible() -> bool:
    """True si `edge_tts` está instalado en este entorno."""
    return importlib.util.find_spec("edge_tts") is not None


def _rate_edge(velocidad: float) -> str:
    """Convierte multiplicador (`1.1`) al formato porcentual de Edge TTS (`+10%`)."""
    porcentaje = round((float(velocidad) - 1.0) * 100)
    return f"{porcentaje:+d}%"


async def _recoger_edge(comunicador) -> bytes:
    """Concatena los trozos de audio entregados por `edge_tts.Communicate.stream()`."""
    trozos: list[bytes] = []
    async for trozo in comunicador.stream():
        if trozo.get("type") == "audio" and trozo.get("data"):
            trozos.append(trozo["data"])
    audio = b"".join(trozos)
    if not audio:
        raise RuntimeError("Edge TTS no devolvió audio")
    return audio


def _ejecutar_async(coro):
    """Ejecuta una corrutina incluso si ya existe un bucle en este hilo."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def sintetizar_edge(
    texto: str,
    *,
    voz: str = VOZ_EDGE_POR_DEFECTO,
    velocidad: float = 1.0,
    comunicador=None,
) -> bytes:
    """Texto a voz MP3 con Edge TTS (`es-ES-ElviraNeural` por defecto)."""
    limpio = (texto or "").strip()
    if not limpio:
        raise ValueError("No hay texto para sintetizar")

    if comunicador is None:
        if not _edge_disponible():
            raise RuntimeError("Falta instalar edge-tts para sintetizar audio")
        import edge_tts

        comunicador = edge_tts.Communicate(limpio, voice=voz, rate=_rate_edge(velocidad))

    try:
        return _ejecutar_async(_recoger_edge(comunicador))
    except RuntimeError:
        raise
    except Exception as exc:  # noqa: BLE001 - fallo externo vuelve como RuntimeError
        raise RuntimeError(
            f"No se pudo sintetizar audio con Edge TTS: {type(exc).__name__}: {exc}"
        ) from exc


def audio_cacheado(
    texto: str,
    *,
    voz: str = VOZ_POR_DEFECTO,
    voz_edge: str = VOZ_EDGE_POR_DEFECTO,
    velocidad: str = VELOCIDAD_POR_DEFECTO,
    motor=None,
    carpeta: Path | None = None,
    comunicador=None,
) -> tuple[bytes, str]:
    """Devuelve `(bytes, media_type)` del párrafo, priorizando Kokoro local y cayendo a Edge TTS.

    Si Kokoro está cargado o sus archivos están descargados, devuelve WAV
    (`audio/wav`). En entornos ligeros sin modelo Kokoro (como el servidor móvil),
    usa Edge TTS (`audio/mpeg`) y lo cachea por hash de `(texto, voz, velocidad)`.
    """
    limpio = (texto or "").strip()
    if not limpio:
        raise ValueError("No hay texto para sintetizar")

    exacta = _velocidad_texto(velocidad)
    kokoro_listo = (
        motor is not None
        or _MOTOR is not None
        or (MODELO.is_file() and VOCES.is_file())
    )
    if kokoro_listo:
        return (
            sintetizar_cacheado(
                limpio, voz=voz, velocidad=exacta, motor=motor, carpeta=carpeta
            ),
            "audio/wav",
        )

    if comunicador is not None or _edge_disponible():
        destino = Path(carpeta) if carpeta is not None else CACHE
        ruta = destino / f"{clave_audio(limpio, voz_edge, exacta)}.mp3"
        if ruta.is_file() and ruta.stat().st_size > 0:
            return ruta.read_bytes(), "audio/mpeg"

        mp3 = sintetizar_edge(
            limpio, voz=voz_edge, velocidad=float(exacta), comunicador=comunicador
        )
        destino.mkdir(parents=True, exist_ok=True)
        temporal = ruta.with_name(ruta.name + ".tmp")
        temporal.write_bytes(mp3)
        temporal.replace(ruta)
        return mp3, "audio/mpeg"

    return (
        sintetizar_cacheado(
            limpio, voz=voz, velocidad=exacta, motor=motor, carpeta=carpeta
        ),
        "audio/wav",
    )


# --- Cola y estado (S4) -------------------------------------------------------

class ErrorLector(ValueError):
    """Un documento o una velocidad que no se puede guardar.

    Nunca se corrige en silencio: un documento vacío presentado como éxito, o
    una velocidad recortada sin decirlo, mienten sobre lo que se va a leer.
    """


def _velocidad_texto(valor: object) -> str:
    """La velocidad como texto de dos decimales, o un error en español.

    Es texto y no `float`, igual que el dinero: un float ya perdió precisión
    antes de llegar y compararlo con los límites deja de ser exacto. Se
    normaliza a dos decimales (`"1.1"` -> `"1.10"`), que no es recortar: es el
    mismo número escrito como se guarda.
    """
    if isinstance(valor, bool):
        raise ErrorLector("la velocidad no puede ser un booleano")
    if isinstance(valor, float):
        raise ErrorLector(
            "la velocidad no puede ser float: un float ya perdió precisión antes "
            "de llegar. Usá el texto con dos decimales, como '1.00'"
        )
    if not isinstance(valor, str):
        raise ErrorLector(
            f"la velocidad tiene que ser texto, no {type(valor).__name__}"
        )

    try:
        numero = Decimal(valor.strip())
    except (InvalidOperation, ValueError):
        numero = None
    if numero is None or not numero.is_finite():
        raise ErrorLector(
            f"velocidad no válida: {valor!r}. Se espera un número entre "
            f"'{VELOCIDAD_MINIMA}' y '{VELOCIDAD_MAXIMA}', con punto decimal"
        )

    try:
        exacta = numero.quantize(_DOS_DECIMALES)
    except InvalidOperation:
        raise ErrorLector(f"velocidad no válida: {valor!r}") from None
    if numero != exacta:
        raise ErrorLector(
            f"velocidad no válida: {valor!r}. Se guarda con dos decimales"
        )
    if not (Decimal(VELOCIDAD_MINIMA) <= numero <= Decimal(VELOCIDAD_MAXIMA)):
        raise ErrorLector(
            f"velocidad fuera de rango: {valor!r}. Se acepta de "
            f"'{VELOCIDAD_MINIMA}' a '{VELOCIDAD_MAXIMA}'"
        )
    return str(exacta)


def _total(conn: sqlite3.Connection, documento_id: int) -> int:
    """Cuántos párrafos tiene el documento. Falla si el documento no existe."""
    fila = conn.execute(
        "SELECT (SELECT COUNT(*) FROM reader_parrafo p WHERE p.documento_id = d.id)"
        " AS total FROM reader_documento d WHERE d.id = ?",
        (documento_id,),
    ).fetchone()
    if fila is None:
        raise ErrorLector(f"el documento no existe: {documento_id}")
    return int(fila["total"])


def _escribir_estado(
    conn: sqlite3.Connection, documento_id: int, parrafo: int, velocidad: str
) -> None:
    """El único sitio que escribe `reader_estado`: una fila por documento."""
    conn.execute(
        "INSERT INTO reader_estado (documento_id, parrafo, velocidad, actualizado) "
        "VALUES (?, ?, ?, ?) "
        "ON CONFLICT(documento_id) DO UPDATE SET parrafo=excluded.parrafo, "
        "velocidad=excluded.velocidad, actualizado=excluded.actualizado",
        (documento_id, parrafo, velocidad, datetime.now(timezone.utc).isoformat()),
    )


def guardar(conn: sqlite3.Connection, extraccion: dict) -> int:
    """Guarda un documento y sus párrafos, y devuelve su id.

    `extraccion` es lo que devuelven `extraer_url`, `extraer_pdf` y
    `extraer_nota`. Un resultado con `error`, o sin párrafos, **no se guarda**:
    un documento vacío presentado como éxito es peor que un error.

    `origen` es opcional: la URL o la ruta de la que salió el texto, para que la
    lista pueda decir de dónde es. Las tres funciones de extracción no lo
    devuelven porque ya lo dicen en `fuente`.

    Los párrafos se numeran desde 0, igual que el `parrafo` del estado.
    """
    if not isinstance(extraccion, dict):
        raise ErrorLector("No se guarda un documento que no sea un diccionario")

    error = str(extraccion.get("error") or "").strip()
    if error:
        raise ErrorLector(f"No se guarda un documento con error: {error}")

    crudos = extraccion.get("parrafos") or []
    if not isinstance(crudos, (list, tuple)):
        raise ErrorLector("los párrafos tienen que ser una lista de textos")
    parrafos = [texto for texto in (str(p).strip() for p in crudos) if texto]
    if not parrafos:
        raise ErrorLector(
            "No se guarda un documento sin párrafos: no habría nada que leer"
        )

    titulo = str(extraccion.get("titulo") or "").strip()
    fuente = str(extraccion.get("fuente") or "").strip()
    origen = str(extraccion.get("origen") or "").strip()

    # SAVEPOINT y no BEGIN: vale igual si la conexión ya está en una transacción
    # (los tests comparten una en memoria) o si va en autocommit (la app), y así
    # un fallo a medio escribir no deja un documento sin párrafos.
    conn.execute("SAVEPOINT reader_guardar")
    try:
        cursor = conn.execute(
            "INSERT INTO reader_documento (titulo, fuente, origen, creado) "
            "VALUES (?, ?, ?, ?)",
            (titulo, fuente, origen, datetime.now(timezone.utc).isoformat()),
        )
        documento_id = int(cursor.lastrowid)
        conn.executemany(
            "INSERT INTO reader_parrafo (documento_id, orden, texto) "
            "VALUES (?, ?, ?)",
            [
                (documento_id, orden, texto)
                for orden, texto in enumerate(parrafos)
            ],
        )
    except Exception:
        conn.execute("ROLLBACK TO reader_guardar")
        conn.execute("RELEASE reader_guardar")
        raise
    conn.execute("RELEASE reader_guardar")
    return documento_id


def documento(conn: sqlite3.Connection, documento_id: int) -> dict:
    """El documento y sus párrafos en orden. Falla si no existe.

    Devuelve `{"id", "titulo", "fuente", "origen", "parrafos": list[str]}`.
    """
    fila = conn.execute(
        "SELECT id, titulo, fuente, origen FROM reader_documento WHERE id = ?",
        (documento_id,),
    ).fetchone()
    if fila is None:
        raise ErrorLector(f"el documento no existe: {documento_id}")
    parrafos = [
        p["texto"]
        for p in conn.execute(
            "SELECT texto FROM reader_parrafo WHERE documento_id = ? ORDER BY orden",
            (documento_id,),
        ).fetchall()
    ]
    return {
        "id": fila["id"],
        "titulo": fila["titulo"],
        "fuente": fila["fuente"],
        "origen": fila["origen"],
        "parrafos": parrafos,
    }


def estado(conn: sqlite3.Connection, documento_id: int) -> dict:
    """Dónde quedó la lectura: `{"parrafo", "velocidad", "total"}`.

    Un documento sin fila de estado está en el párrafo 0 y a velocidad `"1.00"`,
    y leerlo **no escribe nada**: el estado se guarda cuando se avanza o se
    cambia la velocidad, no por mirarlo.
    """
    total = _total(conn, documento_id)
    fila = conn.execute(
        "SELECT parrafo, velocidad FROM reader_estado WHERE documento_id = ?",
        (documento_id,),
    ).fetchone()
    if fila is None:
        return {"parrafo": 0, "velocidad": VELOCIDAD_POR_DEFECTO, "total": total}
    return {
        "parrafo": int(fila["parrafo"]),
        "velocidad": fila["velocidad"],
        "total": total,
    }


def avanzar(conn: sqlite3.Connection, documento_id: int, delta: int = 1) -> dict:
    """Mueve el párrafo actual y devuelve el estado nuevo.

    Se recorta a `[0, total-1]`: nunca se sale del documento ni hacia delante ni
    hacia atrás. Ese recorte es lo que hace que repetir el comando en el último
    párrafo no cambie nada.
    """
    if isinstance(delta, bool) or not isinstance(delta, int):
        raise ErrorLector(
            f"el salto tiene que ser un entero, no {type(delta).__name__}"
        )
    actual = estado(conn, documento_id)
    ultimo = max(actual["total"] - 1, 0)
    nuevo = min(max(actual["parrafo"] + delta, 0), ultimo)
    _escribir_estado(conn, documento_id, nuevo, actual["velocidad"])
    return estado(conn, documento_id)


def velocidad(conn: sqlite3.Connection, documento_id: int, valor: str) -> dict:
    """Cambia la velocidad de lectura y devuelve el estado nuevo.

    Fuera de `"0.90"`–`"1.20"` se rechaza con un error, no se recorta: una
    velocidad que no es la pedida se nota en el oído.
    """
    texto = _velocidad_texto(valor)
    actual = estado(conn, documento_id)
    _escribir_estado(conn, documento_id, actual["parrafo"], texto)
    return estado(conn, documento_id)


def ir_a_parrafo(conn: sqlite3.Connection, documento_id: int, indice: int) -> dict:
    """Salta directamente a un párrafo del documento y devuelve el estado nuevo."""
    if isinstance(indice, bool) or not isinstance(indice, int):
        raise ErrorLector(
            f"el índice de párrafo tiene que ser un entero, no {type(indice).__name__}"
        )
    actual = estado(conn, documento_id)
    ultimo = max(actual["total"] - 1, 0)
    nuevo = min(max(indice, 0), ultimo)
    _escribir_estado(conn, documento_id, nuevo, actual["velocidad"])
    return estado(conn, documento_id)


def estadisticas_lectura(parrafos: list[str], parrafo_actual: int = 0) -> dict:
    """Calcula palabras, tiempo estimado de lectura (220 ppm) y progreso."""
    total_parrafos = len(parrafos)
    if total_parrafos == 0:
        return {
            "palabras": 0,
            "minutos_totales": 0,
            "minutos_restantes": 0,
            "progreso_pct": 0,
        }
    palabras = sum(len(str(p).split()) for p in parrafos)
    minutos_totales = max(1, round(palabras / 220)) if palabras > 0 else 0
    idx = min(max(int(parrafo_actual), 0), total_parrafos - 1)
    palabras_rest = sum(len(str(p).split()) for p in parrafos[idx:])
    minutos_restantes = max(1, round(palabras_rest / 220)) if palabras_rest > 0 else 0
    progreso_pct = min(100, max(0, round(((idx + 1) * 100) / total_parrafos)))
    return {
        "palabras": palabras,
        "minutos_totales": minutos_totales,
        "minutos_restantes": minutos_restantes,
        "progreso_pct": progreso_pct,
    }


def _crear_tabla_cita(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS reader_cita (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            documento_id   INTEGER NOT NULL,
            parrafo_indice INTEGER NOT NULL,
            texto          TEXT NOT NULL,
            nota           TEXT NOT NULL DEFAULT '',
            creado         TEXT NOT NULL
        )
        """
    )


def _asegurar_tabla_cita(conn: sqlite3.Connection) -> None:
    from core import db

    db.asegurar_una_vez(conn, "reader_cita", _crear_tabla_cita)


def guardar_cita(
    conn: sqlite3.Connection, documento_id: int, parrafo_indice: int, nota: str = ""
) -> dict:
    """Guarda un párrafo destacado como cita y opcionalmente una nota personal."""
    if isinstance(parrafo_indice, bool) or not isinstance(parrafo_indice, int):
        raise ErrorLector(
            f"el índice de párrafo tiene que ser un entero, no {type(parrafo_indice).__name__}"
        )
    _asegurar_tabla_cita(conn)
    doc = documento(conn, documento_id)
    parrafos = doc.get("parrafos") or []
    if parrafo_indice < 0 or parrafo_indice >= len(parrafos):
        raise ErrorLector(
            f"el párrafo {parrafo_indice} está fuera de rango (0..{max(len(parrafos) - 1, 0)})"
        )
    texto = parrafos[parrafo_indice]
    nota_limpia = str(nota or "").strip()
    creado = datetime.now(timezone.utc).isoformat(timespec="seconds")
    cur = conn.execute(
        "INSERT INTO reader_cita (documento_id, parrafo_indice, texto, nota, creado) "
        "VALUES (?, ?, ?, ?, ?)",
        (documento_id, parrafo_indice, texto, nota_limpia, creado),
    )
    conn.commit()
    return {
        "id": int(cur.lastrowid),
        "documento_id": documento_id,
        "parrafo_indice": parrafo_indice,
        "texto": texto,
        "nota": nota_limpia,
        "creado": creado,
    }


def listar_citas(conn: sqlite3.Connection, documento_id: int) -> list[dict]:
    """Devuelve las citas guardadas de un documento, más recientes primero."""
    _asegurar_tabla_cita(conn)
    filas = conn.execute(
        "SELECT id, documento_id, parrafo_indice, texto, nota, creado "
        "FROM reader_cita WHERE documento_id = ? ORDER BY id DESC",
        (documento_id,),
    ).fetchall()
    return [
        {
            "id": int(f["id"]),
            "documento_id": int(f["documento_id"]),
            "parrafo_indice": int(f["parrafo_indice"]),
            "texto": f["texto"],
            "nota": f["nota"],
            "creado": f["creado"],
        }
        for f in filas
    ]


def documentos(conn: sqlite3.Connection) -> list[dict]:
    """Los documentos guardados, el más nuevo primero, para la lista.

    Cada uno lleva `id`, `titulo`, `fuente`, `origen`, `creado` y `total` (los
    párrafos que tiene). El estado de cada uno se pide con `estado`.
    """
    filas = conn.execute(
        "SELECT d.id, d.titulo, d.fuente, d.origen, d.creado, "
        "(SELECT COUNT(*) FROM reader_parrafo p WHERE p.documento_id = d.id) "
        "AS total "
        "FROM reader_documento d ORDER BY d.creado DESC, d.id DESC"
    ).fetchall()
    return [
        {
            "id": fila["id"],
            "titulo": fila["titulo"],
            "fuente": fila["fuente"],
            "origen": fila["origen"],
            "creado": fila["creado"],
            "total": int(fila["total"]),
        }
        for fila in filas
    ]


# --- Resumen con LLM + lectura en voz alta -----------------------------------

_PROVEEDORES_RESUMEN_PUBLICO = (
    "gemini-free",
    "gemini-free-2",
    "groq",
    "cloudflare",
    "openrouter",
    "sambanova",
    "gemini",
)
_MAX_CARACTERES_RESUMEN = 16_000


def _es_documento_publico(doc: dict) -> bool:
    origen = str(doc.get("origen") or "").strip().lower()
    fuente = str(doc.get("fuente") or "").strip().lower()
    return origen.startswith(("http://", "https://")) or fuente.startswith("artículo")


def _llamar_resumen(router, prompt: str, contexto: str, *, publico: bool, escalar: bool):
    from core.router import Escalado, Peticion

    if publico:
        conf = getattr(router, "_conf", None)
        clave_fn = getattr(router, "_clave", None)
        url_fn = getattr(router, "_url_api", None)
        candidatos: list[str] = []
        if conf is not None and callable(clave_fn):
            disponibles: set[str] = set()
            for prov in getattr(conf, "proveedores", ()):
                if getattr(prov, "local", False):
                    continue
                if tuple(getattr(prov, "admite", ())) != ("public",):
                    continue
                if not prov.resolver_modelo("grande"):
                    continue
                if callable(url_fn) and not url_fn(prov):
                    continue
                if getattr(prov, "clave_env", "") and clave_fn(prov) is None:
                    continue
                disponibles.add(prov.nombre)
            candidatos = [n for n in _PROVEEDORES_RESUMEN_PUBLICO if n in disponibles]

        ultimo = None
        for nombre in candidatos:
            res = router.enviar(
                Peticion(
                    pregunta=prompt,
                    contexto=contexto,
                    clasificacion="public",
                    proveedor=nombre,
                    modelo="chico" if nombre.startswith("gemini-free") else "grande",
                    max_tokens=900,
                )
            )
            if getattr(res, "ok", False) and str(getattr(res, "respuesta", "") or "").strip():
                return res
            ultimo = res
        if ultimo is not None:
            return ultimo
        return router.enviar(
            Peticion(
                pregunta=prompt,
                contexto=contexto,
                clasificacion="public",
                modelo="grande",
                max_tokens=900,
            )
        )

    return router.enviar(
        Peticion(
            pregunta=prompt,
            contexto=contexto,
            clasificacion="private",
            modelo="grande",
            max_tokens=1500,
        ),
        escalado=Escalado(modo="payload_completo", confirmar=True) if escalar else None,
    )


def resumen_guardado(conn: sqlite3.Connection, documento_id: int) -> dict | None:
    """El último resumen guardado del documento, o `None` si todavía no hay."""
    fila = conn.execute(
        "SELECT documento_id, resumen, proveedor, modelo, clasificacion, creado "
        "FROM reader_resumen WHERE documento_id = ?",
        (documento_id,),
    ).fetchone()
    if fila is None:
        return None
    return {
        "documento_id": int(fila["documento_id"]),
        "resumen": fila["resumen"],
        "proveedor": fila["proveedor"],
        "modelo": fila["modelo"],
        "clasificacion": fila["clasificacion"],
        "creado": fila["creado"],
    }


def resumir_documento(
    conn: sqlite3.Connection,
    documento_id: int,
    *,
    router,
    escalar: bool = False,
    formato: str = "estandar",
) -> dict:
    """Resume el documento guardado vía Router y lo persiste para leer o escuchar."""
    doc = documento(conn, documento_id)
    parrafos = doc.get("parrafos") or []
    if not parrafos:
        raise ErrorLector("El documento no tiene texto que resumir")

    publico = _es_documento_publico(doc)
    clasificacion = "public" if publico else "private"
    cuerpo = "\n\n".join(parrafos)[:_MAX_CARACTERES_RESUMEN]
    if str(formato or "").strip().lower() == "guiado":
        prompt = (
            "Resume este texto en español de España en tres bloques claros y breves, "
            "redactados para leerse en voz alta sin Markdown complejo ni tablas:\n"
            "En 30 segundos: (2 frases directas).\n"
            "Ideas clave: (4 a 6 puntos cortos).\n"
            "Cierra con «Idea clave: ...»."
        )
    else:
        prompt = (
            "Resume este texto en español de España en 4 a 6 puntos claros y breves, "
            "redactados para leerse en voz alta sin Markdown complejo ni tablas. "
            "Cierra con una frase breve de «Idea clave: ...»."
        )
    contexto = f"Título: {doc.get('titulo') or 'Sin título'}\nFuente: {doc.get('fuente')}\n\n{cuerpo}"
    res = _llamar_resumen(router, prompt, contexto, publico=publico, escalar=escalar)
    if not getattr(res, "ok", False):
        raise ErrorLector(getattr(res, "error", "") or "No se pudo resumir el documento")
    texto = str(getattr(res, "respuesta", "") or "").strip()
    if not texto:
        raise ErrorLector("El modelo devolvió un resumen vacío")

    ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    proveedor = str(getattr(res, "proveedor", "") or "")
    modelo = str(getattr(res, "modelo", "") or "")
    conn.execute(
        """
        INSERT INTO reader_resumen (documento_id, resumen, proveedor, modelo, clasificacion, creado)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(documento_id) DO UPDATE SET
            resumen = excluded.resumen,
            proveedor = excluded.proveedor,
            modelo = excluded.modelo,
            clasificacion = excluded.clasificacion,
            creado = excluded.creado
        """,
        (documento_id, texto, proveedor, modelo, clasificacion, ahora),
    )
    conn.commit()
    return {
        "documento_id": documento_id,
        "resumen": texto,
        "proveedor": proveedor,
        "modelo": modelo,
        "clasificacion": clasificacion,
        "creado": ahora,
    }
