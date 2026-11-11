"""Papers: la fuente arXiv (T2), su caché, el resumen (T4) y la nota (T5).

Lo que este archivo decide:

  - **La fuente es arXiv, y sólo arXiv.** Se consulta su API pública por temas
    —una semilla de categorías, no una lista que el usuario edite: seguir temas
    es una tarea posterior— y lo que vuelve se guarda en `papers_paper`. El
    transporte se inyecta para poder probar sin red, igual que el `buscador` del
    Clima.
  - **El resumen pasa por el router, nunca por un proveedor.** El pedido se
    declara `internal` en el origen (ADR 002, regla 1) y el router decide si
    puede salir y a quién; acá no se elige proveedor ni se llama a una API. La
    llamada se registra con `conn` porque una salida de datos que no deja rastro
    no se puede auditar después (ADR 002, regla 5).
  - **Un paper tiene tres lecturas y no una.** `basico` para alguien de fuera,
    `avanzado` para alguien con base y `experto` para cuando el paper importa de
    verdad. Son tres pedidos distintos —cada uno con su pregunta— y no un pedido
    que devuelva tres bloques: eso produce tres paráfrasis del mismo párrafo, que
    es justo lo que el usuario rechazó. La base guarda una fila por
    `(paper_id, nivel)` y regenerar un nivel no toca los otros dos.
  - **La nota vive en una carpeta que el módulo posee (T5).** `CARPETA_VAULT`
    es del módulo y no del usuario (regla dura 3): se escribe sólo ahí y sólo en
    archivos que llevan su marca, y el nombre sale del id del paper para que
    guardar dos veces actualice la misma nota en vez de dejar una segunda.

Sin FastAPI y sin Jinja: este archivo se prueba solo, y por eso se prueba.
"""

from __future__ import annotations

import json
import re
import sqlite3
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path

