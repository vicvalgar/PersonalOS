"""Tests unitarios para `core/pulsos.py` y `core/visual_cards_v2.py`."""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone
from pathlib import Path

from PIL import Image

from core import pulsos, visual_cards_v2


def _conn_memoria() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    pulsos.asegurar_tablas(conn)
    return conn


def _crear_state_db(ruta: Path, ultimo_ts: float) -> Path:
    conn = sqlite3.connect(str(ruta))
    conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, source TEXT)")
    conn.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, timestamp REAL, content TEXT)")
    conn.execute("INSERT INTO sessions VALUES ('20261201_tg', 'telegram')")
    conn.execute("INSERT INTO messages VALUES (1, '20261201_tg', 'user', ?, 'hola victoria')", (ultimo_ts,))
    conn.commit()
    conn.close()
    return ruta


def test_pascua_semana_santa_y_feria_2027():
    assert pulsos.domingo_pascua(2026) == date(2026, 4, 5)
    assert pulsos.domingo_pascua(2027) == date(2027, 3, 28)

    fechas = pulsos.fechas_especiales_del_anio(2027)
    por_clave = {f["clave"]: f["fecha"] for f in fechas}
    assert por_clave["domingo_ramos"] == "2027-03-21"
    assert por_clave["jueves_santo"] == "2027-03-25"
    assert por_clave["feria_pescaito"] == "2027-04-12"
    assert por_clave["feria_inicio"] == "2027-04-13"
    assert por_clave["navidad"] == "2027-12-25"
    assert por_clave["reyes"] == "2027-01-06"


def test_cumpleanos_privados_desde_yaml(tmp_path):
    cfg = tmp_path / "fechas.yaml"
    cfg.write_text(
        'cumpleanos:\n'
        '  - nombre: "Ana"\n'
        '    fecha: "05-07"\n'
        '    nota: "Recordatorio prueba"\n',
        encoding="utf-8",
    )
    esp = pulsos.fecha_especial_hoy(date(2027, 5, 7), config_path=cfg)
    assert esp is not None
    assert esp["tema"] == "cumpleanos"
    assert "Ana" in esp["titulo"]
    assert esp["mensaje"] == "Recordatorio prueba"


def test_horario_silencio_y_estabilidad():
    conn = _conn_memoria()
    # 02:30 de la madrugada en Nochebuena -> silencio
    res_noche = pulsos.evaluar_pulso_estable(
        conn, ahora=datetime(2026, 12, 24, 2, 30),
    )
    assert res_noche == {"event_id": "baseline", "trigger": False}

    # 10:00 en Nochebuena -> dispara postal
    res_dia = pulsos.evaluar_pulso_estable(
        conn, ahora=datetime(2026, 12, 24, 10, 0),
    )
    assert res_dia["trigger"] is True
    assert res_dia["tipo"] == "fecha_especial"
    assert res_dia["tema"] == "navidad"

    # 12:00 en Nochebuena -> replay exacto bit-a-bit (0 despertares LLM)
    res_replay = pulsos.evaluar_pulso_estable(
        conn, ahora=datetime(2026, 12, 24, 12, 0),
    )
    assert json.dumps(res_replay, sort_keys=True) == json.dumps(res_dia, sort_keys=True)


def test_barca_fixture_parse_y_disparo():
    conn = _conn_memoria()

    def fake_fetch(url: str):
        if "esp.1" in url:
            return {
                "events": [
                    {
                        "id": "999",
                        "date": "2027-01-02T20:00Z",
                        "name": "Barcelona at Espanyol",
                        "competitions": [{
                            "status": {"type": {"name": "STATUS_SCHEDULED"}},
                            "venue": {"fullName": "RCDE Stadium"},
                            "competitors": [
                                {"id": "83", "homeAway": "away", "team": {"displayName": "FC Barcelona"}},
                                {"id": "88", "homeAway": "home", "team": {"displayName": "Espanyol"}},
                            ],
                        }],
                    },
                    {
                        "id": "998",
                        "date": "2026-12-19T20:00Z",
                        "name": "Barcelona at Sevilla",
                        "competitions": [{
                            "status": {"type": {"name": "STATUS_FINAL"}},
                            "competitors": [],
                        }],
                    },
                ]
            }
        return {"events": []}

    partidos = pulsos.obtener_partidos_barca(conn, fetcher=fake_fetch)
    assert len(partidos) == 1
    assert partidos[0]["rival"] == "Espanyol"
    assert partidos[0]["hora"] == "21:00"  # UTC+1 en enero Madrid
    assert partidos[0]["localia"] == "fuera"

    res = pulsos.evaluar_pulso(
        conn,
        ahora=datetime(2027, 1, 2, 10, 0),
        fetcher_barca=fake_fetch,
    )
    assert res["trigger"] is True
    assert res["tipo"] == "partido_barca"
    assert "Espanyol" in res["titulo"]
    assert res["necesita_postal"] is True


