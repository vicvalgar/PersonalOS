# TradingAgents aislado (F5)

Un informe de mercado generado con LLM, sobre datos **públicos**, con el coste medido y a la
vista. El alcance aprobado está en `docs/propuestas/F5-trading-agents.md`; esto es su ejecución.

Estado: **abierto — integración en VictorIA**. La puerta corrió dos veces (L5, L6) y después se
probó TradingAgents de verdad (L7). Se integra **el análisis**, no el framework. Ver L8.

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

**L5** (usuario, literal): «Me gustaría probar F5 por favor con un LLM». Se reabre con una
segunda corrida de la puerta.

**El diagnóstico de L4 estaba incompleto, y la culpa fue mía.** Dije «el gate falla» y lo
atribuí al modelo. Revisando las dos invenciones, las dos son huecos del prompt:

1. **La identidad de la empresa.** El prompt llevaba el ticker y nada más. Un ticker es un
   identificador opaco: el modelo lo rellenó con la empresa equivocada. **Yahoo ya devuelve el
   nombre** en `meta.longName` —verificado: ASPI → «ASP Isotopes Inc.», AAPL → «Apple Inc.»,
   CVX → «Chevron Corporation»—, así que la identidad estaba a un campo de distancia y no se le
   pasó.
2. **La serie del tipo de cambio.** El prompt llevaba **un** tipo del BCE y el modelo afirmó que
   «no muestra variaciones en el período». El BCE publica 90 días de historia
   (`eurofxref-hist-90d.xml`): verificado, 65 días, EUR/USD de 1,1555 a 1,1165, **−3,38 %**. La
   afirmación no era sólo indemostrable: era falsa por 3,38 puntos.

   *(Corrección: en la primera versión de esta línea escribí «+3,49 %». Es el recíproco —la
   apreciación del dólar—, no la variación del par. Lo detectó el worker de T1b. El error era
   mío y queda anotado, no borrado.)*

O sea que la primera corrida no midió «¿sirve un LLM para esto?». Midió «¿qué hace un LLM cuando
le faltan datos?», y la respuesta es la correcta y esperable: los inventa.

**T1b** rearma la puerta con los datos completos —nombre y mercado por ticker desde Yahoo, serie
del BCE con su variación— y una línea en el prompt que prohíbe rellenar huecos. El veredicto se
decide con la misma vara: **si vuelve a inventar con los datos completos, entonces sí es el
modelo y F5 se cierra de verdad**; si el informe aporta algo que la pantalla de precios no
muestra, F5 sigue.

La lección de método queda escrita: **un gate que falla hay que diagnosticarlo antes de
declararlo muerto.** «El modelo inventó» y «el prompt no le dio el dato» se ven igual en la
salida y son problemas distintos, con soluciones distintas.

**L6** (T1b ejecutada): la segunda corrida de la puerta, con los datos completos. **El
diagnóstico de L5 era correcto: era el prompt.** Y aun así el gate vuelve a fallar, por otra
razón.

**Lo que se arregló, y es cualitativo.** Con el nombre de la empresa y la serie del BCE en el
prompt, más una regla que prohíbe rellenar huecos:

- Escribió «**ASP Isotopes Inc.** (NasdaqCM)» donde la corrida anterior escribió «Aspira Women's
  Health». Cero identidades inventadas.
- Habló del euro con los dos extremos y el signo correctos, donde antes afirmó que «no muestra
  variaciones». Cero series inventadas.
- De 21 afirmaciones verificadas una por una: 12 sostenidas literalmente, **6 huecos declarados
  honestamente** («los datos no detallan», «no se dispone de información»), 1 explicación causal
  no sostenida, 1 horizonte temporal impreciso y 2 etiquetas imprecisas. **Cero cifras
  inventadas.**

**Lo que no se arregló.** El informe son 276 palabras que contienen las mismas cuatro cifras de
la cabecera, más una lista de lo que el módulo no tiene: volatilidad intradiaria, volúmenes,
catalizadores, índices sectoriales. La única frase que intenta ir más allá de la tabla es la que
vincula el movimiento del euro con la cartera, y el propio modelo se desdice en la misma frase:
«los datos no permiten vincularlo directamente con los instrumentos mencionados». Honesto, y a la
vez la confesión de que no hay análisis.

Queda **una** invención: «presión vendedora sostenida» en ASPI. No hay volumen ni intradía en el
contexto. La regla 6 reduce la invención, no la elimina: el modelo sigue rellenando **el porqué**
cuando no tiene **el cuánto**.

