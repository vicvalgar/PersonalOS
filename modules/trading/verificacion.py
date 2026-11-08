"""La auditoría de cifras: qué números del texto **no aparecen** en los informes.

El debate (`modules/trading/debate.py`) escribe cuatro textos a partir de los
cuatro informes de los analistas. En la corrida real de L7 las cifras cuadraron
y aun así el debate rellenó **razones** que ningún informe sostenía. Esta capa
existe para que eso se vea: cada número del texto se contrasta contra los
informes y se dice cuáles están y cuáles no.

**La afirmación es «no aparece en los informes», nunca «es falso».** Este módulo
no sabe si un número es verdad: no tiene la contabilidad de NVIDIA ni la cotización
de nada. Sabe si el número está en el material que se le dio al modelo. Por eso
el campo se llama `sin_respaldo` y no hay ninguna `falsa` ni `inventada` en la
salida: un número sin respaldo puede ser correcto y aun así no estar sostenido
por los informes, y esa es exactamente la distinción que hay que poder mostrar.

Sin LLM, por definición: un modelo auditando a otro modelo no es una auditoría.
Esto es aritmética y cadenas de texto, y el resultado es el mismo siempre.

**Notación: la española y la inglesa están al revés, y es el único sitio donde un
error no se nota mirando la salida.** Reglas, en este orden:

  - Con **los dos** separadores, el **último** es el decimal:
    `1.234,56` → 1234,56 y `1,234.56` → 1234,56.
  - Con **varias comas**, son miles (inglés): `1,234,567` → 1234567.
  - Con **una sola coma y sin escala**, es decimal (español): `30,52` → 30,52.
  - Con **un punto seguido de exactamente tres dígitos**, son miles (español):
    `320.272` → 320272 y `3.000.000` → 3000000. La excepción es el número que
    empieza por `0.` (`0.001` es un decimal, no mil) y el que tiene cualquier
    otro número de decimales (`30.5219` es 30,5219).
  - Con **una sola coma seguida de exactamente tres dígitos y una escala**, la
    coma son miles: `320,272 millones` es 320272 × 10⁶, no 320,272 × 10⁶. Es la
    notación de los informes (`$320,272M`) y equivocarse acá es un error de mil
    veces que no se ve mirando la salida. Sin escala, `320,272` es 320,272.
  - `1,234` sin escala es ambiguo de verdad —1234 en inglés, 1,234 en español— y
    se lee **en español**, que es el idioma de los textos que se auditan. Queda
    escrito acá porque es una decisión, no un descuido.

**Escalas que se entienden**, y qué multiplican:

  ====================  ==========  ==========================================
  lo que se escribe     multiplica  nombre normalizado en `escala`
  ====================  ==========  ==========================================
  `mil`, `K`            10³         `"mil"`
  `millón`, `millones`,
  `M`, `MM`             10⁶         `"millon"`
  `mil millones`, `B`,
  `bn`                  10⁹         `"mil millones"`
  `billón`, `billones`,
  `T`                   10¹²        `"billon"`
  ====================  ==========  ==========================================

`B` es *billion* inglés, que es 10⁹ y no el «billón» español (10¹²): se
normaliza a `"mil millones"` para que no haya dos formas de decir lo mismo. Las
siglas se leen **en mayúscula**; `3 m` son metros y no se multiplica. `%` y el
símbolo de moneda van en el `texto` de la cifra pero no multiplican: un 9,27 %
es 9,27.

**Lo que no se audita, y por qué.** Un año no es una cifra del análisis, y una
fecha tampoco:

  - enteros de cuatro dígitos entre 1900 y 2100, sin separadores, sin escala y
    sin moneda ni porcentaje (`2026` en «6 de noviembre de 2026»);
  - `6 de noviembre de 2026`, `06/11/2026`, `2026-11-06` y las horas `HH:MM`,
    con todos los números que caigan dentro de esas fechas;
  - los números que están dentro de una URL (`…/why-nov-9-could-huge-210500172.html`).
    Un enlace no es una cifra, y los informes de noticias traen enlaces: sin esto,
    el `-210500172` de una URL cuenta como número del informe y cualquier `20`
    del debate queda «respaldado» por casualidad.

El precio de esa comodidad: un precio de 2050 se leería como año y no se
auditaría. Es el precio de no marcar como inventado cada año que se nombra, y
está escrito para que se pueda discutir.

**Los nombres de ventana y las cuentas de días tampoco se auditan**, y esta lista
es cerrada, no un principio general:

  - un número **inmediatamente precedido** por el nombre de un indicador —`SMA`,
    `EMA`, `RSI`, `MACD`, `Bollinger`—, con espacio o con guion (`SMA 200`,
    `SMA-200`);
  - un número **inmediatamente seguido** de `sesiones`, `períodos` (o `periodos`)
    o `días` (o `dias`): `200 sesiones`, `90 días`.

En los dos casos el número es el **nombre de una ventana o una cuenta**, no una
cifra del análisis. En la corrida real de NVDA las cuatro cifras marcadas eran
todas esto: «falta de datos sobre la SMA 200» no dice doscientos nada, nombra la
ventana de 200 sesiones. La palabra se mira entera: «suma 200» no es `SMA 200` y
se sigue auditando, y `SMA200` ni siquiera llega acá porque el número va pegado a
letras.

El precio de esta segunda comodidad: «hace 200 días» deja de auditarse aunque sea
una cifra. Es el mismo trueque que el de los años, y está escrito para que se
pueda discutir.

**La tolerancia es de redondeo, no de opinión.** `30,52` respalda a `30.5219`
porque es el mismo número redondeado; `32` no lo respalda. Es **relativa** al
valor del informe y por defecto del 1 % (`Decimal("0.01")`), configurable. Un
informe con `0` sólo respalda un `0`: el cero no tiene porcentaje.

`informes` acepta `dict` o `str` por clave, igual que `debate()`: un `dict` se
aplana a líneas `clave: valor` y un `str` se usa tal cual. Se aplana **todo** en
un texto por informe, y `donde` dice en cuál estaba. No se importa el
renderizador de `debate.py` a propósito: este módulo es aritmética pura y no
tiene por qué arrastrar el router.

**Nunca lanza.** Una entrada mala devuelve la forma de siempre con un `error` en
español y la auditoría vacía. Unos informes vacíos no son una excepción: no hay
contra qué contrastar, así que ninguna cifra tiene respaldo y el `error` lo dice.

Sin dependencias nuevas y sin imports cruzados entre módulos (ADR 003): sólo la
biblioteca estándar.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation, localcontext
from typing import Any

__all__ = ["cifras", "verificar", "ESCALAS", "TOLERANCIA"]

# Tolerancia por defecto: 1 % relativa al valor del informe. Es la que cubre un
# redondeo a dos decimales en cifras de decenas o centenas, y no cubre un número
# distinto.
TOLERANCIA = Decimal("0.01")

# Dígitos de la aritmética intermedia, los mismos que usan las cuentas de dinero.
PRECISION = 28

# Multiplicador de cada nombre normalizado de escala. `escala` en la salida es la
# clave, nunca la palabra literal: así «millones» y «M» no son dos cosas.
ESCALAS: dict[str, Decimal] = {
    "mil": Decimal("1000"),
    "millon": Decimal("1000000"),
    "mil millones": Decimal("1000000000"),
    "billon": Decimal("1000000000000"),
}

# La palabra escrita -> su nombre normalizado. Las siglas van aparte porque se
# leen en mayúscula (ver `_ESCALA_SIGLA`).
_NOMBRES = {
    "mil": "mil",
    "millon": "millon",
    "millón": "millon",
    "millones": "millon",
    "mil millones": "mil millones",
    "mil millón": "mil millones",
    "billon": "billon",
    "billón": "billon",
    "billones": "billon",
}

# Los meses, para reconocer una fecha escrita en español.
_MESES = (
    "enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre|"
    "octubre|noviembre|diciembre"
)

# Lo que no es una cifra del análisis: fechas y horas. Los números que caen
# dentro de estos tramos no se auditan.
_FECHAS = (
    re.compile(rf"\d{{1,2}}\s+de\s+(?:{_MESES})\s+(?:de\s+|del\s+)?\d{{4}}",
               re.IGNORECASE),
    re.compile(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}"),
    re.compile(r"\d{4}-\d{2}-\d{2}"),
    re.compile(r"\d{1,2}:\d{2}(?::\d{2})?"),
)

# Un año suelto: cuatro dígitos, sin nada más.
_ANO = re.compile(r"\d{4}")

# El corazón del número, en las tres formas que importan. El orden de las
# alternativas es el que hace que «1.234,56» se lea entero y no como «1.234».
_NUMERO = re.compile(
    r"(?<![\w.,])"
    r"(?P<crudo>"
    r"\d{1,3}(?:\.\d{3})+(?:,\d+)?"      # 320.272 / 1.234,56 / 3.000.000
    r"|\d{1,3}(?:,\d{3})+(?:\.\d+)?"     # 1,234.56 / 1,234,567
    r"|\d+(?:[.,]\d+)?"                  # 30,52 / 30.5219 / 320272
    r")"
    # Un dígito pegado por detrás no es una cifra completa: «30.521» de
    # «30.5219» no vale, y así el patrón retrocede al decimal.
    r"(?!\d)"
)

# Las escalas escritas con letras. Se prueban antes que las siglas y con
# `\b` al final para que «milímetros» no sea «mil».
_ESCALA_PALABRA = re.compile(
    r"\s*(?P<palabra>mil\s+millones|mil\s+mill[oó]n|millones|mill[oó]n|millon"
    r"|billones|bill[oó]n|billon|mil)\b",
    re.IGNORECASE,
)

# Las siglas, en mayúscula: `3 m` son metros.
_ESCALA_SIGLA = re.compile(r"\s*(?P<sigla>MM|bn|M|B|K|T)\b")

_SIGLAS = {
    "MM": "millon",
    "M": "millon",
    "bn": "mil millones",
    "B": "mil millones",
    "K": "mil",
    "T": "billon",
}

# El signo, pegado al número. El menos tipográfico (−, U+2212) y el guion largo
# (–) aparecen en los textos reales y son el mismo signo.
_SIGNOS = {"-": "-", "−": "-", "–": "-", "+": ""}

# El símbolo de moneda, pegado al número por delante.
_MONEDAS = "$€£¥"

# Los nombres de ventana y las cuentas de días: ver el docstring del módulo. Las
# dos listas son cerradas y en minúscula, que es como se comparan.
_INDICADORES = frozenset({"sma", "ema", "rsi", "macd", "bollinger"})
_CUENTAS = frozenset({"sesiones", "períodos", "periodos", "días", "dias"})


# --- La forma de la salida ---------------------------------------------------


def _vacio() -> dict:
    """La forma que devuelve `verificar()`, siempre la misma. Nunca lanza."""
    return {"cifras": [], "total": 0, "sin_respaldo": 0, "error": ""}


def _fallo(salida: dict, error: str) -> dict:
    """El único sitio que escribe `error`: así no hay dos formatos de fallo."""
    salida["error"] = error
    return salida


# --- Números -----------------------------------------------------------------


def _valor(crudo: str, *, con_escala: bool = False) -> Decimal | None:
    """El valor de un número escrito en notación española o inglesa.

    Las reglas están en el docstring del módulo. `con_escala` dice que detrás del
    número viene una escala (`millones`, `M`, …), y entonces una coma seguida de
    exactamente tres dígitos es separador de miles: `320,272 millones` son
    320272 millones, no 320,272 millones.

    `None` si no se puede leer, que sólo puede pasar con una cadena que el patrón
    no debería haber dejado pasar.
    """
    try:
        # «0.001» y «0,001» empiezan por cero: son decimales, no miles.
        if re.fullmatch(r"0[.,]\d+", crudo):
            return Decimal(crudo.replace(",", "."))

        punto = crudo.rfind(".")
        coma = crudo.rfind(",")
        if punto >= 0 and coma >= 0:
            # El último separador es el decimal; el otro, miles.
            limpio = (
                crudo.replace(".", "").replace(",", ".")
                if coma > punto
                else crudo.replace(",", "")
            )
        elif coma >= 0:
            # Varias comas son miles (inglés). Una sola es decimal (español),
            # salvo que sean tres dígitos y venga una escala: ahí son miles.
            grupos = crudo.split(",")
            miles = len(grupos) > 1 and all(len(g) == 3 for g in grupos[1:])
            if crudo.count(",") > 1 or (miles and con_escala):
                limpio = crudo.replace(",", "")
            else:
                limpio = crudo.replace(",", ".")
        elif punto >= 0:
            grupos = crudo.split(".")
            # Un punto seguido de exactamente tres dígitos es separador de miles.
            limpio = (
                crudo.replace(".", "")
                if all(len(grupo) == 3 for grupo in grupos[1:])
                else crudo
            )
        else:
            limpio = crudo
        return Decimal(limpio)
    except (InvalidOperation, ValueError):
        return None


def _escala(texto: str, desde: int) -> tuple[str, Decimal, int]:
    """La escala que sigue al número, si la hay: `(nombre, multiplicador, fin)`.

    Se prueba primero la palabra (`millones`) y después la sigla (`M`), y la
    sigla sólo en mayúscula. Sin escala devuelve `("", 1, desde)`.
    """
    encontrado = _ESCALA_PALABRA.match(texto, desde)
    if encontrado:
        palabra = re.sub(r"\s+", " ", encontrado.group("palabra").lower())
        nombre = _NOMBRES.get(palabra, "")
        if nombre:
            return nombre, ESCALAS[nombre], encontrado.end()
    encontrado = _ESCALA_SIGLA.match(texto, desde)
    if encontrado:
        nombre = _SIGLAS.get(encontrado.group("sigla"), "")
        if nombre:
            return nombre, ESCALAS[nombre], encontrado.end()
    return "", Decimal(1), desde


def _prefijo(texto: str, inicio: int) -> tuple[str, str, int]:
    """El signo y la moneda pegados por delante: `(texto, signo, inicio)`.

    Sólo cuenta lo que está **pegado** al número: en «3 - 5» el menos no es del
    5. Y un menos pegado a una letra tampoco es un signo: en
    «…/why-nov-9-could…» el guion separa palabras, no resta. La moneda puede ir
    antes del signo (`$-3`) o después (`-$3`).
    """
    desde = inicio
    signo = ""
    moneda = ""
    for _ in range(2):
        if desde > 0 and texto[desde - 1] in _MONEDAS and not moneda:
            moneda = texto[desde - 1]
            desde -= 1
        elif (
            desde > 0
            and texto[desde - 1] in _SIGNOS
            and not signo
            and (desde - 1 == 0 or not texto[desde - 2].isalnum())
        ):
            signo = _SIGNOS[texto[desde - 1]]
            desde -= 1
        else:
            break
    return texto[desde:inicio], signo, desde


# Lo que hace que un trozo de texto sea un enlace y no una cifra.
_URL = ("://", "www.", ".html", ".htm", ".php", ".aspx")


def _en_url(texto: str, inicio: int, fin: int) -> bool:
    """Si el número está dentro de una URL, no es una cifra.

    Se mira la palabra entera alrededor del número: un enlace no tiene espacios,
    así que la palabra es el enlace.
    """
    desde = inicio
    while desde > 0 and not texto[desde - 1].isspace():
        desde -= 1
    hasta = fin
    while hasta < len(texto) and not texto[hasta].isspace():
        hasta += 1
    palabra = texto[desde:hasta].lower()
    return any(marca in palabra for marca in _URL)


def _sufijo(texto: str, desde: int) -> tuple[str, int]:
    """El `%` que sigue al número, con o sin espacio: `("9,27 %", fin)`."""
    encontrado = re.match(r"\s?%", texto[desde:])
    if encontrado:
        return encontrado.group(0), desde + encontrado.end()
    return "", desde


def _contexto(texto: str, inicio: int, fin: int, ventana: int = 80) -> str:
    """Las palabras alrededor de la cifra, para poder identificarla.

    Hasta cinco palabras antes y dos después, en una línea. Si el corte de la
    ventana parte una palabra, esa palabra se descarta: un contexto que empieza
    por «ctivos» no identifica nada.
    """
    desde = max(0, inicio - ventana)
    antes = texto[desde:inicio]
    if desde > 0 and antes and not antes[0].isspace() and " " in antes:
        antes = antes.split(" ", 1)[1]
    despues = texto[fin:fin + ventana]
    palabras_antes = antes.replace("\n", " ").split()[-5:]
    palabras_despues = despues.replace("\n", " ").split()[:2]
    partes = palabras_antes + [texto[inicio:fin]] + palabras_despues
    return " ".join(partes).strip()


def _tramos_de_fecha(texto: str) -> list[tuple[int, int]]:
    """Los tramos del texto que son una fecha o una hora, y no una cifra."""
    tramos: list[tuple[int, int]] = []
    for patron in _FECHAS:
        for encontrado in patron.finditer(texto):
            tramos.append((encontrado.start(), encontrado.end()))
    return tramos


def _en_tramo(inicio: int, fin: int, tramos: list[tuple[int, int]]) -> bool:
    return any(inicio >= desde and fin <= hasta for desde, hasta in tramos)


def _nombre_o_cuenta(texto: str, inicio: int, fin: int, crudo: str = "") -> bool:
    """Si el número es el nombre de una ventana o una cuenta de días.

    La lista es la cerrada de `_INDICADORES` y `_CUENTAS` (ver el docstring del
    módulo): un número pegado por delante al nombre de un indicador o por detrás
    a `sesiones`, `períodos` o `días`. Se mira la palabra entera, no un trozo:
    «suma 200» no es `SMA 200`.

    Un número **con parte decimal es un valor, no un nombre de ventana**: las
    ventanas son enteras (14, 20, 50, 200). Sin esta salvedad, `RSI 30,52` se
    descartaba junto con `RSI 14`, y el valor del RSI es una de las cifras que
    más importa auditar.
    """
    if "." in crudo or "," in crudo:
        return False
    # Por delante: el nombre del indicador, con espacio o con guion.
    hasta = inicio
    while hasta > 0 and texto[hasta - 1].isspace():
        hasta -= 1
    if hasta > 0 and texto[hasta - 1] in "-–":
        hasta -= 1
    if hasta != inicio:
        desde = hasta
        while desde > 0 and texto[desde - 1].isalnum():
            desde -= 1
        if texto[desde:hasta].casefold() in _INDICADORES:
            return True

    # Por detrás: la cuenta de sesiones, períodos o días.
    desde = fin
    while desde < len(texto) and texto[desde].isspace():
        desde += 1
    if desde == fin:
        return False
    hasta = desde
    while hasta < len(texto) and texto[hasta].isalpha():
        hasta += 1
    return texto[desde:hasta].casefold() in _CUENTAS


def _es_ano(crudo: str, escala: str, prefijo: str, sufijo: str) -> bool:
    """Un entero de cuatro dígitos entre 1900 y 2100 es un año, no una cifra.

    Con escala (`2026 millones`), con moneda (`$2026`) o con porcentaje no lo es:
    ahí el número está diciendo otra cosa.
    """
    if escala or prefijo or sufijo or not _ANO.fullmatch(crudo):
        return False
    return 1900 <= int(crudo) <= 2100


def cifras(texto: str, *, excluir_nombres: bool = True) -> list[dict]:
    """Cada número del texto con lo necesario para identificarlo.

    Devuelve `[{"texto", "valor", "escala", "contexto"}]`, en el orden en que
    aparecen. `texto` es lo que se leyó, con su moneda, su signo, su escala y su
    `%`; `valor` es el `Decimal` ya multiplicado por la escala; `escala` es el
    nombre normalizado (`"mil"`, `"millon"`, `"mil millones"`, `"billon"` o `""`)
    y `contexto` son las palabras de alrededor.

    No se auditan los años sueltos ni los números que forman parte de una fecha
    o de una hora (ver el docstring del módulo). Nunca lanza: lo que no es texto
    devuelve una lista vacía.
    """
    if not isinstance(texto, str) or not texto:
        return []

    tramos = _tramos_de_fecha(texto)
    salida: list[dict] = []

    for encontrado in _NUMERO.finditer(texto):
        crudo = encontrado.group("crudo")
        escala, multiplicador, fin = _escala(texto, encontrado.end())
        valor = _valor(crudo, con_escala=bool(escala))
        if valor is None:
            continue

        moneda, signo, inicio = _prefijo(texto, encontrado.start())
        porcentaje, fin = _sufijo(texto, fin)

        # Un número pegado a letras («320abc») no es una cifra: es parte de un
        # identificador. Se descarta en vez de leer la mitad.
        if fin < len(texto) and (texto[fin].isalnum() or texto[fin] == "_"):
            continue
        if _es_ano(crudo, escala, moneda, porcentaje):
            continue
        if _en_tramo(inicio, fin, tramos):
            continue
        if _en_url(texto, inicio, fin):
            continue
        if excluir_nombres and _nombre_o_cuenta(texto, inicio, fin, crudo):
            continue

        with localcontext() as ctx:
            ctx.prec = PRECISION
            total = valor * multiplicador
        if signo:
            total = -total

        salida.append(
            {
                "texto": texto[inicio:fin],
                "valor": total,
                "escala": escala,
                "contexto": _contexto(texto, inicio, fin),
            }
        )
    return salida


# --- Informes ----------------------------------------------------------------


def _aplanar(valor: Any, sangria: int = 0) -> list[str]:
    """Un informe como líneas `clave: valor`, con los anidados indentados.

    No se resume nada: se cambia la forma, no el contenido. Un `None` se escribe
    «sin dato», que es lo que significa en los cuatro analistas.
    """
    prefijo = "  " * sangria
    if valor is None:
        return [f"{prefijo}sin dato"]
    if isinstance(valor, str):
        return [f"{prefijo}{valor.strip()}" if valor.strip() else f"{prefijo}sin dato"]
    if isinstance(valor, Mapping):
        if not valor:
            return [f"{prefijo}sin dato"]
        lineas: list[str] = []
        for clave, contenido in valor.items():
            if isinstance(contenido, (Mapping, list, tuple)):
                lineas.append(f"{prefijo}{clave}:")
                lineas.extend(_aplanar(contenido, sangria + 1))
            else:
                lineas.append(f"{prefijo}{clave}: {_texto(contenido)}")
        return lineas
    if isinstance(valor, (list, tuple)):
        if not valor:
            return [f"{prefijo}sin dato"]
        lineas = []
        for elemento in valor:
            lineas.extend(_aplanar(elemento, sangria))
        return lineas
    return [f"{prefijo}{_texto(valor)}"]


def _texto(valor: Any) -> str:
    if valor is None:
        return "sin dato"
    if isinstance(valor, str):
        return valor.strip() or "sin dato"
    return str(valor)


def _informes(informes: Mapping) -> dict[str, str]:
    """Cada informe como texto plano, con su clave. Un `str` se usa tal cual.

    Un informe que llega vacío —`""`, `{}`, `[]`, `None`— queda en `""` y no en
    «sin dato»: el hueco se dice al leer el resultado, no se rellena acá.
    """
    planos: dict[str, str] = {}
    for clave, contenido in informes.items():
        if isinstance(contenido, str):
            planos[str(clave)] = contenido.strip()
        elif contenido is None or (
            isinstance(contenido, (Mapping, list, tuple)) and not contenido
        ):
            planos[str(clave)] = ""
        else:
            planos[str(clave)] = "\n".join(_aplanar(contenido)).strip()
    return planos


# --- El contraste ------------------------------------------------------------


def _validar_tolerancia(tolerancia: object) -> str:
    """La tolerancia tiene que ser un `Decimal` no negativo.

    Un `float` se rechaza por la misma razón que en `indicadores.py`: ya perdió
    precisión antes de llegar, y acá decide si un número tiene respaldo.
    """
    if isinstance(tolerancia, bool) or isinstance(tolerancia, float):
        return (
            f"'tolerancia' tiene que ser Decimal, no {type(tolerancia).__name__}: "
            "un float ya perdió precisión"
        )
    if not isinstance(tolerancia, Decimal):
        return (
            f"'tolerancia' tiene que ser Decimal, no {type(tolerancia).__name__}"
        )
    if tolerancia < 0:
        return f"'tolerancia' no puede ser negativa, y llegó {tolerancia}"
    return ""


def _respalda(valor: Decimal, candidato: Decimal, tolerancia: Decimal) -> bool:
    """Si `candidato` (del informe) respalda a `valor` (del texto).

    La tolerancia es **relativa al valor del informe**, porque es el informe el
    que trae decimales que el texto redondeó. Un informe con `0` sólo respalda un
    `0`: el cero no tiene porcentaje.
    """
    if valor == candidato:
        return True
    if candidato == 0:
        return False
    with localcontext() as ctx:
        ctx.prec = PRECISION
        return abs(valor - candidato) <= tolerancia * abs(candidato)


def verificar(texto: str, informes: dict, *,
              tolerancia: Decimal = TOLERANCIA) -> dict:
    """Qué cifras del texto **no aparecen** en los informes.

    Devuelve `{"cifras", "total", "sin_respaldo", "error"}`, donde cada cifra es
    `{"texto", "valor", "respaldada", "donde"}` y `donde` es la clave del informe
    que la contiene (`"tecnico"`, `"fundamentales"`, …), `""` si no está en
    ninguno, o las claves separadas por coma si está en más de uno.

    `informes` es un `dict` con una entrada por analista; cada valor puede ser un
    `str` (se usa tal cual) o un `dict` (se aplana legible), igual que en
    `debate()`.

    `tolerancia` es la diferencia relativa que se acepta como redondeo, por
    defecto el 1 % (`Decimal("0.01")`). Es relativa al valor del informe.

    `respaldada` quiere decir «este número está en los informes», **no** «este
    número es verdad». Un número sin respaldo puede ser correcto y aun así no
    estar sostenido por el material que se le dio al modelo.

    Nunca lanza. Un texto vacío no tiene cifras y no es un error. Unos informes
    vacíos no tienen contra qué contrastar: ninguna cifra queda respaldada y el
    `error` lo dice.
    """
    salida = _vacio()
    try:
        if not isinstance(texto, str):
            return _fallo(
                salida,
                f"'texto' tiene que ser un texto, y llegó {type(texto).__name__}: "
                "no se audita nada",
            )
        if not isinstance(informes, Mapping):
            return _fallo(
                salida,
                f"'informes' tiene que ser un diccionario, y llegó "
                f"{type(informes).__name__}: no hay contra qué contrastar",
            )
        motivo = _validar_tolerancia(tolerancia)
        if motivo:
            return _fallo(salida, motivo)

        planos = _informes(informes)
        # Los números de cada informe, ya con su escala aplicada. Se calculan una
        # vez por informe y no una vez por cifra del texto.
        numeros = {
            clave: [cifra["valor"] for cifra in cifras(plano, excluir_nombres=False)]
            for clave, plano in planos.items()
        }

        auditadas: list[dict] = []
        for cifra in cifras(texto):
            donde = [
                clave
                for clave, valores in numeros.items()
                if any(_respalda(cifra["valor"], v, tolerancia) for v in valores)
            ]
            auditadas.append(
                {
                    "texto": cifra["texto"],
                    "valor": cifra["valor"],
                    "respaldada": bool(donde),
                    "donde": ", ".join(donde),
                }
            )

        salida["cifras"] = auditadas
        salida["total"] = len(auditadas)
        salida["sin_respaldo"] = sum(1 for c in auditadas if not c["respaldada"])

        if not any(plano.strip() for plano in planos.values()):
            return _fallo(
                salida,
                "no hay ningún informe contra el que contrastar: sin informes, "
                "ninguna cifra tiene respaldo",
            )
        return salida
    except Exception as exc:  # noqa: BLE001 - el contrato es no lanzar nunca
        return _fallo(salida, f"la verificación falló: {type(exc).__name__}: {exc}")
