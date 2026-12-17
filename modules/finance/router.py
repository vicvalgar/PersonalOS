"""Rutas web y API del módulo de finanzas (AvaricIA)."""

from __future__ import annotations

import calendar
import sqlite3
from datetime import date
from typing import Callable

from fastapi import APIRouter, Body, Request
from fastapi.responses import HTMLResponse, JSONResponse

from core import patrimonio
from core.money import ErrorDinero, repartir_igual
from modules.finance import service as fin


def _campo(cuerpo: dict, clave: str, defecto: str = "") -> str:
    """Un campo del formulario, siempre cadena: el navegador manda texto."""
    valor = cuerpo.get(clave)
    return defecto if valor is None else str(valor).strip()


def _personas(miembros) -> dict[str, int]:
    """Un color por persona, por orden alfabético y estable (S5).

    El orden es el que devuelve el servicio (por nombre), así que el mismo grupo
    se pinta igual en cada visita. Con más de cuatro personas los tokens se
    repiten en orden; el nombre siempre va escrito al lado, así que el color
    nunca es el único dato.
    """
    return {miembro.id: indice % 4 + 1 for indice, miembro in enumerate(miembros)}


def _cada_uno(importe: int, personas: int) -> int:
    """Lo que sale por persona, redondeado a la unidad menor más cercana.

    Es una **aproximación para leer**, no el dato: el reparto guardado es exacto
    y suma el importe (S2, S4). Sin floats: se redondea a la mitad hacia arriba
    con enteros, `(2 * importe + n) // (2 * n)`, así 58,30 € entre cuatro da
    14,58 € y 10,00 € entre tres da 3,33 €.
    """
    return (2 * importe + personas) // (2 * personas)


