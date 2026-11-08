"""La auditoría de citas: qué frases entrecomilladas del texto **no aparecen** en los informes.

Lo que se fija acá son las reglas que pueden romperse en silencio, no el camino
feliz:

  - **La cita inventada de la corrida real de NVDA.** El oso atribuyó al
    sentimiento un mensaje bajista explícito («let the flush begin») cuando el
    informe tenía cero mensajes y un 403. Es el caso que da sentido al módulo y
    está escrito tal cual, con el informe tal como llega.
  - **Las cinco marcas de cita se leen**, y el apóstrofo no abre ninguna: sin esa
    regla el auditor inventaría citas al emparejar apóstrofos, que es el fallo
    contrario al que viene a arreglar.
  - **La afirmación es «no aparece en los informes», nunca «es falsa».** El campo
    se llama `sin_respaldo` y no hay ningún `falsa` ni `inventada` en la salida.
  - **Normalizar no es adivinar**: mayúsculas, tildes, espacios y las propias
    comillas sí; palabras sueltas y parecidos, no.
  - **Las citas cortas se cuentan aparte**, no se dan por buenas.
  - **Nunca lanza**: una entrada mala da un `error` en español y la forma de
    siempre.

Los valores esperados están escritos a mano; ninguno se copió de la salida de la
implementación.
"""

from __future__ import annotations

import pytest

from modules.trading import citas as c

# El informe de sentimiento tal como llega cuando StockTwits contesta 403: cero
# mensajes, la fuente vacía y el motivo escrito. Es el estado real de la corrida
# de NVDA en la que el oso se inventó la cita.
SENTIMIENTO_403 = {
    "ticker": "NVDA",
    "fuente": "",
    "mensajes": [],
    "recuento": {"alcista": 0, "bajista": 0, "neutral": 0, "sin_clasificar": 0},
    "error": "StockTwits no devolvió el flujo de NVDA: HTTP 403 Blocked",
}

INFORMES = {
    "tecnico": "El cierre fue $186,64 y el RSI está en 30,52.",
    "fundamentales": {"activos": "320.272 millones", "periodo": "2026-06-30"},
    "noticias": "NVIDIA presentó resultados el 6 de noviembre de 2026.",
    "sentimiento": SENTIMIENTO_403,
}


# --- Las cinco marcas --------------------------------------------------------


@pytest.mark.parametrize(
    "marca, texto",
    [
        ("comillas_angulares", "escribió «let the flush begin» y siguió"),
        ("comillas_inglesas", "escribió “let the flush begin” y siguió"),
        ("comillas_rectas", 'escribió "let the flush begin" y siguió'),
        ("comillas_simples", "escribió ‘let the flush begin’ y siguió"),
        ("comillas_simples_rectas", "escribió 'let the flush begin' y siguió"),
    ],
)
def test_cada_marca_de_cita_se_extrae(marca, texto):
    (cita,) = c.citas(texto)
    assert cita["texto"] == "let the flush begin"
    assert cita["marca"] == marca
    assert "escribió" in cita["contexto"]
    assert "siguió" in cita["contexto"]


def test_cada_cita_trae_las_tres_claves():
    (cita,) = c.citas("dijo «algo entre comillas»")
    assert set(cita) == {"texto", "marca", "contexto"}


def test_el_contexto_trae_la_cita_con_sus_comillas_y_las_palabras_de_alrededor():
    (cita,) = c.citas("y entonces el oso dijo «let the flush begin» en la ronda")
    assert "«let the flush begin»" in cita["contexto"]
    assert "oso" in cita["contexto"]


def test_varias_citas_en_el_mismo_texto_se_leen_en_orden():
    leidas = c.citas("dijo «la primera cosa» y luego «la segunda cosa»")
    assert [cita["texto"] for cita in leidas] == ["la primera cosa", "la segunda cosa"]


def test_una_cita_dentro_de_otra_se_lee_entera_desde_la_de_fuera():
    # Lo de dentro no se parte en dos: lo que se contrasta es la atribución
    # completa, que es la que se le atribuye a la fuente.
    (cita,) = c.citas("dijo «el analista escribió “no hay cambio” en la nota»")
    assert cita["marca"] == "comillas_angulares"
    assert "no hay cambio" in cita["texto"]


def test_una_comilla_sin_cerrar_no_inventa_una_cita():
    assert c.citas("dijo «esto no cierra") == []


def test_una_cita_vacia_no_es_una_cita():
    assert c.citas("dijo «» y nada más") == []


# --- El apóstrofo ------------------------------------------------------------


def test_dos_apostrofos_no_forman_una_cita():
    # Sin la regla del apóstrofo, el de «don't» abriría y el de «can't» cerraría,
    # y el auditor inventaría la cita «t y can» que nadie escribió.
    assert c.citas("don't y can't no son citas") == []


def test_una_cita_recta_simple_puede_llevar_un_apostrofo_dentro():
    (cita,) = c.citas("escribió 'don't stop believing' y siguió")
    assert cita["texto"] == "don't stop believing"


