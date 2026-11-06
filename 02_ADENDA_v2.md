# VictorIA · Adenda v2 a la auditoría consolidada

6-nov-2026 · **Donde difiera de la auditoría del 3-nov-2026, manda esta adenda.** Sin código.

Etiquetas: **[V]** verificado · **[C]** terceros · **[I]** inferencia · **[P]** sin re-verificar · **[R]** recomendación · **[U]** dicho por el usuario.

## A. Qué cambia respecto a la auditoría

| Auditoría | Adenda | Motivo |
| --- | --- | --- |
| Proveedores externos: Gemini y OpenCode Go | **Router multiproveedor**: local + Gemini, Groq, OpenRouter + **Mistral, DeepSeek, GLM** | El usuario dispone de una API de Mistral y de ~150 $ de créditos con DeepSeek, GLM y Mistral **[U]** |
| Módulos sin «Study» | **Módulo Study** (NotebookLM local) | Máster en curso; es el uso diario más valioso |
| Sin diseñador de proyectos | **Módulo Project Designer** | Ver un proyecto de forma gráfica antes de construirlo **[U]** |
| Finance personal solamente | **Módulo Markets** + TradingAgents aislado | Dashboard primero, luego agentes **[U]** |
| UI sin definir | **Estilo Apple**, guiado por tokens | `03_UI_ESTILO_APPLE.md` |
| MVP = Core + Telegram + captura + Finance | **Propuesta de reorden** (ver `06`, pendiente de aprobación) | El estudio y el diseñador aportan valor antes que Finance |

## B. Router de IA multiproveedor

### Reglas
1. **Una sola interfaz** compatible con el estándar de chat de OpenAI (casi todos los proveedores la ofrecen **[P]**) y un fichero de configuración `providers.yaml` con: proveedor, URL base, modelo, carril, clasificación máxima de datos permitida, límite de gasto y orden de respaldo.
2. **Clasificación de datos**: `private` (solo local), `internal` (local por defecto; externo con confirmación y vista previa), `public` (cualquier proveedor).
3. **Carriles**: `frontier-local`, `fast-local`, `embed-local`, `external-public` (Mistral, Gemini, Groq, OpenRouter, DeepSeek, GLM).
4. **Presupuesto y cortafuegos**: contador de tokens/coste por proveedor, límite mensual y desactivación automática al llegar. Registro en `tool_call_log`.
5. **Claves** en variables de entorno o gestor del sistema; nunca en vault ni repo.
6. **Respaldo**: si un proveedor gratuito falla o se limita, pasar al siguiente de la lista; si ninguno sirve para la clasificación, **fallar con mensaje claro**, no degradar la privacidad.

### Pendiente de verificar (experimento P1)
- Los ~150 $ de créditos: **¿se pueden usar por API desde VictorIA o solo dentro de la herramienta donde se obtuvieron?** Muchos planes de «vibe coding» limitan el uso a su propio entorno **[I]**. Hasta comprobarlo, tratarlos como no disponibles para el router.
- Condiciones de datos de Mistral, DeepSeek y GLM (uso para entrenamiento, ubicación, retención). **No verificadas.** Mientras tanto, solo clasificación `public`.
- Disponibilidad y límites actuales de cada plan gratuito.

## C. Módulo Study («NotebookLM local»)

### Qué debe hacer
1. Un «cuaderno» por asignatura (las 8 carpetas que se ven en `Asignaturas/`), más uno para el TFM.
2. Ingestar PDF, EPUB, diapositivas y notas; **conservar el original** y su ruta.
3. Responder con **citas literales** (fragmento + documento + página o encabezado). Sin fuente: «no lo sé».
4. Funciones de estudio sobre las fuentes: resumen por tema, glosario, preguntas de test, tarjetas de repaso (generadas como propuesta, aprobadas antes de guardarlas).
5. Modo «explícamelo más fácil» **solo a petición**, mostrando la cita original al lado.
6. Audio opcional con Kokoro (más adelante).
7. Funciona sin IA para buscar (FTS5); con IA para responder.

### Opciones de implementación (el agente decide tras el experimento S1)

