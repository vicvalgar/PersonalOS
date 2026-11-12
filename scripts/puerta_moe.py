"""Puerta del tutor: ¿el MoE local sirve para leer un texto entero?

No es un test: es una medición. Devuelve los dos números que deciden el diseño
del tutor —cuánto tarda en tragarse un texto largo (prefill) y a qué velocidad
escribe (generación)— contra el servidor que ya está levantado en el 8080.

No levanta el servidor: si no está, lo dice y se va. Levantar 22 GB de modelo es
una decisión del usuario, no un efecto colateral de medir.
"""

import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8080"
RAIZ = Path(__file__).resolve().parents[1]
OBJETIVO_CARACTERES = 120_000  # ~30k tokens en castellano


def pedir(ruta: str, datos: dict) -> dict:
    peticion = urllib.request.Request(
        BASE + ruta,
        data=json.dumps(datos).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(peticion, timeout=1800) as respuesta:
        return json.load(respuesta)


def texto_largo() -> str:
    """Relleno con prosa real del repo: la velocidad no depende del contenido."""
    trozos = [f.read_text(encoding="utf-8") for f in sorted((RAIZ / "odd" / "tasks").glob("*.md"))]
    base = "\n\n".join(trozos)
    if not base.strip():
        raise SystemExit("no hay texto del que sacar el relleno")
    repeticiones = OBJETIVO_CARACTERES // len(base) + 1
    return (base * repeticiones)[:OBJETIVO_CARACTERES]


def main() -> int:
    try:
        with urllib.request.urlopen(BASE + "/health", timeout=5) as respuesta:
            if respuesta.status != 200:
                print(f"el servidor responde {respuesta.status}")
                return 1
    except (urllib.error.URLError, OSError):
        print("el MoE no está levantado en el 8080. Levantalo con start-qwen.bat.")
        return 1

    print("== generación: prompt corto, 256 tokens ==", flush=True)
    respuesta = pedir(
        "/completion",
        {
            "prompt": "Explica en castellano, en tres frases, qué es un modelo MoE.",
            "n_predict": 256,
            "temperature": 0,
            "cache_prompt": False,
        },
    )
    generacion = respuesta["timings"]
    print(f"  escritos {generacion['predicted_n']} tokens en {generacion['predicted_ms'] / 1000:.2f} s")
    print(f"  {generacion['predicted_per_second']:.2f} tokens/s", flush=True)

    print(f"== prefill: texto de ~{OBJETIVO_CARACTERES // 1000}k caracteres ==", flush=True)
    respuesta = pedir(
        "/completion",
        {
            "prompt": texto_largo() + "\n\nResume lo anterior en una frase.",
            "n_predict": 16,
            "temperature": 0,
            "cache_prompt": False,
        },
    )
    prefill = respuesta["timings"]
    print(f"  leídos {prefill['prompt_n']} tokens en {prefill['prompt_ms'] / 1000:.2f} s")
    print(f"  {prefill['prompt_per_second']:.2f} tokens/s de prefill")

    print()
    print("== qué significa para el tutor ==")
    minutos = prefill["prompt_ms"] / 1000 / 60
    print(f"  un texto de {prefill['prompt_n']} tokens tarda {minutos:.1f} min en entrar")
    if prefill["prompt_ms"] > 120_000:
        print("  por encima de 2 min: hay que trocear por secciones y cachear")
    else:
        print("  entra en menos de 2 min: el tutor puede ser de una sola pasada")
    return 0


if __name__ == "__main__":
    sys.exit(main())
