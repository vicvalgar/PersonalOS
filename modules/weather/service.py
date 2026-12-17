"""Previsión meteorológica con Open-Meteo (Linköping por defecto, configurable).

Decisiones de privacidad (ADR 002, regla 1):
  - Se piden **coordenadas de rejilla gruesa**, no las exactas. La previsión es
    la misma y no se revela dónde vive el usuario.
  - Caché de 3 horas: una consulta cada tres horas, no una por visita.
  - Open-Meteo no pide clave ni registro, así que no hay credencial que filtrar.

Sin LLM en ningún punto: mostrar la previsión no necesita modelo (regla dura 7).
"""

from __future__ import annotations

import json
import os
import sqlite3
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

# Ubicación por defecto (Linköping), configurable con VICTORIA_WEATHER_*.
LATITUD = float(os.environ.get("VICTORIA_WEATHER_LAT", "58.41"))
LONGITUD = float(os.environ.get("VICTORIA_WEATHER_LON", "15.62"))
NOMBRE_LUGAR = os.environ.get("VICTORIA_WEATHER_CITY", "Linköping")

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

# Los umbrales del resumen de la semana. Son decisión del usuario, no del
# servicio: pidió «deberías coger paraguas el miércoles» y «ojo con el viento el
# viernes», y aprobó estos dos números cuando se le preguntaron. Por debajo no
# se dice nada: una frase que se cumple a medias enseña a no hacerle caso.
UMBRAL_LLUVIA = 50  # % de probabilidad máxima del día
UMBRAL_VIENTO = 40  # km/h de viento sostenido máximo del día

# El cielo del fondo: cuatro estados y la noche aparte, los mismos que pinta la
# portada. El fondo sólo sabe distinguir cuatro cielos, así que la descripción
# del día se resume a uno. El orden importa: «aguanieve» lleva «nieve» y «lluvia
# helada» lleva «lluvia».
CIELOS = (
    ("nieve", ("nieve", "aguanieve", "granos")),
    ("lluvia", ("lluvia", "chubasco", "tormenta", "llovizna")),
    ("sol", ("despejado", "soleado")),
)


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
    # La condición de esa hora, ya en español («Despejado», «Lluvia»). `None` si
    # el payload no trae el código —una caché anterior a pedirlo—: sin código no
    # se sabe la condición, y quien pinta decide qué hacer con el hueco.
    descripcion: str | None = None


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


def es_de_noche(hoy: Dia, momento: datetime | None = None) -> bool:
    """Si a esta hora ya es de noche, con el amanecer y el atardecer del día.

    Los dos vienen de Open-Meteo como `2026-11-06T07:52`, en hora local y con el
    mismo formato, así que la comparación es de texto y no hay que interpretar
    fechas. Sin ellos se cae a la hora: antes de las 7 o después de las 21.
    """
    momento = momento or datetime.now()
    ahora = momento.strftime("%Y-%m-%dT%H:%M")
    if hoy.amanecer and hoy.atardecer:
        return not (hoy.amanecer <= ahora <= hoy.atardecer)
    return momento.hour < 7 or momento.hour >= 21


def _descripcion_de_la_hora(hoy: Dia, momento: datetime | None) -> str:
    """La condición de esta hora, o la del día si no hay dato horario.

    El resumen del día es un promedio: si dice «Nublado», el fondo se quedaba
    gris toda la jornada aunque a esta hora el cielo esté despejado. La hora
    manda; sin ella —caché vieja, `horas` vacío o `descripcion` en `None`— se cae
    al día, que es lo que había: el cielo no se inventa.
    """
    momento = momento or datetime.now()
    for hora in hoy.horas:
        if hora.hora == momento.hour and hora.descripcion:
            return hora.descripcion
    return hoy.descripcion or ""


def cielo(dias: list[Dia], momento: datetime | None = None) -> dict:
    """El estado del cielo para pintar el fondo de la pantalla del clima.

    Es decoración, no información: la descripción, la probabilidad y las
    temperaturas ya las dice la pantalla, y esto sólo repite su color en el
    fondo. Sin previsión devuelve un diccionario vacío, porque inventar un cielo
    despejado cuando no hay dato es afirmar algo que no se sabe.

    La condición sale de la hora actual y no del resumen del día (S4), con la
    caída al día cuando no hay dato horario. La noche sigue mandando por encima.

    Los cuatro estados y la noche son los mismos que usa la portada, así que las
    dos pantallas pintan el mismo cielo con el mismo degradado.
    """
    if not dias:
        return {}
    hoy = dias[0]
    descripcion = _descripcion_de_la_hora(hoy, momento).lower()
    estado = "nubes"
    for nombre, pistas in CIELOS:
        if any(pista in descripcion for pista in pistas):
            estado = nombre
            break
    return {"estado": estado, "noche": es_de_noche(hoy, momento)}


