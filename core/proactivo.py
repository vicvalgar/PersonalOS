"""Motor determinista de Inteligencia Proactiva (0 tokens LLM).

Evalúa reglas cruzadas sobre SQLite (finanzas, cartera/trading, Segundo Cerebro
y agenda) y construye alertas accionables + el briefing semanal consolidado.
Respeta ADR 003: vive en `core/`, degrada con suavidad si falta alguna tabla y
no realiza escrituras ni llamadas de red.
"""

from __future__ import annotations

import sqlite3
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any


_ORDEN_SEVERIDAD = {"alta": 0, "media": 1, "info": 2}
_CLASES_FUERA_MERCADO = ("fondo", "gestionado", "efectivo")


def _existe_tabla(conn: sqlite3.Connection, nombre: str) -> bool:
    fila = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (nombre,),
    ).fetchone()
    return fila is not None


def _redondear_eur(valor: Decimal) -> float:
    return float(valor.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _centimos_a_eur(centimos: int | float | Decimal | None) -> float:
    if centimos is None:
        return 0.0
    return _redondear_eur(Decimal(str(centimos)) / Decimal("100"))


def _resumen_todo_vaults(
    vault_dirs: dict[str, Path] | None,
    *,
    hoy: date,
    max_dias: int = 120,
) -> dict[str, Any]:
    """Resume `TODO.md` de los vaults configurados (0 tokens, sin fallar si faltan)."""
    presente = False
    abiertas = 0
    envejecidas: list[dict[str, Any]] = []
    if vault_dirs:
        from core import cerebro

        for v_nom, v_dir in sorted(vault_dirs.items()):
            info = cerebro.revisar_todo_vault(
                Path(v_dir), hoy=hoy, max_dias=max_dias, vault_nombre=v_nom
            )
            if info.get("presente"):
                presente = True
                abiertas += int(info.get("abiertas") or 0)
                envejecidas.extend(info.get("envejecidas") or [])
    envejecidas.sort(key=lambda x: (-int(x.get("dias") or 0), str(x.get("fecha") or "")))
    return {
        "presente": presente,
        "abiertas": abiertas,
        "envejecidas_count": len(envejecidas),
        "envejecidas": envejecidas[:10],
    }


def evaluar_alertas(
    conn: sqlite3.Connection,
    hoy: date | None = None,
    *,
    umbral_presupuesto_pct: int = 80,
    umbral_caida_pct: float = 5.0,
    umbral_concentracion_pct: float = 30.0,
    umbral_cuarentena: int = 5,
    umbral_deuda_dias: int = 30,
    umbral_todo_dias: int = 120,
    vault_dirs: dict[str, Path] | None = None,
) -> list[dict]:
    """Evalúa reglas deterministas entre módulos y devuelve alertas ordenadas."""
    hoy = hoy or date.today()
    hoy_iso = hoy.isoformat()
    mes = hoy.strftime("%Y-%m")
    alertas: list[dict] = []

    # 1. Presupuestos (AvaricIA)
    if (
        _existe_tabla(conn, "finance_presupuesto")
        and _existe_tabla(conn, "finance_categoria")
        and _existe_tabla(conn, "finance_transaccion")
    ):
        from modules.finance import service as fin_svc

        for e in fin_svc.estado_presupuestos(conn, mes):
            limite_eur = _centimos_a_eur(e.limite)
            gastado_eur = _centimos_a_eur(e.gastado)
            if e.porcentaje >= 100:
                alertas.append({
                    "id": f"finance-presupuesto-{e.categoria_id}",
                    "modulo": "finance",
                    "severidad": "alta",
                    "titulo": f"Presupuesto de {e.categoria} superado ({e.porcentaje}%)",
                    "detalle": f"Llevas {gastado_eur:.2f} {e.moneda} sobre {limite_eur:.2f} {e.moneda}.",
                    "valor": e.porcentaje,
                    "umbral": 100,
                    "enlace": "/modulo/finanzas",
                })
            elif e.porcentaje >= umbral_presupuesto_pct:
                alertas.append({
                    "id": f"finance-presupuesto-{e.categoria_id}",
                    "modulo": "finance",
                    "severidad": "media",
                    "titulo": f"Presupuesto de {e.categoria} al {e.porcentaje}% (día {hoy.day})",
                    "detalle": f"Llevas {gastado_eur:.2f} {e.moneda} de {limite_eur:.2f} {e.moneda}.",
                    "valor": e.porcentaje,
                    "umbral": umbral_presupuesto_pct,
                    "enlace": "/modulo/finanzas",
                })

    # 2. Deudas personales antiguas (AvaricIA)
    if _existe_tabla(conn, "finance_deuda"):
        corte_deuda = (hoy - timedelta(days=umbral_deuda_dias)).isoformat()
        filas_deuda = conn.execute(
            "SELECT id, persona, concepto, importe, moneda, fecha "
            "FROM finance_deuda "
            "WHERE saldada_at IS NULL AND deleted_at IS NULL AND fecha <= ? "
            "ORDER BY fecha ASC",
            (corte_deuda,),
        ).fetchall()
        if filas_deuda:
            total_cent = sum(int(r["importe"] or 0) for r in filas_deuda)
            total_eur = _centimos_a_eur(total_cent)
            try:
                fecha_ant = date.fromisoformat(str(filas_deuda[0]["fecha"])[:10])
                max_dias = max(0, (hoy - fecha_ant).days)
            except ValueError:
                max_dias = umbral_deuda_dias
            alertas.append({
                "id": "finance-deudas-antiguas",
                "modulo": "finance",
                "severidad": "media" if max_dias >= 60 else "info",
                "titulo": f"{len(filas_deuda)} deuda(s) abierta(s) con más de {umbral_deuda_dias} días",
                "detalle": f"Suman {total_eur:.2f} € (la más antigua lleva {max_dias} días).",
                "valor": total_eur,
                "umbral": umbral_deuda_dias,
                "enlace": "/modulo/finanzas",
            })

    # 3 y 4. Concentración y movimiento diario fuerte en cartera (Markets)
    if _existe_tabla(conn, "markets_operacion"):
        from modules.markets import service as mkt_svc

        cart = mkt_svc.cartera(conn)
        precios = mkt_svc.precios(conn) if _existe_tabla(conn, "markets_precio") else {}
        tipos, _ = (
            mkt_svc.leer_tipos(conn)
            if _existe_tabla(conn, "markets_tipo_cambio")
            else ({"EUR": Decimal("1")}, None)
        )
        mapa = mkt_svc.mapeos(conn) if _existe_tabla(conn, "markets_instrumento") else {}

        pos_mercado = [p for p in cart.posiciones if p.clase not in _CLASES_FUERA_MERCADO]
        cart_analisis = mkt_svc.Cartera(posiciones=pos_mercado) if pos_mercado else cart
        if cart_analisis.posiciones and precios:
            comp = mkt_svc.composicion(cart_analisis, precios, tipos=tipos, mapeos=mapa)
            for fila in comp.filas:
                peso_f = float(fila.peso)
                if peso_f >= umbral_concentracion_pct:
                    alertas.append({
                        "id": f"markets-concentracion-{fila.instrumento}",
                        "modulo": "markets",
                        "severidad": "media",
                        "titulo": f"Alta concentración en {fila.nombre} ({fila.peso}%)",
                        "detalle": f"{fila.instrumento} representa el {fila.peso}% de la cartera analizable.",
                        "valor": peso_f,
                        "umbral": umbral_concentracion_pct,
                        "enlace": "/modulo/cartera",
                    })

        if _existe_tabla(conn, "markets_precio_historial") or _existe_tabla(conn, "markets_valoracion_mercado"):
            try:
                evo = mkt_svc.serie_evolucion(conn, clases=("accion", "materia"), tipos=tipos, mapa=mapa)
                puntos = evo.get("puntos") or []
                con_retorno = [pt for pt in puntos if str(pt.get("retorno_dia_pct") or "").strip() != ""]
                if con_retorno:
                    ultimo = con_retorno[-1]
                    ret = float(Decimal(str(ultimo["retorno_dia_pct"])))
                    if ret <= -umbral_caida_pct:
                        alertas.append({
                            "id": "markets-movimiento-fuerte",
                            "modulo": "markets",
                            "severidad": "alta",
                            "titulo": f"Caída fuerte en cartera ({ret:+.1f}%)",
                            "detalle": f"Variación diaria del {ret:+.1f}% el {ultimo['fecha']}.",
                            "valor": ret,
                            "umbral": -umbral_caida_pct,
                            "enlace": "/modulo/cartera",
                        })
                    elif ret >= umbral_caida_pct:
                        alertas.append({
                            "id": "markets-movimiento-fuerte",
                            "modulo": "markets",
                            "severidad": "info",
                            "titulo": f"Subida fuerte en cartera ({ret:+.1f}%)",
                            "detalle": f"Variación diaria del {ret:+.1f}% el {ultimo['fecha']}.",
                            "valor": ret,
                            "umbral": umbral_caida_pct,
                            "enlace": "/modulo/cartera",
                        })
            except Exception:
                pass

    # 4b. Eventos técnicos y de tesis críticos en Trading (sin LLM)
    if _existe_tabla(conn, "markets_operacion") and _existe_tabla(conn, "markets_precio_historial"):
        try:
            from modules.trading import service as trading_svc

            for ev in trading_svc.detectar_eventos_criticos(conn):
                if ev.get("severidad") in ("alta", "media"):
                    alertas.append({
                        "id": f"trading-evento-{ev['tipo']}-{ev['instrumento']}",
                        "modulo": "trading",
                        "severidad": ev["severidad"],
                        "titulo": ev["titulo"],
                        "detalle": ev["detalle"],
                        "valor": ev["valor_pct"],
                        "umbral": None,
                        "enlace": "/modulo/trading",
                    })
        except Exception:
            pass

    # 5. Cuarentena Segundo Cerebro (Cerebro)
    if _existe_tabla(conn, "cerebro_cuarentena"):
        row_q = conn.execute(
            "SELECT COUNT(*) AS n FROM cerebro_cuarentena WHERE estado IN ('pendiente', 'propuesta_lista')"
        ).fetchone()
        n_cuarentena = int(row_q["n"] or 0) if row_q else 0
        if n_cuarentena >= umbral_cuarentena:
            alertas.append({
                "id": "cerebro-cuarentena-cola",
                "modulo": "cerebro",
                "severidad": "media" if n_cuarentena >= umbral_cuarentena * 2 else "info",
                "titulo": f"{n_cuarentena} nota(s) en Cuarentena esperando revisión",
                "detalle": "Procesa o aprueba las propuestas pendientes del Segundo Cerebro.",
                "valor": n_cuarentena,
                "umbral": umbral_cuarentena,
                "enlace": "/modulo/captura",
            })

    # 6. Recordatorios vencidos o para hoy (Agenda)
    if _existe_tabla(conn, "recordatorio"):
        vencidos = conn.execute(
            "SELECT titulo, vence_en FROM recordatorio "
            "WHERE estado = 'pendiente' AND substr(vence_en, 1, 10) < ? "
            "ORDER BY vence_en ASC",
            (hoy_iso,),
        ).fetchall()
        if vencidos:
            titulos = ", ".join(str(r["titulo"]) for r in vencidos[:3])
            alertas.append({
                "id": "agenda-recordatorios-vencidos",
                "modulo": "agenda",
                "severidad": "alta",
                "titulo": f"{len(vencidos)} recordatorio(s) vencido(s)",
                "detalle": titulos,
                "valor": len(vencidos),
                "umbral": 1,
                "enlace": "/modulo/agenda",
            })

        de_hoy = conn.execute(
            "SELECT titulo, vence_en FROM recordatorio "
            "WHERE estado = 'pendiente' AND substr(vence_en, 1, 10) = ? "
            "ORDER BY vence_en ASC",
            (hoy_iso,),
        ).fetchall()
        if de_hoy:
            titulos = ", ".join(str(r["titulo"]) for r in de_hoy[:3])
            alertas.append({
                "id": "agenda-recordatorios-hoy",
                "modulo": "agenda",
                "severidad": "info",
                "titulo": f"{len(de_hoy)} recordatorio(s) para hoy",
                "detalle": titulos,
                "valor": len(de_hoy),
                "umbral": 1,
                "enlace": "/modulo/agenda",
            })

    if vault_dirs:
        todo_res = _resumen_todo_vaults(vault_dirs, hoy=hoy, max_dias=umbral_todo_dias)
        if todo_res["envejecidas_count"] > 0:
            titulos_todo = "; ".join(str(t["texto"])[:60] for t in todo_res["envejecidas"][:2])
            alertas.append({
                "id": "cerebro-todo-envejecidas",
                "modulo": "cerebro",
                "severidad": "info",
                "titulo": f"{todo_res['envejecidas_count']} tarea(s) en TODO.md con >{umbral_todo_dias} días",
                "detalle": titulos_todo,
                "valor": todo_res["envejecidas_count"],
                "umbral": 1,
                "enlace": "/notas",
            })

    # 7. Cuotas y saldo restante de API (Gemini de Pago + Antigravity)
    try:
        from core import consumo as consumo_srv

        alertas.extend(consumo_srv.evaluar_alertas_cuotas(conn))
    except Exception:
        pass

    alertas.sort(key=lambda a: (_ORDEN_SEVERIDAD.get(a["severidad"], 9), a["modulo"], a["id"]))
    return alertas


def generar_briefing_semanal(
    conn: sqlite3.Connection,
    hoy: date | None = None,
    *,
    vault_dirs: dict[str, Path] | None = None,
    umbral_todo_dias: int = 120,
) -> dict:
    """Construye el briefing cruzado de los últimos 7 días y próximos 7 días."""
    hoy = hoy or date.today()
    desde_date = hoy - timedelta(days=7)
    hasta_agenda_date = hoy + timedelta(days=7)
    desde = desde_date.isoformat()
    hasta = hoy.isoformat()
    mes = hoy.strftime("%Y-%m")

    alertas = evaluar_alertas(
        conn, hoy=hoy, vault_dirs=vault_dirs, umbral_todo_dias=umbral_todo_dias
    )
    resumen_alertas = {
        "alta": sum(1 for a in alertas if a["severidad"] == "alta"),
        "media": sum(1 for a in alertas if a["severidad"] == "media"),
        "info": sum(1 for a in alertas if a["severidad"] == "info"),
        "total": len(alertas),
    }

    # --- Finanzas ---
    finanzas_out = {
        "gasto_mes_eur": 0.0,
        "ingreso_mes_eur": 0.0,
        "balance_mes_eur": 0.0,
        "gasto_7d_eur": 0.0,
        "top_categorias": [],
        "presupuestos_riesgo": [],
        "deudas_abiertas_count": 0,
        "deudas_abiertas_eur": 0.0,
    }
    if _existe_tabla(conn, "finance_transaccion"):
        from modules.finance import service as fin_svc

        tot_mes = fin_svc.total_mes(conn, mes)
        eur_mes = tot_mes.get("EUR") or {}
        finanzas_out["ingreso_mes_eur"] = _centimos_a_eur(eur_mes.get("ingresos", 0))
        finanzas_out["gasto_mes_eur"] = _centimos_a_eur(eur_mes.get("gastos", 0))
        finanzas_out["balance_mes_eur"] = _centimos_a_eur(eur_mes.get("neto", 0))

        row_7d = conn.execute(
            "SELECT COALESCE(SUM(importe), 0) AS s FROM finance_transaccion "
            "WHERE tipo='gasto' AND moneda='EUR' AND deleted_at IS NULL "
            "AND substr(fecha, 1, 10) BETWEEN ? AND ?",
            (desde, hasta),
        ).fetchone()
        finanzas_out["gasto_7d_eur"] = _centimos_a_eur(row_7d["s"] if row_7d else 0)

        nombres_cat = {}
        if _existe_tabla(conn, "finance_categoria"):
            nombres_cat = {
                r["id"]: r["nombre"]
                for r in conn.execute("SELECT id, nombre FROM finance_categoria").fetchall()
            }
        gastos_cat = [g for g in fin_svc.gasto_por_categoria(conn, mes) if g.moneda == "EUR"]
        gastos_cat.sort(key=lambda g: -g.total)
        finanzas_out["top_categorias"] = [
            {
                "categoria": nombres_cat.get(g.categoria_id, "Sin categoría") if g.categoria_id else "Sin categoría",
                "gasto_eur": _centimos_a_eur(g.total),
            }
            for g in gastos_cat[:3]
        ]

        if _existe_tabla(conn, "finance_presupuesto") and _existe_tabla(conn, "finance_categoria"):
            finanzas_out["presupuestos_riesgo"] = [
                {
                    "categoria": e.categoria,
                    "porcentaje": e.porcentaje,
                    "gastado_eur": _centimos_a_eur(e.gastado),
                    "limite_eur": _centimos_a_eur(e.limite),
                }
                for e in fin_svc.estado_presupuestos(conn, mes)
                if e.porcentaje >= 80
            ]

    if _existe_tabla(conn, "finance_deuda"):
        row_d = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(importe), 0) AS s "
            "FROM finance_deuda WHERE saldada_at IS NULL AND deleted_at IS NULL"
        ).fetchone()
        if row_d:
            finanzas_out["deudas_abiertas_count"] = int(row_d["n"] or 0)
            finanzas_out["deudas_abiertas_eur"] = _centimos_a_eur(row_d["s"] or 0)

    # --- Cartera y Trading ---
    cartera_out: dict = {
        "total_eur": None,
        "pnl_eur": None,
        "pnl_pct": None,
        "posiciones": 0,
        "variacion_7d_pct": None,
        "ultimo_consejo": None,
    }
    if _existe_tabla(conn, "markets_operacion"):
        from modules.markets import service as mkt_svc

        cart = mkt_svc.cartera(conn)
        cartera_out["posiciones"] = len(cart.posiciones)
        precios = mkt_svc.precios(conn) if _existe_tabla(conn, "markets_precio") else {}
        tipos, _ = (
            mkt_svc.leer_tipos(conn)
            if _existe_tabla(conn, "markets_tipo_cambio")
            else ({"EUR": Decimal("1")}, None)
        )
        mapa = mkt_svc.mapeos(conn) if _existe_tabla(conn, "markets_instrumento") else {}

        valor_eur = cart.valor_total(precios, tipos) if precios else None
        coste_eur = cart.coste_total_eur(tipos)
        if valor_eur is not None:
            cartera_out["total_eur"] = _redondear_eur(valor_eur)
            if coste_eur is not None and coste_eur > 0:
                pnl = valor_eur - coste_eur
                cartera_out["pnl_eur"] = _redondear_eur(pnl)
                cartera_out["pnl_pct"] = _redondear_eur((pnl * Decimal("100")) / coste_eur)

        if _existe_tabla(conn, "markets_precio_historial") or _existe_tabla(conn, "markets_valoracion_mercado"):
            try:
                evo = mkt_svc.serie_evolucion(conn, clases=("accion", "materia"), tipos=tipos, mapa=mapa)
                pts = [p for p in (evo.get("puntos") or []) if p.get("fecha", "") >= desde]
                if len(pts) >= 2:
                    v0 = Decimal(str(pts[0]["valor_eur"]))
                    v1 = Decimal(str(pts[-1]["valor_eur"]))
                    if v0 > 0:
                        cartera_out["variacion_7d_pct"] = _redondear_eur(((v1 - v0) / v0) * Decimal("100"))
            except Exception:
                pass

    if _existe_tabla(conn, "trading_informe"):
        fila_f = conn.execute(
            "SELECT fecha FROM trading_informe WHERE fecha <> '' ORDER BY fecha DESC, id DESC LIMIT 1"
        ).fetchone()
        if fila_f:
            f_consejo = fila_f["fecha"]
            filas_r = conn.execute(
                "SELECT UPPER(TRIM(rating)) AS r, COUNT(*) AS n "
                "FROM trading_informe WHERE fecha = ? AND rating <> '' GROUP BY UPPER(TRIM(rating))",
                (f_consejo,),
            ).fetchall()
            conteos = {r["r"]: int(r["n"]) for r in filas_r}
            cartera_out["ultimo_consejo"] = {
                "fecha": f_consejo,
                "COMPRAR": conteos.get("COMPRAR", 0),
                "MANTENER": conteos.get("MANTENER", 0),
                "VENDER": conteos.get("VENDER", 0),
            }

    # --- Conocimiento (Segundo Cerebro) ---
    notas_indexadas = 0
    if _existe_tabla(conn, "cerebro_nota"):
        r_n = conn.execute("SELECT COUNT(*) AS n FROM cerebro_nota").fetchone()
        notas_indexadas = int(r_n["n"] or 0) if r_n else 0
    cuarentena_pendiente = 0
    cuarentena_propuesta = 0
    if _existe_tabla(conn, "cerebro_cuarentena"):
        r_p = conn.execute(
            "SELECT "
            "COALESCE(SUM(CASE WHEN estado='pendiente' THEN 1 ELSE 0 END), 0) AS pend, "
            "COALESCE(SUM(CASE WHEN estado='propuesta_lista' THEN 1 ELSE 0 END), 0) AS prop "
            "FROM cerebro_cuarentena"
        ).fetchone()
        if r_p:
            cuarentena_pendiente = int(r_p["pend"] or 0)
            cuarentena_propuesta = int(r_p["prop"] or 0)
    todo_res = _resumen_todo_vaults(vault_dirs, hoy=hoy, max_dias=umbral_todo_dias)
    conocimiento_out = {
        "notas_indexadas": notas_indexadas,
        "cuarentena_pendiente": cuarentena_pendiente,
        "cuarentena_propuesta_lista": cuarentena_propuesta,
        "todo_abiertas": todo_res["abiertas"],
        "todo_envejecidas_count": todo_res["envejecidas_count"],
        "todo_envejecidas": todo_res["envejecidas"],
    }

    # --- Agenda ---
    agenda_out: dict = {
        "vencidos": {"count": 0, "titulos": []},
        "proximos_7d": {"count": 0, "items": []},
    }
    if _existe_tabla(conn, "recordatorio"):
        venc = conn.execute(
            "SELECT titulo FROM recordatorio "
            "WHERE estado = 'pendiente' AND substr(vence_en, 1, 10) < ? "
            "ORDER BY vence_en ASC",
            (hasta,),
        ).fetchall()
        agenda_out["vencidos"] = {
            "count": len(venc),
            "titulos": [str(r["titulo"]) for r in venc[:3]],
        }

        prox = conn.execute(
            "SELECT titulo, vence_en, categoria FROM recordatorio "
            "WHERE estado = 'pendiente' AND substr(vence_en, 1, 10) BETWEEN ? AND ? "
            "ORDER BY vence_en ASC",
            (hasta, hasta_agenda_date.isoformat()),
        ).fetchall()
        agenda_out["proximos_7d"] = {
            "count": len(prox),
            "items": [
                {
                    "titulo": str(r["titulo"]),
                    "vence_en": str(r["vence_en"]),
                    "categoria": str(r["categoria"] or ""),
                }
                for r in prox[:5]
            ],
        }

    conexiones_ocultas: list[dict[str, Any]] = []
    if notas_indexadas >= 2:
        try:
            from core import cerebro

            conexiones_ocultas = cerebro.descubrir_conexiones_ocultas(conn, limite=3)
        except Exception:
            conexiones_ocultas = []

    # --- Texto compacto para Telegram ---
    lineas = [f"Briefing semanal VictorIA ({desde} -> {hasta})"]
    if resumen_alertas["total"]:
        top_tit = "; ".join(a["titulo"] for a in alertas[:2])
        lineas.append(
            f"• Alertas: {resumen_alertas['alta']} alta, {resumen_alertas['media']} media, "
            f"{resumen_alertas['info']} info ({top_tit})"
        )
    else:
        lineas.append("• Alertas: sin avisos activos.")

    lineas.append(
        f"• Finanzas: gasto 7d {finanzas_out['gasto_7d_eur']:.2f} € · "
        f"mes {finanzas_out['gasto_mes_eur']:.2f} € (balance {finanzas_out['balance_mes_eur']:+.2f} €)"
    )
    if cartera_out["total_eur"] is not None:
        pnl_txt = (
            f" · P&L {cartera_out['pnl_eur']:+.2f} € ({cartera_out['pnl_pct']:+.1f}%)"
            if cartera_out["pnl_eur"] is not None and cartera_out["pnl_pct"] is not None
            else ""
        )
        lineas.append(
            f"• Cartera: {cartera_out['total_eur']:.2f} € ({cartera_out['posiciones']} pos){pnl_txt}"
        )
    else:
        lineas.append(f"• Cartera: {cartera_out['posiciones']} posición(es) registrada(s)")
    if cartera_out["ultimo_consejo"]:
        uc = cartera_out["ultimo_consejo"]
        lineas.append(
            f"• Consejo ({uc['fecha']}): {uc['COMPRAR']} comprar · {uc['MANTENER']} mantener · {uc['VENDER']} vender"
        )
    lineas.append(
        f"• Segundo Cerebro: {notas_indexadas} nota(s) indexada(s) · "
        f"{cuarentena_pendiente + cuarentena_propuesta} en cuarentena"
    )
    if todo_res["presente"]:
        lineas.append(
            f"• TODO vault: {todo_res['abiertas']} abierta(s) · "
            f"{todo_res['envejecidas_count']} >{umbral_todo_dias} días"
        )
    if conexiones_ocultas:
        top_c = conexiones_ocultas[0]
        lineas.append(
            f"• Conexiones ocultas: {len(conexiones_ocultas)} sugerencia(s) "
            f"(p. ej. {top_c['origen']['titulo']} ↔ {top_c['destino']['titulo']})"
        )
    lineas.append(
        f"• Agenda: {agenda_out['vencidos']['count']} vencido(s) · "
        f"{agenda_out['proximos_7d']['count']} próximo(s) en 7 días"
    )

    return {
        "periodo": {"desde": desde, "hasta": hasta, "mes": mes},
        "alertas": alertas,
        "resumen_alertas": resumen_alertas,
        "finanzas": finanzas_out,
        "cartera": cartera_out,
        "conocimiento": conocimiento_out,
        "conexiones_ocultas": conexiones_ocultas,
        "agenda": agenda_out,
        "texto_resumen": "\n".join(lineas),
    }
