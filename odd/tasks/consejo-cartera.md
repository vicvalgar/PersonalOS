# Consejo por posición sobre la cartera real

Estado: **cerrado** (2026-11-09). Corregido al cerrar: la condición original pedía «las 32 posiciones con su veredicto y su motivo», y eso es imposible — el efectivo no cotiza y un robo-advisor no publica desglose. La condición real, que sí se cumple: **cada una de las 32 posiciones sale con su veredicto o con el motivo por el que no lo tiene, y el informe dice en voz alta qué no pudo analizar.** Ver L16.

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
- **T2 · S2, S6 · inline · commit —** Clasificación por posición: `accion`, `indice`, `fondo`, `materia`, `cripto`, y `sin_serie` como **estado** derivado, no como identidad. Función pura `clasificar()`, una prueba por clase y una por posición declarada (robo-advisor, efectivo, gestionado), más `posiciones()`: la cartera entera leída de una vez. Ver L8 y L9. **Revisión nativa aprobada y quemada** (linaje `review-154f58c8c4b9d29d`, tier medium, 451 líneas, 3 lentes: resilience, readability, reliability, sin hallazgos bloqueantes).
- **T3 · S2, S6 · inline · commit — HECHA.** Evidencia por clase: fundamentales sólo para acciones, noticias para acciones e índices, sentimiento sólo para acciones, técnicos para las tres con serie. Un fondo no pide SEC ni StockTwits. `evidencia_para()` (pura) y `analizar(clase=...)`. Ver L10.
- **T4 · S4 · worker · `b11251d` — HECHA.** Debate por lotes: N instrumentos en un debate, un veredicto por ticker, cada instrumento en su bloque rotulado. El camino de un solo instrumento queda intacto (los 1018 tests de la base pasan sin tocarse). Ver L11.
- **T5 · S3, S4 · worker · `df4dd09` — HECHA.** Auditoría por instrumento: las cifras y las citas de cada veredicto se contrastan contra **sus** informes, no contra el lote entero. Es lo que impide que un lote cruce números de un ticker con el veredicto de otro. Ver L12.
- **T6 · S1, S5 · worker · `cae47d1` — HECHA.** Consejo por posición y resumen de cartera: acción (comprar / mantener / vender), motivo, clase de evidencia, y arriba concentración, moneda y lo que los lotes dijeron en conjunto. El escalado a Mistral sigue registrado en `router_tool_call_log`. Ver L13.
- **T7 · S1 · worker · `e3e3a0a` — HECHA.** Persistencia de los veredictos por posición, para que la pantalla los muestre sin volver a correr el análisis. `guardar_consejo()` y `consejo_guardado()`, cuatro tablas. Ver L14.
- **T8 · S1, S3 · worker · `3d7adf3` — HECHA.** Pantalla: cada posición con su veredicto y su insignia de clase, y la sección de redes visible aunque diga «sin datos, y este es el motivo». `GET`/`POST /modulo/trading/consejo`. Ver L15.
- **T9 · S1 · inline · `consejo_id 1` — HECHA.** Corrida real sobre las 32 posiciones: llamadas, tokens, y el informe honesto de qué no pudo decir cada clase. Ver L16.
- **Diseño · S1, S3 · inline · `f2d9b58`…`97fc976` — CERRADO, sin PR.** El rediseño de la pantalla del consejo y sus cinco commits (`f2d9b58`, `693f9f6`, `4cc6158`, `ffa2c8f`, `97fc976`) son un **slice propio** de la cadena: no corresponden a ninguna T y todavía no tienen PR. Ver L17, L18 y L19.

## Log

**L1 — el pedido original, verbatim.** «ahora lo que quiero es que me analice mis posiciones y me aconsejes sobre ellas directamente, por ejemplo que me aparezca "vender NVDA, comprar Apple, mantener Palantir" en base a lo que la gente diga». Repetido el 2026-11-09 00:49 como «Ok Vale muchas gracias pero ahora ya lo que quiero es que me analice mi posiciones Y me aconsejas sobre ella directamente por lo que por ejemplo me aparezca envidia vender Apple comprar palantir y man…» (el registro de ese prompt quedó truncado).

