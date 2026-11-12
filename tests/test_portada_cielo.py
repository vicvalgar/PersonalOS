"""El cielo de la portada: la descripción del día resumida a cuatro fondos.

El fondo de la portada sigue al cielo, pero es **decoración**: el dato real —la
descripción, la probabilidad y las temperaturas— ya lo dice el bloque del clima,
y el fondo sólo repite su color. Por eso lo que se prueba aquí es la función
pura que resume el día, no el HTML: si el resumen miente, el fondo afirma algo
que el bloque de al lado desmiente.

Se prueban las cuatro familias y la noche, y nada más. La base es de mentira:
`VICTORIA_DATA_DIR` apunta a un directorio temporal antes de importar `app`, así
que `data/victoria.db` no se toca nunca y ningún test sale a la red.
"""

import os
import tempfile
from datetime import datetime

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="victoria-portada-cielo-")
os.environ["VICTORIA_DATA_DIR"] = _DIR_TEMPORAL

import app as shell  # noqa: E402
from modules.weather import service as clima  # noqa: E402


def _dia(descripcion: str, **extra) -> clima.Dia:
    """Un día de mentira con lo mínimo que pide `Dia`; el resto va por defecto.

    Se construye el `Dia` de verdad y no un `SimpleNamespace` para que el test
    siga valiendo si el servicio añade o renombra un campo obligatorio.
    """
    return clima.Dia(
        fecha="2026-11-06",
        dia_semana="viernes",
        descripcion=descripcion,
        llueve=False,
        t_max=24.4,
        t_min=12.1,
        lluvia_mm=0.0,
        viento_kmh=12.0,
        **extra,
    )


def _hora(hora: int, descripcion: str | None) -> clima.Hora:
    """Una hora de mentira con lo mínimo que pide `Hora`."""
    return clima.Hora(
        hora=hora, temperatura=18.0, prob_lluvia=0, descripcion=descripcion
    )


def test_sin_prevision_no_hay_cielo():
    """Sin previsión, `{}`: no se inventa un cielo despejado.

    Un fondo de sol cuando no consta el tiempo afirmaría algo que no se sabe, y
    la portada ya tiene su estado vacío para decirlo con palabras.
    """
    assert shell._cielo_portada(None) == {}


def test_despejado_pinta_el_sol():
    assert shell._cielo_portada(_dia("Despejado"))["estado"] == "sol"


def test_parcialmente_nublado_pinta_nubes():
    """El resumen por defecto son nubes: lo que no es sol ni agua, es gris."""
    assert shell._cielo_portada(_dia("Parcialmente nublado"))["estado"] == "nubes"


def test_los_chubascos_pintan_lluvia():
    """«Chubasco» no lleva la palabra «lluvia»: la pista está en el mapa."""
    assert shell._cielo_portada(_dia("Chubascos fuertes"))["estado"] == "lluvia"


def test_la_nieve_fuerte_pinta_nieve():
    assert shell._cielo_portada(_dia("Nieve fuerte"))["estado"] == "nieve"


def test_el_aguanieve_pinta_nieve_y_no_lluvia():
    """«Aguanieve» lleva «nieve» y también «agua», así que el orden decide.

    El mapa mira nieve antes que lluvia a propósito: si el día dice aguanieve,
    lo que se ve en la calle es nieve.
    """
    assert shell._cielo_portada(_dia("Aguanieve"))["estado"] == "nieve"


def test_la_hora_manda_sobre_el_resumen_del_dia():
    """S4: el día dice «Nublado» y la hora actual, «Despejado». Manda la hora.

    El resumen del día es un promedio: si dice «Nublado», el fondo se quedaba
    gris toda la jornada aunque a esta hora el cielo esté despejado. El usuario
    lo pidió así: «el fondo del día cambiará también conforme a las horas, no en
    base a un resumen del día».
    """
    dia = _dia("Nublado", horas=(_hora(3, "Nublado"), _hora(12, "Despejado")))

    fondo = shell._cielo_portada(dia, datetime(2026, 11, 6, 12, 0))

    assert fondo["estado"] == "sol", "la hora 12 se pinta con su condición"


def test_sin_horas_el_cielo_se_cae_al_resumen_del_dia():
    """Sin dato horario —caché vieja— se pinta el día, que es lo que había."""
    dia = _dia("Nublado")

    assert shell._cielo_portada(dia, datetime(2026, 11, 6, 12, 0))["estado"] == "nubes"


def test_una_hora_sin_descripcion_se_cae_al_resumen_del_dia():
    """Una caché anterior al código horario no inventa la condición de la hora."""
    dia = _dia("Nublado", horas=(_hora(12, None),))

    assert shell._cielo_portada(dia, datetime(2026, 11, 6, 12, 0))["estado"] == "nubes"


def test_de_dia_dentro_de_la_ventana_del_sol_no_es_de_noche():
    """Con amanecer y atardecer, la hora se compara con ellos y no con el reloj."""
    dia = _dia("Despejado", amanecer="2026-11-06T07:52", atardecer="2026-11-06T18:10")

    assert shell._cielo_portada(dia, datetime(2026, 11, 6, 12, 0))["noche"] is False


def test_fuera_de_la_ventana_del_sol_es_de_noche():
    dia = _dia("Despejado", amanecer="2026-11-06T07:52", atardecer="2026-11-06T18:10")

    assert shell._cielo_portada(dia, datetime(2026, 11, 6, 22, 0))["noche"] is True


def test_sin_amanecer_ni_atardecer_manda_la_hora():
    """Sin los dos datos no hay ventana que comparar: antes de las 7 y desde las
    21 es de noche. Se prueban las dos orillas del día, no el borde exacto."""
    dia = _dia("Despejado")

    assert shell._cielo_portada(dia, datetime(2026, 11, 6, 3, 0))["noche"] is True
    assert shell._cielo_portada(dia, datetime(2026, 11, 6, 12, 0))["noche"] is False
