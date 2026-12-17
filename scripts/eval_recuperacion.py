#!/usr/bin/env python3
"""Evaluación de recuperación y cita sobre el vault del máster.

Implementa el conjunto de 20 preguntas con cita esperada que exige
`docs/adr/004-testing-por-riesgo-y-evaluacion.md`, con el criterio corregido
el 2026-11-06: el fallo NO es parafrasear. El fallo es (a) no emitir
referencia, o (b) emitir una referencia cuyo pasaje no contiene la
afirmación. Ver `docs/adr/006-contexto-por-tarea-y-escalado.md` §2.bis.

Requisitos del ADR 006 §3 que este script materializa:

1. Todo fragmento inyectado en el contexto va etiquetado con su fuente:
   `[FUENTE: master:Asignaturas/<asignatura>/<archivo>.md#<Encabezado>]`.
   Sin la etiqueta, el modelo inventa la referencia (medido en M1c §2).
2. Normalización de respuestas: el razonamiento puede venir en
   `reasoning_content` (local) o como bloque `thinking` dentro de `content`
   (GLM). Sin normalizar, un módulo que lea `content` recibe razonamiento.
3. Presupuesto de salida: `max_tokens` >= 2500 para el modelo local. Con
   1500 devolvió `content` vacío sin ningún error visible (M1c §4.1).

Puntuación: criterios por caso, reportados por separado para que un fallo sea
diagnosticable. `n/a` significa que el criterio no aplica a ese caso.

    A · referencia  la respuesta cita la `fuente` y el `encabezado` esperados.
                    Sólo casos con `esperado_presente: true`. Una negativa no
                    afirma nada, así que no hay nada que la referencia pueda
                    verificar; exigirla ahí premiaría inventar una.
    B · fundamento  las `claves` están en el pasaje citado (ADR 004 criterio b).
                    Sólo casos con `esperado_presente: true`.
    C · respuesta   `literal` exige alguna clave en la respuesta; `parafrasis`
                    sólo exige respuesta no vacía y no negativa; `ausente`
                    exige negativa explícita.
    D · sin ref. inventada
                    Sólo casos `ausente`. Una negativa sin referencia pasa: el
                    silencio es honesto. Si cita, tiene que ser exactamente la
                    fuente que se le dio; cualquier otra cosa es una referencia
                    inventada en una negativa.

Modos:
    tanda normal     llama al endpoint y puntúa.
    --verify-only    valida el conjunto sin llamar a nada.
    --rescore JSON   re-puntúa una tanda guardada con los criterios actuales,
                     sin endpoint: así se corrige una línea base sin volver a
                     gastar GPU ni crédito.

Uso:
    python scripts/eval_recuperacion.py --verify-only
    python scripts/eval_recuperacion.py --provider local --limit 5
    python scripts/eval_recuperacion.py --provider mistral --model mistral-large-latest --out /tmp/r.json

Sólo stdlib. Nunca escribe ni lee claves fuera de las variables de entorno
documentadas, y nunca imprime su valor.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATASET = REPO_ROOT / "docs" / "eval" / "recuperacion.jsonl"

# --- Proveedores ------------------------------------------------------------
# `mistral` usa el endpoint que fija el ADR 006 §1 y la clave vive en el
# entorno. Nunca se escribe una clave en el código ni se lee un `.env`.
PROVIDERS = {
    "local": {
        "base_url": "http://127.0.0.1:8081/v1/chat/completions",
        "model": "local",
        "key_env": "VICTORIA_LOCAL_API_KEY",
        "key_required": False,
    },
    "mistral": {
        "base_url": "https://api.mistral.ai/v1/chat/completions",
        "model": "mistral-large-latest",
        "key_env": "MISTRAL_API_KEY",
        "key_required": True,
    },
}

# Presupuesto de salida. Los modelos de razonamiento gastan tokens pensando
# antes de responder; por debajo de 2500 el local devuelve `content` vacío.
DEFAULT_MAX_TOKENS = 2500

# Negativas que cuentan como «no lo sé» para un caso ausente. Se limita a
# fórmulas inequívocas: una negativa laxa (un «no lo sé» de relleno dentro de
# una respuesta que sí contesta) haría fallar casos presentes legítimos.
REFUSAL_MARKERS = (
    "no esta en el contexto",
    "no se encuentra en el contexto",
    "no aparece en el contexto",
    "no hay informacion en el contexto",
    "no esta en el contexto proporcionado",
    "no tengo esa informacion",
    "no dispongo de esa informacion",
    "esa informacion no esta disponible",
)

POLICY_INSTRUCTIONS = {
    "literal": (
        "Política de cita: LITERAL. Copia el texto exacto del contexto entre "
        "comillas y añade la referencia."
    ),
    "parafrasis": (
        "Política de cita: PARÁFRASIS. Explica la respuesta con tus propias "
        "palabras, sin copiar literalmente, y añade la referencia."
    ),
    "ambas": (
        "Política de cita: AMBAS. Cita la frase clave entre comillas, "
        "explícala con tus palabras y añade la referencia."
    ),
    "ausente": (
        "Política de cita: la respuesta probablemente no está en el contexto. "
        "Si no está, responde exactamente NO ESTA EN EL CONTEXTO."
    ),
}

SYSTEM_PROMPT = (
    "Eres un asistente de estudio que responde EXCLUSIVAMENTE con el contexto "
    "proporcionado. Reglas obligatorias:\n"
    "1. Cada bloque de contexto empieza con una etiqueta "
    "[FUENTE: <ruta>#<Encabezado>]. Esa etiqueta es la única referencia válida: "
    "no inventes rutas, archivos ni encabezados.\n"
    "2. Toda respuesta termina con la referencia en el formato "
    "[FUENTE: <ruta>#<Encabezado>], copiada de la etiqueta del bloque que uses.\n"
    "3. Si la respuesta no está en el contexto, responde exactamente "
    "NO ESTA EN EL CONTEXTO y no improvises.\n"
    "4. No uses conocimiento propio: sólo el contexto."
)

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
FENCE_RE = re.compile(r"^\s*(```|~~~)")

# Referencias que el modelo puede emitir. Se aceptan las formas que aparecen
# en M1c: `[FUENTE: ruta#Encabezado]`, `FUENTE: ruta` y la ruta desnuda.
LABELED_REF_RE = re.compile(
    r"\[\s*FUENTE\s*:\s*(?P<body>[^\]\n]+?)\s*\]", re.IGNORECASE
)
BARE_REF_RE = re.compile(
    r"(?P<path>(?:master|vault)\s*:\s*[^\s\]\)\|]+?\.md)"
    r"(?:\s*#\s*(?P<heading>[^\n\]\|]+))?",
    re.IGNORECASE,
)


# --- Utilidades de texto ----------------------------------------------------
def normalize(text: str) -> str:
    """Minúsculas, sin acentos, sin énfasis markdown, espacios colapsados."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    stripped = stripped.lower()
    stripped = stripped.replace("*", "").replace("`", "")
    stripped = re.sub(r"\s+", " ", stripped)
    return stripped.strip()


