# VictorIA · Auditoría del agente

Fecha: 2026-11-06 · Base revisada: paquete 1.0 (`01`, `02`, `auditoria/…`, `03`–`06`) · Alcance: auditoría inicial, sin código de producto.

Estado del paquete en el momento de la auditoría: 581 líneas de documentación, 0 líneas de código, sin repositorio Git inicializado.

---

## 1. Contradicciones

Cada entrada: qué choca, dónde, y cómo queda resuelto.

| ID | Contradicción | Fuentes | Resolución |
| --- | --- | --- | --- |
| **C1** | Lista de proveedores de IA desactualizada en la definición | `01` §6 y auditoría citan Gemini y OpenCode Go; `02` §A amplía a Mistral, DeepSeek y GLM | Manda la adenda. `01` §6 se corrige para no citar proveedores concretos: la lista vive sólo en `providers.yaml` |
| **C2** | Orden de fases: dos opciones abiertas | `06` §1 (Opción A vs Opción B) | **Cerrado**: Opción B, con Finance antes que Project Designer |
| **C3** | Finance solo vs Finance + Markets | `01` §4 lista Finance; `02` §F añade Markets | Manda la adenda. Markets dashboard en F4; TradingAgents queda **fuera del producto** como experimento acotado |
| **C4** | Regla dura 7 («no dependas de la IA para funcionar») vs TradingAgents | `00` §4.7 vs `02` §F | TradingAgents es multi-agente LLM puro: no tiene ruta sin LLM. Sale del producto; ver `R-A3` |
| **C5** | Regla dura 8 («sin servicios de pago obligatorios») vs créditos asumidos | `00` §4.8 vs `02` §B (≈150 $, etiqueta `[C]`) | Los créditos son opcionales. El sistema debe operar con modelos locales + un proveedor gratuito. Ver `V1` |
| **C6** | «Sin Docker en el núcleo» vs S1 (Open Notebook) | `00` §4 y auditoría §3.4 vs `02` §C | Open Notebook se evalúa en entorno aislado, nunca como dependencia del núcleo. Si no corre sin Docker, se descarta. Ver `P-06` |
| **C7** | «PC como autoridad» vs «Knowledge siempre local en el portátil» | `06` §2.3 (ADR 001 propuesto) | Resuelto por **ADR 001**: tres planos de datos, no una autoridad única |
| **C8** | Estimaciones sin unidades | `06` §1 («3–5 sem») | **Cerrado**: se eliminan fechas. Se usan clases de tamaño S/M/L/XL y puertas por demo |
| **C9** | Fase 0 no ejecutable | `06` §2 pide T1, T2, L1, M1, P1, S1, UI1, D1 en 1–2 semanas | **Cerrado**: F0 se parte en F0a (entorno y repo, sin dependencias externas) y F0b (experimentos, uno por sesión) |

---

## 2. Afirmaciones sin verificar que condicionan el diseño

Sólo las que cambian una decisión técnica si resultan falsas.

| ID | Afirmación | Etiqueta | Por qué importa | Acción |
| --- | --- | --- | --- | --- |
| **V1** | Los ≈150 $ de créditos en DeepSeek, GLM y Mistral son usables por API | `[C]` | Si están atados a IDEs propietarios, el router multi-proveedor pierde su razón de ser | Verificar con una llamada real a cada API antes de diseñar el router |
| ~~**V2**~~ | ~~Términos de datos de Mistral, DeepSeek y GLM~~ **Verificado 2026-11-06**: Mistral sirve `zai-glm-5-3-flash` y `deepseek-v4-1-flash-1017` en su propia infraestructura; por defecto los datos se alojan en la UE y los Regional Endpoints fijan la inferencia ahí. Los modelos de terceros se ofrecen «as is» sin garantía | `[V]` | El eje de clasificación es el procesador, no el origen del modelo | Corregido en ADR 002 y `providers.yaml`. Pendiente: revisar subprocesadores en el Trust Center |
| **V3** | Retención de datos del tier gratuito de Google AI Studio / Gemini | `[C]` | Si el tier gratuito entrena con los datos, no puede recibir `internal` | Verificar en la página oficial de términos |
| **V4** | Desborde de VRAM de Qwen3.6-35B-A3B en 16 GB | `[P]` | Decide si el modelo grande es viable en el PC o hay que bajar de tamaño | Medir con una corrida real, no con benchmarks de terceros |
| **V5** | Límites de Telegram (20 MB bot API vs 2000 MB local) y precios de WhatsApp | `[C]` | Afecta al adaptador de captura y a la cuarentena de PDF | Verificar antes de implementar Capture |
| **V6** | Estado de la app Android de Syncthing (descontinuada dic-2024, forks comunitarios) | `[C]` | Decide la historia móvil: si no hay cliente fiable, el móvil va por Telegram | Verificar; propuesta por defecto en `Q6` |

