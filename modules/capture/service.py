"""Captura al vault: convertir un mensaje en algo que vive en el Second Brain.

Cuatro tipos, con destinos distintos porque son cosas distintas:

| Tipo | Comando | Destino | Por qué |
| --- | --- | --- | --- |
| Libro pendiente | `/libro` | `Bandeja/libros.md` (lista) | Es una entrada de una lista |
| Enlace para leer | `/enlace` o **una URL pelada** | `Bandeja/para-leer.md` (lista) | También es una lista |
| Algo para ver después | `/ver` | `Bandeja/para-leer.md` (lista, con `· para ver`) | Es lo mismo, pendiente de consumir |
| Nota | `/nota`, **texto suelto** o la pantalla | `Bandeja/notas/<slug>.md` (un archivo) | Una nota crece y se enlaza; una lista no |

Un tercer eje: **`en_vault`**. Una nota puede quedarse sólo en VictorIA
(`Bandeja/.victoria/notas/`, oculta para Obsidian) cuando lo que se guarda es un
enlace de leer una vez y no crece (A6). Sólo la pantalla lo elige, y por defecto
la nota **sí** va al vault: escribir en el vault es lo que no se deshace.

Cada entrada lleva además su **`origen`** —`telegram`, `manual` o `enlace`—, que
es lo que la pantalla enseña en cada fila: la nota lo guarda en su `fuente:` y
la línea de una lista en un segmento más.

Dos ejes, y conviene no confundirlos:

  - **`tipo`** dice **dónde cae**: una lista o un archivo. Es lo que ya era.
  - **`clase`** dice **qué es**: una nota, un enlace o algo para ver después.
    Es lo que el usuario pidió distinguir en el vault («si son notas, enlaces,
    cosas para ver después»). `/ver` cae en la lista de enlaces —lo fija
    `tests/test_capture.py`, que lo cuenta como `enlace`— y se marca en la línea
    con `· para ver` para que el vault los separe sin abrir nada.

Regla dura 3: los agentes proponen, el usuario aprueba. El bot **nunca** edita
notas existentes del usuario (`Libros.md`, `Bienvenido.md`). Sólo escribe en
archivos que él mismo posee bajo `Bandeja/`.

Sin LLM en ningún punto: reconocer un comando, una URL o texto suelto no
necesita modelo (regla dura 7).
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import unicodedata
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

# tipo -> (comandos aceptados, archivo de lista)
LISTAS: dict[str, tuple[tuple[str, ...], str]] = {
    "libro": (("/libro", "/leer", "/pendiente"), "Bandeja/libros.md"),
    "enlace": (("/enlace", "/ver", "/despues", "/después"), "Bandeja/para-leer.md"),
}
COMANDO_NOTA = "/nota"
COMANDO_VER = "/ver"
CARPETA_NOTAS = "Bandeja/notas"

# Donde vive la nota que el usuario decidió **no** mandar a Obsidian (A6).
#
# La carpeta empieza por punto a propósito: Obsidian no indexa ni enseña las
# carpetas ocultas, así que un enlace de leer una vez no aparece en el vault. Y
# sigue siendo un archivo dentro del vault, que es lo que exige el ADR 001: el
# markdown es la fuente de verdad y una nota no puede vivir sólo en una base que
# se reconstruye. Cuelga de `Bandeja/` porque es la carpeta que el módulo posee
# (regla dura 3).
CARPETA_SIN_VAULT = "Bandeja/.victoria/notas"

# De dónde llegó lo capturado. Es lo que la pantalla enseña en cada fila (A6) y
# viaja con la entrada hasta el archivo: la nota lo dice en su `fuente:` y la
# línea de una lista en un segmento más.
ORIGEN_TELEGRAM = "telegram"
ORIGEN_MANUAL = "manual"
ORIGEN_ENLACE = "enlace"

ETIQUETA_ORIGEN = {
    ORIGEN_TELEGRAM: "Telegram",
    ORIGEN_MANUAL: "Manual",
    ORIGEN_ENLACE: "Enlace",
}

# Los géneros que el usuario distingue cuando manda algo por Telegram. `clase`
# viaja en la `Entrada` y es lo único que hay que añadir para saber qué es: el
# `tipo` sigue diciendo dónde cae y no cambia de significado.
CLASE_NOTA = "nota"
CLASE_ENLACE = "enlace"
CLASE_VER = "ver"

# La marca que separa, dentro de la lista, lo que es para ver de lo que es un
# enlace: mismo archivo, distinta línea. Se escribe como un segmento más, igual
# que la fecha.
MARCA_VER = "para ver"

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
    # Qué es, no dónde cae. Vacío significa «lo mismo que el tipo», que es el
    # caso de todo lo que no sea `/ver`.
    clase: str = ""
    # De dónde llegó: `telegram`, `manual` o `enlace`. Vacío es «no se dijo», y
    # entonces el archivo se queda con lo que era verdad hasta hoy: el bot.
    origen: str = ""
    # Si la nota se escribe en la carpeta que Obsidian ve. Por defecto sí, que es
    # lo que hacía antes de que existiera la elección (A6).
    en_vault: bool = True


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


def _abre_con(texto: str, comando: str) -> bool:
    """True si el mensaje abre con ese comando y límite de palabra.

    Sin el límite, «/libros» se leería como «/libro» + «s» y el bot guardaría un
    libro que nadie escribió para eso.
    """
    limpio = (texto or "").strip().lower()
    return limpio == comando or limpio.startswith(comando + " ")


def _comando_de(texto: str) -> tuple[str, str] | None:
    """Devuelve (tipo, comando) si el mensaje abre con un comando válido."""
    for tipo, (comandos, _) in LISTAS.items():
        for comando in comandos:
            if _abre_con(texto, comando):
                return tipo, comando
    if _abre_con(texto, COMANDO_NOTA):
        return "nota", COMANDO_NOTA
    return None


def es_comando(texto: str) -> bool:
    """Un comando explícito o una URL pelada cuentan como captura."""
    return _comando_de(texto) is not None or es_url(texto)


def detectar_tipo(texto: str) -> str | None:
    """Dónde cae el mensaje: `libro`, `enlace`, `nota`, o `None` si no se captura.

    Un texto suelto no se captura por acá: la captura no adivina por su cuenta.
    Quien decide que un texto es una nota es el bot, que ya sabe que el mensaje
    llegó sin comando, y lo dice con `clase`.
    """
    hallado = _comando_de(texto)
    if hallado:
        return hallado[0]
    if es_url(texto):
        return "enlace"  # compartir un enlace no debería exigir escribir nada
    return None


def clase_de(texto: str) -> str | None:
    """Qué es el mensaje: una nota, un enlace o algo para ver después.

    El destino lo sigue diciendo `detectar_tipo`; esto es lo que el usuario
    quiere distinguir en el vault. `/despues` y `/después` siguen siendo alias de
    `/enlace`, como antes: sólo `/ver` declara el género.
    """
    tipo = detectar_tipo(texto)
    if tipo is None:
        return None
    if tipo == "enlace" and _abre_con(texto, COMANDO_VER):
        return CLASE_VER
    return tipo


def clase_de_suelto(texto: str) -> str:
    """Qué es un mensaje **sin** comando: si trae una URL es un enlace; si no, una nota.

    Es la detección que evita que el usuario tenga que recordar comandos: lo que
    comparte desde el móvil es un enlace aunque no escriba nada, y lo que escribe
    suelto es una nota. `/ver` queda para cuando quiere decir que es para después.
    """
    if any(es_url(palabra) for palabra in (texto or "").split()):
        return CLASE_ENLACE
    return CLASE_NOTA


def _tipo_de(clase: str) -> str | None:
    """El destino de cada género: una nota es un archivo, lo demás es una lista.

    «ver» sin URL no tiene enlace que apuntar, pero sigue siendo una entrada de
    la lista: es algo pendiente de consumir, no una nota que crece.
    """
    if clase == CLASE_VER:
        return "enlace"
    if clase in ("libro", "enlace", "nota"):
        return clase
    return None


# --- Parseo ------------------------------------------------------------------

def _quitar_comando(texto: str) -> str:
    limpio = (texto or "").strip()
    hallado = _comando_de(limpio)
    if hallado:
        limpio = limpio[len(hallado[1]):].strip()
    return limpio


def parsear(texto: str, *, clase: str | None = None) -> Entrada | None:
    """Extrae la entrada de un mensaje de captura.

    `clase` es el género que ya decidió quien llama —el bot, para un mensaje sin
    comando, que no trae ninguna pista—. Sin él, el género sale del comando o de
    la URL.
    """
    clase = clase or clase_de(texto)
    if clase is None:
        return None
    tipo = _tipo_de(clase)
    if tipo is None:
        return None

    limpio = _quitar_comando(texto)
    if not limpio:
        return None

    if tipo == "enlace":
        # La URL puede venir sola o con una descripción delante.
        m = re.search(r"https?://\S+", limpio, re.IGNORECASE)
        if not m:
            # «ver» sin URL: lo que queda para después es el texto mismo, en una
            # sola línea porque va a una lista.
            if clase == CLASE_VER:
                return Entrada(
                    tipo="enlace", clase=clase,
                    titulo=" ".join(limpio.split()), crudo=texto.strip(),
                )
            return None
        url = m.group(0)
        descripcion = (limpio[: m.start()] + " " + limpio[m.end():]).strip(" ·-—|")
        return Entrada(
            tipo="enlace", clase=clase, titulo=descripcion or url, url=url,
            crudo=texto.strip(),
        )

    if tipo == "nota":
        primera, _, resto = limpio.partition("\n")
        titulo = primera.strip()[:80] or "Nota sin título"
        return Entrada(
            tipo="nota", clase=clase, titulo=titulo, nota=resto.strip(),
            crudo=texto.strip(),
        )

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
    return Entrada(
        tipo="libro", clase=clase, titulo=titulo, autor=autor, nota=nota,
        crudo=texto.strip(),
    )


# --- Destinos ----------------------------------------------------------------

def destino_lista(raiz_vault: Path, tipo: str) -> Path:
    return raiz_vault / LISTAS[tipo][1]


def _slug_archivo(titulo: str) -> str:
    return normalizar(titulo).replace(" ", "-")[:60] or "nota"


def destino_nota(raiz_vault: Path, titulo: str, *, en_vault: bool = True) -> Path:
    """El archivo de la nota: el que ve Obsidian, o el que se queda en VictorIA.

    Es el nombre **canónico** del título. Si otra nota ya lo ocupa, la que se
    escribe es la que devuelve `_hueco_de_nota`, no ésta: el nombre de acá no
    sirve para escribir sin preguntar.
    """
    base = _slug_archivo(titulo)
    carpeta = CARPETA_NOTAS if en_vault else CARPETA_SIN_VAULT
    return raiz_vault / carpeta / f"{base}.md"


def _hueco_de_nota(canonica: Path, markdown: str) -> tuple[Path, bool]:
    """El hueco de esta nota, y si ya estaba escrita en alguna versión del título.

    Recorre `<slug>.md`, `<slug>-2.md`, `<slug>-3.md`… y para en el primer nombre
    libre: ése es el hueco, y por eso no hay que adivinar nada. El sufijo va en el
    nombre del archivo y no en el título guardado dentro, para que la nota se lea
    igual que las demás.

    Antes de dar el hueco, compara el texto con **cada** versión que existe, no
    sólo con la canónica: con `<slug>.md` = idea A y `<slug>-2.md` = idea B,
    reenviar B tiene que caer en `-2.md`, no inventar una cuarta copia. Recorrer y
    comparar en el mismo bucle es lo que mantiene una sola definición de «qué
    versiones hay»; partirlo en dos recorridos las separaría sin dar error.

    No hay tope: con cien notas del mismo título la siguiente es `-100.md`, que
    sigue siendo legible y ordenable en el vault, y un tope sólo cambiaría el
    problema de «se pierde la nota» a «se pierde en el número 99».
    """
    numero = 1
    while True:
        if numero == 1:
            ruta = canonica
        else:
            ruta = canonica.with_name(f"{canonica.stem}-{numero}{canonica.suffix}")
        if not ruta.exists():
            return ruta, False
        # Un directorio con el nombre del slug ocupa el hueco pero no es una nota
        # que se pueda comparar: se salta, sin romper la captura.
        if ruta.is_file() and _es_reenvio(ruta, markdown):
            return ruta, True
        numero += 1


def _escribir_atomico(destino: Path, texto: str) -> None:
    """Escribe en un temporal de la misma carpeta y lo cambia de sitio de una vez.

    `write_text` trunca el destino antes de escribir: un corte a mitad —el móvil
    pierde la red, el portátil se apaga— deja una nota a medias y la anterior ya
    no está. `os.replace` es atómico, así que el archivo aparece entero o no
    aparece. El temporal tiene que vivir en la misma carpeta porque el cambio de
    nombre sólo es atómico dentro del mismo sistema de archivos.
    """
    destino.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporal = tempfile.mkstemp(
        dir=destino.parent, prefix=f".{destino.stem}-", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as fichero:
            fichero.write(texto)
            # `flush` y `fsync` antes del cambio de nombre: sin ellos lo que
            # queda en el destino puede ser el hueco, no el texto.
            fichero.flush()
            os.fsync(fichero.fileno())
        # `mkstemp` crea el archivo sólo para su dueño; la nota la tiene que
        # poder leer lo que lea el vault, igual que la escribió `write_text`.
        os.chmod(temporal, 0o644)
        os.replace(temporal, destino)
    except BaseException:
        # Si algo falla antes del cambio de nombre, el temporal no es una nota:
        # dejarlo sería basura que Obsidian indexa y el usuario no escribió.
        Path(temporal).unlink(missing_ok=True)
        raise


def _es_reenvio(ruta: Path, markdown: str) -> bool:
    """True si la nota que ya está en `ruta` dice lo mismo que la que iba a escribirse.

    Se comparan título y cuerpo, no el texto entero: el frontmatter guarda
    `fecha` —cuándo se escribió— y `fuente` —por dónde llegó—, que no son lo que
    la nota dice. Comparándolos, el mismo texto reenviado al día siguiente, o
    añadido desde la pantalla en vez de por el bot, parecería una idea nueva y
    dejaría un `-2.md` que el usuario no escribió dos veces. El cuerpo sí se
    compara entero, renglones y párrafos incluidos: dos notas con el mismo título
    y el mismo texto son la misma nota; con textos distintos, no.

    Las dos partes se leen con `_partes_de_nota`, la misma función que usa la
    pantalla: comparar contra una copia propia de las reglas de formato acabaría
    en dos definiciones de «la misma nota» que se separan sin dar error.
    """
    existente = _partes_de_nota(ruta.read_text(encoding="utf-8", errors="replace"))
    nueva = _partes_de_nota(markdown)
    return (existente["titulo"], existente["cuerpo"]) == (nueva["titulo"], nueva["cuerpo"])


def _clave_de_linea(linea: str, tipo: str) -> str:
    """Extrae lo comparable de una línea ya guardada.

    Un enlace se compara por su URL exacta; un libro, por el título normalizado.
    Comparar el título de un enlace no sirve: la línea lleva la fecha detrás. Una
    entrada «para ver» sin URL se compara por su texto, que va primero.
    """
    cuerpo = linea.lstrip()[2:]
    if tipo == "enlace":
        m = re.search(r"https?://\S+", cuerpo, re.IGNORECASE)
        return m.group(0) if m else normalizar(cuerpo.split(" · ")[0])
    titulo = cuerpo.split(" — ")[0] if " — " in cuerpo else cuerpo
    return normalizar(titulo)


def _clave_de_entrada(entrada: Entrada) -> str:
    if entrada.tipo == "enlace":
        return entrada.url or normalizar(entrada.titulo)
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
        partes = [f"- {entrada.url or entrada.titulo}"]
        if entrada.url and entrada.titulo and entrada.titulo != entrada.url:
            partes.append(f"— {entrada.titulo}")
        partes.append(f"· {cuando.isoformat()}")
        # El origen va antes de la marca para que «para ver» siga cerrando la
        # línea: es la última palabra de lo que hay que hacer con ella.
        if entrada.origen:
            partes.append(f"· {entrada.origen}")
        # La marca es lo que deja distinguir en la lista lo que es para ver de lo
        # que es un enlace: el archivo es el mismo, la línea dice cuál es cuál.
        if entrada.clase == CLASE_VER:
            partes.append(f"· {MARCA_VER}")
        return " ".join(partes)

    partes = [f"- **{entrada.titulo}**"]
    if entrada.autor:
        partes.append(f"— {entrada.autor}")
    partes.append(f"· {cuando.isoformat()}")
    if entrada.origen:
        partes.append(f"· {entrada.origen}")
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
        # El origen es el `fuente:` del frontmatter (04_VAULT_OBSIDIAN.md §5).
        # Sin origen se escribe `telegram`, que es lo que decía antes de que la
        # pantalla pudiera crear notas y lo que era verdad: las escribía el bot.
        f"fuente: {entrada.origen or ORIGEN_TELEGRAM}\n"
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
    clase: str | None = None,
    origen: str = ORIGEN_TELEGRAM,
    en_vault: bool = True,
) -> Resultado:
    """Guarda la entrada en el vault. Idempotente en listas, por título.

    `clase` es el género que ya decidió quien llama —el bot, para lo que llega
    sin comando—. Sin él, el género sale del comando o de la URL, y un texto
    suelto no se captura: la captura no adivina por su cuenta.

    `origen` dice de dónde llegó y `en_vault` si la nota se escribe donde
    Obsidian la ve. Los dos valores por defecto son los de siempre: lo que entra
    por el bot viene de Telegram y se guarda en la bandeja del vault. La pantalla
    es la única que pasa `manual` y `en_vault=False` (A6).
    """
    tipo = _tipo_de(clase) if clase else detectar_tipo(texto)
    if tipo is None:
        return Resultado(ok=False, error="no es un comando de captura")

    entrada = parsear(texto, clase=clase)
    if entrada is None:
        return Resultado(ok=False, tipo=tipo, error="falta el contenido")
    entrada = replace(entrada, origen=origen, en_vault=en_vault)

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
    markdown = nota_markdown(entrada, cuando)
    canonica = destino_nota(raiz_vault, entrada.titulo, en_vault=entrada.en_vault)
    ruta, reenvio = _hueco_de_nota(canonica, markdown)
    if reenvio:
        # Reenviar lo mismo —doble clic, recarga, el mismo mensaje entregado otra
        # vez— no es una idea nueva: se avisa y no se escribe ni un byte.
        return Resultado(ok=True, tipo="nota", ruta=ruta, duplicado=True, entrada=entrada)

    # Con el mismo título y otro cuerpo sí es otra nota, y nace en el hueco con
    # sufijo: escribir en el vault es lo que no se deshace, y pisar la primera
    # sería perderla.
    _escribir_atomico(ruta, markdown)
    return Resultado(ok=True, tipo="nota", ruta=ruta, entrada=entrada)


def anadir_nota(
    raiz_vault: Path,
    titulo: str,
    contenido: str = "",
    *,
    cuando: date | None = None,
    en_vault: bool = False,
) -> Resultado:
    """Crea una nota desde la pantalla, sin pasar por un mensaje (A7).

    `en_vault` viene apagado a propósito: escribir en el vault es lo que no se
    puede deshacer, así que sólo se hace cuando el usuario lo marca. Sin marcar,
    la nota se guarda en `Bandeja/.victoria/notas/`, que Obsidian no ve.

    El título es lo único obligatorio: una nota sin título no tiene nombre de
    archivo y no se inventa uno.
    """
    limpio = " ".join((titulo or "").split())[:80]
    if not limpio:
        return Resultado(ok=False, tipo="nota", error="falta el título")

    entrada = Entrada(
        tipo="nota",
        clase=CLASE_NOTA,
        titulo=limpio,
        nota=(contenido or "").strip(),
        crudo=(contenido or "").strip(),
        origen=ORIGEN_MANUAL,
        en_vault=en_vault,
    )
    if not raiz_vault.is_dir():
        return Resultado(
            ok=False, tipo="nota", entrada=entrada,
            error=f"el vault no está en este equipo: {raiz_vault}",
        )
    return _capturar_nota(raiz_vault, entrada, cuando)


# --- Lectura de la bandeja ---------------------------------------------------

FECHA_EN_LINEA = re.compile(r"^\d{4}-\d{2}-\d{2}$")
URL_EN_TEXTO = re.compile(r"https?://\S+", re.IGNORECASE)


def _entradas_de_lista(ruta: Path) -> list[str]:
    """Devuelve las líneas de una lista, sin la cabecera."""
    if not ruta.is_file():
        return []
    return [
        l.lstrip()[2:].strip()
        for l in ruta.read_text(encoding="utf-8", errors="replace").splitlines()
        if l.lstrip().startswith("- ")
    ]


def etiqueta_origen(origen: str) -> str:
    """El texto que se pinta para un origen.

    Un origen que no es un canal se enseña tal cual: el `fuente:` del frontmatter
    admite una ruta o una URL (04_VAULT_OBSIDIAN.md §5), y si la nota declara la
    suya, ése es su origen y no hay nada que traducir. Sin origen se dice
    Telegram, que es lo que era verdad hasta hoy: el bot era el único que
    escribía en la bandeja.
    """
    limpio = (origen or "").strip()
    if not limpio:
        return ETIQUETA_ORIGEN[ORIGEN_TELEGRAM]
    return ETIQUETA_ORIGEN.get(limpio, limpio)


def _origen_de(segmentos: list[str]) -> str:
    """El origen de una línea ya guardada, buscado entre sus segmentos."""
    for segmento in segmentos:
        if segmento in ETIQUETA_ORIGEN:
            return segmento
    return ORIGEN_TELEGRAM


def _clave_item(valor: str) -> str:
    """Identificador estable corto para acciones POST sobre un ítem de la bandeja."""
    return hashlib.sha256((valor or "").encode("utf-8")).hexdigest()[:16]


def _partes_de_linea(cuerpo: str, tipo: str) -> dict:
    """Una línea de lista, separada en lo que la pantalla pinta.

    El texto entero viaja en `texto`: es lo que `/api/bandeja` devolvía antes de
    que existieran los orígenes, y lo que sigue devolviendo.
    """
    segmentos = [s.strip() for s in cuerpo.split(" · ")]
    cabecera, resto = segmentos[0], segmentos[1:]
    origen = _origen_de(resto)
    fecha = next((s for s in resto if FECHA_EN_LINEA.match(s)), "")
    sobran = [s for s in resto if s and s != fecha and s != origen]

    if tipo == "enlace":
        hallado = URL_EN_TEXTO.search(cabecera)
        url = hallado.group(0) if hallado else ""
        descripcion = cabecera
        if hallado:
            descripcion = (
                cabecera[: hallado.start()] + " " + cabecera[hallado.end():]
            ).strip(" ·-—|")
        return {
            "clave": _clave_item(cuerpo),
            "texto": cuerpo,
            "url": url,
            "titulo": descripcion or url,
            "descripcion": descripcion,
            "fecha": fecha,
            "para_ver": MARCA_VER in sobran,
            "origen": etiqueta_origen(origen),
            "origen_raw": origen,
        }

    titulo, _, autor = cabecera.partition(" — ")
    nota = " · ".join(s for s in sobran if s != MARCA_VER)
    return {
        "texto": cuerpo,
        "url": "",
        "titulo": titulo.strip().strip("*").strip(),
        "descripcion": " · ".join(p for p in (autor.strip(), nota) if p),
        "fecha": fecha,
        "para_ver": MARCA_VER in sobran,
        "origen": etiqueta_origen(origen),
    }


def _url_del_cuerpo(lineas: list[str]) -> str:
    """La URL de una nota cuyo cuerpo es sólo un enlace, o nada.

    Es el caso de «un enlace de leer una vez»: la nota guarda la dirección y la
    pantalla la pinta como enlace en vez de como texto muerto.
    """
    texto = " ".join(" ".join(lineas).split())
    return texto if es_url(texto) else ""


def _partes_de_nota(texto: str) -> dict:
    """El título, el cuerpo y metadatos básicos de una nota, sin su frontmatter.

    Lo usan la pantalla y la comprobación de reenvío: una sola forma de leer una
    nota. El cuerpo vuelve sin las líneas vacías del final, que son el salto de
    `nota_markdown` y no parte de lo que el usuario escribió.
    """
    titulo, fuente, status, source = "", "", "", ""
    cuerpo: list[str] = []
    en_frontmatter = False
    for numero, linea in enumerate(texto.splitlines()):
        # El frontmatter sólo puede abrirse en la primera línea: un `---` suelto
        # más abajo es una regla del cuerpo y no puede tragarse la nota entera.
        if linea.strip() == "---" and (en_frontmatter or numero == 0):
            en_frontmatter = not en_frontmatter
            continue
        if en_frontmatter:
            clave, _, valor = linea.partition(":")
            k = clave.strip().lower()
            v = valor.strip().strip('"').strip("'")
            if k == "fuente":
                fuente = v
            elif k == "title" and not titulo:
                titulo = v
            elif k == "status":
                status = v.lower()
            elif k == "source":
                source = v
            continue
        if not titulo and linea.startswith("# "):
            titulo = linea[2:].strip()
            continue
        cuerpo.append(linea)

    while cuerpo and not cuerpo[-1].strip():
        cuerpo.pop()
    return {
        "titulo": titulo,
        "fuente": fuente,
        "status": status,
        "source": source,
        "cuerpo": cuerpo,
    }


def _leer_nota(ruta: Path, *, en_vault: bool, raiz_vault: Path | None = None) -> dict:
    """Lo que la pantalla necesita de una nota: título, origen y dónde vive.

    El origen sale del `fuente:` del frontmatter, que es el campo que la nota ya
    llevaba, así que las notas de antes se leen sin migrar nada.
    """
    partes = _partes_de_nota(ruta.read_text(encoding="utf-8", errors="replace"))
    if raiz_vault is not None:
        ruta_rel = ruta.relative_to(raiz_vault).as_posix()
    else:
        carpeta = CARPETA_NOTAS if en_vault else CARPETA_SIN_VAULT
        ruta_rel = f"{carpeta}/{ruta.name}"
    url = partes["source"] if es_url(partes["source"]) else _url_del_cuerpo(partes["cuerpo"])
    return {
        "clave": _clave_item(ruta_rel),
        "ruta_rel": ruta_rel,
        "titulo": partes["titulo"] or ruta.stem,
        "archivo": ruta.name,
        "origen": etiqueta_origen(partes["fuente"]),
        "en_vault": en_vault,
        "status": partes["status"],
        "url": url,
    }


_LISTAS_BANDEJA = frozenset({"libros.md", "para-leer.md", "documentos.md"})
_ESTADOS_RESUELTOS = frozenset({"leido", "leído", "archivado", "descartado"})


def _archivos_notas_bandeja(raiz_vault: Path) -> list[tuple[Path, bool]]:
    """Lista `(ruta, en_vault)` de las notas pendientes dentro de `Bandeja/`."""
    salida: list[tuple[Path, bool]] = []
    for carpeta, en_vault in ((CARPETA_NOTAS, True), (CARPETA_SIN_VAULT, False)):
        raiz = raiz_vault / carpeta
        if raiz.is_dir():
            for f in sorted(raiz.glob("*.md")):
                salida.append((f, en_vault))
    bandeja_raiz = raiz_vault / "Bandeja"
    if bandeja_raiz.is_dir():
        for f in sorted(bandeja_raiz.glob("*.md")):
            if f.name.lower() in _LISTAS_BANDEJA:
                continue
            salida.append((f, True))
    return salida


_BANDEJA_CACHE: dict[str, tuple[tuple, dict]] = {}


def _stat_archivo(ruta: Path) -> tuple[str, int, int]:
    try:
        st = ruta.stat()
        return (str(ruta), st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(ruta), -1, -1)


def listar_bandeja(raiz_vault: Path) -> dict:
    """Lo que hay pendiente en la bandeja, con caché validada por mtime/size.

    Las notas se leen de dos carpetas: la que Obsidian ve y la que se queda sólo
    en VictorIA (`CARPETA_SIN_VAULT`), además de notas sueltas `Bandeja/*.md`
    que no estén ya marcadas como leídas/archivadas.
    """
    ruta_libros = destino_lista(raiz_vault, "libro")
    ruta_enlaces = destino_lista(raiz_vault, "enlace")
    archivos_notas = _archivos_notas_bandeja(raiz_vault)
    firma = (
        _stat_archivo(ruta_libros),
        _stat_archivo(ruta_enlaces),
        tuple(_stat_archivo(f) for f, _ in archivos_notas),
    )
    clave_cache = str(raiz_vault)
    prev = _BANDEJA_CACHE.get(clave_cache)
    if prev is not None and prev[0] == firma:
        cacheadas = prev[1]
        return {
            "libros": list(cacheadas["libros"]),
            "enlaces": list(cacheadas["enlaces"]),
            "notas": list(cacheadas["notas"]),
            "total": cacheadas["total"],
        }

    libros = [
        _partes_de_linea(cuerpo, "libro")
        for cuerpo in _entradas_de_lista(ruta_libros)
    ]
    enlaces = [
        _partes_de_linea(cuerpo, "enlace")
        for cuerpo in _entradas_de_lista(ruta_enlaces)
    ]

    notas: list[dict] = []
    for f, en_vault in archivos_notas:
        info = _leer_nota(f, en_vault=en_vault, raiz_vault=raiz_vault)
        if info["status"] in _ESTADOS_RESUELTOS:
            continue
        notas.append(info)

    resultado = {
        "libros": libros,
        "enlaces": enlaces,
        "notas": notas,
        "total": len(libros) + len(enlaces) + len(notas),
    }
    _BANDEJA_CACHE[clave_cache] = (firma, resultado)
    return {
        "libros": list(libros),
        "enlaces": list(enlaces),
        "notas": list(notas),
        "total": resultado["total"],
    }


# --- Adjuntos ----------------------------------------------------------------

CARPETA_ADJUNTOS = "Bandeja/adjuntos"
LISTA_DOCUMENTOS = "Bandeja/documentos.md"
LIMITE_TELEGRAM_MB = 20  # límite de descarga del bot (verificado en la doc oficial)

CABECERA_DOCUMENTOS = """# Documentos recibidos