from core.router import Peticion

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
# actualiza, no se duplica. El resumen sigue la misma idea con dos columnas:
# `UNIQUE (paper_id, nivel)` deja una fila por lectura, así que regenerar el
# básico reemplaza el básico y no toca el avanzado ni el experto, que son
# lecturas distintas y no tres versiones de la misma.
#
# Ese índice único no va en esta lista: en una base creada antes de los niveles
# la columna `nivel` todavía no existe cuando se aplica el DDL, y un índice sobre
# ella fallaría en el arranque. Lo crea `_asegurar_niveles`, que es la migración
# en el sitio y corre antes de cada lectura o escritura del resumen.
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
        nivel    TEXT NOT NULL DEFAULT 'basico', -- básico, avanzado o experto
        texto    TEXT NOT NULL,                  -- la síntesis, no el abstract recortado
        modelo   TEXT NOT NULL,                  -- qué modelo lo escribió
        creado   TEXT NOT NULL                   -- ISO
    );
    """,
]


# Las tres lecturas de un paper, de fuera a dentro. `para` es la línea que la
# tarjeta enseña bajo el nombre: sin ella, «Básico» y «Experto» son dos etiquetas
# que no dicen qué cambia entre una y otra, y el usuario tendría que adivinarlo.
NIVELES = (
    {
        "clave": "basico",
        "nombre": "Básico",
        "para": "Para alguien de fuera: qué problema ataca, qué propone y por qué importa.",
    },
    {
        "clave": "avanzado",
        "nombre": "Avanzado",
        "para": "Para alguien con base: método, datos, resultados y con qué se compara.",
    },
    {
        "clave": "experto",
        "nombre": "Experto",
        "para": "Para cuando el paper te apasiona: límites, supuestos y qué no demuestra.",
    },
)

# El nivel de una fila escrita antes de que hubiera niveles. La síntesis vieja se
# escribió con el pedido del básico —«qué problema ataca, qué propone y por qué
# importa», palabra por palabra—, así que ése es su nivel y no hay que elegir uno
# al azar ni borrar el texto.
NIVEL_POR_DEFECTO = "basico"


def _nivel(clave: str) -> dict | None:
    """La definición de un nivel por su clave, o None si no existe."""
    for nivel in NIVELES:
        if nivel["clave"] == clave:
            return nivel
    return None


def normalizar_nivel(nivel) -> str:
    """La clave de un nivel pedido, en minúsculas y sin espacios.

    No valida: quien pregunta si existe es `_nivel`, y el servicio devuelve el
    motivo en vez de levantar. Vacío es el nivel por defecto, para que un
    formulario viejo —el que sólo mandaba el id del paper— siga funcionando.
    """
    return str(nivel or "").strip().lower() or NIVEL_POR_DEFECTO


def _asegurar_niveles(conn: sqlite3.Connection) -> None:
    """Lleva una base creada con un solo resumen a la de tres niveles.

    `CREATE TABLE IF NOT EXISTS` no toca una tabla que ya existe, así que la base
    del usuario —que puede tener ya un resumen guardado— se quedaría sin la
    columna `nivel` y sin sitio para el segundo y el tercero. Se migra en el
    sitio, sin herramienta y sin perder nada:

      1. Se añade `nivel` con `basico` por defecto. La fila que ya estaba pasa a
         ser la lectura básica, que es la que se escribió: el pedido viejo era
         «qué problema ataca, qué propone y por qué importa», el del básico. No
         se adivina ni se borra.
      2. Se cae el índice `papers_resumen_paper`, que permitía un resumen por
         paper, y se crea `papers_resumen_paper_nivel` sobre `(paper_id, nivel)`.
         Sin el primero no caben tres lecturas; sin el segundo, regenerar un
         nivel podría dejar dos filas del mismo.

    Es idempotente y se puede correr dos veces: `ADD COLUMN` sólo si falta y los
    índices van con `IF EXISTS` / `IF NOT EXISTS`. Se llama al principio de cada
    operación que lee o escribe el resumen —como `_asegurar_columnas_ohlc` en
    markets— porque el DDL de los módulos se aplica en el arranque y no puede
    migrar una tabla que ya existe.
    """
    columnas = {
        fila[1]  # (cid, name, type, notnull, dflt_value, pk)
        for fila in conn.execute("PRAGMA table_info(papers_resumen)")
    }
    if not columnas:
        return  # la tabla todavía no existe: la crea el DDL, ya con `nivel`
    if "nivel" not in columnas:
        conn.execute(
            "ALTER TABLE papers_resumen "
            "ADD COLUMN nivel TEXT NOT NULL DEFAULT 'basico'"
        )
    conn.execute("DROP INDEX IF EXISTS papers_resumen_paper")
    conn.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS papers_resumen_paper_nivel "
        "ON papers_resumen (paper_id, nivel)"
    )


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
    """Los papers guardados, el más nuevo primero, cada uno con sus lecturas.

    Vacío es un valor legítimo: significa que todavía no se consultó la fuente,
    no que algo falló. El motivo de ese vacío lo dice `sin_red()`.

    Las lecturas viajan en `resumenes`, un diccionario por nivel, y no en un
    `LEFT JOIN`: con tres niveles por paper el join devolvería tres filas del
    mismo paper y la tarjeta saldría tres veces. Se leen las dos tablas y se
    cruzan acá, en una sola pasada, porque la plantilla no tiene que saber de ids
    ni de niveles. Un paper sin lecturas lleva el diccionario vacío.
    """
    _asegurar_niveles(conn)
    filas = conn.execute(
        "SELECT id, fuente, id_externo, titulo, abstract, autores, publicado, "
        "url, obtenido_en FROM papers_paper "
        "ORDER BY publicado DESC, id DESC"
    ).fetchall()
    lecturas = _resumenes_por_paper(conn)
    return [
        {**dict(fila), "resumenes": lecturas.get(fila["id"], {})}
        for fila in filas
    ]


def _resumenes_por_paper(conn: sqlite3.Connection) -> dict[int, dict[str, dict]]:
    """Todas las lecturas guardadas, agrupadas por paper y por nivel.

    Una consulta para todo el feed y no una por tarjeta: el feed son decenas de
    filas y una consulta por paper sería el N+1 que la casa no hace. El nivel
    desconocido no se filtra acá; quien ordena y elige es `resumenes_de`.
    """
    por_paper: dict[int, dict[str, dict]] = {}
    for fila in conn.execute(
        "SELECT paper_id, nivel, texto, modelo, creado FROM papers_resumen"
    ):
        por_paper.setdefault(fila["paper_id"], {})[fila["nivel"]] = {
            "texto": fila["texto"],
            "modelo": fila["modelo"],
            "creado": fila["creado"],
        }
    return por_paper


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


# --- El resumen (T4) ----------------------------------------------------------

# La clasificación se declara en el origen y no se infiere (ADR 002, regla 1).
# `internal` es la verdad: el título y el abstract de un paper son texto de
# trabajo, sin datos personales, y salen del equipo para que un modelo los
# sintetice. `private` obligaría a un local —y mentiría sobre lo que pasa—;
# `public` diría que el abstract se puede mandar a cualquiera, y no hace falta.
CLASIFICACION_RESUMEN = "internal"

# La clave lógica del modelo, no un nombre de API: la resuelve el router. No se
# fija proveedor a propósito. `internal` sólo llega a un procesador con
# inferencia en la UE (ADR 002, regla 3), así que hoy contesta Mistral, pero
# quién contesta es decisión del router y no de este archivo.
MODELO_RESUMEN = "grande"

# La entrada se acota: la caché guarda el abstract, no el paper, y no hay nada
# más que mandar. Un abstract de arXiv ronda los 1.500 caracteres, pero algunos
# pasan de 4.000; a partir de ahí el modelo ya tiene de sobra para sintetizar y
# cada carácter de más se paga en la llamada externa.
MAX_ENTRADA = 4000

# La salida también: esto es una síntesis de un párrafo que se lee en una
# tarjeta, no un informe. Con 700 tokens sobra, y el mínimo de 2.500 de M1c §4.1
# es para modelos locales de razonamiento, que `internal` no usa.
MAX_TOKENS_RESUMEN = 700

# Y el plazo: el resumen se pide desde una tarjeta, así que un proveedor colgado
# no puede dejar la pantalla esperando. Un minuto es de sobra para 700 tokens.
TIMEOUT_RESUMEN = 60.0

# Un pedido por nivel y no uno que devuelva los tres. Un solo pedido con tres
# bloques produce tres paráfrasis del mismo párrafo, que es exactamente lo que el
# usuario rechazó: lo que cambia entre niveles es qué se pregunta, no cuánto se
# recorta. Cada pregunta pide una lectura distinta y acota la salida a su tamaño.
# La regla de ignorancia es la de la casa (regla dura 6): un dato que no está se
# dice, no se inventa.
_PREGUNTA_POR_NIVEL = {
    "basico": (
        "Eres el lector de papers del usuario. Al final van el título y el abstract "
        "de un paper.\n\n"
        "Escribe la lectura básica, para alguien de fuera del campo: qué problema "
        "ataca, qué propone y por qué importa. Sin jerga: si un término técnico es "
        "imprescindible, explícalo en la misma frase.\n\n"
        "Usa sólo lo que está ahí. Si un dato no aparece, dilo en vez de suponerlo: "
        "no inventes resultados, cifras ni citas.\n\n"
        "Responde en español, en prosa, en 120 palabras o menos."
    ),
    "avanzado": (
        "Eres el lector de papers del usuario. Al final van el título y el abstract "
        "de un paper.\n\n"
        "Escribe la lectura avanzada, para alguien con base en el campo: el método, "
        "los datos que usa, los resultados que reporta y con qué de lo que había se "
        "compara. Nombra las técnicas y las métricas tal como aparecen.\n\n"
        "Usa sólo lo que está ahí. Si un dato no aparece, dilo en vez de suponerlo: "
        "no inventes resultados, cifras ni citas.\n\n"
        "Responde en español, en prosa, en 150 palabras o menos."
    ),
    "experto": (
        "Eres el lector de papers del usuario. Al final van el título y el abstract "
        "de un paper.\n\n"
        "Escribe la lectura experta, para cuando el paper importa de verdad: sus "
        "límites, los supuestos que da por buenos, qué no demuestra y por dónde "
        "seguir leyendo. Distingue lo que el abstract afirma de lo que sólo "
        "sugiere.\n\n"
        "Usa sólo lo que está ahí. Si un dato no aparece, dilo en vez de suponerlo: "
        "no inventes resultados, cifras ni citas.\n\n"
        "Responde en español, en prosa, en 150 palabras o menos."
    ),
}


def _router_por_defecto(conn: sqlite3.Connection | None = None):
    """El router real, con `conn` para que la llamada quede registrada.

    ADR 002, regla 5: cada llamada externa deja fila en `tool_call_log` —acá
    `router_tool_call_log`— con proveedor, modelo, clasificación, hash del
    payload y resultado. Con el router sin `conn` la fila no se escribe y el
    abstract sale del equipo sin rastro: una salida de datos que no se puede
    auditar después no es auditable, y `internal` existe justamente para que esa
    salida se pueda revisar.

    `core.config` se importa acá y no arriba para que el módulo se pueda importar
    sin cargar `.env`, que es lo que hace `config.cargar()`.
    """
    from core import config
    from core.router import Router

    return Router.desde_config(config.cargar(), conn=conn)


def _contexto_resumen(paper: dict) -> str:
    """El título y el abstract del paper, acotados y con su fuente delante.

    ADR 006 §3: todo fragmento que entra en el contexto va etiquetado con su
    fuente, o el modelo se inventa la referencia. Acá la fuente es el paper, y la
    etiqueta lleva su id y su URL para que lo que diga el resumen se pueda
    comprobar.

    El abstract se recorta a `MAX_ENTRADA` y lo que no entra se marca con «[…]»:
    un corte a mitad de palabra y en silencio dejaría al modelo razonando sobre
    una frase que no existe.
    """
    titulo = " ".join(str(paper.get("titulo") or "").split())
    abstract = " ".join(str(paper.get("abstract") or "").split())
    if len(abstract) > MAX_ENTRADA:
        abstract = abstract[:MAX_ENTRADA].rstrip() + " […]"
    return "\n".join(
        (
            f"[FUENTE: papers:{paper.get('id_externo') or paper.get('id')}]",
            f"TÍTULO: {titulo}",
            f"ABSTRACT: {abstract}",
            f"URL: {paper.get('url') or ''}",
        )
    )


def leer_paper(conn: sqlite3.Connection, paper_id: int) -> dict | None:
    """Un paper de la caché por su id, o None si no está.

    Se lee de la tabla y no de lo que mandó el formulario: el id es lo único que
    viaja, y el título y el abstract que se resumen son los guardados. Confiar
    en el resto del formulario dejaría que la pantalla eligiera qué se manda
    afuera.

    Trae también los autores y la fecha de publicación porque la nota del vault
    (T5) los lleva: son las dos columnas que hacen que la nota sirva dentro de
    Obsidian, y leerlas en la misma consulta evita una segunda pasada.
    """
    fila = conn.execute(
        "SELECT id, fuente, id_externo, titulo, abstract, autores, publicado, url "
        "FROM papers_paper WHERE id = ?",
        (paper_id,),
    ).fetchone()
    return dict(fila) if fila is not None else None


def guardar_resumen(
    conn: sqlite3.Connection,
    paper_id: int,
    *,
    texto: str,
    modelo: str,
    nivel: str = NIVEL_POR_DEFECTO,
) -> None:
    """Guarda la síntesis de un nivel, una sola por `(paper, nivel)`.

    `UNIQUE (paper_id, nivel)` es la decisión de los tres niveles: regenerar el
    básico reemplaza el básico y no toca el avanzado ni el experto, que son
    lecturas distintas y no tres versiones de la misma. `creado` se pisa porque
    es cuándo se escribió **esta** lectura, no la primera.

    `ON CONFLICT` y no `INSERT OR REPLACE`: el segundo borra la fila y le pone un
    id nuevo, y el id de un resumen no tiene por qué cambiar al regenerarlo.
    """
    _asegurar_niveles(conn)
    conn.execute(
        "INSERT INTO papers_resumen (paper_id, nivel, texto, modelo, creado) "
        "VALUES (?, ?, ?, ?, ?) "
        "ON CONFLICT(paper_id, nivel) DO UPDATE SET "
        "texto=excluded.texto, modelo=excluded.modelo, creado=excluded.creado",
        (
            paper_id,
            normalizar_nivel(nivel),
            texto,
            modelo,
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
    )


def resumenes_de(conn: sqlite3.Connection, paper_id: int) -> dict[str, dict]:
    """Las lecturas guardadas de un paper, por nivel y en orden de nivel.

    Sólo los niveles que existen: un nivel sin fila no aparece, y la tarjeta lo
    ofrece. El orden es el de `NIVELES` —de básico a experto— y no el de las
    filas, para que la tarjeta y la nota se lean siempre de fuera a dentro.
    """
    _asegurar_niveles(conn)
    guardadas = {
        fila["nivel"]: {
            "texto": fila["texto"],
            "modelo": fila["modelo"],
            "creado": fila["creado"],
        }
        for fila in conn.execute(
            "SELECT nivel, texto, modelo, creado FROM papers_resumen "
            "WHERE paper_id = ?",
            (paper_id,),
        )
    }
    return {
        nivel["clave"]: guardadas[nivel["clave"]]
        for nivel in NIVELES
        if nivel["clave"] in guardadas
    }


def resumen_de(
    conn: sqlite3.Connection, paper_id: int, nivel: str = NIVEL_POR_DEFECTO
) -> dict:
    """La lectura guardada de un nivel, o la forma vacía si todavía no tiene.

    Siempre la misma forma —`texto`, `modelo`, `creado`— para que quien la lea no
    tenga que preguntar si hay resumen antes de leer el texto: un `texto` vacío
    es «no hay», y es lo que decide si la tarjeta enseña la lectura o el botón de
    pedirla.
    """
    return resumenes_de(conn, paper_id).get(
        normalizar_nivel(nivel), {"texto": "", "modelo": "", "creado": ""}
    )


def resumir(
    conn: sqlite3.Connection,
    paper_id: int,
    *,
    nivel: str = NIVEL_POR_DEFECTO,
    router=None,
) -> dict:
    """La lectura de un nivel de un paper, escrita por el router y persistida.

    **El pedido se declara `internal`** (ADR 002, regla 1): el título y el
    abstract son texto de trabajo y salen del equipo para que un modelo los
    sintetice. El router comprueba que el destino tenga inferencia en la UE
    (regla 3), elige proveedor y modelo, y registra la llamada; acá no se llama a
    ninguna API ni se elige a quién.

    **Cada nivel es su propio pedido.** La pregunta sale de
    `_PREGUNTA_POR_NIVEL`: el básico pide el problema y la propuesta sin jerga, el
    avanzado el método y los resultados, y el experto los límites y lo que el
    paper no demuestra. Pedir los tres de una vez devolvería tres paráfrasis del
    mismo párrafo.

    **Acotado por los tres lados**: la entrada (`MAX_ENTRADA`), la salida
    (`MAX_TOKENS_RESUMEN`) y el plazo (`TIMEOUT_RESUMEN`). Un resumen se pide
    desde una tarjeta: no puede costar una llamada sin techo ni dejar la pantalla
    esperando.

    **Nunca levanta.** Un nivel que no existe, un rechazo del router, un
    proveedor caído, una respuesta vacía o una excepción del transporte vuelven
    como `motivo` en español, y la ruta sigue respondiendo (S5, ADR 003 regla 1).
    Sin texto no se escribe nada: la fila de `papers_resumen` sólo existe si hay
    una lectura que enseñar, y un fallo en un nivel no toca los otros dos.

    Devuelve `{"ok", "paper_id", "nivel", "nivel_nombre", "texto", "modelo",
    "motivo"}`. `modelo` es el que contestó de verdad, y la tarjeta lo dice para
    que una lectura no se lea como si la hubiera escrito el paper.
    """
    clave = normalizar_nivel(nivel)
    definido = _nivel(clave)
    salida = {
        "ok": False,
        "paper_id": paper_id,
        "nivel": clave,
        "nivel_nombre": definido["nombre"] if definido else "",
        "texto": "",
        "modelo": "",
        "motivo": "",
    }
    if definido is None:
        return {
            **salida,
            "motivo": f"No existe el nivel «{clave}»: usá básico, avanzado o experto",
        }

    paper = leer_paper(conn, paper_id)
    if paper is None:
        return {**salida, "motivo": f"No hay ningún paper guardado con el id {paper_id}"}
    if not str(paper.get("abstract") or "").strip():
        return {
            **salida,
            "motivo": "Ese paper no trae abstract en la caché: no hay nada que sintetizar",
        }

    try:
        if router is None:
            # Con `conn`: la llamada tiene que dejar fila en el registro.
            router = _router_por_defecto(conn)
        resultado = router.enviar(
            Peticion(
                pregunta=_PREGUNTA_POR_NIVEL[clave],
                clasificacion=CLASIFICACION_RESUMEN,
                contexto=_contexto_resumen(paper),
                modelo=MODELO_RESUMEN,
                max_tokens=MAX_TOKENS_RESUMEN,
                timeout=TIMEOUT_RESUMEN,
            )
        )
    except Exception as exc:  # noqa: BLE001 - nunca lanza: se devuelve el motivo
        return {
            **salida,
            "motivo": f"No se pudo resumir el nivel {definido['nombre'].lower()}: "
            f"{type(exc).__name__}: {exc}",
        }

    if not getattr(resultado, "ok", False):
        motivo = str(getattr(resultado, "error", "") or "").strip()
        return {
            **salida,
            "motivo": f"No se pudo resumir el nivel {definido['nombre'].lower()}: "
            f"{motivo or 'sin motivo'}",
        }

    texto = str(getattr(resultado, "respuesta", "") or "").strip()
    if not texto:
        # Una respuesta vacía no es un rechazo: el proveedor estaba y contestó.
        # Si gastó tokens de salida, se fueron en razonamiento (M1c §4.1) y el
        # aviso lo dice, porque el arreglo es otro `max_tokens` y no otro modelo.
        gastados = int(
            getattr(getattr(resultado, "uso", None), "completion_tokens", 0) or 0
        )
        aviso = (
            f" y los {gastados} tokens de salida se fueron en razonamiento: "
            "subí max_tokens (M1c §4.1)"
            if gastados
            else ""
        )
        return {
            **salida,
            "motivo": "No se pudo resumir el nivel "
            f"{definido['nombre'].lower()}: el proveedor devolvió una respuesta vacía{aviso}",
        }

    modelo = str(getattr(resultado, "modelo", "") or "").strip() or MODELO_RESUMEN
    guardar_resumen(conn, paper_id, texto=texto, modelo=modelo, nivel=clave)
    return {
        "ok": True,
        "paper_id": paper_id,
        "nivel": clave,
        "nivel_nombre": definido["nombre"],
        "texto": texto,
        "modelo": modelo,
        "motivo": "",
    }


# --- La nota en el vault (T5) -------------------------------------------------
#
# S4: el resumen se integra en el cerebro, que en esta app es el vault de
# Obsidian. `CARPETA_VAULT` está declarada arriba y es del módulo, no del
# usuario: acá se decide el nombre del archivo, qué lleva dentro y qué se niega
# a tocar (regla dura 3).

# La marca de que una nota la escribió este módulo. Antes de pisar un archivo se
# comprueba, y un archivo que no la lleva no se toca: la carpeta es del módulo,
# pero un nombre puede chocar con algo que puso el usuario a mano.
TIPO_NOTA = "paper"
FUENTE_NOTA = "victoria-papers"

# Lo que cabe en un nombre de archivo en Windows y en Linux. El id de arXiv trae
# dos puntos (`arXiv:2401.01234`) y los ids viejos una barra
# (`hep-th/9901001`): los dos rompen el nombre, y ninguno se pierde porque se
# cambian por un guion.
_NOMBRE_PERMITIDO = re.compile(r"[^A-Za-z0-9._-]+")

# Nombres que Windows no deja usar como archivo, con extensión o sin ella. Un id
# de arXiv nunca cae aquí, pero el nombre se deriva de un dato de fuera y no
# cuesta nada cerrarlo.
_RESERVADOS = {
    "con", "prn", "aux", "nul",
    *(f"com{n}" for n in range(1, 10)),
    *(f"lpt{n}" for n in range(1, 10)),
}


def autores_de(paper: dict) -> list[str]:
    """Los autores de la columna JSON, o una lista vacía.

    La tabla guarda los nombres como JSON porque una lista no cabe en una
    columna, y ni la plantilla ni la nota pueden leer JSON sin un filtro que la
    app no tiene. Un JSON roto no puede tumbar el feed ni la nota: se pinta sin
    autores, igual que una fila que no los trae.
    """
    try:
        nombres = json.loads(paper.get("autores") or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(nombres, list):
        return []
    return [str(nombre) for nombre in nombres if str(nombre).strip()]


def nombre_nota(id_externo) -> str:
    """El nombre del archivo de una nota, derivado del id del paper.

    Del id y no del título: el id es único y ya viene normalizado, así que
    guardar dos veces el mismo paper pisa su propia nota en vez de dejar una
    segunda. Del título saldrían dos archivos para el mismo paper en cuanto
    arXiv corrigiera una mayúscula, y el título puede traer barras, dos puntos o
    comillas.

    Lo que no cabe en un nombre de archivo se cambia por un guion, y los puntos y
    guiones de los extremos se caen: un nombre que empieza por punto es un
    archivo oculto, y `..` es la carpeta de arriba.
    """
    limpio = _NOMBRE_PERMITIDO.sub("-", str(id_externo or "")).strip(" .-")
    limpio = limpio[:80].strip(" .-")
    if not limpio:
        return "paper.md"
    if limpio.lower() in _RESERVADOS:
        limpio = f"paper-{limpio}"
    return f"{limpio}.md"


def _dentro_de(carpeta: Path, destino: Path) -> bool:
    """Si `destino` cuelga de `carpeta`. La casa no tenía este ayudante.

    Se compara la ruta ya resuelta y no el texto: un `..` o un enlace simbólico
    que apunte afuera se ven en la resolución y no en la cadena. Es la única
    comprobación que impide que un id raro escriba fuera de la carpeta del módulo
    (regla dura 3), y por eso se hace antes de crear nada.
    """
    try:
        destino.resolve().relative_to(carpeta.resolve())
    except (OSError, ValueError):
        return False
    return True


def _es_del_modulo(ruta: Path) -> bool:
    """Si la nota que ya está en el destino la escribió papers.

    La marca es el `tipo` y la `fuente` del frontmatter. Sin esta comprobación un
    id raro podría pisar una nota del usuario que se llame igual (regla dura 3).
    Un archivo que no se puede leer no se toca: no saber qué es ya es motivo.
    """
    try:
        cabecera = ruta.read_text(encoding="utf-8", errors="replace")[:600]
    except OSError:
        return False
    return f"tipo: {TIPO_NOTA}" in cabecera and f"fuente: {FUENTE_NOTA}" in cabecera


def nota_markdown(paper: dict, resumenes: dict, cuando: date | None = None) -> str:
    """La nota de un paper: su frontmatter y sus lecturas, listas para Obsidian.

    El frontmatter es el de la casa —`tipo`, `clasificacion`, `fuente`, `fecha`,
    como la nota de Captura y el brief del Designer— y no un segundo convenio:
    Obsidian consulta esas claves igual en todas las notas del vault. Los datos
    del paper van ahí también, porque son lo que se filtra desde una consulta, y
    se repiten en el cuerpo porque es lo que se lee.

    **Con tres niveles la nota no elige uno.** Escribe los que existen, cada uno
    con su encabezado, y el frontmatter dice cuáles son (`niveles`) y qué modelos
    los escribieron (`modelo`): elegir uno en silencio sería perder los otros dos
    en el único sitio donde se leen juntos. Los modelos van también en el
    frontmatter para que una lectura no se lea como si la hubiera escrito el
    paper.
    """
    cuando = cuando or date.today()
    autores = autores_de(paper)
    publicado = _fecha(paper.get("publicado"))

    presentes = [
        nivel
        for nivel in NIVELES
        if str((resumenes.get(nivel["clave"]) or {}).get("texto") or "").strip()
    ]
    modelos: list[str] = []
    for nivel in presentes:
        modelo = str((resumenes.get(nivel["clave"]) or {}).get("modelo") or "").strip()
        if modelo and modelo not in modelos:
            modelos.append(modelo)

    cuerpo = "\n\n".join(
        f"## {nivel['nombre']}\n\n"
        f"{str(resumenes[nivel['clave']]['texto']).strip()}"
        for nivel in presentes
    )

    return (
        "---\n"
        f"tipo: {TIPO_NOTA}\n"
        "clasificacion: internal\n"
        f"fuente: {FUENTE_NOTA}\n"
        f"paper: {paper.get('id_externo') or ''}\n"
        f"publicado: {publicado}\n"
        f"url: {paper.get('url') or ''}\n"
        f"niveles: [{', '.join(nivel['clave'] for nivel in presentes)}]\n"
        f"modelo: {', '.join(modelos)}\n"
        f"fecha: {cuando.isoformat()}\n"
        "---\n\n"
        f"# {paper.get('titulo') or ''}\n\n"
        # En lista y no en líneas sueltas: Markdown junta dos líneas seguidas en
        # un párrafo, y los tres datos se leerían como una frase corrida.
        f"- **Autores:** {', '.join(autores) if autores else 'sin datos'}\n"
        f"- **Publicado:** {publicado or 'sin datos'}\n"
        f"- **Fuente:** {paper.get('url') or 'sin datos'}\n\n"
        f"{cuerpo}\n"
    )


def guardar_nota(
    conn: sqlite3.Connection,
    raiz_vault: Path | None,
    paper_id: int,
    *,
    cuando: date | None = None,
) -> dict:
    """Escribe la nota de un paper en la carpeta que el módulo posee (S4).

    **Nunca levanta.** Sin vault configurado, con la raíz que no existe, con un
    paper que no está en la caché, sin resumen que guardar o con un disco que no
    deja escribir, devuelve el motivo en español y la ruta que lo llama sigue
    respondiendo (S5, ADR 003 regla 1).

    **Sólo dentro de `CARPETA_VAULT`** y **sólo archivos que llevan la marca del
    módulo**: si en el destino hay una nota que no escribió papers, no se toca
    (regla dura 3). El nombre sale del id del paper, así que guardar dos veces la
    misma nota la actualiza en vez de dejar una segunda.

    Devuelve `{"ok", "ruta", "relativa", "motivo"}`. `ruta` es el archivo de
    verdad y `relativa` la misma ruta dentro del vault —`Papers/<id>.md`—, que es
    lo que la pantalla puede enseñar sin publicar la ruta del equipo.
    """
    salida = {"ok": False, "ruta": None, "relativa": "", "motivo": ""}

    if raiz_vault is None:
        return {**salida, "motivo": "no hay vaults configurados"}

    raiz_vault = Path(raiz_vault)
    if not raiz_vault.is_dir():
        return {**salida, "motivo": f"el vault no está en este equipo: {raiz_vault}"}

    paper = leer_paper(conn, paper_id)
    if paper is None:
        return {**salida, "motivo": f"No hay ningún paper guardado con el id {paper_id}"}

    resumenes = resumenes_de(conn, paper_id)
    if not resumenes:
        return {
            **salida,
            "motivo": "Ese paper todavía no tiene resumen: no hay nada que guardar",
        }

    carpeta = raiz_vault / CARPETA_VAULT
    destino = carpeta / nombre_nota(paper.get("id_externo") or paper_id)
    if not _dentro_de(carpeta, destino):
        return {
            **salida,
            "motivo": "El id de ese paper no cabe en un nombre de archivo seguro",
        }
    if destino.is_file() and not _es_del_modulo(destino):
        return {
            **salida,
            "motivo": f"Ya hay una nota en {destino} que no escribió papers: no se toca",
        }

    try:
        carpeta.mkdir(parents=True, exist_ok=True)
        destino.write_text(
            nota_markdown(paper, resumenes, cuando), encoding="utf-8", newline="\n"
        )
    except OSError as exc:  # noqa: BLE001 - un disco lleno es un motivo, no un 500
        return {**salida, "motivo": f"No se pudo escribir la nota: {exc}"}

    return {
        "ok": True,
        "ruta": destino,
        "relativa": destino.relative_to(raiz_vault).as_posix(),
        "motivo": "",
    }


def notas_guardadas(conn: sqlite3.Connection, raiz_vault: Path | None) -> dict:
    """Qué papers ya tienen su nota, por id, con la ruta que se puede enseñar.

    Se resuelve por nombre y no leyendo cada archivo: el nombre sale del id, así
    que basta con saber si existe. Un vault sin la carpeta es un diccionario
    vacío y no un error (S5): la pantalla no puede distinguir «no hay vault» de
    «no hay notas guardadas», y en los dos casos el botón sigue ahí.

    Devuelve `{paper_id: "Papers/<id>.md"}`. Es un diccionario y no un conjunto
    porque la tarjeta no sólo necesita saber si está: enseña dónde quedó.
    """
    if raiz_vault is None:
        return {}
    raiz_vault = Path(raiz_vault)
    carpeta = raiz_vault / CARPETA_VAULT
    if not carpeta.is_dir():
        return {}

    guardadas: dict[int, str] = {}
    for fila in conn.execute("SELECT id, id_externo FROM papers_paper"):
        nombre = nombre_nota(fila["id_externo"])
        if (carpeta / nombre).is_file():
            guardadas[int(fila["id"])] = f"{CARPETA_VAULT}/{nombre}"
    return guardadas

