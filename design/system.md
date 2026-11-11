# VictorIA · Sistema de diseño

Fuente única de los valores: **`ui/static/tokens.css`**. Este documento los
describe; si algo discrepa, manda el CSS. La especificación de origen es
`03_UI_ESTILO_APPLE.md` §2 y el experimento UI1
(`docs/experimentos/UI1-tokens.md`) valida el criterio de aceptación de §9.

## Principios

Fuente: `03_UI_ESTILO_APPLE.md` §1.

1. **Claridad** — jerarquía por tamaño y peso de letra, no por adornos.
2. **Deferencia** — el contenido manda; los controles se retiran.
3. **Profundidad sutil** — capas y sombras suaves; desenfoque sólo en barras y hojas.
4. **Consistencia** — mismos componentes, mismos espacios, mismas reglas en todos los módulos.

## Tipografía

Fuente: `03_UI_ESTILO_APPLE.md` §2.

| Token | Valor | Uso |
| --- | --- | --- |
| `--font-sans` | `-apple-system, "SF Pro Text", "Inter", system-ui, sans-serif` | Todo el texto de interfaz |
| `--font-mono` | `"SF Mono", "JetBrains Mono", ui-monospace` | Código, rutas, citas de archivo |

Escala, en píxeles: `12 · 13 · 15 · 17 · 22 · 28 · 34`, más un tamaño de display
aparte: **76**.
Cuerpo en **15**; título grande en **34**. El **76** no es texto: es la cifra
protagonista de una pantalla, como la temperatura del clima. No se usa para leer.

| Token | Tamaño | Uso |
| --- | --- | --- |
| `--text-xs` | 12 | Metadatos, etiquetas |
| `--text-sm` | 13 | Texto secundario |
| `--text-base` | 15 | **Cuerpo** |
| `--text-md` | 17 | Subtítulos, énfasis |
| `--text-lg` | 22 | Título de sección |
| `--text-xl` | 28 | Título de página |
| `--text-2xl` | 34 | **Título grande** |
| `--text-display` | 76 | **Cifra protagonista**, sólo un número por pantalla |

## Espaciado

Fuente: `03_UI_ESTILO_APPLE.md` §2. Rejilla de 4 px.

`--space-1` 4 · `--space-2` 8 · `--space-3` 12 · `--space-4` 16 · `--space-6` 24 · `--space-8` 32 · `--space-12` 48

## Radios

Fuente: `03_UI_ESTILO_APPLE.md` §2.

| Token | Valor | Uso |
| --- | --- | --- |
| `--radius-control` | 8 | Botones, campos, interruptores |
| `--radius-card` | 12 | Tarjetas, listas agrupadas |
| `--radius-sheet` | 20 | Hojas modales |

Esquinas continuas cuando el motor lo permita.

## Color

Fuente: `03_UI_ESTILO_APPLE.md` §2.

### Acento

| Token | Claro | Oscuro |
| --- | --- | --- |
| `--accent` | `#007AFF` | `#0A84FF` |

**Un solo acento.** Es la regla de §5 y la que el experimento UI1 pone a prueba.

### Semánticos

Rojo, naranja y verde del sistema. **Sólo para estado**, nunca decorativos.

| Token | Uso |
| --- | --- |
| `--color-danger` | Error, destructivo |
| `--color-warning` | Advertencia, degradado |
| `--color-success` | Confirmación |
| `--borde-aviso` | Borde de 3 px del bloque que espera una decisión |

Como letra no dan AA en tema claro —`--color-success` queda en 2,22:1 y
`--color-danger` en 3,55:1 sobre `--bg-base`—, así que el estado va en el borde,
en el punto o en la marca, y el texto se queda en los tres niveles de siempre.
En tema oscuro sí pasarían (9,46:1 y 5,92:1 sobre negro), pero la regla es la
misma en los dos para no tener dos comportamientos.

