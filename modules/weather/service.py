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
class Dia:
    fecha: str
    dia_semana: str
    descripcion: str
    llueve: bool
    t_max: float
    t_min: float
    lluvia_mm: float
    viento_kmh: float


def _url(lat: float, lon: float) -> str:
    params = {
        "latitude": f"{lat:.1f}",
        "longitude": f"{lon:.1f}",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                 "precipitation_sum,wind_speed_10m_max",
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
