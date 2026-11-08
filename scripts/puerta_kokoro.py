"""Puerta de T1: ¿Kokoro se entiende en español en este equipo?

No es un test: es una medición. Sintetiza la misma frase con las tres voces en
español, mide el tiempo real y deja los WAV para que el usuario los escuche. La
decisión de seguir o borrar la feature la toma él, no este script.
"""

import sys
import time
import urllib.request
import wave
from pathlib import Path

DESTINO = Path(__file__).resolve().parents[1] / "data" / "models" / "kokoro"
BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
TEXTO = (
    "Buenos días. Esto es una prueba del lector en voz alta de VictorIA. "
    "Si se entiende bien, seguimos; si no, borramos el módulo y no insistimos."
)


def bajar(nombre: str) -> Path:
    destino = DESTINO / nombre
    if destino.exists():
        print(f"ya está: {nombre} ({destino.stat().st_size / 1e6:.0f} MB)", flush=True)
        return destino
    print(f"bajando {nombre}...", flush=True)
    urllib.request.urlretrieve(BASE + nombre, destino)
    print(f"listo: {nombre} ({destino.stat().st_size / 1e6:.0f} MB)", flush=True)
    return destino


def main() -> int:
    DESTINO.mkdir(parents=True, exist_ok=True)
    modelo = bajar("kokoro-v1.0.onnx")
    voces = bajar("voices-v1.0.bin")

    from kokoro_onnx import Kokoro

    t0 = time.perf_counter()
    kokoro = Kokoro(str(modelo), str(voces))
    print(f"carga del modelo: {time.perf_counter() - t0:.2f} s", flush=True)

    for voz in ("ef_dora", "em_alex", "em_santa"):
        t0 = time.perf_counter()
        muestras, frecuencia = kokoro.create(TEXTO, voice=voz, speed=1.0, lang="es")
        transcurrido = time.perf_counter() - t0
        duracion = len(muestras) / frecuencia
        salida = DESTINO / f"muestra-{voz}.wav"
        with wave.open(str(salida), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(frecuencia)
            w.writeframes((muestras * 32767).astype("int16").tobytes())
        print(
            f"{voz}: {duracion:.2f} s de audio en {transcurrido:.2f} s "
            f"-> RTF {duracion / transcurrido:.2f} | {salida}",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