---

## 3. Riesgos nuevos introducidos por la adenda

| ID | Riesgo | Detalle | Mitigación |
| --- | --- | --- | --- |
| **R-A1** | Créditos no usables por API | Los créditos pueden estar atados a un IDE propietario | `V1`. El router no depende de ellos |
| **R-A2** | Fuga de datos a proveedores externos | Un clasificador mal etiquetado envía datos privados afuera | **ADR 002**: fallo cerrado + suite de fuga como primer artefacto de F1 |
| **R-A3** | Coste descontrolado de TradingAgents | Bucles multi-agente consumen tokens rápido | Fuera del producto. Si se prueba: entorno aislado, presupuesto duro por corrida, salida a informe |
| **R-A4** | Contención de VRAM | Modelo grande + embeddings + ingestión + TTS a la vez en 16 GB | Un solo modelo cargado por vez; cola de trabajos serializa el uso del modelo |
| **R-A5** | Desborde de alcance | Study, Designer, Markets y Fitness añadidos a un proyecto de una persona | **ADR 003**: módulos enchufables; el dashboard es usable con dos módulos |
| **R-A6** | Riesgo financiero por consejo generado | Un LLM opinando sobre posiciones reales | Ninguna orden automática, jamás (`00` §4.3). Markets es sólo lectura |
| **R-A7** | Volatilidad de repos de terceros | TradingAgents, Open Notebook, Understand-Anything cambian rápido | Cada integración pasa por ficha en `docs/repos/` con licencia y coste de mantenimiento |
| **R-A8** | Divergencia silenciosa del vault | Syncthing no fusiona: dos ediciones de la misma nota generan `.sync-conflict-*` | **ADR 001**: `.stignore` para archivos volátiles + detección y bloqueo de indexación |
| **R-A9** | Calidad de recuperación no medida | Sin set de evaluación, Study puede alucinar y parecer convincente | **ADR 004**: 20 preguntas con cita esperada, versionadas en el repo |

---

## 4. Propuestas de cambio

Formato: `ID · qué · por qué · coste · impacto · recomendación`.

**P-01 · Eliminar fechas y horas del roadmap** · Las estimaciones de `06` §1 no tienen unidades y se leen con un factor de diferencia de 4–5 · Coste: 1 h · Impacto: alto, todas las decisiones de alcance cuelgan de ahí · **Recomendado**: sustituir por clases S/M/L/XL y puertas por demo.

**P-02 · Partir la Fase 0 en F0a y F0b** · F0 pide ~10 experimentos en 1–2 semanas, no entra · Coste: 1 h de edición · Impacto: alto, desbloquea el arranque · **Recomendado**: F0a = repo, entorno, ADR, plantillas (sin dependencias externas). F0b = un experimento por sesión, con informe de una página.

**P-03 · Sacar TradingAgents del producto** · No tiene ruta sin LLM (regla 7), coste variable, repo volátil, riesgo financiero · Coste: 0 · Impacto: alto · **Recomendado**: experimento aislado con presupuesto duro. Si no convence, se borra la carpeta.

**P-04 · Invertir F3 y F4** · Designer genera diagramas Mermaid (bajo riesgo si falta); Finance toca dinero y reparto (alto riesgo si está mal) · Coste: 0 · Impacto: alto · **Recomendado**: Finance en F3, Designer en F4.

**P-05 · El dashboard es la espina, no un módulo** · El destino es «todo integrado»; sin contrato de módulo enchufable, un proyecto de una persona no llega · Coste: diseño inicial, ahorra meses · Impacto: muy alto · **Recomendado**: **ADR 003**.

**P-06 · Open Notebook sólo si corre sin Docker** · Arrastra SurrealDB y Docker, contra la regla del núcleo · Coste: 2 h de prueba · Impacto: medio · **Recomendado**: probar en entorno aislado. Si exige Docker, descartar y hacer ingestión propia sobre FTS5 + vectores.

**P-07 · Clasificar por procesador, no por origen del modelo** · Un modelo chino servido en la UE no envía datos a China; el eje correcto es quién procesa · Coste: 0 · Impacto: alto, desbloquea modelos baratos para `internal` · **Recomendado**: `internal` → Mistral con `endpoint: eu`; agregadores y proveedores fuera de la UE → `public`. Ver **ADR 002** (corrección del 2026-11-06).

