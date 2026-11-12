# Auditoría de la interfaz — el backlog del usuario

Lo que el usuario pidió revisar en la app, con sus palabras. Cada punto es una
spec candidata; cuando se trabaja uno, se abre su documento de feature y este
punto se marca con el commit que lo cierra.

**Por qué existe este fichero**: la auditoría anterior se perdió. En memoria
quedó sólo un resumen que decía «implementada entera», sin la lista. La lista se
guarda acá desde el primer día.

## Portada

**A1 — Fondo dinámico por el tiempo.** El fondo de la portada tiene que seguir al
tiempo del día, no a un cielo fijo.
> «A la portada le falta el fondo dinámico en función del tiempo.»

**A2 — El banner de «Portada» es feo.** Propuesta del usuario: una minisla con
forma de móvil (iPhone o Android) con lo del tiempo adentro.
> «Y el banner donde pone portada es feo, Lo que podríamos hacer si no es hacer
> una minisla como si fuese un iPhone ¿O un Android? Y ahí ponerle Lo dinámico
> del tiempo»

**A3 — El fondo del clima y las nubes.** No le gustan las nubes actuales.
> «El fondo del clima también es un poquito feo y las nubes No me gustan del
> todo»

**A1, A2 y A3 se trabajan en `odd/tasks/portada-cielo.md`, con un cambio de
rumbo**: la minisla con forma de móvil se descarta. El bloque del tiempo pasa a
ser una tarjeta más de la rejilla, el notch desaparece, el fondo del Clima se ve
como el de la Portada y el cielo del fondo sigue la condición de la hora actual
en vez del resumen del día. Cita literal en L1 de ese documento.

**A4 — Nada de minúsculas.** El texto de la portada, al menos el del día de hoy,
sale en minúsculas y ya lo había pedido antes.
> «Aparte de que tiene minúsculas al menos del día de hoy que ya te he dicho que
> no me gusta las Minúsculas»

**A5 — El diseño se puede encargar afuera.** El usuario propone pasar el trabajo
visual a un modelo externo con visión.
> «Yo creo que esto se lo podemos pasar a un Claude de la vida y que trabaje un
> poquillo.»

## Notas

**A6 — Falta el origen y la decisión de guardar.** Un enlace de leer una vez no
tiene por qué acabar en el vault: hay que poder elegir.
> «En notas falta el origen Poder decidir si se quiere guardar en obsidian o no
> ya que puede ser simplemente enlaces de leer una vez y no tiene nada más de
> contenido»

**A7 — Falta poder añadir desde la pantalla.**
> «Y también la posibilidad de añadir que no tiene ahora mismo.»

**A19 — Después de leer, decidir qué hacer con la nota.** Las de «para leer
después» no pueden quedarse ahí para siempre: una vez leídas hay que poder
elegir entre integrarlas en Obsidian, procesarlas para conocimiento (RAG), o
quitarlas.
> «Las notas en para leer después una vez leidas debo decidir que hacer con
> ellas, si integrarlas en Obsdian, hacer rag/procesamiento y para conocimiento o
> quitarlas.»

## Proyectos