def test_una_comilla_doble_pegada_a_un_numero_no_abre_una_cita():
    # 12" son pulgadas, no una cita que se cierra en la comilla siguiente.
    (cita,) = c.citas('una pantalla de 12" y un "hola"')
    assert cita["texto"] == "hola"
    assert cita["marca"] == "comillas_rectas"
    assert '12"' in cita["contexto"]


# --- El respaldo -------------------------------------------------------------


def test_una_cita_que_esta_en_los_informes_tiene_respaldo():
    resultado = c.verificar_citas("dijo «el cierre fue $186,64»", INFORMES)
    (cita,) = resultado["citas"]
    assert cita["respaldada"] is True
    assert cita["donde"] == "tecnico"
    assert resultado["sin_respaldo"] == 0


def test_una_cita_que_no_esta_en_los_informes_no_tiene_respaldo():
    resultado = c.verificar_citas("dijo «let the flush begin»", INFORMES)
    (cita,) = resultado["citas"]
    assert cita["respaldada"] is False
    assert cita["donde"] == ""


def test_la_cita_inventada_de_la_corrida_real_de_nvda_se_marca():
    # La frase del oso, tal cual, contra el informe que tenía cero mensajes y un
    # 403. Ninguna cifra que auditar: esto es lo que la auditoría de números no
    # podía ver.
    texto = (
        "el sentimiento minorista no es neutral: incluye un mensaje bajista "
        "explícito («let the flush begin»), lo que sugiere cautela"
    )
    resultado = c.verificar_citas(texto, INFORMES)
    assert resultado["total"] == 1
    assert resultado["sin_respaldo"] == 1
    assert resultado["citas"][0]["texto"] == "let the flush begin"
    assert resultado["citas"][0]["respaldada"] is False


def test_el_respaldo_quiere_decir_que_el_informe_lo_contiene_no_que_sea_cierto():
    # «HTTP 403 Blocked» está en el informe de sentimiento: la auditoría dice que
    # el material lo contiene, no que sea una frase del mercado.
    resultado = c.verificar_citas('el informe dice «HTTP 403 Blocked»', INFORMES)
    assert resultado["citas"][0]["respaldada"] is True
    assert resultado["citas"][0]["donde"] == "sentimiento"


def test_una_cita_puede_estar_en_mas_de_un_informe():
    resultado = c.verificar_citas(
        "dijo «el cierre fue $186,64»",
        {"tecnico": "el cierre fue $186,64", "noticias": "el cierre fue $186,64"},
    )
    assert resultado["citas"][0]["donde"] == "tecnico, noticias"


def test_un_informe_que_llega_como_diccionario_tambien_se_contrasta():
    resultado = c.verificar_citas(
        "dijo «320.272 millones»", {"fundamentales": {"activos": "320.272 millones"}}
    )
    assert resultado["citas"][0]["respaldada"] is True
    assert resultado["citas"][0]["donde"] == "fundamentales"


def test_un_informe_que_llega_como_texto_tambien_se_contrasta():
    resultado = c.verificar_citas(
        "dijo «el cierre fue $186,64»", {"tecnico": "el cierre fue $186,64"}
    )
    assert resultado["citas"][0]["respaldada"] is True


# --- La normalización --------------------------------------------------------


def test_la_misma_cita_con_otra_caja_y_otros_acentos_se_reconoce():
    # El informe dice «NVIDIA presentó resultados»; la cita lo repite en
    # mayúsculas y sin tilde.
    resultado = c.verificar_citas("dijo «NVIDIA PRESENTO RESULTADOS»", INFORMES)
    assert resultado["citas"][0]["respaldada"] is True
    assert resultado["citas"][0]["donde"] == "noticias"


def test_la_misma_cita_con_otra_comilla_se_reconoce():
    informes = {"noticias": "El consejero dijo «no hay cambio de guía» en la llamada."}
    resultado = c.verificar_citas('y repitió "no hay cambio de guía"', informes)
    assert resultado["citas"][0]["respaldada"] is True
    assert resultado["citas"][0]["donde"] == "noticias"


def test_los_espacios_de_mas_no_cambian_la_cita():
    informes = {"noticias": "El consejero dijo no hay cambio de guía en la llamada."}
    resultado = c.verificar_citas("dijo «no hay   cambio\nde guía»", informes)
    assert resultado["citas"][0]["respaldada"] is True


def test_el_punto_de_la_frase_del_que_cita_no_cambia_la_cita():
    informes = {"noticias": "El consejero dijo no hay cambio de guía"}
    resultado = c.verificar_citas("dijo «no hay cambio de guía.»", informes)
    assert resultado["citas"][0]["respaldada"] is True


