#!/usr/bin/env python3
"""Crítica de diseño del tablero «consejo por posición», pedida a Mistral.

Script de un solo uso. Hace, en este orden:

1. Sanea en memoria ``design/consejo-posiciones/01-por-veredicto.html``:
   sustituye nombres y tickers reales por equivalentes inventados, y todos los
   ISIN por ``XX000000000N``. Aborta con ``assert`` si sobrevive algún dato real.
2. Escribe el HTML saneado en ``data/_critica_tablero.html`` y lo renderiza a
   ``data/_critica_tablero.png`` con Chrome headless (o Edge si Chrome falla).
3. Pide a un modelo de visión de Mistral una crítica de diseño del PNG.
4. Imprime la crítica completa y el uso de tokens por stdout.

Nunca imprime la clave de API ni el contenido de ``.env``. El HTML temporal se
borra siempre; el PNG se conserva.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

import requests  # noqa: E402
import yaml  # noqa: E402

from core.config import cargar_env  # noqa: E402

ORIGEN = RAIZ / "design" / "consejo-posiciones" / "01-por-veredicto.html"
HTML_TEMPORAL = RAIZ / "data" / "_critica_tablero.html"
PNG = RAIZ / "data" / "_critica_tablero.png"
PROVIDERS = RAIZ / "providers.yaml"

CHROME = Path("C:/Program Files/Google/Chrome/Application/chrome.exe")
EDGE = Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")

URL_API = "https://api.mistral.ai/v1/chat/completions"
MODELO = "mistral-large-latest"
TIMEOUT_API = 180
TAMANO_MINIMO_PNG = 20 * 1024

# Tabla de saneado: original -> sustituto inventado, misma longitud aproximada.
SUSTITUCIONES: list[tuple[str, str]] = [
    ("ServiceNow", "Northwind"),
    ("NOW", "NWD"),
    ("NVIDIA", "Vertexa"),
    ("NVDA", "VTX"),
    ("Alphabet", "Meridiana"),
    ("GOOGL", "MRD"),
    ("ASP Isotopes", "Caldera"),
    ("ASPI", "CLD"),
    ("Fly", "Orbital"),
    ("FLY", "ORB"),
    ("PulteGroup", "Harbora"),
    ("PHM", "HRB"),
    ("Palantir", "Paladio"),
    ("PLTR", "PLD"),
    ("Apple", "Manzana"),
    ("AAPL", "MNZ"),
    ("Chevron", "Petronova"),
    ("CVX", "PTN"),
    ("Lithium Americas", "Litio Andino"),
    ("LAC", "LTA"),
    ("Lockheed Martin", "Aeroestelar"),
    ("LMT", "AER"),
    ("Redwire", "Cableducto"),
    ("RDW", "CBD"),
    ("Rocket Lab", "Cohete Sur"),
    ("RKLB", "CHS"),
    ("SI=F", "SF=F"),
    ("PL=F", "PF=F"),
    ("Revolut Robo-advisor", "Robo-advisor A"),
    ("MyInvestor Cartera Automatizada", "Cartera automatizada B"),
]

# ISIN: dos letras de país (ES, IE, LU, NO) y diez caracteres alfanuméricos.
PATRON_ISIN = re.compile(r"\b(?:ES|IE|LU|NO)[A-Z0-9]{10}\b")

PROMPT = """Eres director de diseño de producto. Te paso la captura de una pantalla de una app de finanzas personal, en castellano. Es una lista de posiciones de una cartera con un veredicto por posición (vender / comprar / mantener / sin analizar).

Critícala con dureza y concreción. No elogios genéricos, no resúmenes amables.

Responde exactamente con estas secciones:

1. QUÉ VE PRIMERO EL OJO. En orden, los tres elementos que captan la atención antes de leer nada, y si ese orden es el correcto para la tarea.
2. LOS CINCO PROBLEMAS MÁS GRAVES, ordenados por impacto. Para cada uno: qué está mal, por qué duele, y la corrección concreta (valores, no adjetivos).
3. JERARQUÍA Y TIPOGRAFÍA. Tamaños, pesos, alineación, qué compite con qué.
4. COLOR. Si el color significa algo o solo decora. Si los dos tonos del veredicto se distinguen. Si algo se apoya solo en color.
5. DENSIDAD Y ESPACIADO. Qué sobra, qué falta, dónde respira mal.
6. QUÉ FUNCIONA Y NO HAY QUE TOCAR. Breve, máximo tres puntos.

