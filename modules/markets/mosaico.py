"""El mosaico de Cartera: un rectángulo repartido por peso (dirección A).

Cada posición es una pieza y su **área es su peso**. Un reparto en columnas deja
tiras finas cuando hay treinta posiciones —que es el caso real—, así que se usa
el algoritmo *squarified* de Bruls, Huizing y van Wijk: va colocando filas a lo
largo del lado corto y añade piezas mientras el cociente de aspecto de la fila
mejore. El resultado son piezas lo más cuadradas posible, que es lo que hace que
una etiqueta quepa dentro.

Se calcula en el servidor y no en el navegador: los pesos cambian con los
precios, así que las posiciones no se pueden escribir a mano como en el tablero
del encargo. Sin JavaScript el mosaico se sigue viendo.

El módulo no sabe nada de carteras ni de dinero: recibe parejas `(clave, peso)` y
devuelve rectángulos en porcentaje del contenedor.

Lo mismo vale para el grupo «Otros»: `agrupar_menores` funde las piezas que no
caben en una sola, y no pregunta qué hay dentro. Quien llama decide si agrupar
antes de repartir; el módulo sólo sabe de pesos.
"""

from __future__ import annotations

from typing import Iterable, Sequence

# El rectángulo de trabajo. Porcentaje y no píxeles: la plantilla lo pinta con
# `left`/`top`/`width`/`height` en `%`, así que no depende del tamaño real.
ANCHO = 100.0
ALTO = 100.0

# Por debajo del 2 % del patrimonio la pieza no cabe para un nombre y una cifra:
# en el mosaico real once de 28 quedaban como tiras de color, y el color nunca es
# la única señal. Se funden en una sola pieza, y eso se hace acá —antes del
# reparto y en el servidor— para que el mosaico se siga viendo sin JavaScript.
UMBRAL_GRUPO = 2.0

# La clave de la pieza que reúne a las de menos del umbral. No es el nombre de
# ningún instrumento: quien llama la sustituye por la etiqueta que se lee.
CLAVE_GRUPO = "__otros__"

# Un peso tiene que ser un número positivo para ser una pieza. El valor de una
# posición puede faltar —sin precio, sin tipo de cambio— y eso no es un cero: es
# una posición que no se puede dibujar, y se queda fuera del mosaico en vez de
# ocupar un hueco que no le toca.
def _peso(valor) -> float | None:
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return numero if numero > 0 else None


def _peor_cociente(areas: Sequence[float], lado: float) -> float:
    """El peor cociente de aspecto de una fila colocada sobre `lado`.

    Es la medida que el algoritmo minimiza: cuanto más cerca de 1, más cuadrada
    es la pieza. Una fila con una pieza muy grande y otra muy chica da un número
    alto, y el algoritmo prefiere cerrar la fila antes que empeorarlo.
    """
    suma = sum(areas)
    if suma <= 0 or lado <= 0:
        return float("inf")
    maxima = max(areas)
    minima = min(areas)
    if minima <= 0:
        return float("inf")
    return max(
        (lado * lado * maxima) / (suma * suma),
        (suma * suma) / (lado * lado * minima),
    )


def agrupar_menores(
    piezas: Iterable[tuple[str, float]], umbral: float = UMBRAL_GRUPO
) -> tuple[list[tuple[str, float]], list[str]]:
    """Funde en una sola pieza las que pesan menos que `umbral`.

    Devuelve `(piezas, menores)`: la lista que hay que repartir y las claves que
    se agruparon, en el orden en que llegaron. El grupo va al final, con la clave
    `CLAVE_GRUPO` y el peso **sumado** —el área tiene que seguir midiendo lo que
    pesan sus miembros—, y las piezas que no se agrupan conservan su orden.

    Con una sola pieza por debajo no se agrupa: «Otros (1)» no informa de nada y
    esconde el nombre a cambio de nada. Sin ninguna, la lista vuelve intacta. Y
    si **todas** están por debajo tampoco: el mosaico quedaría en una sola pieza
    «Otros (N)» que ocupa el rectángulo entero y no reparte nada.

    Un peso que no es un número positivo no se compara ni se suma: no es una
    pieza (ver `_peso`), y se deja pasar para que `mosaico` la descarte como
    siempre.
    """
    lista = [(clave, peso) for clave, peso in piezas]
    menores = [
        (clave, peso) for clave, peso in lista
        if (numero := _peso(peso)) is not None and numero < umbral
    ]
    if len(menores) < 2 or len(menores) == len(lista):
        return lista, []

    agrupadas = [
        (clave, peso) for clave, peso in lista
        if (numero := _peso(peso)) is None or numero >= umbral
    ]
    agrupadas.append((CLAVE_GRUPO, sum(peso for _, peso in menores)))
    return agrupadas, [clave for clave, _ in menores]


def mosaico(piezas: Iterable[tuple[str, float]]) -> list[dict]:
    """Reparte el rectángulo en piezas de área proporcional al peso.

    Devuelve una lista de diccionarios con `clave`, `x`, `y`, `ancho` y `alto`,
    en porcentaje del contenedor. El orden es el de las piezas de mayor a menor
    peso, que es el orden en que el algoritmo las coloca.

    Un peso que no es un número positivo se descarta: una posición sin valor no
    se dibuja, no se dibuja en cero.
    """
    limpias: list[tuple[str, float]] = []
    for clave, peso in piezas:
        numero = _peso(peso)
        if numero is not None:
            limpias.append((clave, numero))
    if not limpias:
        return []

    total = sum(peso for _, peso in limpias)
    escala = (ANCHO * ALTO) / total
    # De mayor a menor: el algoritmo necesita las piezas grandes primero, y así
    # el orden de salida es también el orden de lectura.
    areas = sorted(
        ((clave, peso * escala) for clave, peso in limpias),
        key=lambda par: par[1],
        reverse=True,
    )

    salida: list[dict] = []
    x = y = 0.0
    ancho, alto = ANCHO, ALTO
    indice = 0
    while indice < len(areas):
        lado = min(ancho, alto)
        fin = indice + 1
        peor = _peor_cociente([areas[indice][1]], lado)
        # Se añaden piezas a la fila mientras el cociente no empeore.
        while fin < len(areas):
            prueba = _peor_cociente([area for _, area in areas[indice:fin + 1]], lado)
            if prueba > peor:
                break
            peor = prueba
            fin += 1

        fila = areas[indice:fin]
        suma = sum(area for _, area in fila)
        if ancho >= alto:
            # Banda vertical a la izquierda: el grosor sale de repartir el área de
            # la fila a lo largo del alto disponible.
            grosor = suma / alto if alto > 0 else 0.0
            cursor = y
            for clave, area in fila:
                altura = area / grosor if grosor > 0 else 0.0
                salida.append(
                    {"clave": clave, "x": x, "y": cursor, "ancho": grosor, "alto": altura}
                )
                cursor += altura
            x += grosor
            ancho -= grosor
        else:
            # Banda horizontal arriba: el mismo reparto, girado.
            grosor = suma / ancho if ancho > 0 else 0.0
            cursor = x
            for clave, area in fila:
                anchura = area / grosor if grosor > 0 else 0.0
                salida.append(
                    {"clave": clave, "x": cursor, "y": y, "ancho": anchura, "alto": grosor}
                )
                cursor += anchura
            y += grosor
            alto -= grosor
        indice = fin

    return salida