def test_clima_cuidado_lluvia_fuerte_y_despejado():
    clima_lluvia = {
        "lugar": "Linköping",
        "dias": [{
            "fecha": "2026-12-26",
            "horas": [
                {"hora": 14, "prob_lluvia": 80, "lluvia_mm": 2.4, "racha_kmh": 25, "descripcion": "Lluvia"},
                {"hora": 15, "prob_lluvia": 90, "lluvia_mm": 3.1, "racha_kmh": 30, "descripcion": "Lluvia fuerte"},
            ],
        }],
    }
    aviso = pulsos.evaluar_clima_cuidado(clima_lluvia, datetime(2026, 12, 26, 13, 0))
    assert aviso is not None
    assert aviso["tipo"] == "clima_cuidado"
    assert "paraguas" in aviso["detalle"].lower()

    clima_sol = {
        "lugar": "Linköping",
        "dias": [{
            "fecha": "2026-12-26",
            "horas": [
                {"hora": 14, "prob_lluvia": 5, "lluvia_mm": 0.0, "racha_kmh": 12, "descripcion": "Despejado"},
            ],
        }],
    }
    assert pulsos.evaluar_clima_cuidado(clima_sol, datetime(2026, 12, 26, 13, 0)) is None


def test_silencio_checkin_con_cooldown(tmp_path):
    conn = _conn_memoria()
    ahora = datetime(2026, 12, 28, 12, 0)  # fecha normal sin fiesta
    epoch_ahora = datetime(2026, 12, 28, 11, 0, tzinfo=timezone.utc).timestamp()
    state_db = _crear_state_db(tmp_path / "state.db", epoch_ahora - 60 * 3600)

    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "CONTEXTO_ACTIVO.md").write_text("- Frente activo: TFM DuckDB evaluador\n", encoding="utf-8")

    def sin_partidos(_url):
        return {"events": []}

    res = pulsos.evaluar_pulso(
        conn,
        ahora=ahora,
        ahora_epoch=epoch_ahora,
        state_db_path=state_db,
        vault_root=vault,
        fetcher_barca=sin_partidos,
    )
    assert res["trigger"] is True
    assert res["tipo"] == "silencio_checkin"
    assert "TFM DuckDB" in res["mensaje"]

    # Al día siguiente (dentro del cooldown de 4 días) no debe repetir
    res2 = pulsos.evaluar_pulso(
        conn,
        ahora=datetime(2026, 12, 29, 12, 0),
        ahora_epoch=epoch_ahora + 24 * 3600,
        state_db_path=state_db,
        vault_root=vault,
        fetcher_barca=sin_partidos,
    )
    assert res2["trigger"] is False


