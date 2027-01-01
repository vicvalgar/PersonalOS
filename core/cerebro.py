"""Motor de Segundo Cerebro sobre vaults Markdown (ADR 001 / ADR 005).

Separa las operaciones en tres niveles:
1. **Sin LLM (determinista)**: indexado incremental en SQLite `FTS5`, búsqueda
   con citas literales (`[vault:ruta#encabezado]`), grafo de `[[wikilinks]]` y
   diagnóstico de higiene (`lint_vault`).
2. **Modelo chico local** (`LFM2.5-1.2B` en `127.0.0.1:8081` u otra URL):
   clasifica capturas cortas, normaliza tags y sugiere enlaces sólo entre notas
   que ya existen en el índice.
3. **Cuarentena para modelo grande (fin de semana / bajo demanda)**: cuando una
   nota es larga, pide síntesis multi-nota o el modelo chico no alcanza, queda
   guardada en `cerebro_cuarentena` para producir propuestas sin sobrescribir
   ningún Markdown existente (regla dura 3).
"""

from __future__ import annotations

import difflib
import hashlib
import json
import math
import os
import re
import sqlite3
import struct
import unicodedata
import urllib.error
import urllib.request
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence
from urllib.parse import unquote

EXCLUIR_DEFECTO = frozenset({
    ".obsidian",
    ".stfolder",
    ".victoria",
    ".git",
    ".trash",
    "_server-backups",
})

EXTENSIONES_ADJUNTOS = frozenset({
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp",
    ".pdf", ".mp3", ".mp4", ".wav", ".ogg", ".m4a",
})

UMBRAL_PALABRAS_GRANDE = 450
UMBRAL_CONFIANZA_LOCAL = 0.6
PALABRAS_COMPLEJAS = (
    "sintetiz",
    "comparar",
    "contradicci",
    "mapa de contenido",
    " moc",
    "destilar",
    "consolidar",
    "todas mis notas",
    "todo el vault",
)

ESTADOS_CUARENTENA = ("pendiente", "propuesta_lista", "aprobada", "descartada")

_RE_FENCE = re.compile(r"```.*?```", re.DOTALL)
_RE_ENCABEZADO = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_RE_WIKILINK = re.compile(r"(!?)\[\[([^\[\]\n]+)\]\]")
_RE_TAG_INLINE = re.compile(r"(?<![\w/:&])#([A-Za-zÀ-ÿ0-9_-]{2,40})")
_RE_URL = re.compile(r"https?://\S+")
_RE_MD_LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(([^()\n]+)\)")
_RE_TODO_LINEA = re.compile(r"^\s*-\s+\[([ xX])\]\s*(?:\[(\d{4}-\d{2}-\d{2})\])?\s*(.+?)\s*$")
_RE_SCHEME_EXTERNO = re.compile(r"^(?:https?|mailto|obsidian|data|ftp|tel):", re.IGNORECASE)

DIAS_TODO_CADUCIDAD = 120
_ESQUEMA_CLAVES_CARPETA: dict[str, tuple[str, ...]] = {
    "conceptos": ("title", "type"),
    "bandeja": ("title", "type", "status"),
    "proyectos": ("title",),
}
_NOMBRES_INDICE_SIN_ESQUEMA = frozenset({"para-leer", "libros"})

_EMBEDDING_MODELO = "hash-ngram-v1"
_EMBEDDING_DIM = 256
_STOPWORDS_ES_EN = frozenset({
    "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al",
    "en", "con", "por", "para", "sin", "sobre", "entre", "hacia", "desde",
    "que", "como", "cuando", "donde", "cual", "quien", "este", "esta", "estos",
    "estas", "eso", "esa", "esos", "esas", "ese", "esto", "aquel", "aquella",
    "y", "o", "u", "pero", "sino", "si", "no", "ni", "se", "su", "sus", "mi",
    "mis", "tu", "tus", "es", "son", "ser", "fue", "era", "ha", "han", "hay",
    "the", "and", "or", "for", "with", "from", "that", "this", "these", "those",
    "are", "is", "was", "were", "be", "been", "has", "have", "had", "how",
    "what", "why", "when", "where", "who", "which", "into", "onto", "about",
    "in", "on", "at", "to", "of", "by", "as", "an", "it", "its", "not",
})


def normalizar(texto: str) -> str:
    """Minúsculas sin tildes ni espacios sobrantes."""
    norm = unicodedata.normalize("NFKD", str(texto or "").strip())
    sin_tildes = "".join(c for c in norm if not unicodedata.combining(c))
    return " ".join(sin_tildes.split()).lower()


def _ahora_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parsear_frontmatter(texto: str) -> tuple[dict[str, Any], str, bool]:
    if not texto.startswith("---\n") and not texto.startswith("---\r\n"):
        return {}, texto, False
    norm = texto.replace("\r\n", "\n")
    partes = norm.split("---\n", 2)
    if len(partes) < 3:
        return {}, texto, False

    bloque = partes[1]
    cuerpo = partes[2]
    meta: dict[str, Any] = {}
    clave_lista: str | None = None
    for linea in bloque.splitlines():
        if clave_lista and re.match(r"^\s*-\s+", linea):
            val = re.sub(r"^\s*-\s+", "", linea).strip().strip('"').strip("'")
            if val:
                meta.setdefault(clave_lista, []).append(val)
            continue
        clave_lista = None
        if ":" not in linea:
            continue
        k, v = linea.split(":", 1)
        k_low = k.strip().lower()
        v_raw = v.strip()
        if not v_raw:
            meta[k_low] = []
            clave_lista = k_low
            continue
        if v_raw.startswith("[") and v_raw.endswith("]"):
            items = [
                x.strip().strip('"').strip("'")
                for x in v_raw[1:-1].split(",")
                if x.strip()
            ]
            meta[k_low] = items
        else:
            meta[k_low] = v_raw.strip('"').strip("'")
    return meta, cuerpo, True


def _extraer_tags(meta: dict[str, Any], cuerpo_sin_code: str) -> list[str]:
    vistos: set[str] = set()
    salida: list[str] = []

    def _add(t: str) -> None:
        limpio = t.strip().lstrip("#").strip()
        clave = normalizar(limpio)
        if limpio and clave not in vistos:
            vistos.add(clave)
            salida.append(limpio)

    meta_tags = meta.get("tags")
    if isinstance(meta_tags, list):
        for t in meta_tags:
            _add(str(t))
    elif isinstance(meta_tags, str):
        for t in meta_tags.split(","):
            _add(t)

    sin_urls = _RE_URL.sub(" ", cuerpo_sin_code)
    for m in _RE_TAG_INLINE.finditer(sin_urls):
        _add(m.group(1))
    return salida


def _extraer_enlaces(cuerpo_sin_code: str) -> list[str]:
    vistos: set[str] = set()
    salida: list[str] = []
    for m in _RE_WIKILINK.finditer(cuerpo_sin_code):
        if m.group(1) == "!":
            continue
        destino = m.group(2).split("|", 1)[0].split("#", 1)[0].strip()
        if not destino:
            continue
        ext = Path(destino).suffix.lower()
        if ext in EXTENSIONES_ADJUNTOS:
            continue
        clave = normalizar(destino)
        if clave not in vistos:
            vistos.add(clave)
            salida.append(destino)
    return salida


def _extraer_encabezados(cuerpo: str) -> list[dict[str, Any]]:
    encabezados: list[dict[str, Any]] = []
    en_codigo = False
    for idx, linea in enumerate(cuerpo.splitlines(), start=1):
        if linea.strip().startswith("```"):
            en_codigo = not en_codigo
            continue
        if en_codigo:
            continue
        m = _RE_ENCABEZADO.match(linea)
        if m:
            encabezados.append({
                "nivel": len(m.group(1)),
                "texto": m.group(2).strip(),
                "linea": idx,
            })
    return encabezados


def _extraer_resumen(cuerpo: str) -> str:
    norm = cuerpo.replace("\r\n", "\n")
    m = re.search(r"(?:^|\n)##\s+Resumen\s*\n+(.*?)(?:\n##\s+|\Z)", norm, re.DOTALL | re.IGNORECASE)
    if m:
        txt = " ".join(m.group(1).split())
        if txt:
            return txt[:280]
    sin_code = _RE_FENCE.sub(" ", norm)
    for parrafo in re.split(r"\n\s*\n", sin_code):
        limpio = parrafo.strip()
        if not limpio or limpio.startswith("#") or limpio.startswith("---"):
            continue
        txt = " ".join(limpio.split())
        if txt:
            return txt[:280]
    return ""


def parsear_markdown(texto: str, ruta_rel: str = "") -> dict[str, Any]:
    """Extrae metadatos, encabezados, tags, wikilinks, resumen y cuerpo."""
    norm = (texto or "").replace("\r\n", "\n")
    meta, cuerpo, tiene_fm = _parsear_frontmatter(norm)
    cuerpo_sin_code = _RE_FENCE.sub(" ", cuerpo)
    encabezados = _extraer_encabezados(cuerpo)

    titulo = str(meta.get("title") or "").strip()
    if not titulo:
        h1 = next((e["texto"] for e in encabezados if e["nivel"] == 1), "")
        titulo = h1 or (Path(ruta_rel).stem if ruta_rel else "Sin título")

    tags = _extraer_tags(meta, cuerpo_sin_code)
    enlaces = _extraer_enlaces(cuerpo_sin_code)
    resumen = _extraer_resumen(cuerpo)
    palabras = len(re.findall(r"\b\w+\b", cuerpo, re.UNICODE))

    return {
        "frontmatter": meta,
        "tiene_frontmatter": tiene_fm,
        "titulo": titulo,
        "tags": tags,
        "encabezados": encabezados,
        "enlaces": enlaces,
        "resumen": resumen,
        "palabras": palabras,
        "cuerpo": cuerpo,
    }


def _carpeta_de(ruta_rel: str) -> str:
    partes = Path(ruta_rel).parts
    return partes[0] if len(partes) > 1 else ""


