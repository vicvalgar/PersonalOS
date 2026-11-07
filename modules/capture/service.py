"""Captura al vault: convertir un mensaje en una entrada del Second Brain.

Regla dura 3: los agentes proponen, el usuario aprueba. Ninguna escritura
automática sobre notas existentes. Por eso el destino por defecto es un archivo
que **el bot posee** (`Bandeja/libros.md`), no `Libros.md`, que es del usuario y
tiene su propia jerarquía con tabs.

Sin LLM en ningún punto: reconocer `/libro` y escribir una línea no necesita
modelo (regla dura 7).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

# Comandos aceptados. Todos en español y con el mismo significado.
COMANDOS = ("/libro", "/leer", "/pendiente")

CABECERA = """# Libros pendientes de leer

Capturados desde Telegram. El bot añade líneas al final; **no edita nada más**.
Cuando organices uno, muévelo a `Libros.md` y bórralo de aquí.

"""

SEPARADORES = (" — ", " – ", " - ", " | ", ", de ")


@dataclass(frozen=True)
class Entrada:
    titulo: str
    autor: str
    nota: str
    crudo: str


@dataclass(frozen=True)
class Resultado:
    ok: bool
    ruta: Path | None = None
    duplicado: bool = False
    error: str = ""
    entrada: Entrada | None = None


def normalizar(texto: str) -> str:
    """Minúsculas, sin acentos, sin puntuación, espacios colapsados.

    Sirve para comparar títulos: «Putinistán» y «putinistan» son el mismo libro.
    """
    sin_acentos = "".join(
        c for c in unicodedata.normalize("NFD", texto.lower())
        if unicodedata.category(c) != "Mn"
    )
    return re.sub(r"[^a-z0-9 ]+", " ", sin_acentos).strip()


def _comando_de(texto: str) -> str | None:
    """Devuelve el comando que abre el mensaje, exigiendo límite de palabra.

    Sin el límite, «/libros» se leería como «/libro» + «s».
    """
    limpio = (texto or "").strip().lower()
    for comando in COMANDOS:
        if limpio == comando or limpio.startswith(comando + " "):
            return comando
    return None


def es_comando(texto: str) -> bool:
    return _comando_de(texto) is not None


def parsear(texto: str) -> Entrada | None:
    """Extrae título, autor y nota de un mensaje de captura.

    Formatos aceptados:
        /libro Putinistán — Xavier Colás
        /libro Putinistán - Xavier Colás · lo vi en Twitter
        /libro Putinistán
    """
    limpio = (texto or "").strip()
    comando = _comando_de(limpio)
    if comando is not None:
        limpio = limpio[len(comando):].strip()

    if not limpio:
        return None

    nota = ""
    for marca in (" · ", " | ", " // "):
        if marca in limpio:
            limpio, _, nota = limpio.partition(marca)
            limpio, nota = limpio.strip(), nota.strip()
            break

    titulo, autor = limpio, ""
    for sep in SEPARADORES:
        if sep in limpio:
            titulo, _, autor = limpio.partition(sep)
            titulo, autor = titulo.strip(), autor.strip()
            break

    if not titulo:
        return None
    return Entrada(titulo=titulo, autor=autor, nota=nota, crudo=texto.strip())


def destino(raiz_vault: Path, relativo: str = "Bandeja/libros.md") -> Path:
    return raiz_vault / relativo


def ya_existe(ruta: Path, titulo: str) -> bool:
    """Idempotencia por título normalizado. Reenviar el mismo libro no duplica."""
    if not ruta.is_file():
        return False
    buscado = normalizar(titulo)
    if not buscado:
        return False
    for linea in ruta.read_text(encoding="utf-8", errors="replace").splitlines():
        if not linea.lstrip().startswith("- "):
            continue
        # Se compara sólo el título: el autor y la nota pueden variar.
        cuerpo = linea.lstrip()[2:]
        candidato = cuerpo.split(" — ")[0] if " — " in cuerpo else cuerpo
        if normalizar(candidato) == buscado:
            return True
    return False


def formatear(entrada: Entrada, cuando: date | None = None) -> str:
    cuando = cuando or date.today()
    partes = [f"- **{entrada.titulo}**"]
    if entrada.autor:
        partes.append(f"— {entrada.autor}")
    partes.append(f"· {cuando.isoformat()}")
    if entrada.nota:
        partes.append(f"· {entrada.nota}")
    return " ".join(partes)


def capturar(
    raiz_vault: Path,
    texto: str,
    *,
    relativo: str = "Bandeja/libros.md",
    cuando: date | None = None,
) -> Resultado:
    """Añade una entrada al archivo de la bandeja. Idempotente por título."""
    if not es_comando(texto):
        return Resultado(ok=False, error="no es un comando de captura")

    entrada = parsear(texto)
    if entrada is None:
        return Resultado(ok=False, error="falta el título del libro")

    if not raiz_vault.is_dir():
        return Resultado(
            ok=False,
            error=f"el vault no está en este equipo: {raiz_vault}",
            entrada=entrada,
        )

    ruta = destino(raiz_vault, relativo)
    if ya_existe(ruta, entrada.titulo):
        return Resultado(ok=True, ruta=ruta, duplicado=True, entrada=entrada)

    ruta.parent.mkdir(parents=True, exist_ok=True)
    nuevo = not ruta.is_file()
    with ruta.open("a", encoding="utf-8", newline="\n") as fh:
        if nuevo:
            fh.write(CABECERA)
        fh.write(formatear(entrada, cuando) + "\n")

    return Resultado(ok=True, ruta=ruta, entrada=entrada)