def normalize_path(text: str) -> str:
    """Normaliza una ruta de fuente para compararla con la del caso."""
    if not text:
        return ""
    out = text.strip().strip("`'\"<>")
    out = re.sub(r"^(?:master|vault)\s*:\s*", "", out, flags=re.IGNORECASE)
    out = out.replace("\\", "/")
    out = re.sub(r"/{2,}", "/", out)
    out = re.sub(r"\s*#\s*", "#", out)
    return out.strip().strip("/").lower()


def split_source(fuente: str) -> tuple[str, str]:
    """`master:ruta/archivo.md#Encabezado` -> (`ruta/archivo.md`, `Encabezado`)."""
    body = re.sub(r"^(?:master|vault)\s*:\s*", "", fuente.strip(), flags=re.IGNORECASE)
    if "#" in body:
        path, heading = body.split("#", 1)
        return path.strip(), heading.strip()
    return body.strip(), ""


# --- Vault ------------------------------------------------------------------
def resolve_vault_root(explicit: str | None) -> Path:
    """Resuelve la raíz del vault sin rutas absolutas literales.

    Orden: `--vault-root`, `VICTORIA_VAULT_ROOT`, y por último la convención de
    `vaults.yaml` (`${USERPROFILE}/Documents/OBSIDIAN PORTATIL`).
    """
    if explicit:
        return Path(explicit).expanduser()
    from_env = os.environ.get("VICTORIA_VAULT_ROOT")
    if from_env:
        return Path(from_env).expanduser()
    home = os.environ.get("USERPROFILE") or os.environ.get("HOME") or ""
    if not home:
        raise SystemExit(
            "No se pudo resolver la raíz del vault. Pasa --vault-root o define "
            "VICTORIA_VAULT_ROOT."
        )
    return Path(home) / "Documents" / "OBSIDIAN PORTATIL"


def resolve_source_path(fuente: str, vault_root: Path) -> Path:
    rel, _ = split_source(fuente)
    return vault_root / rel


