"""Módulo Análisis: el informe de mercado, con su coste y sus auditorías.

Clasificación `public`: **todo lo que entra es dato público** (S1). El ticker, los
cierres guardados, las cuentas de la SEC, los titulares y los mensajes de
StockTwits son de dominio público; no hay ninguna posición, cantidad ni importe
en el camino. Por eso el router lo deja salir a un proveedor externo, que es lo
que la clasificación declara en el punto de origen (ADR 002).

Necesita LLM: el debate (toro, oso, riesgo y gestor) es un modelo leyendo los
cuatro informes. La ruta sin LLM está escrita en `ruta_sin_llm` y es real: los
cuatro analistas, las dos auditorías y el coste de red se calculan igual; lo que
no hay es debate ni `rating`, y el informe lo dice.

El módulo **no habla con el proveedor**: el debate va por `core.router`, que
resuelve la clave y aplica la clasificación. Acá no se lee ninguna credencial ni
se abre ningún socket propio.

**Nunca lanza.** Un `command` devuelve `{"ok": True, ...}` o
`{"ok": False, "error": str}`; una `query` devuelve la misma forma con `error`
puesto en vez de reventar, porque la pantalla (T8) no tiene por qué envolver cada
llamada en un `try`.
"""

from __future__ import annotations

from typing import Callable

from core.module import ModuloBase

from . import service


class Analisis(ModuloBase):
    """Recibe un proveedor de conexión, no una conexión.

    FastAPI ejecuta los endpoints síncronos en un pool de hilos y una conexión
    SQLite no cruza hilos. Abrir una por consulta resuelve el problema y en
    SQLite cuesta nada.
    """

    # La ruta sin LLM, escrita donde `validar()` la encuentra (regla dura 7). No
    # es una promesa: es lo que hace `service.analizar` cuando el debate falla.
    ruta_sin_llm = (
        "Sin LLM el informe se genera igual: los cuatro analistas, las dos "
        "auditorías y el coste de red son aritmética y datos públicos. El debate "
        "no se corre, el rating queda vacío y el informe lo dice. El módulo no "
        "llama a ningún proveedor por su cuenta: el debate va por el router, que "
        "puede rechazarlo sin que nada se rompa."
    )

    def __init__(self, conn_provider: Callable[[], object]) -> None:
        super().__init__(
            nombre="trading",
            titulo="Análisis",
            clasificacion="public",
            necesita_llm=True,
            tablas=service.TABLAS,
            prefijo_tablas="trading",
        )
        self._conn_provider = conn_provider

    def _con(self, fn):
        """El proveedor entrega un gestor de contexto, no una conexión suelta.

        Así el módulo no cierra una conexión que no creó: en la app cada llamada
        abre y cierra la suya; en los tests se comparte una en memoria.
        """
        with self._conn_provider() as conn:
            return fn(conn)

    def queries(self):
        return {
            "informe": self.informe,
            "informes": self.informes,
        }

    def commands(self):
        """Escrituras por el contrato del ADR 003.

        `analizar` no es idempotente por naturaleza: dos corridas son dos
        informes, con su fecha y su coste. La spec no define una clave natural y
        no se inventa una.
        """
        return {
            "analizar": self.analizar,
        }

    def informe(self, informe_id: int) -> dict:
        """El informe con sus secciones.

        Un id desconocido devuelve la misma forma con `error` puesto y sin
        secciones: es un dato que falta, no una excepción que la pantalla tenga
        que atrapar.
        """
        try:
            return self._con(lambda conn: service.informe(conn, informe_id))
        except service.ErrorTrading as exc:
            return {
                "id": informe_id,
                "ticker": "",
                "fecha": "",
                "creado": "",
                "rating": "",
                "proveedor": "",
                "modelo": "",
                "tokens_entrada": 0,
                "tokens_salida": 0,
                "llamadas": 0,
                "error": str(exc),
                "cartera_incluida": False,
                "escalado": False,
                "secciones": {},
            }
        except Exception as exc:  # noqa: BLE001 - una query no tumba la pantalla
            return {
                "id": informe_id,
                "ticker": "",
                "fecha": "",
                "creado": "",
                "rating": "",
                "proveedor": "",
                "modelo": "",
                "tokens_entrada": 0,
                "tokens_salida": 0,
                "llamadas": 0,
                "error": f"no se pudo leer el informe {informe_id}: "
                         f"{type(exc).__name__}: {exc}",
                "cartera_incluida": False,
                "escalado": False,
                "secciones": {},
            }

    def informes(self) -> list[dict]:
        """Los informes guardados, el más nuevo primero. Sin secciones."""
        return self._con(service.informes)

    def analizar(self, ticker: str, *, incluir_cartera: bool = False,
                 escalar: bool = False, hasta: str | None = None,
                 rondas: int = 1, router=None) -> dict:
        """Corre el análisis de un ticker y lo guarda.

        `incluir_cartera` agrega el consejo sobre la posición del usuario y
        `escalar` autoriza **un** reintento explícito de ese pedido al proveedor
        externo si el modelo local no está (L13). Los dos van apagados por
        defecto: sin ellos el módulo sigue siendo de sólo datos públicos y no lee
        la cartera. `escalar` sin `incluir_cartera` no hace nada, porque no hay
        pedido que escalar.

        `router` se inyecta sólo para probar sin red: en la app va `None` y el
        debate construye el router de verdad. Un fallo vuelve como `error`, nunca
        como excepción.
        """
        try:
            datos = self._con(
                lambda conn: service.analizar(
                    ticker, conn=conn, router=router, hasta=hasta, rondas=rondas,
                    incluir_cartera=incluir_cartera, escalar=escalar,
                )
            )
        except Exception as exc:  # noqa: BLE001 - un command nunca lanza
            return {
                "ok": False,
                "error": f"no se pudo analizar {ticker}: {type(exc).__name__}: {exc}",
            }

        if datos.get("id") is None:
            # Se corrió el análisis pero no se pudo guardar: no hay informe que
            # devolver, y presentar uno sin id sería mentir.
            return {"ok": False, "error": datos.get("error") or "no se guardó el informe"}
        return {"ok": True, **datos}
