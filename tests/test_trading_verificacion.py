"""La auditoría de cifras: qué números del texto **no aparecen** en los informes.

Lo que se fija acá son las reglas que pueden romperse en silencio, no el camino
feliz:

  - **La notación española y la inglesa se leen al revés.** `320.272` son
    trescientos veinte mil doscientos setenta y dos y `30,52` son treinta coma
    cinco dos; en inglés es al contrario. Es el único sitio donde un error no se
    nota mirando la salida, así que se fija con los cuatro casos escritos a mano.
  - **La afirmación es «no aparece en los informes», nunca «es falsa».** El
    módulo no sabe si un número es verdad; sabe si tiene respaldo. El campo se
    llama `sin_respaldo` y no hay ningún `falsa` ni `inventada` en la salida.
  - **La tolerancia es de redondeo**, no de opinión: `30,52` respalda a
    `30.5219` porque es el mismo número redondeado, y no respalda a `32`.
  - **Las fechas y los años no se auditan.** `2026` en «6 de noviembre de 2026»
    no es una cifra del análisis.
  - **Los nombres de ventana tampoco.** `200` en «falta de datos sobre la SMA
    200» es el nombre de una ventana y no una cifra: en la corrida real de NVDA
    las cuatro cifras marcadas eran todas esto. La lista de lo que se excluye es
    cerrada y está escrita en el docstring del módulo; un `200` de verdad se
    sigue auditando.
  - **Nunca lanza**: una entrada mala da un `error` en español y la forma de
    siempre.

Los valores esperados están escritos a mano; ninguno se copió de la salida de
la implementación.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from modules.trading import verificacion as v

# --- Notación: español contra inglés ----------------------------------------


def test_punto_como_separador_de_miles_es_notacion_espanola():
    # 320.272 es trescientos veinte mil doscientos setenta y dos, no 320,272.
    assert v.cifras("activos de 320.272")[0]["valor"] == Decimal("320272")
    assert v.cifras("3.000.000")[0]["valor"] == Decimal("3000000")


def test_coma_con_tres_digitos_y_escala_es_separador_de_miles():
    # «320,272 millones» es 320272 × 10⁶, no 320,272 × 10⁶: la notación de los
    # informes ($320,272M). Equivocarse acá es un error de mil veces.
    assert v.cifras("320,272 millones")[0]["valor"] == Decimal("320272000000")
    # Sin escala, la misma coma es decimal: son 320,272.
    assert v.cifras("320,272")[0]["valor"] == Decimal("320.272")
    # Y con dos decimales la escala no cambia nada: 30,52 millones.
    assert v.cifras("30,52 millones")[0]["valor"] == Decimal("30520000")


def test_coma_como_separador_decimal_es_notacion_espanola():
    assert v.cifras("el RSI está en 30,52")[0]["valor"] == Decimal("30.52")


def test_notacion_espanola_completa_con_miles_y_decimales():
    assert v.cifras("1.234,56 euros")[0]["valor"] == Decimal("1234.56")


def test_notacion_inglesa_completa_con_miles_y_decimales():
    assert v.cifras("1,234.56 dollars")[0]["valor"] == Decimal("1234.56")


def test_punto_con_cuatro_decimales_es_decimal_ingles():
    # Un cierre de 30,5219 escrito en inglés no son 305.219.
    assert v.cifras("30.5219")[0]["valor"] == Decimal("30.5219")


def test_cero_punto_cero_cero_uno_no_es_mil():
    # «0.001» empieza por cero: es un decimal, no un separador de miles.
    assert v.cifras("0.001")[0]["valor"] == Decimal("0.001")


def test_varios_puntos_son_miles():
    assert v.cifras("3.000.000")[0]["valor"] == Decimal("3000000")


def test_el_signo_menos_unicode_se_lee_como_menos():
    # Los informes usan el menos tipográfico (−, U+2212), no el guion.
    assert v.cifras("cayó −53,16 %")[0]["valor"] == Decimal("-53.16")


# --- La forma de cada cifra --------------------------------------------------


def test_cada_cifra_trae_su_texto_su_escala_y_su_contexto():
    (cifra,) = v.cifras("los activos de 320,272 millones subieron")
    assert cifra["texto"] == "320,272 millones"
    assert cifra["valor"] == Decimal("320272000000")
    assert cifra["escala"] == "millon"
    assert "activos" in cifra["contexto"]
    assert "320,272 millones" in cifra["contexto"]


def test_una_cifra_sin_escala_la_declara_vacia():
    (cifra,) = v.cifras("el cierre fue 186,64")
    assert cifra["escala"] == ""
    assert cifra["valor"] == Decimal("186.64")


def test_el_porcentaje_va_en_el_texto_pero_no_multiplica():
    (cifra,) = v.cifras("subió 9,27 %")
    assert cifra["texto"] == "9,27 %"
    assert cifra["valor"] == Decimal("9.27")


def test_el_simbolo_de_moneda_va_en_el_texto():
    (cifra,) = v.cifras("cerró en $186,64")
    assert cifra["texto"] == "$186,64"
    assert cifra["valor"] == Decimal("186.64")


# --- Escalas ----------------------------------------------------------------


def test_millones_multiplica_por_un_millon():
    (cifra,) = v.cifras("320,272 millones")
    assert cifra["valor"] == Decimal("320272000000")
    assert cifra["escala"] == "millon"


def test_mil_multiplica_por_mil():
    (cifra,) = v.cifras("306 mil acciones")
    assert cifra["valor"] == Decimal("306000")
    assert cifra["escala"] == "mil"


def test_mil_millones_es_diez_elevado_a_nueve():
    (cifra,) = v.cifras("320 mil millones")
    assert cifra["valor"] == Decimal("320000000000")
    assert cifra["escala"] == "mil millones"


def test_siglas_m_y_b_multiplican():
    assert v.cifras("activos de 320M")[0]["valor"] == Decimal("320000000")
    assert v.cifras("ingresos de 50B")[0]["valor"] == Decimal("50000000000")


def test_la_m_minuscula_no_es_una_escala():
    # «3 m» son metros, no millones: las siglas se leen en mayúscula.
    (cifra,) = v.cifras("3 m de distancia")
    assert cifra["valor"] == Decimal("3")
    assert cifra["escala"] == ""


# --- Fechas y años ----------------------------------------------------------


def test_un_ano_en_una_fecha_no_se_audita():
    valores = [c["valor"] for c in v.cifras("el 6 de noviembre de 2026, cierre 186,64")]
    assert Decimal("2026") not in valores
    assert Decimal("6") not in valores
    assert Decimal("186.64") in valores


def test_un_ano_suelto_no_se_audita():
    assert v.cifras("en 2026") == []


def test_una_fecha_iso_no_se_audita():
    assert v.cifras("al 2026-11-06") == []


def test_una_fecha_con_barras_no_se_audita():
    assert v.cifras("el 06/11/2026") == []


def test_un_numero_dentro_de_una_url_no_se_audita():
    # Los informes de noticias traen enlaces. En la corrida real de NVDA, el
    # «…/why-nov-9-could-huge-210500172.html» se leía como el número
    # −210500172 y cualquier «20» del debate quedaba respaldado por casualidad.
    assert v.cifras("https://finance.yahoo.com/a/why-nov-9-could-huge-210500172.html") == []
    assert v.cifras("ver https://x.com/2026/11/06") == []


def test_un_guion_pegado_a_una_letra_no_es_un_signo_menos():
    # En «nov-9» el guion separa palabras: el 9 es positivo.
    (cifra,) = v.cifras("nov-9")
    assert cifra["valor"] == Decimal("9")


def test_un_ano_con_escala_si_se_audita():
    # «2026 millones» es una cifra, no un año.
    (cifra,) = v.cifras("facturó 2026 millones")
    assert cifra["valor"] == Decimal("2026000000")


# --- Nombres de ventana y cuentas de días -----------------------------------


def test_un_numero_precedido_por_el_nombre_de_un_indicador_no_se_audita():
    # La frase de la corrida real de NVDA: el 200 no es una cifra, es el nombre
    # de la ventana.
    assert v.cifras("falta de datos sobre la SMA 200") == []
    assert v.cifras("el EMA 20 cruza el SMA-50") == []
    assert v.cifras("el RSI 14 está alto") == []
    assert v.cifras("el MACD 12 no confirma") == []
    assert v.cifras("Bollinger 20") == []


def test_un_numero_seguido_de_sesiones_periodos_o_dias_no_se_audita():
    assert v.cifras("la media de 200 sesiones") == []
    assert v.cifras("en los últimos 90 días") == []
    assert v.cifras("en 12 períodos") == []
    assert v.cifras("en 12 periodos") == []


def test_un_200_de_verdad_se_sigue_auditando():
    # El precio, el importe y el porcentaje no son nombres de ventana.
    (cifra,) = v.cifras("cerró en $200")
    assert cifra["valor"] == Decimal("200")
    (cifra,) = v.cifras("200 millones de dólares")
    assert cifra["valor"] == Decimal("200000000")
    (cifra,) = v.cifras("subió 200 %")
    assert cifra["valor"] == Decimal("200")


def test_el_nombre_del_indicador_no_se_come_la_cifra_que_lo_sigue():
    # «RSI» nombra el indicador; 30,52 es su valor y se audita.
    (cifra,) = v.cifras("el RSI está en 30,52")
    assert cifra["valor"] == Decimal("30.52")


def test_una_palabra_parecida_a_un_indicador_no_excluye_nada():
    # La lista es cerrada y la palabra se mira entera: «suma» no es «SMA».
    (cifra,) = v.cifras("la suma 200 no es un nombre de ventana")
    assert cifra["valor"] == Decimal("200")


def test_un_numero_pegado_al_nombre_del_indicador_sigue_siendo_un_identificador():
    # «SMA200» no es una cifra de 200: va pegado a letras y se descarta entero.
    assert v.cifras("SMA200") == []


# --- verificar: el respaldo -------------------------------------------------


INFORMES = {
    "tecnico": {"cierre": Decimal("186.64"), "rsi_14": Decimal("30.5219")},
    "fundamentales": {
        "activos": {"actual": Decimal("320272000000"), "previo": Decimal("206803000000")},
        "periodo": "2026-06-30",
    },
    "noticias": "NVIDIA presentó resultados.",
    "sentimiento": "",
}


def test_una_cifra_que_esta_en_los_informes_tiene_respaldo():
    resultado = v.verificar("los activos son 320,272 millones", INFORMES)
    (cifra,) = resultado["cifras"]
    assert cifra["respaldada"] is True
    assert cifra["donde"] == "fundamentales"
    assert resultado["sin_respaldo"] == 0


def test_una_cifra_que_no_esta_en_los_informes_no_tiene_respaldo():
    resultado = v.verificar("el P/E es 100", INFORMES)
    (cifra,) = resultado["cifras"]
    assert cifra["respaldada"] is False
    assert cifra["donde"] == ""


def test_un_nombre_de_ventana_no_llega_a_la_auditoria():
    # La falsa alarma de la corrida real: no hay nada que marcar porque no hay
    # ninguna cifra que auditar.
    resultado = v.verificar("falta de datos sobre la SMA 200", INFORMES)
    assert resultado["cifras"] == []
    assert resultado["total"] == 0
    assert resultado["sin_respaldo"] == 0


def test_el_redondeo_dentro_de_la_tolerancia_cuenta_como_respaldo():
    # 30,52 es 30.5219 redondeado: el mismo número, no otro.
    resultado = v.verificar("el RSI está en 30,52", INFORMES)
    (cifra,) = resultado["cifras"]
    assert cifra["respaldada"] is True
    assert cifra["donde"] == "tecnico"


def test_fuera_de_la_tolerancia_no_hay_respaldo():
    resultado = v.verificar("el RSI está en 32", INFORMES)
    (cifra,) = resultado["cifras"]
    assert cifra["respaldada"] is False


def test_la_tolerancia_es_configurable():
    # 30,52 contra 30.5219 difiere en 0,0019, que es 0,000062 del valor del
    # informe. Con una tolerancia de una milésima (0,0001) todavía alcanza; con
    # una de una cienmilésima (0,00001) ya no.
    assert v.verificar("el RSI está en 30,52", INFORMES,
                       tolerancia=Decimal("0.0001"))["cifras"][0]["respaldada"] is True
    assert v.verificar("el RSI está en 30,52", INFORMES,
                       tolerancia=Decimal("0.00001"))["cifras"][0]["respaldada"] is False


def test_un_informe_que_llega_como_texto_tambien_se_contrasta():
    resultado = v.verificar("cerró en 186,64", {"tecnico": "cierre: 186.64"})
    assert resultado["cifras"][0]["respaldada"] is True
    assert resultado["cifras"][0]["donde"] == "tecnico"


def test_un_informe_que_llega_como_diccionario_tambien_se_contrasta():
    resultado = v.verificar("cerró en 186,64",
                            {"tecnico": {"cierre": Decimal("186.64")}})
    assert resultado["cifras"][0]["respaldada"] is True


def test_una_cifra_puede_estar_en_mas_de_un_informe():
    resultado = v.verificar("186,64", {"tecnico": "186.64", "noticias": "186.64"})
    assert resultado["cifras"][0]["donde"] == "tecnico, noticias"


def test_las_cifras_de_un_informe_no_se_confunden_con_sus_anos():
    # El año del periodo no respalda una cifra 2026 del texto.
    resultado = v.verificar("facturó 2026 millones", INFORMES)
    assert resultado["cifras"][0]["respaldada"] is False


# --- verificar: la forma y los conteos --------------------------------------


def test_los_conteos_cuadran():
    texto = "activos de 320,272 millones, cierre 186,64 y un P/E de 100"
    resultado = v.verificar(texto, INFORMES)
    assert resultado["total"] == len(resultado["cifras"]) == 3
    assert resultado["sin_respaldo"] == sum(
        1 for cifra in resultado["cifras"] if not cifra["respaldada"]
    )
    assert resultado["sin_respaldo"] == 1


def test_cada_cifra_auditada_trae_las_cuatro_claves():
    resultado = v.verificar("cierre 186,64", INFORMES)
    assert set(resultado["cifras"][0]) == {"texto", "valor", "respaldada", "donde"}
    assert set(resultado) == {"cifras", "total", "sin_respaldo", "error"}


def test_el_texto_vacio_no_tiene_cifras_y_no_es_un_error():
    resultado = v.verificar("", INFORMES)
    assert resultado == {"cifras": [], "total": 0, "sin_respaldo": 0, "error": ""}


def test_sin_informes_ninguna_cifra_tiene_respaldo_y_el_error_lo_dice():
    resultado = v.verificar("cierre 186,64", {})
    assert resultado["cifras"][0]["respaldada"] is False
    assert resultado["total"] == 1
    assert resultado["sin_respaldo"] == 1
    assert "informe" in resultado["error"]


def test_los_informes_vacios_cuentan_como_sin_informes():
    resultado = v.verificar("cierre 186,64", {"tecnico": "", "noticias": {}})
    assert resultado["sin_respaldo"] == 1
    assert resultado["error"] != ""


# --- Nunca lanza ------------------------------------------------------------


def test_un_texto_que_no_es_texto_da_error_en_espanol():
    resultado = v.verificar(None, INFORMES)
    assert resultado["error"] != ""
    assert resultado["cifras"] == []
    assert resultado["total"] == 0


def test_unos_informes_que_no_son_diccionario_dan_error_en_espanol():
    resultado = v.verificar("186,64", "no soy un diccionario")
    assert resultado["error"] != ""
    assert resultado["cifras"] == []


def test_una_tolerancia_float_se_rechaza():
    resultado = v.verificar("186,64", INFORMES, tolerancia=0.01)
    assert resultado["error"] != ""
    assert "float" in resultado["error"]


def test_una_tolerancia_negativa_se_rechaza():
    resultado = v.verificar("186,64", INFORMES, tolerancia=Decimal("-0.01"))
    assert resultado["error"] != ""
    assert resultado["cifras"] == []


def test_cifras_nunca_lanza():
    assert v.cifras(None) == []
    assert v.cifras(123) == []
    assert v.cifras("") == []


@pytest.mark.parametrize("texto", ["", "sin números", "…", "2026", "6 de mayo de 2026"])
def test_textos_sin_cifras_auditables(texto):
    assert v.verificar(texto, INFORMES)["total"] == 0


def test_el_valor_de_un_indicador_se_audita_aunque_el_nombre_vaya_pegado():
    """`RSI 30,52` es el valor del RSI, no el nombre de la ventana.

    Las ventanas son enteras (14, 20, 50, 200); un número con parte decimal es
    un valor. Sin esta salvedad la exclusión de nombres de ventana se llevaba
    por delante una de las cifras que más importa auditar.
    """
    assert [c["texto"] for c in v.cifras("RSI 30,52")] == ["30,52"]
    assert [c["texto"] for c in v.cifras("RSI 30.52")] == ["30.52"]
    # Y la ventana entera sigue fuera, que es para lo que existe la exclusión.
    assert v.cifras("RSI 14") == []
    assert v.cifras("SMA 200") == []


def test_la_ventana_del_informe_sostiene_la_ventana_del_texto():
    """«SMA de 50» se audita; «SMA 50» del informe tiene que poder sostenerlo.

    La exclusión de nombres de ventana es una regla de lectura del texto que se
    audita, no de la fuente. Aplicada a los dos lados, el 50 del toro se quedaba
    sin contra qué contrastar y salía «sin respaldo» — un falso positivo medido
    en la corrida real de NVDA.
    """
    texto = "El precio esta por debajo de la SMA de 50 y de la SMA de 200."
    informe = "SMA 20 211.55 · SMA 50 219.81 · SMA 200 204.67"

    r = v.verificar(texto, {"tecnico": informe})

    assert r["sin_respaldo"] == 0, r["cifras"]
    assert all(c["respaldada"] for c in r["cifras"])