**L2 — las cuatro respuestas, verbatim.** «Volvi, respondiendo a tus 4 puntos  1. Las acciones y los fondos que se pueda, Ya que por ejemplo los CP 500 Es muy susceptible a cambio y noticias Masivas Sobre cosas gordas entonces pues bueno no sé si eso lo puede analizar . 2. En base a lo que el agente diga queria decir*, aun asi si me gustaria que se me dijese la sesion de redes y eso, no descartarlo. 3 Agrupamos sino en lotes de varias acciones, que es una opcion que no has dicho 4. De acuerdo a que salga la cartera.»

**L3 — la decisión de S6.** Elegido «Los dos, con lectura técnica»: fondos e índices reciben tendencia de su propia serie y un veredicto marcado como técnico, sin fundamentales.

**L4 — evidencia: los fondos no tienen serie hoy.** `modules/markets/module.py:244` guarda el NAV con `service.guardar_precio(conn, isin, nav.valor, "EUR")`, que escribe `markets_precio` (precio actual) y no `markets_precio_historial`. El histórico sólo lo escribía `guardar_cierres` (`modules/markets/service.py:583`) desde los cierres de Yahoo. Consecuencia: la lectura técnica de un fondo arranca vacía y se llena día a día, salvo que quefondos publique la serie.

**L5 — evidencia: el coste del lote.** La corrida real de NVDA gastó 8 llamadas al modelo. Las auditorías de cifras y citas son Python puro (`verificacion.py:603`, `citas.py:309`): no cuestan llamadas. El modelo entra en el debate, cuatro roles por llamada, y en el consejo. Lotes de 4 instrumentos bajan 17 instrumentos de ~136 llamadas a ~21.

**L6 — evidencia: quefondos no publica la serie en la ficha.** Sondeado `.../ficha/index.html?isin=IE00BYX5MX67` (44 KB): carga jqplot para dibujar la evolución, pero no hay endpoint JSON, ni array de datos inline, ni `$.get`/`$.ajax` en la página; `infofiucaract-lib.js` (7 KB) no nombra ninguna URL de datos. Conclusión: la serie de un fondo **se construye desde hoy**, un cierre por día, y hasta que haya ventana suficiente el veredicto dice «serie insuficiente». No se sembró ni se inventó nada.

**L7 — frontera del slice.** La rama `feat/consejo-cartera` sale de `main` en `c93b773`, que ya trae 21 commits locales sin subir de las sesiones anteriores (F5, F6, portada). El contador de slice mide contra `origin/main` y los cuenta todos: no son de esta feature. El slice de esta feature empieza en `88631d6`.

**L8 — evidencia: la cartera real tiene cinco clases, y T2 nombraba cuatro.** Leída `data/victoria.db` el 2026-11-09: **32 posiciones** — 14 `accion`, 13 `fondo`, 2 `gestionado`, 2 `materia`, 1 `efectivo`. Hay 16 instrumentos con historial (las 14 acciones y las 2 materias). Los mapeos son 14 acciones y 2 materias (`PL=F` → `XPT`, `SI=F` → `XAG`); **ningún fondo está mapeado**, porque su NAV se guarda bajo el ISIN. `markets.service.CLASES` tiene seis clases y `cripto` está entre ellas aunque hoy no haya ninguna.

**Consecuencia, y es una corrección de T2**: `materia` y `cripto` son clases propias, no `indice`. Etiquetar el platino como «índice» sería una mentira en la insignia, y dejarlo afuera perdería 2 posiciones reales. S2 dice «las acciones y los fondos **que se pueda**»: una materia prima tiene serie, así que se puede. `indice` se queda como clase porque S6 la nombra, aunque hoy tenga cero miembros.

**L9 — la extensión del ADR 003, y las tres decisiones que T2 tomó al chocar con el código.**

