"""La auditoría por instrumento: cada veredicto contra **sus** informes.

Lo que se fija acá son las reglas de T5 (S3, S4), no el camino feliz:

  - **La evidencia de un ticker son sus informes, y sólo los suyos.** Un número
    o una cita que está en el lote pero no en el ticker **no** respalda su
    veredicto. Es el cruce que T5 existe para impedir: sin esta regla, un lote de
    32 posiciones sería una sola bolsa de números donde cualquier cifra valida
    cualquier consejo, y la auditoría diría «todo respaldado» justo cuando el
    modelo cruzó los datos.
  - **La auditoría es la misma del camino de un instrumento.** El texto de cada
    ticker sale del mismo auditor y se lee igual que la sección
    `auditoria_cifras` / `auditoria_citas` de un informe. Si hubiera una segunda
    copia, el día que cambie una de las dos el lote diría otra cosa que el
    informe.
  - **Lo que no se auditó se informa, nunca se da por limpio.** Un ticker sin
    veredicto, un veredicto sin motivo o unos informes vacíos no están
    respaldados: están sin auditar, y `auditado`/`respaldado` en `False` lo dicen.
  - **Nunca lanza.** Una entrada mal formada vuelve con la forma de siempre y el
    `error` en español.

Todo es Python puro: no hay router, ni red, ni proveedor, porque las dos
auditorías no llaman a un modelo (L5). Los valores esperados están escritos a
mano; ninguno se copió de la salida de la implementación.
"""

from __future__ import annotations

import pytest

from modules.trading import service as s
from modules.trading import verificacion

# --- El lote de prueba -------------------------------------------------------

# Cada ticker lleva cifras y frases propias y distintas: son las que después se
# buscan en el veredicto del vecino para probar que no se cruzaron.
LOTE = {
    "NVDA": {
        "tecnico": "RSI 14 en 62,3; cierre 186,64; máximo 243,37.",
        "fundamentales": "Activos 320.272 M USD; ingresos 391.035 M USD.",
        "noticias": "Titular: el directorio aprueba la recompra de acciones.",
        "sentimiento": "Recuento: 12 alcistas, 4 bajistas.",
    },
    "AAPL": {
        "tecnico": "RSI 14 en 41,8; cierre 271,49; máximo 288,62.",
        "fundamentales": "Activos 364.980 M USD; ingresos 416.161 M USD.",
        "noticias": "Titular: lanza el servicio de suscripción el 2026-12-01.",
        "sentimiento": "Recuento: 7 alcistas, 9 bajistas.",
    },
    "PLTR": {
        "tecnico": "RSI 14 en 55,1; cierre 71,29; máximo 84,15.",
        "fundamentales": "Activos 6.803 M USD; ingresos 2.865 M USD.",
        "noticias": "Titular: firma el contrato de defensa el 2026-11-28.",
        "sentimiento": "Recuento: 21 alcistas, 2 bajistas.",
    },
}

# Cada motivo usa las cifras de su propio ticker. Es el caso sano: lo que se
# audita abajo es que las cifras ajenas no lo respalden.
VEREDICTOS = {
    "NVDA": {
        "veredicto": "vender",
        "motivo": "el cierre de 186,64 y el RSI de 62,3 ya lo descuentan",
    },
    "AAPL": {
        "veredicto": "comprar",
        "motivo": "el cierre de 271,49 sostiene el múltiplo",
    },
    "PLTR": {
        "veredicto": "mantener",
        "motivo": "el máximo de 84,15 queda lejos",
    },
}

# La cita que sólo está en los informes de NVDA.
CITA_DE_NVDA = "el directorio aprueba la recompra de acciones"


def resultado(veredictos: dict) -> dict:
    """Lo que devuelve `debate_lote()`, con lo mínimo que la auditoría lee."""
    return {"veredictos": veredictos, "faltantes": []}


