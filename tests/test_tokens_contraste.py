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


# --- El velo del fondo de un módulo -----------------------------------------
#
# Dentro de un módulo el color dejó de ir en las tarjetas y se fue a la página:
# `body.pantalla-*` mezcla el color del módulo con --bg-base. Ese fondo es el que
# se ve detrás de lo que no va dentro de una tarjeta —`h1`, `h2`, un `.meta`
# suelto—, así que el velo no puede comerse el AA.

# Todos los acentos que el usuario puede elegir. El velo de seis de los siete
# módulos sigue al acento, así que el peor caso no es un color: es el más oscuro
# en tema claro y el más claro en tema oscuro.
ACENTOS = sorted(set(re.findall(r"--accent:\s*(#[0-9A-Fa-f]{6})", CSS)))

# El mapa de tonos por módulo, tal como está declarado en `[data-tono="..."]`.
# Es la única fuente: el velo de la página y el punto del menú salen de aquí.
TONOS = re.findall(
    r'\[data-tono="([a-z]+)"\]\s*\{\s*--tono:\s*var\((--[a-z0-9-]+)\)', CSS
)


def _heredado(cuerpo: str, nombre: str) -> str:
    """El token del tema, o el de `:root` si ese tema no lo redefine.

    El bloque oscuro sólo repite lo que cambia de valor: `--color-success` no
    cambia, así que vive únicamente en `:root` y hay que heredarlo.
    """
    if re.search(rf"{re.escape(nombre)}\s*:\s*#[0-9A-Fa-f]{{6}}", cuerpo):
        return _token(cuerpo, nombre)
    return _token(_bloque(":root"), nombre)


def _porcentaje(cuerpo: str, nombre: str) -> float:
    encontrado = re.search(rf"{re.escape(nombre)}\s*:\s*([\d.]+)%", cuerpo)
    assert encontrado, f"el bloque no define {nombre} como porcentaje"
    return float(encontrado.group(1))


def _rgba(cuerpo: str, nombre: str) -> tuple[int, int, int, float]:
    encontrado = re.search(
        rf"{re.escape(nombre)}\s*:\s*rgba\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)",
        cuerpo,
    )
    assert encontrado, f"el bloque no define {nombre} como rgba()"
    r, g, b, a = encontrado.groups()
    return int(r), int(g), int(b), float(a)


def _a_rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _a_hex(rgb) -> str:
    return "#" + "".join(f"{round(c):02X}" for c in rgb)


def _mezcla(color: str, porcentaje: float, fondo: str) -> str:
    """`color-mix(in srgb, color P%, fondo)` resuelto, como lo hace el navegador."""
    p = porcentaje / 100
    return _a_hex(c * p + f * (1 - p) for c, f in zip(_a_rgb(color), _a_rgb(fondo)))


def _compone(texto: tuple[int, int, int, float], fondo: str) -> str:
    """El texto es rgba: se compone sobre el fondo antes de medir."""
    r, g, b, a = texto
    return _a_hex(
        c * a + f * (1 - a) for c, f in zip((r, g, b), _a_rgb(fondo))
    )


def test_el_velo_de_un_modulo_deja_el_texto_en_aa():
    """AA para el texto que se apoya en la página y no en una tarjeta.

    Se mide el velo ya resuelto, con el porcentaje de cada tema y con todos los
    tonos del mapa. `--accent` no es un color: es el preset que el usuario
    elija, así que ahí se recorren los ocho y el peor caso sale solo.
    """
    assert TONOS, "no hay mapa de tonos por módulo en tokens.css"
    casos = (
        ("claro", _bloque(":root")),
        ("oscuro", _bloque('html[data-theme="dark"]')),
    )
    for tema, cuerpo in casos:
        base = _token(cuerpo, "--bg-base")
        velo = _porcentaje(cuerpo, "--velo-modulo")
        for modulo, token in TONOS:
            colores = ACENTOS if token == "--accent" else [_heredado(cuerpo, token)]
            for color in colores:
                fondo = _mezcla(color, velo, base)
                for nivel in ("--text-primary", "--text-secondary"):
                    texto = _compone(_rgba(cuerpo, nivel), fondo)
                    medido = _contraste(texto, fondo)
                    assert medido >= 4.5, (
                        f"en {tema}, el velo de {modulo} ({token} {color}) da "
                        f"{fondo} y {nivel} encima sólo llega a {medido:.2f}:1: "
                        "el texto suelto de la página no pasa AA"
                    )


