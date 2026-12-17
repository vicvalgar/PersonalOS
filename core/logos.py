"""El logo de cada empresa, bajado una vez y servido desde casa.

Un logo no cambia, así que no hay motivo para pedirlo en cada visita: la primera
vez se baja y se guarda en `data/logos/<ticker>`. Después la pantalla lo sirve
del disco y no sale nada a la red.

Sin red —o con un ticker que ninguna fuente conoce— no se inventa una imagen ni
se deja un hueco roto: el llamante recibe `None` y pinta el monograma, que se
dibuja acá mismo con el ticker y no necesita ni red ni fichero.

Lo único que sale del equipo es el ticker, que ya es público: es el mismo dato
que se pide a Yahoo para el precio (`odd/tasks/ajustes-20-11.md`, S5).
"""

from __future__ import annotations

import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# Un ticker de verdad: letras, números y los separadores que usan las bolsas
# (`OCI1.DE`, `SI=F`, `BTC-USD`). Cualquier otra cosa no se pide y no se guarda:
# el nombre viene de la URL, y una URL no puede decidir una ruta de disco.
_TICKER = re.compile(r"^[A-Za-z0-9.\-=]{1,16}$")

# Las fuentes se prueban en orden y la primera que conteste se guarda. Son
# gratuitas y sin clave: una clave en el `.env` sería otra cosa que configurar
# para pintar un icono.
FUENTES = (
    "https://assets.parqet.com/logos/symbol/{ticker}?format=png&size=128",
    "https://financialmodelingprep.com/image-stock/{ticker}.png",
)

TIEMPO_LIMITE = 4.0
CARPETA = "logos"
MAXIMO_BYTES = 512 * 1024


def nombre_valido(ticker: str) -> bool:
    """Si el ticker se puede usar como nombre de fichero y como URL.

    No se recorta: un espacio no forma parte de un ticker, y lo que se valida
    tiene que ser exactamente lo que después se escribe en el disco.
    """
    return bool(_TICKER.match(ticker or ""))


def monograma(ticker: str) -> str:
    """El SVG de respaldo: las iniciales del ticker, sin red y sin fichero.

    Dos letras como mucho, en mayúscula. No lleva color de estado: el estado lo
    pinta la pieza que lo contiene, y dos colores en el mismo cuadro se pelean.
    """
    limpio = re.sub(r"[^A-Za-z0-9]", "", ticker or "").upper()
    letras = limpio[:2] or "?"
    letras = _escapar(letras)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" '
        'role="img" aria-label="' + letras + '">'
        '<rect width="64" height="64" rx="14" fill="none"/>'
        '<text x="32" y="40" text-anchor="middle" font-family="inherit" '
        'font-size="26" font-weight="600" fill="currentColor">'
        + letras
        + "</text></svg>"
    )


def _escapar(texto: str) -> str:
    """Lo mínimo para que el texto entre en un SVG sin romperlo."""
    return (
        texto.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _bajar(ticker: str) -> bytes | None:
    """Los bytes del primer logo que conteste, o `None`. Nunca levanta."""
    for plantilla in FUENTES:
        url = plantilla.format(ticker=urllib.parse.quote(ticker))
        try:
            with urllib.request.urlopen(url, timeout=TIEMPO_LIMITE) as respuesta:
                datos = respuesta.read(MAXIMO_BYTES + 1)
        except (urllib.error.URLError, OSError, ValueError):
            continue
        # Un HTML de error o un cuerpo enorme no son un logo: se descartan en vez
        # de guardarlos y servir una imagen rota para siempre.
        if not datos or len(datos) > MAXIMO_BYTES:
            continue
        if datos[:8] == b"\x89PNG\r\n\x1a\n" or datos[:3] == b"\xff\xd8\xff":
            return datos
        if datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
            return datos
    return None


def archivo(ticker: str, carpeta: Path) -> Path | None:
    """La ruta del logo guardado, bajándolo la primera vez.

    Devuelve `None` si el ticker no sirve como nombre o si ninguna fuente
    contestó: el llamante pinta el monograma. Un fallo de red no borra un logo
    que ya estaba en disco.
    """
    # Se recorta **antes** de validar y es lo recortado lo que nombra el fichero:
    # un espacio suelto en la URL no puede acabar dentro de una ruta.
    limpio = (ticker or "").strip()
    if not nombre_valido(limpio):
        return None
    destino = carpeta / CARPETA / f"{limpio.upper()}.img"
    if destino.is_file() and destino.stat().st_size:
        return destino
    datos = _bajar(limpio)
    if datos is None:
        return None
    destino.parent.mkdir(parents=True, exist_ok=True)
    # Se escribe a un temporal y se renombra: dos peticiones a la vez no pueden
    # dejar medio fichero en el sitio del bueno.
    temporal = destino.with_suffix(".tmp")
    temporal.write_bytes(datos)
    temporal.replace(destino)
    return destino


def tipo(ruta: Path) -> str:
    """El `Content-Type` que corresponde a los bytes guardados."""
    cabecera = ruta.read_bytes()[:12]
    if cabecera[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if cabecera[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if cabecera[:4] == b"RIFF":
        return "image/webp"
    return "application/octet-stream"
