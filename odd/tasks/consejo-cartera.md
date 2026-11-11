# Consejo por posición sobre la cartera real

Estado: abierto. Cierra cuando las 32 posiciones reales salgan con su veredicto y su motivo, y el informe diga en voz alta qué no pudo analizar.

Hoy el módulo `trading` analiza **un** ticker y el consejo es un texto. Esto es otro producto: una recomendación accionable por posición, sobre la cartera entera, en lotes.

## Specs

**S1 — Lo que se pide.** «ahora lo que quiero es que me analice mis posiciones y me aconsejes sobre ellas directamente, por ejemplo que me aparezca "vender NVDA, comprar Apple, mantener Palantir" en base a lo que la gente diga» (dicho al cerrar la sesión del 8/11, repetido el 9/11 a las 00:49).

**S2 — Qué posiciones entran.** «Las acciones y los fondos que se pueda, Ya que por ejemplo los CP 500 Es muy susceptible a cambio y noticias Masivas Sobre cosas gordas entonces pues bueno no sé si eso lo puede analizar .»

**S3 — De quién es el consejo.** «En base a lo que el agente diga queria decir*, aun asi si me gustaria que se me dijese la sesion de redes y eso, no descartarlo»

**S4 — Coste.** «Agrupamos sino en lotes de varias acciones, que es una opcion que no has dicho»

**S5 — La escala.** «De acuerdo a que salga la cartera.»

**S6 — Fondos e índices.** «Los dos, con lectura técnica» — «Fondos e índices reciben tendencia de su propia serie y un veredicto marcado como técnico, sin fundamentales.»

## Tasks

- **T1 · S6 · inline · `88631d6` — HECHA.** Serie del NAV de fondos. `actualizar_fondos` escribe el NAV en `markets_precio_historial` con la fecha que publica quefondos, no sólo en `markets_precio`. Investigar si quefondos publica la serie histórica para sembrarla (un sondeo encontró jqplot cargado y ningún endpoint en una pasada). Sin serie, el veredicto de un fondo dice «serie insuficiente» y no inventa.
- **T2 · S2, S6 · inline · commit —** Clasificación por posición: `accion`, `indice`, `fondo`, `sin_serie`. Función pura, una prueba por clase y una por posición declarada (robo-advisor, efectivo, gestionado).
- **T3 · S2, S6 · inline · commit —** Evidencia por clase: fundamentales sólo para acciones, noticias para acciones e índices, sentimiento sólo para acciones, técnicos para las tres con serie. Un fondo no pide SEC ni StockTwits.
- **T4 · S4 · inline · commit —** Debate por lotes: N instrumentos en una llamada, un veredicto por ticker, cada instrumento en su bloque rotulado. El camino de un solo instrumento queda intacto (los 984 tests actuales pasan sin tocarse).
- **T5 · S3, S4 · inline · commit —** Auditoría por instrumento: las cifras y las citas de cada veredicto se contrastan contra **sus** informes, no contra el lote entero. Es lo que impide que un lote cruce números de un ticker con el veredicto de otro.
- **T6 · S1, S5 · inline · commit —** Consejo por posición y resumen de cartera: acción (comprar / mantener / vender), motivo, clase de evidencia, y arriba concentración, moneda y lo que los lotes dijeron en conjunto. El escalado a Mistral sigue registrado en `router_tool_call_log`.
- **T7 · S1 · inline · commit —** Persistencia de los veredictos por posición, para que la pantalla los muestre sin volver a correr el análisis.
- **T8 · S1, S3 · inline · commit —** Pantalla: cada posición con su veredicto y su insignia de clase, y la sección de redes visible aunque diga «sin datos, y este es el motivo».
- **T9 · S1 · inline · commit —** Corrida real sobre las 32 posiciones: llamadas, tokens, y el informe honesto de qué no pudo decir cada clase.

## Log

**L1 — el pedido original, verbatim.** «ahora lo que quiero es que me analice mis posiciones y me aconsejes sobre ellas directamente, por ejemplo que me aparezca "vender NVDA, comprar Apple, mantener Palantir" en base a lo que la gente diga». Repetido el 2026-11-09 00:49 como «Ok Vale muchas gracias pero ahora ya lo que quiero es que me analice mi posiciones Y me aconsejas sobre ella directamente por lo que por ejemplo me aparezca envidia vender Apple comprar palantir y man…» (el registro de ese prompt quedó truncado).

**L2 — las cuatro respuestas, verbatim.** «Volvi, respondiendo a tus 4 puntos  1. Las acciones y los fondos que se pueda, Ya que por ejemplo los CP 500 Es muy susceptible a cambio y noticias Masivas Sobre cosas gordas entonces pues bueno no sé si eso lo puede analizar . 2. En base a lo que el agente diga queria decir*, aun asi si me gustaria que se me dijese la sesion de redes y eso, no descartarlo. 3 Agrupamos sino en lotes de varias acciones, que es una opcion que no has dicho 4. De acuerdo a que salga la cartera.»

**L3 — la decisión de S6.** Elegido «Los dos, con lectura técnica»: fondos e índices reciben tendencia de su propia serie y un veredicto marcado como técnico, sin fundamentales.

**L4 — evidencia: los fondos no tienen serie hoy.** `modules/markets/module.py:244` guarda el NAV con `service.guardar_precio(conn, isin, nav.valor, "EUR")`, que escribe `markets_precio` (precio actual) y no `markets_precio_historial`. El histórico sólo lo escribía `guardar_cierres` (`modules/markets/service.py:583`) desde los cierres de Yahoo. Consecuencia: la lectura técnica de un fondo arranca vacía y se llena día a día, salvo que quefondos publique la serie.

**L5 — evidencia: el coste del lote.** La corrida real de NVDA gastó 8 llamadas al modelo. Las auditorías de cifras y citas son Python puro (`verificacion.py:603`, `citas.py:309`): no cuestan llamadas. El modelo entra en el debate, cuatro roles por llamada, y en el consejo. Lotes de 4 instrumentos bajan 17 instrumentos de ~136 llamadas a ~21.

**L6 — evidencia: quefondos no publica la serie en la ficha.** Sondeado `.../ficha/index.html?isin=IE00BYX5MX67` (44 KB): carga jqplot para dibujar la evolución, pero no hay endpoint JSON, ni array de datos inline, ni `$.get`/`$.ajax` en la página; `infofiucaract-lib.js` (7 KB) no nombra ninguna URL de datos. Conclusión: la serie de un fondo **se construye desde hoy**, un cierre por día, y hasta que haya ventana suficiente el veredicto dice «serie insuficiente». No se sembró ni se inventó nada.

**L7 — frontera del slice.** La rama `feat/consejo-cartera` sale de `main` en `c93b773`, que ya trae 21 commits locales sin subir de las sesiones anteriores (F5, F6, portada). El contador de slice mide contra `origin/main` y los cuenta todos: no son de esta feature. El slice de esta feature empieza en `88631d6`.
