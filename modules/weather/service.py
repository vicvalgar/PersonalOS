"""Clima de Espartinas (Sevilla) con Open-Meteo.

Decisiones de privacidad (ADR 002, regla 1):
  - Se piden **coordenadas de rejilla gruesa**, no las exactas. La previsión es
    la misma y no se revela dónde vive el usuario.
  - Caché de 3 horas: una consulta cada tres horas, no una por visita.
  - Open-Meteo no pide clave ni registro, así que no hay credencial que filtrar.

Sin LLM en ningún punto: mostrar la previsión no necesita modelo (regla dura 7).
"""

from __future__ import annotations

import json
import sqlite3
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

# Espartinas (Sevilla), aproximado. Se redondea a la celda de rejilla antes de salir.
LATITUD = 37.38
LONGITUD = -6.13
NOMBRE_LUGAR = "Espartinas"

TTL = timedelta(hours=3)
API = "https://api.open-meteo.com/v1/forecast"

TABLAS = [
    """
    CREATE TABLE IF NOT EXISTS weather_cache (
        celda       TEXT PRIMARY KEY,
        obtenido_en TEXT NOT NULL,
        payload     TEXT NOT NULL
    );
    """
]

# Códigos WMO -> descripción en español y si implica lluvia.
WMO: dict[int, tuple[str, bool]] = {
    0: ("Despejado", False),
    1: ("Mayormente despejado", False),
    2: ("Parcialmente nublado", False),
    3: ("Nublado", False),
    45: ("Niebla", False),
    48: ("Niebla con escarcha", False),
    51: ("Llovizna débil", True),
    53: ("Llovizna", True),
    55: ("Llovizna intensa", True),
    56: ("Llovizna helada", True),
    57: ("Llovizna helada intensa", True),
    61: ("Lluvia débil", True),
    63: ("Lluvia", True),
    65: ("Lluvia fuerte", True),
    66: ("Lluvia helada", True),
    67: ("Lluvia helada fuerte", True),
    71: ("Nieve débil", True),
    73: ("Nieve", True),
    75: ("Nieve fuerte", True),
    77: ("Granos de nieve", True),
    80: ("Chubascos débiles", True),
    81: ("Chubascos", True),
    82: ("Chubascos fuertes", True),
    85: ("Chubascos de nieve", True),
    86: ("Chubascos de nieve fuertes", True),
    95: ("Tormenta", True),
    96: ("Tormenta con granizo", True),
    99: ("Tormenta con granizo fuerte", True),
}

DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def celda(lat: float = LATITUD, lon: float = LONGITUD) -> str:
    """Redondea a ~11 km. La previsión no cambia; la ubicación deja de ser exacta."""
    return f"{round(lat, 1):.1f},{round(lon, 1):.1f}"


def describir(codigo: int) -> tuple[str, bool]:
    return WMO.get(int(codigo), ("Sin dato", False))


@dataclass(frozen=True)
class Hora:
    """Una hora del día, ya en hora local.

    `hora` va de 0 a 23. `temperatura`, `prob_lluvia`, `sensacion`, `humedad`,
    `racha_kmh` y `lluvia_mm` son `None` cuando Open-Meteo no da el dato: un
    nulo no es un cero, y la pantalla necesita distinguir «no consta» de «no
    llueve» o de «no hace viento».
    """

    hora: int
    temperatura: float | None
    prob_lluvia: int | None
    # Sensación térmica en grados, humedad en porcentaje (0–100) y racha en
    # km/h. `None` si falta el dato o si la caché es anterior a pedirlo.
    sensacion: float | None = None
    humedad: int | None = None
    racha_kmh: float | None = None
    # Milímetros que caen en esa hora. `None`, no 0: sin dato no es «no llueve».
    lluvia_mm: float | None = None