No inventes elementos que no estén en la imagen. Si algo no se distingue, dilo."""


def sanear(html: str) -> tuple[str, list[str]]:
    """Devuelve el HTML saneado y la lista de ISIN reales encontrados."""
    saneado = html
    for original, sustituto in SUSTITUCIONES:
        saneado = saneado.replace(original, sustituto)

    isines = list(dict.fromkeys(PATRON_ISIN.findall(html)))

    def _sustituir_isin(m: re.Match[str]) -> str:
        return f"XX{isines.index(m.group(0)) + 1:010d}"

    saneado = PATRON_ISIN.sub(_sustituir_isin, saneado)
    return saneado, isines


def comprobar_saneado(saneado: str, isines: list[str]) -> None:
    """Aborta si queda algún dato real en el HTML saneado."""
    restos = [original for original, _ in SUSTITUCIONES if original in saneado]
    assert not restos, f"quedan cadenas reales en el HTML saneado: {restos}"
    isines_restantes = [isin for isin in isines if isin in saneado]
    assert not isines_restantes, f"quedan ISIN reales: {isines_restantes}"
    assert not PATRON_ISIN.search(saneado), "queda algún patrón de ISIN real"


def url_fichero(ruta: Path) -> str:
    return "file:///" + ruta.as_posix()


def renderizar_png() -> None:
    """Renderiza el HTML temporal a PNG con Chrome headless; Edge si falla."""
    if PNG.exists():
        PNG.unlink()

    candidatos: list[tuple[Path, str]] = []
    for motor in (CHROME, EDGE):
        if motor.is_file():
            candidatos.append((motor, "--headless=new"))
            candidatos.append((motor, "--headless"))
    assert candidatos, "no hay Chrome ni Edge instalados"

    for motor, modo in candidatos:
        orden = [
            str(motor),
            modo,
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            "--window-size=1440,2000",
            f"--screenshot={PNG.as_posix()}",
            url_fichero(HTML_TEMPORAL),
        ]
        print(f"[render] {motor.name} {modo}", file=sys.stderr)
        try:
            subprocess.run(orden, check=False, timeout=120,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"[render] fallo al lanzar {motor.name}: {exc}", file=sys.stderr)
            continue
        if PNG.is_file() and PNG.stat().st_size > TAMANO_MINIMO_PNG:
            print(f"[render] PNG {PNG.stat().st_size} bytes", file=sys.stderr)
            return

    raise SystemExit("no se pudo renderizar el PNG (ni Chrome ni Edge)")


def clave_mistral() -> str:
    """Carga el .env con el mecanismo del proyecto y devuelve la clave."""
    cargar_env()
    nombre = "MISTRAL_API_KEY"
    try:
        datos = yaml.safe_load(PROVIDERS.read_text(encoding="utf-8")) or {}
        for proveedor in datos.get("proveedores", []) or []:
            if proveedor.get("nombre") == "mistral" and proveedor.get("clave_env"):
                nombre = str(proveedor["clave_env"])
                break
    except (OSError, yaml.YAMLError) as exc:
        print(f"[api] no se pudo leer providers.yaml: {exc}", file=sys.stderr)

    clave = os.environ.get(nombre) or os.environ.get("MISTRAL_API_KEY")
    if not clave:
        raise SystemExit(f"falta la variable de entorno {nombre} en el .env")
    return clave


def pedir_critica(clave: str) -> dict:
    """Llama a Mistral con el PNG en base64. Reintenta como mucho una vez."""
    b64 = base64.b64encode(PNG.read_bytes()).decode("ascii")
    cuerpo = {
        "model": MODELO,
        "temperature": 0.2,
        "max_tokens": 2000,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT},
                    {
                        "type": "image_url",
                        "image_url": f"data:image/png;base64,{b64}",
                    },
                ],
            }
        ],
    }
    cabeceras = {
        "Authorization": f"Bearer {clave}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    ultimo_error = ""
    for intento in (1, 2):
        print(f"[api] intento {intento}", file=sys.stderr)
        try:
            respuesta = requests.post(
                URL_API, headers=cabeceras, json=cuerpo, timeout=TIMEOUT_API
            )
        except requests.RequestException as exc:
            ultimo_error = f"error de red: {exc}"
            print(f"[api] {ultimo_error}", file=sys.stderr)
            time.sleep(2)
            continue

        if respuesta.status_code == 200:
            return respuesta.json()

        ultimo_error = f"HTTP {respuesta.status_code}: {respuesta.text[:2000]}"
        print(f"[api] {ultimo_error}", file=sys.stderr)
        if respuesta.status_code in (400, 401, 403, 404, 422):
            break
        time.sleep(2)

    raise SystemExit(f"la API falló: {ultimo_error}")


def main() -> int:
    # La consola de Windows usa cp1252 por defecto y la crítica trae flechas y
    # otros signos: forzamos UTF-8 para poder imprimirla entera.
    for flujo in (sys.stdout, sys.stderr):
        if hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")

    html = ORIGEN.read_text(encoding="utf-8")
    saneado, isines = sanear(html)
    comprobar_saneado(saneado, isines)
    print(
        f"[saneado] OK: {len(SUSTITUCIONES)} cadenas y {len(isines)} ISIN sustituidos",
        file=sys.stderr,
    )

    HTML_TEMPORAL.parent.mkdir(parents=True, exist_ok=True)
    HTML_TEMPORAL.write_text(saneado, encoding="utf-8")
    try:
        renderizar_png()
    finally:
        if HTML_TEMPORAL.exists():
            HTML_TEMPORAL.unlink()

    clave = clave_mistral()
    datos = pedir_critica(clave)

    criticas = datos.get("choices") or []
    if not criticas:
        raise SystemExit(f"respuesta sin choices: {json.dumps(datos)[:2000]}")
    texto = (criticas[0].get("message") or {}).get("content", "")
    if isinstance(texto, list):
        texto = "\n".join(
            parte.get("text", "") for parte in texto if isinstance(parte, dict)
        )

    print("=" * 72)
    print(texto)
    print("=" * 72)
    print(f"uso de tokens: {json.dumps(datos.get('usage', {}), ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