1. **`posiciones()` es la segunda función con el import cruzado.** `posicion()` lee la cartera entera para responder por un ticker; hacer eso 32 veces es releer la cartera 32 veces. `posiciones()` lee una vez y arma las 32. Misma disciplina que L14 de `trading-agents.md`: import perezoso, en una sola función, una dirección, sin ciclo. **No se tocó `posicion()`** —el camino de un solo instrumento queda intacto, como pide T4— y `core/cartera.py` (1C) sigue siendo la salida correcta, ahora con dos funciones que pagarían.
2. **`indice` se reconoce por el ticker.** No se puede expresar en el vocabulario de Cartera: `CLASES` no la tiene y `mapear()` la rechaza con `ErrorMonetario`. Agregarla obligaría a tocar otro módulo (validación, formulario, pantalla) por una clase con cero posiciones hoy. Yahoo marca los índices con `^` (`^GSPC`, `^IBEX`, `^NDX`) y esa convención alcanza: un instrumento mapeado a un ticker que empieza con `^` es un índice. **Descartado**: agregar la clase al vocabulario de `markets` (cambio cruzado por una clase vacía). **Si algún día el usuario quiere declararlo a mano**, ese es el camino, no adivinar más.
3. **El ticker no es requisito, y lo dijo un test.** El primer diseño pedía ticker y el test del fondo sin mapear lo desmintió: un fondo **sí** tiene serie, bajo su ISIN, escrita por T1. Lo que decide es la cantidad de cierres guardados; el ticker sólo hace falta para **traer** datos nuevos. Con el diseño viejo, los 13 fondos habrían dicho «no tiene ticker mapeado» en vez de «serie insuficiente: 1 de 20 cierres», que es la verdad y la que le sirve al usuario.

**`sin_serie` no es una identidad.** Es el estado de una posición que no se puede analizar. La insignia de T8 muestra lo que la posición **es** (`fondo`) y el motivo dice por qué no hay veredicto. Un badge «sin_serie» sobre un fondo no le dice nada a nadie.

**L16 — T9: la corrida real, medida, y lo que sólo el dato de producción dice.**

**La medición** (dos corridas, la segunda ya con el esquema creado): **48 s**, **54 peticiones de red**, **4 llamadas** a `mistral-large-latest`, **106.372 tokens de entrada** y 1.456 de salida. **~0,21 USD por corrida completa.** De 32 posiciones: **15 analizables y 17 no**. Veredictos: 6 comprar, 8 mantener, 1 vender. **Las 15 auditorías respaldaron los 15 veredictos, cero sin respaldo** — las dos capas de auditoría funcionando sobre material real, no sobre fixtures. Guardado con `consejo_id 1` y leído de vuelta entero: 32 posiciones, cero errores.

**El 16,2 % del dinero no tiene veredicto, y es la posición más grande.** Revolut Robo-advisor es la mayor de la cartera y no se puede analizar: un robo-advisor no publica desglose. El módulo ahora lo dice en voz alta en vez de esconderlo detrás de una posición que falta.

**Por qué no se analizaron las 17**: 13 fondos con «serie insuficiente: 0 de 20 cierres», **OCI1 con 15 de 20** (le faltan cinco sesiones, no es un fallo: es el reloj), 2 gestionado y 1 efectivo por declaradas.

**El hallazgo que ningún test vio**: el guardado falló con `no such table: trading_consejo`. Las tablas de T7 se crean cuando arranca la app (`app.py:63`), y la base real no había pasado por ahí desde T7. **No es un bug del producto** —la app las crea al arrancar— pero es un hecho operativo: **los 1111 tests pasan porque crean su propia base en memoria; el dato de producción no.** Una corrida real no es opcional para una feature que toca el esquema.

**Dos corridas idénticas dieron veredictos distintos**: 7 comprar / 7 mantener / 1 vender la primera, 6 / 8 / 1 la segunda, sobre los mismos datos y el mismo modelo. **No es un bug: es lo que hace un modelo de lenguaje.** Pero tiene una consecuencia que hay que decir: la pantalla ofrece «volver a correr el consejo», y volver a correrlo **cambia el consejo**. El veredicto es una opinión sobre datos públicos, no una medición. Quien lo lea tiene que saberlo antes de actuar sobre él.

