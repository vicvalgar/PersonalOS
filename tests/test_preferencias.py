"""El almacén de preferencias: dos columnas y, sin nada guardado, el valor de hoy.

La app no tenía ninguna preferencia de usuario: el tema lo decidía
`prefers-color-scheme` y el acento estaba fijo en el token. La tabla es la
mínima que lo resuelve —clave y valor— y lo que se prueba es lo que puede
romperse en silencio: que sin fila se lea el valor por defecto de siempre, que
escribir dos veces no deje dos filas, que la migración se pueda aplicar en cada
arranque y que un valor que no existe no llegue nunca a guardarse.
"""

from __future__ import annotations

import pytest

from core import db, preferencias as pref


def _base(tmp_path):
    """Una base recién migrada, como la deja `db.inicializar` en cada arranque."""
    conn = db.conectar(tmp_path / "victoria.db")
    db.inicializar(conn, [])
    return conn


def test_sin_preferencia_guardada_el_tema_es_el_de_hoy(tmp_path):
    """Hoy el tema lo decide el sistema: sin fila, «sistema»."""
    conn = _base(tmp_path)
    try:
        assert pref.tema(conn) == "sistema"
    finally:
        conn.close()


def test_sin_preferencia_guardada_el_acento_es_el_de_hoy(tmp_path):
    """El acento actual de `tokens.css` es el preset «actual»."""
    conn = _base(tmp_path)
    try:
        assert pref.acento(conn) == "actual"
    finally:
        conn.close()


def test_lo_escrito_se_lee_en_otra_conexion(tmp_path):
    """La preferencia es de servidor: sobrevive a cerrar la conexión."""
    conn = _base(tmp_path)
    try:
        pref.guardar_tema(conn, "oscuro")
        pref.guardar_acento(conn, "grafito")
    finally:
        conn.close()

    otra = db.conectar(tmp_path / "victoria.db")
    try:
        assert pref.tema(otra) == "oscuro"
        assert pref.acento(otra) == "grafito"
        assert pref.apariencia(otra) == {
            "tema": "oscuro", "tema_css": "dark", "acento": "grafito",
        }
    finally:
        otra.close()


def test_escribir_dos_veces_la_misma_clave_deja_una_fila(tmp_path):
    """Elegir otra vez es cambiar la preferencia, no acumular filas."""
    conn = _base(tmp_path)
    try:
        pref.guardar_tema(conn, "claro")
        pref.guardar_tema(conn, "oscuro")
        filas = conn.execute(
            "SELECT clave, valor FROM preferencias WHERE clave = 'tema'"
        ).fetchall()
        assert [tuple(f) for f in filas] == [("tema", "oscuro")]
    finally:
        conn.close()


def test_la_migracion_se_puede_aplicar_dos_veces(tmp_path):
    """`db.inicializar` corre en cada arranque: tiene que ser idempotente."""
    conn = db.conectar(tmp_path / "victoria.db")
    try:
        db.inicializar(conn, [])
        pref.guardar_tema(conn, "claro")
        db.inicializar(conn, [])  # el arranque siguiente
        assert pref.tema(conn) == "claro"
        assert conn.execute(
            "SELECT COUNT(*) FROM preferencias"
        ).fetchone()[0] == 1
    finally:
        conn.close()


def test_un_tema_que_no_existe_se_rechaza_y_no_se_guarda(tmp_path):
    conn = _base(tmp_path)
    try:
        with pytest.raises(pref.ErrorPreferencia) as error:
            pref.guardar_tema(conn, "morado")
        assert "«morado»" in str(error.value)
        assert "claro, oscuro o sistema" in str(error.value)
        assert pref.tema(conn) == "sistema"
    finally:
        conn.close()


def test_un_acento_que_no_es_preset_se_rechaza_y_no_se_guarda(tmp_path):
    conn = _base(tmp_path)
    try:
        with pytest.raises(pref.ErrorPreferencia) as error:
            pref.guardar_acento(conn, "fucsia")
        assert "«fucsia»" in str(error.value)
        assert pref.acento(conn) == "actual"
    finally:
        conn.close()


def test_un_valor_guardado_a_mano_que_no_existe_cae_en_el_de_hoy(tmp_path):
    """Una base editada a mano no puede pintar un `data-theme` que no existe."""
    conn = _base(tmp_path)
    try:
        pref.escribir(conn, "tema", "morado")
        pref.escribir(conn, "acento", "fucsia")
        assert pref.tema(conn) == "sistema"
        assert pref.acento(conn) == "actual"
    finally:
        conn.close()


def test_el_contraste_se_mide_con_la_formula_de_wcag():
    """La pantalla imprime este número: la cuenta tiene que ser la de WCAG."""
    assert pref.contraste("#000000", "#007AFF") == pytest.approx(5.23, abs=0.01)
    assert pref.contraste("#FFFFFF", "#000000") == pytest.approx(21.0, abs=0.01)
    assert pref.contraste("#007AFF", "#007AFF") == pytest.approx(1.0, abs=0.01)


def test_los_ocho_presets_de_la_especificacion_estan_en_la_tabla():
    """El orden y las claves son los de la tabla de la especificación."""
    assert [p["clave"] for p in pref.PRESETS] == [
        "actual", "azul", "indigo", "violeta", "rosa", "verde", "ambar", "grafito",
    ]
    medidos = pref.presets_medidos()
    assert len(medidos) == 8
    for preset in medidos:
        assert preset["contraste_claro"] >= 4.5
        assert preset["contraste_oscuro"] >= 4.5


# --- La cuarentena: fuera de la barra, no fuera del proyecto ------------------
#
# TutorIA quedó fuera del scope por decisión del usuario: no se pinta en el
# menú, pero el código sigue y se vuelve a mostrar desde Opciones.
# Lo que no puede pasar es que la cuarentena sea una puerta de una sola
# dirección: si el usuario lo enciende, la preferencia manda.

CONOCIDOS = ("capture", "tutor", "markets")


def test_en_cuarentena_no_salen_en_la_barra(tmp_path):
    """Sin preferencia guardada, el menú de hoy menos lo que está en cuarentena."""
    conn = _base(tmp_path)
    try:
        assert pref.modulos_visibles(conn, CONOCIDOS) == ["capture", "markets"]
    finally:
        conn.close()


def test_encenderlos_desde_opciones_los_devuelve_a_la_barra(tmp_path):
    """La cuarentena es la ausencia de preferencia, no una lista negra."""
    conn = _base(tmp_path)
    try:
        pref.cambiar_modulos(conn, "mostrar", "tutor", CONOCIDOS)

        assert "tutor" in pref.modulos_visibles(conn, CONOCIDOS)
    finally:
        conn.close()


def test_un_modulo_nuevo_sigue_entrando_visible(tmp_path):
    """La cuarentena es una lista de nombres, no «todo lo que no estaba»."""
    conn = _base(tmp_path)
    try:
        visibles = pref.modulos_visibles(conn, CONOCIDOS + ("nuevo",))

        assert "nuevo" in visibles
    finally:
        conn.close()