def informes_del_lote_entero() -> dict:
    """Los informes de los tres tickers en un solo diccionario.

    Es la evidencia que T5 prohíbe: existe sólo para poder afirmar, en el mismo
    test, que con ella el veredicto cruzado habría quedado «respaldado» y la
    auditoría no habría visto nada.
    """
    return {
        f"{ticker}_{clave}": texto
        for ticker, informes in LOTE.items()
        for clave, texto in informes.items()
    }


def textos_sin_respaldo(auditoria: dict, campo: str) -> list[str]:
    """Lo que la auditoría marcó, en el orden en que lo escribió el modelo."""
    return [
        elemento["texto"]
        for elemento in auditoria[campo]
        if not elemento["respaldada"]
    ]


# --- Un instrumento: la misma auditoría del camino de uno --------------------


def test_un_solo_instrumento_se_audita_igual_que_el_camino_de_uno():
    """El texto de cada ticker es el de la sección del informe, palabra por palabra.

    Se afirma el texto entero y no un fragmento: si el lote tuviera su propio
    redactor, esto es lo que se rompe primero.
    """
    salida = s.auditar_lote(
        {"NVDA": LOTE["NVDA"]}, resultado({"NVDA": VEREDICTOS["NVDA"]})
    )

    entrada = salida["auditorias"]["NVDA"]
    assert entrada["auditoria_cifras"] == (
        "Auditoría de cifras: 2 cifras auditadas en 1 texto, 0 sin respaldo.\n"
        "- veredicto: 2 cifras auditadas, 0 sin respaldo."
    )
    assert entrada["auditoria_citas"] == (
        "Auditoría de citas: 0 citas auditadas en 1 texto, 0 sin respaldo.\n"
        "- veredicto: 0 citas auditadas, 0 sin respaldo."
    )
    assert salida["error"] == ""
    assert salida["total"] == 1
    assert salida["respaldados"] == ["NVDA"]
    assert salida["sin_respaldo"] == []
    assert salida["faltantes"] == []
    assert salida["sin_auditar"] == []


def test_la_entrada_de_un_ticker_trae_su_veredicto_su_motivo_y_sus_dos_auditorias():
    """La forma que T6 va a leer: sin esto no puede decir cuál está respaldado."""
    salida = s.auditar_lote(LOTE, resultado(VEREDICTOS))

    entrada = salida["auditorias"]["NVDA"]
    assert set(entrada) == {
        "ticker",
        "veredicto",
        "motivo",
        "cifras",
        "citas",
        "auditoria_cifras",
        "auditoria_citas",
        "auditado",
        "respaldado",
        "error",
    }
    assert entrada["ticker"] == "NVDA"
    assert entrada["veredicto"] == "vender"
    assert entrada["motivo"] == VEREDICTOS["NVDA"]["motivo"]
    assert entrada["auditado"] is True
    assert entrada["respaldado"] is True
    assert entrada["error"] == ""
    # El resultado de cada auditoría es el de siempre: el de `verificar()` y el
    # de `verificar_citas()`, con su detalle por cifra y por cita.
    assert entrada["cifras"] == {
        "cifras": [
            {
                "texto": "186,64",
                "valor": entrada["cifras"]["cifras"][0]["valor"],
                "respaldada": True,
                "donde": "tecnico",
            },
            {
                "texto": "62,3",
                "valor": entrada["cifras"]["cifras"][1]["valor"],
                "respaldada": True,
                "donde": "tecnico",
            },
        ],
        "total": 2,
        "sin_respaldo": 0,
        "error": "",
    }
    assert entrada["citas"] == {
        "citas": [],
        "total": 0,
        "sin_respaldo": 0,
        "omitidas": 0,
        "error": "",
    }


# --- Tres instrumentos: tres auditorías -------------------------------------