**Contra S6, el criterio no se cumple.** El informe no es mejor que leer el precio y el
histórico. El coste sí es trivial (0,0012 EUR en el modelo con precio verificado), así que lo que
decide no es el dinero: es que 276 palabras honestas siguen siendo relleno.

**Se cierra F5 — pero cerrando por «no aporta», no por «miente».** La diferencia importa: la
primera vez cerré por el motivo equivocado y el diagnóstico estaba mal.

**Y el hallazgo que sobrevive al cierre, que es el que vale:** con **precio e histórico** un LLM no
tiene nada que añadir, por bien que se le hable. Para que un informe aporte hace falta darle lo
que el propio modelo pidió: noticias, fundamentales, volúmenes, índices sectoriales. Eso es
**traer datos nuevos**, no escribir un prompt mejor. Si algún día se quiere un módulo así, el
trabajo empieza por las fuentes, no por el agente.

`scripts/puerta_trading.py` se conserva: es la medición, y ahora también la prueba de que el
arreglo del prompt funcionó.

**L7** (TradingAgents probado de verdad): el usuario preguntó, con razón, si TradingAgents no era
un repo ya funcionando. **Lo era, y mi gate no lo había probado.** Instalado aparte, con Mistral,
cuatro corridas sobre NVDA al 2026-11-06.

Lo que sí da, verificado contra los datos crudos: técnicos **exactos** (cierre $186,64; mínimo
$181,46 y volumen 306.127.800; máximo $243,37 — todos coinciden con el log), fundamentales **de
SEC EDGAR con fecha** (activos $206.803M → $320.272M, +55 % en seis meses), y un debate real.

Lo que falla, medido: las cifras de memoria aparecen **0 veces** en los cuatro analistas y **5, 3
y 1 veces** en el debate. El rating sale del debate. **Los analistas están anclados; el debate
inventa.** La razón es estructural: los analistas tienen herramientas, los investigadores no.

Y una regla de prompt que prohibía citar cuota de mercado, múltiplos, productos, clientes, tasas
y fechas **empeoró las cosas**: `Blackwell` pasó de 3 a 15 menciones y aparecieron cifras nuevas
(«P/E ~100x», «PEG 1.1», «$50B+ anuales», «95 % del mercado»). **Nombrar las categorías prohibidas
las primó.** Se revirtió.

**L8** (decisión de integración): se integra **el análisis, no el framework**.

- **No** se agrega TradingAgents ni LangGraph como dependencia. VictorIA tiene cinco dependencias y
  una regla escrita de «sin framework»; meter esa pila contradice el proyecto entero.
- Se implementan **con código propio** los análisis que aportan: **técnico** (sobre los cierres que
  ya guardamos) y **fundamentales** (SEC EDGAR, API pública sin clave).
- **Fuera el sentimiento** (Reddit/StockTwits): frágil, y su valor no está demostrado.
- **Fuera el debate y el rating.** El debate es donde se inventa, y el roadmap pedía «un informe
  generado», no una recomendación de compra.

Specs revisadas: **S1** sigue igual (sólo datos públicos). **S2** cambia: sin framework, código
propio. **S3** el coste medido pasa a ser de la corrida del informe. **S4** sigue igual: no ejecuta
nada. **S5** el módulo es removible. **S6** el criterio de abandono: si el informe no dice nada que
el precio no diga, se borra.

Tareas: **T1** indicadores técnicos desde el histórico · **T2** fundamentales de SEC EDGAR ·
**T3** el módulo y su registro · **T4** la pantalla del informe · **T5** verificación y cierre.

**L9** (usuario, literal): «No dejes nada fuera. por favor, quiero integrarlo integramente». Se
integra **todo**: los cuatro analistas, el debate, el riesgo y el gestor.

**El problema que esto trae, y cómo se resuelve.** El debate inventa cifras —medido en L7: `P/E`,
`Blackwell` y `90 %` aparecen 0 veces en los analistas y varias en el debate, y la regla de prompt
lo empeoró—. Integrarlo tal cual sería integrar la invención.

La solución es una capa que TradingAgents **no tiene**: **verificación de cifras**. Cada número que
aparece en el debate se contrasta contra los informes de los analistas. Si está, se muestra normal;
si no está, se marca como no respaldado. El argumento queda completo y el lector ve qué tiene
respaldo y qué no.

Eso convierte la invención de oculta en visible. No la elimina —el modelo sigue rellenando el
porqué— pero deja de mentir por omisión.