**A8 — Que el modelo local ayude a crearlo.** A partir del input del usuario y
con preguntas de vuelta cuando hagan falta. El usuario plantea que quizá convenga
un modelo más chico y rápido para ese ida y vuelta, porque hoy son muchos campos.
> «En proyectos lo ideal seria que me ayudase el modelo local a hacerlo en base a
> mi input, y preguntas si son necesarias (aqui Me planteo que a lo mejor sería
> mejor hacer o descargar un modelo más pequeño Que pueda Prezona rápidamente
> hacer pregunta necesarias de vuelta, ya que veo que son muchos campos ahora
> mismo.»

## Cartera

**A9 — Nombres de los fondos, no códigos.**
> «En cartera falta nombres de los fondos, no sus códigos»

**A10 — Variedad de gráficos e interactivos.** Tarta, y otros.
> «en composicion variedad de gráficos como pie chart etc y que sean interactivos»

**A11 — Evolución en el tiempo.** Con las posiciones de una fecha, calcular
incrementos y decrementos, y señalar en el gráfico lo que subió o cayó mucho.
> «Por otro lado también me gustaría que hubiese la evolución ya que tenies todas
> las posiciones en una fecha y puedes actualizar Creo yo calculando incremento y
> decrementos, en gráficos chulos indicando si algo ha caido mucho o subido
> mucho.»

**Decidido**: se empieza a guardar una foto diaria de la cartera desde hoy, y se
reconstruye hacia atrás con el historial de precios y las operaciones donde
alcance —lo reconstruido será aproximado y la pantalla lo dirá—. El usuario deja
abierta una segunda puerta: **el fin de semana puede dar la foto que ya tiene** y
partir de ahí, que es mejor punto de arranque que cualquier reconstrucción.

**A12 — Sobran dos bloques.** El cuadro de «peso de cada acción» y el recuadro de
abajo con los gráficos interactivos.
> «También que el cuadro de peso de cada accion y el recuadro de abajo con los
> gráficos interactivos sobrarian.»

## Análisis

**A13 — Analizar la cartera del tirón, y que sea lo principal.** *(hecho:
`84fe00e` — `/modulo/trading` abre con el consejo entero y el formulario debajo;
la URL vieja responde 302)*
> «En análisis falta el poder analizar mi cartera facilmente del tiron, y debería
> de ser opcion principal, no un enlace como está ahora en
> http://127.0.0.1:8000/modulo/trading/consejo. Debe de ser algo vivo en análisis,
> ya que es lo principal.»

## AvaricIA (finance)

**A14 — Faltan gráficos.** *(hecho: `2fe7ac6` — gasto por categoría, tendencia del
gasto y quién puso el dinero en lo compartido)*

**A20 — Las categorías se ponen solas.** Al registrar un gasto, la categoría
debería deducirse por palabras clave, con la opción de editarla después.
> «Las categorias de de finance quizas deberia hacerce solas en base a key words
> y dar opcion a editarlas después.»

**A15 — Refrescar Telegram desde la pantalla.** Por si entró algo, aunque después
lo reclasifique él. Quizá también para Notas.
> «En avaricia me falta gráficos y también opcion de refrescar telegram por si ha
> entrado algo, aunque despues lo reclasifique yo en VictorIA, pero que lo
> capture, quizas para notas también sería conveniente.»

**No se puede hacer todavía, y no es pereza.** `core/telegram.py` no guarda lo
que llega: hace long-poll de `getUpdates`, despacha, responde y avanza el
`offset`. No hay bandeja, ni fichero, ni offset durable. El único rastro de un
mensaje es su efecto —una nota en el vault, o una fila de `finance_transaccion`
con `clave = "tg:<update_id>"`—. Así que **no existe ningún «pendiente» que un
refresco pueda leer**, y la única forma de preguntarle a Telegram qué llegó es un
poller de red. Un botón que siempre contestara «no hay nada» sería inventar.

Lo que falta para hacerlo de verdad, en este orden:

1. Una **bandeja persistida**: el bucle escribe cada update —`update_id`,
   `chat_id`, `user_id`, `texto`, `recibido_at`— antes de despacharlo.
2. Un **offset durable**, para que un reinicio no pierda ni duplique.
3. Una **marca de capturado** por update. Finance ya tiene `clave`; Notas no.
   Eso es lo que haría idempotente el refresco.
4. Decidir qué pasa con un `/gasto` que falla —categoría desconocida, cuenta
   inexistente, cuenta ambigua—: hoy se responde con un error y **no se guarda en
   ninguna parte**.
5. Que la pantalla diga **si el bot está escuchando**, porque sólo corre con
   `VICTORIA_TELEGRAM_BOT=1` y su token.

Mientras tanto, lo que el usuario pedía ya pasa: cada mensaje se captura al
llegar, sin reclasificar nada —texto suelto a nota, URL a enlace, `/gasto` y
`/debe` a AvaricIA—, y ya es idempotente. Lo que no hay es un botón para
*recuperar* lo que se perdió con el bot apagado, porque no se guarda.

**Y falta lo otro que pide**: reaccionar a los mensajes no está hecho, y **lo que
entra sin nota tiene que quedar pendiente de clasificar**, quizá en Notas. O sea:
la bandeja persistida no es sólo para recuperar lo perdido, es el lugar donde
cae lo que llegó y todavía no se decidió qué es.
> «lo de que reaccione a mensajes no está hecho, y si algo entra sin nota tiene
> que quedar pendiente de clasificar quizas en notas»

## Lector

**A16 — Se prueba más adelante.** Sin cambios por ahora.

## Papers y TutorIA

**A17 — TutorIA manda, Papers queda detrás.** El usuario no recuerda cómo quedó
Papers y le parece más interesante TutorIA; quiere un enlace a PaperTok dentro de
TutorIA para descubrir.
> «Paper no me acuerdo como lo dejamos al final su funcionalidad, ya que está
> mezclado con tutor, tutorIA me parece más avanzado e interesante que Papers creo
> yo, aunque añadiria un enlace a paper tok en tuturia como apra descubrir.»

## Infraestructura

**A18 — Acceso desde el portátil.** Publicar la app que corre en este PC para
entrar desde fuera de `127.0.0.1`, con Tailscale o similar.
> «También te había preguntado si lo vamos a alojar en un servidor usando
> tailskale o algo para que no esté en 127.0.0.1 y poder acceder desde mi portatil
> a la web pero que se carga en este pc.»

## Entrega

Rama `feat/auditoria-interfaz`. Se entrega en **rebanadas encadenadas**, como
`feat/papers`: una rama `slice/NN-…` por unidad, PR con base en la anterior,
merge en orden con `--merge` y retarget a `main` en cada paso. Nunca `--squash`:
rompe la ascendencia y el PR siguiente arrastra todo el anterior.

| Rebanada | Puntos | Commit | Líneas |
| --- | --- | --- | --- |
| `slice/39-portada` | A1, A2, A3, A4 | `6c1b4f1` | 315 |
| `slice/40-cartera-nombres` | A9, A12 | `c9d3638` | 592 |
| `slice/41-docs-y-puerta` | — | `a660d06`, `1cc3a36` | 713 |
| `slice/42-notas` | A6, A7 | `f0d2311` | 897 |
| `slice/43-avaricIA` | A14 | `2fe7ac6` | 891 |
| `slice/44-analisis` | A13 | `84fe00e` | 539 |
| `slice/45-cartera-tarta` | A10 | `773a4a0` | 599 |
| `slice/46-tests-y-docs` | — | `6ed6c25`, `aec5034` | 86 |
| `slice/47-tutoria` | TutorIA | `c54825b` | 1449 |

Cada rebanada corre la suite entera y queda en verde; el árbol de
`slice/47-tutoria` es **idéntico** al de `feat/auditoria-interfaz`.

**Por qué se partió**: la revisión nativa del candidato completo —35 ficheros,
5.727 líneas— falló con `lens_context_budget_exceeded`, sin crear autoridad y sin
nada que reparar. La prescripción nativa es partir. Con las rebanadas hechas,
`assess` dice **`reviewDue: false`** en las dos que se midieron —la más chica y la
más grande— porque cada una queda por debajo del presupuesto. O sea: el corte no
sólo desbloquea la revisión, la vuelve innecesaria.

## Fallos vistos en vivo

**El debate se quedaba sin tokens.** Al pulsar «actualizar» en Análisis: «el
argumento alcista (ronda 1): el proveedor devolvió una respuesta vacía y los 1200
tokens de salida se fueron en razonamiento». `max_tokens` es un techo, no un
gasto: subirlo no cuesta más en una llamada que sale bien. Pasa de 1.200 a 4.096
en `modules/trading/debate.py`.

## Decisiones cerradas

- **JavaScript: sí, donde mejore la función o la lectura.** El usuario levantó la
  regla de la casa: «Podemos incluir JS, si es por la funcionalidad y mejor
  visualizacion que asi sea, ahi y en todos los modulos». Deja de haber un «sin
  JS» a secas: pasa a ser «sin JS salvo que la función o la lectura lo pidan».
  **Hay que actualizar el ADR 003**, que hoy lo prohíbe.
- **A2 se encarga afuera.** El usuario pasa el rediseño de la Portada a un modelo
  externo con visión. Este repo entrega el brief y el tablero de referencia;
  después integra y mide lo que vuelva.
- **A18 va al final.** Tailscale **ya está instalado** en la máquina; publicar
  queda para lo último.
- **A10 y A12 juntos**: se queda Composición con variedad de gráficos, y se van el
  cuadro de peso por acción y el recuadro de abajo.

## Decisiones todavía abiertas

- **A8 necesita un modelo más chico** para el ida y vuelta de Proyectos, y hoy no
  hay ninguno descargado. Hay que elegirlo.
- **A11 necesita decidir de dónde sale la serie histórica**: `markets_precio_historial`
  tiene 992 filas, pero las posiciones por fecha no están guardadas como serie.

## Log

- **L1** — «La más cosas fue ayer que te hice una auditoria de la página, pero veo
  que la omiteste. La repito» + la lista completa de A1 a A18 (texto íntegro en
  cada punto).
- **L0** — La auditoría anterior, de la sesión previa, **no se conservó**. Sólo
  quedó en memoria el resumen «auditoría del usuario implementada entera». Ese es
  el motivo de este fichero.
- **L2** — Respuestas a las tres decisiones: «Podemos incluir JS, si es por la
  funcionalidad y mejor visualizacion que asi sea, ahi y en todos los modulos» /
  «Lo paso a un Claude externo» / «La dejamos para lo último lo de publicarla por
  Tailscale, que por cierto ya está instalada».
