"""Unit tests for agenda card filtering, labels, and PNG rendering."""

from __future__ import annotations

import datetime as dt

from PIL import Image

from core import visual_cards


def test_visual_cards_agenda_etiquetas_y_png(tmp_path):
    hoy = dt.datetime(2026, 12, 23, 13, 30, 0)
    hoy_date = hoy.date()

    assert visual_cards._etiqueta_agenda({"vence_en": "2026-12-23", "todo_el_dia": True}, hoy_date, True) == "Todo el día"
    assert visual_cards._etiqueta_agenda({"vence_en": "2026-12-23T18:00:00"}, hoy_date, True) == "18:00"
    assert visual_cards._etiqueta_agenda({"vence_en": "2026-12-24", "todo_el_dia": True}, hoy_date, False) == "Mañana · Todo"
    assert visual_cards._etiqueta_agenda({"vence_en": "2026-12-29T10:00:00"}, hoy_date, False) == "Mar 29 · 10:00"

    tit, cat = visual_cards._limpiar_titulo_categoria_card("[personal] Cita médico", "GCal")
    assert tit == "Cita médico"
    assert cat == "personal"

    salida = tmp_path / "agenda.png"
    res = visual_cards.generar_tarjeta_agenda(
        [
            {"titulo": "[personal] Pasado GCal", "vence_en": "2026-12-22", "todo_el_dia": True, "fuente": "gcal"},
            {"titulo": "[estudio] Tutoría", "vence_en": "2026-12-23T18:00:00", "fuente": "gcal"},
            {"titulo": "Entregar práctica 7", "categoria": "personal", "vence_en": "2026-12-24", "todo_el_dia": True, "fuente": "gcal"},
            {"titulo": "Llamar al taller", "vence_en": "2026-12-29T10:00:00", "fuente": "gcal"},
            {"titulo": "Recordatorio DB atrasado", "vence_en": "2026-12-21 09:00", "fuente": "db"},
        ],
        salida,
        ahora=hoy,
    )
    assert res.exists() and res.stat().st_size > 1000
    with Image.open(res) as im:
        assert im.format == "PNG"
        assert im.size == (visual_cards.ANCHO, visual_cards.ALTO_AGENDA)