def crear_router(shell) -> APIRouter:
    """Construye el router de finanzas leyendo estado dinámico desde `shell`."""
    router = APIRouter()

    def _modulo_finance():
        return next((m for m in shell.modulos if m.nombre == "finance"), None)

    def _accion_finance(accion: Callable[[object], dict]):
        """Ejecuta una escritura de Finance y traduce el error de dominio a 400.

        Un error de dominio es un mensaje para el usuario, no un 500: la página lo
        muestra tal cual y nunca ve un traceback.

        `IntegrityError` entra acá porque el servicio deja escapar las colisiones de
        nombre único de la base (un grupo o un miembro repetido) en vez de lanzar
        `ErrorFinanzas`. Los `RAISE(ABORT, ...)` de los triggers ya vienen en
        castellano y se muestran tal cual.
        """
        try:
            with shell.conexion() as conn:
                return {"ok": True, **accion(conn)}
        except (fin.ErrorFinanzas, ErrorDinero) as error:
            return JSONResponse(status_code=400, content={"ok": False, "error": str(error)})
        except sqlite3.IntegrityError as error:
            detalle = str(error)
            if "UNIQUE constraint failed" in detalle:
                detalle = "ya existe un registro con ese nombre"
            return JSONResponse(status_code=400, content={"ok": False, "error": detalle})

    def _etiqueta_mes(periodo: str) -> str:
        """«Marzo»: el nombre del mes de un periodo `AAAA-MM`.

        El nombre va en castellano y con mayúscula porque es una etiqueta de la
        pantalla, y la tabla de meses ya vive en este archivo. El año se pinta
        aparte, en pequeño, al lado.
        """
        return shell._MESES[int(periodo[5:7]) - 1].capitalize()

    def _datos_tendencia(conn, periodo: str) -> dict:
        """El gasto de los últimos meses, ya en texto, con una serie por moneda.

        Si la base sólo cubre un mes, `meses` trae uno y la pantalla lo dice en vez
        de dibujar una barra sola que no compara nada. Los meses anteriores al
        primer movimiento guardado no llegan acá: el servicio no los inventa.
        """
        tendencia = fin.gasto_por_mes(conn, hasta=periodo)
        return {
            "meses": tendencia.meses,
            "series": [
                {
                    "moneda": serie.moneda,
                    "total": serie.total,
                    "meses": [
                        {
                            "periodo": mes.periodo,
                            "etiqueta": _etiqueta_mes(mes.periodo),
                            "anio": mes.periodo[:4],
                            "total": mes.total,
                            "porcentaje": mes.porcentaje,
                            "ancho": mes.ancho,
                            "en_curso": mes.periodo == periodo,
                        }
                        for mes in serie.meses
                    ],
                }
                for serie in tendencia.series
            ],
            "primer_mes": (
                f"{_etiqueta_mes(tendencia.meses[0])} de {tendencia.meses[0][:4]}"
                if tendencia.meses
                else ""
            ),
        }

    def _datos_finance_personal(conn) -> dict:
        """Todo lo que necesita la página personal, ya derivado por el servicio.

        La plantilla no consulta ni suma (S3): recibe los saldos y los pendientes
        calculados. Los importes viajan como enteros en unidades menores.
        """
        hoy = date.today()
        periodo = hoy.strftime("%Y-%m")
        ultimo = calendar.monthrange(hoy.year, hoy.month)[1]

        cuentas = fin.cuentas(conn)
        categorias = fin.categorias(conn)
        grupos = []
        for grupo in fin.grupos(conn):
            miembros = fin.miembros(conn, grupo.id)
            saldos = fin.saldos(conn, grupo.id)
            grupos.append(
                {
                    "id": grupo.id,
                    "nombre": grupo.nombre,
                    "moneda": grupo.moneda,
                    "miembros": miembros,
                    "nombres": {m.id: m.nombre for m in miembros},
                    "saldos": [
                        {"miembro": m, "saldo": saldos[m.id]}
                        for m in miembros
                        if m.id in saldos
                    ],
                    "gastos": fin.gastos_compartidos(conn, grupo.id),
                }
            )

        pendientes = fin.deudas(conn)
        deudas_por_persona = [
            {
                "deudor": deudor,
                "deudas": [
                    deuda
                    for deuda in pendientes
                    if deuda.persona == deudor.persona and deuda.moneda == deudor.moneda
                ],
            }
            for deudor in fin.deudores(conn)
        ]

        return {
            "periodo": periodo,
            "cuentas": cuentas,
            "nombres_cuenta": {c.id: c.nombre for c in cuentas},
            "transacciones": fin.transacciones(
                conn, desde=f"{periodo}-01", hasta=f"{periodo}-{ultimo:02d}"
            ),
            "categorias": categorias,
            "nombres_categoria": {c.id: c.nombre for c in categorias},
            "totales": fin.total_mes(conn, periodo),
            "grupos": grupos,
            "deudas": pendientes,
            "deudas_por_persona": deudas_por_persona,
            "saldadas": [
                deuda
                for deuda in fin.deudas(conn, incluir_saldadas=True)
                if deuda.saldada_at is not None
            ],
            "por_cobrar": fin.total_por_cobrar(conn),
            "presupuestos": fin.estado_presupuestos(conn, periodo),
            "reparto_categorias": fin.reparto_gasto_por_categoria(conn, periodo),
            "tendencia": _datos_tendencia(conn, periodo),
            "recurrentes": fin.detectar_recurrentes(conn),
            "prevision": fin.prevision_mes(conn, periodo),
            "patrimonio": patrimonio.resumen_patrimonio(conn, mes=periodo),
            "reglas_categoria": fin.listar_reglas_categoria(conn),
        }

    def _datos_compartido(conn, grupo_elegido: str = "") -> dict:
        """El grupo, sus gastos y las transferencias que lo dejan a cero (S1, S7).

        Todo derivado por el servicio: acá se junta lo que la plantilla pinta y se
        asigna un color por persona. La plantilla no consulta ni suma, y los
        importes viajan como enteros en unidades menores.
        """
        grupos = []
        for grupo in fin.grupos(conn):
            miembros = fin.miembros(conn, grupo.id)
            colores = _personas(miembros)
            nombres = {miembro.id: miembro.nombre for miembro in miembros}

            gastos = []
            total = 0
            for gasto in fin.gastos_compartidos(conn, grupo.id):
                partes = fin.partes(conn, gasto.id)
                if gasto.estado == "cerrado":
                    total += gasto.importe
                gastos.append(
                    {
                        "id": gasto.id,
                        "concepto": gasto.nota or "sin concepto",
                        "fecha": gasto.fecha,
                        "importe": gasto.importe,
                        "moneda": gasto.moneda,
                        "estado": gasto.estado,
                        "pagador": nombres.get(gasto.pagador_id, "quien ya no está"),
                        "persona": colores.get(gasto.pagador_id, 0),
                        "participantes": [parte.nombre for parte in partes],
                        "desigual": fin.reparto_desigual(conn, gasto.id),
                        "cada_uno": _cada_uno(gasto.importe, len(partes)) if partes else 0,
                    }
                )

            grupos.append(
                {
                    "id": grupo.id,
                    "nombre": grupo.nombre,
                    "moneda": grupo.moneda,
                    "miembros": [
                        {"id": miembro.id, "nombre": miembro.nombre,
                         "persona": colores[miembro.id]}
                        for miembro in miembros
                    ],
                    "gastos": gastos,
                    "total": total,
                    "pagado": [
                        {
                            "miembro_id": fila.miembro_id,
                            "nombre": fila.nombre,
                            "persona": colores.get(fila.miembro_id, 0),
                            "total": fila.total,
                            "porcentaje": fila.porcentaje,
                            "ancho": fila.ancho,
                        }
                        for fila in fin.pagado_por_miembro(conn, grupo.id)
                    ],
                    "transferencias": [
                        {
                            "de_id": transferencia.de_id,
                            "de_nombre": transferencia.de_nombre,
                            "de_persona": colores.get(transferencia.de_id, 0),
                            "a_id": transferencia.a_id,
                            "a_nombre": transferencia.a_nombre,
                            "a_persona": colores.get(transferencia.a_id, 0),
                            "importe": transferencia.importe,
                        }
                        for transferencia in fin.liquidacion_minima(conn, grupo.id)
                    ],
                }
            )

        elegido = next(
            (grupo for grupo in grupos if grupo["id"] == grupo_elegido),
            grupos[0] if grupos else None,
        )
        return {"grupos": grupos, "grupo": elegido, "hoy": date.today().isoformat()}

    @router.get("/modulo/finance", response_class=HTMLResponse)
    def vista_finance(request: Request, grupo: str = ""):
        """La pantalla principal: un grupo, sus gastos y quién debe a quién (S1)."""
        if _modulo_finance() is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )
        with shell.conexion() as conn:
            datos = _datos_compartido(conn, grupo)
        return shell.plantillas.TemplateResponse(
            request,
            "finance.html",
            shell._contexto(
                request,
                activo="finance",
                datos=datos,
                aviso_telegram=request.query_params.get("telegram", ""),
            ),
        )

    @router.get("/modulo/finance/personal", response_class=HTMLResponse)
    def vista_finance_personal(request: Request):
        """Lo personal, en su propia página (S8)."""
        if _modulo_finance() is None:
            return shell.plantillas.TemplateResponse(
                request, "vacio.html", shell._contexto(request, activo="")
            )
        with shell.conexion() as conn:
            datos = _datos_finance_personal(conn)
        return shell.plantillas.TemplateResponse(
            request,
            "finance_personal.html",
            shell._contexto(request, activo="finance", datos=datos),
        )

    @router.post("/api/finance/cuentas")
    def api_finance_cuenta(cuerpo: dict = Body(...)):
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            ident = fin.crear_cuenta(
                conn,
                _campo(cuerpo, "nombre"),
                _campo(cuerpo, "tipo", "corriente"),
                _campo(cuerpo, "moneda", "EUR"),
            )
            return {"id": ident}

        return _accion_finance(accion)

    @router.post("/api/finance/categorias")
    def api_finance_categoria(cuerpo: dict = Body(...)):
        """Alta de categoría: sin ella el desplegable de movimientos sólo ofrece «sin categoría»."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            ident = fin.crear_categoria(
                conn, _campo(cuerpo, "nombre"), _campo(cuerpo, "tipo", "gasto")
            )
            return {"id": ident}

        return _accion_finance(accion)

    @router.post("/api/finance/movimientos")
    def api_finance_movimiento(cuerpo: dict = Body(...)):
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            cat_raw = _campo(cuerpo, "categoria_id") or None
            nota = _campo(cuerpo, "nota")
            tipo = _campo(cuerpo, "tipo", "gasto")
            nueva = fin.registrar(
                conn,
                _campo(cuerpo, "cuenta_id"),
                _campo(cuerpo, "fecha"),
                tipo,
                _campo(cuerpo, "importe"),
                categoria_id=cat_raw,
                nota=nota,
                auto_categorizar=(cat_raw is None),
            )
            return {"nueva": nueva}

        return _accion_finance(accion)

    @router.post("/api/finance/movimientos/categoria")
    def api_finance_movimiento_categoria(cuerpo: dict = Body(...)):
        """A20: edita la categoría de una transacción ya registrada."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            fin.cambiar_categoria_transaccion(
                conn,
                _campo(cuerpo, "id"),
                _campo(cuerpo, "categoria_id") or None,
                aprender=bool(cuerpo.get("aprender")),
            )
            return {}

        return _accion_finance(accion)

    @router.get("/api/finance/reglas-categoria")
    def api_finance_reglas_categoria():
        """Lista las reglas aprendidas para autocategorización de movimientos."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}
        with shell.conexion() as conn:
            return {"ok": True, "reglas": fin.listar_reglas_categoria(conn)}

    @router.post("/api/finance/reglas-categoria")
    def api_finance_crear_regla_categoria(cuerpo: dict = Body(...)):
        """Guarda o actualiza una regla aprendida `patrón -> categoría`."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            regla = fin.guardar_regla_categoria(
                conn,
                _campo(cuerpo, "patron"),
                _campo(cuerpo, "categoria_id"),
                tipo=str(cuerpo.get("tipo") or "gasto").strip() or "gasto",
            )
            return {"regla": regla}

        return _accion_finance(accion)

    @router.post("/api/finance/movimientos/importar-csv")
    def api_finance_importar_csv(cuerpo: dict = Body(...)):
        """Importa un extracto CSV bancario en una cuenta de forma idempotente."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            res = fin.importar_csv(
                conn,
                _campo(cuerpo, "cuenta_id"),
                _campo(cuerpo, "csv"),
            )
            return res

        return _accion_finance(accion)

    @router.post("/api/finance/grupos")
    def api_finance_grupo(cuerpo: dict = Body(...)):
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            ident = fin.crear_grupo(
                conn, _campo(cuerpo, "nombre"), _campo(cuerpo, "moneda", "EUR")
            )
            return {"id": ident}

        return _accion_finance(accion)

    @router.post("/api/finance/miembros")
    def api_finance_miembro(cuerpo: dict = Body(...)):
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            ident = fin.crear_miembro(
                conn, _campo(cuerpo, "grupo_id"), _campo(cuerpo, "nombre")
            )
            return {"id": ident}

        return _accion_finance(accion)

    @router.post("/api/finance/gastos")
    def api_finance_gasto(cuerpo: dict = Body(...)):
        """Gasto compartido repartido a partes iguales entre los miembros del grupo."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            grupo_id = _campo(cuerpo, "grupo_id")
            gasto_id = fin.crear_gasto_compartido(
                conn,
                grupo_id,
                _campo(cuerpo, "pagador_id"),
                _campo(cuerpo, "fecha"),
                _campo(cuerpo, "importe"),
                nota=_campo(cuerpo, "nota"),
            )
            if gasto_id is None:
                raise fin.ErrorFinanzas("ese gasto ya estaba registrado")

            gasto = fin.gasto_compartido(conn, gasto_id)
            miembros = fin.miembros(conn, grupo_id)
            partes = repartir_igual(gasto.importe, len(miembros))
            fin.repartir_gasto(
                conn, gasto_id, {m.id: parte for m, parte in zip(miembros, partes)}
            )
            fin.cerrar_gasto(conn, gasto_id)
            return {"id": gasto_id, "reparto": partes}

        return _accion_finance(accion)

    @router.post("/api/finance/gastos/reparto")
    def api_finance_gasto_reparto(cuerpo: dict = Body(...)):
        """Gasto compartido con reparto desigual exacto por persona (tickets/ítems)."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        partes_raw = cuerpo.get("partes")
        en_centimos = bool(cuerpo.get("en_centimos"))
        if not isinstance(partes_raw, dict) or not partes_raw:
            return {"ok": False, "error": "hace falta al menos una parte para repartir"}

        def accion(conn):
            from core.money import a_centimos

            partes_centimos: dict[str, int] = {}
            for miembro_id, valor in partes_raw.items():
                mid = str(miembro_id).strip()
                if not mid:
                    continue
                txt = str(valor if valor is not None else "").strip()
                if not txt:
                    continue
                if en_centimos:
                    if isinstance(valor, bool) or not isinstance(valor, int):
                        raise fin.ErrorFinanzas("en_centimos=True requiere enteros")
                    cent = valor
                else:
                    cent = a_centimos(txt)
                if cent < 0:
                    raise fin.ErrorFinanzas("la parte de un miembro no puede ser negativa")
                if cent > 0:
                    partes_centimos[mid] = cent

            if not partes_centimos:
                raise fin.ErrorFinanzas("al menos una persona tiene que tener importe > 0")

            total_partes = sum(partes_centimos.values())
            importe_raw = _campo(cuerpo, "importe")
            importe_final = a_centimos(importe_raw) if importe_raw else total_partes
            if importe_final != total_partes:
                raise fin.ErrorFinanzas(
                    f"el reparto suma {total_partes} céntimos y el gasto es de {importe_final}"
                )

            gasto_id = fin.crear_gasto_compartido(
                conn,
                _campo(cuerpo, "grupo_id"),
                _campo(cuerpo, "pagador_id"),
                _campo(cuerpo, "fecha"),
                importe_final,
                nota=_campo(cuerpo, "concepto") or _campo(cuerpo, "nota"),
            )
            if gasto_id is None:
                raise fin.ErrorFinanzas("ese gasto ya estaba registrado")

            fin.repartir_gasto(conn, gasto_id, partes_centimos)
            fin.cerrar_gasto(conn, gasto_id)
            return {"id": gasto_id, "reparto": partes_centimos, "importe": importe_final}

        return _accion_finance(accion)

    @router.post("/api/finance/gastos/participantes")
    def api_finance_gasto_participantes(cuerpo: dict = Body(...)):
        """Un gasto con quién pagó y quiénes participan, repartido y cerrado de una vez."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        participantes = cuerpo.get("participantes") or []
        if isinstance(participantes, str):
            participantes = [participantes]
        participantes = [str(p).strip() for p in participantes if str(p).strip()]

        def accion(conn):
            if not participantes:
                raise fin.ErrorFinanzas(
                    "hace falta al menos un participante para repartir el gasto"
                )
            gasto_id = fin.crear_gasto_compartido(
                conn,
                _campo(cuerpo, "grupo_id"),
                _campo(cuerpo, "pagador_id"),
                _campo(cuerpo, "fecha"),
                _campo(cuerpo, "importe"),
                nota=_campo(cuerpo, "concepto") or _campo(cuerpo, "nota"),
            )
            if gasto_id is None:
                raise fin.ErrorFinanzas("ese gasto ya estaba registrado")

            fin.repartir_gasto_igual(conn, gasto_id, participantes)
            fin.cerrar_gasto(conn, gasto_id)
            return {
                "id": gasto_id,
                "reparto": [parte.importe for parte in fin.partes(conn, gasto_id)],
            }

        return _accion_finance(accion)

    @router.post("/api/finance/liquidaciones/transferencia")
    def api_finance_liquidacion_transferencia(cuerpo: dict = Body(...)):
        """Da por hecho uno de los pagos de «quién debe a quién» (S7)."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            grupo_id = _campo(cuerpo, "grupo_id")
            de_id = _campo(cuerpo, "de_id")
            a_id = _campo(cuerpo, "a_id")
            pendiente = next(
                (
                    transferencia
                    for transferencia in fin.liquidacion_minima(conn, grupo_id)
                    if transferencia.de_id == de_id and transferencia.a_id == a_id
                ),
                None,
            )
            if pendiente is None:
                raise fin.ErrorFinanzas("esa transferencia ya no está pendiente")
            ident = fin.liquidar(
                conn,
                grupo_id,
                de_id,
                a_id,
                _campo(cuerpo, "fecha") or date.today().isoformat(),
                pendiente.importe,
                _campo(cuerpo, "nota"),
            )
            return {"id": ident, "importe": pendiente.importe}

        return _accion_finance(accion)

    @router.post("/api/finance/liquidaciones")
    def api_finance_liquidacion(cuerpo: dict = Body(...)):
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            ident = fin.liquidar(
                conn,
                _campo(cuerpo, "grupo_id"),
                _campo(cuerpo, "de_id"),
                _campo(cuerpo, "a_id"),
                _campo(cuerpo, "fecha"),
                _campo(cuerpo, "importe"),
                _campo(cuerpo, "nota"),
            )
            return {"id": ident}

        return _accion_finance(accion)

    @router.post("/api/finance/presupuestos")
    def api_finance_presupuesto(cuerpo: dict = Body(...)):
        """Fija el presupuesto de una categoría de gasto para un mes."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            ident = fin.crear_presupuesto(
                conn,
                _campo(cuerpo, "categoria_id"),
                _campo(cuerpo, "periodo") or date.today().strftime("%Y-%m"),
                _campo(cuerpo, "importe"),
                _campo(cuerpo, "moneda", "EUR") or "EUR",
            )
            return {"id": ident}

        return _accion_finance(accion)

    @router.post("/api/finance/presupuestos/borrar")
    def api_finance_presupuesto_borrar(cuerpo: dict = Body(...)):
        """Quita el presupuesto. Es un borrado suave: la fila queda marcada."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            ident = _campo(cuerpo, "id")
            if not fin.borrar_presupuesto(conn, ident):
                raise fin.ErrorFinanzas("ese presupuesto no existe o ya estaba quitado")
            return {"id": ident}

        return _accion_finance(accion)

    @router.post("/api/finance/deudas")
    def api_finance_deuda(cuerpo: dict = Body(...)):
        """Apunta una deuda personal: un préstamo, no un gasto compartido (S12)."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            ident = fin.crear_deuda(
                conn,
                _campo(cuerpo, "persona"),
                _campo(cuerpo, "concepto"),
                _campo(cuerpo, "importe"),
                fecha=_campo(cuerpo, "fecha") or None,
                moneda=_campo(cuerpo, "moneda", "EUR") or "EUR",
            )
            if ident is None:
                raise fin.ErrorFinanzas("esa deuda ya estaba apuntada")
            return {"id": ident}

        return _accion_finance(accion)

    @router.post("/api/finance/deudas/saldar")
    def api_finance_deuda_saldar(cuerpo: dict = Body(...)):
        """Marca la deuda como cobrada. La fila no se borra (S13)."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            ident = _campo(cuerpo, "id")
            if not fin.saldar_deuda(conn, ident):
                raise fin.ErrorFinanzas("esa deuda no existe, ya estaba saldada o se quitó")
            return {"id": ident}

        return _accion_finance(accion)

    @router.post("/api/finance/deudas/borrar")
    def api_finance_deuda_borrar(cuerpo: dict = Body(...)):
        """Quita la deuda porque se cargó mal. Es un borrado suave (S13)."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}

        def accion(conn):
            ident = _campo(cuerpo, "id")
            if not fin.borrar_deuda(conn, ident):
                raise fin.ErrorFinanzas("esa deuda no existe o ya estaba quitada")
            return {"id": ident}

        return _accion_finance(accion)

    @router.get("/api/finance/prevision")
    def api_finance_prevision(periodo: str = ""):
        """Devuelve la previsión de cierre de mes y gastos recurrentes detectados."""
        if _modulo_finance() is None:
            return {"ok": False, "error": "módulo no disponible"}
        per = periodo.strip() or date.today().strftime("%Y-%m")
        with shell.conexion() as conn:
            return {
                "ok": True,
                "periodo": per,
                "prevision": fin.prevision_mes(conn, per),
                "recurrentes": fin.detectar_recurrentes(conn),
            }

    return router
