# VictorIA · Guía de UI (estilo Apple)

Versión 1.0 · 6-nov-2026

## Objetivo
Una interfaz sobria, legible y coherente, inspirada en las pautas de diseño de Apple, sin el aspecto genérico de «IA slop». Todo el aspecto sale de **un fichero de tokens** para que una versión nueva sea cambiar valores, no rehacer pantallas.

## 1. Principios
1. **Claridad**: jerarquía por tamaño y peso de letra, no por adornos.
2. **Deferencia**: el contenido manda; los controles se retiran.
3. **Profundidad sutil**: capas y sombras suaves, desenfoque de fondo solo en barras y hojas.
4. **Consistencia**: mismos componentes, mismos espacios, mismas reglas en todos los módulos.

### Los ocho principios de Apple (2026)

Los cuatro de arriba son la síntesis propia del proyecto. Estos ocho son los de Apple,
que sirven de lente de revisión. Origen: las Human Interface Guidelines públicas de
Apple; ver `docs/referencias/FUENTES_UI.md`.

| Principio | La pregunta que se hace |
| --- | --- |
| **Propósito** | ¿Para qué es esta pantalla, y el diseño lo sirve? |
| **Agencia** | ¿Puede explorar, saltarse y recuperarse de un error? |
| **Responsabilidad** | ¿Están claros los permisos, el uso de datos y la intención? |
| **Familiaridad** | ¿Los patrones coinciden con la plataforma y se mantienen? |
| **Flexibilidad** | ¿Funciona en tamaños, entradas, tamaños de texto y capacidades distintas? |
| **Simplicidad** | ¿Cada elemento se ganó su lugar? |
| **Oficio** | Espaciado, alineación, redacción, animación: ¿está terminado? |
| **Deleite** | ¿Hay una sensación, y es la correcta? No confundir deleite con decoración |

En este proyecto **Responsabilidad** pesa más que en una app convencional: la
clasificación de privacidad y el registro de llamadas externas son parte de la
interfaz, no del backend. La pantalla tiene que decir qué dato salió y adónde.

## 2. Tokens (en `apps/web/src/theme/tokens.css`)

| Token | Valor inicial | Notas |
| --- | --- | --- |
| Tipografía | `-apple-system, "SF Pro Text", "Inter", system-ui, sans-serif` | Inter como alternativa fuera de Apple |
| Mono | `"SF Mono", "JetBrains Mono", ui-monospace` | Código y rutas |
| Tamaños | 12 / 13 / 15 / 17 / 22 / 28 / 34 | Cuerpo 15; título grande 34 |
| Espaciado | Rejilla de 4 px (4, 8, 12, 16, 24, 32, 48) | |
| Radios | 8 (controles), 12 (tarjetas), 20 (hojas) | Esquinas continuas si es posible |
| Acento | Azul del sistema `#0A84FF` (oscuro) / `#007AFF` (claro) | Un solo acento |
| Semánticos | Rojo, naranja, verde del sistema | Solo para estado |
| Fondos | Claro: `#FFFFFF`, `#F2F2F7`; Oscuro: `#000000`, `#1C1C1E` | Capas por nivel |
| Texto | Primario, secundario, terciario con opacidad | Contraste AA mínimo |
| Separadores | Línea de 0,5–1 px con baja opacidad | Evitar cajas con borde grueso |
| Sombras | `sm`: `0 1px 2px rgba(0,0,0,0.05)` · `md`: `0 4px 16px rgba(0,0,0,0.08)` | En oscuro suben a 0,40 y 0,55 |
| Movimiento | 200–300 ms, curvas tipo *spring*; respetar «reducir movimiento» | |

### Valores añadidos tras UI1 (2026-11-06)

El experimento UI1 encontró cuatro huecos en la tabla anterior. Estos valores se
fijaron al construir `design/system.html` y **sustituyen a los que el agente había
inventado**:

| Token | Claro | Oscuro |
| --- | --- | --- |
| Texto primario | `rgba(0,0,0,0.88)` | `rgba(255,255,255,0.92)` |
| Texto secundario | `rgba(0,0,0,0.55)` | `rgba(255,255,255,0.58)` |
| Texto terciario | `rgba(0,0,0,0.34)` | `rgba(255,255,255,0.36)` |
| Separador | `rgba(0,0,0,0.10)` | `rgba(255,255,255,0.14)` |
| Anillo de foco | `outline` de 2 px con el acento, `outline-offset` de 2 px | igual |