def _resolver_destino(
    destino_raw: str,
    origen_ruta: str,
    mapa_notas: dict[str, str],
    rutas_norm: list[tuple[str, str]],
) -> str:
    clave = normalizar(destino_raw)
    if clave.endswith(".md"):
        clave = clave[:-3]
    if not clave:
        return ""

    # 1) Relativo a la carpeta de la nota origen (p. ej. `Destilados/nota` desde `ChatGPT Inbox/Piloto/Indice.md`)
    padre = Path(origen_ruta).parent.as_posix()
    if padre and padre != ".":
        rel_origen = normalizar(f"{padre}/{clave}")
        if rel_origen in mapa_notas:
            return mapa_notas[rel_origen]

    # 2) Ruta exacta desde la raíz del vault, stem o título
    if clave in mapa_notas:
        return mapa_notas[clave]

    # 3) Sufijo de ruta (`/Destilados/nota`)
    sufijo = f"/{clave}"
    for ruta_norm, ruta_real in rutas_norm:
        if ruta_norm.endswith(sufijo):
            return ruta_real

    # 4) Último segmento del enlace (`nota` si vino como `Carpeta/nota`)
    nombre_base = normalizar(Path(clave).name)
    return mapa_notas.get(nombre_base, "")


def _reconstruir_mapa_y_enlaces(
    conn: sqlite3.Connection,
    vault_nombre: str,
    enlaces_por_ruta: dict[str, list[str]],
) -> tuple[int, int]:
    """Resuelve los `[[wikilinks]]` de `vault_nombre` contra todas sus notas."""
    mapa: dict[str, str] = {}
    rutas_norm: list[tuple[str, str]] = []
    for row in conn.execute(
        "SELECT ruta, titulo FROM cerebro_nota WHERE vault = ?",
        (vault_nombre,),
    ).fetchall():
        ruta = row["ruta"]
        sin_ext = ruta[:-3] if ruta.lower().endswith(".md") else ruta
        sin_ext_norm = normalizar(sin_ext)
        rutas_norm.append((sin_ext_norm, ruta))
        mapa.setdefault(sin_ext_norm, ruta)
        mapa.setdefault(normalizar(Path(ruta).stem), ruta)
        if row["titulo"]:
            mapa.setdefault(normalizar(row["titulo"]), ruta)

    conn.execute("DELETE FROM cerebro_enlace WHERE vault = ?", (vault_nombre,))
    total_enlaces = 0
    rotos = 0
    filas: list[tuple[str, str, str, str]] = []
    for origen, destinos in enlaces_por_ruta.items():
        for raw in destinos:
            resuelto = _resolver_destino(raw, origen, mapa, rutas_norm)
            filas.append((vault_nombre, origen, raw, resuelto))
            total_enlaces += 1
            if not resuelto:
                rotos += 1

    if filas:
        conn.executemany(
            "INSERT OR IGNORE INTO cerebro_enlace (vault, origen_ruta, destino_raw, destino_ruta) "
            "VALUES (?, ?, ?, ?)",
            filas,
        )
    return total_enlaces, rotos


def indexar_directorio(
    conn: sqlite3.Connection,
    vault_nombre: str,
    raiz: Path,
    *,
    excluir: Sequence[str] = (),
    incluir: Sequence[str] = (),
) -> dict[str, Any]:
    """Indexa incrementalmente todos los `.md` de `raiz` en SQLite `FTS5`."""
    raiz = Path(raiz)
    if not raiz.is_dir():
        return {"ok": False, "vault": vault_nombre, "aviso": f"vault ausente: {raiz}"}

    excluidos = {normalizar(x) for x in EXCLUIR_DEFECTO} | {normalizar(x) for x in excluir if x}
    incluidos = {normalizar(x) for x in incluir if x}

    existentes = {
        row["ruta"]: {"mtime": row["mtime"], "sha256": row["sha256"]}
        for row in conn.execute(
            "SELECT ruta, mtime, sha256 FROM cerebro_nota WHERE vault = ?",
            (vault_nombre,),
        ).fetchall()
    }

    archivos_en_disco: set[str] = set()
    enlaces_por_ruta: dict[str, list[str]] = {}
    nuevas = 0
    actualizadas = 0
    sin_cambios = 0
    ahora = _ahora_iso()

    for dirpath, dirnames, filenames in os.walk(raiz):
        rel_dir = Path(dirpath).relative_to(raiz)
        # Filtrar directorios ocultos y excluidos in-place para no descender.
        filtrados = []
        for d in sorted(dirnames):
            if d.startswith(".") or normalizar(d) in excluidos:
                continue
            if rel_dir == Path(".") and incluidos and normalizar(d) not in incluidos:
                continue
            filtrados.append(d)
        dirnames[:] = filtrados

        if rel_dir == Path(".") and incluidos:
            # Si `incluir` restringe carpetas raíz, los .md sueltos de raíz sólo
            # se omiten si hay lista explícita; por compatibilidad con `general`
            # (`incluir = []`), se indexan todos.
            pass

        for fn in sorted(filenames):
            if not fn.lower().endswith(".md"):
                continue
            ruta_abs = Path(dirpath) / fn
            ruta_rel = ruta_abs.relative_to(raiz).as_posix()
            archivos_en_disco.add(ruta_rel)

            try:
                stat = ruta_abs.stat()
                crudo = ruta_abs.read_bytes()
            except OSError:
                continue

            sha = hashlib.sha256(crudo).hexdigest()
            previo = existentes.get(ruta_rel)
            texto = crudo.decode("utf-8", errors="replace")
            parsed = parsear_markdown(texto, ruta_rel)
            enlaces_por_ruta[ruta_rel] = parsed["enlaces"]

            if previo and previo["sha256"] == sha:
                if previo["mtime"] != stat.st_mtime:
                    conn.execute(
                        "UPDATE cerebro_nota SET mtime = ? WHERE vault = ? AND ruta = ?",
                        (stat.st_mtime, vault_nombre, ruta_rel),
                    )
                sin_cambios += 1
                continue

            enc_txt = "\n".join(e["texto"] for e in parsed["encabezados"])
            tags_txt = " ".join(parsed["tags"])
            carpeta = _carpeta_de(ruta_rel)

            conn.execute(
                """
                INSERT INTO cerebro_nota (
                    vault, ruta, titulo, carpeta, tags, encabezados,
                    resumen, palabras, tiene_frontmatter, mtime, sha256, indexado_en
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(vault, ruta) DO UPDATE SET
                    titulo=excluded.titulo,
                    carpeta=excluded.carpeta,
                    tags=excluded.tags,
                    encabezados=excluded.encabezados,
                    resumen=excluded.resumen,
                    palabras=excluded.palabras,
                    tiene_frontmatter=excluded.tiene_frontmatter,
                    mtime=excluded.mtime,
                    sha256=excluded.sha256,
                    indexado_en=excluded.indexado_en
                """,
                (
                    vault_nombre,
                    ruta_rel,
                    parsed["titulo"],
                    carpeta,
                    json.dumps(parsed["tags"], ensure_ascii=False),
                    json.dumps(parsed["encabezados"], ensure_ascii=False),
                    parsed["resumen"],
                    parsed["palabras"],
                    1 if parsed["tiene_frontmatter"] else 0,
                    stat.st_mtime,
                    sha,
                    ahora,
                ),
            )
            conn.execute(
                "DELETE FROM cerebro_fts WHERE vault = ? AND ruta = ?",
                (vault_nombre, ruta_rel),
            )
            conn.execute(
                "INSERT INTO cerebro_fts (vault, ruta, titulo, encabezados, tags, cuerpo) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    vault_nombre,
                    ruta_rel,
                    parsed["titulo"],
                    enc_txt,
                    tags_txt,
                    parsed["cuerpo"],
                ),
            )
            texto_emb = (
                f"{parsed['titulo']}\n{parsed['titulo']}\n{tags_txt}\n"
                f"{enc_txt}\n{parsed['resumen']}\n{parsed['cuerpo']}"
            )
            guardar_embedding(conn, vault_nombre, ruta_rel, texto_emb, ahora=ahora)
            if previo:
                actualizadas += 1
            else:
                nuevas += 1

    eliminadas = 0
    _asegurar_tabla_embedding(conn)
    for ruta_vieja in set(existentes) - archivos_en_disco:
        conn.execute(
            "DELETE FROM cerebro_nota WHERE vault = ? AND ruta = ?",
            (vault_nombre, ruta_vieja),
        )
        conn.execute(
            "DELETE FROM cerebro_fts WHERE vault = ? AND ruta = ?",
            (vault_nombre, ruta_vieja),
        )
        conn.execute(
            "DELETE FROM cerebro_embedding WHERE vault = ? AND ruta = ?",
            (vault_nombre, ruta_vieja),
        )
        eliminadas += 1

    total_enlaces, rotos = _reconstruir_mapa_y_enlaces(conn, vault_nombre, enlaces_por_ruta)
    conn.commit()
    return {
        "ok": True,
        "vault": vault_nombre,
        "total": len(archivos_en_disco),
        "indexadas": nuevas,
        "actualizadas": actualizadas,
        "sin_cambios": sin_cambios,
        "eliminadas": eliminadas,
        "enlaces": total_enlaces,
        "enlaces_rotos": rotos,
    }


def indexar_vaults(conn: sqlite3.Connection, vaults: Sequence[Any]) -> dict[str, Any]:
    """Indexa una secuencia de vaults (`Vault` o dicts), saltando los ausentes."""
    resultados = []
    avisos = []
    tot_indexadas = 0
    tot_actualizadas = 0
    tot_eliminadas = 0
    tot_notas = 0
    tot_enlaces = 0
    tot_rotos = 0

    for v in vaults:
        nombre = v.get("nombre") if isinstance(v, dict) else getattr(v, "nombre", "")
        ruta = v.get("ruta") if isinstance(v, dict) else getattr(v, "ruta", None)
        excluir = v.get("excluir", ()) if isinstance(v, dict) else getattr(v, "excluir", ())
        incluir = v.get("incluir", ()) if isinstance(v, dict) else getattr(v, "incluir", ())
        if not nombre or ruta is None:
            continue
        res = indexar_directorio(conn, str(nombre), Path(ruta), excluir=excluir, incluir=incluir)
        if not res.get("ok"):
            avisos.append(res.get("aviso", f"vault ausente: {nombre}"))
            continue
        resultados.append(res)
        tot_indexadas += res["indexadas"]
        tot_actualizadas += res["actualizadas"]
        tot_eliminadas += res["eliminadas"]
        tot_notas += res["total"]
        tot_enlaces += res["enlaces"]
        tot_rotos += res["enlaces_rotos"]

    return {
        "ok": True,
        "vaults": resultados,
        "avisos": avisos,
        "total_notas": tot_notas,
        "indexadas": tot_indexadas,
        "actualizadas": tot_actualizadas,
        "eliminadas": tot_eliminadas,
        "enlaces": tot_enlaces,
        "enlaces_rotos": tot_rotos,
    }