@dataclass(frozen=True)
class Dia:
    fecha: str
    dia_semana: str
    descripcion: str
    llueve: bool
    t_max: float
    t_min: float
    lluvia_mm: float
    viento_kmh: float
    # Máximo del día, 0–100. `None` si Open-Meteo no lo da (o si la caché es
    # anterior a que se pidiera): cero por ciento afirmaría que no llueve.
    prob_lluvia: int | None = None
    # Salida y puesta de sol tal cual las da Open-Meteo: fecha y hora local,
    # p. ej. `"2026-11-06T07:52"`. `None` si no hay dato.
    amanecer: str | None = None
    atardecer: str | None = None
    # Índice UV máximo del día. `None`, no 0: cero UV es un valor con sentido.
    uv_max: float | None = None
    # Racha máxima del día en km/h, distinta de `viento_kmh`, que es el viento
    # sostenido. `None`, no 0: sin dato no es «no hay rachas».
    racha_kmh: float | None = None
    # Las horas de este día, en orden. Vacío si no hay dato horario.
    horas: tuple[Hora, ...] = ()


def _lista(valor) -> list:
    """Un array paralelo de Open-Meteo, o uno vacío si falta o no es lista."""
    return valor if isinstance(valor, list) else []


def _en(lista: list, i: int):
    """El valor `i` de un array paralelo, o `None` si la lista no llega.

    Se indexa siempre por posición: un array corto deja huecos al final, no
    corre los valores de las demás horas.
    """
    return lista[i] if i < len(lista) else None


def _probabilidad(valor) -> int | None:
    """Porcentaje 0–100, o `None` si no hay dato. Nunca levanta."""
    if valor is None:
        return None
    try:
        return max(0, min(100, int(round(float(valor)))))
    except (TypeError, ValueError):
        return None


def _temperatura(valor) -> float | None:
    """Grados, o `None` si no hay dato. Nunca levanta.

    También sirve para cualquier otro número (UV, rachas): la conversión es la
    misma y así un valor raro se comporta igual en todos los campos.
    """
    if valor is None:
        return None
    try:
        return float(valor)
    except (TypeError, ValueError):
        return None


def _texto(valor) -> str | None:
    """Una cadena tal cual, o `None` si falta o no es texto. Nunca levanta."""
    return valor if isinstance(valor, str) and valor else None


def _horas(payload: dict) -> dict[str, tuple[Hora, ...]]:
    """Agrupa las horas por fecha: `{"2026-11-06": (Hora(0, ...), ...)}`.

    `time`, `temperature_2m`, `precipitation_probability`, `precipitation`,
    `apparent_temperature`, `relative_humidity_2m` y `wind_gusts_10m` son
    arrays paralelos: se recorren por índice, así que un nulo se queda en su
    hora y no desplaza a las siguientes. Una marca de tiempo ilegible se salta.
    """
    horario = payload.get("hourly")
    if not isinstance(horario, dict):
        return {}
    tiempos = _lista(horario.get("time"))
    temperaturas = _lista(horario.get("temperature_2m"))
    probabilidades = _lista(horario.get("precipitation_probability"))
    lluvias = _lista(horario.get("precipitation"))
    sensaciones = _lista(horario.get("apparent_temperature"))
    humedades = _lista(horario.get("relative_humidity_2m"))
    rachas = _lista(horario.get("wind_gusts_10m"))

    por_fecha: dict[str, list[Hora]] = {}
    for i, marca in enumerate(tiempos):
        if not isinstance(marca, str):
            continue
        try:
            dt = datetime.fromisoformat(marca)
        except ValueError:
            continue
        por_fecha.setdefault(dt.date().isoformat(), []).append(
            Hora(
                hora=dt.hour,
                temperatura=_temperatura(_en(temperaturas, i)),
                prob_lluvia=_probabilidad(_en(probabilidades, i)),
                sensacion=_temperatura(_en(sensaciones, i)),
                # La humedad es un porcentaje 0–100 igual que la probabilidad:
                # mismo redondeo y mismo recorte, un solo sitio que lo decide.
                humedad=_probabilidad(_en(humedades, i)),
                racha_kmh=_temperatura(_en(rachas, i)),
                lluvia_mm=_temperatura(_en(lluvias, i)),
            )
        )
    return {fecha: tuple(horas) for fecha, horas in por_fecha.items()}


def _url(lat: float, lon: float) -> str:
    params = {
        "latitude": f"{lat:.1f}",
        "longitude": f"{lon:.1f}",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                 "precipitation_sum,precipitation_probability_max,"
                 "wind_speed_10m_max,sunrise,sunset,uv_index_max,"
                 "wind_gusts_10m_max",
        "hourly": "temperature_2m,precipitation_probability,precipitation,"
                  "apparent_temperature,relative_humidity_2m,wind_gusts_10m",
        "timezone": "Europe/Madrid",
        "forecast_days": "7",
    }
    return f"{API}?{urllib.parse.urlencode(params)}"