**El borde tiene su propio token.** Un borde de estado es el límite de un
componente, y WCAG 1.4.11 le pide **3:1** contra el fondo, no 4,5:1. El naranja
de relleno no llega: `#FF9500` da 2,20:1 sobre blanco y 1,97:1 sobre
`--bg-raised`, así que el aviso se veía igual que un bloque cualquiera.
`--borde-aviso` es `#B45309` en claro (5,02:1 y 4,50:1) y `#FF9500` en oscuro,
donde ya pasa de sobra (9,55:1 y 7,74:1). El naranja sigue siendo el color de
relleno; el borde usa el tono que se ve. `tests/test_tokens_contraste.py` mide
los dos, en los dos temas.

### Fondos

| Token | Claro | Oscuro | Uso |
| --- | --- | --- | --- |
| `--bg-base` | `#FFFFFF` | `#000000` | Lienzo |
| `--bg-raised` | `#F2F2F7` | `#1C1C1E` | Capa elevada, listas |

Las capas se distinguen por nivel, no por borde.

### Tintes

Un tono por bloque, no dos en toda la pantalla. La regla anterior —«se tiñe
como mucho dos bloques por pantalla»— se escribió cuando el problema era el
exceso; el problema medido ahora es el contrario: sin tinte, cuatro de las seis
tarjetas de la portada y las cinco de la cartera eran el mismo `#1C1C1E`, y una
pantalla donde todas las cajas valen lo mismo no tiene jerarquía.

No son colores nuevos: cada uno es un `color-mix` de un token con el fondo, así
que el tema oscuro los resuelve solo.

| Token | Definición | Resultado claro | Resultado oscuro | Uso |
| --- | --- | --- | --- | --- |
| Token | Definición | Resultado claro | Resultado oscuro | Uso |
| --- | --- | --- | --- | --- |
| `--tinte-acento` | `color-mix(in srgb, var(--accent) 10%, var(--bg-base))` | `#E6F2FF` | `#192C40` | Bloque que debe tener presencia |
| `--tinte-aviso` | `color-mix(in srgb, var(--color-warning) 10%, var(--bg-base))` | `#FFF4E6` | `#331E00` | Bloque que espera una decisión |
| `--tinte-cartera` | `color-mix(in srgb, var(--color-success) 10%, var(--bg-base))` | verde muy bajo | `#203627` | La cartera |
| `--tinte-notas` | `color-mix(in srgb, var(--accent) 10%, var(--bg-base))` | azul muy bajo | `#192C40` | Las notas |
| `--tinte-dias` | `color-mix(in srgb, var(--cielo-sol) 10%, var(--bg-base))` | ámbar muy bajo | `#3B301D` | La previsión de varios días |

En oscuro los tres nuevos se mezclan al 15 % sobre `--bg-raised`, no sobre
`--bg-base`: sobre negro el tinte **resta** luz y la caja se hunde en vez de
tener color. Medido con `--text-primary` encima: cartera 10,9:1, notas 11,9:1,
días 10,8:1.

Las dos columnas de resultado son la mezcla ya resuelta, no tokens nuevos. Al
10 % el texto sigue pasando AA encima: `--text-primary` da 14,85:1 y 15,47:1 en
claro y 16,47:1 y 15,99:1 en oscuro; `--text-secondary`, 6,90:1 y 7,04:1 en
claro y 8,63:1 y 8,50:1 en oscuro; `--text-tertiary`, 4,61:1 y 4,67:1 en claro y
4,65:1 y 4,66:1 en oscuro.

El tinte no sustituye al estado: el color de estado sigue yendo en el borde, en
el punto o en la marca. Y el tinte es bajo a propósito: distingue bloques, no
compite con el contenido. Si un bloque necesita destacar de verdad, eso lo hace
el tamaño y el peso, no el fondo.

### Texto

Tres niveles por opacidad sobre el fondo, los tres con contraste **AA**
(≥4,5:1) sobre `--bg-base` y `--bg-raised`.

| Token | Claro | Oscuro | Peor contraste |
| --- | --- | --- | --- |
| `--text-primary` | `rgba(0,0,0,0.88)` | `rgba(255,255,255,0.92)` | 15,09:1 / 14,51:1 |
| `--text-secondary` | `rgba(0,0,0,0.66)` | `rgba(255,255,255,0.66)` | 6,96:1 / 8,01:1 |
| `--text-tertiary` | `rgba(0,0,0,0.55)` | `rgba(255,255,255,0.46)` | 4,63:1 / 4,58:1 |