def test_tres_instrumentos_tienen_cada_uno_su_auditoria():
    salida = s.auditar_lote(LOTE, resultado(VEREDICTOS))

    assert list(salida["auditorias"]) == ["NVDA", "AAPL", "PLTR"]
    assert salida["total"] == 3
    assert salida["respaldados"] == ["NVDA", "AAPL", "PLTR"]
    assert salida["sin_respaldo"] == []
    assert salida["error"] == ""

    # Cada uno auditó sus propias cifras, y cada cifra se respalda en el informe
    # de su propio ticker: `donde` nunca nombra el informe de un vecino.
    for ticker, total in (("NVDA", 2), ("AAPL", 1), ("PLTR", 1)):
        entrada = salida["auditorias"][ticker]
        assert entrada["veredicto"] == VEREDICTOS[ticker]["veredicto"]
        assert entrada["cifras"]["total"] == total
        assert entrada["cifras"]["sin_respaldo"] == 0
        assert {c["donde"] for c in entrada["cifras"]["cifras"]} == {"tecnico"}
        assert all(c["respaldada"] for c in entrada["cifras"]["cifras"])


# --- El cruce: lo que T5 existe para impedir --------------------------------


def test_una_cifra_que_solo_esta_en_los_informes_de_otro_ticker_no_respalda():
    """La cifra de NVDA no valida el veredicto de AAPL.

    El control del final es el test de la regla: con la evidencia del lote
    entero, ese mismo veredicto habría quedado respaldado y la auditoría no
    habría marcado nada.
    """
    motivo_aapl = "el cierre de 186,64 y el RSI de 62,3 sostienen el múltiplo"
    veredictos = {
        "NVDA": VEREDICTOS["NVDA"],
        "AAPL": {"veredicto": "comprar", "motivo": motivo_aapl},
    }

    salida = s.auditar_lote(
        {"NVDA": LOTE["NVDA"], "AAPL": LOTE["AAPL"]}, resultado(veredictos)
    )

    # NVDA dice lo mismo que sus informes: no se marca nada.
    assert salida["auditorias"]["NVDA"]["cifras"]["sin_respaldo"] == 0
    assert salida["auditorias"]["NVDA"]["respaldado"] is True

    # AAPL repite las cifras de NVDA: ninguna de las dos está en sus informes.
    aapl = salida["auditorias"]["AAPL"]
    assert aapl["auditado"] is True
    assert aapl["respaldado"] is False
    assert aapl["cifras"]["total"] == 2
    assert aapl["cifras"]["sin_respaldo"] == 2
    assert textos_sin_respaldo(aapl["cifras"], "cifras") == ["186,64", "62,3"]
    assert [c["donde"] for c in aapl["cifras"]["cifras"]] == ["", ""]
    assert aapl["error"] == ""
    assert salida["sin_respaldo"] == ["AAPL"]
    assert salida["respaldados"] == ["NVDA"]

    # Control: con la evidencia del lote entero, este veredicto habría pasado.
    entero = verificacion.verificar(motivo_aapl, informes_del_lote_entero())
    assert entero["sin_respaldo"] == 0
    assert all(c["respaldada"] for c in entero["cifras"])


def test_una_cita_que_solo_esta_en_los_informes_de_otro_ticker_no_respalda():
    """La cita de NVDA no valida el veredicto de AAPL.

    Es la invención más grave del proyecto: poner una frase en boca de una fuente
    que no la dijo. Con la evidencia del lote entero, la frase existe en algún
    informe y la auditoría la daría por buena.
    """
    motivo_nvda = f"el gestor repite «{CITA_DE_NVDA}»"
    motivo_aapl = f"el gestor repite «{CITA_DE_NVDA}» para justificar la compra"
    veredictos = {
        "NVDA": {"veredicto": "vender", "motivo": motivo_nvda},
        "AAPL": {"veredicto": "comprar", "motivo": motivo_aapl},
    }

    salida = s.auditar_lote(
        {"NVDA": LOTE["NVDA"], "AAPL": LOTE["AAPL"]}, resultado(veredictos)
    )

    nvda = salida["auditorias"]["NVDA"]
    assert nvda["citas"]["total"] == 1
    assert nvda["citas"]["sin_respaldo"] == 0
    assert nvda["citas"]["citas"][0]["donde"] == "noticias"

    aapl = salida["auditorias"]["AAPL"]
    assert aapl["auditado"] is True
    assert aapl["respaldado"] is False
    assert aapl["citas"]["total"] == 1
    assert aapl["citas"]["sin_respaldo"] == 1
    assert textos_sin_respaldo(aapl["citas"], "citas") == [CITA_DE_NVDA]
    assert aapl["citas"]["citas"][0]["donde"] == ""
    assert salida["sin_respaldo"] == ["AAPL"]

    # Control: con la evidencia del lote entero la cita aparecería, y en el
    # informe de otro ticker.
    from modules.trading import citas as c

    entero = c.verificar_citas(motivo_aapl, informes_del_lote_entero())
    assert entero["sin_respaldo"] == 0
    assert entero["citas"][0]["donde"] == "NVDA_noticias"