**Alcance ampliado**: ATR necesita OHLC y hoy sólo guardamos cierres, así que hay que guardar
máximo y mínimo (T1b). El sentimiento (Reddit, StockTwits) es frágil y puede no responder: el
informe dirá «sin datos» en vez de inventarlo. El coste se mide y se muestra, porque nuestro módulo
sí registra tokens aunque TradingAgents no lo haga.

**L10** (T6 y T6b entregados): la auditoría de cifras y la de citas.

La de cifras (`verificacion.py`) resuelve la notación española —`320,272 millones` son
320.272.000.000, `30,52` son treinta coma cinco dos— y dice `sin_respaldo`, nunca `falsa`: no
puede saber si un número es verdad, sólo si está respaldado. En la corrida real marcó cuatro
figuras y **las cuatro eran falsas alarmas**: `200` es el nombre de una ventana en «falta de datos
sobre la SMA 200».

La de citas (`citas.py`) nació de un hueco que se midió: el oso escribió que el sentimiento incluía
«un mensaje bajista explícito (**«let the flush begin»**)» mientras el informe tenía **cero
mensajes y un 403**. Sin un dígito en la frase, la auditoría de cifras la dejaba pasar. La de citas
la marca: `sin_respaldo: 1`.

**La lección, que es la de todo el módulo**: una auditoría de dígitos ve **el cuánto**; el modelo
inventa **el porqué**. Hicieron falta dos capas, y la segunda no estaba en el plan hasta que la
primera corrida real la pidió.

**Un error mío, corregido**: la exclusión de nombres de ventana se llevaba por delante `RSI 30,52`,
que es el **valor** del RSI, no la ventana. Las ventanas son enteras (14, 20, 50, 200); un número
con parte decimal es un valor. Ahora `RSI 30,52` se audita y `RSI 14` no.

**L11** (T7 a T8 entregados): el módulo, las auditorías y la pantalla.

- **T7** (`64b0e79`): `service.analizar()` orquesta los cuatro analistas, el debate y las dos
  auditorías; guarda el informe y sus diez secciones en `trading_informe` / `trading_seccion`.
  **Una etapa que falla es un dato**: en la corrida real StockTwits devolvió 403 y el informe
  siguió con las otras tres, que es el camino de fallo funcionando en producción y no en un fake.
  `debate()` gana `proveedor` y `modelo`, aditivo, para que la pantalla pueda decir quién lo
  generó.
- **T7b** (`fbda665`): la auditoría de citas marcaba como «sin respaldo» frases que eran el debate
  citándose a sí mismo. **Mi primer arreglo la volvió ciega**: incluir el debate en el contraste
  hacía que la cita inventada quedara «respaldada por el texto que la inventó», y lo cazó un test
  existente. La regla correcta: el contexto son **las otras** secciones, nunca la propia.
- **T8** (`7994266`): la pantalla, sin JavaScript. El aviso de coste va **antes** del botón. Las
  auditorías van **inmediatamente después del debate**, no en una nota al pie: son la razón de
  existir del módulo. Una etapa que falló se marca «falló» en su tarjeta, para que un 403 no se
  lea como «hoy no hay noticias».

**Dos acoplamientos declarados**: `historial_precios` se **replica** en el servicio en vez de
importarse, porque el ADR 003 prohíbe imports cruzados; acopla al esquema de otro módulo en vez de
a su código, que es el menor de dos acoplamientos pero sigue siendo acoplamiento. Y `citas.py`
compara sólo contra los informes de los analistas: la resolución de las citas internas vive en el
servicio, no en la librería.

**Lección de método, la cuarta de la sesión**: el worker de T8 **se colgó al final pero había
terminado el trabajo**. Un worker colgado no es un worker que no hizo nada; hay que mirar el árbol
antes de rehacerlo.

**L12** (T9 cerrada — verificación de punta a punta en la app): mapear NVDA, bajar precios de
Yahoo y analizar. **Funcionó**, y con dos hallazgos.

- **El OHLC está**: 65 filas, **65 con máximo y 65 con mínimo**. La migración aditiva de T1b
  corrió sobre una base nueva y el ATR ya tiene de qué calcularse.
- **El informe**: `ok`, rating **Mantener**, `mistral/mistral-large-latest`, **7.959 + 1.169
  tokens**, **8 llamadas**. Las diez secciones guardadas.
- **El 403 de StockTwits volvió**, y el informe lo dice con el motivo completo en vez de fingir
  que no hay noticias. Es el camino de etapa fallida funcionando en producción.