El terciario estaba en `0.34` (2,38:1) y no se leía. Para que llegue a AA tendría
que igualarse al secundario, así que el secundario subió a `0.66` y la jerarquía
se mantiene. Los tres valores están calculados, no elegidos a ojo.

### Cielo

Fuente: `ui/static/tokens.css`. Es la única excepción al «un solo acento», y está
acotada: son **trazos de dibujo** de las escenas del clima, nunca texto, nunca
relleno detrás de texto. El sol y la lluvia tienen que leerse de un vistazo, y
para eso hace falta color; los semánticos no sirven porque son de estado.

| Token | Claro | Oscuro | Uso |
| --- | --- | --- | --- |
| `--cielo-sol` | `#E8A317` | `#F5C044` | Disco y rayos del sol |
| `--cielo-lluvia` | `#2E7CC4` | `#5FA8E8` | Gotas y rayas de lluvia |
| `--cielo-nieve` | `#7FA8C9` | `#A6C9E4` | Copos de nieve y granizo |

Las nubes se quedan en `--text-primary`: el color es el acento del dibujo, no su
relleno. Sin degradados y sin brillo, para no caer en lo que la lista «Qué
evitar» prohíbe.

### Personas

Un color por persona en los gastos compartidos. Se usa en el punto del avatar y
en el borde del gasto de esa persona, nunca como fondo con texto encima.

| Token | Claro | Oscuro |
| --- | --- | --- |
| `--persona-1` | `#B4432A` | `#D46147` |
| `--persona-2` | `#8A6300` | `#AB7B00` |
| `--persona-3` | `#8E3B6B` | `#BF6699` |
| `--persona-4` | `#2F6B4F` | `#41946D` |

Los cuatro pasan AA como texto sobre los dos fondos de su tema (mínimo 4,87:1 en
claro y 4,51:1 en oscuro). Con más de cuatro personas se repiten en orden.

## Separadores y sombras

Fuente: `ui/static/tokens.css`.

| Token | Claro | Oscuro | Uso |
| --- | --- | --- | --- |
| `--separator` | `rgba(0,0,0,0.10)` | `rgba(255,255,255,0.14)` | Línea de 1 px entre filas, borde de campo, borde de la barra lateral |
| `--shadow-sm` | `0 1px 2px rgba(0,0,0,0.05)` | `0 1px 2px rgba(0,0,0,0.40)` | Tarjeta en reposo |
| `--shadow-md` | `0 4px 16px rgba(0,0,0,0.08)` | `0 4px 16px rgba(0,0,0,0.55)` | Hoja y elemento elevado |

La separación la hace la línea, no el marco: nunca cajas con borde grueso.

## Movimiento

Fuente: `ui/static/tokens.css`.

| Token | Valor | Uso |
| --- | --- | --- |
| `--dur-fast` | `200ms` | Color de un enlace de la barra lateral, opacidad de un botón |
| `--dur-base` | `300ms` | Cambio de estado de una tarjeta |
| `--ease-spring` | `cubic-bezier(0.32, 0.72, 0, 1)` | La única curva del sistema |

`prefers-reduced-motion: reduce` anula toda transición y animación, sin excepción
(bloque final de `ui/static/tokens.css`).

## Estructura

Fuente: `03_UI_ESTILO_APPLE.md` §3.

- **Escritorio**: barra lateral de módulos + área de contenido + inspector opcional a la derecha. Título grande que se contrae al hacer scroll.
- **Móvil**: barra de pestañas inferior (máximo 5), hojas modales desde abajo.
- Barras superior e inferior translúcidas con desenfoque; el resto, plano.

## Componentes

Fuente: `03_UI_ESTILO_APPLE.md` §4.

Lista agrupada tipo «Ajustes», campo de búsqueda, control segmentado, interruptor, menú contextual, hoja modal, *toast* discreto.