# --- Lo que no tiene respaldo se marca --------------------------------------


def test_un_veredicto_con_una_cifra_que_ningun_informe_sostiene_se_marca():
    veredictos = {
        "NVDA": {"veredicto": "vender", "motivo": "el margen se hunde 9999999 %"},
    }

    salida = s.auditar_lote({"NVDA": LOTE["NVDA"]}, resultado(veredictos))

    entrada = salida["auditorias"]["NVDA"]
    assert entrada["auditado"] is True
    assert entrada["respaldado"] is False
    assert entrada["cifras"]["sin_respaldo"] == 1
    # El `%` va con la cifra: es parte de cómo la escribió el modelo.
    assert textos_sin_respaldo(entrada["cifras"], "cifras") == ["9999999 %"]
    # Se dice qué cifra y dónde se buscó, no un «hay algo mal».
    assert "9999999" in entrada["auditoria_cifras"]
    assert "sin respaldo" in entrada["auditoria_cifras"]
    assert salida["sin_respaldo"] == ["NVDA"]
    assert salida["respaldados"] == []


def test_un_veredicto_sin_motivo_queda_sin_auditar_y_no_se_da_por_limpio():
    """Sin el porqué no hay nada que contrastar: L11 lo dejó escrito para T5."""
    veredictos = {"NVDA": {"veredicto": "vender", "motivo": ""}}

    salida = s.auditar_lote({"NVDA": LOTE["NVDA"]}, resultado(veredictos))

    entrada = salida["auditorias"]["NVDA"]
    assert entrada["veredicto"] == "vender"
    assert entrada["auditado"] is False
    assert entrada["respaldado"] is False
    assert entrada["cifras"] is None
    assert entrada["citas"] is None
    assert "sin motivo" in entrada["error"]
    assert salida["sin_auditar"] == ["NVDA"]
    assert salida["respaldados"] == []


def test_un_veredicto_sin_informes_contra_los_que_contrastar_no_esta_limpio():
    """Los cuatro informes vacíos: la auditoría corre y dice que no hay contra qué."""
    vacios = {clave: "" for clave in LOTE["NVDA"]}
    veredictos = {"NVDA": VEREDICTOS["NVDA"]}

    salida = s.auditar_lote({"NVDA": vacios}, resultado(veredictos))

    entrada = salida["auditorias"]["NVDA"]
    assert entrada["auditado"] is False
    assert entrada["respaldado"] is False
    assert entrada["cifras"]["sin_respaldo"] == 2
    assert "no hay ningún informe contra el que contrastar" in entrada["error"]
    assert salida["sin_auditar"] == ["NVDA"]
    assert salida["respaldados"] == []


# --- El ticker sin veredicto ------------------------------------------------


def test_un_ticker_sin_veredicto_se_informa_y_no_se_da_por_limpio():
    """Tres pedidos, dos veredictos: el tercero se dice, no se rellena."""
    salida = s.auditar_lote(
        LOTE,
        resultado({"NVDA": VEREDICTOS["NVDA"], "AAPL": VEREDICTOS["AAPL"]}),
    )

    assert salida["total"] == 3
    assert salida["faltantes"] == ["PLTR"]
    assert salida["sin_auditar"] == ["PLTR"]
    assert salida["respaldados"] == ["NVDA", "AAPL"]

    pltr = salida["auditorias"]["PLTR"]
    assert pltr["veredicto"] == ""
    assert pltr["auditado"] is False
    assert pltr["respaldado"] is False
    assert pltr["cifras"] is None
    assert pltr["citas"] is None
    assert "no hay veredicto que auditar" in pltr["error"]