def test_generar_tarjetas_v2_png(tmp_path):
    # 1. Tarjeta mañana
    clima = {
        "lugar": "Linköping",
        "dias": [
            {
                "fecha": "2026-12-24", "dia_semana": "jueves", "descripcion": "Lluvia débil",
                "t_max": 16, "t_min": 8, "prob_lluvia": 65, "viento_kmh": 18,
                "horas": [{"hora": h, "prob_lluvia": 60 if h in (14, 15, 16) else 15} for h in range(8, 23)],
            },
            {"fecha": "2026-12-25", "dia_semana": "viernes", "descripcion": "Despejado", "t_max": 17, "t_min": 7, "prob_lluvia": 5},
            {"fecha": "2026-12-26", "dia_semana": "sábado", "descripcion": "Nublado", "t_max": 15, "t_min": 8, "prob_lluvia": 20},
        ],
    }
    agenda = [
        {"titulo": "Entrega Práctica 7", "vence_en": "2026-12-24", "todo_el_dia": True, "categoria": "Master"},
        {"titulo": "Cena Nochebuena", "vence_en": "2026-12-24T21:00:00", "categoria": "Personal"},
    ]
    alertas = [
        {"modulo": "trading", "severidad": "alta", "titulo": "No debe salir aquí"},
        {"modulo": "finance", "severidad": "media", "titulo": "Ocio al 85%"},
    ]
    p_manana = visual_cards_v2.generar_tarjeta_manana(
        clima, agenda, alertas, tmp_path / "manana.png", ahora=datetime(2026, 12, 24, 8, 0)
    )
    assert p_manana.exists()
    assert Image.open(p_manana).size == (960, 740)

    # 2. Tarjeta análisis v2 y movers 2x2
    serie_up = [{"fecha": f"2026-11-{i:02d}", "precio": 100 + i * 1.4} for i in range(1, 28)]
    serie_dn = [{"fecha": f"2026-11-{i:02d}", "precio": 120 - i * 1.1} for i in range(1, 28)]
    datos_an = {
        "creado": "2026-12-24T08:05:00",
        "modelo": "gpt-oss-120b",
        "retorno_dia_pct": 1.25,
        "evolucion_cartera": [{"fecha": f"2026-12-{i:02d}", "valor": 2000 + i * 8} for i in range(1, 20)],
        "cartera_resumen": {"total_eur": 2109.85, "pnl_eur": 99.91, "pnl_pct": 4.97},
        "posiciones": [
            {"instrumento": "PLTR", "ticker": "PLTR", "veredicto": "comprar", "motivo": "Momentum sólido sobre SMA20", "var_7d_pct": 8.4, "var_30d_pct": 14.2, "valor_eur": 300, "peso_pct": 14.2, "moneda": "USD", "ultimo_precio": 137.8, "serie_precios": serie_up, "cambio_veredicto": True, "veredicto_anterior": "mantener"},
            {"instrumento": "NVDA", "ticker": "NVDA", "veredicto": "vender", "motivo": "Debilidad de corto plazo tras noticias", "var_7d_pct": -6.1, "var_30d_pct": -9.3, "valor_eur": 400, "peso_pct": 19.0, "moneda": "USD", "ultimo_precio": 102.5, "serie_precios": serie_dn},
            {"instrumento": "LAC", "ticker": "LAC", "veredicto": "mantener", "motivo": "Residual", "var_7d_pct": 12.0, "valor_eur": 0.05, "peso_pct": 0.0, "serie_precios": serie_up},
            {"instrumento": "AAPL", "ticker": "AAPL", "veredicto": "mantener", "motivo": "Equilibrio técnico", "var_7d_pct": 0.8, "valor_eur": 250, "peso_pct": 11.8, "moneda": "USD", "ultimo_precio": 225.0, "serie_precios": serie_up},
            {"instrumento": "BTC-USD", "ticker": "BTC-USD", "veredicto": "mantener", "referencia": True, "var_7d_pct": 2.3, "serie_precios": serie_up},
        ],
    }
    p_an = visual_cards_v2.generar_tarjeta_analisis_v2(datos_an, tmp_path / "analisis.png")
    p_mv = visual_cards_v2.generar_tarjeta_movers(datos_an, tmp_path / "movers.png")
    assert Image.open(p_an).size == (960, 960)
    assert Image.open(p_mv).size == (960, 804)

    # Dust LAC (< 1 €) no debe entrar en las 4 gráficas de movers
    elegidas = [p["ticker"] for p in visual_cards_v2.seleccionar_posiciones_grafica(datos_an["posiciones"])]
    assert "LAC" not in elegidas
    assert "PLTR" in elegidas

    # 3. Postales en todos los temas
    for tema in ("navidad", "ano_nuevo", "reyes", "semana_santa", "feria", "cumpleanos", "barca"):
        p_pos = visual_cards_v2.generar_tarjeta_postal(
            {"tema": tema, "titulo": f"Test {tema}", "mensaje": "Mensaje breve de prueba.", "subtitulo": "24 dic"},
            tmp_path / f"postal_{tema}.png",
        )
        assert Image.open(p_pos).size == (960, 620)

    # 4. Tarjeta Wrapped Mensual
    datos_w = {
        "mes": "2026-12",
        "finanzas": {
            "gasto_eur": 412.50, "gasto_prev_eur": 480.0, "delta_gasto_pct": -14.1,
            "ingreso_eur": 1200.0, "balance_eur": 787.50, "movimientos": 18,
            "top_categorias": [{"nombre": "Comida", "eur": 210.0}, {"nombre": "Ocio", "eur": 95.0}],
        },
        "cartera": {
            "total_eur": 2109.85, "pnl_eur": 99.91, "pnl_pct": 4.97, "var_mes_pct": 3.2,
            "mejor_activo": {"ticker": "PLTR", "var_pct": 18.4},
            "peor_activo": {"ticker": "PHM", "var_pct": -6.6},
            "scorecard_pct": 54.0, "scorecard_eval": 120,
            "curva_mes": [{"fecha": f"2026-12-{i:02d}", "valor": 440 + i * 2} for i in range(1, 20)],
        },
        "cerebro": {"notas_total": 145, "notas_mes": 12, "mensajes_usuario": 84},
    }
    p_wr = visual_cards_v2.generar_tarjeta_wrapped(datos_w, tmp_path / "wrapped.png")
    assert Image.open(p_wr).size == (960, 920)