**L15 — T8: la pantalla, y los dos huecos que dice en vez de tapar.** `GET /modulo/trading/consejo` lee la última corrida guardada y **no corre nada**; el `POST` llama a `consejo_posiciones()` y después a `guardar_consejo()` explícitamente, y responde 303. Una corrida sin posiciones no se guarda: un fallo de lectura no puede esconder la corrida anterior detrás de un cero.

**El test del contrato del módulo fijaba la superficie como conjunto exacto**, así que declarar la consulta y el comando nuevos obligó a cambiar dos líneas suyas. Eso es el pin quedando exacto, no un test debilitado — la alternativa era que el shell llamara al módulo por fuera de su superficie declarada, que es justo lo que ese test existe para impedir. El worker paró y preguntó en vez de elegir solo; la decisión fue A y el cambio son dos líneas, verificado con `git diff --numstat` (2 2).

**Dos huecos que la pantalla declara en vez de rellenar.** La sección de redes puede decir *por qué* no hay datos, pero no mostrarlos: el informe de sentimiento no está en las entradas de `consejo_posiciones()` ni en las columnas de T7. Y un veredicto «sin respaldo» se puede marcar pero no explicar: los textos de auditoría tampoco se persisten. Los dos son **una columna de distancia** — exactamente el hueco que L14 anticipó — y quedan anotados, no inventados.

**Dos agregados deliberados, por alcanzabilidad**: el formulario «Volver a correr el consejo» cuando ya hay una corrida (sin él la pantalla es un callejón sin salida después de la primera, y T9 necesita correrlo de verdad), y los enlaces cruzados entre la pantalla del informe y la del consejo (sin ellos la pantalla nueva sólo se alcanza escribiendo la URL).

**RED no observado, y dicho.** El worker escribió los tests después de la implementación; lo que sí observó es el diferencial base-vs-cambio: el mismo archivo de tests contra una copia de `HEAD` da 13 fallos, contra el cambio da 13 verdes. Es evidencia válida de que los tests muerden, pero **no es test-first**, y queda escrito como lo que fue.

**L14 — T7: la persistencia, y un choque de nombres que sólo ve la suite entera.** Cuatro tablas: la corrida con su resumen, sus veredictos, el recuento por palabra y la exposición por moneda. **Una corrida es una corrida** —dos corridas son dos corridas, igual que dos análisis son dos informes— y leer devuelve la última entera: un veredicto viejo junto a un resumen nuevo describiría una cartera que nunca existió. Los recuentos por palabra son filas y no tres columnas fijas: una palabra nueva en el vocabulario no obliga a migrar el esquema ni se pierde en silencio.

**El primer borrador llamó `_fallo_consejo` a un ayudante nuevo, y el módulo ya tenía `_fallo_consejo`** —el de `consejo_cartera()`. Python se queda con la última definición, así que rompió 3 tests existentes con `TypeError`. **Lo cazó la suite completa, no los tests nuevos**: un choque de nombres no lo ve el archivo que estás escribiendo. Es el argumento para correr todo después de cada cambio, no sólo el archivo tocado.

**Lo que no se guarda, y por qué.** No se guardan `cantidad`, `coste_medio`, `valor`, `moneda`, `peso` ni los textos de auditoría. Los importes son las reglas del dinero de Cartera y una copia guardada envejece con el mercado; los textos de auditoría no están entre los nueve campos que T7 enumera. **Consecuencia para T8**: si la pantalla tiene que explicar *por qué* un veredicto quedó «sin respaldo», falta una columna. Es un agregado, no un cambio de forma, y quedó anotado en vez de inventado.

**`consejo_posiciones()` no devuelve `creado`**, así que la corrida se fecha al guardarse. Inventar la fecha aguas arriba sería un segundo reloj que después no cierra con el orden de guardado.

**Nadie guarda todavía.** `consejo_posiciones()` no escribe por diseño —hay un test que lo fija— así que T8 tiene que llamar a `guardar_consejo()` explícitamente. Guardar es un acto aparte, no un efecto secundario de mirar.

**L13 — T6: la cartera entera, y las tres cosas que el código obligó a corregir.**