def test_el_velo_se_declara_en_los_dos_bloques_oscuros():
    """El mismo error que ya se pagó con los tintes, y que no se repite.

    Con «tema: sistema» el `<html>` no lleva `data-theme`, así que el tema oscuro
    entra por la media query. Si el velo sólo estuviera en `html[data-theme]`, se
    quedaría en el 6 % del tema claro y sobre negro no se vería.
    """
    claro = _porcentaje(_bloque(":root"), "--velo-modulo")
    oscuro = _porcentaje(_bloque('html[data-theme="dark"]'), "--velo-modulo")
    sistema = _porcentaje(
        _bloque('html:not([data-theme="light"])'), "--velo-modulo"
    )
    assert oscuro == sistema, (
        f"el tema oscuro elegido mezcla al {oscuro} % y el de sistema al "
        f"{sistema} %: son el mismo tema y tienen que coincidir"
    )
    assert oscuro > claro, (
        "en oscuro el velo mezcla sobre negro: con el mismo porcentaje que en "
        "claro no se ve"
    )


def test_dentro_de_un_modulo_las_tarjetas_no_llevan_tono():
    """El tono del módulo se fue a la página; las cajas vuelven a --bg-raised."""
    assert ".card.composicion, .card.tabla-posiciones, .card.grafico {" not in CSS
    assert ".card.formulario { background:" not in CSS
    assert re.search(r"\.card \{\s*background: var\(--bg-raised\)", CSS)


def test_la_portada_conserva_un_tono_por_bloque():
    """La portada es la excepción: ahí cada bloque es un módulo y el tono distingue."""
    for tinte in ("acento", "aviso", "cartera", "notas", "dias"):
        assert f".widget.tinte-{tinte} {{ background: var(--tinte-{tinte}); }}" in CSS


def test_el_body_y_el_menu_llevan_el_tono_del_modulo():
    """Sin `data-tono` no hay velo ni icono, y nada avisa.

    El `body` lleva además el cielo de la portada, y sólo la portada: `cielo`
    no está en el contexto de las demás pantallas, así que Jinja lo deja
    indefinido y el atributo no se pinta. Es lo que evita que un módulo herede
    el degradado de la portada.
    """
    base = (RAIZ / "ui" / "templates" / "base.html").read_text(encoding="utf-8")
    assert '<body data-tono="{{ activo }}"' in base
    assert 'data-tono="{{ m.nombre }}"' in base
    assert "nav a[data-tono] .icono { color: var(--tono); }" in CSS
    assert '{% if cielo %} data-cielo="{{ cielo.estado }}"' in base
    assert '{% if cielo.noche %} data-noche="si"{% endif %}' in base


