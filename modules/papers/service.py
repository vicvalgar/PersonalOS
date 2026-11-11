"""Papers: la fuente arXiv y su caché (T2). El feed es T3 y el resumen, T4.

Lo que este archivo decide y todavía no hace:

  - **La fuente es arXiv, y sólo arXiv.** Se consulta su API pública por temas
    —una semilla de categorías, no una lista que el usuario edite: seguir temas
    es una tarea posterior— y lo que vuelve se guarda en `papers_paper`. El
    transporte se inyecta para poder probar sin red, igual que el `buscador` del
    Clima.
  - **El resumen es T4.** Nada de LLM en este archivo: el módulo declara
    `necesita_llm` y su `ruta_sin_llm`, y el router es quien decide qué modelo.
  - **La nota del vault es T5.** `CARPETA_VAULT` ya está declarada porque la
    carpeta es del módulo y no del usuario (regla dura 3): se escribe sólo en
    archivos que el módulo posee, y para eso hay que saber cuáles son.

Sin FastAPI y sin Jinja: este archivo se prueba solo, y por eso se prueba.
"""

from __future__ import annotations

import json
import re
import sqlite3
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

# La carpeta del vault donde el módulo deja sus notas (T5). Es suya: el módulo
# no escribe en las del usuario (regla dura 3), y por eso el nombre se decide
# acá y no en la pantalla.
CARPETA_VAULT = "Papers"

# La API pública de arXiv: sin clave y sin registro, así que no hay credencial
# que filtrar (ADR 002, regla 1). Lo único que sale del equipo es la consulta por
# categorías; lo que vuelve es un dato público.
API = "http://export.arxiv.org/api/query"

# El mismo agente que usan el Clima y el Lector: un User-Agent propio y honesto.
AGENTE = "VictorIA/0.1"

# Plazo corto a propósito: el refresco se pide desde una pantalla y una red
# colgada no puede dejarla esperando. arXiv tarda más que una página normal, así
# que son seis segundos y no los cuatro del Lector.
PLAZO = 6.0

# Cuántos papers se piden por refresco. Acotado a propósito: el feed se recorre
# de uno en uno (S2), y una respuesta de cientos de entradas no la lee nadie.
MAX_RESULTADOS = 25

# La semilla de temas: las categorías de arXiv que sigue el feed. Es una
# constante y no una tabla porque todavía no se eligen desde la pantalla: seguir
# temas es una tarea posterior, y una tabla vacía sería una promesa que la UI no
# cumple. El orden es el de la consulta, no una preferencia.
CATEGORIAS = ("cs.AI", "cs.LG", "cs.CL", "cs.CV")

# De dónde salió el paper, tal cual se guarda en `papers_paper.fuente`. Es la
# mitad de la clave natural `(fuente, id_externo)`: el día que haya una segunda
# fuente, sus ids no chocan con los de arXiv.
FUENTE = "arxiv"

# El motivo del estado vacío, en un solo sitio: el feed y el estado no pueden
# decirlo distinto sin querer (la misma lección que `SIN_ARTICULO` del Lector).
MOTIVO_VACIO = (
    "Todavía no hay papers guardados: el feed se llena al refrescar contra arXiv"
)

# El espacio de nombres del Atom de arXiv. Se usa en cada búsqueda en vez de
# repetir la URL: un namespace mal escrito no falla, devuelve cero entradas.
NS = {"atom": "http://www.w3.org/2005/Atom"}

# Las dos tablas del módulo. Toda tabla lleva el prefijo `papers_` (ADR 003,
# regla 3) y el DDL es idempotente: se aplica en cada arranque y no toca lo
# guardado.
#
# `UNIQUE (fuente, id_externo)` es la clave natural de un paper, y es lo que
# hace idempotente el refresco de T2: el mismo paper visto dos veces se
# actualiza, no se duplica. `UNIQUE (paper_id)` es la misma decisión para el
# resumen: uno por paper, y `modelo` dice cuál lo escribió. Regenerarlo con otro
# modelo reemplaza el anterior en vez de dejar dos verdades sobre el mismo paper.
TABLAS = [
    """
    CREATE TABLE IF NOT EXISTS papers_paper (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        fuente      TEXT NOT NULL,               -- de dónde salió: "arxiv" en T2
        id_externo  TEXT NOT NULL,               -- el id de esa fuente
        titulo      TEXT NOT NULL,
        abstract    TEXT NOT NULL DEFAULT '',
        autores     TEXT NOT NULL DEFAULT '',    -- una lista de nombres, en JSON
        publicado   TEXT NOT NULL,               -- ISO, el día que dice la fuente
        url         TEXT NOT NULL,
        obtenido_en TEXT NOT NULL                -- ISO, cuándo lo trajo este equipo
    );
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS papers_paper_fuente ON papers_paper (fuente, id_externo);
    """,
    """
    CREATE TABLE IF NOT EXISTS papers_resumen (
        id       INTEGER PRIMARY KEY AUTOINCREMENT,
        paper_id INTEGER NOT NULL REFERENCES papers_paper (id) ON DELETE CASCADE,
        texto    TEXT NOT NULL,                  -- la síntesis, no el abstract recortado
        modelo   TEXT NOT NULL,                  -- qué modelo lo escribió
        creado   TEXT NOT NULL                   -- ISO
    );
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS papers_resumen_paper ON papers_resumen (paper_id);
    """,
]