**Esquinas continuas**: no se implementan. CSS no las soporta de forma nativa y una
aproximación con `border-radius` no aporta. Se retira de la guía como aspiración.

Los valores son un punto de partida; el agente puede ajustarlos tras el experimento UI1.

### Regla de contraste de los semánticos

Hallazgo de UI1: los tres colores semánticos son claros por diseño y **fallan WCAG AA
con texto blanco**.

| Color | Con blanco | Con negro |
| --- | --- | --- |
| `#FF3B30` error | 3,6:1 | 5,8:1 |
| `#FF9500` aviso | 2,2:1 | 9,4:1 |
| `#34C759` éxito | 2,1:1 | 10,4:1 |

**Cualquier superficie rellena con un color semántico lleva texto oscuro, nunca blanco.**
Un botón verde con texto blanco es el patrón más común y aquí incumple AA.

## 3. Estructura y navegación
- **Escritorio**: barra lateral izquierda (módulos) + área de contenido + panel inspector opcional a la derecha. Título grande que se contrae al hacer scroll.
- **Móvil**: barra de pestañas inferior (máx. 5), hojas modales desde abajo, gestos nativos del navegador.
- Barras superiores e inferiores translúcidas con desenfoque; el resto, planas.

## 4. Componentes
- Lista agrupada tipo «Ajustes», campos de búsqueda, segmentados para vistas, interruptores, menús contextuales, hojas modales, *toasts* discretos.
- Base técnica sugerida **[R]**: componentes sin estilo (p. ej. Radix) o equivalentes accesibles, estilizados con los tokens. Evitar usar un kit con su tema por defecto sin adaptarlo.
- Iconos de trazo fino y coherentes (un solo conjunto). Sin emojis como iconos en la interfaz.
- **Zona activa mínima de 44×44 px** en todo control. Aplica a botones, interruptores, pestañas e iconos pulsables.
- **Estados obligatorios por control**: `:hover`, `:active`, `:focus-visible`, `disabled`, `loading`, `error` y seleccionado. Un control sin estado deshabilitado no está terminado.
- **Una sola acción prominente por vista.** Nunca dar el tratamiento primario a una acción destructiva.
- **El estado nunca se comunica sólo por color**: se acompaña de etiqueta, icono o forma.

## 5. Qué evitar (lista anti-slop)
- Gradientes morados o azul-violeta, brillos y «glow».
- Tarjetas idénticas en rejilla con icono arriba y tres líneas de texto de relleno.
- Exceso de *glassmorphism*, sombras fuertes, bordes de colores.
- Encabezados con emojis, texto de ejemplo, lenguaje promocional.
- Más de un color de acento.
- Animaciones largas o que bloqueen.

### Comprobación anti-plantilla

Tres looks dominan hoy las interfaces generadas:

1. **Crema cálido** con serif de alto contraste y acento terracota.
2. **Casi negro** con un único acento verde ácido o bermellón.
3. **Periódico** de líneas finas, radio cero y columnas densas.

Ninguno es el look de VictorIA. Si una paleta, un emparejamiento tipográfico o un
layout aparece sin una razón que venga del producto, es un default y no una decisión.
Lo mismo vale para un hero hecho de número grande sobre etiqueta chica, y para
marcadores `01 / 02 / 03` en contenido que no es una secuencia.

**Pregunta de oficio**: ¿cuál es la única cosa por la que se recordaría esta pantalla?
Si no hay respuesta, decirlo. Una utilidad deliberadamente callada puede ser la
respuesta correcta, y entonces también se dice.

## 6. Contenido y estados
- Texto breve, en español, voz neutra y precisa.
- Cada pantalla define estado vacío, cargando, error y «no disponible sin el PC».
- Las respuestas de IA muestran **la cita original** junto al texto y la clasificación de datos usada.

### Reglas de escritura (adaptadas de `stop-slop`, MIT © 2025 Hardik Pandya)

