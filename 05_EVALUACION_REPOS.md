# VictorIA · Evaluación de repos de GitHub

Versión 1.0 · 6-nov-2026

Regla: **reutilizar antes de reinventar**, pero cada repo pasa por una ficha antes de integrarse. Los datos de abajo vienen de búsquedas del 6-nov-2026 y de fichas de terceros: son **[C]** hasta que el agente los verifique en el repositorio.

## Ficha estándar (copiar en `docs/repos/<nombre>.md`)
Licencia · última actividad y versión · lenguaje y dependencias · cómo se integra (librería, servicio, plugin, inspiración) · coste (tokens, VRAM, disco) · riesgos · decisión (adoptar, adaptar, inspiración, descartar) · experimento realizado.

## 1. Candidatos del usuario

| Repo | Qué es **[C]** | Encaje | Estado |
| --- | --- | --- | --- |
| **TauricResearch/TradingAgents** | Marco multiagente de trading con LLM (Python, LangGraph, Apache-2.0). Varios proveedores, incluidos DeepSeek, GLM, OpenRouter, Google y Ollama. Registro de decisiones. «Para investigación» | Módulo **Markets**, fase 2, **aislado**. Ver adenda F | A evaluar con M3 |
| **Egonex-AI/Understand-Anything** | Plugin MIT que crea grafos de conocimiento de bases de código para agentes de programación; admite también wikis Markdown | Grafo del vault y comprensión de repos. **No** es el motor de Study. Ver adenda D | A evaluar con U1 |

## 2. Candidatos para Study («NotebookLM local»)

| Repo | Qué es **[C]** | Encaje |
| --- | --- | --- |
| **lfnovo/open-notebook** | Alternativa autoalojada a NotebookLM (MIT). Python + Next.js, SurrealDB, LangChain, API REST, podcasts, compatible con Ollama y con proveedores incluido Mistral. Sus citas se describen como básicas | Prototipo/servicio opcional. Experimento S1 |
| **SurfSense** | Asistente de investigación multifuente con LLM locales | Alternativa a comparar |
| **Open WebUI / AnythingLLM** | Interfaces de RAG autoalojadas | Inspiración o banco de pruebas |
| **Khoj** | Segundo cerebro personal con búsqueda semántica y agentes | Inspiración para Knowledge |

## 3. Heredados de la auditoría (sección 17)
Adoptar: Kokoro-82M, Syncthing (solo ficheros). Cautela: SQLite FTS5 + sqlite-vec. Integrar: OpenReader, plugins de Obsidian con Ollama, wger. Adaptar: harness-wiki. Inspiración: second-brain, local-brain, dync, Spliit, Savr, Yapit, Actual Budget. Evaluar en vez de construir: Ghostfolio (cripto), paperless-ngx, Actual Budget. Descartados: Qdrant, RxDB, PowerSync, ElectricSQL, WhatsApp Cloud API, Obsidian Sync, Expo.

## 4. Para el Project Designer
- **Mermaid** para diagramas como texto **[P]**.
- Plantillas C4 y ADR (la auditoría ya prevé `docs/` con ADR y C4).
- Evaluar un visor de diagramas editable en la UI (p. ej. renderizado de Mermaid en el navegador) en el experimento D1.

## 5. Criterios de decisión comunes
1. Licencia compatible con uso personal y, si fuera, distribución.
2. Mantenimiento reciente y versiones fijadas.
3. Coste de integración menor que construirlo.
4. No rompe los principios (SQLite único, sin Docker obligatorio en el núcleo, privacidad).
5. Reemplazable: se integra detrás de un adaptador.

## 6. Pendiente de verificar
- Licencia, versión y dependencias actuales de cada repo directamente en GitHub.
- Compatibilidad con Windows y con el Python que exijan.
- Cuántos tokens y cuánto tiempo consume una ejecución típica.