def _tokens_fts(consulta: str) -> list[str]:
    return [t for t in re.findall(r"[\w]+", consulta or "", re.UNICODE) if len(t) >= 2]


def _encabezado_cercano(encabezados: list[dict[str, Any]], cuerpo: str, tokens: list[str]) -> str:
    if not encabezados:
        return ""
    lineas = cuerpo.splitlines()
    tokens_norm = [normalizar(t) for t in tokens]
    mejor_enc = encabezados[0]["texto"]
    mejor_score = (-1, -1, -1)

    for idx, enc in enumerate(encabezados):
        inicio = max(0, int(enc["linea"]) - 1)
        fin = (
            int(encabezados[idx + 1]["linea"]) - 1
            if idx + 1 < len(encabezados)
            else len(lineas)
        )
        bloque_norm = normalizar("\n".join(lineas[inicio:fin]))
        hits_bloque = sum(1 for t in tokens_norm if t in bloque_norm)
        hits_titulo = sum(1 for t in tokens_norm if t in normalizar(enc["texto"]))
        score = (hits_bloque, hits_titulo, int(enc["nivel"]))
        if score > mejor_score:
            mejor_score = score
            mejor_enc = enc["texto"]
    return mejor_enc


def buscar(
    conn: sqlite3.Connection,
    consulta: str,
    *,
    limite: int = 8,
    vault: str | None = None,
    carpeta: str | None = None,
) -> list[dict[str, Any]]:
    """Busca notas en `cerebro_fts` devolviendo citas `[vault:ruta#encabezado]`."""
    tokens = _tokens_fts(consulta)
    if not tokens:
        return []

    filtros = ["cerebro_fts MATCH ?"]
    params_base: list[Any] = []
    if vault:
        filtros.append("f.vault = ?")
        params_base.append(vault)
    if carpeta:
        filtros.append("n.carpeta = ?")
        params_base.append(carpeta)
    where_extra = " AND ".join(filtros[1:])
    where_sql = f"f.vault = n.vault AND f.ruta = n.ruta AND {filtros[0]}" + (
        f" AND {where_extra}" if where_extra else ""
    )

    sql = f"""
        SELECT f.vault, f.ruta, n.titulo, n.carpeta, n.tags, n.encabezados,
               n.resumen, f.cuerpo,
               snippet(cerebro_fts, 5, '[', ']', ' … ', 24) AS fragmento,
               bm25(cerebro_fts, 10.0, 5.0, 4.0, 1.0) AS score
        FROM cerebro_fts f
        JOIN cerebro_nota n ON f.vault = n.vault AND f.ruta = n.ruta
        WHERE {where_sql}
        ORDER BY score ASC
        LIMIT ?
    """

    expr_and = " AND ".join(f'"{t}"' for t in tokens)
    filas = conn.execute(sql, [expr_and, *params_base, limite]).fetchall()
    if not filas and len(tokens) > 1:
        expr_or = " OR ".join(f'"{t}"' for t in tokens)
        filas = conn.execute(sql, [expr_or, *params_base, limite]).fetchall()

    resultados: list[dict[str, Any]] = []
    for f in filas:
        enc_list = json.loads(f["encabezados"] or "[]")
        enc_cercano = _encabezado_cercano(enc_list, f["cuerpo"] or "", tokens)
        cita = f"{f['vault']}:{f['ruta']}#{enc_cercano}" if enc_cercano else f"{f['vault']}:{f['ruta']}"
        backlinks = conn.execute(
            "SELECT COUNT(*) FROM cerebro_enlace WHERE vault = ? AND destino_ruta = ?",
            (f["vault"], f["ruta"]),
        ).fetchone()[0]
        resultados.append({
            "vault": f["vault"],
            "ruta": f["ruta"],
            "titulo": f["titulo"],
            "carpeta": f["carpeta"],
            "tags": json.loads(f["tags"] or "[]"),
            "cita": cita,
            "encabezado": enc_cercano,
            "fragmento": (f["fragmento"] or f["resumen"] or "").strip(),
            "backlinks": int(backlinks),
        })
    return resultados