Fuente: `docs/referencias/FUENTES_UI.md`. Aplican a todo texto visible de la interfaz.

1. **Sin muletillas.** Nada de «cabe destacar», «es importante señalar», «en este sentido». Si una frase no ayuda a actuar o a entender, se borra.
2. **Sin adverbios.** «Rápidamente», «fácilmente», «simplemente» casi nunca añaden nada.
3. **Voz activa.** Cada frase necesita alguien que hace algo. Nada de «se ha detectado un error»: «VictorIA no encontró el archivo».
4. **Sin estructuras formulaicas.** Nada de «no es X, es Y». Se dice Y y se termina.
5. **Concreto.** «Los motivos son estructurales» no dice nada. Se nombra el motivo.
6. **Sin extremos perezosos.** «Siempre», «nunca», «todo» sólo cuando sea literalmente cierto.
7. **El lector en la escena.** «Vos» mejor que «el usuario». Sin voz de narrador a distancia.
8. **Ritmo variado.** Frases de largos distintos. Dos elementos mejor que tres.
9. **Sin guiones largos.** Ni `—` ni `–` en el texto de interfaz.
10. **Etiquetas de acción con verbo.** «Guardar», «Añadir», «Continuar», «Cancelar». Nunca «Aceptar» a secas ni «Click aquí».
11. **Errores sin culpar.** Específicos y junto al problema. «El archivo pesa 40 MB y el límite es 20 MB», no «Error de validación».
12. **Estados vacíos útiles.** Explican qué pasó y ofrecen la siguiente acción.

**Comprobación rápida antes de dar por cerrado un texto**: ¿hay adverbios? ¿hay voz pasiva? ¿alguna frase empieza por qué/cómo/cuándo/dónde? ¿hay un «no es X, es Y»? ¿hay guiones largos? ¿tres frases seguidas del mismo largo? Si alguna respuesta es sí, se reescribe.

## 7. Accesibilidad
Contraste AA, foco visible, navegación por teclado, tamaños dinámicos, modo claro y oscuro, reducción de movimiento.

Añadidos tras UI1:

- **Respetar `prefers-color-scheme`** por defecto. Un interruptor manual de tema es una excepción, no la norma.
- **Soportar `forced-colors`** (alto contraste de Windows): los bordes y separadores deben seguir viéndose cuando el sistema sustituye los colores.
- **Fallback opaco para `backdrop-filter`**: donde no haya soporte, la barra se pinta con color sólido. Nunca texto sobre un fondo que puede quedar ilegible.
- **Nunca sólo color** para estado, selección o validación.
- **Probar con texto ampliado al 200 %** y a 320 px de ancho. El pulido se rompe antes por recorte de texto que por falta de efectos.

## 8. Visualización de proyectos y datos
- Diagramas (Mermaid) con el mismo tema: fuentes y colores desde tokens.
- Gráficas sobrias: una paleta corta, ejes discretos, sin 3D.

## 9. Criterio de aceptación
Cambiar el acento, la tipografía y el radio editando solo `tokens.css` y ver el cambio en todas las pantallas.

## 10. Checklist de revisión de UI

Antes de dar por terminada cualquier pantalla:

- [ ] La tarea principal se entiende sin leer texto explicativo.
- [ ] Hay una sola acción prominente y ninguna destructiva con ese tratamiento.
- [ ] Todo control mide al menos 44×44 px.
- [ ] Todo control tiene `hover`, `active`, `focus-visible`, `disabled` y, si aplica, `loading` y `error`.
- [ ] El foco es visible con teclado y el orden de tabulación es el del contenido.
- [ ] Contraste AA en todos los pares texto/fondo, incluidos los semánticos.
- [ ] El estado no se comunica sólo por color.
- [ ] Modo claro y oscuro funcionan, y el sistema elige por defecto.
- [ ] `prefers-reduced-motion` desactiva toda transición.
- [ ] `forced-colors` mantiene visibles bordes y separadores.
- [ ] Funciona a 320 px de ancho y con texto al 200 %.
- [ ] Los cuatro estados existen: vacío, cargando, error y «no disponible sin el PC».
- [ ] El texto pasa la comprobación rápida de §6.
- [ ] Ningún elemento de la lista anti-slop de §5.