def test_el_cielo_de_la_portada_va_por_estado_y_la_noche_manda():
    """Cuatro cielos, y la noche **después**: la especificidad es la misma.

    `body[data-cielo="nieve"]` y `body[data-noche]` valen lo mismo para el
    navegador —un elemento y un atributo—, así que sólo el orden del fichero
    decide cuál gana. Si la noche subiera arriba, una nevada a las once de la
    noche se pintaría de día.

    El velo del cielo se repite en los dos bloques oscuros por el mismo motivo
    que el del módulo: con «tema: sistema» el `<html>` no lleva `data-theme` y
    el 14 % del tema claro sobre negro no se ve.
    """
    for estado in ("sol", "nubes", "lluvia", "nieve"):
        assert re.search(
            rf'body\[data-cielo="{estado}"\]\s*\{{\s*--cielo-fondo:', CSS
        ), f"el cielo «{estado}» no declara su tono"
    assert re.search(r"body\[data-noche\]\s*\{\s*--cielo-fondo:", CSS), (
        "la noche no declara su tono"
    )
    # Se busca la regla, no la mención: el comentario de arriba nombra las dos
    # selectores y `str.index` encontraría esa cita antes que el código.
    regla_nieve = re.search(r'body\[data-cielo="nieve"\]\s*\{', CSS)
    regla_noche = re.search(r"body\[data-noche\]\s*\{", CSS)
    assert regla_nieve and regla_noche
    assert regla_noche.start() > regla_nieve.start(), (
        "la noche tiene que ir después de los cuatro estados: igual "
        "especificidad, así que el orden es lo único que la hace ganar"
    )
    # El degradado vive en su propia capa, no en el fondo del `body`: con el
    # degradado en el `body` la escena SVG —que va en `z-index: -1`— quedaba
    # detrás y no se veía. El usuario lo reportó: «un degradado de gris clarito a
    # negro», el degradado sin una sola nube.
    assert re.search(
        r"\.cielo-capa\s*\{[^}]*background:\s*linear-gradient\(", CSS
    ), "sin la capa del degradado los atributos no pintan nada"

    claro = _porcentaje(_bloque(":root"), "--velo-cielo")
    oscuro = _porcentaje(_bloque('html[data-theme="dark"]'), "--velo-cielo")
    sistema = _porcentaje(
        _bloque('html:not([data-theme="light"])'), "--velo-cielo"
    )
    assert oscuro == sistema, (
        f"el tema oscuro elegido mezcla al {oscuro} % y el de sistema al "
        f"{sistema} %: son el mismo tema y tienen que coincidir"
    )
    assert oscuro > claro, (
        "en oscuro el cielo mezcla sobre negro: con el mismo porcentaje que en "
        "claro no se ve"
    )


# --- El alto del cielo y la banda del título ---------------------------------
#
# La banda de la portada es `sticky` y llevaba `--bg-base` al 85 %. En el tema
# oscuro `--bg-base` es negro, así que el cielo del alto de la página quedaba
# tapado por un rectángulo opaco detrás del `h1`: el título se apoyaba en un
# cuadro negro. La banda toma ahora el color del alto del propio cielo, que es un
# token, y el texto se mide encima.


def _color(cuerpo: str, nombre: str) -> tuple[int, int, int, float]:
    """Un token de color del tema, como rgba: hex, `rgba()` o `var()` de otro.

    El bloque oscuro sólo repite lo que cambia de valor, así que se cae a `:root`
    cuando el tema no lo declara.
    """
    for bloque in (cuerpo, _bloque(":root")):
        encontrado = re.search(rf"{re.escape(nombre)}\s*:\s*([^;]+);", bloque)
        if not encontrado:
            continue
        valor = encontrado.group(1).strip()
        heredado = re.fullmatch(r"var\((--[a-z0-9-]+)\)", valor)
        if heredado:
            return _color(cuerpo, heredado.group(1))
        if valor.startswith("#"):
            return (*_a_rgb(valor), 1.0)
        r, g, b, a = re.fullmatch(
            r"rgba\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)", valor
        ).groups()
        return int(r), int(g), int(b), float(a)
    raise AssertionError(f"ningún bloque define {nombre}")


def _mezcla_alfa(color: tuple[int, int, int, float], porcentaje: float,
                 fondo: str) -> str:
    """`color-mix(in srgb, color P%, fondo)` con el color en rgba y el fondo opaco.

    Es la cuenta que hace el navegador: los canales se mezclan ponderados por su
    alfa y el resultado se compone sobre un fondo que no tiene transparencia.
    """
    r, g, b, a = color
    p = porcentaje / 100
    alfa = a * p + (1 - p)
    return _a_hex(
        (c * a * p + f * (1 - p)) / alfa for c, f in zip((r, g, b), _a_rgb(fondo))
    )