| Opción | Cómo | A favor | En contra |
| --- | --- | --- | --- |
| **S-A. Módulo nativo** | Sobre el RAG de Knowledge (FTS5 + sqlite-vec) con una vista «cuaderno» | Un solo motor de datos, coherente con la auditoría, UI propia, citas controladas | Más trabajo propio |
| **S-B. Integrar Open Notebook** | Servicio aparte con Docker y SurrealDB; VictorIA lo consume por su API REST | Casi todo hecho; podcast; muchos proveedores | Rompe «SQLite único», exige Docker, dos modelos de datos; el propio proyecto reconoce que sus citas son básicas **[C]** |
| **S-C. Híbrida** | Open Notebook como prototipo para aprender qué funciona; después módulo nativo | Rápido para decidir qué importa | Doble esfuerzo inicial |

**Recomendación [R]: S-C**, con un experimento S1 de 1–2 días. Criterios de decisión: calidad de las citas, ocupación de VRAM junto al frontier, esfuerzo de mantenimiento y coherencia con la auditoría.

### Portátil (T490)
Con el PC apagado, Study ofrece búsqueda léxica local sobre los apuntes; las respuestas con IA solo con un modelo pequeño local o con la regla de la auditoría (5.6) y clasificación permitida.

### Clasificación por defecto de la bibliografía
Propuesta: `internal` (local por defecto). Decisión del usuario pendiente.

## D. Understand-Anything: qué es y dónde encaja

Hallazgos **[C]**: es un proyecto de código abierto con licencia MIT que convierte una base de código en un grafo de conocimiento interactivo mediante un *plugin* para agentes de programación (Claude Code, Codex, Copilot, OpenCode, Gemini CLI, entre otros). Incluye comandos de preguntas, impacto de cambios y explicación de ficheros, y una opción para analizar un «wiki de LLM» (notas Markdown) y obtener un grafo con agrupación por comunidades.

**Encaje [I]:**
- **No es un motor de estudio sobre PDF**. No sustituye a Study.
- **Sí encaja** como: (1) vista de grafo del vault Markdown; (2) herramienta para entender repos ajenos que se evalúen (p. ej. TradingAgents) dentro del flujo del Project Designer; (3) inspiración del enfoque «explicar en contexto» que el usuario quiere solo a petición.
- **Siguiente paso**: experimento U1 (probar su análisis del vault y de un repo; medir coste en tokens y utilidad). No se integra hasta entonces.

## E. Módulo Project Designer

### Objetivo
Convertir una idea en algo **visible** antes de programarla. Piloto: el proyecto de búsqueda de prácticas/empleo.

### Flujo
1. **Idea** (nota en `Prácticas/Ideas/` o en la carpeta de proyectos) con frontmatter mínimo.
2. **Resumen del proyecto** generado como propuesta: problema, usuario, alcance, no-alcance, riesgos.
3. **Diagramas como texto** (Mermaid): contexto y contenedores (C4), flujo de procesos, modelo de datos, hoja de ruta. El texto es la fuente; se renderiza en la UI y en Obsidian **[P]**.
4. **Iterar**: el usuario edita el texto o pide cambios; cada versión queda en Git.
5. **Aprobar** → se crea un `proyecto-<slug>/` con resumen, diagramas, ADR iniciales y backlog.
6. Opcional: pasar al agente de código con el paquete listo (como este mismo paquete).

### Reglas
- Los diagramas **no son imágenes generadas por IA**, sino texto editable y versionado.
- La IA propone; el usuario aprueba y edita.
- Plantillas reutilizables: *brief*, C4, flujo, ER, roadmap, ADR.
- Soporta «inspiración»: guardar una idea de un repo o artículo y comparar su arquitectura con la propia.

## F. Módulo Markets y TradingAgents

### Fase 1: dashboard (sin IA)
- Posiciones y estado actuales, valor, distribución, evolución.
- **Fuente de datos por decidir**: importación CSV/manual o conector de exchange (la auditoría ya prevé un adaptador de Kraken). Pregunta abierta para el usuario.
- Datos `private`. Solo lectura. Sin claves con permiso de operar: si se conecta un exchange, claves **de solo lectura**.