**1. La clave con la que se lee no es la clave con la que se pide (otra vez).** `_etapa_tecnico()` resolvía el instrumento por el ticker en `markets_instrumento`. Un fondo tiene el NAV bajo el ISIN y **no está mapeado** (L9), así que el técnico habría dicho «no está mapeado» sobre una serie que existe. Ahora acepta `instrumento=""`: cuando el llamador ya sabe con qué nombre está guardada la serie, se salta la búsqueda. `analizar()` no lo pasa, así que su comportamiento no cambia — probado con un diferencial de 10 casos contra la copia del commit base (dict del informe, informe guardado y listado idénticos, 38.621 bytes en cada lado). **Es la segunda vez que aparece el mismo error de fondo**: ya pasó en T2 con el fondo sin ticker. La regla, escrita para que no vuelva a pasar: *el dato guardado se lee por la clave con la que se guardó, no por la clave con la que se pide afuera*.

**2. El bucle de etapas era una copia esperando a divergir.** Vivía inline en `analizar()`; T6 necesitaba el mismo bucle. Se extrajo a `_correr_etapas()`, que es **la única definición de qué etapas se corren y en qué orden**. Si estuviera dos veces, el día que cambie `evidencia_para()` uno de los dos caminos seguiría pidiendo la evidencia vieja y el consejo de la cartera diría otra cosa que el informe.

**3. `debate_lote()` no tiene el guard de L10.** No se tocó (es el contrato de T4): T6 aplica la misma regla por posición. Una posición cuyas etapas fallaron todas vuelve sin veredicto y con su motivo, en vez de mandarle cuatro «sin datos» al modelo para que rellene el hueco.

**El resumen es aritmética, no otra llamada al modelo.** Concentración, moneda, cuántas por palabra, cuántas sin analizar, cuántas sin respaldo. Los números ya se conocen; un segundo resumen sería un segundo lugar donde inventar. **Y no hay total entre monedas**: sin tipo de cambio ese total es plausible y falso, así que el resumen no lo tiene.

**La clave de un fondo en el lote es su ISIN**, porque `debate_lote()` y `auditar_lote()` rechazan un ticker vacío. Se usa `ticker or instrumento`, y si dos posiciones cayeran en la misma clave la segunda se informa con su motivo en vez de tumbar el debate de las otras 30.

**Frontera del slice**: T6 son 498 líneas en `service.py`, por encima de las ~400. La partición natural es (a) `_correr_etapas()` + `_etapa_tecnico(instrumento=)` y (b) T6. No se reescribió la historia: queda anotado para cuando la rama se encha en slices de entrega.

**L12 — T5: la auditoría del lote es la misma del camino de uno, y el test trae su propio control.** `auditar_lote(lotes, resultado)` recorre el lote y llama a la auditoría que `analizar()` ya usaba —no hay un segundo auditor—, así que el lote y el informe de un instrumento dicen las mismas palabras. `_una_auditoria()` y `_auditar()` se generalizaron para servir a los dos caminos; es la única línea compartida que T5 tocaba, y se verificó con un **diferencial contra el commit base**: 4 casos —incluida la cita interna y la cifra sin respaldo— con salida idéntica.

**Los dos tests centrales traen su propio control**, y eso es lo que los hace valiosos: además de afirmar que la cifra de NVDA no respalda el veredicto de AAPL, afirman que **con la evidencia del lote entero ese mismo veredicto habría pasado** (`verificar(motivo, informes_del_lote_entero())` da `sin_respaldo == 0`). Sin ese control, un test de aislamiento puede pasar por casualidad. La cita incluso comprueba que en el lote entero el respaldo aparece en `NVDA_noticias`: el cruce es real y la auditoría lo ve.

**Un veredicto de un ticker que no se pidió se informa, no se descarta.** El lote no tiene informes suyos, así que no hay contra qué contrastarlo; tirarlo sería tapar el único dato que hay de él. Queda `sin_auditar` con su motivo.

**`faltantes` se deduce de los veredictos que hay**, no del campo `faltantes` que trae el debate: un resultado armado a mano no tiene por qué traerlo, y contradecirlo sería auditar la lista en vez de los veredictos.