def test_un_veredicto_de_un_ticker_que_no_esta_en_el_lote_se_informa():
    """El modelo agregó un instrumento que nadie pidió: no hay informes suyos."""
    veredictos = {
        "NVDA": VEREDICTOS["NVDA"],
        "TSLA": {"veredicto": "comprar", "motivo": "el cierre de 186,64"},
    }

    salida = s.auditar_lote({"NVDA": LOTE["NVDA"]}, resultado(veredictos))

    assert salida["total"] == 2
    assert salida["respaldados"] == ["NVDA"]
    tsla = salida["auditorias"]["TSLA"]
    assert tsla["veredicto"] == "comprar"
    assert tsla["auditado"] is False
    assert tsla["respaldado"] is False
    assert tsla["cifras"] is None
    assert "no está en el lote" in tsla["error"]
    assert salida["sin_auditar"] == ["TSLA"]


# --- Una entrada mal formada no lanza ---------------------------------------


@pytest.mark.parametrize(
    ("lotes", "entrada", "fragmento"),
    [
        (
            [],
            {"veredictos": {}},
            "'lotes' tiene que ser un diccionario",
        ),
        (
            LOTE,
            "no es lo que devolvió el debate",
            "'resultado' tiene que ser lo que devolvió el debate",
        ),
        (
            LOTE,
            {},
            "'resultado' no trae 'veredictos'",
        ),
        (
            LOTE,
            {"veredictos": []},
            "'resultado' no trae 'veredictos'",
        ),
        (
            {},
            {"veredictos": {}},
            "no se pidió ningún instrumento",
        ),
        (
            {"": LOTE["NVDA"]},
            {"veredictos": {}},
            "no tiene ticker",
        ),
        (
            {"nvda": LOTE["NVDA"], "NVDA": LOTE["NVDA"]},
            {"veredictos": {}},
            "aparece dos veces en el lote",
        ),
        (
            {"NVDA": "no son informes"},
            {"veredictos": {}},
            "tienen que ser un diccionario",
        ),
        (
            LOTE,
            {"veredictos": {"": VEREDICTOS["NVDA"]}},
            "un veredicto llegó sin ticker",
        ),
        (
            LOTE,
            {"veredictos": {"NVDA": "vender"}},
            "el veredicto de NVDA tiene que ser un diccionario",
        ),
    ],
)
def test_una_entrada_mal_formada_no_lanza_y_dice_su_error(lotes, entrada, fragmento):
    salida = s.auditar_lote(lotes, entrada)

    assert fragmento in salida["error"]
    # Nada se auditó, y nada se da por respaldado.
    assert salida["auditorias"] == {}
    assert salida["total"] == 0
    assert salida["respaldados"] == []
    assert salida["sin_respaldo"] == []
    assert salida["faltantes"] == []
    assert salida["sin_auditar"] == []


def test_el_lote_normaliza_el_ticker_a_mayusculas():
    """`debate_lote()` devuelve los tickers en mayúsculas: un lote en minúsculas
    tiene que encontrar los suyos igual."""
    salida = s.auditar_lote(
        {"nvda": LOTE["NVDA"]}, resultado({"NVDA": VEREDICTOS["NVDA"]})
    )

    assert list(salida["auditorias"]) == ["NVDA"]
    assert salida["auditorias"]["NVDA"]["respaldado"] is True
    assert salida["error"] == ""


def test_la_auditoria_no_cambia_el_lote_que_recibe():
    """Se audita lo que hay: el lote y el resultado quedan como llegaron."""
    lotes = {"NVDA": dict(LOTE["NVDA"])}
    entrada = resultado({"NVDA": dict(VEREDICTOS["NVDA"])})

    s.auditar_lote(lotes, entrada)

    assert lotes == {"NVDA": LOTE["NVDA"]}
    assert entrada == resultado({"NVDA": VEREDICTOS["NVDA"]})
