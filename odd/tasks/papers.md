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
| T2 | S2, S5 | Fuente arXiv en `service.py`: consulta por temas, parseo del Atom, caché en tabla, sin red → motivo | worker | |
| T3 | S2 | El feed: plantilla con `scroll-snap`, tarjeta por paper, color e icono del módulo | worker | |
| T4 | S3 | Resumen con LLM: router, clasificación `internal`, ruta sin LLM | worker | |
| T5 | S4 | Nota en el vault, en una carpeta que el módulo posee | worker | |
| T6 | S1 | Bitácora, sistema de diseño (color e icono) y `docs/` | inline | |

## Entrega

Rama `feat/papers`. Los commits se agrupan en rebanadas revisables de ~400
líneas: T1 y T2 caben en la primera, T3 en la segunda, T4 y T5 en la tercera y
T6 cierra. La revisión nativa va por commit de unidad, nunca por la rama
acumulada.

## Log

**L1** — «Que otros modulos tenemos que hacer lo de https://papertok.app/feed se
puede implementar? O lo de understadn anythin llm o parecidos para resumir papers
o cosas e intregralas en el cerebro.»

**L2** — «propio» — el módulo de papers va como módulo propio y no como pestaña
del Lector. Cierra la decisión que quedó abierta al final de la sesión anterior.
