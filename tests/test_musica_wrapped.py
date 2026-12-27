"""Tests de historial y Wrapped semanal/mensual de YouTube Music (`core/musica.py`)."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from PIL import Image

_DIR_TEMPORAL = tempfile.mkdtemp(prefix="personalos-musica-test-")
os.environ.setdefault("VICTORIA_DATA_DIR", _DIR_TEMPORAL)

from core import db, musica  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def limpiar_temporal():
    yield
    shutil.rmtree(_DIR_TEMPORAL, ignore_errors=True)


def _db(tmp_path: Path):
    conn = db.conectar(tmp_path / "victoria.db")
    db.inicializar(conn, musica.TABLAS)
    return conn


class _FakeYT:
    def __init__(self, items):
        self.items = items

    def get_history(self):
        return self.items


def test_sync_detecta_repeticiones_hoy_y_buckets_semanales(tmp_path):
    conn = _db(tmp_path)
    ahora = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc)
    try:
        yt1 = _FakeYT([
            {"videoId": "v1", "title": "Tema A", "artists": [{"name": "Artista 1"}], "album": {"name": "Álbum X"}, "duration": "3:30", "played": "Today"},
            {"videoId": "v2", "title": "Tema B", "artists": [{"name": "Artista 2"}], "duration_seconds": 200, "played": "Yesterday"},
            {"videoId": "v3", "title": "Tema C", "artists": [{"name": "Artista 3"}], "duration_seconds": 180, "played": "This week"},
            {"videoId": "v4", "title": "Tema D", "artists": [{"name": "Artista 4"}], "duration_seconds": 210, "played": "Last week"},
        ])
        r1 = musica.sincronizar_ytmusic(conn, ahora=ahora, cliente=yt1)
        assert r1["ok"] is True and r1["insertadas"] == 4

        r2 = musica.sincronizar_ytmusic(conn, ahora=ahora, cliente=yt1)
        assert r2["insertadas"] == 0

        yt3 = _FakeYT([
            {"videoId": "v1", "title": "Tema A", "artists": [{"name": "Artista 1"}], "album": {"name": "Álbum X"}, "duration": "3:30", "played": "Today"},
            {"videoId": "v1", "title": "Tema A", "artists": [{"name": "Artista 1"}], "album": {"name": "Álbum X"}, "duration": "3:30", "played": "Today"},
            {"videoId": "v2", "title": "Tema B", "artists": [{"name": "Artista 2"}], "duration_seconds": 200, "played": "Yesterday"},
        ])
        r3 = musica.sincronizar_ytmusic(conn, ahora=ahora, cliente=yt3)
        assert r3["insertadas"] == 1

        wr = musica.generar_wrapped(conn, "semanal", hoy=date(2026, 12, 24), data_dir=tmp_path)
        assert wr["reproducciones"] == 4
        assert wr["top_canciones"][0]["titulo"] == "Tema A"
        assert wr["top_canciones"][0]["reproducciones"] == 2

        card_path = tmp_path / "wrapped-musica.png"
        musica.generar_tarjeta_wrapped_musica(wr, card_path)
        assert card_path.exists() and card_path.stat().st_size > 1000
        with Image.open(card_path) as im:
            assert im.format == "PNG"
    finally:
        conn.close()


def test_importar_takeout_filtra_solo_youtube_music(tmp_path):
    conn = _db(tmp_path)
    takeout = tmp_path / "watch-history.json"
    takeout.write_text(json.dumps([
        {
            "header": "YouTube Music",
            "title": "Watched Mi Canción",
            "titleUrl": "https://music.youtube.com/watch?v=abc123def",
            "subtitles": [{"name": "Banda Demo - Topic"}],
            "time": "2026-12-20T18:30:00.000Z",
        },
        {
            "header": "YouTube",
            "title": "Watched Vídeo cualquiera",
            "titleUrl": "https://www.youtube.com/watch?v=zzz999",
            "time": "2026-12-20T19:00:00.000Z",
        },
    ]), encoding="utf-8")
    try:
        res = musica.importar_takeout(conn, takeout)
        assert res["examinadas"] == 1 and res["insertadas"] == 1
        wr = musica.generar_wrapped(conn, "mensual", hoy=date(2026, 12, 24), data_dir=tmp_path)
        assert wr["reproducciones"] == 1
        assert wr["top_artistas"][0]["artista"] == "Banda Demo"
    finally:
        conn.close()