- **Auditoría de cifras**: 31 cifras, 1 sin respaldo — y **era un falso positivo mío**. El toro
  escribe «SMA **de** 50», que se audita porque la «de» rompe la adyacencia; el informe escribe
  «SMA 50», que la exclusión de nombres de ventana descartaba. Aplicada a los dos lados, el 50
  del toro se quedaba sin contra qué contrastar.
- **Arreglado**: la exclusión es una regla de lectura del **texto auditado**, no de la fuente. La
  referencia conserva todos sus números. Verificado que no ablanda la auditoría: `9999999` sigue
  sin respaldo.
- **Auditoría de citas**: 0 citas en los cuatro textos. Esta corrida no citó nada, así que no
  había nada que auditar — y el informe lo dice en vez de dar un 0 que parezca un aprobado.

**L13** (usuario, literal): «No pero es que yo quiero usar Mistral precisamente para esto. En todo caso
después haré una prueba con el modelo local.»

**Decisión: el consejo sobre la cartera sale a Mistral, por escalado explícito.** Esto **relaja la
regla dura 1** para este módulo, y queda escrito aquí porque una relajación que no se documenta es
una fuga silenciosa.

Lo que significa, sin adornos: **las cantidades, el coste y el peso de las posiciones salen del
equipo hacia los servidores de Mistral.** No el ticker: la posición.

**Cómo se hace, y cómo NO se hace:**

- **Sí**: `Escalado(modo="payload_completo", confirmar=True)` en la petición concreta. Es el
  mecanismo del ADR 006 §1: por pedido, no persistente, con el payload visible y contado. El
  router ya lo tiene habilitado (`escalado_habilitado: True`).
- **No**: tocar `providers.yaml` para que Mistral acepte `private`. El ADR 006 §1 lo descartó con
  estas palabras: *«convierte el guard del ADR 002 en decoración»*.
- **No**: declarar la petición como `internal` o `public` para que pase. Eso es mentirle al guard.

**El camino preferido sigue siendo el local.** Si `local-pc` o `local-laptop` están levantados, la
petición `private` va ahí y **no se escala nada**. El escalado es el plan B, y es un acto explícito
del usuario, no un fallback automático.

**Reversible**: el interruptor es por corrida (`incluir_cartera`), no global. Apagarlo devuelve el
módulo a sólo datos públicos sin cambiar una línea.

**Q11 sigue abierta**: el modelo local nunca se eligió («un denso ≤ 8B que quepa entero en VRAM»).
Importa para comparar: un 8B aconsejando sobre la cartera será peor que Mistral-large, y eso no es
un defecto del local, es la diferencia de tamaño.

**L14** (relajación del ADR 003, decidida al implementar T10): `modules/trading` **importa
`modules.markets.service`** en un solo lugar —el ayudante que lee la posición— para reutilizar
`cartera()`, `precios()` y `composicion()`.

**Por qué se relaja.** El ADR 003 regla 2 prohíbe los imports cruzados y dice que, si dos módulos
necesitan hablarse, *«lo que falta es un servicio en `core/`»*. Las tres salidas eran:

- **1A (elegida)**: un import perezoso, en una sola función, documentado. Rompe la letra del ADR,
  no su espíritu: una dirección, sin ciclo, y **cero duplicación**.
- **1B (descartada)**: replicar la lectura y la derivación. Habría creado una **segunda**
  implementación del coste medio ponderado, la conversión a euros y el reparto por mayor resto.
  Dos implementaciones de las reglas del dinero se separan con el tiempo, y el peso podría diferir
  en una décima del que muestra la pantalla de Cartera. Es exactamente el bug silencioso que este
  proyecto evita.
- **1C (la correcta, diferida)**: crear `core/cartera.py` como servicio compartido, como el ADR
  prescribe, y que `markets` y `trading` lo usen. **Es un refactor del núcleo monetario** y no debe
  ser el efecto secundario de agregar una función: merece su propia tarea, sus tests y su
  revisión.

**Deuda declarada, no escondida**: 1C queda pendiente. Mientras tanto hay un import cruzado, uno,
en una función, y está escrito acá.

**Y una corrección de test**: `tests/test_trading_modulo.py` fijaba `len(guardadas) == 10`. Al
agregar la sección `consejo` pasan a ser 11. En vez de cambiar el número por 11 —que volvería a
quedar obsoleto— el test pasa a comprobar contra `len(service.SECCIONES)`: que se guarden **todas
las secciones que el módulo declara**, no las que alguien contó una vez.
