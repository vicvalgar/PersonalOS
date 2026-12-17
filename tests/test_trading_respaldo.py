"""La cadena gratuita del análisis: orden, respaldo y el guardia de nivel.

`core/router.py` es un control de seguridad y por diseño **no** cae de un
proveedor a otro (ADR 002, regla 5). El respaldo vive en el llamador
(`modules/trading/respaldo.py`) y sólo es legítimo mientras todos los
proveedores de la cadena admitan la misma clasificación: `public`. El último
test de este fichero es el que lo comprueba contra `providers.yaml`, para que
agregar un proveedor que admita `internal` a la cadena rompa acá y no en
producción.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from core.router import Peticion, Resultado, Uso, cargar_configuracion
from modules.trading import respaldo

RAIZ = Path(__file__).resolve().parents[1]


class RouterQueFalla:
    """Un router que rechaza los proveedores que se le digan y contesta el resto.

    Rechazar es lo que hace el router real cuando al proveedor le falta el
    modelo o la clave: no degrada a otro por detrás. Por eso el llamador tiene
    que poder reaccionar a un `ok=False` y no sólo a una excepción.
    """

    def __init__(self, fallan: tuple[str, ...] = ()) -> None:
        self.fallan = fallan
        self.peticiones: list[Peticion] = []

    def enviar(self, peticion: Peticion) -> Resultado:
        self.peticiones.append(peticion)
        if peticion.proveedor in self.fallan:
            return Resultado(
                ok=False,
                clasificacion=peticion.clasificacion,
                error=f"RECHAZADO: el proveedor '{peticion.proveedor}' no sirve.",
            )
        return Resultado(
            ok=True,
            respuesta=f"contestó {peticion.proveedor}",
            proveedor=str(peticion.proveedor),
            modelo=str(peticion.modelo),
            clasificacion=peticion.clasificacion,
            uso=Uso(prompt_tokens=10, completion_tokens=5),
        )


def _peticion() -> Peticion:
    return Peticion(pregunta="¿qué hago con NVDA?", clasificacion="public")


def test_el_primero_de_la_cadena_contesta_y_no_se_pide_ninguno_mas():
    """Con el primero sano, la cadena cuesta una llamada."""
    router = RouterQueFalla()

    resultado = respaldo.enviar(router, _peticion())

    assert resultado.ok
    assert resultado.proveedor == "groq"
    assert resultado.respuesta == "contestó groq"
    assert [p.proveedor for p in router.peticiones] == ["groq"]


def test_si_el_primero_falla_se_pasa_al_siguiente_en_orden():
    """Groq caído no deja el análisis sin voz: sigue OpenRouter."""
    router = RouterQueFalla(fallan=("groq",))

    resultado = respaldo.enviar(router, _peticion())

    assert resultado.ok
    assert resultado.proveedor == "openrouter"
    assert [p.proveedor for p in router.peticiones] == [
        "groq",
        "openrouter",
    ]


def test_el_respaldo_no_cambia_la_clasificacion_de_la_peticion():
    """El nivel lo declara el origen y la cadena lo respeta tal cual.

    Si el respaldo subiera o bajara la clasificación, sería exactamente la
    degradación silenciosa que el router prohíbe (ADR 002, regla 5).
    """
    router = RouterQueFalla(fallan=("groq",))

    respaldo.enviar(router, _peticion())

    assert {p.clasificacion for p in router.peticiones} == {"public"}


def test_si_todos_fallan_devuelve_el_ultimo_motivo_y_no_uno_inventado():
    """Sin nadie que conteste, el llamador recibe el motivo real de la última puerta."""
    router = RouterQueFalla(fallan=("groq", "openrouter"))

    resultado = respaldo.enviar(router, _peticion())

    assert not resultado.ok
    assert resultado.proveedor == ""
    assert "openrouter" in resultado.error
    assert len(router.peticiones) == 2


def test_gemini_esta_excluido_y_soporta_rotacion_multi_cuenta(tmp_path):
    """Gemini no entra en la cadena del Asesor; multi-cuenta y endpoint explícito rotan."""
    from core import router as rt

    assert all(nombre != "gemini" for nombre, _ in respaldo.CADENA)

    conf = cargar_configuracion(
        yaml.safe_load((RAIZ / "providers.yaml").read_text(encoding="utf-8"))
    )

    class _Transporte:
        def salud(self, url, timeout, clave):
            return False

        def completar(self, solicitud):
            return {
                "choices": [{"message": {"content": f"ok:{solicitud.url}"}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 3},
            }

    r = rt.Router(
        conf,
        transporte=_Transporte(),
        entorno={
            "GROQ_API_KEY": "k1",
            "OPENROUTER_API_KEY": "k2",
            "SAMBANOVA_API_KEY": "k-samba",
            "CLOUDFLARE_ACCOUNT_ID": "acc123",
            "CLOUDFLARE_API_TOKEN": "k-cf",
            "GROQ_API_KEY_2": "k3",
            "GEMINI_API_KEY": "k-gem",
            "GEMINI_API_KEY_PAID": "k-paid",
            "GEMINI_API_KEY_V1_FREE": "k-free1",
            "GEMINI_API_KEY_V1_FREE1": "k-free2",
        },
    )
    rot = respaldo.proveedores_rotacion(r)
    assert [n for n, _ in rot] == [
        "groq",
        "cloudflare",
        "openrouter",
        "groq-2",
        "sambanova",
    ]

    res0 = respaldo.enviar(r, _peticion(), inicio=0)
    res1 = respaldo.enviar(r, _peticion(), inicio=1)
    res2 = respaldo.enviar(r, _peticion(), inicio=2)
    res3 = respaldo.enviar(r, _peticion(), inicio=3)
    assert res0.proveedor == "groq"
    assert res1.proveedor == "cloudflare"
    assert "acc123/ai/v1" in res1.respuesta
    assert res2.proveedor == "openrouter"
    assert res3.proveedor == "groq-2"

    # Si falta CLOUDFLARE_ACCOUNT_ID, cloudflare queda fuera de la rotación sin romperla.
    r_sin_acc = rt.Router(
        conf,
        transporte=_Transporte(),
        entorno={"GROQ_API_KEY": "k1", "CLOUDFLARE_API_TOKEN": "k-cf"},
    )
    assert [n for n, _ in respaldo.proveedores_rotacion(r_sin_acc)] == ["groq"]


def test_la_cadena_solo_usa_proveedores_publicos_y_con_modelo():
    """El guardia del diseño: los tres existen, admiten sólo `public` y tienen modelo.

    Un proveedor que admitiera `internal` en esta cadena sería una degradación
    silenciosa: el respaldo lo usaría para datos que no le corresponden. Y un
    proveedor sin modelo en `providers.yaml` hace que el router lo rechace, así
    que la cadena se quedaría con una puerta de menos sin que nadie lo note.
    """
    conf = cargar_configuracion(
        yaml.safe_load((RAIZ / "providers.yaml").read_text(encoding="utf-8"))
    )

    for nombre, clave in respaldo.CADENA:
        proveedor = conf.por_nombre(nombre)
        assert proveedor is not None, f"'{nombre}' no está en providers.yaml"
        assert proveedor.admite == ("public",), (
            f"'{nombre}' admite {proveedor.admite}: la cadena sólo vale para public"
        )
        assert proveedor.resolver_modelo(clave) is not None, (
            f"'{nombre}' no tiene modelo para la clave '{clave}'"
        )
