# Papers — módulo propio con feed tipo PaperTok y resumen al cerebro

Módulo `papers`: un feed de papers que se recorren de uno en uno, con resumen por
LLM y nota en el vault. Módulo propio, no una pestaña del Lector.

## Specs

**S1 — El módulo es propio.** `nombre="papers"`, título «Papers», ruta
`/modulo/papers`, entrada en la barra lateral como los demás módulos.
> «propio»

**S2 — El feed.** Un feed de papers como el de `https://papertok.app/feed`: las
tarjetas se recorren de una en una, cada una con su título, su abstract y su
fuente, y desde la tarjeta se puede abrir el paper.
> «lo de https://papertok.app/feed se puede implementar?»

**S3 — El resumen.** Un LLM resume el paper. El resumen no es el abstract
recortado: es una síntesis propia.
> «lo de understadn anythin llm o parecidos para resumir papers o cosas»

**S4 — Al cerebro.** El resumen se integra en el cerebro, que en esta app es el
vault de Obsidian, como una nota más.
> «e intregralas en el cerebro»

**S5 — Sin red no se rompe.** Sin conexión el módulo devuelve su estado vacío con
el motivo, y el resto de la app sigue. *(Restricción de la casa: ADR 003 regla 1
y `docs/AÑADIR_MODULO.md`, no del pedido.)*

**S6 — Se puede borrar.** Comentar su línea en `modules/registry.py` deja el
dashboard funcionando. *(Restricción de la casa: ADR 003 regla 1.)*

## Tasks

| ID | Spec | Qué | Ruta | Commit |
| --- | --- | --- | --- | --- |
| T1 | S1, S5, S6 | Contrato y esqueleto: carpeta, `module.py`, tablas `papers_*`, registro, ruta y vista vacía, tests de contrato y de borrado | worker | `1abdaf4` |
| T2 | S2, S5 | Fuente arXiv en `service.py`: consulta por temas, parseo del Atom, caché en tabla, sin red → motivo | worker | `9d6584c` |
| T3 | S2 | El feed: plantilla con `scroll-snap`, tarjeta por paper, color e icono del módulo | worker | `b78d8e5` |
| T4 | S3 | Resumen con LLM: router, clasificación `internal`, ruta sin LLM | worker | `27280e2` |
| T5 | S4 | Nota en el vault, en una carpeta que el módulo posee | worker | `a20b4d6` |
| T6 | S1 | Bitácora, sistema de diseño (color e icono) y `docs/` | inline | pendiente |

## Entrega

Rama `feat/papers`. Los commits se agrupan en rebanadas revisables de ~400
líneas. La revisión nativa va por commit de unidad, nunca por la rama acumulada.

| Rebanada | Tasks | Commits | Líneas |
| --- | --- | --- | --- |
| 1 | T1, T2 | `1abdaf4`, `9d6584c` | ~1030 |
| 2 | T3 | `b78d8e5` | ~440 |
| 3 | T4, T5 | `27280e2`, `a20b4d6` | ~690 |
| 4 | T6 | pendiente | |

La rebanada 1 se cerró con 1834 líneas acumuladas en la rama, por encima de las
~400 de una unidad revisable. Se deja así a propósito y se avisa: partir T1 y T2
en dos commits no reduce la carga de revisión, porque T2 sólo tiene sentido
encima de T1 y el revisor los lee juntos. La rebanada 1 se entrega como un PR
propio antes de que T3 añada la vista.

## Log

**L1** — «Que otros modulos tenemos que hacer lo de https://papertok.app/feed se
puede implementar? O lo de understadn anythin llm o parecidos para resumir papers
o cosas e intregralas en el cerebro.»

**L2** — «propio» — el módulo de papers va como módulo propio y no como pestaña
del Lector. Cierra la decisión que quedó abierta al final de la sesión anterior.

**L3** — «lo reviso manual» — el usuario se lleva a revisión manual los dos
candidatos que la revisión nativa no pudo capturar, porque el proveedor de las
lentes está sin cuota: `review-f1df8e4a17288bae` (commit `e896bcc`) y
`review-b7a97e10ef91bade` (esta rama). Los dos linajes quedan abiertos y sin
quemar; no se abandonan sin una orden explícita, porque abandonar suelta el
candidato congelado y no hay nada que ganar dejándolos cerrados.