def test_una_cita_no_se_respalda_empezando_a_media_palabra():
    # «lzamiento de la cotización» no es una cita del informe: empieza dentro de
    # «alzamiento». Sin la condición de palabra, se respaldaría con media.
    informes = {"noticias": "el alzamiento de la cotización fue notable"}
    resultado = c.verificar_citas("dijo «lzamiento de la cotización»", informes)
    assert resultado["citas"][0]["respaldada"] is False


# --- El mínimo ---------------------------------------------------------------


def test_una_cita_mas_corta_que_el_minimo_no_se_audita_y_se_cuenta_aparte():
    # «sí» está en el informe, pero una cita de dos letras se respaldaría sola.
    # No se audita, y el lector tiene que saber que se saltó, no que pasó.
    informes = {"noticias": "El consejero dijo que sí a la compra."}
    resultado = c.verificar_citas("respondió «sí»", informes)
    assert resultado["citas"] == []
    assert resultado["total"] == 0
    assert resultado["sin_respaldo"] == 0
    assert resultado["omitidas"] == 1


def test_el_minimo_es_configurable():
    informes = {"noticias": "El consejero dijo que sí a la compra."}
    resultado = c.verificar_citas("respondió «sí»", informes, minimo=2)
    assert resultado["total"] == 1
    assert resultado["citas"][0]["respaldada"] is True
    assert resultado["omitidas"] == 0


def test_una_cita_sin_palabras_que_comparar_no_se_audita():
    resultado = c.verificar_citas("dijo «…»", INFORMES, minimo=0)
    assert resultado["total"] == 0
    assert resultado["omitidas"] == 1


# --- La forma y los conteos --------------------------------------------------


def test_los_conteos_cuadran():
    texto = "dijo «el cierre fue $186,64», que «let the flush begin» y «sí»"
    resultado = c.verificar_citas(texto, INFORMES)
    assert resultado["total"] == len(resultado["citas"]) == 2
    assert resultado["sin_respaldo"] == sum(
        1 for cita in resultado["citas"] if not cita["respaldada"]
    )
    assert resultado["sin_respaldo"] == 1
    assert resultado["omitidas"] == 1
    # Lo que se saltó no desaparece: se puede volver a contar.
    assert len(c.citas(texto)) == resultado["total"] + resultado["omitidas"]


def test_cada_cita_auditada_trae_las_tres_claves():
    resultado = c.verificar_citas("dijo «el cierre fue $186,64»", INFORMES)
    assert set(resultado["citas"][0]) == {"texto", "respaldada", "donde"}
    assert set(resultado) == {"citas", "total", "sin_respaldo", "omitidas", "error"}


def test_el_texto_vacio_no_tiene_citas_y_no_es_un_error():
    assert c.verificar_citas("", INFORMES) == {
        "citas": [],
        "total": 0,
        "sin_respaldo": 0,
        "omitidas": 0,
        "error": "",
    }


def test_sin_informes_ninguna_cita_tiene_respaldo_y_el_error_lo_dice():
    resultado = c.verificar_citas("dijo «el cierre fue $186,64»", {})
    assert resultado["citas"][0]["respaldada"] is False
    assert resultado["total"] == 1
    assert resultado["sin_respaldo"] == 1
    assert "informe" in resultado["error"]


def test_los_informes_vacios_cuentan_como_sin_informes():
    resultado = c.verificar_citas(
        "dijo «el cierre fue $186,64»", {"tecnico": "", "noticias": {}}
    )
    assert resultado["sin_respaldo"] == 1
    assert resultado["error"] != ""


# --- Nunca lanza -------------------------------------------------------------


def test_un_texto_que_no_es_texto_da_error_en_espanol():
    resultado = c.verificar_citas(None, INFORMES)
    assert resultado["error"] != ""
    assert resultado["citas"] == []
    assert resultado["total"] == 0


def test_unos_informes_que_no_son_diccionario_dan_error_en_espanol():
    resultado = c.verificar_citas("dijo «algo»", "no soy un diccionario")
    assert resultado["error"] != ""
    assert resultado["citas"] == []


def test_un_minimo_que_no_es_entero_se_rechaza():
    resultado = c.verificar_citas("dijo «algo»", INFORMES, minimo=12.5)
    assert resultado["error"] != ""
    assert resultado["citas"] == []


def test_un_minimo_booleano_se_rechaza():
    resultado = c.verificar_citas("dijo «algo»", INFORMES, minimo=True)
    assert resultado["error"] != ""


def test_un_minimo_negativo_se_rechaza():
    resultado = c.verificar_citas("dijo «algo»", INFORMES, minimo=-1)
    assert resultado["error"] != ""
    assert resultado["citas"] == []


def test_citas_nunca_lanza():
    assert c.citas(None) == []
    assert c.citas(123) == []
    assert c.citas("") == []


@pytest.mark.parametrize(
    "texto",
    ["", "sin comillas", "«", "»", "«»", '""', "''", "…", "«sin cierre"],
)
def test_textos_sin_citas_auditables(texto):
    assert c.verificar_citas(texto, INFORMES)["total"] == 0
