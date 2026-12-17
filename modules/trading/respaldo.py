"""La cadena de proveedores gratuitos del análisis, con respaldo explícito.

El router **no** cae de un proveedor a otro, y hace bien: `core/router.py` es un
control de seguridad y su regla 5 dice que si el proveedor elegido no está
configurado, no tiene modelo o le falta la clave, el pedido se rechaza sin usar
otro por detrás (ADR 002). Esa regla existe para que nadie degrade la
clasificación de un dato por el camino.

Por eso la cadena vive acá, en el llamador, y sólo puede vivir acá mientras los
tres proveedores admitan **exactamente `public`** en `providers.yaml`: caer al
siguiente no cambia el nivel de nada. Si mañana uno de los tres admitiera
`internal` o `private`, esta cadena sería una degradación silenciosa y
`test_la_cadena_solo_usa_proveedores_publicos` se pone rojo antes que nadie lo
note. El test es el guardia, no el comentario.

El orden no es gusto: Groq primero porque es el que responde más rápido y da
cuota diaria holgada; OpenRouter después porque sus modelos `:free` tienen un
tope chico (50 peticiones al día); Gemini al final porque su plan gratuito puede
usar los datos para mejorar sus productos, y el análisis manda sólo datos
públicos —tickers y noticias—, pero mejor que sea el último y no el primero.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

# `(proveedor, clave lógica del modelo)`. La clave la resuelve el router contra
# el mapa `modelos` de `providers.yaml`, así que el nombre real del modelo no
# está escrito en el código. Gemini queda excluido del Asesor Financiero para
# no consumir su cuota en análisis públicos masivos.
CADENA: tuple[tuple[str, str], ...] = (
    ("groq", "grande"),
    ("openrouter", "grande"),
)

EXCLUIDOS_ASESOR = frozenset({
    "gemini",
    "gemini-paid",
    "gemini-free",
    "gemini-free-2",
})


def proveedores_rotacion(
    router: Any,
    cadena: tuple[tuple[str, str], ...] | None = None,
) -> tuple[tuple[str, str], ...]:
    """Cadena de proveedores `public` gratuitos utilizables para el Asesor.

    Si se pasa una `cadena` explícita, se usa tal cual. Con un `Router` real
    (`_conf` presente), toma todos los proveedores externos que admitan sólo
    `public`, no estén en `EXCLUIDOS_ASESOR` y tengan clave configurada (lo que
    habilita multi-cuenta y nuevas APIs gratuitas declaradas en
    `providers.yaml` sin tocar código). Si ninguno tiene clave, devuelve `CADENA`
    para que el rechazo diga exactamente qué falta.
    """
    if cadena:
        return tuple(cadena)

    conf = getattr(router, "_conf", None)
    clave_fn = getattr(router, "_clave", None)
    url_fn = getattr(router, "_url_api", None)
    if conf is None or not callable(clave_fn):
        return CADENA

    activos: list[tuple[str, str]] = []
    for proveedor in getattr(conf, "proveedores", ()):
        if getattr(proveedor, "local", False):
            continue
        if (
            proveedor.nombre in EXCLUIDOS_ASESOR
            or proveedor.nombre.startswith("gemini")
        ):
            continue
        if tuple(getattr(proveedor, "admite", ())) != ("public",):
            continue
        if not proveedor.resolver_modelo("grande"):
            continue
        if callable(url_fn) and not url_fn(proveedor):
            continue
        if getattr(proveedor, "clave_env", "") and clave_fn(proveedor) is None:
            continue
        activos.append((proveedor.nombre, "grande"))

    return tuple(activos) if activos else CADENA


def enviar(
    router: Any,
    peticion: Any,
    cadena: tuple[tuple[str, str], ...] | None = None,
    *,
    escalado: Any = None,
    inicio: int = 0,
) -> Any:
    """Envía por la cadena rotada desde `inicio` y devuelve el primero que conteste.

    Un rechazo, un fallo de red o una respuesta vacía se tratan igual: se pasa
    al siguiente proveedor gratuito de la cadena. Si ninguno contesta con texto,
    devuelve **el último** resultado para que el llamador tenga el motivo real.

    La petición no se muta: `Peticion` es inmutable y se reemplaza por proveedor.
    """
    orden = proveedores_rotacion(router, cadena)
    if orden and inicio:
        desplazamiento = inicio % len(orden)
        orden = orden[desplazamiento:] + orden[:desplazamiento]
    ultimo: Any = None
    for proveedor, modelo in orden:
        peticion_prov = replace(peticion, proveedor=proveedor, modelo=modelo)
        if escalado is not None:
            ultimo = router.enviar(peticion_prov, escalado=escalado)
        else:
            ultimo = router.enviar(peticion_prov)
        texto = str(getattr(ultimo, "respuesta", "") or "").strip()
        if getattr(ultimo, "ok", False) and texto:
            return ultimo
    return ultimo
