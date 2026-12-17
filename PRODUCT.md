# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

FastAPI + Jinja2 (server-rendered) + `ui/static/tokens.css`, sin framework de frontend. El plan original de la auditoría (React + TypeScript + Vite) queda **aparcado**: seguir con plantillas y migrar a React sólo si un módulo lo justifica. Decisión confirmada por el autor (2026-11). En ambos caminos, `tokens.css` es el contrato: el criterio de aceptación es cambiar acento, tipografía y radio editando sólo ese fichero.

## Users

- **Usuario único: el autor** (Victor). Primer gran proyecto, con vocación de evolucionar durante años en versiones sucesivas.
- Situaciones: PC (`full`) como servidor y almacenamiento principal; portátil (`knowledge-lite`, Knowledge + Study en modo lectura); móvil vía Telegram (principal) y la web que sirve el PC.
- Objetivos personales: aprender construyendo, ahorrar tiempo de estudio y organización, y convertir una idea en un proyecto visible antes de escribir código.

## Product Purpose

VictorIA es un asistente personal **modular, privado y principalmente local** que reúne en un solo sitio: captura de información, segundo cerebro (Obsidian), ayuda de estudio del máster, diseño visual de proyectos, finanzas y mercados, lectura con TTS, y otros módulos que irán llegando. La IA es una **capa opcional** sobre módulos que funcionan sin ella. Éxito de la v1: captura desde Telegram sin duplicados, respuestas de estudio con citas literales verificables, una idea convertida en proyecto con diagrama, dashboard de posiciones sin enviar datos a la nube, backup restaurable en carpeta limpia, y aspecto de UI cambiado editando sólo tokens.

## Positioning

_Ningún asistente vecino puede copiar a la vez_: ejecución local con clasificación de privacidad por llamada (el router falla cerrado y la interfaz muestra qué dato salió y adónde), módulos que funcionan sin IA bajo un core tolerante a fallos, y «literalidad con fuente»: citar la fuente original antes que parafrasear.

## Operating Context

- Vault de Obsidian como almacén de conocimiento (Markdown; estructura en `04_VAULT_OBSIDIAN.md`).
- Telegram como interfaz principal del móvil y canal de captura.
- Arranque por doble clic en `iniciar.bat` (uvicorn en `http://127.0.0.1:8000/`); usuario no técnico para el arranque diario.
- SQLite (WAL, FTS5, sqlite-vec) como única base; Syncthing sólo para ficheros; worker propio con cola en SQLite.
- Router de proveedores de IA intercambiables (`providers.yaml`) con clasificación de privacidad.
- Idioma de la interfaz: español con «vos»; voz neutra y precisa.

## Capabilities and Constraints

- **Core**: BD, trabajos, eventos, ficheros, auth, router de IA, perfiles. El shell no conoce módulos por su nombre: los recorre del registro (ADR 003); si falta un módulo, el dashboard sigue.
- **Módulos**: Capture (Telegram + web), Knowledge (búsqueda híbrida FTS5 + vectores, propuestas con aprobación), Study («NotebookLM local» con citas literales), Project Designer, Finance, Markets (dashboard + análisis/TradingAgents **desbloqueado** por Q14 el 2026-11-24: el usuario autoriza que los datos de cartera salgan a proveedores de IA), Reader + TTS (Kokoro, Apache-2.0, decidido sobre Piper por su cambio a GPL-3.0), Fitness (integración CSV/ZIP con GymMane), Consumo de API (Hermes + VictorIA), Assistant.
- **Fuera de alcance (por ahora)**: multiusuario, microservicios, ejecución automática de operaciones, app nativa móvil, WhatsApp.
- Seguridad: el guardia rechaza POST de otro origen y de un Host desconocido; el bot de Telegram está cerrado a listas blancas.
- **Decisiones abiertas**: `docs/DECISIONES_ABIERTAS.md` (Q14 privacy de F5, bloqueante; Q15 texto del Reader). Grabar la decisión, no inventarla.

## Brand Commitments

- Guía de UI estilo Apple (`03_UI_ESTILO_APPLE.md`): claridad, deferencia, profundidad sutil, consistencia. Un solo acento (azul del sistema), sin gradientes morados, sin glassmorphism, sin emojis como iconos.
- Lista anti-slop y comprobación rápida de escritura (adaptadas de `stop-slop`, MIT): sin muletillas, sin adverbios, voz activa, sin guiones largos, etiquetas con verbo, errores sin culpar.
- La clasificación de privacidad y el registro de llamadas externas son parte de la interfaz, no del backend.
- Sistema de diseño documentado en `design/system.md` + `design/system.html`; los valores los manda `ui/static/tokens.css`.

## Evidence on Hand

- Auditoría consolidada: `auditoria/VictorIA_Auditoria_consolidada_2026-11-03.md`.
- Experimento UI1: `docs/experimentos/UI1-tokens.md` (valida el criterio de aceptación de tokens; fijó el contraste de los semánticos).
- Capturas del sistema y briefs de diseño: `design/brief-ciego-app.md`, `design/Old/`, `design/cartera-auditoria/`, `design/auditoria-general/`, `capturas/`.
- Bitácora de decisiones con sus fundamentos: `docs/BITACORA.md` (533 tests en verde al último apunte).
- No hay testimonios, usuarios externos ni métricas de uso: no fabricarlos; el usuario es el autor.

## Product Principles

1. **La privacidad es de la interfaz**: toda pantalla que usa IA dice qué dato salió y adónde.
2. **Falla con gracia y aislado**: la falta de un módulo o de red no rompe el resto; el estado viejo se declara como tal, nunca se disfraza de fresco.
3. **Literalidad con fuente**: citar antes que parafrasear; simplificar sólo a petición.
4. **El aspecto vive en un fichero**: cambiar el look es cambiar tokens, no rehacer pantallas.
5. **Reutilizar antes de reinventar**, con evaluación documentada; reutiliza lo que el proyecto ya decidió antes de investigar afuera.

## Accessibility & Inclusion

Contraste AA mínimo en todo par texto/fondo (los semánticos con texto oscuro, nunca blanco); foco visible (`outline` 2 px + offset); navegación por teclado; zona activa mínima 44×44 px; texto al 200 % y ancho de 320 px; claro/oscuro según `prefers-color-scheme`; `prefers-reduced-motion` desactiva transiciones; soporte de `forced-colors`; fallback opaco donde falte `backdrop-filter`; el estado nunca se comunica sólo por color. Base de trabajo: la checklist de revisión de UI de `03_UI_ESTILO_APPLE.md` §10.
