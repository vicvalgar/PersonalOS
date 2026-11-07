"""Captura al vault: convertir un mensaje en algo que vive en el Second Brain.

Tres tipos, con destinos distintos porque son cosas distintas:

| Tipo | Comando | Destino | Por qué |
| --- | --- | --- | --- |
| Libro pendiente | `/libro` | `Bandeja/libros.md` (lista) | Es una entrada de una lista |
| Enlace para leer | `/enlace` o **una URL pelada** | `Bandeja/para-leer.md` (lista) | También es una lista |
| Nota | `/nota` | `Bandeja/notas/<slug>.md` (un archivo) | Una nota crece y se enlaza; una lista no |

Regla dura 3: los agentes proponen, el usuario aprueba. El bot **nunca** edita
notas existentes del usuario (`Libros.md`, `Bienvenido.md`). Sólo escribe en
archivos que él mismo posee bajo `Bandeja/`.

Sin LLM en ningún punto: reconocer un comando o una URL no necesita modelo
(regla dura 7).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

# tipo -> (comandos aceptados, archivo de lista)
LISTAS: dict[str, tuple[tuple[str, ...], str]] = {
    "libro": (("/libro", "/leer", "/pendiente"), "Bandeja/libros.md"),
    "enlace": (("/enlace", "/ver", "/despues", "/después"), "Bandeja/para-leer.md"),
}
COMANDO_NOTA = "/nota"
CARPETA_NOTAS = "Bandeja/notas"

CABECERAS = {
    "libro": """# Libros pendientes de leer

Capturados desde Telegram. El bot añade líneas al final; **no edita nada más**.
Cuando organices uno, muévelo a `Libros.md` y bórralo de aquí.

""",
    "enlace": """# Para leer después

Enlaces guardados desde el móvil. El bot añade líneas al final; **no edita nada más**.