**P-08 · Suite de tests de clasificación como primer artefacto de F1** · El clasificador es un control de seguridad, no una preferencia · Coste: 1 sesión · Impacto: muy alto · **Recomendado**: **ADR 002** y **ADR 004**.

**P-09 · Set de evaluación de recuperación (20 preguntas con cita esperada)** · Sin él no hay forma de saber si Study funciona · Coste: 2 h · Impacto: alto · **Recomendado**: **ADR 004**.

**P-10 · El portátil no migra: reconstruye** · Elimina el problema de migraciones entre dos SQLite independientes en vez de resolverlo · Coste: 0 · Impacto: alto · **Recomendado**: **ADR 001**.

**P-11 · Regla 7 verificable: cada módulo renderiza con el modelo desactivado** · Hoy es una promesa en un documento · Coste: bajo · Impacto: medio · **Recomendado**: **ADR 004**.

**P-12 · Añadir estrategia de licencias** · Se integran repos con licencias distintas (MIT, Apache-2.0, GPL, AGPL) en un monolito propio · Coste: 1 h · Impacto: medio, pero caro de arreglar tarde · **Recomendado**: campo obligatorio de licencia en la ficha de cada repo; nada AGPL dentro del backend.

---

## 5. Preguntas abiertas para el usuario

Ordenadas por impacto. Cada una con propuesta por defecto, para poder avanzar sin bloquear.

| ID | Pregunta | Propuesta por defecto |
| --- | --- | --- |
| ~~**Q1**~~ | ~~¿Cuál es el vault general y cuál el del máster, y dónde vive cada uno?~~ **Resuelta 2026-11-06**: `master` en `~/Documents/OBSIDIAN PORTATIL`, `general` en `~/Documents/OBSIDIAN CEREBRO`, los dos sincronizados | **ADR 005** |
| **Q2** | ¿De dónde salen las posiciones de Markets: CSV manual o API de Kraken de sólo lectura? | CSV manual primero; API después, si el CSV se queda corto |
| **Q3** | ¿La bibliografía del máster es `internal` o `private`? | `private`. Ante la duda, cerrado |
| **Q4** | ¿Qué proveedor recibe datos `internal`? | Mistral. DeepSeek sólo `public` |
| **Q5** | ¿Study se construye sobre Open Notebook o sobre ingestión propia? | Probar Open Notebook sin Docker. Si exige Docker, ingestión propia sobre FTS5 + vectores |
| **Q6** | ¿El móvil usa Syncthing (fork comunitario) o sólo Telegram? | Sólo Telegram. Menos piezas móviles que mantener |
| **Q7** | ¿TTS Kokoro en el portátil o sólo en el PC? | Sólo en el PC. El T490 no tiene margen para modelo grande + TTS |
| **Q8** | ¿Fitness entra en el roadmap o se corta? | F6+, después de que el dashboard sea usable a diario |
| **Q9** | ¿Licencia del repositorio? | Repo privado; licencia a decidir cuando haya código que compartir |
| **Q10** | ¿Idioma de la interfaz? | Español en la UI y la documentación; inglés en identificadores y código |

---

## 6. Gaps del paquete

Lo que un proyecto de este tipo necesita y la documentación no menciona en absoluto.

- **Testing**: no hay estrategia. Cubierto por **ADR 004**.
- **CI**: no se menciona. Propuesta: un solo workflow que corre lint, tipos y tests en cada push. Se decide en F1.
- **Migraciones multi-dispositivo**: cubierto por **ADR 001** (el portátil reconstruye).
- **Licencias y compliance**: ver `P-12`.
- **Historia móvil offline**: ver `Q6`.
- **Evaluación de recuperación**: ver `P-09` y **ADR 004**.
- **Observabilidad**: hay `tool_call_log`, pero no hay métricas de latencia, coste por módulo ni errores. Propuesta: tabla `job_run` con duración, coste y resultado. Se decide en F1.
- **Accesibilidad y teclado en la UI**: `03` cubre estética, no navegación por teclado ni contraste. Se decide en F1.

---

## 7. Veredicto

El paquete es sólido como especificación y correcto en sus reglas duras. Su riesgo principal no es técnico: es que la documentación sustituya al producto. Las nueve contradicciones quedan cerradas arriba, los nueve riesgos nuevos tienen mitigación, y las diez preguntas abiertas tienen propuesta por defecto para no bloquear el arranque.

Siguiente paso: F0a — repositorio, entorno, plantillas y los ADR 001–004. Sin dependencias externas.
