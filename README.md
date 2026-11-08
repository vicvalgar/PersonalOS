# VictorIA · Carpeta del proyecto

Versión del paquete: 1.0 · 6 de noviembre de 2026

Este paquete define VictorIA y le dice al agente cómo trabajar. Está pensado para dejarlo en la carpeta del proyecto.

## Contenido y orden de lectura

| Orden | Fichero | Para qué |
| --- | --- | --- |
| 1 | `00_INSTRUCCIONES_AGENTE.md` | Cómo debe trabajar el agente. **Empieza auditando, luego construye.** Copiable como `AGENTS.md` o `CLAUDE.md` según la herramienta |
| 2 | `01_DEFINICION_PROYECTO.md` | Qué es VictorIA, para quién, módulos, alcance |
| 3 | `02_ADENDA_v2.md` | Cambios y decisiones nuevas sobre la auditoría. **Si difiere de la auditoría, manda la adenda** |
| 4 | `auditoria/VictorIA_Auditoria_consolidada_2026-11-03.md` | La auditoría revisada (base técnica) |
| 5 | `03_UI_ESTILO_APPLE.md` | Guía de diseño de la interfaz |
| 6 | `04_VAULT_OBSIDIAN.md` | Estructura real del vault y convenciones |
| 7 | `05_EVALUACION_REPOS.md` | Repos de GitHub candidatos y su encaje |
| 8 | `06_ROADMAP_Y_BACKLOG.md` | Fases, experimentos y primeras tareas |

## Etiquetas de evidencia (heredadas de la auditoría)

**[V]** verificado · **[C]** dato de terceros · **[I]** inferencia · **[P]** conocimiento previo sin re-verificar · **[R]** recomendación · **[U]** dicho por el usuario

## Qué hacer con este paquete

1. Abrir la carpeta con el agente y pedirle que lea `00_INSTRUCCIONES_AGENTE.md`.
2. Dejar que genere `docs/AUDITORIA_AGENTE.md` y responder a sus preguntas.
3. Cuando se cierren las decisiones, el agente empieza la Fase 0.

## Arrancar la app

Doble clic en **`iniciar.bat`**. Levanta el servidor en `http://127.0.0.1:8000/` y abre el navegador solo.

- Si ya estaba corriendo, no arranca una segunda: sólo abre la pestaña.
- Para parar, cerrá la ventana negra o pulsá `Ctrl+C`.
- Si el puerto 8000 choca con otra cosa, cambiá `PUERTO` al principio de `iniciar.bat`.
- Si el servidor no arranca, la ventana queda abierta con el error a la vista.

Para que quede a mano: clic derecho en `iniciar.bat` → *Enviar a* → *Escritorio (crear acceso directo)*.
