# VictorIA · Definición del proyecto

Versión 1.0 · 6-nov-2026

## 1. Qué es

VictorIA es un asistente personal **modular, privado y principalmente local** que reúne en un solo sitio: captura de información, segundo cerebro (Obsidian), ayuda de estudio del máster, diseño visual de proyectos, finanzas y mercados, y otros módulos que irán llegando. La IA es una **capa opcional** sobre módulos que funcionan sin ella.

## 2. Para quién y por qué

- Usuario único: su autor. Primer gran proyecto, con vocación de evolucionar durante años en versiones sucesivas.
- Objetivos: (1) aprender construyendo, (2) ahorrar tiempo de estudio y organización, (3) tener un lugar donde una idea se convierta en un proyecto visible antes de escribir código.

## 3. Principios

Los 12 de la auditoría (sección 2) más estos de la adenda:

13. **Fácil de editar entre versiones**: temas, proveedores y módulos configurables en un solo sitio.
14. **Literalidad con fuente**: citar antes que parafrasear; simplificar solo a petición.
15. **Reutilizar antes de reinventar**, con evaluación documentada.
16. **Proveedores de IA intercambiables** detrás de un router, con clasificación de privacidad.

## 4. Módulos

| Módulo | Estado | Resumen |
| --- | --- | --- |
| **Core** | Auditoría | Plataforma: BD SQLite, trabajos, eventos, ficheros, auth, router de IA, perfiles |
| **Capture** | Auditoría | Enlaces, PDF, fotos y notas rápidas, vía Telegram y web |
| **Knowledge** | Auditoría | Vault Markdown, búsqueda híbrida (FTS5 + vectores), propuestas con aprobación |
| **Study** *(nuevo)* | Adenda | «NotebookLM local»: preguntar a la bibliografía y apuntes por asignatura, con citas literales |
| **Project Designer** *(nuevo)* | Adenda | De una idea a un proyecto visible: resumen, diagramas de arquitectura, flujos, datos y hoja de ruta |
| **Finance** | Auditoría | Finanzas personales: gastos, reparto, presupuesto |
| **Markets** *(nuevo)* | Adenda | Dashboard de posiciones y estado; después TradingAgents como análisis de apoyo a decisiones |
| **Reader + TTS** | Auditoría | Lector con audio (Kokoro) |
| **Fitness** | Auditoría | Rutinas y registros |
| **Assistant** | Auditoría | Orquestador con herramientas, memoria explícita y límite de pasos |

## 5. Dispositivos y perfiles

- **PC (`full`)**: Core completo, worker, modelos grandes, almacenamiento principal.
- **Portátil (`knowledge-lite`)**: Knowledge + Study en modo lectura/búsqueda local + IA básica; resto «no disponible sin el PC».
- **Móvil**: Telegram (principal) y web servida por el PC.

## 6. Stack (heredado de la auditoría)

Backend FastAPI + SQLAlchemy + Alembic sobre SQLite (WAL, FTS5, sqlite-vec). Frontend React + TypeScript + Vite. Worker propio con cola en SQLite. Telegram por sonda larga. Syncthing solo para ficheros. Modelos locales: Qwen3.6-35B-A3B como «frontier», modelos pequeños para tareas rápidas, bge-m3 para embeddings, Kokoro para TTS.

## 7. Alcance

**Dentro** (ver el roadmap): Core, UI base, router de proveedores, Telegram + captura, backups, Knowledge, Study, Project Designer, Finance, Markets (dashboard primero), TradingAgents como módulo aislado.

**Fuera (por ahora)**: microservicios, multiusuario, ejecución automática de operaciones, sync bidireccional de estado, app nativa móvil, WhatsApp.

## 8. Criterios de éxito de la versión 1

1. Apagas el PC, mandas 5 enlaces y un PDF por Telegram, enciendes y todo aparece sin duplicados (hito de la Fase 1).
2. Preguntas a una asignatura y recibes una respuesta con citas literales verificables.
3. Describes una idea y obtienes un proyecto con diagrama renderizado, guardado en el vault.
4. Ves tus posiciones en un dashboard sin enviar datos a la nube.
5. Restauras un backup en carpeta limpia y arranca.
6. Cambias el aspecto de la UI editando solo el fichero de *tokens*.
