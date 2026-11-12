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

import re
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


def destino_nota(raiz_vault: Path, titulo: str, *, en_vault: bool = True) -> Path:
    """El archivo de la nota: el que ve Obsidian, o el que se queda en VictorIA."""
    base = normalizar(titulo).replace(" ", "-")[:60] or "nota"
    carpeta = CARPETA_NOTAS if en_vault else CARPETA_SIN_VAULT
    return raiz_vault / carpeta / f"{base}.md"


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
    ruta = destino_nota(raiz_vault, entrada.titulo, en_vault=entrada.en_vault)
    if ruta.is_file():
        # Una nota es un archivo: si ya existe, no se pisa. Se avisa.
        return Resultado(ok=True, tipo="nota", ruta=ruta, duplicado=True, entrada=entrada)

    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(nota_markdown(entrada, cuando), encoding="utf-8", newline="\n")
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
            "texto": cuerpo,
            "url": url,
            "titulo": descripcion or url,
            "descripcion": descripcion,
            "fecha": fecha,
            "para_ver": MARCA_VER in sobran,
            "origen": etiqueta_origen(origen),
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


def _leer_nota(ruta: Path, *, en_vault: bool) -> dict:
    """Lo que la pantalla necesita de una nota: título, origen y dónde vive.

    El origen sale del `fuente:` del frontmatter, que es el campo que la nota ya
    llevaba, así que las notas de antes se leen sin migrar nada.
    """
    texto = ruta.read_text(encoding="utf-8", errors="replace")
    titulo, fuente = "", ""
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
            if clave.strip() == "fuente":
                fuente = valor.strip()
            continue
        if not titulo and linea.startswith("# "):
            titulo = linea[2:].strip()
            continue
        cuerpo.append(linea)

    return {
        "titulo": titulo or ruta.stem,
        "archivo": ruta.name,
        "origen": etiqueta_origen(fuente),
        "en_vault": en_vault,
        "url": _url_del_cuerpo(cuerpo),
    }


def listar_bandeja(raiz_vault: Path) -> dict:
    """Lo que hay pendiente en la bandeja, para mostrarlo en el dashboard.

    Las notas se leen de dos carpetas: la que Obsidian ve y la que se queda sólo
    en VictorIA (`CARPETA_SIN_VAULT`). Cada nota dice en qué lado está, que es la
    mitad de la decisión que el usuario tomó al crearla (A6).
    """
    libros = [
        _partes_de_linea(cuerpo, "libro")
        for cuerpo in _entradas_de_lista(destino_lista(raiz_vault, "libro"))
    ]
    enlaces = [
        _partes_de_linea(cuerpo, "enlace")
        for cuerpo in _entradas_de_lista(destino_lista(raiz_vault, "enlace"))
    ]

    notas: list[dict] = []
    for carpeta, en_vault in ((CARPETA_NOTAS, True), (CARPETA_SIN_VAULT, False)):
        raiz = raiz_vault / carpeta
        if not raiz.is_dir():
            continue
        notas.extend(_leer_nota(f, en_vault=en_vault) for f in sorted(raiz.glob("*.md")))

    return {"libros": libros, "enlaces": enlaces, "notas": notas,
            "total": len(libros) + len(enlaces) + len(notas)}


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