def _enumerar(dias: list[str]) -> str:
    """Los días en español: «el miércoles», «el miércoles y el jueves»,
    «el domingo, el lunes y el martes». Una lista de comas no es una frase."""
    partes = [f"el {dia}" for dia in dias]
    if len(partes) == 1:
        return partes[0]
    return ", ".join(partes[:-1]) + " y " + partes[-1]


def resumen(dias: list[Dia]) -> list[str]:
    """Las frases del resumen de la semana, por reglas y sin modelo.

    Una frase por aviso y en este orden: primero la lluvia y después el viento.
    Un día sin dato no cuenta —`None` no es cero: no consta que llueva, y
    tampoco consta que no llueva—, y una semana sin nada que contar no produce
    ninguna frase: «todo bien» sería una frase inventada.
    """
    lluvia = [
        dia.dia_semana
        for dia in dias
        if dia.prob_lluvia is not None and dia.prob_lluvia >= UMBRAL_LLUVIA
    ]
    viento = [
        dia.dia_semana
        for dia in dias
        if dia.viento_kmh is not None and dia.viento_kmh >= UMBRAL_VIENTO
    ]
    frases: list[str] = []
    if lluvia:
        frases.append(f"Coge paraguas {_enumerar(lluvia)}.")
    if viento:
        frases.append(f"Ojo con el viento {_enumerar(viento)}.")
    return frases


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


def _descripcion(valor) -> str | None:
    """La condición de un código WMO, o `None` si falta o no es un número.

    `None`, no «Sin dato»: sin código no consta la condición, y es quien pinta
    el cielo quien decide qué hacer con el hueco. Nunca levanta, igual que
    `_probabilidad` y `_temperatura`.
    """
    if valor is None:
        return None
    try:
        return describir(valor)[0]
    except (TypeError, ValueError):
        return None