def test_fase2_dial_entregas_precios_y_encargos(tmp_path):
    from core import pulsos_v2

    conn = _conn_memoria()
    pulsos_v2.asegurar_tablas_v2(conn)

    # Dial: tranquilo bloquea plan_finde, normal permite
    dial = pulsos_v2.guardar_dial(conn, modo="tranquilo", silenciar="serendipia", barca_sin_spoilers=True)
    assert dial["modo"] == "tranquilo"
    assert "serendipia" in dial["silenciados"]
    assert dial["barca_sin_spoilers"] is True
    assert pulsos_v2.pulso_permitido(dial, "fecha_especial") is True
    assert pulsos_v2.pulso_permitido(dial, "plan_finde") is False
    assert pulsos_v2.pulso_permitido(dial, "serendipia") is False

    # Víspera de entrega (18:00 del día anterior)
    ent = pulsos_v2.evaluar_entregas_y_frentes(
        [{"titulo": "Entrega Práctica 8", "vence_en": "2026-12-27T23:59:00", "hora_texto": "23:59"}],
        datetime(2026, 12, 26, 18, 30),
    )
    assert ent is not None
    assert ent["tipo"] == "entrega_vispera"
    assert "Práctica 8" in ent["titulo"]

    # Post-partido del Barça sin spoilers
    def fake_post(_url):
        return {
            "events": [{
                "id": "888",
                "date": "2026-12-26T15:00Z",
                "name": "FC Barcelona vs Valencia",
                "competitions": [{
                    "status": {"type": {"name": "STATUS_FINAL"}},
                    "competitors": [
                        {"id": "83", "score": {"displayValue": "3"}},
                        {"id": "99", "score": {"displayValue": "1"}, "team": {"displayName": "Valencia"}},
                    ],
                }],
            }]
        }

    bp_ns = pulsos_v2.evaluar_barca_post(conn, datetime(2026, 12, 26, 19, 30), fetcher=fake_post, sin_spoilers=True)
    assert bp_ns is not None and "sin spoilers" in bp_ns["mensaje"].lower()
    bp_real = pulsos_v2.evaluar_barca_post(conn, datetime(2026, 12, 26, 19, 30), fetcher=fake_post, sin_spoilers=False)
    assert bp_real is not None and "3 - 1" in bp_real["mensaje"]

    # Alerta de precio objetivo / stop
    conn.execute("CREATE TABLE trading_tesis (ticker TEXT PRIMARY KEY, tesis TEXT, catalizadores TEXT, invalidacion TEXT, precio_objetivo TEXT, actualizado TEXT)")
    conn.execute("CREATE TABLE markets_precio (instrumento TEXT PRIMARY KEY, precio TEXT, moneda TEXT, actualizado TEXT)")
    conn.execute("INSERT INTO trading_tesis VALUES ('NVDA', '', '', 'bajo 130', '160', '2026-12-24')")
    conn.execute("INSERT INTO markets_precio VALUES ('NVDA', '124.50', 'USD', '2026-12-24')")
    pr = pulsos_v2.evaluar_precios_objetivo(conn, datetime(2026, 12, 26, 12, 0))
    assert pr is not None and pr["tipo"] == "precio_objetivo" and "124.50" in pr["titulo"]

    # Cola de encargos nocturnos
    assert pulsos_v2.check_encargos_estable(conn) == {"event_id": "encargos-idle", "trigger": False}
    eid = pulsos_v2.encolar_encargo(conn, "Prácticas Sevilla", "Busca ofertas Big Data junior")
    chk = pulsos_v2.check_encargos_estable(conn)
    assert chk["trigger"] is True and chk["encargos"][0]["id"] == eid
    pulsos_v2.completar_encargo(conn, eid, ruta_nota="Bandeja/practicas.md", resumen="3 ofertas encontradas")
    assert pulsos_v2.check_encargos_estable(conn)["trigger"] is False
    av = pulsos_v2.siguiente_encargo_listo_sin_avisar(conn)
    assert av is not None and av["tipo"] == "encargo_listo" and "3 ofertas" in av["mensaje"]
    assert pulsos_v2.siguiente_encargo_listo_sin_avisar(conn) is None