Archivos que llegaron por Telegram y esperan revisión. Los ficheros viven en
`Bandeja/adjuntos/`. El bot los guarda; no los procesa ni los indexa todavía.

"""


@dataclass(frozen=True)
class Adjunto:
    ok: bool
    ruta: Path | None = None
    error: str = ""
    nombre: str = ""
    bytes_: int = 0


def _nombre_seguro(nombre: str, respaldo: str = "documento") -> str:
    """Sin rutas ni caracteres peligrosos, pero conservando los acentos.

    `Path(...).name` corta cualquier `../`, y el resto quita lo que rompe el
    sistema de archivos sin destrozar el nombre que el usuario reconoce.
    """
    base = Path(nombre or respaldo).name
    limpio = re.sub(r"[^\w.\- ]+", "", base, flags=re.UNICODE)
    limpio = re.sub(r"\s+", " ", limpio).strip(" .-")
    return limpio[:80] or respaldo


def guardar_adjunto(
    raiz_vault: Path,
    nombre: str,
    contenido: bytes,
    *,
    cuando: date | None = None,
    mime: str = "",
) -> Adjunto:
    """Guarda un archivo recibido. No lo procesa: cuarentena, no ingestión.

    El nombre y el tipo vienen del **mensaje**, no de `getFile`, que no los
    conserva (verificado en la documentación de Telegram).
    """
    cuando = cuando or date.today()
    if not raiz_vault.is_dir():
        return Adjunto(ok=False, error=f"el vault no está en este equipo: {raiz_vault}")

    nombre_limpio = _nombre_seguro(nombre)
    carpeta = raiz_vault / CARPETA_ADJUNTOS
    carpeta.mkdir(parents=True, exist_ok=True)

    destino = carpeta / nombre_limpio
    if destino.exists():
        destino = carpeta / f"{cuando.isoformat()}-{nombre_limpio}"

    destino.write_bytes(contenido)

    lista = raiz_vault / LISTA_DOCUMENTOS
    nuevo = not lista.is_file()
    with lista.open("a", encoding="utf-8", newline="\n") as fh:
        if nuevo:
            fh.write(CABECERA_DOCUMENTOS)
        kb = len(contenido) / 1024
        extra = f" · {mime}" if mime else ""
        fh.write(
            f"- **{nombre_limpio}** · {cuando.isoformat()} · "
            f"{kb:,.0f} KB{extra} · `{CARPETA_ADJUNTOS}/{destino.name}`\n"
        )

    return Adjunto(ok=True, ruta=destino, nombre=nombre_limpio, bytes_=len(contenido))


def listar_adjuntos(raiz_vault: Path) -> list[dict]:
    carpeta = raiz_vault / CARPETA_ADJUNTOS
    if not carpeta.is_dir():
        return []
    return [
        {"nombre": f.name, "bytes": f.stat().st_size}
        for f in sorted(carpeta.iterdir(), reverse=True)
        if f.is_file()
    ]


# --- Resolución post-lectura (A19) -------------------------------------------

CARPETAS_DESTINO = ("Conceptos", "Proyectos", "Master", "Bandeja/notas")
ACCIONES_POST_LECTURA = ("integrar", "rag", "quitar")


@dataclass(frozen=True)
class ResultadoResolucion:
    ok: bool
    accion: str = ""
    titulo: str = ""
    ruta: Path | None = None
    ruta_rel: str = ""
    texto_nota: str = ""
    fuente: str = ""
    error: str = ""


def _marcar_leida_markdown(texto: str, *, cuando: date | None = None) -> str:
    """Actualiza o añade `status: leido` en el frontmatter sin tocar el cuerpo."""
    cuando = cuando or date.today()
    norm = texto.replace("\r\n", "\n")
    if norm.startswith("---\n"):
        partes = norm.split("---\n", 2)
        if len(partes) == 3:
            bloque, cuerpo = partes[1], partes[2]
            if re.search(r"^status:\s*.*$", bloque, re.MULTILINE | re.IGNORECASE):
                bloque = re.sub(
                    r"^status:\s*.*$",
                    "status: leido",
                    bloque,
                    count=1,
                    flags=re.MULTILINE | re.IGNORECASE,
                )
            else:
                bloque = bloque.rstrip("\n") + "\nstatus: leido\n"
            return f"---\n{bloque}---\n{cuerpo}"
    return (
        "---\n"
        "tipo: nota\n"
        "clasificacion: internal\n"
        "status: leido\n"
        f"fecha: {cuando.isoformat()}\n"
        "---\n\n"
        + norm.lstrip("\n")
    )


def _enlace_a_markdown(info: dict, cuando: date | None = None) -> str:
    """Convierte un ítem de `Bandeja/para-leer.md` en nota Markdown para el vault."""
    cuando = cuando or date.today()
    titulo = info.get("titulo") or info.get("url") or "Lectura"
    url = info.get("url") or ""
    fecha = info.get("fecha") or cuando.isoformat()
    fuente = info.get("origen_raw") or ORIGEN_TELEGRAM
    desc = info.get("descripcion") or ""

    lineas_fm = [
        "---",
        "tipo: nota",
        "clasificacion: internal",
        f"fuente: {fuente}",
        f"fecha: {fecha}",
        "status: leido",
    ]
    if url:
        lineas_fm.append(f"source: {url}")
    lineas_fm.append("---")

    cuerpo = [f"# {titulo}", ""]
    if url:
        cuerpo.append(f"- **Enlace**: {url}")
    if desc and desc != titulo:
        cuerpo.append(f"\n{desc}")
    elif not url:
        cuerpo.append(info.get("texto") or titulo)
    return "\n".join(lineas_fm) + "\n\n" + "\n".join(cuerpo) + "\n"


def _reescribir_lista_sin_indice(ruta: Path, indice_objetivo: int) -> None:
    """Elimina la línea `- ...` nº `indice_objetivo` de una lista preservando cabecera."""
    lineas = ruta.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").splitlines()
    nuevas: list[str] = []
    idx_item = -1
    for linea in lineas:
        if linea.lstrip().startswith("- "):
            idx_item += 1
            if idx_item == indice_objetivo:
                continue
        nuevas.append(linea)
    texto_final = "\n".join(nuevas).rstrip("\n") + "\n"
    _escribir_atomico(ruta, texto_final)


def _resolver_enlace(
    raiz_vault: Path,
    clave: str,
    accion: str,
    carpeta: str,
    cuando: date,
) -> ResultadoResolucion:
    ruta_lista = destino_lista(raiz_vault, "enlace")
    entradas = _entradas_de_lista(ruta_lista)
    hallado = next(
        ((i, c) for i, c in enumerate(entradas) if _clave_item(c) == clave or c == clave),
        None,
    )
    if hallado is None:
        return ResultadoResolucion(ok=False, error="entrada no encontrada o ya resuelta")

    indice, cuerpo = hallado
    info = _partes_de_linea(cuerpo, "enlace")

    if accion == "quitar":
        _reescribir_lista_sin_indice(ruta_lista, indice)
        return ResultadoResolucion(
            ok=True,
            accion=accion,
            titulo=info["titulo"],
            ruta=ruta_lista,
        )

    markdown = _enlace_a_markdown(info, cuando=cuando)
    canonica = raiz_vault / carpeta / f"{_slug_archivo(info['titulo'])}.md"
    destino, reenvio = _hueco_de_nota(canonica, markdown)
    if not reenvio:
        _escribir_atomico(destino, markdown)
    _reescribir_lista_sin_indice(ruta_lista, indice)
    ruta_rel = destino.relative_to(raiz_vault).as_posix()
    texto_rag = "\n".join(
        x for x in (info["titulo"], info["url"], info["descripcion"], cuerpo) if x
    )
    return ResultadoResolucion(
        ok=True,
        accion=accion,
        titulo=info["titulo"],
        ruta=destino,
        ruta_rel=ruta_rel,
        texto_nota=texto_rag,
        fuente=info.get("origen_raw") or ORIGEN_TELEGRAM,
    )


def _resolver_nota(
    raiz_vault: Path,
    clave: str,
    accion: str,
    carpeta: str,
    cuando: date,
) -> ResultadoResolucion:
    bandeja_base = (raiz_vault / "Bandeja").resolve()
    hallado = None
    for ruta_nota, en_vault in _archivos_notas_bandeja(raiz_vault):
        info = _leer_nota(ruta_nota, en_vault=en_vault, raiz_vault=raiz_vault)
        if info["clave"] == clave or info["ruta_rel"] == clave:
            hallado = (ruta_nota, info)
            break

    if hallado is None:
        return ResultadoResolucion(ok=False, error="nota no encontrada o ya resuelta")

    ruta_nota, info = hallado
    if not ruta_nota.resolve().is_relative_to(bandeja_base):
        return ResultadoResolucion(ok=False, error="ruta fuera de Bandeja no permitida")

    if accion == "quitar":
        ruta_nota.unlink()
        return ResultadoResolucion(
            ok=True,
            accion=accion,
            titulo=info["titulo"],
            ruta=ruta_nota,
            ruta_rel=info["ruta_rel"],
        )

    crudo = ruta_nota.read_text(encoding="utf-8", errors="replace")
    markdown = _marcar_leida_markdown(crudo, cuando=cuando)
    partes = _partes_de_nota(markdown)
    canonica = raiz_vault / carpeta / ruta_nota.name

    if ruta_nota.resolve() == canonica.resolve():
        _escribir_atomico(ruta_nota, markdown)
        destino = ruta_nota
    else:
        destino, reenvio = _hueco_de_nota(canonica, markdown)
        if not reenvio:
            _escribir_atomico(destino, markdown)
        ruta_nota.unlink()

    ruta_rel = destino.relative_to(raiz_vault).as_posix()
    cuerpo_txt = "\n".join(partes["cuerpo"]).strip()
    texto_rag = "\n\n".join(x for x in (info["titulo"], cuerpo_txt) if x)
    return ResultadoResolucion(
        ok=True,
        accion=accion,
        titulo=info["titulo"],
        ruta=destino,
        ruta_rel=ruta_rel,
        texto_nota=texto_rag or info["titulo"],
        fuente=partes.get("fuente") or ORIGEN_TELEGRAM,
    )


def resolver_post_lectura(
    raiz_vault: Path,
    tipo_origen: str,
    clave: str,
    accion: str,
    *,
    carpeta: str = "Conceptos",
    cuando: date | None = None,
) -> ResultadoResolucion:
    """Ejecuta la decisión del usuario tras leer una entrada de Bandeja (A19).

    Acciones válidas:
    - `integrar`: mueve/convierte a Markdown con `status: leido` en la carpeta
      elegida de Obsidian (`Conceptos`, `Proyectos`, `Master`, `Bandeja/notas`).
    - `rag`: igual que `integrar` para fijar el Markdown como fuente de verdad
      y devuelve el texto/ruta listos para indexar y procesar en Segundo Cerebro.
    - `quitar`: retira la entrada de `Bandeja/para-leer.md` o borra el borrador
      dentro de `Bandeja/`.
    """
    cuando = cuando or date.today()
    accion_limpia = (accion or "").strip().lower()
    if accion_limpia not in ACCIONES_POST_LECTURA:
        return ResultadoResolucion(ok=False, error=f"acción no válida: {accion!r}")

    tipo_limpio = (tipo_origen or "").strip().lower()
    if tipo_limpio not in ("enlace", "nota"):
        return ResultadoResolucion(ok=False, error=f"tipo no válido: {tipo_origen!r}")

    clave_limpia = (clave or "").strip()
    if not clave_limpia:
        return ResultadoResolucion(ok=False, error="falta identificar la entrada")

    carpeta_limpia = (carpeta or "Conceptos").strip() or "Conceptos"
    if carpeta_limpia not in CARPETAS_DESTINO:
        return ResultadoResolucion(ok=False, error=f"carpeta no permitida: {carpeta_limpia!r}")

    if not raiz_vault.is_dir():
        return ResultadoResolucion(
            ok=False, error=f"el vault no está en este equipo: {raiz_vault}"
        )

    if tipo_limpio == "enlace":
        return _resolver_enlace(raiz_vault, clave_limpia, accion_limpia, carpeta_limpia, cuando)
    return _resolver_nota(raiz_vault, clave_limpia, accion_limpia, carpeta_limpia, cuando)