def _crear_tabla_embedding(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS cerebro_embedding (
            vault          TEXT NOT NULL,
            ruta           TEXT NOT NULL,
            modelo         TEXT NOT NULL,
            dim            INTEGER NOT NULL,
            vector         BLOB NOT NULL,
            actualizado_at TEXT NOT NULL,
            PRIMARY KEY (vault, ruta)
        )
        """
    )


def _asegurar_tabla_embedding(conn: sqlite3.Connection) -> None:
    from core import db

    db.asegurar_una_vez(conn, "cerebro_embedding", _crear_tabla_embedding)


def _tokens_semanticos(texto: str) -> list[str]:
    norm = normalizar(texto)
    return [
        t for t in re.findall(r"[a-z0-9_]+", norm)
        if len(t) >= 2 and t not in _STOPWORDS_ES_EN
    ]


def vectorizar_texto(texto: str, dim: int = _EMBEDDING_DIM) -> list[float]:
    """Genera un embedding denso determinista (tokens + 4-grams) normalizado a L2=1."""
    if dim <= 0:
        raise ValueError("dim debe ser positivo")
    tokens = _tokens_semanticos(texto)
    if not tokens:
        return [0.0] * dim

    buckets = [0.0] * dim

    def _acumular(clave: str, peso: float) -> None:
        h = hashlib.blake2b(clave.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        buckets[idx] += sign * peso

    for tok in tokens:
        _acumular(f"tok:{tok}", 1.5)
        if len(tok) >= 5:
            for i in range(len(tok) - 3):
                _acumular(f"ng:{tok[i:i + 4]}", 0.7)

    vec = [
        math.copysign(1.0 + math.log(abs(v)), v) if v != 0.0 else 0.0
        for v in buckets
    ]
    norma = math.sqrt(sum(x * x for x in vec))
    if norma <= 0.0:
        return [0.0] * dim
    return [x / norma for x in vec]


def _empaquetar_vector(vec: Sequence[float]) -> bytes:
    return struct.pack(f"<{len(vec)}f", *vec)


def _desempaquetar_vector(blob: bytes, dim: int) -> tuple[float, ...]:
    if not blob or len(blob) != dim * 4:
        return ()
    return struct.unpack(f"<{dim}f", blob)


def _similitud_coseno(a: Sequence[float], b: Sequence[float]) -> float:
    if not a or len(a) != len(b):
        return 0.0
    return float(sum(x * y for x, y in zip(a, b)))


def guardar_embedding(
    conn: sqlite3.Connection,
    vault: str,
    ruta: str,
    texto_indexable: str,
    *,
    ahora: str | None = None,
) -> None:
    """Calcula y persiste el vector de una nota en `cerebro_embedding`."""
    _asegurar_tabla_embedding(conn)
    vec = vectorizar_texto(texto_indexable, dim=_EMBEDDING_DIM)
    blob = _empaquetar_vector(vec)
    marca = ahora or _ahora_iso()
    conn.execute(
        """
        INSERT INTO cerebro_embedding (vault, ruta, modelo, dim, vector, actualizado_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(vault, ruta) DO UPDATE SET
            modelo=excluded.modelo,
            dim=excluded.dim,
            vector=excluded.vector,
            actualizado_at=excluded.actualizado_at
        """,
        (vault, ruta, _EMBEDDING_MODELO, _EMBEDDING_DIM, blob, marca),
    )


def reconstruir_embeddings(conn: sqlite3.Connection) -> int:
    """Genera embeddings faltantes o desactualizados para notas ya indexadas."""
    _asegurar_tabla_embedding(conn)
    existentes = {
        (r["vault"], r["ruta"]): (r["modelo"], int(r["dim"]))
        for r in conn.execute("SELECT vault, ruta, modelo, dim FROM cerebro_embedding").fetchall()
    }
    filas = conn.execute(
        """
        SELECT n.vault, n.ruta, n.titulo, n.tags, n.resumen,
               COALESCE(f.encabezados, '') AS encabezados,
               COALESCE(f.cuerpo, '') AS cuerpo
        FROM cerebro_nota n
        LEFT JOIN cerebro_fts f ON f.vault = n.vault AND f.ruta = n.ruta
        """
    ).fetchall()
    ahora = _ahora_iso()
    actualizados = 0
    for f in filas:
        clave = (f["vault"], f["ruta"])
        if existentes.get(clave) == (_EMBEDDING_MODELO, _EMBEDDING_DIM):
            continue
        try:
            tags_txt = " ".join(json.loads(f["tags"] or "[]"))
        except Exception:
            tags_txt = str(f["tags"] or "")
        texto = (
            f"{f['titulo']}\n{f['titulo']}\n{tags_txt}\n"
            f"{f['encabezados']}\n{f['resumen']}\n{f['cuerpo']}"
        )
        guardar_embedding(conn, f["vault"], f["ruta"], texto, ahora=ahora)
        actualizados += 1
    if actualizados:
        conn.commit()
    return actualizados


def _asegurar_embeddings_al_dia(conn: sqlite3.Connection) -> None:
    _asegurar_tabla_embedding(conn)
    total_notas = conn.execute("SELECT COUNT(*) FROM cerebro_nota").fetchone()[0]
    if total_notas == 0:
        return
    total_emb = conn.execute(
        "SELECT COUNT(*) FROM cerebro_embedding WHERE modelo = ? AND dim = ?",
        (_EMBEDDING_MODELO, _EMBEDDING_DIM),
    ).fetchone()[0]
    if total_emb < total_notas:
        reconstruir_embeddings(conn)


def buscar_hibrido(
    conn: sqlite3.Connection,
    consulta: str,
    *,
    limite: int = 8,
    vault: str | None = None,
    carpeta: str | None = None,
    k_rrf: int = 60,
) -> list[dict[str, Any]]:
    """Combina FTS5 + similitud vectorial mediante Reciprocal Rank Fusion (RRF)."""
    consulta_limpia = (consulta or "").strip()
    if not consulta_limpia:
        return []

    _asegurar_embeddings_al_dia(conn)
    pool = max(limite * 2, 16)
    fts_res = buscar(conn, consulta_limpia, limite=pool, vault=vault, carpeta=carpeta)
    fts_map = {(r["vault"], r["ruta"]): r for r in fts_res}
    fts_rank = {(r["vault"], r["ruta"]): idx + 1 for idx, r in enumerate(fts_res)}

    q_vec = vectorizar_texto(consulta_limpia, dim=_EMBEDDING_DIM)
    vec_hits: list[tuple[float, str, str]] = []
    cos_map: dict[tuple[str, str], float] = {}

    if any(q_vec):
        filtros = ["e.modelo = ?", "e.dim = ?"]
        params: list[Any] = [_EMBEDDING_MODELO, _EMBEDDING_DIM]
        if vault:
            filtros.append("n.vault = ?")
            params.append(vault)
        if carpeta:
            filtros.append("n.carpeta = ?")
            params.append(carpeta)
        # Escaneo vectorial ligero: evita unir `cerebro_fts` (cuerpo completo)
        # sobre todo el vault; los textos se cargan solo para el top-pool ganador.
        sql = f"""
            SELECT e.vault, e.ruta, e.dim, e.vector
            FROM cerebro_embedding e
            JOIN cerebro_nota n ON e.vault = n.vault AND e.ruta = n.ruta
            WHERE {' AND '.join(filtros)}
        """
        for row in conn.execute(sql, params).fetchall():
            vec = _desempaquetar_vector(row["vector"], int(row["dim"]))
            sim = _similitud_coseno(q_vec, vec)
            clave = (row["vault"], row["ruta"])
            cos_map[clave] = sim
            if sim >= 0.08:
                vec_hits.append((sim, row["vault"], row["ruta"]))

    vec_hits.sort(key=lambda item: (-item[0], item[1], item[2]))
    vec_top = vec_hits[:pool]
    vec_rank = {(v, r): idx + 1 for idx, (_sim, v, r) in enumerate(vec_top)}

    claves = set(fts_rank) | set(vec_rank)
    if not claves:
        return []

    # Cargar metadatos, cuerpo y backlinks solo para los hits semánticos fuera de FTS.
    solo_vec = [clave for clave in vec_rank if clave not in fts_map]
    vec_rows: dict[tuple[str, str], sqlite3.Row] = {}
    backlinks_map: dict[tuple[str, str], int] = {}
    if solo_vec:
        conds = " OR ".join("(n.vault = ? AND n.ruta = ?)" for _ in solo_vec)
        flat_params = [x for par in solo_vec for x in par]
        for row in conn.execute(
            f"""
            SELECT n.vault, n.ruta, n.titulo, n.carpeta, n.tags, n.encabezados, n.resumen,
                   COALESCE(f.cuerpo, '') AS cuerpo
            FROM cerebro_nota n
            LEFT JOIN cerebro_fts f ON f.vault = n.vault AND f.ruta = n.ruta
            WHERE {conds}
            """,
            flat_params,
        ).fetchall():
            vec_rows[(row["vault"], row["ruta"])] = row
        conds_bl = " OR ".join("(vault = ? AND destino_ruta = ?)" for _ in solo_vec)
        for row in conn.execute(
            f"""
            SELECT vault, destino_ruta, COUNT(*) AS n
            FROM cerebro_enlace
            WHERE {conds_bl}
            GROUP BY vault, destino_ruta
            """,
            flat_params,
        ).fetchall():
            backlinks_map[(row["vault"], row["destino_ruta"])] = int(row["n"])

    tokens = _tokens_fts(consulta_limpia)
    ordenados: list[tuple[float, float, str, dict[str, Any]]] = []

    for clave in claves:
        rrf = (
            (1.0 / (k_rrf + fts_rank[clave]) if clave in fts_rank else 0.0)
            + (1.0 / (k_rrf + vec_rank[clave]) if clave in vec_rank else 0.0)
        )
        en_fts = clave in fts_rank
        en_vec = clave in vec_rank
        if en_fts and en_vec:
            modo = "hibrido"
        elif en_fts:
            modo = "fts"
        else:
            modo = "semantico"

        if en_fts:
            item = dict(fts_map[clave])
        else:
            row = vec_rows[clave]
            enc_list = json.loads(row["encabezados"] or "[]")
            enc_cercano = _encabezado_cercano(enc_list, row["cuerpo"] or "", tokens)
            cita = f"{row['vault']}:{row['ruta']}#{enc_cercano}" if enc_cercano else f"{row['vault']}:{row['ruta']}"
            frag = (row["resumen"] or row["cuerpo"][:220] or "").strip()
            item = {
                "vault": row["vault"],
                "ruta": row["ruta"],
                "titulo": row["titulo"],
                "carpeta": row["carpeta"],
                "tags": json.loads(row["tags"] or "[]"),
                "cita": cita,
                "encabezado": enc_cercano,
                "fragmento": frag,
                "backlinks": backlinks_map.get(clave, 0),
            }
        sim_val = round(max(0.0, cos_map.get(clave, 0.0)), 3)
        item["modo"] = modo
        item["similitud"] = sim_val
        ordenados.append((rrf, sim_val, item["cita"], item))

    ordenados.sort(key=lambda x: (-x[0], -x[1], x[2]))
    return [x[3] for x in ordenados[:limite]]


def _clasificacion_segura_fuentes(fuentes: Sequence[dict[str, Any]]) -> str:
    for f in fuentes:
        carpeta = normalizar(str(f.get("carpeta") or ""))
        ruta = normalizar(str(f.get("ruta") or ""))
        if carpeta == "tfm" or ruta.startswith("tfm/"):
            return "private"
    return "internal"


def preguntar_cerebro(
    conn: sqlite3.Connection,
    pregunta: str,
    *,
    limite: int = 5,
    vault: str | None = None,
    carpeta: str | None = None,
    router: Any = None,
    escalar: bool = False,
) -> dict[str, Any]:
    """Responde preguntas sobre el Segundo Cerebro con citas `[vault:ruta#encabezado]`."""
    pregunta_limpia = (pregunta or "").strip()
    if not pregunta_limpia:
        return {
            "ok": False,
            "pregunta": "",
            "respuesta": "Falta la pregunta.",
            "fuentes": [],
            "uso_llm": False,
            "proveedor": "",
        }

    fuentes = buscar_hibrido(conn, pregunta_limpia, limite=limite, vault=vault, carpeta=carpeta)
    if not fuentes:
        return {
            "ok": True,
            "pregunta": pregunta_limpia,
            "respuesta": "No encontré notas relacionadas en tu Segundo Cerebro.",
            "fuentes": [],
            "uso_llm": False,
            "proveedor": "",
        }

    lineas_ext = [
        f"- [{f['cita']}] {f['titulo']}: {f['fragmento'] or 'Sin extracto.'}"
        for f in fuentes
    ]
    extractiva = "Basado en tus notas:\n" + "\n".join(lineas_ext)

    if router is None:
        return {
            "ok": True,
            "pregunta": pregunta_limpia,
            "respuesta": extractiva,
            "fuentes": fuentes,
            "uso_llm": False,
            "proveedor": "",
        }

    from core.router import Escalado, Peticion

    clasificacion = _clasificacion_segura_fuentes(fuentes)
    bloques_ctx: list[str] = []
    for f in fuentes:
        fila_fts = conn.execute(
            "SELECT cuerpo FROM cerebro_fts WHERE vault = ? AND ruta = ?",
            (f["vault"], f["ruta"]),
        ).fetchone()
        extracto = (fila_fts["cuerpo"] if fila_fts else f["fragmento"]) or ""
        bloques_ctx.append(
            f"Fuente [{f['cita']}] ({f['titulo']}):\n{extracto[:1200]}"
        )
    contexto_notas = "\n\n---\n\n".join(bloques_ctx)
    prompt = (
        "Responde en español a la pregunta usando únicamente las notas del contexto. "
        "Cita cada afirmación con su referencia literal exacta [vault:ruta#encabezado]. "
        "Si el contexto no basta, responde literalmente «no lo sé».\n\n"
        f"Pregunta: {pregunta_limpia}"
    )
    res = router.enviar(
        Peticion(
            pregunta=prompt,
            contexto=contexto_notas,
            clasificacion=clasificacion,
            modelo="grande",
            max_tokens=900,
        ),
        escalado=Escalado(modo="payload_completo", confirmar=True) if escalar else None,
    )
    if getattr(res, "ok", False) and str(getattr(res, "respuesta", "") or "").strip():
        return {
            "ok": True,
            "pregunta": pregunta_limpia,
            "respuesta": str(getattr(res, "respuesta", "")).strip(),
            "fuentes": fuentes,
            "uso_llm": True,
            "proveedor": str(getattr(res, "proveedor", "") or ""),
            "clasificacion": clasificacion,
        }
    return {
        "ok": True,
        "pregunta": pregunta_limpia,
        "respuesta": extractiva,
        "fuentes": fuentes,
        "uso_llm": False,
        "proveedor": "",
        "clasificacion": clasificacion,
        "aviso_router": str(getattr(res, "error", "") or "No se pudo consultar el modelo"),
    }


def descubrir_conexiones_ocultas(
    conn: sqlite3.Connection,
    *,
    limite: int = 10,
    umbral: float = 0.30,
    incluir_cross_vault: bool = True,
) -> list[dict[str, Any]]:
    """Detecta pares de notas semánticamente afines sin `[[wikilink]]` entre sí."""
    _asegurar_embeddings_al_dia(conn)
    filas = conn.execute(
        """
        SELECT n.vault, n.ruta, n.titulo, n.carpeta, n.tags, n.resumen, e.dim, e.vector
        FROM cerebro_embedding e
        JOIN cerebro_nota n ON e.vault = n.vault AND e.ruta = n.ruta
        WHERE e.modelo = ? AND e.dim = ?
        ORDER BY n.vault, n.ruta
        """,
        (_EMBEDDING_MODELO, _EMBEDDING_DIM),
    ).fetchall()
    if len(filas) < 2:
        return []

    excl_carpetas = {"bandeja", "raindrop"}
    conocimiento = [f for f in filas if normalizar(f["carpeta"]) not in excl_carpetas]
    candidatos_raw = conocimiento if len(conocimiento) >= 2 else list(filas)

    enlazadas: set[tuple[tuple[str, str], tuple[str, str]]] = set()
    for e in conn.execute(
        "SELECT vault, origen_ruta, destino_ruta FROM cerebro_enlace WHERE destino_ruta != ''"
    ).fetchall():
        a = (e["vault"], e["origen_ruta"])
        b = (e["vault"], e["destino_ruta"])
        enlazadas.add((a, b))
        enlazadas.add((b, a))

    items: list[dict[str, Any]] = []
    for f in candidatos_raw:
        vec = _desempaquetar_vector(f["vector"], int(f["dim"]))
        if not vec or not any(vec):
            continue
        try:
            tags_txt = " ".join(json.loads(f["tags"] or "[]"))
        except Exception:
            tags_txt = str(f["tags"] or "")
        tokens_sig = {
            t for t in _tokens_semanticos(f"{f['titulo']} {tags_txt} {f['resumen']}")
            if len(t) >= 4
        }
        items.append({
            "vault": f["vault"],
            "ruta": f["ruta"],
            "titulo": f["titulo"],
            "carpeta": f["carpeta"],
            "vec": vec,
            "tokens": tokens_sig,
        })

    conexiones: list[dict[str, Any]] = []
    for i in range(len(items)):
        a = items[i]
        clave_a = (a["vault"], a["ruta"])
        for j in range(i + 1, len(items)):
            b = items[j]
            if not incluir_cross_vault and a["vault"] != b["vault"]:
                continue
            clave_b = (b["vault"], b["ruta"])
            if (clave_a, clave_b) in enlazadas:
                continue
            sim = _similitud_coseno(a["vec"], b["vec"])
            if sim < umbral:
                continue
            comunes = sorted(a["tokens"] & b["tokens"])[:3]
            conexiones.append({
                "origen": {
                    "vault": a["vault"],
                    "ruta": a["ruta"],
                    "titulo": a["titulo"],
                    "carpeta": a["carpeta"],
                },
                "destino": {
                    "vault": b["vault"],
                    "ruta": b["ruta"],
                    "titulo": b["titulo"],
                    "carpeta": b["carpeta"],
                },
                "similitud": round(sim, 3),
                "cross_vault": a["vault"] != b["vault"],
                "terminos_comunes": comunes,
            })

    conexiones.sort(
        key=lambda c: (-c["similitud"], c["origen"]["ruta"], c["destino"]["ruta"])
    )
    return conexiones[:limite]


def _resolver_nota(conn: sqlite3.Connection, query: str, vault: str | None = None) -> sqlite3.Row | None:
    q = normalizar(query)
    if not q:
        return None
    params: list[Any] = []
    sql = "SELECT * FROM cerebro_nota"
    if vault:
        sql += " WHERE vault = ?"
        params.append(vault)
    filas = conn.execute(sql, params).fetchall()

    # 1) Coincidencia exacta por ruta o stem o título
    for f in filas:
        ruta = f["ruta"]
        sin_ext = ruta[:-3] if ruta.lower().endswith(".md") else ruta
        if q in (normalizar(ruta), normalizar(sin_ext), normalizar(Path(ruta).stem), normalizar(f["titulo"])):
            return f
    # 2) Subcadena en ruta o título
    for f in filas:
        if q in normalizar(f["ruta"]) or q in normalizar(f["titulo"]):
            return f
    return None


def grafo_nota(conn: sqlite3.Connection, nota: str, *, vault: str | None = None) -> dict[str, Any]:
    """Devuelve salientes, entrantes (backlinks) y notas relacionadas."""
    fila = _resolver_nota(conn, nota, vault=vault)
    if fila is None:
        return {"ok": False, "error": f"Nota no encontrada en el índice: {nota!r}"}

    v = fila["vault"]
    r = fila["ruta"]
    salientes = [
        {
            "destino_raw": e["destino_raw"],
            "destino_ruta": e["destino_ruta"],
            "resuelto": bool(e["destino_ruta"]),
        }
        for e in conn.execute(
            "SELECT destino_raw, destino_ruta FROM cerebro_enlace WHERE vault = ? AND origen_ruta = ? ORDER BY destino_raw",
            (v, r),
        ).fetchall()
    ]
    entrantes = [
        {"origen_ruta": e["origen_ruta"], "titulo": e["titulo"]}
        for e in conn.execute(
            """
            SELECT e.origen_ruta, n.titulo
            FROM cerebro_enlace e
            JOIN cerebro_nota n ON n.vault = e.vault AND n.ruta = e.origen_ruta
            WHERE e.vault = ? AND e.destino_ruta = ?
            ORDER BY e.origen_ruta
            """,
            (v, r),
        ).fetchall()
    ]

    ya_enlazadas = {r} | {s["destino_ruta"] for s in salientes if s["destino_ruta"]} | {e["origen_ruta"] for e in entrantes}
    tags_nota = set(normalizar(t) for t in json.loads(fila["tags"] or "[]"))
    candidatas_rel: dict[str, dict[str, Any]] = {}
    if tags_nota:
        for otra in conn.execute(
            "SELECT ruta, titulo, tags FROM cerebro_nota WHERE vault = ?", (v,)
        ).fetchall():
            if otra["ruta"] in ya_enlazadas:
                continue
            tags_otra = {normalizar(t) for t in json.loads(otra["tags"] or "[]")}
            comunes = sorted(tags_nota & tags_otra)
            if comunes:
                candidatas_rel[otra["ruta"]] = {
                    "ruta": otra["ruta"],
                    "titulo": otra["titulo"],
                    "motivo": f"tags compartidos: {', '.join(comunes[:3])}",
                    "peso": len(comunes),
                }

    for hit in buscar(conn, f"{fila['titulo']} {' '.join(list(tags_nota)[:3])}", limite=8, vault=v):
        if hit["ruta"] in ya_enlazadas or hit["ruta"] in candidatas_rel:
            continue
        candidatas_rel[hit["ruta"]] = {
            "ruta": hit["ruta"],
            "titulo": hit["titulo"],
            "motivo": "similitud de contenido (FTS5)",
            "peso": 1,
        }

    # Vecinas a 2 saltos (co-citadas por una misma nota madre)
    for e_ent in entrantes:
        for co in conn.execute(
            """
            SELECT e.destino_ruta, n.titulo
            FROM cerebro_enlace e
            JOIN cerebro_nota n ON n.vault = e.vault AND n.ruta = e.destino_ruta
            WHERE e.vault = ? AND e.origen_ruta = ? AND e.destino_ruta != ''
            """,
            (v, e_ent["origen_ruta"]),
        ).fetchall():
            dest_r = co["destino_ruta"]
            if dest_r in ya_enlazadas or dest_r in candidatas_rel:
                continue
            candidatas_rel[dest_r] = {
                "ruta": dest_r,
                "titulo": co["titulo"],
                "motivo": f"co-citada en {Path(e_ent['origen_ruta']).stem}",
                "peso": 2,
            }

    relacionadas = sorted(
        candidatas_rel.values(),
        key=lambda x: (-x["peso"], x["ruta"]),
    )[:5]
    for item in relacionadas:
        item.pop("peso", None)

    return {
        "ok": True,
        "nota": {
            "vault": v,
            "ruta": r,
            "titulo": fila["titulo"],
            "carpeta": fila["carpeta"],
            "tags": json.loads(fila["tags"] or "[]"),
            "palabras": fila["palabras"],
        },
        "salientes": salientes,
        "entrantes": entrantes,
        "relacionadas": relacionadas,
    }


def _normalizar_ancla(texto: str) -> str:
    """Normaliza un encabezado o ancla `#Sección` al estilo Obsidian (sin tildes ni formato)."""
    limpio = str(texto or "").strip().lstrip("#").strip()
    limpio = re.sub(r"\[\[[^\]|]+\|([^\]]+)\]\]", r"\1", limpio)
    limpio = re.sub(r"\[\[([^\]]+)\]\]", r"\1", limpio)
    limpio = limpio.replace("*", "").replace("`", "").replace("_", " ")
    return normalizar(limpio)


def revisar_todo_vault(
    vault_dir: Path,
    *,
    hoy: date | None = None,
    max_dias: int = DIAS_TODO_CADUCIDAD,
    vault_nombre: str = "general",
) -> dict[str, Any]:
    """Audita `<vault>/TODO.md` y detecta tareas abiertas envejecidas (> `max_dias` días)."""
    hoy = hoy or date.today()
    ruta_todo = Path(vault_dir) / "TODO.md"
    if not ruta_todo.is_file():
        return {
            "ok": True,
            "presente": False,
            "vault": vault_nombre,
            "ruta": "TODO.md",
            "abiertas": 0,
            "sin_fecha": 0,
            "completadas": 0,
            "max_dias": max_dias,
            "envejecidas": [],
        }

    try:
        texto = ruta_todo.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return {
            "ok": False,
            "presente": True,
            "vault": vault_nombre,
            "ruta": "TODO.md",
            "abiertas": 0,
            "sin_fecha": 0,
            "completadas": 0,
            "max_dias": max_dias,
            "envejecidas": [],
        }

    seccion = ""
    abiertas = 0
    sin_fecha = 0
    completadas = 0
    envejecidas: list[dict[str, Any]] = []
    en_codigo = False

    for linea in texto.splitlines():
        if linea.strip().startswith("```"):
            en_codigo = not en_codigo
            continue
        if en_codigo:
            continue
        m_sec = re.match(r"^##\s+(.+?)\s*$", linea)
        if m_sec:
            seccion = normalizar(m_sec.group(1))
            continue
        m = _RE_TODO_LINEA.match(linea)
        if not m:
            continue
        marca, fecha_str, detalle = m.group(1), m.group(2), m.group(3).strip()
        if marca.lower() == "x" or "completada" in seccion:
            completadas += 1
            continue
        abiertas += 1
        if not fecha_str:
            sin_fecha += 1
            continue
        try:
            f_alta = date.fromisoformat(fecha_str)
        except ValueError:
            sin_fecha += 1
            continue
        dias = (hoy - f_alta).days
        if dias > max_dias:
            envejecidas.append({
                "vault": vault_nombre,
                "fecha": fecha_str,
                "dias": dias,
                "texto": detalle[:160],
            })

    envejecidas.sort(key=lambda x: (-x["dias"], x["fecha"]))
    return {
        "ok": True,
        "presente": True,
        "vault": vault_nombre,
        "ruta": "TODO.md",
        "abiertas": abiertas,
        "sin_fecha": sin_fecha,
        "completadas": completadas,
        "max_dias": max_dias,
        "envejecidas": envejecidas,
    }


def _auditar_disco_vault(
    vault_nombre: str,
    raiz: Path,
    *,
    excluir: Sequence[str] = (),
    incluir: Sequence[str] = (),
    hoy: date | None = None,
    max_dias_todo: int = DIAS_TODO_CADUCIDAD,
) -> dict[str, Any]:
    """Escanea disco de un vault para anclas, adjuntos, enlaces MD, conflictos sync y esquema."""
    excluidos = {normalizar(x) for x in EXCLUIR_DEFECTO} | {normalizar(x) for x in excluir if x}
    incluidos = {normalizar(x) for x in incluir if x}

    conflictos_sync: list[dict[str, str]] = []
    adjuntos_rel: set[str] = set()
    adjuntos_nombre: set[str] = set()
    notas_md: list[tuple[str, Path]] = []

    for dirpath, dirnames, filenames in os.walk(raiz):
        rel_dir = Path(dirpath).relative_to(raiz)
        filtrados = []
        for d in sorted(dirnames):
            if d.startswith(".") or normalizar(d) in excluidos:
                continue
            if rel_dir == Path(".") and incluidos and normalizar(d) not in incluidos:
                continue
            filtrados.append(d)
        dirnames[:] = filtrados

        for fn in sorted(filenames):
            ruta_abs = Path(dirpath) / fn
            ruta_rel = ruta_abs.relative_to(raiz).as_posix()
            if ".sync-conflict-" in fn:
                conflictos_sync.append({"vault": vault_nombre, "ruta": ruta_rel})
                continue
            ruta_rel_norm = normalizar(ruta_rel)
            if fn.lower().endswith(".md"):
                notas_md.append((ruta_rel, ruta_abs))
            else:
                adjuntos_rel.add(ruta_rel_norm)
                adjuntos_nombre.add(normalizar(fn))

    # Pasada 1: parsear notas (encabezados, mapa de resolución y avisos de esquema real)
    mapa_notas: dict[str, str] = {}
    rutas_norm: list[tuple[str, str]] = []
    anclas_por_ruta: dict[str, set[str]] = {}
    cuerpos_sin_code: dict[str, str] = {}
    esquema_avisos: list[dict[str, Any]] = []

    for ruta_rel, ruta_abs in notas_md:
        try:
            texto = ruta_abs.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        parsed = parsear_markdown(texto, ruta_rel)
        sin_ext = ruta_rel[:-3] if ruta_rel.lower().endswith(".md") else ruta_rel
        sin_ext_norm = normalizar(sin_ext)
        rutas_norm.append((sin_ext_norm, ruta_rel))
        mapa_notas.setdefault(sin_ext_norm, ruta_rel)
        mapa_notas.setdefault(normalizar(Path(ruta_rel).stem), ruta_rel)
        if parsed["titulo"]:
            mapa_notas.setdefault(normalizar(parsed["titulo"]), ruta_rel)

        anclas_por_ruta[ruta_rel] = {
            _normalizar_ancla(e["texto"]) for e in parsed["encabezados"]
        }
        cuerpos_sin_code[ruta_rel] = _RE_FENCE.sub(" ", parsed["cuerpo"])

        # Validación suave del esquema del vault (sin prohibir type/status/saved_at)
        carpeta_low = normalizar(_carpeta_de(ruta_rel))
        stem_low = normalizar(Path(ruta_rel).stem)
        requeridas = _ESQUEMA_CLAVES_CARPETA.get(carpeta_low)
        if (
            requeridas
            and parsed["tiene_frontmatter"]
            and not stem_low.startswith("_")
            and stem_low not in _NOMBRES_INDICE_SIN_ESQUEMA
        ):
            meta = parsed["frontmatter"]
            faltan = [k for k in requeridas if not str(meta.get(k) or "").strip()]
            if faltan:
                esquema_avisos.append({
                    "vault": vault_nombre,
                    "ruta": ruta_rel,
                    "faltan": faltan,
                })

    # Pasada 2: comprobar adjuntos ![[...]], anclas [[nota#Sección]] y enlaces Markdown locales
    adjuntos_rotos: list[dict[str, str]] = []
    anclas_rotas: list[dict[str, str]] = []
    enlaces_md_rotos: list[dict[str, str]] = []

    for ruta_rel, cuerpo in cuerpos_sin_code.items():
        padre = Path(ruta_rel).parent.as_posix()
        for m in _RE_WIKILINK.finditer(cuerpo):
            es_embed = m.group(1) == "!"
            contenido = m.group(2).split("|", 1)[0].strip()
            if not contenido:
                continue
            if "#" in contenido:
                dest_parte, ancla_parte = contenido.split("#", 1)
                dest_parte = dest_parte.strip()
                ancla_parte = ancla_parte.strip()
            else:
                dest_parte, ancla_parte = contenido, ""

            ext = Path(dest_parte).suffix.lower() if dest_parte else ""
            if es_embed and ext and ext != ".md":
                d_norm = normalizar(dest_parte.replace("\\", "/"))
                d_name = normalizar(Path(dest_parte.replace("\\", "/")).name)
                rel_cand = normalizar(f"{padre}/{dest_parte}".replace("\\", "/")) if padre and padre != "." else d_norm
                if (
                    d_norm not in adjuntos_rel
                    and rel_cand not in adjuntos_rel
                    and d_name not in adjuntos_nombre
                ):
                    adjuntos_rotos.append({
                        "vault": vault_nombre,
                        "origen": ruta_rel,
                        "destino": dest_parte,
                    })
                continue

            if ancla_parte and not ancla_parte.startswith("^"):
                destino_ruta = (
                    ruta_rel
                    if not dest_parte
                    else _resolver_destino(dest_parte.replace("\\", "/"), ruta_rel, mapa_notas, rutas_norm)
                )
                if destino_ruta and destino_ruta in anclas_por_ruta:
                    ancla_norm = _normalizar_ancla(ancla_parte)
                    if ancla_norm and ancla_norm not in anclas_por_ruta[destino_ruta]:
                        anclas_rotas.append({
                            "vault": vault_nombre,
                            "origen": ruta_rel,
                            "destino": f"{dest_parte}#{ancla_parte}",
                        })

        for m in _RE_MD_LINK.finditer(cuerpo):
            raw_target = m.group(1).strip()
            if raw_target.startswith("<") and ">" in raw_target:
                raw_target = raw_target[1:raw_target.index(">")].strip()
            elif " " in raw_target:
                raw_target = raw_target.split(" ", 1)[0].strip()
            if not raw_target or _RE_SCHEME_EXTERNO.match(raw_target):
                continue
            target_dec = unquote(raw_target).replace("\\", "/")
            if "#" in target_dec:
                path_part, ancla_part = target_dec.split("#", 1)
                path_part = path_part.strip()
                ancla_part = ancla_part.strip()
            else:
                path_part, ancla_part = target_dec, ""

            if not path_part:
                if ancla_part and not ancla_part.startswith("^"):
                    if _normalizar_ancla(ancla_part) not in anclas_por_ruta.get(ruta_rel, set()):
                        enlaces_md_rotos.append({
                            "vault": vault_nombre,
                            "origen": ruta_rel,
                            "destino": raw_target,
                        })
                continue

            cand_abs = (Path(raiz) / padre / path_part) if padre and padre != "." else (Path(raiz) / path_part)
            cand_root = Path(raiz) / path_part
            encontrado: Path | None = None
            for cand in (cand_abs, cand_root):
                if cand.is_file():
                    encontrado = cand
                    break
                if not cand.suffix and cand.with_suffix(".md").is_file():
                    encontrado = cand.with_suffix(".md")
                    break
            if encontrado is None:
                enlaces_md_rotos.append({
                    "vault": vault_nombre,
                    "origen": ruta_rel,
                    "destino": raw_target,
                })
                continue
            if ancla_part and not ancla_part.startswith("^") and encontrado.suffix.lower() == ".md":
                try:
                    rel_enc = encontrado.resolve().relative_to(Path(raiz).resolve()).as_posix()
                except ValueError:
                    continue
                if rel_enc in anclas_por_ruta:
                    if _normalizar_ancla(ancla_part) not in anclas_por_ruta[rel_enc]:
                        enlaces_md_rotos.append({
                            "vault": vault_nombre,
                            "origen": ruta_rel,
                            "destino": raw_target,
                        })

    todo_info = revisar_todo_vault(
        raiz, hoy=hoy, max_dias=max_dias_todo, vault_nombre=vault_nombre
    )
    return {
        "adjuntos_rotos": adjuntos_rotos,
        "anclas_rotas": anclas_rotas,
        "enlaces_md_rotos": enlaces_md_rotos,
        "conflictos_sync": conflictos_sync,
        "esquema_avisos": esquema_avisos,
        "todo": todo_info,
    }


def lint_vault(
    conn: sqlite3.Connection,
    *,
    vault: str | None = None,
    vault_dirs: dict[str, Path] | None = None,
    hoy: date | None = None,
    max_dias_todo: int = DIAS_TODO_CADUCIDAD,
) -> dict[str, Any]:
    """Diagnóstico determinista del vault: enlaces, anclas, adjuntos, conflictos, esquema y TODO."""
    params: list[Any] = []
    where_v = ""
    if vault:
        where_v = "WHERE vault = ?"
        params.append(vault)

    notas = conn.execute(
        f"SELECT vault, ruta, titulo, carpeta, tiene_frontmatter, palabras FROM cerebro_nota {where_v} ORDER BY vault, ruta",
        params,
    ).fetchall()
    enlaces = conn.execute(
        f"SELECT vault, origen_ruta, destino_raw, destino_ruta FROM cerebro_enlace {where_v} ORDER BY vault, origen_ruta, destino_raw",
        params,
    ).fetchall()

    rotos = [
        {"vault": e["vault"], "origen": e["origen_ruta"], "destino": e["destino_raw"]}
        for e in enlaces
        if not e["destino_ruta"]
    ]

    con_entrantes = {(e["vault"], e["destino_ruta"]) for e in enlaces if e["destino_ruta"]}
    con_salientes = {(e["vault"], e["origen_ruta"]) for e in enlaces if e["destino_ruta"]}

    huerfanas = []
    sin_fm = []
    bandeja_pendiente = 0
    por_carpeta: dict[tuple[str, str], list[tuple[str, str]]] = {}

    for n in notas:
        clave_n = (n["vault"], n["ruta"])
        carpeta_low = normalizar(n["carpeta"])
        if carpeta_low == "bandeja":
            bandeja_pendiente += 1
        if carpeta_low in ("conceptos", "proyectos") and clave_n not in con_entrantes and clave_n not in con_salientes:
            huerfanas.append({"vault": n["vault"], "ruta": n["ruta"], "titulo": n["titulo"]})
        if not n["tiene_frontmatter"]:
            sin_fm.append({"vault": n["vault"], "ruta": n["ruta"], "titulo": n["titulo"]})
        por_carpeta.setdefault((n["vault"], carpeta_low), []).append((n["ruta"], n["titulo"]))

    duplicados = []
    for (v_nom, _carp), lista in por_carpeta.items():
        if len(lista) < 2:
            continue
        for i in range(len(lista)):
            r1, t1 = lista[i]
            k1 = normalizar(Path(r1).stem)
            for j in range(i + 1, len(lista)):
                r2, t2 = lista[j]
                k2 = normalizar(Path(r2).stem)
                ratio_stem = difflib.SequenceMatcher(None, k1, k2).ratio()
                ratio_tit = difflib.SequenceMatcher(None, normalizar(t1), normalizar(t2)).ratio()
                sim = max(ratio_stem, ratio_tit)
                if sim >= 0.78:
                    duplicados.append({
                        "vault": v_nom,
                        "a": r1,
                        "b": r2,
                        "similitud": round(sim, 2),
                    })

    anclas_rotas: list[dict[str, str]] = []
    adjuntos_rotos: list[dict[str, str]] = []
    enlaces_md_rotos: list[dict[str, str]] = []
    conflictos_sync: list[dict[str, str]] = []
    esquema_avisos: list[dict[str, Any]] = []
    todos_vault: list[dict[str, Any]] = []
    todo_abiertas = 0
    todo_envejecidas = 0

    if vault_dirs:
        for v_nom, v_dir in sorted(vault_dirs.items()):
            if vault and v_nom != vault:
                continue
            v_path = Path(v_dir)
            if not v_path.is_dir():
                continue
            disco = _auditar_disco_vault(
                v_nom, v_path, hoy=hoy, max_dias_todo=max_dias_todo
            )
            anclas_rotas.extend(disco["anclas_rotas"])
            adjuntos_rotos.extend(disco["adjuntos_rotos"])
            enlaces_md_rotos.extend(disco["enlaces_md_rotos"])
            conflictos_sync.extend(disco["conflictos_sync"])
            esquema_avisos.extend(disco["esquema_avisos"])
            ti = disco["todo"]
            todos_vault.append(ti)
            todo_abiertas += int(ti["abiertas"])
            todo_envejecidas += len(ti["envejecidas"])

    return {
        "ok": True,
        "totales": {
            "notas": len(notas),
            "enlaces": len(enlaces),
            "enlaces_rotos": len(rotos),
            "anclas_rotas": len(anclas_rotas),
            "adjuntos_rotos": len(adjuntos_rotos),
            "enlaces_md_rotos": len(enlaces_md_rotos),
            "conflictos_sync": len(conflictos_sync),
            "esquema_avisos": len(esquema_avisos),
            "todo_abiertas": todo_abiertas,
            "todo_envejecidas": todo_envejecidas,
            "huerfanas": len(huerfanas),
            "sin_frontmatter": len(sin_fm),
            "posibles_duplicados": len(duplicados),
            "bandeja_pendiente": bandeja_pendiente,
        },
        "enlaces_rotos": rotos[:30],
        "anclas_rotas": anclas_rotas[:30],
        "adjuntos_rotos": adjuntos_rotos[:30],
        "enlaces_md_rotos": enlaces_md_rotos[:30],
        "conflictos_sync": conflictos_sync[:30],
        "esquema_avisos": esquema_avisos[:30],
        "todo": todos_vault,
        "huerfanas": huerfanas[:30],
        "sin_frontmatter": sin_fm[:30],
        "posibles_duplicados": duplicados[:20],
    }


def necesita_modelo_grande(texto: str, *, forzar: bool = False) -> tuple[bool, str]:
    """Decide si una petición debe ir al modelo grande (cuarentena semanal)."""
    if forzar:
        return True, "solicitado en cuarentena manualmente"
    palabras = len(re.findall(r"\b\w+\b", texto or "", re.UNICODE))
    if palabras > UMBRAL_PALABRAS_GRANDE:
        return True, f"texto extenso ({palabras} palabras > {UMBRAL_PALABRAS_GRANDE})"
    norm = f" {normalizar(texto)}"
    for kw in PALABRAS_COMPLEJAS:
        if kw in norm:
            return True, f"tarea de síntesis/cruce complejo ({kw.strip()})"
    return False, ""


def _extraer_json_respuesta(crudo: str) -> dict[str, Any]:
    limpio = (crudo or "").strip()
    if limpio.startswith("```"):
        limpio = re.sub(r"^```(?:json)?\s*", "", limpio)
        limpio = re.sub(r"\s*```$", "", limpio)
    try:
        obj = json.loads(limpio)
        return obj if isinstance(obj, dict) else {}
    except ValueError:
        m = re.search(r"\{.*\}", limpio, re.DOTALL)
        if not m:
            return {}
        try:
            obj = json.loads(m.group(0))
            return obj if isinstance(obj, dict) else {}
        except ValueError:
            return {}


def llamar_llm_local(
    prompt_sistema: str,
    prompt_usuario: str,
    *,
    url: str | None = None,
    timeout: float = 45.0,
) -> dict[str, Any]:
    """Llama al servidor llama-server local compatible con OpenAI (`/v1/chat/completions`)."""
    base = (url or os.environ.get("VICTORIA_LOCAL_LLM_URL") or "http://127.0.0.1:8081/v1").rstrip("/")
    endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    cuerpo = {
        "messages": [
            {"role": "system", "content": prompt_sistema},
            {"role": "user", "content": prompt_usuario},
        ],
        "temperature": 0.1,
        "max_tokens": 300,
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(cuerpo).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    contenido = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    parsed = _extraer_json_respuesta(contenido)
    if not parsed:
        raise ValueError("respuesta del modelo local no es JSON válido")
    return parsed


def encolar_cuarentena(
    conn: sqlite3.Connection,
    *,
    tipo: str,
    peticion: str,
    motivo: str = "",
    vault: str = "general",
    ruta: str = "",
    contexto_citas: Sequence[dict[str, Any]] = (),
) -> tuple[int, bool]:
    """Encola un trabajo para el modelo grande de forma idempotente.

    Devuelve `(id, es_nuevo)`. Si ya existe uno `pendiente` o `propuesta_lista`
    con la misma clave, lo reutiliza sin duplicar.
    """
    base_clave = f"{tipo}|{vault}|{ruta}|{normalizar(peticion)[:400]}"
    clave = hashlib.sha256(base_clave.encode("utf-8")).hexdigest()
    existente = conn.execute(
        "SELECT id, estado FROM cerebro_cuarentena WHERE clave = ?",
        (clave,),
    ).fetchone()
    if existente and existente["estado"] in ("pendiente", "propuesta_lista"):
        return int(existente["id"]), False

    citas_json = json.dumps(list(contexto_citas), ensure_ascii=False)
    ahora = _ahora_iso()
    if existente:
        conn.execute(
            """
            UPDATE cerebro_cuarentena
               SET tipo = ?, vault = ?, ruta = ?, peticion = ?, motivo = ?,
                   contexto_citas = ?, estado = 'pendiente', propuesta = '',
                   modelo_usado = '', creado_en = ?, procesado_en = ''
             WHERE id = ?
            """,
            (tipo, vault, ruta, peticion, motivo, citas_json, ahora, existente["id"]),
        )
        conn.commit()
        return int(existente["id"]), True

    cursor = conn.execute(
        """
        INSERT INTO cerebro_cuarentena
            (clave, tipo, vault, ruta, peticion, motivo, contexto_citas, estado, creado_en)
        VALUES (?, ?, ?, ?, ?, ?, ?, 'pendiente', ?)
        """,
        (clave, tipo, vault, ruta, peticion, motivo, citas_json, ahora),
    )
    conn.commit()
    return int(cursor.lastrowid), True


def listar_cuarentena(
    conn: sqlite3.Connection,
    *,
    estado: str | None = "pendiente",
    limite: int = 30,
) -> list[dict[str, Any]]:
    params: list[Any] = []
    where = ""
    if estado and estado != "todas":
        where = "WHERE estado = ?"
        params.append(estado)
    params.append(limite)
    filas = conn.execute(
        f"""
        SELECT id, tipo, vault, ruta, peticion, motivo, contexto_citas,
               estado, propuesta, modelo_usado, creado_en, procesado_en
          FROM cerebro_cuarentena
          {where}
         ORDER BY id DESC
         LIMIT ?
        """,
        params,
    ).fetchall()
    return [
        {
            "id": int(f["id"]),
            "tipo": f["tipo"],
            "vault": f["vault"],
            "ruta": f["ruta"],
            "peticion": f["peticion"],
            "motivo": f["motivo"],
            "contexto_citas": json.loads(f["contexto_citas"] or "[]"),
            "estado": f["estado"],
            "propuesta": f["propuesta"],
            "modelo_usado": f["modelo_usado"],
            "creado_en": f["creado_en"],
            "procesado_en": f["procesado_en"],
        }
        for f in filas
    ]


def resolver_cuarentena(conn: sqlite3.Connection, item_id: int, decision: str) -> dict[str, Any]:
    mapa = {
        "aprobar": "aprobada",
        "aprobada": "aprobada",
        "descartar": "descartada",
        "descartada": "descartada",
    }
    estado_final = mapa.get(normalizar(decision))
    if not estado_final:
        return {"ok": False, "error": f"decisión no válida: {decision!r}"}
    cursor = conn.execute(
        "UPDATE cerebro_cuarentena SET estado = ? WHERE id = ?",
        (estado_final, item_id),
    )
    conn.commit()
    if cursor.rowcount == 0:
        return {"ok": False, "error": f"no existe elemento de cuarentena #{item_id}"}
    return {"ok": True, "id": item_id, "estado": estado_final}


def clasificar_o_encolar(
    conn: sqlite3.Connection,
    texto: str,
    *,
    titulo: str = "",
    ruta: str = "",
    vault: str = "general",
    tipo: str = "destilar_nota",
    llamar_local: Callable[[str, str], dict[str, Any]] | None = None,
    forzar_cuarentena: bool = False,
) -> dict[str, Any]:
    """Triage diario con modelo chico local o envío automático a cuarentena."""
    candidatas = buscar(conn, f"{titulo} {texto[:240]}", limite=6, vault=vault)
    citas_ctx = [
        {"cita": c["cita"], "ruta": c["ruta"], "titulo": c["titulo"]}
        for c in candidatas
    ]

    es_grande, motivo = necesita_modelo_grande(f"{titulo}\n{texto}", forzar=forzar_cuarentena)
    if es_grande:
        qid, nuevo = encolar_cuarentena(
            conn,
            tipo=tipo,
            peticion=texto,
            motivo=motivo,
            vault=vault,
            ruta=ruta,
            contexto_citas=citas_ctx,
        )
        return {
            "ok": True,
            "modo": "cuarentena",
            "cuarentena_id": qid,
            "nuevo": nuevo,
            "motivo": motivo,
            "candidatas_fts": citas_ctx,
        }

    fn_local = llamar_local or (lambda s, u: llamar_llm_local(s, u))
    titulos_reales = [f"- {c['titulo']} ({c['ruta']})" for c in candidatas]
    prompt_sistema = (
        "Eres el clasificador rápido de Obsidian en español. Responde SOLO JSON con claves: "
        '{"titulo": str, "carpeta": "Conceptos"|"Proyectos"|"Bandeja", '
        '"tags": [str], "enlaces": [str], "resumen": str, '
        '"confianza": float 0..1, "requiere_modelo_grande": bool}. '
        "En 'enlaces' sólo puedes elegir títulos de la lista de candidatas reales. "
        "Pon 'requiere_modelo_grande': false salvo que el texto sea demasiado complejo o ambiguo."
    )
    prompt_usuario = (
        f"Título actual: {titulo or '(sin título)'}\n"
        f"Texto:\n{texto[:1800]}\n\n"
        f"Notas candidatas existentes:\n" + ("\n".join(titulos_reales) or "(ninguna)")
    )

    try:
        resp = fn_local(prompt_sistema, prompt_usuario)
    except Exception as exc:  # noqa: BLE001 - fallo cerrado a cuarentena
        motivo_err = f"modelo local no disponible o inválido ({type(exc).__name__})"
        qid, nuevo = encolar_cuarentena(
            conn, tipo=tipo, peticion=texto, motivo=motivo_err,
            vault=vault, ruta=ruta, contexto_citas=citas_ctx,
        )
        return {
            "ok": True,
            "modo": "cuarentena",
            "cuarentena_id": qid,
            "nuevo": nuevo,
            "motivo": motivo_err,
            "candidatas_fts": citas_ctx,
        }

    try:
        confianza = float(resp.get("confianza") or 0.0)
    except (TypeError, ValueError):
        confianza = 0.0

    if confianza < UMBRAL_CONFIANZA_LOCAL or bool(resp.get("requiere_modelo_grande")):
        if confianza < UMBRAL_CONFIANZA_LOCAL:
            motivo_conf = f"baja confianza del modelo chico ({confianza:.2f} < {UMBRAL_CONFIANZA_LOCAL})"
        else:
            motivo_conf = f"el modelo chico derivó la nota al modelo grande (confianza {confianza:.2f})"
        qid, nuevo = encolar_cuarentena(
            conn, tipo=tipo, peticion=texto, motivo=motivo_conf,
            vault=vault, ruta=ruta, contexto_citas=citas_ctx,
        )
        return {
            "ok": True,
            "modo": "cuarentena",
            "cuarentena_id": qid,
            "nuevo": nuevo,
            "motivo": motivo_conf,
            "candidatas_fts": citas_ctx,
        }

    # Filtrar enlaces: sólo se aceptan notas reales presentes en cerebro_nota.
    mapa_reales: dict[str, str] = {}
    for row in conn.execute(
        "SELECT ruta, titulo FROM cerebro_nota WHERE vault = ?", (vault,)
    ).fetchall():
        mapa_reales[normalizar(row["titulo"])] = row["titulo"]
        mapa_reales[normalizar(Path(row["ruta"]).stem)] = row["titulo"]

    enlaces_validos: list[str] = []
    for raw_e in resp.get("enlaces") or []:
        real = mapa_reales.get(normalizar(str(raw_e)))
        if real and real not in enlaces_validos:
            enlaces_validos.append(real)

    carpeta = str(resp.get("carpeta") or "Bandeja").strip()
    if carpeta not in ("Conceptos", "Proyectos", "Bandeja"):
        carpeta = "Bandeja"

    tags = [str(t).strip().lstrip("#") for t in (resp.get("tags") or []) if str(t).strip()][:4]
    propuesta = {
        "titulo": str(resp.get("titulo") or titulo or "Nota sin título").strip(),
        "carpeta": carpeta,
        "tags": tags,
        "enlaces": enlaces_validos,
        "resumen": str(resp.get("resumen") or "").strip(),
        "confianza": round(confianza, 2),
    }
    return {
        "ok": True,
        "modo": "local_chico",
        "propuesta": propuesta,
        "candidatas_fts": citas_ctx,
    }


def procesar_cuarentena(
    conn: sqlite3.Connection,
    llamar_grande: Callable[[str, str], tuple[str, str]],
    *,
    limite: int = 5,
    vault_dirs: dict[str, Path] | None = None,
) -> dict[str, Any]:
    """Procesa elementos `pendiente` con un modelo grande, generando propuestas sin tocar los `.md`."""
    pendientes = listar_cuarentena(conn, estado="pendiente", limite=limite)
    vault_dirs = vault_dirs or {}
    procesados: list[dict[str, Any]] = []
    fallos: list[dict[str, Any]] = []

    for item in pendientes:
        citas_previas = item.get("contexto_citas") or []
        citas_fts = buscar(conn, item["peticion"][:200], limite=6, vault=item["vault"])
        citas_txt = "\n".join(
            f"- [{c['cita']}] {c['titulo']}: {c['fragmento']}" for c in citas_fts
        ) or "\n".join(f"- [{c.get('cita', '')}] {c.get('titulo', '')}" for c in citas_previas)

        contenido_nota = ""
        raiz = vault_dirs.get(item["vault"])
        if raiz and item["ruta"]:
            p_nota = Path(raiz) / item["ruta"]
            if p_nota.is_file():
                contenido_nota = p_nota.read_text(encoding="utf-8", errors="replace")[:4000]

        prompt_sistema = (
            "Eres el curador del Segundo Cerebro en Obsidian (español de España). "
            "Genera una PROPUESTA estructurada en Markdown (ficha, enlaces [[...]], tags y pasos) "
            "citando las fuentes entre corchetes [vault:ruta#encabezado]. No inventes fuentes."
        )
        prompt_usuario = (
            f"Tipo: {item['tipo']}\n"
            f"Vault: {item['vault']} · Ruta: {item['ruta'] or '(consulta general)'}\n"
            f"Motivo de cuarentena: {item['motivo']}\n\n"
            f"Petición / texto:\n{item['peticion']}\n\n"
            + (f"Contenido completo de la nota:\n{contenido_nota}\n\n" if contenido_nota else "")
            + f"Citas del vault (FTS5):\n{citas_txt or '(sin coincidencias)'}"
        )

        try:
            propuesta_txt, modelo_usado = llamar_grande(prompt_sistema, prompt_usuario)
        except Exception as exc:  # noqa: BLE001 - conservar en pendiente si falla
            fallos.append({"id": item["id"], "error": f"{type(exc).__name__}: {exc}"})
            continue

        conn.execute(
            """
            UPDATE cerebro_cuarentena
               SET estado = 'propuesta_lista',
                   propuesta = ?,
                   modelo_usado = ?,
                   procesado_en = ?
             WHERE id = ?
            """,
            (propuesta_txt.strip(), modelo_usado, _ahora_iso(), item["id"]),
        )
        conn.commit()
        procesados.append({
            "id": item["id"],
            "modelo": modelo_usado,
            "estado": "propuesta_lista",
        })

    return {
        "ok": len(fallos) == 0 or len(procesados) > 0,
        "procesados": procesados,
        "fallos": fallos,
        "pendientes_restantes": len(listar_cuarentena(conn, estado="pendiente", limite=200)),
    }
