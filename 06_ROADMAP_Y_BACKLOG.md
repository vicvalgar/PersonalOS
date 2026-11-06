# VictorIA · Roadmap y backlog

Versión 1.0 · 6-nov-2026 · Estimaciones para ~8–10 h/semana (**[I]**, revisar con datos reales).

## 1. Orden de fases

Se ofrecen dos opciones. **Pendiente de aprobación del usuario.**

### Opción A · Auditoría original
F0 → F1 (Core + Telegram + captura + backups) → F2 (Finance) → F3 (Knowledge) → …

### Opción B · Propuesta de la adenda **[R]**
Prioriza lo que da valor diario (máster) y lo que enseña (diseñar proyectos):

| Fase | Contenido | Hito demostrable |
| --- | --- | --- |
| **F0** · 1–2 sem | Repo, ADR 001, entorno, experimentos T1, T2 (en segundo plano), L1, M1, P1, S1, UI1, D1 | Informe de experimentos y decisiones cerradas |
| **F1** · 3–5 sem | Core, **sistema de tokens de UI**, **router de proveedores**, Telegram + captura, backups + simulacro | Auditoría, hito de salida de la Fase 1 de la auditoría |
| **F2** · 3–4 sem | **Knowledge + Study** sobre el vault del máster | Pregunta a una asignatura con citas literales verificables |
| **F3** · 2–3 sem | **Project Designer** (piloto: búsqueda de prácticas) | Idea → diagrama renderizado → paquete de proyecto |
| **F4** · 3–4 sem | **Finance** personal + **Markets: dashboard** | Posiciones visibles y gastos registrados |
| **F5** · 2 sem | **TradingAgents** aislado | Un informe generado con coste medido |
| **F6+** | Reader + TTS, Fitness, resto | — |

El MVP de la auditoría (Core + Telegram + captura + Finance) sigue siendo válido; la Opción B solo adelanta Study y Designer y retrasa Finance.

## 2. Fase 0 · tareas iniciales (el agente las empieza sin esperar decisiones)

1. Crear el repo con la estructura de la auditoría 3.4, `docs/`, `docs/adr/`, `docs/repos/`.
2. Plantillas: ADR, ficha de repo, bitácora, decisiones abiertas.
3. ADR 001: «PC como autoridad; Knowledge siempre local en el portátil».
4. ADR 002: «Router de IA con clasificación de datos».
5. Entorno: Python con gestor de entornos, Node, Git; `.gitignore` y `.env.example`.
6. Ejecutar experimentos sin dependencia del usuario: T1, L1, M1, UI1, D1. Arrancar T2.
7. Entregar `docs/AUDITORIA_AGENTE.md` y `docs/DECISIONES_ABIERTAS.md`.

## 3. Backlog por módulo (resumen)

**Core**: BD SQLite + migraciones, cola de trabajos, bus de eventos, auth y lista blanca, perfiles `full` y `knowledge-lite`, router de IA, registro `tool_call_log`, backups.
**UI**: tokens, shell (barra lateral/pestañas), componentes base, estados vacíos y de error, modo claro/oscuro.
**Capture**: adaptador Telegram (`inbox_update`), enlaces y PDF en cuarentena, extracción.
**Knowledge**: indexador del vault, FTS5 + vectores, citas, propuestas con aprobación, exclusiones.
**Study**: cuadernos por asignatura, ingestión de PDF/EPUB/diapositivas, preguntas con cita, resumen/glosario/test/tarjetas como propuesta, «explícamelo más fácil» a petición.
**Project Designer**: plantillas, generador de brief y diagramas Mermaid, versiones en Git, creación de `Proyectos/<slug>/`.
**Finance**: modelo de dinero de la auditoría 3.6, reparto de gastos, presupuesto.
**Markets**: modelo de posiciones, importación, dashboard; luego ejecución de TradingAgents.

## 4. Definición de hito
Cada fase termina con: demo reproducible, backup restaurable, ADR actualizados, bitácora al día y la lista de decisiones abiertas revisada.

## 5. Decisiones abiertas actuales
Ver `02_ADENDA_v2.md` sección I y las decisiones abiertas de la auditoría (sección 15).