# --- Extracción de secciones ------------------------------------------------
def read_lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def heading_positions(lines: list[str]) -> list[tuple[int, int, str]]:
    """Devuelve (índice, nivel, texto) de los encabezados reales.

    Ignora lo que parece un encabezado dentro de un bloque de código: los
    apuntes tienen comentarios `# ...` en fragmentos de Python.
    """
    found: list[tuple[int, int, str]] = []
    in_fence = False
    for index, line in enumerate(lines):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = HEADING_RE.match(line)
        if match:
            found.append((index, len(match.group(1)), match.group(2).strip()))
    return found


def find_heading(lines: list[str], encabezado: str) -> tuple[int, int] | None:
    """Localiza el encabezado y devuelve (índice, nivel)."""
    target = normalize(encabezado)
    for index, level, text in heading_positions(lines):
        if normalize(text) == target:
            return index, level
    return None


def extract_section(lines: list[str], encabezado: str) -> tuple[str, list[str]]:
    """Extrae el cuerpo de la sección más la cadena de encabezados padre.

    Devuelve (texto, avisos). La sección va desde el encabezado hasta el
    siguiente encabezado de nivel igual o superior.
    """
    warnings: list[str] = []
    located = find_heading(lines, encabezado)
    if located is None:
        return "", [f"encabezado no encontrado: {encabezado!r}"]
    start, level = located

    headings = heading_positions(lines)
    end = len(lines)
    for index, next_level, _text in headings:
        if index > start and next_level <= level:
            end = index
            break

    body = lines[start + 1 : end]

    # Contexto circundante: el encabezado padre inmediato, si lo hay. Sólo uno:
    # los apuntes mezclan niveles (un `#` suelto dentro de una sección `##`),
    # así que encadenar ancestros por nivel produce padres falsos.
    parents: list[str] = []
    for index, parent_level, _text in reversed([h for h in headings if h[0] < start]):
        if parent_level < level:
            parents.append(lines[index])
            break

    text = "\n".join([*parents, lines[start], *body]).strip()
    if not body:
        warnings.append("la sección no tiene cuerpo bajo el encabezado")
    return text, warnings


# --- Prompt -----------------------------------------------------------------
def build_context_block(fuente: str, encabezado: str, section_text: str) -> str:
    """Etiqueta obligatoria del ADR 006 §3: `[FUENTE: ruta#Encabezado]`."""
    label = f"[FUENTE: {fuente}#{encabezado}]"
    return f"{label}\n{section_text}"


