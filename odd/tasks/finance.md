# Finance personal

Módulo de gastos con reparto compartido. Cierra el MVP de la auditoría
(Core + Telegram + captura + Finance) y es la última pieza de F4 que falta.

## Specs

S1. El dinero de Finance se guarda en unidades menores, como enteros.
    Auditoría §3.6: «Dinero en unidades menores (enteros); moneda por grupo.»

S2. Todo reparto suma exactamente el importe; el sobrante se reparte por mayor
    resto. Auditoría §3.6: «`sum(split) = amount` siempre; los céntimos
    sobrantes, por el método del mayor resto.»

S3. Neto y pendiente de recuperar son derivados, nunca columnas.
    Auditoría §3.6: «Si adelantas 120 € y tu parte es 30 €, el gasto neto es
    30 € y «pendiente de recuperar» es 90 €: ambos **derivados**, nunca
    guardados.»

S4. Una liquidación no es un gasto. Auditoría §3.6: «Una liquidación es un
    registro propio y no genera gasto.»

S5. Las tablas son las nueve declaradas. Auditoría §3.6: «**Finance:**
    `account`, `category`, `transaction`, `budget`, `group`, `member`,
    `shared_expense`, `split`, `settlement`.»

S6. Integridad en la base, no sólo en Python. Auditoría §3.5: «claves foráneas
    activas, `CHECK` en repartos, `integrity_check` nocturno.»

S7. Identidad estable y editable. Auditoría §3.6: «Claves **UUIDv7** generadas
    por el cliente; `rev` y `deleted_at` en toda entidad editable, para dejar
    abierta la puerta a una sync futura.»

S8. Por Telegram sólo se registra, con confirmación mínima. Auditoría §8:
    «Para Finance: registrar gastos por Telegram, con respuestas limitadas a
    confirmaciones mínimas. Saldos, historiales y detalles se quedan en la web
    hasta que se apruebe expresamente su exposición por el bot.»

S9. Finance no sale del PC en claro. Auditoría §4: «**Finance fuera del
    portátil:** si el portátil recibe copias de seguridad, van **cifradas** (por
    ejemplo con `age`/`restic` **\[P\]**) o sin datos de Finance.»

S10. Criterio de aceptación del módulo. Auditoría §9: «`sum(split) = amount`
     siempre; el caso de 120 € → 30 € netos y 90 € pendientes sale bien;
     liquidaciones sin duplicar gasto».

S11. Dinero e idempotencia se prueban por tabla y por propiedades. ADR 004:
     «tests de tabla y propiedades para dinero, privacidad e idempotencia».

S12. Una **deuda personal es un préstamo, no un gasto compartido**. Pedido del
     usuario: «Abraham me debe 7,5 concepto: Tabanco». Yo pagué por él y él me
     debe el importe entero: no hay reparto, no hay grupo y yo no tengo parte.
     Se guarda en una tabla propia, `finance_deuda`, con persona, concepto,
     importe, fecha y `saldada_at`. Es la **décima tabla** y no está en la lista
     de la auditoría (§3.6 lista nueve): es un desvío declarado, decidido con el
     usuario, porque forzar la deuda al modelo de grupos exigiría un grupo por
     persona y una parte que no existe.

S13. Quitar y saldar son acciones distintas y ninguna borra historia. «Quitar»
     marca `deleted_at` (la deuda se cargó mal); «saldar» marca `saldada_at` (la
     deuda existió y se cobró). Una deuda saldada no cuenta en lo que le deben a
     uno, pero sigue visible en su sección.

S14. La deuda no toca el reparto. No crea `shared_expense`, no crea `split`, no
     mueve `pendiente` de ningún grupo y no es una liquidación. Los triggers de
     T2 y la aritmética de T4 quedan intactos.

## Tasks

| ID | Qué | Specs | Ruta | Commit |
| --- | --- | --- | --- | --- |
| T1 | `core/money.py`: importes enteros en unidades menores y reparto por mayor resto | S1, S2, S11 | inline | da742b6 |
| T2 | Esquema Finance: las nueve tablas con FK, triggers de reparto, UUIDv7, `rev`, `deleted_at` | S5, S6, S7 | inline | fc75263 |
| T3 | Servicio: cuentas, categorías, transacciones y sus derivados | S1, S3, S11 | inline | — |
| T4 | Grupos, miembros, gasto compartido, splits y liquidaciones; el caso 120/30/90 como test de aceptación | S2, S3, S4, S10 | worker | e548a39 |
| T5 | UI web `/modulo/finance`: alta de gasto, saldos y pendientes | S3, S8 | worker | 4e75e99 |
| T5b | Traducir `IntegrityError` a `ErrorFinanzas` en el servicio | S11 | inline | 2668348 |
| T5c | Alta de categorías desde la página y resumen del mes por moneda | S1, S3, S11 | worker | d957dca |
| T6 | Telegram `/gasto` con confirmación mínima, sin saldos ni historiales | S8 | worker | 05ddb0f |
| T7 | Presupuesto por categoría, y `gasto_por_categoria` por moneda | S5, S11 | worker | f9ecc23 |
| T8 | Deudas personales: tabla `finance_deuda`, servicio, web y `/debe` por Telegram | S12, S13, S14 | worker | 8f047bf |