""",
}

SEPARADORES = (" — ", " – ", " - ", " | ", ", de ")

URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)


@dataclass(frozen=True)
class Entrada:
    tipo: str
    titulo: str
    autor: str = ""
    nota: str = ""
    url: str = ""
    crudo: str = ""


@dataclass(frozen=True)
class Resultado:
    ok: bool
    tipo: str = ""
    ruta: Path | None = None
    duplicado: bool = False
    error: str = ""
    entrada: Entrada | None = None


# --- Reconocimiento ----------------------------------------------------------

def normalizar(texto: str) -> str:
    """Minúsculas, sin acentos, sin puntuación, espacios colapsados."""
    sin_acentos = "".join(
        c for c in unicodedata.normalize("NFD", texto.lower())
        if unicodedata.category(c) != "Mn"
    )
    return re.sub(r"[^a-z0-9 ]+", " ", sin_acentos).strip()


def es_url(texto: str) -> bool:
    return bool(URL_RE.match((texto or "").strip()))


def _comando_de(texto: str) -> tuple[str, str] | None:
    """Devuelve (tipo, comando) si el mensaje abre con un comando válido.

    Exige límite de palabra: sin él, «/libros» se leería como «/libro» + «s».
    """
    limpio = (texto or "").strip().lower()
    for tipo, (comandos, _) in LISTAS.items():
        for comando in comandos:
            if limpio == comando or limpio.startswith(comando + " "):
                return tipo, comando
    if limpio == COMANDO_NOTA or limpio.startswith(COMANDO_NOTA + " "):
        return "nota", COMANDO_NOTA
    return None


def es_comando(texto: str) -> bool:
    """Un comando explícito o una URL pelada cuentan como captura."""
    return _comando_de(texto) is not None or es_url(texto)


def detectar_tipo(texto: str) -> str | None:
    hallado = _comando_de(texto)
    if hallado:
        return hallado[0]
    if es_url(texto):
        return "enlace"  # compartir un enlace no debería exigir escribir nada
    return None


# --- Parseo ------------------------------------------------------------------

def _quitar_comando(texto: str) -> str:
    limpio = (texto or "").strip()
    hallado = _comando_de(limpio)
    if hallado:
        limpio = limpio[len(hallado[1]):].strip()
    return limpio


def parsear(texto: str) -> Entrada | None:
    """Extrae la entrada de un mensaje de captura."""
    tipo = detectar_tipo(texto)
    if tipo is None:
        return None

    limpio = _quitar_comando(texto)
    if not limpio:
        return None

    if tipo == "enlace":
        # La URL puede venir sola o con una descripción delante.
        m = re.search(r"https?://\S+", limpio, re.IGNORECASE)
        if not m:
            return None
        url = m.group(0)
        descripcion = (limpio[: m.start()] + " " + limpio[m.end():]).strip(" ·-—|")
        return Entrada(tipo="enlace", titulo=descripcion or url, url=url, crudo=texto.strip())

    if tipo == "nota":
        primera, _, resto = limpio.partition("\n")
        titulo = primera.strip()[:80] or "Nota sin título"
        return Entrada(tipo="nota", titulo=titulo, nota=resto.strip(), crudo=texto.strip())

    # libro: título — autor · nota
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
    return Entrada(tipo="libro", titulo=titulo, autor=autor, nota=nota, crudo=texto.strip())


# --- Destinos ----------------------------------------------------------------

def destino_lista(raiz_vault: Path, tipo: str) -> Path:
    return raiz_vault / LISTAS[tipo][1]


def destino_nota(raiz_vault: Path, titulo: str) -> Path:
    base = normalizar(titulo).replace(" ", "-")[:60] or "nota"
    return raiz_vault / CARPETA_NOTAS / f"{base}.md"


def _clave_de_linea(linea: str, tipo: str) -> str:
    """Extrae lo comparable de una línea ya guardada.

    Un enlace se compara por su URL exacta; un libro, por el título normalizado.
    Comparar el título de un enlace no sirve: la línea lleva la fecha detrás.
    """
    cuerpo = linea.lstrip()[2:]
    if tipo == "enlace":
        m = re.search(r"https?://\S+", cuerpo, re.IGNORECASE)
        return m.group(0) if m else ""
    titulo = cuerpo.split(" — ")[0] if " — " in cuerpo else cuerpo
    return normalizar(titulo)


def _clave_de_entrada(entrada: Entrada) -> str:
    if entrada.tipo == "enlace":
        return entrada.url
    return normalizar(entrada.titulo)


def ya_existe(ruta: Path, entrada: Entrada) -> bool:
    """Idempotencia en las listas: mismo enlace, o mismo título de libro."""
    if not ruta.is_file():
        return False
    buscado = _clave_de_entrada(entrada)
    if not buscado:
        return False
    for linea in ruta.read_text(encoding="utf-8", errors="replace").splitlines():
        if not linea.lstrip().startswith("- "):
            continue
        if _clave_de_linea(linea, entrada.tipo) == buscado:
            return True
    return False


# --- Formato -----------------------------------------------------------------

def formatear(entrada: Entrada, cuando: date | None = None) -> str:
    cuando = cuando or date.today()
    if entrada.tipo == "enlace":
        partes = [f"- {entrada.url}"]
        if entrada.titulo and entrada.titulo != entrada.url:
            partes.append(f"— {entrada.titulo}")
        partes.append(f"· {cuando.isoformat()}")
        return " ".join(partes)

    partes = [f"- **{entrada.titulo}**"]
    if entrada.autor:
        partes.append(f"— {entrada.autor}")
    partes.append(f"· {cuando.isoformat()}")
    if entrada.nota:
        partes.append(f"· {entrada.nota}")
    return " ".join(partes)


def nota_markdown(entrada: Entrada, cuando: date | None = None) -> str:
    """Frontmatter mínimo de `04_VAULT_OBSIDIAN.md` §5."""
    cuando = cuando or date.today()
    cuerpo = entrada.nota or entrada.crudo
    return (
        "---\n"
        "tipo: nota\n"
        "clasificacion: internal\n"
        "fuente: telegram\n"
        f"fecha: {cuando.isoformat()}\n"
        "---\n\n"
        f"# {entrada.titulo}\n\n"
        f"{cuerpo}\n"
    )


# --- Captura -----------------------------------------------------------------

def capturar(
    raiz_vault: Path,
    texto: str,
    *,
    cuando: date | None = None,
) -> Resultado:
    """Guarda la entrada en el vault. Idempotente en listas, por título."""
    tipo = detectar_tipo(texto)
    if tipo is None:
        return Resultado(ok=False, error="no es un comando de captura")

    entrada = parsear(texto)
    if entrada is None:
        return Resultado(ok=False, tipo=tipo, error="falta el contenido")

    if not raiz_vault.is_dir():
        return Resultado(
            ok=False, tipo=tipo, entrada=entrada,
            error=f"el vault no está en este equipo: {raiz_vault}",
        )

    if tipo == "nota":
        return _capturar_nota(raiz_vault, entrada, cuando)
    return _capturar_lista(raiz_vault, entrada, cuando)


def _capturar_lista(raiz_vault: Path, entrada: Entrada, cuando: date | None) -> Resultado:
    ruta = destino_lista(raiz_vault, entrada.tipo)
    if ya_existe(ruta, entrada):
        return Resultado(ok=True, tipo=entrada.tipo, ruta=ruta, duplicado=True, entrada=entrada)

    ruta.parent.mkdir(parents=True, exist_ok=True)
    nuevo = not ruta.is_file()
    with ruta.open("a", encoding="utf-8", newline="\n") as fh:
        if nuevo:
            fh.write(CABECERAS[entrada.tipo])
        fh.write(formatear(entrada, cuando) + "\n")

    return Resultado(ok=True, tipo=entrada.tipo, ruta=ruta, entrada=entrada)


def _capturar_nota(raiz_vault: Path, entrada: Entrada, cuando: date | None) -> Resultado:
    ruta = destino_nota(raiz_vault, entrada.titulo)
    if ruta.is_file():
        # Una nota es un archivo: si ya existe, no se pisa. Se avisa.
        return Resultado(ok=True, tipo="nota", ruta=ruta, duplicado=True, entrada=entrada)

    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(nota_markdown(entrada, cuando), encoding="utf-8", newline="\n")
    return Resultado(ok=True, tipo="nota", ruta=ruta, entrada=entrada)


# --- Lectura de la bandeja ---------------------------------------------------

def _entradas_de_lista(ruta: Path) -> list[str]:
    """Devuelve las líneas de una lista, sin la cabecera."""
    if not ruta.is_file():
        return []
    return [
        l.lstrip()[2:].strip()
        for l in ruta.read_text(encoding="utf-8", errors="replace").splitlines()
        if l.lstrip().startswith("- ")
    ]


def listar_bandeja(raiz_vault: Path) -> dict:
    """Lo que hay pendiente en la bandeja, para mostrarlo en el dashboard."""
    libros = _entradas_de_lista(destino_lista(raiz_vault, "libro"))
    enlaces = _entradas_de_lista(destino_lista(raiz_vault, "enlace"))

    notas = []
    carpeta = raiz_vault / CARPETA_NOTAS
    if carpeta.is_dir():
        for f in sorted(carpeta.glob("*.md")):
            texto = f.read_text(encoding="utf-8", errors="replace")
            titulo = f.stem
            for linea in texto.splitlines():
                if linea.startswith("# "):
                    titulo = linea[2:].strip()
                    break
            notas.append({"titulo": titulo, "archivo": f.name})

    return {"libros": libros, "enlaces": enlaces, "notas": notas,
            "total": len(libros) + len(enlaces) + len(notas)}