**El worker se colgó y el trabajo estaba hecho.** `gentle-ai-worker` se quedó 4 minutos trabado después de un `edit`, sin devolver informe. La suite ya pasaba con los 22 tests escritos. **Regla que ya estaba en memoria y se repitió**: un worker colgado no es un worker que no hizo nada; mirar el árbol y correr los tests antes de rehacer. Lo que sí faltó fue su informe, así que la verificación la hice yo: suite completa, diferencial y los dos tests centrales leídos línea por línea.

**L11 — T4: «en una llamada» era falso, y los números de L5 lo desmentían.** T4 estaba escrito como «N instrumentos en una llamada». L5 mide que 17 instrumentos bajan de ~136 llamadas a ~21, y esa cuenta sólo cierra si el lote cuesta `2*rondas+2` pedidos **para el lote entero** —una llamada por etapa, con los N bloques adentro—, no una sola llamada ni una por instrumento. **Corrección de T4**: una llamada por etapa. Lo que se ahorra no es el número de llamadas por etapa, es que cada etapa cubre las 32 posiciones. El «984 tests» de T4 también estaba viejo: la base real era 1018.

**Un instrumento con los cuatro informes vacíos no se manda al modelo.** Cuatro «sin datos» sólo le dan al modelo la oportunidad de rellenar el hueco, que es la invención de L7. Queda en `faltantes` con su motivo. **Descartado** bloquear el lote entero: una posición sin datos habría dejado a T6 sin poder analizar las otras 31.

**`faltantes` mezcla dos causas** —el modelo no contestó, o no había informes que debatir— y `error` distingue la segunda. Si T6 necesita separarlas, es un campo más, no un cambio de forma.

**`RATINGS` y `VEREDICTOS` son escalas distintas a propósito.** `RATINGS` tiene cinco niveles; `VEREDICTOS` tiene las tres palabras de S1 (`comprar`, `mantener`, `vender`). T6 y T7 **no deben mapearlas por parecido**: son dos preguntas distintas.

**El rótulo del bloque va afuera de `_bloque_informes()`.** Así el formato de los cuatro informes sigue existiendo una sola vez —el del debate de un instrumento— y no hay una segunda copia que se desincronice. Lo que el rótulo garantiza es que un número de un ticker no se lea como del vecino, que es el cruce que T5 audita.

**L10 — T3: el parámetro es una opción, no un cambio de comportamiento.** `analizar()` gana `clase: str | None = None`. Con `None` corre las cuatro etapas **exactamente como antes**: el camino de un solo instrumento no cambia si nadie pasa la clase, que es lo que T4 exige («los 984 tests actuales pasan sin tocarse»). **Descartado** que `analizar()` deduzca la clase del mapeo: habría cambiado el comportamiento de las 2 materias primas que hoy se analizan —dejarían de pedir SEC— sin que nadie lo hubiera pedido, y T4 pide lo contrario.

**El guard del debate tenía un supuesto escondido.** `if len(errores_etapa) == len(ANALISTAS)` daba por hecho que siempre se corren cuatro etapas. Con una clase recortada, un fondo cuyo único técnico falla habría dado `1 == 4` → falso → **debatía sobre un informe vacío**, que es exactamente la invención de L7. Ahora compara contra `len(esperadas)`.

**La sección que no se pidió dice por qué.** «No se pidió: un instrumento de clase «fondo» no presenta cuentas ante la SEC.» Una sección en blanco no distingue «no aplica» de «falló», y son dos cosas distintas: la primera es una decisión, la segunda es un problema.

**Una clase desconocida no recorta nada.** `evidencia_para("derivado")` devuelve las cuatro etapas. Recortar evidencia por un nombre que no se reconoce sería decidir sin saber; el informe ya sabe mostrar el error de cada fuente sin datos.

**La ventana mínima son 20 cierres** (`MINIMO_CIERRES`): la SMA de 20 y Bollinger de 20 son las ventanas más cortas que el informe lee para decir una tendencia. Por debajo no es «plana», es «todavía no se sabe», y el motivo dice cuántos hay y cuántos faltan.

**L17 — la pantalla no distingue, y el diseño se abre como feature propia.** Con la feature cerrada, el usuario la miró y dijo: «no me gusta y no sirve para diferenciar del todo». Las cuatro cosas a distinguir, elegidas por él: el veredicto, qué se analizó y qué no, la clase, y la jerarquía de la lista entera.