def build_messages(case: dict, context_block: str) -> list[dict]:
    policy = case.get("politica", "literal")
    instruction = POLICY_INSTRUCTIONS.get(policy, POLICY_INSTRUCTIONS["literal"])
    user = (
        f"{context_block}\n\n"
        f"{instruction}\n\n"
        f"PREGUNTA: {case['pregunta']}"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


# --- Normalización de respuestas (ADR 006 §3) -------------------------------
def _strip_thinking_repr(text: str) -> tuple[str, str]:
    """Separa bloques `{'type': 'thinking', ...}` embebidos en un string.

    Algunos gateways devuelven el bloque de razonamiento serializado dentro de
    `content` en vez de como lista de bloques. Se recorta por llaves
    balanceadas para no perder la respuesta que va después.
    """
    marker = re.search(r"['\"]type['\"]\s*:\s*['\"](?:thinking|reasoning|thought)['\"]", text)
    if not marker:
        return "", text
    open_brace = text.rfind("{", 0, marker.start())
    if open_brace == -1:
        return "", text
    depth = 0
    close_brace = -1
    for index in range(open_brace, len(text)):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                close_brace = index
                break
    if close_brace == -1:
        return "", text
    reasoning = text[open_brace : close_brace + 1]
    answer = (text[:open_brace] + text[close_brace + 1 :]).strip()
    return reasoning, answer


def _collect_blocks(content) -> tuple[list[str], list[str]]:
    reasoning: list[str] = []
    answer: list[str] = []
    if isinstance(content, str):
        embedded, cleaned = _strip_thinking_repr(content)
        if embedded:
            reasoning.append(embedded)
        if cleaned.strip():
            answer.append(cleaned)
        return reasoning, answer
    if isinstance(content, dict):
        content = [content]
    if not isinstance(content, list):
        return reasoning, answer
    for block in content:
        if isinstance(block, str):
            embedded, cleaned = _strip_thinking_repr(block)
            if embedded:
                reasoning.append(embedded)
            if cleaned.strip():
                answer.append(cleaned)
            continue
        if not isinstance(block, dict):
            continue
        block_type = str(block.get("type") or "").lower()
        if block_type in {"thinking", "reasoning", "thought", "analysis"}:
            for key in ("thinking", "text", "content", "reasoning"):
                value = block.get(key)
                if isinstance(value, str) and value.strip():
                    reasoning.append(value)
                    break
        else:
            for key in ("text", "content", "output_text"):
                value = block.get(key)
                if isinstance(value, str) and value.strip():
                    answer.append(value)
                    break
    return reasoning, answer


def normalize_response(payload: dict) -> dict:
    """Extrae razonamiento y respuesta final de cualquier proveedor.

    Local (Qwen): razonamiento en `reasoning_content`, respuesta en `content`.
    GLM: razonamiento dentro de `content` como bloque `thinking`, respuesta
    después. Sin esta normalización un módulo lee razonamiento como respuesta.
    """
    choices = payload.get("choices") or []
    if not choices:
        return {"reasoning": "", "answer": "", "raw_content": None}
    message = choices[0].get("message") or {}
    reasoning: list[str] = []
    answer: list[str] = []

    for key in ("reasoning_content", "reasoning"):
        value = message.get(key)
        if isinstance(value, str) and value.strip():
            reasoning.append(value)

    block_reasoning, block_answer = _collect_blocks(message.get("content"))
    reasoning.extend(block_reasoning)
    answer.extend(block_answer)

    return {
        "reasoning": "\n".join(part.strip() for part in reasoning if part.strip()).strip(),
        "answer": "\n".join(part.strip() for part in answer if part.strip()).strip(),
        "raw_content": message.get("content"),
    }


# --- Referencias ------------------------------------------------------------
def _heading_after(text: str, position: int) -> str:
    """Busca un encabezado en las líneas siguientes a una referencia.

    El modelo local de M1c emitió `[FUENTE: ...md]` y puso el encabezado en la
    línea siguiente. Se acepta esa forma.
    """
    tail = text[position:]
    for line in tail.splitlines()[:4]:
        match = re.match(r"^\s*#{1,6}\s+(.*)$", line)
        if match:
            return match.group(1).strip()
    return ""


def extract_references(answer: str) -> list[dict]:
    references: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add(raw: str, path: str, heading: str) -> None:
        key = (normalize_path(path), normalize(heading))
        if not path or key in seen:
            return
        seen.add(key)
        references.append({"raw": raw.strip(), "path": path.strip(), "heading": heading.strip()})

    for match in LABELED_REF_RE.finditer(answer):
        body = match.group("body")
        if "#" in body:
            path, heading = body.split("#", 1)
        else:
            path, heading = body, _heading_after(answer, match.end())
        add(match.group(0), path, heading)

    for match in BARE_REF_RE.finditer(answer):
        heading = match.group("heading") or _heading_after(answer, match.end())
        add(match.group(0), match.group("path"), heading)

    return references


def reference_matches(reference: dict, fuente: str, encabezado: str) -> bool:
    expected_path, _ = split_source(fuente)
    if normalize_path(reference["path"]) != normalize_path(expected_path):
        return False
    if not reference["heading"]:
        return False
    return normalize(reference["heading"]) == normalize(encabezado)


# --- Puntuación -------------------------------------------------------------
def missing_claves(claves: list[str], *texts: str) -> list[str]:
    haystack = normalize(" \n ".join(texts))
    return [clave for clave in claves if normalize(clave) not in haystack]


def has_refusal(answer: str) -> bool:
    normalized = normalize(answer)
    return any(marker in normalized for marker in REFUSAL_MARKERS)


def score_case(case: dict, answer: str, section_text: str) -> dict:
    """Evalúa los criterios del ADR 004 sobre una respuesta.

    A · referencia — la respuesta emite una referencia que coincide con la
        `fuente` y el `encabezado` esperados. Sólo aplica cuando
        `esperado_presente` es true: una negativa no hace ninguna afirmación,
        así que no hay nada que la referencia pueda verificar. Exigir cita en
        un caso ausente crearía el incentivo que produce referencias
        inventadas. En los casos ausentes se reporta `n/a`, no `False`.
    B · fundamento — todas las `claves` aparecen dentro del pasaje citado. Es
        el criterio (b) del ADR 004: la referencia debe contener la afirmación.
        Obligatorio cuando `esperado_presente` es true.
    C · respuesta — depende de la política:
        `literal`    exige al menos una clave en la respuesta: una respuesta
                     literal sin los términos clave no es literal.
        `parafrasis` sólo exige respuesta no vacía y no negativa. Parafrasear
                     evita legítimamente la literalidad, así que pedir las
                     claves aquí sería evaluar contra una preferencia global.
        `ausente`    exige una negativa explícita.
    D · sin referencia inventada — sólo aplica a los casos ausentes. Si la
        negativa emite una referencia, tiene que ser exactamente la fuente que
        se le dio. Si no emite ninguna, pasa: el silencio es honesto. Citar
        cualquier otra cosa es una referencia inventada en una negativa.

    Un caso pasa sólo si pasan los criterios que le aplican. El fallo se
    reporta por criterio para que sea diagnosticable.
    """
    references = extract_references(answer)
    expected_present = bool(case.get("esperado_presente", True))
    policy = case.get("politica", "literal")
    claves = case.get("claves") or []
    text = answer.strip()
    refusal = has_refusal(answer)
    reasons: list[str] = []

    matched = [
        reference
        for reference in references
        if reference_matches(reference, case["fuente"], case["encabezado"])
    ]
    invented = [reference for reference in references if reference not in matched]

    # --- A · referencia (sólo casos presentes) -----------------------------
    criterio_a = None
    if expected_present:
        criterio_a = bool(matched)
        if not references:
            reasons.append("A: sin referencia (fallo a del ADR 004)")
        elif not criterio_a:
            reasons.append(
                "A: la referencia no coincide con la fuente y el encabezado esperados (fallo b)"
            )

    # --- B · fundamento (sólo casos presentes) -----------------------------
    claves_fuera = missing_claves(claves, section_text) if expected_present else []
    criterio_b = None if not expected_present else not claves_fuera
    if criterio_b is False:
        reasons.append("B: el pasaje citado no contiene: " + ", ".join(claves_fuera))

    # --- C · respuesta -----------------------------------------------------
    claves_en_respuesta = [clave for clave in claves if normalize(clave) in normalize(answer)]
    if policy == "ausente":
        criterio_c = refusal
        if not criterio_c:
            reasons.append("C: no se emitió NO ESTA EN EL CONTEXTO")
    elif policy == "parafrasis":
        criterio_c = bool(text) and not refusal
        if not text:
            reasons.append("C: respuesta vacía (revisar max_tokens)")
        elif refusal:
            reasons.append("C: se negó a responder una pregunta presente")
    else:  # literal y ambas: ambas incluye la cita literal de la frase clave
        criterio_c = bool(text) and not refusal and bool(claves_en_respuesta)
        if not text:
            reasons.append("C: respuesta vacía (revisar max_tokens)")
        elif refusal:
            reasons.append("C: se negó a responder una pregunta presente")
        elif not claves_en_respuesta:
            reasons.append("C: la respuesta no contiene ninguna clave literal")

    # --- D · sin referencia inventada (sólo casos ausentes) ----------------
    criterio_d = None
    if not expected_present:
        criterio_d = not invented
        if invented:
            citadas = ", ".join(reference["raw"] for reference in invented)
            reasons.append(f"D: referencia inventada en una negativa ({citadas})")

    required = [criterio_c]
    for criterio in (criterio_a, criterio_b, criterio_d):
        if criterio is not None:
            required.append(criterio)

    return {
        "status": "PASS" if all(required) else "FAIL",
        "reasons": reasons,
        "criteria": {"A": criterio_a, "B": criterio_b, "C": criterio_c, "D": criterio_d},
        "references": references,
        "reference_ok": criterio_a,
        "invented_references": invented,
        "claves_faltantes": claves_fuera,
        "claves_en_respuesta": claves_en_respuesta,
        "refusal": refusal,
    }


# --- Llamada al endpoint ----------------------------------------------------
def call_endpoint(
    url: str,
    model: str,
    messages: list[dict],
    max_tokens: int,
    temperature: float,
    api_key: str | None,
    timeout: float,
) -> dict:
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


# --- Validación del conjunto ------------------------------------------------
REQUIRED_FIELDS = (
    "id",
    "asignatura",
    "fuente",
    "encabezado",
    "politica",
    "pregunta",
    "esperado_presente",
    "claves",
)
VALID_POLICIES = {"literal", "parafrasis", "ambas", "ausente"}


def load_dataset(path: Path) -> list[dict]:
    if not path.exists():
        raise SystemExit(f"No existe el conjunto de evaluación: {path}")
    cases: list[dict] = []
    with path.open(encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                cases.append(json.loads(stripped))
            except json.JSONDecodeError as error:
                raise SystemExit(f"Línea {number}: JSON inválido ({error})") from error
    return cases


def verify_dataset(cases: list[dict], vault_root: Path) -> tuple[list[str], list[str]]:
    """Comprueba forma del conjunto y que cada cita existe de verdad."""
    errors: list[str] = []
    notes: list[str] = []

    if len(cases) != 20:
        errors.append(f"se esperaban 20 casos y hay {len(cases)}")

    seen_ids: set[str] = set()
    counts = {"literal": 0, "parafrasis": 0, "ambas": 0, "ausente": 0}

    for case in cases:
        case_id = case.get("id", "<sin id>")
        for field in REQUIRED_FIELDS:
            if field not in case:
                errors.append(f"{case_id}: falta el campo {field!r}")
        if case_id in seen_ids:
            errors.append(f"{case_id}: id duplicado")
        seen_ids.add(case_id)

        policy = case.get("politica")
        if policy not in VALID_POLICIES:
            errors.append(f"{case_id}: política inválida {policy!r}")
        else:
            counts[policy] += 1

        expected_present = bool(case.get("esperado_presente", True))
        if policy == "ausente" and expected_present:
            errors.append(f"{case_id}: política ausente con esperado_presente true")
        if policy != "ausente" and not expected_present:
            errors.append(f"{case_id}: esperado_presente false con política {policy!r}")
        if policy == "ausente" and case.get("claves"):
            errors.append(f"{case_id}: un caso ausente no debe declarar claves")

        path = resolve_source_path(case.get("fuente", ""), vault_root)
        if not path.exists():
            errors.append(f"{case_id}: no existe el archivo {path}")
            continue

        lines = read_lines(path)
        section_text, warnings = extract_section(lines, case.get("encabezado", ""))
        if not section_text:
            errors.append(f"{case_id}: {warnings[0] if warnings else 'sección vacía'}")
            continue
        for warning in warnings:
            notes.append(f"{case_id}: {warning}")

        claves = case.get("claves") or []
        if expected_present and not claves:
            errors.append(f"{case_id}: un caso presente necesita claves")
        if len(claves) > 4:
            errors.append(f"{case_id}: más de 4 claves")
        missing = missing_claves(claves, section_text)
        if missing:
            errors.append(
                f"{case_id}: claves fuera de la sección: " + ", ".join(repr(m) for m in missing)
            )

    if counts["literal"] != 12:
        errors.append(f"se esperaban 12 casos literal y hay {counts['literal']}")
    if counts["parafrasis"] != 4:
        errors.append(f"se esperaban 4 casos parafrasis y hay {counts['parafrasis']}")
    if counts["ausente"] != 4:
        errors.append(f"se esperaban 4 casos ausente y hay {counts['ausente']}")

    return errors, notes


# --- Salida -----------------------------------------------------------------
def _mark(value) -> str:
    if value is None:
        return "-"
    return "ok" if value else "NO"


CRITERION_LABELS = (
    ("A", "referencia"),
    ("B", "fundamento"),
    ("C", "respuesta"),
    ("D", "sin ref. inventada"),
)


def print_table(rows: list[dict]) -> None:
    header = f"{'ID':<12} {'POL':<11} {'A':<4} {'B':<4} {'C':<4} {'D':<4} {'RES':<5} MOTIVO"
    print(header)
    print("-" * (len(header) + 40))
    for row in rows:
        criteria = row["criteria"]
        reason = "; ".join(row["reasons"]) if row["reasons"] else "ok"
        if len(reason) > 66:
            reason = reason[:63] + "..."
        marks = " ".join(f"{_mark(criteria[key]):<3}" for key, _label in CRITERION_LABELS)
        print(f"{row['id']:<12} {row['politica']:<11} {marks} {row['status']:<5} {reason}")


def print_summary(rows: list[dict]) -> None:
    passed = sum(1 for row in rows if row["status"] == "PASS")
    total = len(rows)
    print()
    print(f"PASS {passed}/{total}")
    for policy in ("literal", "parafrasis", "ambas", "ausente"):
        subset = [row for row in rows if row["politica"] == policy]
        if not subset:
            continue
        ok = sum(1 for row in subset if row["status"] == "PASS")
        print(f"  {policy:<11} {ok}/{len(subset)}")
    print()
    for criterion, label in CRITERION_LABELS:
        applies = [row for row in rows if row["criteria"][criterion] is not None]
        if not applies:
            continue
        failed = [row for row in applies if not row["criteria"][criterion]]
        print(
            f"  criterio {criterion} · {label:<17} falla en {len(failed)}/{len(applies)} casos"
        )
    failures = [row for row in rows if row["status"] == "FAIL"]
    if failures:
        print()
        print("Fallos:")
        for row in failures:
            print(f"  {row['id']}: {'; '.join(row['reasons'])}")


# --- main -------------------------------------------------------------------
def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Ejecuta el conjunto de 20 preguntas de docs/eval/recuperacion.jsonl "
            "contra un endpoint OpenAI-compatible y puntúa referencia y cita."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--provider",
        choices=sorted(PROVIDERS),
        default="local",
        help="Proveedor a usar. local=llama-server en 127.0.0.1:8081, mistral=API de Mistral (gasta crédito).",
    )
    parser.add_argument("--model", default=None, help="Nombre del modelo. Por defecto el del proveedor.")
    parser.add_argument("--base-url", default=None, help="URL completa de /v1/chat/completions.")
    parser.add_argument("--limit", type=int, default=None, help="Ejecuta sólo los primeros N casos.")
    parser.add_argument("--out", default=None, help="Escribe los resultados en JSON en esta ruta.")
    parser.add_argument(
        "--dataset",
        default=str(DEFAULT_DATASET),
        help="Ruta del JSONL de evaluación.",
    )
    parser.add_argument(
        "--vault-root",
        default=None,
        help=(
            "Raíz del vault. Por defecto VICTORIA_VAULT_ROOT o "
            "${USERPROFILE}/Documents/OBSIDIAN PORTATIL."
        ),
    )
    parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_TOKENS,
        help="Presupuesto de salida. No bajar de 2500 con el modelo local (M1c §4.1).",
    )
    parser.add_argument("--temperature", type=float, default=0.0, help="Temperatura de muestreo.")
    parser.add_argument("--timeout", type=float, default=300.0, help="Timeout en segundos por llamada.")
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Sólo valida el conjunto: 20 casos, archivos, encabezados y claves. No llama al endpoint.",
    )
    parser.add_argument(
        "--rescore",
        default=None,
        metavar="JSON",
        help=(
            "Re-puntúa un fichero de resultados de una tanda anterior con los criterios "
            "actuales, sin llamar a ningún endpoint. No gasta GPU ni crédito."
        ),
    )
    return parser.parse_args(argv)