## Log

L1. Pedido del usuario, verbatim: «Ok que paso toca ahora? El TradingAgents? O
    que». Después de explicar que TradingAgents es F5 y está fuera del producto
    como experimento aislado, el usuario eligió la opción «Finance personal
    (recomendado)».

L5. Corrección de especificación, 2026-11-07. El caso de aceptación que el padre
    pidió para T5 era aritméticamente imposible: 120 € repartidos **a partes
    iguales** entre dos son 60/60, no 30/90. El worker lo detectó, implementó el
    reparto igual que pedía el entregable y partió el caso en dos tests: uno con
    el reparto igual (120 → 60/-60, liquidación de 60 → 0/0) y otro que siembra
    el 30/90 por el servicio y comprueba que la página lo muestra y que liquidar
    los 90 deja ambos en cero. S10 sigue cubierto; lo que no se puede es llegar
    al 30/90 desde un formulario que reparte igual.

L6. Hallazgo de T5, 2026-11-07. El arranque de `app.py` hacía
    `with abrir_conexion() as _c:`, y `with` sobre una `sqlite3.Connection` sólo
    hace commit: **no cierra**. El proceso se quedaba con un descriptor abierto
    sobre la base toda su vida, y en Windows eso impide borrar el archivo. Se
    cambió a `conexion()`, que sí cierra. Lo encontró el worker porque el test no
    podía limpiar su base temporal.

L14. T7 cerrado y **feature completa**, 2026-11-07. Diez tareas, 399 tests, árbol
    limpio. Se pagó la deuda de L8: `total_por_categoria` sumaba divisas y se
    sustituyó por `gasto_por_categoria`, una entrada por moneda y categoría; el
    nombre viejo desapareció porque no tenía más consumidores.

L15. Bug encontrado en T7, 2026-11-07. `finance_presupuesto` tiene
    `UNIQUE (categoria_id, periodo)` y el borrado es suave, así que un presupuesto
    quitado **seguía ocupando la clave**: quitar uno por error dejaba esa
    categoría sin poder tener presupuesto nunca más, y el fallo aparecería meses
    después sin relación aparente con la causa. `crear_presupuesto` ahora revive
    la fila borrada (`importe`, `moneda`, `deleted_at=NULL`, `rev+1`). Lección:
    **borrado suave + UNIQUE es una trampa**; toda tabla con las dos cosas
    necesita una función que reviva, o el borrado es irreversible de hecho.

L16. Verificación de cierre, 2026-11-07. `python -m pytest -q` → 399 passed.
    Comprobado a mano además de por tests: revivir un presupuesto borrado reusa la
    fila con el límite nuevo; `/debe Abraham 7,5 Tabanco` responde «apuntado:
    Abraham te debe 7,50 € — Tabanco» y no duplica con el mismo `update_id`.
    `gentle_review assess` sobre el último commit: riesgo medio, `reviewDue:
    false` por `under_budget`, así que no corresponde revisión nativa y la
    verificación propia es la que corre.

L12. T8 cerrado, 2026-11-07. Verificado a mano además de por tests: `/debe
    Abraham 7,5 Tabanco` → «apuntado: Abraham te debe 7,50 € — Tabanco»; el mismo
    `update_id` dos veces → «ya estaba apuntado»; `total_por_cobrar` devuelve
    `{'EUR': 1500}` y `deudores` agrupa `('Abraham', 1500, 2)`. El worker hizo
    además la comprobación diferencial de `/gasto` contra el commit base, porque
    tocaba el despacho compartido: idéntico salvo `/debe` pasando de captura a
    finance, que es el cambio buscado.

L13. Límites conocidos de T8, 2026-11-07. `/debe` toma la persona como una sola
    palabra, así que «Juan Pérez» no se admite todavía. El bot apunta siempre en
    EUR y no pide divisa, igual que el formulario web. `deudores()` devuelve una
    entrada por persona **y moneda**, en vez de una sola cifra por persona: sumar
    euros y dólares daría un número que no es dinero de ninguna de las dos.

