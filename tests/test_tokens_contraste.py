"""Contraste de los tokens que se usan como borde de estado.

WCAG 1.4.11 pide **3:1** para el límite de un componente de la interfaz. El
borde de advertencia es exactamente eso: la única señal visual de que un bloque
espera una decisión. `--color-warning` es un naranja pensado para relleno y como
borde daba 2,20:1 sobre blanco y 1,97:1 sobre el fondo elevado, por debajo del
mínimo: el aviso se veía igual que un bloque cualquiera.

Estos tests leen `ui/static/tokens.css` y calculan el contraste de verdad, en vez
de confiar en el número que dice un comentario. Un token que se cambia de valor
sin volver a medirlo rompe el test, que es lo que tiene que pasar.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CSS = (RAIZ / "ui" / "static" / "tokens.css").read_text(encoding="utf-8")

# El fondo sobre el que se apoya el borde de un aviso: `.aviso` usa --bg-raised.
FONDO_CLARO = "#F2F2F7"
FONDO_OSCURO = "#1C1C1E"


def _bloque(cabecera: str) -> str:
    """El cuerpo de un bloque de la hoja, desde su `{` hasta el `}` de columna 0."""
    encontrado = re.search(re.escape(cabecera) + r"\s*\{(.*?)\n\}", CSS, re.S)
    assert encontrado, f"tokens.css no tiene el bloque {cabecera!r}"
    return encontrado.group(1)


def _token(cuerpo: str, nombre: str) -> str:
    encontrado = re.search(rf"{re.escape(nombre)}\s*:\s*(#[0-9A-Fa-f]{{6}})", cuerpo)
    assert encontrado, f"el bloque no define {nombre}"
    return encontrado.group(1)


def _lineal(canal: int) -> float:
    c = canal / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _luminancia(color: str) -> float:
    r, g, b = (int(color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * _lineal(r) + 0.7152 * _lineal(g) + 0.0722 * _lineal(b)


def _contraste(uno: str, otro: str) -> float:
    a, b = _luminancia(uno), _luminancia(otro)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def test_el_borde_de_aviso_pasa_el_minimo_de_un_componente_en_los_dos_temas():
    """3:1 sobre el fondo elevado, que es donde se apoya el aviso."""
    casos = (
        ("claro", _bloque(":root"), FONDO_CLARO),
        ("oscuro", _bloque('html[data-theme="dark"]'), FONDO_OSCURO),
    )
    for tema, cuerpo, fondo in casos:
        borde = _token(cuerpo, "--borde-aviso")
        medido = _contraste(borde, fondo)
        assert medido >= 3.0, (
            f"en {tema}, --borde-aviso {borde} da {medido:.2f}:1 sobre {fondo}: "
            "por debajo del 3:1 de WCAG 1.4.11"
        )


def test_los_avisos_usan_el_token_de_borde_y_no_el_color_de_relleno():
    """El naranja de relleno no sirve como borde, y no se usa como tal."""
    assert "border-left: 3px solid var(--borde-aviso)" in CSS
    assert ".pendientes .avisa { border-left-color: var(--borde-aviso); }" in CSS
    assert "border-left: 3px solid var(--color-warning)" not in CSS


def test_el_texto_sobre_el_acento_pasa_aa_en_los_dos_temas():
    """El activo de la navegación es texto normal sobre el acento: AA pide 4,5:1.

    Con texto blanco el acento claro daba 4,02:1 y el oscuro 3,65:1, así que el
    elemento que marca dónde estás era el que peor se leía. Sobre `#007AFF` no
    hay color claro que llegue: el negro da 5,23:1 y el blanco se queda en 4,02.
    """
    casos = (
        ("claro", _bloque(":root")),
        ("oscuro", _bloque('html[data-theme="dark"]')),
    )
    for tema, cuerpo in casos:
        acento = _token(cuerpo, "--accent")
        texto = _token(cuerpo, "--texto-sobre-acento")
        medido = _contraste(texto, acento)
        assert medido >= 4.5, (
            f"en {tema}, --texto-sobre-acento {texto} sobre --accent {acento} "
            f"da {medido:.2f}:1: por debajo del 4,5:1 de AA para texto normal"
        )


def test_el_activo_de_la_navegacion_usa_el_token_y_no_blanco_fijo():
    """El activo ya no se rellena de acento: se marca con una barra de acento y
    un lavado de --text-primary.

    El relleno era el único bloque saturado del marco y pesaba más que cualquier
    cosa del contenido. Lo que se sigue fijando es que ningún color va escrito a
    mano, para que siga al tema y al preset: el lavado se hace con `color-mix`
    sobre --text-primary, que sirve en los dos temas (--bg-base en oscuro es
    negro y haría un agujero en la barra).
    """
    regla = re.search(r'nav a\[aria-current="page"\] \{(.*?)\}', CSS, re.S)
    assert regla, "no hay regla para el activo de la navegación"
    cuerpo = regla.group(1)

    assert "var(--accent)" in cuerpo, "la barra del activo perdió el acento"
    assert "var(--text-primary)" in cuerpo, "el lavado del activo perdió su token"
    assert "#fff" not in cuerpo and "white" not in cuerpo
    assert "background: var(--accent); color: #fff" not in CSS
    # El relleno de acento pedía texto oscuro; sin relleno, ese token ya no
    # pinta nada en la navegación.
    assert "background: var(--accent);" not in cuerpo


def test_el_tinte_de_aviso_se_ve_en_oscuro():
    """Al 10 % sobre negro el tinte da #1A0F00, luminancia 0,0054: no se ve.

    El borde naranja marca el estado, pero el tinte es lo que hace que el bloque
    se distinga de uno cualquiera. Al 20 % da #331E00, luminancia 0,0163, y el
    texto sigue a 15,83:1. El ratio de contraste no sirve para comparar tintes
    cerca del negro —se comprime—, así que lo que se fija es la mezcla medida.
    """
    cuerpo = _bloque('html[data-theme="dark"]')
    encontrado = re.search(
        r"--tinte-aviso:\s*color-mix\(in srgb,\s*var\(--color-warning\)\s*(\d+)%",
        cuerpo,
    )
    assert encontrado, "el bloque oscuro no declara --tinte-aviso"
    mezcla = int(encontrado.group(1))
    assert mezcla >= 18, (
        f"--tinte-aviso mezcla el {mezcla} % de aviso sobre negro: al 10 % da "
        "#1A0F00 y el bloque de aviso se ve como cualquier otro"
    )