**El diagnóstico está en el propio CSS de T8.** La palabra del veredicto no tiene color a propósito —«las tres de S1 son una escala, no un semáforo, y pintarlas de verde y rojo afirmaría una dirección que el motivo todavía no dijo»—, así que `comprar`, `mantener` y `vender` se leen igual y hay que leerlos uno por uno. Con 32 filas, eso es trabajo.

**Un dato cambió el diseño antes de dibujarlo**: `markets_tipo_cambio` está **vacío**, así que las 15 posiciones en USD no tienen peso y las 17 que sí lo tienen son justo las que no se pueden analizar (Revolut 16,2 %, fondos del 13,5 % y 12,4 %). **Ordenar por dinero pondría arriba todo lo que no tiene consejo.** El diseño no puede depender del peso; arreglarlo es abrir Cartera una vez para que se guarden los tipos.

**Diseño**: `design/consejo-posiciones/`, tres tableros con la cartera real y sus pesos reales.
- `01-por-veredicto.html` — el veredicto es la sección, con punto de estado y cuenta; las 17 sin analizar en su bloque, agrupadas por motivo.
- `02-tabla-con-banda.html` — una lista ordenada por veredicto, banda de 4 px a la izquierda y la clase como columna; el segmentado de arriba es filtro y resumen a la vez.
- `03-dos-paneles.html` — «lo que tenés» a la izquierda (composición y moneda) y «lo que el análisis dice» a la derecha; la única que dice en voz alta que las posiciones que pesan no tienen consejo.

Ninguno implementado todavía: se elige uno y después se cablea.

**L18 — la pantalla se rediseñó, y el proyecto cambia de idioma.** El usuario eligió el tablero **01 · Por veredicto** con el panel **«Lo que tienes»** del 03 como resumen. Implementado en `f2d9b58`.

**Qué cambió en la pantalla**: el veredicto pasó de chip por fila a **sección** — tres bloques con punto de estado y cuenta, y la fila sólo dice a quién. El color vive en el punto y nunca en la letra, porque los semánticos no pasan AA como texto en tema claro; el título del bloque dice la palabra, así que el color no es la única señal. Lo que no se pudo analizar se agrupa por motivo: trece fondos con el mismo «serie insuficiente» son una línea con un trece. En la cartera real son cuatro grupos —13, 2, 1, 1— y 7.500 bytes menos de HTML.

**La composición se lee en vivo, no de la corrida.** Qué tienes es un hecho sobre la cartera y el consejo es un hecho sobre un análisis: si la composición saliera de la corrida, abrir la pantalla un lunes mostraría la cartera del viernes. El consejo sigue siendo la corrida guardada, con su fecha. Una clase sin tipo de cambio no se dibuja como un cero en la barra: se dice en la leyenda, que es lo que pasa hoy con las 15 posiciones en dólares.

**Los tests que fijaban el HTML viejo se actualizaron a la estructura nueva, no se debilitaron**: el veredicto se afirma sobre el bloque que contiene la posición, y un fondo sin serie se afirma que no tiene fila de veredicto.

**Idioma**: el proyecto pasa a **castellano de España**. Nada de voseo. Aplica a respuestas, copia de interfaz, docstrings, comentarios y documentación nueva; el texto rioplatense que ya existe se convierte cuando se toca.

**Cartera, 2026-11-09**: se vendieron NOW y LMT enteras y se compraron 0,17057421 NVDA a 178,34 $ (30,42 $). NVDA queda en 0,61471872 con coste medio 210,0798. Los precios de venta son los últimos guardados porque el usuario dijo que daba igual: la posición se cerró entera.

**Pendiente que propuso el usuario**: LMT queda «en la recámara» como acción a estudiar **una vez al mes** por si conviene comprarla, y quiere lo mismo con otros tipos de acción. Es una lista de seguimiento con revisión periódica, no una feature del consejo: necesita su propio documento cuando se aborde.

