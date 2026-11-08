"""Variantes de la voz dora: velocidad y prosa real.

La frase de la puerta era artificial («si no, borramos el módulo»). Buena parte
de la sensación robótica puede ser el texto, no el motor. Acá se compara la
misma voz a cuatro velocidades y con un párrafo de prosa que el usuario conoce.
"""

import time
import wave
from pathlib import Path

import numpy as np
from kokoro_onnx import Kokoro

DESTINO = Path(__file__).resolve().parents[1] / "data" / "models" / "kokoro"
CORTA = (
    "Buenos días. Esto es una prueba del lector en voz alta de VictorIA. "
    "Si se entiende bien, seguimos; si no, borramos el módulo y no insistimos."
)
# Prosa real: el arranque de la última entrada de la bitácora.
PROSA = (
    "La portada es la pantalla que se abre todos los días. Una landing que tarda "
    "veinte segundos porque la red se colgó no es una landing: es una espera. Y el "
    "arreglo no es un plazo más corto, que sólo acorta la espera, sino que la portada "
    "no tenga nada que esperar."
)


def guardar(muestras, frecuencia, nombre: str) -> None:
    salida = DESTINO / nombre
    with wave.open(str(salida), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(frecuencia)
        w.writeframes((np.clip(muestras, -1, 1) * 32767).astype("int16").tobytes())
    print(f"{nombre}: {len(muestras) / frecuencia:.2f} s", flush=True)


def main() -> None:
    kokoro = Kokoro(str(DESTINO / "kokoro-v1.0.onnx"), str(DESTINO / "voices-v1.0.bin"))
    for velocidad in (0.90, 0.95, 1.00, 1.05):
        t0 = time.perf_counter()
        muestras, sr = kokoro.create(CORTA, voice="ef_dora", speed=velocidad, lang="es")
        print(f"velocidad {velocidad:.2f}: {time.perf_counter() - t0:.2f} s de CPU", end=" | ")
        guardar(muestras, sr, f"dora-velocidad-{int(velocidad * 100)}.wav")
    for velocidad in (0.95, 1.00):
        t0 = time.perf_counter()
        muestras, sr = kokoro.create(PROSA, voice="ef_dora", speed=velocidad, lang="es")
        print(f"prosa {velocidad:.2f}: {time.perf_counter() - t0:.2f} s de CPU", end=" | ")
        guardar(muestras, sr, f"dora-prosa-{int(velocidad * 100)}.wav")


if __name__ == "__main__":
    main()
