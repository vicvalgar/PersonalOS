# Tutor del Lector — resumen estructurado por partes con el MoE local

Un tutor que agarra lo que estés leyendo en el Lector y te lo explica en
castellano, en partes ordenadas. Motor: el MoE local de `C:\models`, no la API.

## Specs

**S1 — Resumen estructurado por partes.** No un párrafo denso: el contenido se
parte en secciones ordenadas, cada una con su título, y se explica una detrás de
otra.
> «Me hace un resumen bien estructurado por partes»

**S2 — Todo en castellano.** El resumen, los títulos de las partes y cualquier
texto que produzca el tutor salen en castellano, aunque la fuente esté en inglés.
> «todo en castellnao»

**S3 — Sirve para cualquier cosa que quieras entender.** No hay corpus curado ni
fuentes privilegiadas: lo que el Lector pueda abrir —artículo, PDF, nota del
vault, paper— es material del tutor. No se diseña para un caso, se diseña para
cualquiera.
> «Cualquier cosa que quiera entender será un caso real»

**S4 — Motor local, sin gastar API.** El tutor corre sobre el MoE de `C:\models`
(`Qwen3.6-35B-A3B-UD-Q4_K_M.gguf`, `llama-server` en el puerto 8080). La API de
Mistral no se usa para esto.
> «Lo ideal seria un modelo en local que tengo, un moe aqui C:\models»

**S5 — El modelo no se levanta sin permiso.** Medir o cargar el MoE es una acción
que pide el usuario, no un paso automático del desarrollo.
> «NO LO EJECUTES AHORA»

**S6 — Sin red ni sin modelo no se rompe.** Si el MoE no está levantado, el tutor
devuelve su estado con el motivo y el resto del Lector sigue funcionando.
*(Restricción de la casa: ADR 003 regla 1 y `docs/AÑADIR_MODULO.md`, no del
pedido.)*

**S7 — Se puede borrar.** Comentar la línea del tutor deja el Lector y el
dashboard funcionando. *(Restricción de la casa: ADR 003 regla 1.)*

**S8 — Vive en un módulo propio: TutorIA.** `nombre="tutor"`, título «TutorIA»,
ruta `/modulo/tutor`, entrada en la barra lateral como los demás. No es una
pestaña del Lector.
> «Vive en un modulo propio, TutorIA»

**S9 — Al vault sólo si lo pide.** El resumen no se guarda solo: se guarda cuando
el usuario dice guardar. Sin esa orden, el resumen se lee y se tira.
> «Depende si yo lo quiero»

**S10 — Una pasada, y otra sólo si seguís preguntando.** El resumen es de una
sola pasada. Si después preguntás sobre lo resumido, cada pregunta es una pasada
nueva y explícita; el tutor no encadena pasadas por su cuenta.
> «Si no digo guardar no tiene sentido que sean varias pasadas entonces
dependerá de si sigo preguntando o no»

## Tasks

| ID | Spec | Qué | Ruta | Commit |
| --- | --- | --- | --- | --- |
| T1 | S4, S6, S7 | Contrato y esqueleto: dónde vive el tutor, su estado vacío, su test de borrado | pendiente | — |
| T2 | S4 | Entrada de proveedor local en el router: `base_url=http://127.0.0.1:8080/v1`, clasificación `internal` | pendiente | — |
| T3 | S1, S2 | El resumen por partes: estructura de secciones, castellano forzado, salida sin JavaScript | pendiente | — |
| T4 | S4 | Medido con `scripts/puerta_moe.py`: 36,11 tok/s de generación y 396,25 tok/s de prefill | hecho | — |
| T5 | S1 | Bitácora, `docs/` y el color e icono del tutor si gana pantalla propia | pendiente | — |

## La medición (T4)

`scripts/puerta_moe.py`, contra el MoE levantado con `start-qwen.bat`:

| Qué | Número |
| --- | --- |
| Carga del modelo | 8 s |
| VRAM ocupada | 14.831 / 16.311 MiB |
| Generación | **36,11 tokens/s** (256 tokens en 7,06 s) |
| Prefill | **396,25 tokens/s** (35.359 tokens en 89,23 s) |

**Consecuencia para el diseño**: un texto de 35k tokens entra en 1,5 min y un
resumen de 1.500 tokens sale en ~42 s. El tutor puede ser **de una sola pasada**
hasta unos 40k tokens, que es un paper entero. Por encima —un libro, un PDF de
300 páginas— el prefill pasa de 4 min y hay que trocear por secciones y cachear.

**Dos avisos que condicionan el resto**: la VRAM queda a 1,5 GB del techo, así
que no se pueden mover más capas a la GPU para acelerar el prefill; y el modelo
es híbrido de pensamiento, así que sin acotarlo los tokens de razonamiento se
pagan a 36 tokens/s.

## Abierto (no lo decidió el usuario todavía)

- **El troceado** depende de T4. Si el prefill de un paper de 30k tarda minutos,
  el diseño cambia: hay que trocear por secciones y cachear. El usuario lo dejó
  explícitamente para después de la prueba: «Lo veremos tras la prueba».

## Log

- **L1** — Pedido original del tutor, de una sesión anterior: un tutor del Lector
  para entender lo que se lee («Understand Anything»), con Kill Team como primer
  caso real. **La cadena literal no se conservó en la memoria de sesión; si hace
  falta el texto exacto, hay que pedírselo al usuario.**
- **L2** — «1 Ok 2 No hay problema 3. Yo hago revision manual 4.Lo ideal seria un
  modelo en local que tengo, un moe aqui C:\models pero no ejecutes ahora mismo.
  Simplemente dime si seria valido para hacerlo»
- **L3** — «1. Me hace un resumen bien estructurado por partes, todo en castellnao
  2. Cualquier cosa que quiera entender será un caso real 3. Ok pue se mide en lo
  que tarde»
- **L4** — «NO LO EJECUTES AHORA» — retira la autorización de medir que dio en L3.
  El MoE no se levanta hasta que lo pida otra vez.
- **L5** — «Notas sin actualizar. Portada con fondo genérico. Cartera sin
  gráficos. Todas estas cosas te las dije ya y más cosas no ´las veos que estén.
  Por otro lado ya puedes ejecutar el modelo local. 1. Vive en un modulo propio,
  TutorIA 2. Depende si yo lo quiero 3. Si no digo guardar no tiene sentido que
  sean varias pasadas entonces dependerá de si sigo preguntando o no . 4. Lo
  veremos tras la prueba» — cierra las cuatro decisiones abiertas (S8, S9, S10) y
  devuelve la autorización para levantar el MoE.