**L19 — el tablero 01 se rediseñó tres veces, y el color resolvió lo que el sistema dejaba abierto.** El usuario: «Ese por veredicto está mejor, bien. Aunque aún tiene ámbito de mejora», y al final «de momento me parece aceptable». `design/system.md` decía literalmente que «nada distingue un `comprar` de un `vender`» y que eso era lo que la revisión de UI tenía que resolver. Se resolvió.

**La escala del veredicto, en color.** Dos tokens nuevos: `--veredicto-vender` `#B4432A` y `--veredicto-comprar` `#2F6B4F`. Los dos polos llevan tono y **el centro (`mantener`) se queda neutro a propósito**: no hacer nada no es un color. Es una escala, no un semáforo, que es lo que el sistema ya había decidido. Medido: 5,56:1 y 6,29:1 sobre blanco como letra, así que por primera vez el veredicto puede ir en color sin romper AA — `--color-success` (2,22:1) y `--color-danger` (3,55:1) siguen sin servir.

**El tinte del 8 % se descartó por medición, no por gusto.** `--text-tertiary` sobre `color-mix(... 8%, blanco)` da **4,23:1**, por debajo de 4,5; a 3 % da 4,54:1, demasiado al filo. Regla que queda: **dentro de un bloque teñido sólo puede haber texto primario y secundario**. En su lugar, un **lomo vertical de 3 px** del color del veredicto recorre la sección entera: mismo trabajo, sin límite de contraste.

**La serie real diferencia las filas sin leerlas.** `markets_precio_historial` tiene 30 cierres por acción, así que cada fila lleva un trazo de 44×18 con la forma de esas 30 sesiones y su variación. Va en gris y no en el color del veredicto: es un dato, no un estado.

**Mayúsculas.** Cero `text-transform: uppercase` en toda la pantalla: las versalitas con tracking en etiquetas de 12 px eran lo que abarataba la interfaz. Mayúscula sólo en la primera palabra; identificadores en su caja real y en mono; clases en minúscula y con tilde («acción», no `accion`); el mono fuera de las cifras grandes. «acción» dejó de repetirse trece veces: sólo se muestra la excepción, «materia prima».

**La crítica de un modelo de visión, y por qué no es autoridad.** Se renderizó el tablero a PNG con Chrome headless y se mandó a `mistral-large-latest` — sobre una **copia saneada**, porque el router no lleva imágenes y `mistral` sólo admite `internal`/`public`. Devolvió dos aciertos y tres errores de hecho: dijo que la cifra medía 48 px (mide 76) y los veredictos 14 px (miden 28), y propuso una paleta «accesible» cuyos dos tonos dan **4,17:1 y 3,32:1**, ninguno AA. La afirmación de que los dos polos se confunden con daltonismo se midió con la matriz de Machado: la deuteranopsia deja los dos tonos a **dE 35,5**, que es diferencia clara. Aciertos aplicados: «sin analizar» ocupaba media página para algo que no se puede accionar y ahora arranca plegado con `<details>`; y los motivos eran párrafos planos, así que la frase que decide va en negrita y en `--text-primary`.

**Hueco de datos que apareció al dibujar las series**: `SI=F` y `PL=F` no tienen **ni una fila** en `markets_precio_historial` — las dos materias primas reciben veredicto sin serie que lo sostenga, el mismo hueco que tenían los fondos antes de T1. En el tablero se ve como «sin serie», que es un estado real.

**Pendiente antes de implementar**: los dos tokens del veredicto no están en `ui/static/tokens.css`, y `design/system.md` sigue marcado como desactualizado respecto a ese fichero.

**La pantalla cambió de sitio (A13, `84fe00e`).** `GET /modulo/trading/consejo` ya
no es la pantalla del consejo: responde **302** a `/modulo/trading`, que ahora abre
con el consejo entero —foto, reparto, veredictos, sin analizar y lectura de redes—
y el formulario de un instrumento debajo. El POST conserva su 303. El modo nuevo se
llama `analisis` en la plantilla y lo arma `_datos_analisis()` en `app.py`,
superponiendo los datos del consejo sobre los del informe sin cambiar la forma de
ninguno de los dos. El consejo y el formulario se extrajeron a dos macros, así que
los tres modos comparten marcado.
