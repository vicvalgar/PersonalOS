# Panel de opciones: apariencia y modelos

Estado: **abierta** (2026-11-10). Dirección visual aprobada: `design/opciones/03-vista-previa.html`. Se parte en dos slices porque no son lo mismo: un color no sale del equipo y un modelo sí.

Hoy la app **no tiene ninguna preferencia de usuario**: el tema sigue a `prefers-color-scheme` y no se puede elegir, y el acento está fijo en el token. No hay tabla ni fichero de ajustes.

## Specs

**S1 — Una pantalla de opciones.** «Quizás sería conveniente un botón de opciones donde poder configurar el tema (que use distintos colores), modelos a usar de LLM como el MoE que tengo en local etc.» (el usuario, 2026-11-10). Una pantalla accesible desde la navegación, con las secciones de apariencia y de modelos.

**S2 — El tema se elige y persiste.** Claro, oscuro o sistema. La elección sobrevive a recargar y a cambiar de pantalla: es una preferencia de servidor, no un estado del navegador.

**S3 — El acento se elige entre presets medidos.** Cada preset trae **su** color de texto encima, porque el que pasa AA depende del color de fondo. Un preset que no pase AA no entra. El valor por defecto sigue siendo el azul actual.

**S4 — Cero JavaScript.** La app es cero-JS en las pantallas. Elegir una opción es un `POST` que guarda y redirige; el servidor pinta el resultado.

**S5 — El modelo se elige por clave lógica.** `grande` y `chico`, cada una con su proveedor. La pantalla dice cuál es local y cuál externo, y avisa de que los datos `private` sólo pueden ir a un procesador local. **Slice 2**: cambia qué sale del equipo, así que no se mezcla con los colores.

## Presets medidos

Contraste con el texto que se apoya encima. AA pide 4,5:1.

| Preset | Claro | Texto | Oscuro | Texto |
| --- | --- | --- | --- | --- |
| Azul (actual) | `#007AFF` | negro 5,23 | `#0A84FF` | negro 5,76 |
| Azul | `#2563EB` | blanco 5,17 | `#60A5FA` | negro 8,26 |
| Índigo | `#4F46E5` | blanco 6,29 | `#818CF8` | negro 7,04 |
| Violeta | `#7C3AED` | blanco 5,70 | `#A78BFA` | negro 7,72 |
| Rosa | `#E11D48` | blanco 4,70 | `#FB7185` | negro 7,80 |
| Verde | `#15803D` | blanco 5,02 | `#4ADE80` | negro 12,05 |
| Ámbar | `#B45309` | blanco 5,02 | `#FBBF24` | negro 12,58 |
| Grafito | `#475569` | blanco 7,58 | `#94A3B8` | negro 8,19 |

Salen de medir 20 colores de Tailwind: sólo 11 pasan AA en los dos temas. Los naranjas, verdes y cianes de la escala 600 no llegan con texto blanco; bajan a la 700 y entonces sí.

## Tasks

- **T1 · S1, S2, S4 · —** Almacén de preferencias: tabla `preferencias` (clave, valor) con migración idempotente, y `leer`/`escribir`. Sin preferencia guardada, el valor por defecto es el de hoy.
- **T2 · S1, S2 · —** Pantalla `/opciones` con la sección de apariencia: tres radios de tema que hacen `POST`, guardan y redirigen. El `html` sale con `data-theme` puesto por el servidor.
- **T3 · S1, S3 · —** Los ocho presets de acento, cada uno declarando `--accent` y `--texto-sobre-acento`, con su contraste a la vista. Un test por par medido.
- **T4 · S5 · —** **Slice 2, no se abre aquí.** Modelos por clave lógica, estado del procesador local y aviso de datos privados.

## Log

**L1.** «Quizás sería conveniente un botón de opciones donde poder configurar el tema (que use distintos colores), modelos a usar de LLM como el MoE que tengo en local etc.» — el usuario, 2026-11-10.

**L2.** «Sigue todo para adelante por favor» — el usuario autoriza continuar con el panel tras cerrar el marco adaptativo.

**L3.** El acento actual falla AA con texto blanco (4,02:1) y ya está corregido en `6d7222c` con `--texto-sobre-acento` en negro. Los presets de esta feature siguen la misma regla: cada uno declara su color de texto.

**L4.** El tinte de aviso en oscuro también se corrigió en `6d7222c`: al 10 % sobre negro daba `#1A0F00`, luminancia 0,0054, y el bloque se veía como cualquier otro. Ahora mezcla el 20 %. `--tinte-acento` tiene el mismo problema (`#010D1A`) y **no se tocó**: no estaba reportado y no hay medición de cómo queda al subirlo.