def _horas(payload: dict) -> dict[str, tuple[Hora, ...]]:
    """Agrupa las horas por fecha: `{"2026-11-06": (Hora(0, ...), ...)}`.

    `time`, `temperature_2m`, `precipitation_probability`, `precipitation`,
    `apparent_temperature`, `relative_humidity_2m`, `wind_gusts_10m` y
    `weather_code` son arrays paralelos: se recorren por índice, así que un nulo
    se queda en su hora y no desplaza a las siguientes. Una marca de tiempo
    ilegible se salta.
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
    codigos = _lista(horario.get("weather_code"))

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
                descripcion=_descripcion(_en(codigos, i)),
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
                  "apparent_temperature,relative_humidity_2m,wind_gusts_10m,"
                  "weather_code",
        "timezone": "Europe/Madrid",
        "forecast_days": "7",
    }
    return f"{API}?{urllib.parse.urlencode(params)}"


def obtener_remoto(lat: float = LATITUD, lon: float = LONGITUD, timeout: float = 4.0) -> dict:
    """La previsión desde Open-Meteo.

    El plazo es corto a propósito: esto se pide al abrir una pantalla, y una red
    colgada no puede dejar la página esperando. La caché de 3 h hace que el
    camino normal no salga a la red.
    """
    req = urllib.request.Request(_url(lat, lon), headers={"User-Agent": "VictorIA/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def leer_cache_crudo(conn: sqlite3.Connection, clave: str) -> tuple[dict, datetime] | None:
    """La caché tal como está, sin mirar la edad.

    Devuelve el payload y cuándo se obtuvo. Quien la use decide si sirve: una
    previsión vieja es un dato con fecha, no una previsión de hoy.
    """
    fila = conn.execute(
        "SELECT obtenido_en, payload FROM weather_cache WHERE celda = ?", (clave,)
    ).fetchone()
    if not fila:
        return None
    return json.loads(fila["payload"]), datetime.fromisoformat(fila["obtenido_en"])


def leer_cache(conn: sqlite3.Connection, clave: str) -> dict | None:
    """La caché, sólo si está fresca."""
    guardado = leer_cache_crudo(conn, clave)
    if guardado is None:
        return None
    payload, obtenido = guardado
    if datetime.now(timezone.utc) - obtenido > TTL:
        return None
    return payload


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
    # Todos los arrays paralelos van por la misma vía: `_lista` + `_en`. Antes
    # cuatro de ellos se indexaban a puro `[i]` con defecto `[0] * len(fechas)`:
    # un array que Open-Meteo manda más corto que `time` levantaba IndexError
    # dentro del render de la portada, un 500 en la raíz (auditoría 14-11, P2).
    codigos = _lista(diario.get("weather_code"))
    maximas = _lista(diario.get("temperature_2m_max"))
    minimas = _lista(diario.get("temperature_2m_min"))
    precipitaciones = _lista(diario.get("precipitation_sum"))
    vientos = _lista(diario.get("wind_speed_10m_max"))
    probabilidades = _lista(diario.get("precipitation_probability_max"))
    amaneceres = _lista(diario.get("sunrise"))
    atardeceres = _lista(diario.get("sunset"))
    uv = _lista(diario.get("uv_index_max"))
    rachas = _lista(diario.get("wind_gusts_10m_max"))
    horas_por_fecha = _horas(payload)
    dias: list[Dia] = []
    for i, fecha in enumerate(fechas):
        desc, llueve = describir(_en(codigos, i) or 0)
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
                t_max=float(_en(maximas, i) or 0),
                t_min=float(_en(minimas, i) or 0),
                lluvia_mm=float(_en(precipitaciones, i) or 0),
                viento_kmh=float(_en(vientos, i) or 0),
                prob_lluvia=_probabilidad(_en(probabilidades, i)),
                amanecer=_texto(_en(amaneceres, i)),
                atardecer=_texto(_en(atardeceres, i)),
                uv_max=_temperatura(_en(uv, i)),
                racha_kmh=_temperatura(_en(rachas, i)),
                horas=horas_por_fecha.get(dt.date().isoformat(), ()),
            )
        )
    return dias


def _derivados(resultado: dict) -> dict:
    """Añade a la respuesta lo que se deriva de sus días: el cielo del fondo y el
    resumen de la semana.

    Un solo sitio, para que las cuatro salidas de `previsión` no puedan
    discrepar: sin días, las dos cosas quedan vacías y la pantalla no pinta ni
    cielo ni frase.
    """
    dias = resultado.get("dias") or []
    resultado["cielo"] = cielo(dias)
    resultado["resumen"] = resumen(dias)
    return resultado


def previsión(
    conn: sqlite3.Connection,
    *,
    buscador=obtener_remoto,
    lat: float = LATITUD,
    lon: float = LONGITUD,
    refrescar: bool = True,
) -> dict:
    """Devuelve la previsión, usando caché si está fresca.

    `buscador` se inyecta para poder probar sin red.

    `refrescar=False` no sale a la red: sirve la caché aunque esté vieja, y lo
    dice con `desactualizado`. Es lo que usa la portada, que se abre todos los
    días y no puede quedarse esperando a un servidor que quizá no conteste. Sin
    caché y sin permiso de salir a la red devuelve el estado vacío con su motivo:
    no se inventa una previsión.

    Con `refrescar=True` el contrato es el de siempre: caché fresca o consulta,
    y si la consulta falla, el estado vacío con el motivo. Una previsión vieja no
    se hace pasar por fresca en la pantalla que sí puede refrescar.

    `obtenido_en` viaja siempre que haya caché, para que la pantalla pueda decir
    de cuándo es lo que enseña.
    """
    clave = celda(lat, lon)
    guardado = leer_cache_crudo(conn, clave)
    if guardado is not None:
        payload, obtenido = guardado
        fresco = datetime.now(timezone.utc) - obtenido <= TTL
        if fresco or not refrescar:
            return _derivados(
                {"lugar": NOMBRE_LUGAR, "celda": clave, "desde_cache": True,
                 "desactualizado": not fresco,
                 "obtenido_en": obtenido.isoformat(),
                 "dias": interpretar(payload)})

    if not refrescar:
        return _derivados(
            {"lugar": NOMBRE_LUGAR, "celda": clave, "desde_cache": False,
             "desactualizado": False, "obtenido_en": "",
             "error": "Sin previsión guardada", "dias": []})

    try:
        payload = buscador(lat, lon)
    except Exception as exc:  # noqa: BLE001 - sin red, se dice y se sigue
        return _derivados(
            {"lugar": NOMBRE_LUGAR, "celda": clave, "desde_cache": False,
             "desactualizado": False, "obtenido_en": "",
             "error": f"No se pudo consultar el tiempo: {type(exc).__name__}",
             "dias": []})

    guardar_cache(conn, clave, payload)
    return _derivados(
        {"lugar": NOMBRE_LUGAR, "celda": clave, "desde_cache": False,
         "desactualizado": False,
         "obtenido_en": datetime.now(timezone.utc).isoformat(),
         "dias": interpretar(payload)})