def sin_red(motivo: str = MOTIVO_VACIO) -> dict:
    """El estado vacío con su motivo (S5).

    Sin conexión el módulo no se rompe: devuelve esto y el resto de la app sigue.
    Una lista vacía nunca va sola: sin el motivo, la pantalla no distingue «no
    hay papers» de «esto está roto».

    `motivo` se puede cambiar porque el vacío tiene más de una causa: «todavía no
    se refrescó» no es lo mismo que «arXiv no contestó», y la pantalla tiene que
    poder decirlo (S5). El motivo por defecto es el de la caché vacía.
    """
    return {
        "papers": [],
        "motivo": motivo,
        "desde_cache": False,
        "obtenido_en": "",
    }


# --- La fuente: arXiv ---------------------------------------------------------

def _url(categorias=CATEGORIAS, max_resultados: int = MAX_RESULTADOS) -> str:
    """La consulta a la API: las categorías seguidas, lo último enviado primero.

    Se piden las categorías con `OR` en una sola consulta en vez de una por tema:
    arXiv cobra una petición por consulta y el feed es uno solo.
    """
    params = {
        "search_query": " OR ".join(f"cat:{categoria}" for categoria in categorias),
        "start": "0",
        "max_results": str(max_resultados),
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    return f"{API}?{urllib.parse.urlencode(params)}"


def obtener_remoto(url: str, *, timeout: float = PLAZO) -> bytes:
    """El Atom de arXiv. La única salida a la red de todo el módulo."""
    peticion = urllib.request.Request(url, headers={"User-Agent": AGENTE})
    with urllib.request.urlopen(peticion, timeout=timeout) as respuesta:
        return respuesta.read()


def _texto(elemento, ruta: str) -> str:
    """El texto de un hijo del Atom, con los espacios colapsados.

    arXiv parte el título y el abstract en líneas duras: sin colapsar, la tarjeta
    muestra un título cortado a la mitad. Los espacios de más también se van.
    Nunca levanta: un elemento que falta es texto vacío.
    """
    if elemento is None:
        return ""
    hijo = elemento.find(ruta, NS)
    if hijo is None or hijo.text is None:
        return ""
    return " ".join(hijo.text.split())


def _id_externo(valor: str) -> str:
    """`http://arxiv.org/abs/2401.01234v2` -> `arXiv:2401.01234`.

    La versión se cae a propósito: `v1` y `v2` son el mismo paper, y la clave
    natural `(fuente, id_externo)` tiene que verlos igual o cada corrección de
    arXiv duplicaría la entrada. Los ids viejos (`hep-th/9901001`) se conservan
    enteros porque su barra es parte del id.
    """
    resto = (valor or "").strip()
    if resto.startswith("arXiv:"):
        resto = resto[len("arXiv:"):]
    else:
        resto = re.sub(r"^https?://(?:www\.)?arxiv\.org/abs/", "", resto)
    resto = re.sub(r"v\d+$", "", resto).strip("/")
    return f"arXiv:{resto}" if resto else ""


def interpretar(crudo: bytes | str) -> list[dict]:
    """El Atom de arXiv, ya en papers listos para guardar.

    Devuelve una lista de diccionarios con las columnas de `papers_paper`. Un XML
    ilegible levanta `ValueError`: quien llama decide si eso es un motivo para la
    pantalla (`consultar` lo convierte en el estado vacío) o un error de verdad.

    Una entrada sin id o sin título se salta: sin id no hay clave natural, y sin
    título no hay tarjeta que enseñar. Los autores se guardan como lista en JSON
    porque así lo declara la tabla, y un nombre vacío no se guarda.
    """
    if isinstance(crudo, str):
        # `fromstring` no acepta una cadena con declaración de codificación; el
        # transporte de verdad devuelve bytes, pero un test puede devolver texto.
        crudo = crudo.encode("utf-8")
    try:
        raiz = ET.fromstring(crudo)
    except ET.ParseError as exc:
        raise ValueError(f"el Atom no se pudo leer: {exc}") from exc

    papers: list[dict] = []
    for entrada in raiz.findall("atom:entry", NS):
        id_externo = _id_externo(_texto(entrada, "atom:id"))
        titulo = _texto(entrada, "atom:title")
        if not id_externo or not titulo:
            continue

        # El enlace `alternate` es la página del paper; si falta, el id ya es una
        # URL de `abs`, así que sirve igual.
        enlace = entrada.find("atom:link[@rel='alternate']", NS)
        url = (enlace.get("href") if enlace is not None else "") or _texto(
            entrada, "atom:id"
        )
        autores = [
            _texto(autor, "atom:name")
            for autor in entrada.findall("atom:author", NS)
        ]

        papers.append(
            {
                "fuente": FUENTE,
                "id_externo": id_externo,
                "titulo": titulo,
                "abstract": _texto(entrada, "atom:summary"),
                "autores": json.dumps(
                    [nombre for nombre in autores if nombre], ensure_ascii=False
                ),
                "publicado": _texto(entrada, "atom:published"),
                "url": url.strip(),
            }
        )
    return papers


def consultar(
    transporte=obtener_remoto,
    *,
    categorias=CATEGORIAS,
    max_resultados: int = MAX_RESULTADOS,
    timeout: float = PLAZO,
) -> dict:
    """Los papers de arXiv, o el estado vacío con el motivo (S5).

    `transporte` se inyecta para poder probar sin red, igual que el `buscador`
    del Clima: recibe la URL y el plazo, y devuelve el Atom en bytes o en texto.

    Nunca levanta: sin red, con el plazo vencido o con un Atom ilegible devuelve
    el estado vacío con el motivo en español, y la ruta que lo llame sigue
    respondiendo (S5, ADR 003 regla 1). El motivo dice cuál de las tres cosas
    pasó, porque «no hay papers» y «esto está roto» no son lo mismo.

    No escribe nada: guardar es `guardar`. Separarlo es lo que hace que un fallo
    de red no toque la caché.
    """
    try:
        crudo = transporte(_url(categorias, max_resultados), timeout=timeout)
    except Exception as exc:  # noqa: BLE001 - sin red, se dice y se sigue
        return sin_red(f"No se pudo consultar arXiv: {type(exc).__name__}")

    try:
        papers = interpretar(crudo)
    except Exception as exc:  # noqa: BLE001 - una respuesta rota no rompe la app
        return sin_red(f"No se pudo leer la respuesta de arXiv: {type(exc).__name__}")

    if not papers:
        return sin_red("arXiv no devolvió papers para los temas seguidos")

    return {"papers": papers, "motivo": "", "desde_cache": False, "obtenido_en": ""}


# --- La caché -----------------------------------------------------------------

def leer_feed(conn: sqlite3.Connection) -> list[dict]:
    """Los papers guardados, el más nuevo primero.

    Vacío es un valor legítimo: significa que todavía no se consultó la fuente,
    no que algo falló. El motivo de ese vacío lo dice `sin_red()`.
    """
    filas = conn.execute(
        "SELECT id, fuente, id_externo, titulo, abstract, autores, publicado, url, "
        "obtenido_en FROM papers_paper ORDER BY publicado DESC, id DESC"
    ).fetchall()
    return [dict(fila) for fila in filas]


def total(conn: sqlite3.Connection) -> int:
    """Cuántos papers hay en la caché."""
    fila = conn.execute("SELECT COUNT(*) AS total FROM papers_paper").fetchone()
    return int(fila["total"] or 0)


def _fecha(valor) -> str:
    """El día de una marca ISO, o el texto tal cual si no se puede leer.

    Se queda con el día: la pantalla dice de cuándo es la caché y la hora no
    cambia ninguna decisión. Nunca levanta: una fila con la fecha rota no puede
    tumbar el estado del módulo.
    """
    try:
        return datetime.fromisoformat(str(valor)).date().isoformat()
    except (TypeError, ValueError):
        return str(valor or "")


def estado(conn: sqlite3.Connection) -> str:
    """Por qué el feed está como está, en una frase.

    Con la caché vacía es el motivo del vacío (S5). Con papers guardados dice
    cuántos hay y de cuándo son: T1 devolvía siempre el motivo del vacío y
    mentía en cuanto hubiera un paper, porque una pantalla llena explicando que
    no hay nada es peor que no explicar nada.
    """
    fila = conn.execute(
        "SELECT COUNT(*) AS total, MAX(obtenido_en) AS ultimo FROM papers_paper"
    ).fetchone()
    cuantos = int(fila["total"] or 0)
    if cuantos == 0:
        return MOTIVO_VACIO
    plural = "" if cuantos == 1 else "s"
    return (
        f"{cuantos} paper{plural} guardado{plural} en la caché, "
        f"el último el {_fecha(fila['ultimo'])}"
    )


def _normalizar(papers) -> list[dict]:
    """Las filas listas para la tabla, sin duplicados dentro del mismo lote.

    Un lote puede traer el mismo paper dos veces (arXiv repite entradas entre
    categorías): se queda la primera, y así el recuento de nuevos es el de filas
    que de verdad aparecieron. Una entrada sin id o sin título se descarta por el
    mismo motivo que en `interpretar`.
    """
    filas: list[dict] = []
    vistas: set[tuple[str, str]] = set()
    for paper in papers or []:
        if not isinstance(paper, dict):
            continue
        id_externo = str(paper.get("id_externo") or "").strip()
        titulo = str(paper.get("titulo") or "").strip()
        if not id_externo or not titulo:
            continue
        fuente = str(paper.get("fuente") or FUENTE).strip() or FUENTE
        clave = (fuente, id_externo)
        if clave in vistas:
            continue
        vistas.add(clave)

        autores = paper.get("autores") or []
        if not isinstance(autores, str):
            autores = json.dumps([str(a) for a in autores], ensure_ascii=False)

        filas.append(
            {
                "fuente": fuente,
                "id_externo": id_externo,
                "titulo": titulo,
                "abstract": str(paper.get("abstract") or ""),
                "autores": autores,
                "publicado": str(paper.get("publicado") or ""),
                "url": str(paper.get("url") or ""),
            }
        )
    return filas


def _guardadas(conn: sqlite3.Connection) -> set[tuple[str, str]]:
    """Las claves naturales que ya están en la tabla.

    Se lee la tabla entera y no una consulta por paper: la tabla es un feed
    (decenas de filas), no un corpus, y así el recuento de nuevos se hace en una
    sola pasada, dentro de la misma transacción que escribe.
    """
    return {
        (fila["fuente"], fila["id_externo"])
        for fila in conn.execute("SELECT fuente, id_externo FROM papers_paper")
    }


def guardar(conn: sqlite3.Connection, papers) -> dict:
    """Guarda los papers en la caché y dice cuántos eran nuevos.

    La clave natural es `(fuente, id_externo)` —el índice único de T1—, así que
    guardar dos veces el mismo lote no duplica nada: actualiza el título, el
    abstract y los autores, porque arXiv corrige los suyos, y **no** toca
    `obtenido_en`, que es cuándo lo trajo este equipo la primera vez. Pisarlo
    convertiría la caché en un «todo es de ahora» y la fecha dejaría de servir.

    Devuelve `{"nuevos", "actualizados", "total"}`. `nuevos` se cuenta antes de
    escribir, dentro de la misma transacción, para que sea el número de este lote
    y no el de la tabla.

    SAVEPOINT y no BEGIN: vale igual si la conexión ya está en una transacción
    (los tests comparten una en memoria) o si va en autocommit (la app), y así un
    fallo a medio escribir no deja media caché.
    """
    filas = _normalizar(papers)
    if not filas:
        return {"nuevos": 0, "actualizados": 0, "total": total(conn)}

    ahora = datetime.now(timezone.utc).isoformat()
    conn.execute("SAVEPOINT papers_guardar")
    try:
        previas = _guardadas(conn)
        conn.executemany(
            "INSERT INTO papers_paper (fuente, id_externo, titulo, abstract, "
            "autores, publicado, url, obtenido_en) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(fuente, id_externo) DO UPDATE SET "
            "titulo=excluded.titulo, abstract=excluded.abstract, "
            "autores=excluded.autores, publicado=excluded.publicado, "
            "url=excluded.url",
            [
                (
                    fila["fuente"],
                    fila["id_externo"],
                    fila["titulo"],
                    fila["abstract"],
                    fila["autores"],
                    fila["publicado"],
                    fila["url"],
                    ahora,
                )
                for fila in filas
            ],
        )
    except Exception:
        conn.execute("ROLLBACK TO papers_guardar")
        conn.execute("RELEASE papers_guardar")
        raise
    conn.execute("RELEASE papers_guardar")

    nuevas = sum(
        1 for fila in filas if (fila["fuente"], fila["id_externo"]) not in previas
    )
    return {
        "nuevos": nuevas,
        "actualizados": len(filas) - nuevas,
        "total": total(conn),
    }
