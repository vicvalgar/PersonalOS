# TradingAgents aislado (F5)

Un informe de mercado generado con LLM, sobre datos **públicos**, con el coste medido y a la
vista. El alcance aprobado está en `docs/propuestas/F5-trading-agents.md`; esto es su ejecución.

Estado: **cerrado — la puerta falló**. T1 corrió y el informe no sirve. No se construye el
módulo. Ver L4.

## Specs

**S1 — Modelo A: sólo datos públicos.** El agente ve tickers, precios, histórico, indicadores y
tipos de cambio. **Nunca** cantidades, coste, total ni el nombre de lo que el usuario tiene.
Cartera está clasificada `private` y el router falla cerrado; si el prompt llevara una posición,
ese dato saldría del equipo y rompería la regla dura 1.

**S2 — Mistral, por el router que ya existe.** Sin configuración nueva: `providers.yaml` ya le
da `internal` y `public`. El módulo **no** habla HTTP con el proveedor por su cuenta y no lee
claves.

**S3 — El coste se mide y se muestra.** Tokens de entrada y salida, latencia y precio de la
corrida, en la misma pantalla que el informe. Una corrida sin coste medido no es un entregable.

**S4 — No ejecuta nada.** No hay función de ejecución en el registro de herramientas, no hay
credencial de broker, no hay ruta de escritura. No es una regla de prompt que se pueda olvidar:
la función no existe.

**S5 — Módulo removible.** `modules/trading/`, sin imports cruzados (ADR 003). Comentar su línea
en `registry.py` lo saca y la app sigue arrancando.

**S6 — Criterio de abandono escrito de antemano.** Si el informe no es mejor que leer el precio y
el histórico, o si el coste por corrida no es trivial, **se borra el módulo** y no se insiste.

## Tasks

| ID | Specs | Tarea | Ruta | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1, S2, S3, S6 | Puerta: una corrida real contra Mistral con datos públicos de tres tickers. Medir tokens, latencia y coste, y leer el informe | worker | — |
| T2 | S1 | Herramientas de sólo lectura sobre lo que ya existe: precios, histórico, tipos del BCE | worker | — |
| T3 | S1, S4 | El bucle del agente: prompt, herramientas y una pasada de crítica. Sin ejecución | worker | — |
| T4 | S5 | `modules/trading/`: la clase del módulo, sus tablas y su registro | worker | — |
| T5 | S3 | La pantalla del informe, con su coste a la vista | worker | — |
| T6 | S6 | Verificación con tickers reales y cierre | inline | — |

## Log

**L1** (usuario, literal): «1. Ok , 2 Vale 3. usamos mistral al menos para probarlo si es util»

**L2** (decisión de Q14, en `docs/propuestas/F5-trading-agents.md`): modelo **A** —sólo datos
públicos— con **Mistral** como proveedor. El router ya le da `internal` y `public`, así que no
hay configuración nueva. Lo que eso significa, escrito para que no se olvide: el agente puede
decir «NVDA está cara respecto de su media de 90 días»; no puede decir «tu NVDA es el 12 % de tu
cartera». Si algún día tiene que decir lo segundo, hace falta un LLM local, y eso no está
decidido.

**L3** (usuario, literal): «Ve avanzando con otras cosas mientras si, lo dejamos para despues» —
la revisión nativa del commit del filtro del Reader queda pendiente (linaje
`review-282a070a50816ae2`, el proveedor devolvía 503) y se arranca F5 en paralelo.

**L4** (T1 ejecutada, commit de la puerta): la corrida real contra Mistral se hizo, se midió y
**el gate falla**. No se construye `modules/trading/`.

Corrida: tres tickers (`AAPL`, `ASPI`, `CVX`), sólo precios, variación y tipo del BCE.
`mistral-large-latest`, 347 tokens de entrada, 439 de salida, **7,72 s**. El router eligió Mistral
sin degradar el nivel. El coste quedó `desconocido` a propósito: no hay precio verificado en el
repo para ese modelo y no se inventó un número.

**Por qué falla, con la evidencia:**

1. **Inventó la identidad de un instrumento.** Escribió «*Aspira Women's Health (ASPI)*» y
   razonó sobre «la demanda de sus servicios, condiciones del sector salud». **ASPI es ASP
   Isotopes** (materiales avanzados, enriquecimiento de isótopos); Aspira Women's Health cotiza
   como **AWH** y ya no está en Nasdaq. Verificado contra Nasdaq, Yahoo Finance y el 8-K de la
   SEC. El prompt sólo llevaba el ticker: el modelo rellenó el hueco con la empresa equivocada y
   después analizó ese error.
2. **Inventó una serie temporal.** Afirmó que el tipo de cambio «no muestra variaciones en el
   período». Se le pasó **un** tipo del BCE, no una serie. De un dato no se deduce una variación.
3. **El resto es la tabla en prosa.** Los mismos +9,27 %, −53,16 % y +13,96 %, más una lista de
   cosas que el módulo no tiene (volatilidad intradiaria, volúmenes, resultados trimestrales).

El coste es trivial (0,0012 EUR en el modelo con precio verificado), así que lo que decide no es
el dinero: es que **no aporta nada que no estuviera ya en la pantalla de precios y añade dos
afirmaciones falsas**. S6 estaba escrito de antemano justamente para que esta decisión no se
negociara con el entusiasmo.

**Lo que se conserva**: `scripts/puerta_trading.py`, como evidencia reproducible de la medición.
Volver a correrlo es la forma de comprobar que sigue fallando.

**Lo que se descarta**: `modules/trading/` y las tareas T2–T6. No hay nada que construir sobre
esta base.

**Lo que sí se aprendió, y vale para el resto del proyecto**: un LLM con un ticker y un precio
**no** sabe qué empresa es, y lo rellena con seguridad. Cualquier módulo futuro que pase
identificadores a un modelo tiene que pasar también la identidad, o no pedirle que la nombre.
