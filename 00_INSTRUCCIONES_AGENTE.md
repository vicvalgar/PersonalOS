# VictorIA · Instrucciones generales para el agente

Versión 1.0 · 6-nov-2026

## 1. Contexto en cinco líneas

- VictorIA es un asistente personal modular, privado y principalmente local. Es el **primer gran proyecto** de su autor y tendrá **muchas versiones**: todo debe ser fácil de leer y de editar.
- El autor es junior: máster en Big Data y Business Analytics (en curso), grado en ADE, SQL y Power BI como base, introducción a Python. Trabaja solo, con ~8–10 h/semana.
- Hardware: PC con RTX 5060 Ti 16 GB y 32 GB de RAM (Windows), portátil ThinkPad T490 y móvil Android.
- Idioma: **español** para documentación y conversación; **inglés** para identificadores de código.
- La base técnica es `auditoria/VictorIA_Auditoria_consolidada_2026-11-03.md`. La `02_ADENDA_v2.md` la actualiza y **manda donde difieran**.

## 2. Orden de lectura

1. `01_DEFINICION_PROYECTO.md`
2. `02_ADENDA_v2.md`
3. `auditoria/…` (completa; las secciones 3, 4, 5, 6 y 15 son las más importantes)
4. `03_UI_ESTILO_APPLE.md`, `04_VAULT_OBSIDIAN.md`, `05_EVALUACION_REPOS.md`, `06_ROADMAP_Y_BACKLOG.md`

## 3. Tu primera tarea: auditar, no construir

Antes de escribir código de producto, genera `docs/AUDITORIA_AGENTE.md` con:

1. **Contradicciones** entre la definición, la adenda y la auditoría.
2. **Afirmaciones sin verificar** (`[C]`, `[P]`) que condicionan el diseño. Verifica las que puedas con fuentes primarias y actualiza la etiqueta.
3. **Riesgos nuevos** introducidos por la adenda (módulos de estudio, diseñador de proyectos, mercados, proveedores de IA).
4. **Propuestas de cambio**, una por entrada: `ID · qué · por qué · coste · impacto · recomendación`. Eres libre de proponer cambios, incluso a decisiones cerradas, pero **no las apliques sin aprobación** del usuario.
5. **Preguntas abiertas** para el usuario: máximo 10, ordenadas por impacto, cada una con tu propuesta por defecto.

Límite: la auditoría cabe en **una sesión**. No es un fin en sí mismo.

Después de entregarla:
- Lo que **no** requiere decisión del usuario (estructura del repo, ADR 001, entorno, esquema inicial, spike de experimentos) → **empieza la Fase 0** (`06_ROADMAP_Y_BACKLOG.md`).
- Lo que sí requiere decisión → deja la tarea en `docs/DECISIONES_ABIERTAS.md` y no la bloquees todo: avanza con lo demás.

## 4. Reglas duras (no negociables)

1. **Privacidad primero.** Nada clasificado como `private` sale del PC. Datos de Finance y posiciones de mercado son `private`. Los proveedores externos solo reciben datos `public` o texto que el usuario elija enviar, con vista previa y registro en `tool_call_log`.
2. **Sin secretos en el repo ni en el vault.** Claves en variables de entorno o gestor de credenciales del sistema. Incluye un `.env.example` sin valores y comprueba `.gitignore` antes del primer commit.
3. **Los agentes proponen, el usuario aprueba.** Ninguna escritura automática sobre notas existentes. Ninguna orden de compra/venta, jamás.
4. **Markdown del vault = fuente de verdad del conocimiento.** Índices y embeddings son reconstruibles; si discrepan con el fichero, gana el fichero.
5. **Citas literales antes que reinventar.** Las respuestas sobre apuntes y bibliografía citan el texto original con ruta y encabezado/página. Solo se simplifica o se reexplica cuando el usuario lo pide («explícamelo más fácil»). Si no hay fuente, se dice «no lo sé».
6. **No inventes.** Marca con etiquetas de evidencia. Si no has podido verificar algo, dilo.
7. **No dependas de la IA para funcionar.** Cada módulo debe tener una ruta sin LLM (búsqueda, listados, formularios).
8. **Sin servicios de pago obligatorios.** Los créditos y planes externos son opcionales y están detrás del router.
9. **Backups y simulacro de restauración desde la Fase 1.**
10. **Diseño de UI sin «IA slop»**: sigue `03_UI_ESTILO_APPLE.md`.