def _cielo_alto(cuerpo: str, estado: str) -> str:
    """`--cielo-alto` resuelto para un estado del cielo y un tema."""
    encontrado = re.search(
        rf'body\[data-cielo="{estado}"\]\s*\{{\s*--cielo-fondo:\s*var\((--[a-z0-9-]+)\)',
        CSS,
    )
    assert encontrado, f"el cielo «{estado}» no declara su tono"
    fondo = _color(cuerpo, encontrado.group(1))
    base = _a_hex(_color(cuerpo, "--cielo-base")[:3])
    return _mezcla_alfa(fondo, _porcentaje(cuerpo, "--velo-cielo"), base)


def test_la_banda_del_titulo_de_la_portada_toma_el_color_de_su_cielo():
    """El alto del cielo es un token y lo usan el degradado y la banda del título.

    Antes la banda mezclaba `--bg-base` al 85 %: en oscuro eso es negro, así que
    el `h1` de la portada se apoyaba en un rectángulo opaco que tapaba el cielo.
    Las demás pantallas no llevan `data-cielo` y conservan la banda de siempre.
    """
    regla = re.search(r"body\[data-cielo\]\s*\{(.*?)\n\}", CSS, re.S)
    assert regla, "tokens.css no tiene el bloque del cielo"
    cuerpo = regla.group(1)
    assert (
        "--cielo-alto: color-mix(in srgb, var(--cielo-fondo) "
        "calc(var(--velo-cielo) * var(--cielo-peso)), var(--cielo-base));" in cuerpo
    ), "el alto del cielo no es un token"
    assert "--cielo-peso: 2;" in cuerpo, "el cielo no declara su peso de día"
    capa = re.search(r"\.cielo-capa\s*\{(.*?)\}", CSS, re.S)
    assert capa, "tokens.css no tiene la capa del cielo"
    assert "var(--cielo-alto) 0%" in capa.group(1), "el degradado no usa el token"
    assert "var(--cielo-bajo) 100%" in capa.group(1), (
        "el cielo sigue apagándose a media altura en vez de cubrir la página"
    )
    assert re.search(r"body\[data-noche\]\s*\{[^}]*--cielo-peso:\s*3;", CSS), (
        "la noche no sube el peso del cielo"
    )

    banda = re.search(r"body\[data-cielo\] \.cabecera \{(.*?)\}", CSS, re.S)
    assert banda, "la banda del título de la portada no toma el color de su cielo"
    assert (
        "background: color-mix(in srgb, var(--cielo-alto) 85%, transparent);"
        in banda.group(1)
    )
    assert (
        "background: color-mix(in srgb, var(--bg-base) 85%, transparent);" in CSS
    ), "las demás pantallas perdieron su banda"


def test_el_titulo_de_la_portada_pasa_aa_sobre_la_banda_de_su_cielo():
    """La banda es opaca encima del cielo: el `h1` tiene que seguir en AA.

    Se mide el color de la banda ya resuelto —el alto del cielo— en los cuatro
    cielos y en los dos temas, con el texto compuesto encima.
    """
    casos = (
        ("claro", _bloque(":root")),
        ("oscuro", _bloque('html[data-theme="dark"]')),
    )
    for tema, cuerpo in casos:
        for estado in ("sol", "nubes", "lluvia", "nieve"):
            fondo = _cielo_alto(cuerpo, estado)
            texto = _compone(_rgba(cuerpo, "--text-primary"), fondo)
            medido = _contraste(texto, fondo)
            assert medido >= 4.5, (
                f"en {tema}, el título sobre la banda del cielo «{estado}» "
                f"({fondo}) sólo llega a {medido:.2f}:1"
            )


def test_todos_los_modulos_del_registro_tienen_tono():
    """Un módulo nuevo sin tono se quedaría sin velo y sin punto, en silencio."""
    from modules.registry import construir

    nombres = {m.nombre for m in construir(lambda: None)}
    declarados = {modulo for modulo, _ in TONOS}
    assert nombres <= declarados, (
        f"módulos sin tono en tokens.css: {sorted(nombres - declarados)}"
    )