### Componentes que existen hoy

Fuente: `ui/static/tokens.css`. Los tableros de `design/` usan estos nombres.

| Clase | Qué es |
| --- | --- |
| `.shell` | Rejilla de dos columnas: barra lateral de 220 px + contenido |
| `.card` | Superficie elevada con radio de tarjeta y sombra suave |
| `.fila` | Fila de lista agrupada, 110 px / flexible / auto, mínimo 44 px de alto |
| `.aviso` | Aviso con borde izquierdo de advertencia |
| `.btn`, `.btn.primary` | Botón de 44 px. El primario es casi negro (`--text-primary` sobre `--bg-base`), no el acento: el acento no da AA con texto blanco |
| `.formulario` | Formulario en rejilla con etiquetas en versalitas |
| `.grafico` | Contenedor de gráfico: `svg` de 180 px de alto y pie con cifras en mono |
| `.punto`, `.p1`–`.p4` | Punto de persona. El color va en el punto y en el borde, nunca detrás de texto |
| `.vacio` | Estado vacío centrado |
| `.meta` | Nota al pie en mono y terciario |
| `.trading-fila` | Fila de posición: rejilla de nombre · insignia · veredicto · motivo, con borde izquierdo de 3 px |
| `.trading-insignia` | Insignia de clase (`accion`, `indice`, `fondo`, `materia`, `cripto`): mono, 12 px, borde de 1 px |
| `.trading-veredicto-palabra` | La palabra del veredicto en mono de 12 px, sin color de estado |
| `.trading-sin-veredicto` | «Sin veredicto» en cursiva terciaria, para la posición que no se pudo analizar |
| `.trading-marca` | Marca de auditoría al lado del veredicto: «sin respaldo», «sin auditar» |

### La escala del veredicto

Fuente: `ui/static/tokens.css` (bloque «El consejo por posición»).

`comprar` · `mantener` · `vender` son **una escala, no un semáforo**. La regla
vigente es que la palabra no lleva color de estado: pintarla de verde y rojo
afirmaría una dirección que el motivo todavía no dijo, y los semánticos no pasan
AA como letra en tema claro de todos modos.

Lo que sí distingue hoy: el borde izquierdo de la fila (`--borde-aviso` cuando la
auditoría no sostuvo el veredicto) y la marca escrita al lado. **Nada distingue
un `comprar` de un `vender`**, y eso es lo que la revisión de UI tiene que
resolver: el estado puede ir en el borde, el punto o la marca, que es donde el
sistema lo permite.

Base técnica sugerida **[R]**: componentes sin estilo (Radix o equivalente accesible) estilizados con estos tokens. Nunca un kit con su tema por defecto sin adaptar.

Iconos de trazo fino, un solo conjunto, sin emojis en la interfaz.

## Estados obligatorios

Fuente: `03_UI_ESTILO_APPLE.md` §6.

Cada pantalla define: **vacío**, **cargando**, **error** y **no disponible sin el PC**.

Las respuestas de IA muestran la **cita original** junto al texto y la
clasificación de datos usada.

## Qué evitar

Fuente: `03_UI_ESTILO_APPLE.md` §5. Lista anti-slop, literal:

- Gradientes morados o azul-violeta, brillos y «glow».
- Tarjetas idénticas en rejilla con icono arriba y tres líneas de relleno.
- Exceso de *glassmorphism*, sombras fuertes, bordes de colores.
- Encabezados con emojis, texto de ejemplo, lenguaje promocional.
- Más de un color de acento.
- Animaciones largas o que bloqueen.

## Accesibilidad

Fuente: `03_UI_ESTILO_APPLE.md` §7.

Contraste AA, foco visible, navegación por teclado, tamaños dinámicos, modo claro
y oscuro, reducción de movimiento.

## Criterio de aceptación

Fuente: `03_UI_ESTILO_APPLE.md` §9.

> Cambiar el acento, la tipografía y el radio editando solo `tokens.css` y ver el
> cambio en todas las pantallas.

`design/system.html` lo demuestra con controles en vivo sobre las tres variables.