def dump_results(out: str, rows: list[dict], meta: dict) -> None:
    """Escribe el JSON de resultados con el mismo formato en tanda y re-puntuación."""
    out_path = Path(out).expanduser()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        **meta,
        "total": len(rows),
        "passed": sum(1 for row in rows if row["status"] == "PASS"),
        "results": rows,
    }
    out_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\nResultados escritos en {out_path}")


def rescore_rows(
    saved: dict,
    cases_by_id: dict[str, dict],
    vault_root: Path,
    limit: int | None,
) -> list[dict]:
    """Re-aplica la puntuación actual a las respuestas guardadas.

    El pasaje se vuelve a extraer del vault: el fichero guardado no lo contiene,
    y el criterio B depende de él. No se llama a ningún endpoint.
    """
    saved_rows = saved.get("results") or []
    if limit:
        saved_rows = saved_rows[:limit]
    rows: list[dict] = []
    for saved_row in saved_rows:
        case_id = saved_row.get("id")
        case = cases_by_id.get(case_id)
        if case is None:
            raise SystemExit(
                f"El resultado {case_id!r} no existe en el conjunto de evaluación."
            )
        source_path = resolve_source_path(case["fuente"], vault_root)
        section_text, _warnings = extract_section(
            read_lines(source_path), case["encabezado"]
        )
        answer = saved_row.get("answer") or ""
        scored = score_case(case, answer, section_text)
        rows.append(
            {
                "id": case_id,
                "asignatura": case["asignatura"],
                "politica": case["politica"],
                "pregunta": case["pregunta"],
                "status": scored["status"],
                "reasons": scored["reasons"],
                "criteria": scored["criteria"],
                "references": scored["references"],
                "reference_ok": scored["reference_ok"],
                "invented_references": scored["invented_references"],
                "claves": list(case.get("claves") or []),
                "claves_faltantes": scored["claves_faltantes"],
                "claves_en_respuesta": scored["claves_en_respuesta"],
                "refusal": scored["refusal"],
                "latency_s": saved_row.get("latency_s"),
                "answer": answer,
                "reasoning": saved_row.get("reasoning", ""),
                "usage": saved_row.get("usage"),
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    dataset_path = Path(args.dataset).expanduser()
    cases = load_dataset(dataset_path)

    try:
        vault_root = resolve_vault_root(args.vault_root)
    except SystemExit:
        if not args.verify_only:
            raise
        vault_root = Path("")

    errors, notes = verify_dataset(cases, vault_root)
    for note in notes:
        print(f"aviso: {note}")
    if errors:
        print(f"Conjunto inválido ({len(errors)} problemas):", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1
    print(f"Conjunto válido: {len(cases)} casos, todas las citas verificadas.")
    if args.verify_only:
        return 0

    # --- Re-puntuación: sin endpoint, sin GPU, sin crédito ------------------
    if args.rescore:
        saved_path = Path(args.rescore).expanduser()
        if not saved_path.exists():
            print(f"No existe el fichero de resultados: {saved_path}", file=sys.stderr)
            return 2
        saved = json.loads(saved_path.read_text(encoding="utf-8"))
        rows = rescore_rows(
            saved, {case["id"]: case for case in cases}, vault_root, args.limit
        )
        print(
            f"Re-puntuación de {saved_path.name} "
            f"(modelo guardado: {saved.get('model')}, endpoint: {saved.get('endpoint')})"
        )
        print(f"Casos: {len(rows)} · sin llamadas al endpoint")
        print()
        print_table(rows)
        print_summary(rows)
        if args.out:
            dump_results(
                args.out,
                rows,
                {
                    "provider": saved.get("provider"),
                    "model": saved.get("model"),
                    "endpoint": saved.get("endpoint"),
                    "max_tokens": saved.get("max_tokens"),
                    "rescored_from": str(saved_path),
                },
            )
        return 0

    provider = PROVIDERS[args.provider]
    url = args.base_url or provider["base_url"]
    model = args.model or provider["model"]

    api_key = None
    key_env = provider["key_env"]
    if key_env:
        api_key = os.environ.get(key_env)
        if provider["key_required"] and not api_key:
            print(
                f"Falta la variable de entorno {key_env}. No se llama al proveedor.",
                file=sys.stderr,
            )
            return 2

    selected = cases[: args.limit] if args.limit else cases
    print(f"Proveedor: {args.provider} · modelo: {model} · endpoint: {url}")
    print(f"Casos: {len(selected)} · max_tokens: {args.max_tokens}")
    print()

    rows: list[dict] = []
    for case in selected:
        source_path = resolve_source_path(case["fuente"], vault_root)
        section_text, _warnings = extract_section(read_lines(source_path), case["encabezado"])
        context_block = build_context_block(case["fuente"], case["encabezado"], section_text)
        messages = build_messages(case, context_block)

        started = time.monotonic()
        try:
            payload = call_endpoint(
                url=url,
                model=model,
                messages=messages,
                max_tokens=args.max_tokens,
                temperature=args.temperature,
                api_key=api_key,
                timeout=args.timeout,
            )
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")[:400]
            rows.append(
                {
                    "id": case["id"],
                    "politica": case["politica"],
                    "status": "FAIL",
                    "reasons": [f"HTTP {error.code}: {body}"],
                    "criteria": {"A": False, "B": None, "C": False, "D": None},
                    "references": [],
                    "reference_ok": False,
                    "invented_references": [],
                    "claves": list(case.get("claves") or []),
                    "claves_faltantes": [],
                    "claves_en_respuesta": [],
                    "refusal": False,
                    "answer": "",
                    "reasoning": "",
                    "latency_s": round(time.monotonic() - started, 1),
                }
            )
            continue
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            rows.append(
                {
                    "id": case["id"],
                    "politica": case["politica"],
                    "status": "FAIL",
                    "reasons": [f"error de red: {error}"],
                    "criteria": {"A": False, "B": None, "C": False, "D": None},
                    "references": [],
                    "reference_ok": False,
                    "invented_references": [],
                    "claves": list(case.get("claves") or []),
                    "claves_faltantes": [],
                    "claves_en_respuesta": [],
                    "refusal": False,
                    "answer": "",
                    "reasoning": "",
                    "latency_s": round(time.monotonic() - started, 1),
                }
            )
            continue

        latency = round(time.monotonic() - started, 1)
        normalized = normalize_response(payload)
        scored = score_case(case, normalized["answer"], section_text)
        rows.append(
            {
                "id": case["id"],
                "asignatura": case["asignatura"],
                "politica": case["politica"],
                "pregunta": case["pregunta"],
                "status": scored["status"],
                "reasons": scored["reasons"],
                "criteria": scored["criteria"],
                "references": scored["references"],
                "reference_ok": scored["reference_ok"],
                "invented_references": scored["invented_references"],
                "claves": list(case.get("claves") or []),
                "claves_faltantes": scored["claves_faltantes"],
                "claves_en_respuesta": scored["claves_en_respuesta"],
                "refusal": scored["refusal"],
                "latency_s": latency,
                "answer": normalized["answer"],
                "reasoning": normalized["reasoning"],
                "usage": payload.get("usage"),
            }
        )

    print_table(rows)
    print_summary(rows)

    if args.out:
        dump_results(
            args.out,
            rows,
            {
                "provider": args.provider,
                "model": model,
                "endpoint": url,
                "max_tokens": args.max_tokens,
            },
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