def obtener_remoto(lat: float = LATITUD, lon: float = LONGITUD, timeout: float = 10.0) -> dict:
    req = urllib.request.Request(_url(lat, lon), headers={"User-Agent": "VictorIA/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def leer_cache(conn: sqlite3.Connection, clave: str) -> dict | None:
    fila = conn.execute(
        "SELECT obtenido_en, payload FROM weather_cache WHERE celda = ?", (clave,)
    ).fetchone()
    if not fila:
        return None
    obtenido = datetime.fromisoformat(fila["obtenido_en"])
    if datetime.now(timezone.utc) - obtenido > TTL:
        return None
    return json.loads(fila["payload"])


def guardar_cache(conn: sqlite3.Connection, clave: str, payload: dict) -> None:
    conn.execute(
        "INSERT INTO weather_cache (celda, obtenido_en, payload) VALUES (?, ?, ?) "
        "ON CONFLICT(celda) DO UPDATE SET obtenido_en=excluded.obtenido_en, "
        "payload=excluded.payload",
        (clave, datetime.now(timezone.utc).isoformat(), json.dumps(payload)),
    )


def interpretar(payload: dict) -> list[Dia]:
    diario = payload.get("daily") or {}
    fechas = diario.get("time") or []
    probabilidades = _lista(diario.get("precipitation_probability_max"))
    amaneceres = _lista(diario.get("sunrise"))
    atardeceres = _lista(diario.get("sunset"))
    uv = _lista(diario.get("uv_index_max"))
    rachas = _lista(diario.get("wind_gusts_10m_max"))
    horas_por_fecha = _horas(payload)
    dias: list[Dia] = []
    for i, fecha in enumerate(fechas):
        desc, llueve = describir(diario.get("weather_code", [0] * len(fechas))[i])
        try:
            dt = datetime.fromisoformat(fecha)
        except ValueError:
            continue
        dias.append(
            Dia(
                fecha=fecha,
                dia_semana=DIAS[dt.weekday()],
                descripcion=desc,
                llueve=llueve,
                t_max=float(diario.get("temperature_2m_max", [0] * len(fechas))[i]),
                t_min=float(diario.get("temperature_2m_min", [0] * len(fechas))[i]),
                lluvia_mm=float(diario.get("precipitation_sum", [0] * len(fechas))[i] or 0),
                viento_kmh=float(diario.get("wind_speed_10m_max", [0] * len(fechas))[i] or 0),
                prob_lluvia=_probabilidad(_en(probabilidades, i)),
                amanecer=_texto(_en(amaneceres, i)),
                atardecer=_texto(_en(atardeceres, i)),
                uv_max=_temperatura(_en(uv, i)),
                racha_kmh=_temperatura(_en(rachas, i)),
                horas=horas_por_fecha.get(dt.date().isoformat(), ()),
            )
        )
    return dias


def previsión(
    conn: sqlite3.Connection,
    *,
    buscador=obtener_remoto,
    lat: float = LATITUD,
    lon: float = LONGITUD,
) -> dict:
    """Devuelve la previsión, usando caché si está fresca.

    `buscador` se inyecta para poder probar sin red.
    """
    clave = celda(lat, lon)
    cacheado = leer_cache(conn, clave)
    if cacheado is not None:
        return {"lugar": NOMBRE_LUGAR, "celda": clave, "desde_cache": True,
                "dias": interpretar(cacheado)}

    try:
        payload = buscador(lat, lon)
    except Exception as exc:  # noqa: BLE001 - sin red, se dice y se sigue
        return {"lugar": NOMBRE_LUGAR, "celda": clave, "desde_cache": False,
                "error": f"No se pudo consultar el tiempo: {type(exc).__name__}",
                "dias": []}

    guardar_cache(conn, clave, payload)
    return {"lugar": NOMBRE_LUGAR, "celda": clave, "desde_cache": False,
            "dias": interpretar(payload)}