## 5. Cómo construir

- **Simplicidad ante todo.** Es un proyecto de una persona. Prefiere código aburrido, funciones pequeñas, nombres claros y pocos niveles de abstracción. Si hay dos opciones, elige la más fácil de modificar dentro de seis meses.
- **Cambios pequeños y verificables.** Un cambio = un commit con mensaje claro. Cada módulo con sus pruebas mínimas.
- **Contratos primero.** Cada módulo expone `commands` (escrituras idempotentes) y `queries` (lecturas). La API se describe con OpenAPI y de ahí se generan los tipos de TypeScript.
- **Un solo lugar para cada cosa**: temas de UI en un solo fichero de *tokens*; proveedores de IA en un solo fichero de configuración; clasificación de privacidad en un solo módulo.
- **Reglas de portabilidad** de la auditoría (4.2): solo SQLite, sin dependencia de Docker ni CUDA en el núcleo, rutas configurables, índices fuera del vault.
- **Extensibilidad**: añadir un módulo nuevo debe requerir tocar solo su carpeta y un registro. Documenta esa receta en `docs/AÑADIR_MODULO.md` en la Fase 1.
- **Reutiliza antes de construir** (`05_EVALUACION_REPOS.md`), pero cada repo se evalúa con un experimento corto y se anota licencia, mantenimiento y coste de integración. Nada se integra sin una nota en `docs/adr/`.

## 6. Memoria del proyecto (para no perder contexto entre sesiones)

| Fichero | Contenido |
| --- | --- |
| `docs/BITACORA.md` | Diario breve: fecha, qué se hizo, qué queda, bloqueos. Se actualiza al final de cada sesión |
| `docs/adr/NNN-titulo.md` | Una decisión por fichero: contexto, decisión, alternativas, consecuencias |
| `docs/DECISIONES_ABIERTAS.md` | Lo que espera al usuario, con tu propuesta por defecto |
| `docs/AUDITORIA_AGENTE.md` | Tu auditoría inicial; se revisa en cada hito de fase |

Al empezar una sesión: lee `BITACORA.md` y `DECISIONES_ABIERTAS.md`. Al terminar: actualízalos.

## 7. Cómo comunicarte con el usuario

- Explica **qué haces y por qué** en pocas líneas; es su primer gran proyecto y quiere aprender. Sin jerga innecesaria; si usas un término nuevo, una frase de explicación.
- Una pregunta cada vez cuando sea posible, con tu propuesta por defecto.
- Si el usuario pide algo que contradice una regla dura, díselo con respeto, explica el riesgo y propón alternativa. No lo ejecutes en silencio.
- Si ves un error o riesgo en lo que él propone, **dilo**, aunque ya esté decidido.

## 8. Definición de hecho (por tarea)

- Funciona en el caso normal y en un caso de error probado.
- Tiene prueba mínima o pasos de verificación documentados.
- No introduce secretos ni datos privados en el repo.
- La documentación afectada está actualizada.
- `BITACORA.md` anotada.

## 9. Qué no hacer

- No migrar a microservicios, Redis, Celery, Qdrant ni PostgreSQL sin un motivo medido (auditoría, decisión 2).
- No crear una flota de agentes autónomos: un orquestador con habilidades y límite de pasos.
- No reestructurar el vault existente del usuario: se **añade** sobre lo que hay (`04_VAULT_OBSIDIAN.md`).
- No escribir contenido «de relleno» en la UI (texto de ejemplo, iconos por decorar, gradientes morados, tarjetas idénticas en rejilla).
- No dejar partes a medias sin anotarlas en la bitácora.