### Fase 2: TradingAgents, aislado
Hallazgos **[C]**: marco de código abierto en Python, licencia Apache-2.0, construido con LangGraph, con equipos de analistas, investigadores alcistas y bajistas, operador, gestión de riesgo y gestor de cartera; admite varios proveedores (incluidos DeepSeek, GLM, OpenRouter, Google y modelos locales por Ollama); guarda un registro de decisiones; sus autores lo describen como herramienta de investigación, no asesoramiento financiero; hace muchas llamadas a la API, por lo que el coste en tokens importa. Una ficha de terceros indica versión 0.3.1 de julio de 2026 **[C]**.

Diseño propuesto **[R]**:
1. **Entorno Python propio** (venv) y proceso lanzado por el worker; no se mezcla con el Core.
2. **Entrada mínima**: ticker y fecha. **Las posiciones del usuario no se envían** al marco ni al LLM.
3. **Salida**: informe Markdown + decisión sugerida, guardados en el vault (`Mercados/Informes/`) y enlazados desde el dashboard.
4. **El usuario decide.** Nunca se ejecutan órdenes. Aviso visible: «investigación, no asesoramiento».
5. **Coste**: límite de tokens por ejecución y por mes; empezar con profundidad baja y modelos baratos; medir antes de ampliar.
6. **Proveedor**: datos de mercado públicos → `public`, puede usar el carril externo.
7. Antes de integrar: experimento M3 (una ejecución real con un ticker, coste, calidad, dependencias, compatibilidad con Windows y la versión de Python que exija).

### Nota de cautela
La salida de agentes de LLM sobre mercados no garantiza resultados y puede ser errónea. No es asesoramiento financiero ni lo sustituye.

## G. Nuevos experimentos

| ID | Qué se prueba | Coste | Criterio |
| --- | --- | --- | --- |
| **P1** | Uso por API de los créditos; condiciones de datos de Mistral/DeepSeek/GLM | 1–2 h | Saber qué clasificación admite cada uno |
| **S1** | Open Notebook con 1 asignatura (PDF) y Ollama; comparar con un RAG mínimo propio | 1–2 d | Decidir S-A, S-B o S-C |
| **U1** | Understand-Anything sobre el vault y sobre un repo | 0,5 d | Utilidad real y coste en tokens |
| **M3** | Una ejecución real de TradingAgents con modelo barato | 0,5 d | Coste, calidad, dependencias |
| **D1** | Project Designer: de una idea a diagrama Mermaid renderizado en UI y Obsidian | 1 d | Flujo completo en una tarde |
| **UI1** | Prototipo de la pantalla base con tokens estilo Apple en claro y oscuro | 1 d | Se cambia el aspecto editando un fichero |

## H. Nuevos riesgos

| ID | Riesgo | Mitigación |
| --- | --- | --- |
| R-A1 | Créditos no utilizables por API | P1 antes de depender de ellos |
| R-A2 | Fuga de datos privados a un proveedor externo | Clasificación obligatoria en el router, vista previa y registro |
| R-A3 | Coste de tokens de TradingAgents | Límites por ejecución y mes |
| R-A4 | Sobrecarga de VRAM (frontier + embeddings + Study + TTS) | Carriles de GPU, experimento M2 |
| R-A5 | Alcance excesivo para ~8–10 h/semana | Fases pequeñas, hito demostrable por fase, reorden propuesto |
| R-A6 | Decisión financiera tomada por una salida errónea de LLM | El usuario decide; sin órdenes automáticas; aviso visible |
| R-A7 | Dependencia de repos de terceros que cambian rápido | Fijar versiones, aislar en adaptadores, ADR por integración |

## I. Preguntas abiertas para el usuario

1. ¿De dónde salen tus posiciones (manual, CSV, exchange)?
2. ¿Qué plataforma te dio los créditos y permiten uso por API?
3. ¿Clasificación de la bibliografía: `internal` o `private`?
4. ¿Apruebas el reorden de fases propuesto en `06`?
5. ¿Cuál de tus dos vaults es el «segundo cerebro» y cuál el del máster? (Las capturas de pantalla corresponden al del máster.)
