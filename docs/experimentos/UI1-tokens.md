# VictorIA · UI1 — Sistema de tokens

Fecha: 2026-11-06 · Valida `03_UI_ESTILO_APPLE.md` §9

## 1. Qué se construyó

| Artefacto | Contenido |
| --- | --- |
| `design/system.md` | El sistema capturado desde `03_UI_ESTILO_APPLE.md` §2. Cada entrada nombra su fuente |
| `design/system.html` | Tablero de 1440 px que renderiza tokens y componentes, con controles en vivo |

Todos los valores provienen del fichero de la guía. **No se inventó ningún token de
color, tipografía, espaciado o radio.**

## 2. El criterio de aceptación, y su resultado

`03_UI_ESTILO_APPLE.md` §9:

> Cambiar el acento, la tipografía y el radio editando solo `tokens.css` y ver el
> cambio en todas las pantallas.

El tablero lo demuestra con tres controles que sólo escriben variables CSS:

| Control | Qué modifica | Alcance del cambio |
| --- | --- | --- |
| Acento | `--accent` | Botones, foco, navegación activa, barras de espaciado, borde de cita |
| Tipografía | `--font-sans` | Todo el texto de la interfaz, incluidas las etiquetas de control |
| Radio | `--radius-control`, `--radius-card`, `--radius-sheet` | Botones, campos, tarjetas, listas, hojas |

**Resultado: el criterio se cumple.** Ningún componente del tablero tiene un valor
literal de color, tipografía o radio fuera del bloque de tokens.

### Decisión de diseño: un solo control para tres radios

El deslizador no mueve un radio, mueve los tres **en proporción**: control = n,
tarjeta = 1,5 n, hoja = 2,5 n. Así una sola variable ajusta el sistema entero de
forma coherente, en lugar de dejar al usuario con tres deslizadores que puede
desincronizar. Es la razón por la que el criterio de §9 es verificable con un
control y no con tres.

## 3. Hallazgo de accesibilidad: los semánticos fallan AA con texto blanco

Medido al construir el tablero, con los valores de §2:

| Color | Contraste con blanco | Contraste con negro | AA (4,5:1) |
| --- | --- | --- | --- |
| `#FF3B30` error | 3,6:1 | 5,8:1 | Falla con blanco |
| `#FF9500` aviso | 2,2:1 | 9,4:1 | **Falla con blanco** |
| `#34C759` éxito | 2,1:1 | 10,4:1 | **Falla con blanco** |

Los tres colores semánticos del sistema son claros por diseño, y por eso **el texto
encima debe ser oscuro, nunca blanco**. La guía no lo dice y es fácil equivocarse:
un botón verde con texto blanco es el patrón más común y aquí incumple AA.

**Propuesta para `03_UI_ESTILO_APPLE.md` §2**: añadir que los semánticos son para
indicadores y texto sobre fondo claro, y que cualquier superficie rellena con ellos
lleva texto oscuro.

## 4. Vacíos de la guía que hubo que resolver

Cuatro cosas que el fichero de tokens no define y que un sistema real necesita.
Las tres primeras son invenciones mías y **deben incorporarse a la guía o
sustituirse**; no son decisiones del proyecto.

| Vacío | Lo que usé | Estado |
| --- | --- | --- |
| Opacidad de los tres niveles de texto | 0,88 / 0,55 / 0,34 en claro; 0,92 / 0,58 / 0,36 en oscuro | **Inventado.** Falta en §2 |
| Anillo de foco | `outline` de 2 px con acento y 2 px de separación | **Inventado.** §7 sólo dice «foco visible» |
| Escala de sombras | Dos niveles con opacidad 0,05 y 0,08 en claro | Parcial: §2 dice «sm, md, muy suaves» sin valores |
| Esquinas continuas | No implementadas | §2 dice «si es posible». CSS no las soporta de forma nativa: requiere aproximación o SVG. Decisión pendiente |

## 5. Lo que este experimento NO prueba

Es importante no sobrevenderlo:

- **No es la aplicación.** Es un tablero HTML estático. El criterio de §9 se cumple
  en este documento; falta comprobarlo en `apps/web/src/theme/tokens.css` con los
  componentes reales de React.
- **No hay componentes reales.** Los del tablero son CSS propio. §4 sugiere Radix o
  equivalente accesible; integrarlo puede revelar que sus estilos por defecto no se
  dejan sobrescribir sólo con tokens.
- **El contraste se calculó a mano, no se verifica automáticamente.** Falta un test
  de contraste en CI que recorra los pares texto/fondo del token set.
- **No se probó en móvil.** §3 define barra de pestañas inferior y hojas modales;
  el tablero es sólo escritorio.

## 6. Recomendaciones

1. **Añadir a `03_UI_ESTILO_APPLE.md` §2**: opacidades de texto, anillo de foco,
   valores de sombra y la regla de texto oscuro sobre semánticos.
2. **Añadir un test de contraste** al conjunto de evaluación de UI en F1: recorre los
   pares del token set y falla si alguno baja de 4,5:1. Es barato y evita el error
   más común.
3. **Decidir las esquinas continuas** antes de F1: si no hay forma razonable en CSS,
   quitarlo de la guía en lugar de dejarlo como aspiración.
4. **Repetir el criterio de §9 sobre la aplicación real** cuando exista el primer
   componente en F1. Este tablero es la prueba del sistema, no de la app.

## 7. Veredicto

El sistema de tokens de §2 es **suficiente para construir una interfaz coherente**:
cubre tipografía, espaciado, radios, color, sombras y movimiento, y el criterio de
aceptación se verifica con tres controles.

Los cuatro vacíos son de detalle, no de arquitectura, y ninguno obliga a cambiar el
enfoque. El hallazgo de contraste es el único que puede morder en producción si no
se escribe en la guía.
