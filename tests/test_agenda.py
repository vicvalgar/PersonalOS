"""La agenda del día, en una sola imagen: diez entregas no son diez mensajes."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from PIL import Image

from core import agenda


@pytest.fixture()
def entrega():
    return {
        "titulo": "Trabajo de Historia",
        "categoria": "Historia",
        "vence_en": "2026-12-07 18:00",
    }


def test_la_agenda_se_dibuja_como_png_del_tamano_previsto(tmp_path, entrega):
    ruta = agenda.dibujar(tmp_path / "agenda.png", date(2026, 12, 7), [entrega])
    assert ruta.exists()
    with Image.open(ruta) as imagen:
        assert imagen.format == "PNG"
        assert imagen.width == agenda.ANCHO
        assert agenda.ALTO_MINIMO <= imagen.height <= agenda.ALTO_MAXIMO


def test_la_imagen_tiene_algo_dibujado_y_no_es_un_fondo_liso(tmp_path, entrega):
    ruta = agenda.dibujar(tmp_path / "agenda.png", date(2026, 12, 7), [entrega])
    with Image.open(ruta) as imagen:
        colores = imagen.convert("RGB").getcolors(maxcolors=100000)
    assert len(colores) > 20


def test_un_dia_sin_entregas_tambien_es_una_imagen(tmp_path):
    ruta = agenda.dibujar(tmp_path / "vacia.png", date(2026, 12, 7), [])
    with Image.open(ruta) as imagen:
        assert imagen.height < agenda.ALTO_MAXIMO


def test_treinta_entregas_caben_recortadas_y_no_rompen_la_imagen(tmp_path, entrega):
    muchas = [dict(entrega, titulo=f"Entrega {n}") for n in range(30)]
    ruta = agenda.dibujar(tmp_path / "muchas.png", date(2026, 12, 7), muchas)
    with Image.open(ruta) as imagen:
        assert imagen.height <= agenda.ALTO_MAXIMO


def test_un_titulo_larguisimo_no_se_sale_de_la_imagen(tmp_path):
    ruta = agenda.dibujar(
        tmp_path / "largo.png",
        date(2026, 12, 7),
        [{"titulo": "Un trabajo " * 40, "categoria": "Cate", "vence_en": "2026-12-07 18:00"}],
    )
    assert ruta.exists()


def test_el_nombre_del_fichero_lleva_la_fecha(tmp_path, entrega):
    destino = agenda.ruta_de(tmp_path, date(2026, 12, 7))
    assert destino.name == "agenda-2026-12-07.png"
    assert agenda.dibujar(destino, date(2026, 12, 7), [entrega]).exists()


def test_lo_de_otro_dia_dice_de_que_dia_es():
    """Una entrega de ayer no puede dibujarse igual que una de hoy.

    Sin la fecha, la práctica de Física de ayer a las 23:59 se lee como una de
    hoy a las 23:59: la tarjeta mentiría justo en lo que hay que mirar.
    """
    dia = date(2026, 12, 7)

    assert agenda.otro_dia("2026-12-06 23:59", dia) == "ayer"
    assert agenda.otro_dia("2026-12-05 09:00", dia) == "sáb 5 dic"
    assert agenda.otro_dia("2026-12-08 09:00", dia) == "mañana"
    assert agenda.otro_dia("2026-12-07 18:00", dia) == ""
    assert agenda.otro_dia("", dia) == ""


def test_lo_que_ya_vencio_se_distingue():
    ahora = datetime(2026, 12, 7, 8, 0)

    assert agenda.vencida("2026-12-07 07:00", ahora) is True
    assert agenda.vencida("2026-12-07 18:00", ahora) is False
    assert agenda.vencida("", ahora) is False


def test_la_tarjeta_dibuja_la_fecha_de_lo_atrasado(tmp_path):
    """El dibujo real con una fila de ayer no revienta y guarda el PNG."""
    dia = date(2026, 12, 7)
    filas = [
        {"titulo": "Entregar práctica de Física", "categoria": "Física", "vence_en": "2026-12-06 23:59"},
        {"titulo": "Examen de Mates", "categoria": "Matemáticas", "vence_en": "2026-12-07 09:00"},
    ]

    ruta = agenda.dibujar(tmp_path / "agenda.png", dia, filas, ahora=datetime(2026, 12, 7, 8, 0))

    assert ruta.is_file()
