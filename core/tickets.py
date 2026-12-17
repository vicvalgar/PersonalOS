"""Extractor OCR local y cálculo exacto de reparto por ítems para tickets.

Diseñado para correr 100 % en local (sin modelos VL pesados ni nube) usando
`tesseract` como proceso separado y aritmética exacta en céntimos (`core.money`).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path
from typing import Any, Callable, Sequence

from core.money import a_centimos, formatear, repartir_igual

_IGNORA_LINEA = (
    "total",
    "subtotal",
    "sub total",
    "base imponible",
    "iva",
    "i.v.a",
    "cambio",
    "efectivo",
    "tarjeta",
    "visa",
    "mastercard",
    "gracias",
    "nif",
    "cif",
    "telefono",
    "teléfono",
    "fecha",
    "hora",
    "mesa",
    "camarero",
    "atendido",
    "factura",
    "ticket",
    "simplic",
    "importe",
)

_RE_PRECIO = re.compile(r"(?<!\d)(\d{1,5}[.,]\d{2})(?:\s*(?:€|EUR))?", re.IGNORECASE)
_RE_CANTIDAD_PREFIJO = re.compile(r"^\s*(\d{1,3})\s*(?:x|X|\*)?\s+(.+)$")
_RE_TOTAL_LINEA = re.compile(
    r"\b(?:total(?:\s+a\s+pagar)?|importe\s+total)\b.*?(\d{1,5}[.,]\d{2})",
    re.IGNORECASE,
)


def _norm(texto: str) -> str:
    norm = unicodedata.normalize("NFKD", str(texto or "").strip())
    sin_tildes = "".join(c for c in norm if not unicodedata.combining(c))
    return " ".join(sin_tildes.split()).lower()


def localizar_tesseract() -> str | None:
    """Busca el binario `tesseract` en PATH o rutas habituales de Linux/Termux."""
    hallado = shutil.which("tesseract")
    if hallado:
        return hallado
    for candidato in (
        "/data/data/com.termux/files/usr/bin/tesseract",
        "/usr/bin/tesseract",
        "/usr/local/bin/tesseract",
    ):
        if Path(candidato).is_file():
            return candidato
    return None


def extraer_texto_ocr(
    ruta_imagen: str | Path,
    *,
    idioma: str = "spa+eng",
    ejecutar: Callable[..., subprocess.CompletedProcess] | None = None,
) -> dict[str, Any]:
    """Extrae texto plano de una imagen de ticket usando `tesseract` local."""
    ruta = Path(ruta_imagen)
    if not ruta.is_file():
        return {"ok": False, "error": f"la imagen no existe: {ruta}"}

    binario = localizar_tesseract()
    if not binario:
        return {
            "ok": False,
            "necesita_instalacion": True,
            "error": (
                "tesseract no está instalado en este equipo "
                "(en Termux: pkg install tesseract; en Ubuntu/Debian: apt install tesseract-ocr tesseract-ocr-spa)"
            ),
        }

    runner = ejecutar or subprocess.run
    idiomas_a_probar = [idioma]
    if idioma != "eng":
        idiomas_a_probar.append("eng")

    ultimo_error = ""
    for lang in idiomas_a_probar:
        cmd = [binario, str(ruta), "stdout", "-l", lang, "--psm", "6"]
        try:
            proc = runner(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
        except Exception as err:  # noqa: BLE001
            return {"ok": False, "error": f"falló al ejecutar tesseract: {err}"}

        if proc.returncode == 0:
            texto = (proc.stdout or "").strip()
            if not texto:
                return {"ok": False, "error": "tesseract no detectó texto legible en la imagen"}
            return {"ok": True, "texto": texto, "idioma": lang}
        ultimo_error = (proc.stderr or proc.stdout or "").strip()

    return {"ok": False, "error": f"tesseract devolvió error: {ultimo_error or 'desconocido'}"}


def _es_linea_resumen(linea_norm: str) -> bool:
    if any(linea_norm.startswith(p) for p in _IGNORA_LINEA):
        return True
    if any(f" {p} " in f" {linea_norm} " for p in ("subtotal", "base imponible", "cambio", "efectivo", "tarjeta")):
        return True
    if re.search(r"\btotal\b", linea_norm):
        return True
    return False


def parsear_ticket(texto_ocr: str) -> dict[str, Any]:
    """Convierte texto OCR de un ticket en ítems con cantidad e importe en céntimos."""
    items: list[dict[str, Any]] = []
    total_detectado: int | None = None

    for raw_linea in (texto_ocr or "").splitlines():
        linea = " ".join(raw_linea.split())
        if not linea:
            continue

        m_tot = _RE_TOTAL_LINEA.search(linea)
        if m_tot and "subtotal" not in _norm(linea):
            try:
                total_detectado = a_centimos(m_tot.group(1))
            except Exception:
                pass
            continue

        linea_norm = _norm(linea)
        if _es_linea_resumen(linea_norm):
            continue

        precios = list(_RE_PRECIO.finditer(linea))
        if not precios:
            continue

        ultimo_precio = precios[-1]
        try:
            importe_total = a_centimos(ultimo_precio.group(1))
        except Exception:
            continue
        if importe_total <= 0:
            continue

        primer_precio = precios[0]
        cabeza = linea[: primer_precio.start()].strip(" .:-*")
        if not cabeza or not re.search(r"[a-zA-ZáéíóúñÁÉÍÓÚÑ]", cabeza):
            continue

        cantidad = 1
        concepto = cabeza
        m_cant = _RE_CANTIDAD_PREFIJO.match(cabeza)
        if m_cant:
            posible_cant = int(m_cant.group(1))
            resto_concepto = m_cant.group(2).strip()
            if 1 <= posible_cant <= 99 and re.search(r"[a-zA-ZáéíóúñÁÉÍÓÚÑ]", resto_concepto):
                cantidad = posible_cant
                concepto = resto_concepto

        unitario = None
        if len(precios) >= 2:
            try:
                unitario = a_centimos(precios[-2].group(1))
            except Exception:
                unitario = None
        if unitario is None:
            unitario = importe_total // cantidad

        items.append({
            "indice": len(items) + 1,
            "cantidad": cantidad,
            "concepto": concepto,
            "unitario_centimos": unitario,
            "importe_centimos": importe_total,
        })

    suma_items = sum(i["importe_centimos"] for i in items)
    cuadra = None if total_detectado is None else (suma_items == total_detectado)
    return {
        "ok": bool(items),
        "items": items,
        "suma_items_centimos": suma_items,
        "total_detectado_centimos": total_detectado,
        "cuadra_total": cuadra,
    }


def _buscar_item_pendiente(
    estado_items: list[dict[str, Any]],
    *,
    item_idx: int | None = None,
    concepto: str = "",
) -> dict[str, Any] | None:
    if item_idx is not None:
        for it in estado_items:
            if it["indice"] == item_idx and it["disponibles"] > 0:
                return it
        return None
    q = _norm(concepto)
    if not q:
        return None
    for it in estado_items:
        if it["disponibles"] > 0 and q in _norm(it["concepto"]):
            return it
    return None


def calcular_reparto_ticket(
    items: Sequence[dict[str, Any]],
    asignaciones: Sequence[dict[str, Any]],
    *,
    resto_entre: Sequence[str] = (),
) -> dict[str, Any]:
    """Reparte ítems de ticket por persona con exactitud al céntimo (`repartir_igual`).

    Cada asignación admite:
    - `persona`: nombre del miembro
    - `item_idx` (1-based) o `concepto` (subcadena sin tildes)
    - `cantidad` (opcional; si se omite, asigna todas las unidades disponibles de ese ítem)
    """
    if not items:
        return {"ok": False, "error": "no hay ítems en el ticket"}

    estado_items = []
    for it in items:
        cant = max(1, int(it["cantidad"]))
        unidades = repartir_igual(int(it["importe_centimos"]), cant)
        estado_items.append({
            "indice": int(it["indice"]),
            "concepto": str(it["concepto"]),
            "cantidad": cant,
            "importe_centimos": int(it["importe_centimos"]),
            "unidades_centimos": unidades,
            "consumidas": 0,
            "disponibles": cant,
        })

    partes: dict[str, int] = {}
    desglose: dict[str, list[str]] = {}
    errores: list[str] = []

    for asig in asignaciones:
        persona = str(asig.get("persona") or "").strip()
        if not persona:
            errores.append("asignación sin nombre de persona")
            continue
        item = _buscar_item_pendiente(
            estado_items,
            item_idx=asig.get("item_idx"),
            concepto=str(asig.get("concepto") or ""),
        )
        if item is None:
            ref = asig.get("item_idx") or asig.get("concepto") or "?"
            errores.append(f"no quedan unidades disponibles para {ref!r}")
            continue

        cant_pedida = asig.get("cantidad")
        cant_tomar = item["disponibles"] if cant_pedida in (None, "", 0) else int(cant_pedida)
        if cant_tomar <= 0:
            errores.append(f"cantidad no válida para {persona}: {cant_pedida}")
            continue
        if cant_tomar > item["disponibles"]:
            errores.append(
                f"{persona} pide {cant_tomar} de {item['concepto']!r} pero solo quedan {item['disponibles']}"
            )
            continue

        inicio = item["consumidas"]
        fin = inicio + cant_tomar
        trozo = sum(item["unidades_centimos"][inicio:fin])
        item["consumidas"] = fin
        item["disponibles"] -= cant_tomar
        partes[persona] = partes.get(persona, 0) + trozo
        desglose.setdefault(persona, []).append(
            f"{cant_tomar}× {item['concepto']} ({formatear(trozo)})"
        )

    if errores:
        return {"ok": False, "error": "; ".join(errores), "errores": errores}

    sin_asignar = []
    sobrante_centimos = 0
    for it in estado_items:
        if it["disponibles"] > 0:
            importe_rest = sum(it["unidades_centimos"][it["consumidas"]:])
            sobrante_centimos += importe_rest
            sin_asignar.append({
                "indice": it["indice"],
                "concepto": it["concepto"],
                "unidades_restantes": it["disponibles"],
                "importe_centimos": importe_rest,
            })

    resto_limpio = [str(p).strip() for p in resto_entre if str(p).strip()]
    if sobrante_centimos > 0 and resto_limpio:
        trozos = repartir_igual(sobrante_centimos, len(resto_limpio))
        for persona, trozo in zip(resto_limpio, trozos, strict=True):
            partes[persona] = partes.get(persona, 0) + trozo
            desglose.setdefault(persona, []).append(
                f"resto común ({formatear(trozo)})"
            )
        sin_asignar = []
        sobrante_centimos = 0

    total_asignado = sum(partes.values())
    return {
        "ok": True,
        "partes_centimos": partes,
        "partes_eur": {k: f"{v / 100:.2f}" for k, v in partes.items()},
        "total_asignado_centimos": total_asignado,
        "sin_asignar": sin_asignar,
        "sobrante_centimos": sobrante_centimos,
        "desglose": desglose,
    }


def parsear_asignaciones_texto(espec: str) -> list[dict[str, Any]]:
    """Convierte `'Abraham:2:cerveza;Víctor:3:cerveza;Alba::ensaladilla'` en asignaciones."""
    salida: list[dict[str, Any]] = []
    for bloque in (espec or "").split(";"):
        trozo = bloque.strip()
        if not trozo:
            continue
        partes = [p.strip() for p in trozo.split(":", 2)]
        if len(partes) < 2:
            continue
        if len(partes) == 2:
            persona, concepto = partes
            cant = None
        else:
            persona, cant_raw, concepto = partes
            cant = int(cant_raw) if cant_raw.isdigit() else None
        entrada: dict[str, Any] = {"persona": persona, "cantidad": cant}
        if concepto.isdigit():
            entrada["item_idx"] = int(concepto)
        else:
            entrada["concepto"] = concepto
        salida.append(entrada)
    return salida