L11. Cambio de requisito, pedido del usuario verbatim: «Antes de eso el ejemplo
    es que yo meteré que i.e Abraham me debe 7,5 concepto: Tabanco, y eso es lo
    que debe de registrarse sabes y tambien la opcion de quitarlo y darlo por
    saldado». Se le explicó que el modelo de gasto compartido no es eso (un
    préstamo no tiene reparto) y eligió la opción «Tabla `finance_deuda` propia,
    web y bot». Se añaden S12-S14 y la tarea T8, que va antes de T7.

L9. Decisión de arquitectura para T6, 2026-11-07. El bot es de Captura y
    `/gasto` escribe en Finance, así que había que elegir por dónde cruzar sin
    violar ADR 003. La costura es `scripts/t1_telegram.py`: es un **punto de
    composición**, no un módulo, y ya importa `modules.capture.module.Captura`
    directamente. Finance expone el handler en `commands()` bajo `"gasto"`, así
    que el cableado pasa por el contrato `Modulo` y ningún módulo conoce al otro.
    `_destino_de` es una función pura que decide el despacho, y es lo que se
    prueba sin red.

L10. Consecuencia de privacidad de T6, 2026-11-07. Registrar gastos por Telegram
    significa que **los importes viajan a los servidores de Telegram**. La
    auditoría §8 lo autoriza expresamente y limita la respuesta a confirmaciones
    mínimas, pero conviene tenerlo escrito: la clasificación `private` de Finance
    vale para los proveedores de IA, no para el transporte del bot. Si algún día
    molesta, la salida es la que la propia auditoría nombra: Finance se queda en
    la web y el bot sólo manda avisos.

L8. Cierre de los huecos de L7, 2026-11-07. Alta de categorías desde la página
    (formulario + `POST /api/finance/categorias`, y el desplegable de movimientos
    lleno desde `categorias(conn)`) y `total_mes` agrupado por moneda, que ahora
    devuelve `dict[moneda -> {ingresos, gastos, neto}]`. Motivo del cambio de
    contrato: sumar 100 EUR con 100 USD no da dinero de ninguna de las dos, y este
    módulo no convierte porque las tasas viven en Markets y ADR 003 prohíbe el
    import cruzado. `total_por_categoria` tiene el mismo defecto y queda como deuda
    declarada: la página no lo usa, así que hoy no miente.

L7. Deuda declarada, 2026-11-07. La página no permite crear categorías, así que
    el desplegable de categoría sólo ofrece «Sin categoría» hasta que exista ese
    alta. Y el resumen del mes muestra siempre EUR porque `total_mes` agrega todas
    las cuentas sin devolver moneda: con cuentas en otra divisa el símbolo sería
    incorrecto. Ninguna de las dos es un fallo de la página; son huecos del
    servicio que conviene cerrar antes de usar el módulo a diario.

L4. Corrección, 2026-11-07. La especificación de T4 que dio el padre tenía la
    **dirección de las liquidaciones al revés**: restaba al que paga y sumaba al
    que cobra, lo que duplica la deuda en vez de cancelarla (en el caso de 120 €,
    Luis pagaba sus 90 € y pasaba de deber 90 a deber 180). El worker lo
    implementó tal cual y lo reportó en vez de corregirlo por su cuenta, que es
    lo correcto. Arreglado: `de_id` suma y `a_id` resta, y se añadió el test que
    liquida la deuda exacta y exige los dos saldos en cero. Lección: una regla de
    dinero se especifica con el caso final resuelto, no con la operación; «resta
    al que paga» se lee bien y está mal.

L3. Decisión del usuario, 2026-11-07. La invariante del reparto se hace cumplir
    con **triggers y estado `borrador`/`cerrado`**, no con validación en el
    servicio. Motivo: S6 y S10 piden que la invariante viva en la base. Un
    `CHECK` de SQLite no sirve (`subqueries prohibited in CHECK constraints`,
    comprobado contra SQLite real), así que se traduce a seis triggers: tres
    congelan los repartos de un gasto cerrado, uno exige la suma al cerrar, uno
    impide cambiar el importe de un cerrado y uno impide borrarlo. Reabrir sí se
    permite: es el camino de corrección y deja rastro en `rev`.

L2. Decisión de arquitectura, 2026-11-07. La auditoría pide enteros en unidades
    menores para Finance; `modules/markets` usa `Decimal` con `ROUND_HALF_EVEN`,
    heredado de `gestor-inversion-v2`. ADR 003 prohíbe imports cruzados, así que
    Finance no puede reutilizar las reglas de Markets. Resolución: `core/money.py`
    implementa el modelo entero que manda la auditoría, y Markets se queda como
    está por ahora. Motivo para no migrar Markets: tiene 32 posiciones reales y
    28 tests en verde, y el cambio no lo pidió nadie. Queda como deuda declarada:
    dos representaciones de dinero conviven hasta que se decida migrar Markets.
