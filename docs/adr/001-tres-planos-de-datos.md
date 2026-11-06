# ADR 001 · Tres planos de datos: PC como autoridad, vault sincronizado, índices descartables

Fecha: 2026-11-06 · Estado: aceptado · Sustituye al ADR 001 propuesto en `06_ROADMAP_Y_BACKLOG.md` §2.3

## Contexto

El roadmap proponía un ADR 001 con el título «PC como autoridad; Knowledge siempre local en el portátil». Ese enunciado contiene una tensión sin resolver: si el PC es la autoridad, ¿puede el portátil crear apuntes mientras está fuera de casa? ¿Y qué pasa con el índice cuando cambia el esquema en un dispositivo y no en el otro?

Los dos dispositivos son Windows y se sincronizan con Syncthing. Syncthing **no fusiona**: sincroniza archivos. Cuando los dos lados modificaron el mismo archivo desde la última sincronización, conserva las dos versiones y renombra la perdedora como `nombre.sync-conflict-AAAAMMDD-HHMMSS-XXXXXXX.md`. No hay pérdida de datos, pero sí divergencia silenciosa: Obsidian muestra el conflicto como una nota más y no queda claro cuál es la buena.

La premisa central del proyecto es que el markdown del vault es la fuente de verdad del conocimiento. Cualquier cosa que rompa esa premisa en silencio rompe el proyecto.

## Decisión

Se distinguen **tres planos de datos** con reglas distintas.

| Plano | Contenido | Dónde vive | Autoridad | ¿Descartable? |
| --- | --- | --- | --- | --- |
| **Original** | Notas, PDFs, apuntes, capturas, bibliografía | Archivos en el vault, sincronizados con Syncthing | El archivo. Nada más | **No, jamás** |
| **Derivado** | Índice FTS5, embeddings, cachés de extracción | SQLite local de cada dispositivo | Reconstruible desde el original | Sí, y da igual |
| **Operativo** | Cola de trabajos, logs, `tool_call_log`, `job_run` | SQLite del PC únicamente | El PC | No, pero sólo existe en el PC |

Reglas que se derivan:

1. **Todo dato original aterriza siempre en un archivo del vault**, nunca sólo en un SQLite local. Una captura hecha en el portátil estando offline se escribe como archivo en la bandeja de entrada del vault y Syncthing la entrega cuando pueda. La bandeja del vault del máster ya existe y es `Notas Sucias Generales/` (`04_VAULT_OBSIDIAN.md` §3): no se crea una carpeta nueva. Cada vault declara la suya en `vaults.yaml` (ver ADR 005).
2. **El índice nunca se sincroniza.** Cada dispositivo construye el suyo desde el markdown que tenga sincronizado.
3. **El portátil no migra: reconstruye.** Si la versión de esquema de su base derivada no coincide con la esperada, la borra y la reconstruye. No corre Alembic. Esto elimina el problema de migraciones entre dos bases independientes en lugar de resolverlo.
4. **Alembic corre sólo en el PC**, sobre el plano operativo.
5. **El portátil es completamente funcional sin conexión** para búsqueda y lectura: tiene el markdown y su propio índice.
6. **Cada índice lleva una tabla `index_meta`** con versión de esquema y hash del origen. Un índice viejo se detecta y se reconstruye; nunca responde con datos obsoletos como si fueran frescos.

### Conflictos de Syncthing

7. **`.stignore` excluye los archivos volátiles de Obsidian**: `.obsidian/workspace.json`, `.obsidian/workspace-mobile.json`, `.obsidian/cache`, `.trash/`. Son los que generan conflictos basura en cada sincronización.
8. **VictorIA detecta los archivos `.sync-conflict-*` al arrancar** y se niega a indexar mientras existan. Los muestra en el dashboard como tarea a resolver. Indexarlos devolvería la versión vieja en las búsquedas sin avisar.
9. **Regla de simultaneidad como recomendación, no como bloqueo**: para editar la misma nota en los dos dispositivos, cerrar Obsidian en el PC antes de salir. Si igual ocurre un conflicto, es una resolución manual de segundos.

## Alternativas consideradas

- **Sincronizar también el SQLite del índice.** Descartada: SQLite no está diseñado para replicarse por sincronización de archivos; corrompe la base con escrituras concurrentes. Fue una de las razones por las que la auditoría descartó el motor de sincronización complejo.
- **Un solo dispositivo con autoridad total (sólo el PC).** Descartada: deja al portátil inútil fuera de casa, que es el caso de uso principal del máster.
- **Obsidian Sync (de pago) como capa de sincronización.** Descartada por la regla dura 8 (sin servicios de pago obligatorios). Queda como opción del usuario, nunca como dependencia.
- **Base de datos compartida en red (PostgreSQL, o SQLite sobre un recurso de red).** Descartada: contra la regla de portabilidad y añade un servicio que mantener.

## Consecuencias

**A favor**

- El portátil funciona completo offline, que es el requisito real del máster.
- Las migraciones dejan de ser un problema: el único plano que migra es el operativo, en un solo dispositivo.
- La fuente de verdad sigue siendo el archivo, como exige la regla dura 4.
- Los conflictos de sincronización se detectan en vez de envenenar el índice.

**En contra**

- El portátil paga el coste de reconstruir el índice cuando cambia el esquema. Es minutos, no horas, y sólo ocurre en desarrollo.
- Hay que mantener las reglas de `.stignore` y un detector de conflictos. Coste bajo y acotado.
- El plano operativo (historial de trabajos, logs) no existe en el portátil. Aceptado: el portátil es un cliente de lectura y captura, no un nodo operativo.
