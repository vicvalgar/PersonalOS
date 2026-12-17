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

**La variación del mosaico es la excepción que sí va como letra.** El verde y el
rojo de la Cartera llevan token propio por tema, porque son los únicos
semánticos que pasan AA como texto y ahí el color no es decoración: es el dato
que el usuario viene a leer. Nunca van solos: borde de estado, signo escrito
(+/−) y flecha repiten la señal.

| Token | Claro | Oscuro | Sobre la porcelana |
| --- | --- | --- | --- |
| `--cartera-up` | `#1B6E33` | `#3ED17A` | 5,95:1 claro · 7,61:1 oscuro |
| `--cartera-dn` | `#B3261E` | `#FF6B5F` | 6,16:1 claro · 5,39:1 oscuro |

La historia anterior de este par: antes eran `color-mix(in srgb,
var(--color-success|--color-danger) 35%, var(--text-primary))`, luego tokens
propios (`#34D058`/`#FF8368`) sobre una pieza oscura; lo que enseñó aquella
ronda sigue mandando: mezclar con el color del texto ata el estado al texto, dos
pasteles de la misma luminancia no se distinguen aunque sus tonos estén a 132°,
y la medida correcta entre estados es **ΔE76**, no el contraste de luminancia.

**El tratamiento del mosaico es «Salón» (2026-11-19).** El usuario eligió entre
tres tableros autocontenidos (`design/cartera-tratamientos/`) y el ganador
retiró el verde de la página, que era el dolor: «con el fondo verde no se
apreciaba bien nada, el mosaico parecía gris y la fuente también». El mosaico
vive ahora sobre una pared neutra cálida, con pieza clara en claro y oscura en
oscuro, y el estado en borde superior de 3 px. Sigue sin tarjeta alrededor: la
pareja que decide si se ve es **pieza↔página**, y como la luminancia no separa
(1,19:1 en claro y 1,20:1 en oscuro, que es lo que una pieza clara sobre un
fondo claro da), el contorno lo carga el **borde contra el lienzo**:
4,25:1 en claro y 5,62:1 en oscuro, por encima del 3:1 de WCAG 1.4.11.

| Qué | Token | Claro | Oscuro |
| --- | --- | --- | --- |
| Lienzo (la página) | `--cartera-canvas` | `#E9E4DB` · Lino | `#16161A` |
| Pieza | `--cartera-tile` | `#FAF8F3` · Porcelana | `#26262B` |
| Borde de 1 px | `--cartera-edge` | `#6E6A62` | `#8F8F97` |
| Texto de la pieza | `--cartera-tile-texto` | `rgba(0,0,0,0.88)` | `rgba(255,255,255,0.92)` |
| Texto secundario | `--cartera-tile-texto-2` | `rgba(0,0,0,0.66)` | `rgba(255,255,255,0.66)` |
| Tinta remota («—») | `--cartera-tile-texto-3` | `rgba(0,0,0,0.60)` | `rgba(255,255,255,0.62)` |
| «sube» | `--cartera-up` | `#1B6E33` | `#3ED17A` |
| «baja» | `--cartera-dn` | `#B3261E` | `#FF6B5F` |

Cartera no lleva el **velo** de módulo: su «sube» es un verde de estado y teñir
la página con él le quitaría significado. El lienzo **no** vuelve a
`--bg-base`: es el Lino, un escalón cálido y un pelín más oscuro que la página
de la portada.

**En un treemap el relleno de la pieza ES la pantalla.** Medido en píxeles sobre
una captura de la versión anterior (la proporción no cambió con el
tratamiento): las piezas ocupan **84,1 %** del mosaico, el hueco 7,3 % y el
borde 1,7 %. Por eso las rondas que sólo movían el borde o el hueco no
cambiaban la impresión, y por eso el tratamiento ganador cambió el relleno.

| | Claro | Oscuro |
| --- | --- | --- |
| Pieza ↔ lienzo | 1,19:1 | 1,20:1 |
| Borde ↔ lienzo | 4,25:1 | 5,62:1 |
| Nombre sobre la pieza | 15,72:1 | 12,98:1 |
| Secundario sobre la pieza | 7,12:1 | 7,36:1 |
| Remota («—») sobre la pieza | 5,65:1 | 6,72:1 |
| «sube» sobre la pieza | 5,95:1 | 7,61:1 |
| «baja» sobre la pieza | 6,16:1 | 5,39:1 |
| Texto de la página sobre el lienzo | 13,58:1 | 15,28:1 |
| ΔE76 «sube»↔«baja» | 179,8 | 113,9 |

**El terciario global no se usa dentro del mosaico.** Compuesto sobre el Lino da
4,46:1, justo debajo de AA: por eso el mosaico lleva su propia tinta remota
(`--cartera-tile-texto-3`, 5,65:1 y 6,72:1 sobre la porcelana) y las notas de
Cartera van en secundario. El token global no se toca porque en las demás
pantallas el terciario se apoya en `--bg-base` o en una tarjeta, donde sí pasa.

`tests/test_tokens_contraste.py` mide la familia entera en los dos temas: los
dos estados sobre la pieza, el ΔE76 entre ellos, el borde contra el lienzo y
contra la pieza, y los tres niveles de texto de pieza.

### Fondos

| Token | Claro | Oscuro | Uso |
| --- | --- | --- | --- |
| `--bg-base` | `#FFFFFF` | `#000000` | Lienzo |
| `--bg-raised` | `#F2F2F7` | `#1C1C1E` | Capa elevada, listas |

Las capas se distinguen por nivel, no por borde.

### Tintes

El color de un módulo va en la **página**, no en sus tarjetas. Dentro de un
módulo todas las cajas son `--bg-raised` —una sola superficie— y lo que
distingue el módulo es un velo bajo sobre `--bg-base` (`body.pantalla-*`).
Siete tarjetas con siete tonos se leen como un carnaval, y un color que lo lleva
todo deja de significar algo.

La **portada es la excepción y va al revés**: es una pantalla de resumen donde
cada bloque es un módulo distinto, así que ahí el tono sí distingue y vive en
`.widget.tinte-*`. Sin él, cuatro de las seis tarjetas eran el mismo `#1C1C1E` y
una pantalla donde todas las cajas valen lo mismo no tiene jerarquía.

No son colores nuevos: cada uno es un `color-mix` de un token con el fondo, así
que el tema oscuro los resuelve solo.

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

### El velo de un módulo

| Pantalla | Color del velo | Claro (6 %) | Oscuro (12 %) |
| --- | --- | --- | --- |
| Cartera | `--color-success` | `#F3FCF5` | `#06180B` |
| Clima | `--cielo-sol` | `#FEF9F1` | `#1D1708` |
| Análisis, Gastos, Lector, Bandeja, Designer, Opciones | `--accent` | sigue al preset | sigue al preset |
| Papers | `--persona-2` | `#F8F6F0` | `#150F00` |
| Portada | ninguno | `--bg-base` | `--bg-base` |

`--velo-modulo` está declarado en `:root` (6 %) y **en los dos bloques oscuros**
(12 %). En oscuro el velo mezcla sobre negro: al 6 % no se vería. Es el mismo
error que ya se pagó con los tintes —con «tema: sistema» el `<html>` no lleva
`data-theme`— y por eso hay un test que exige que los dos bloques oscuros
declaren el mismo porcentaje.

El velo es bajo porque el texto que no va dentro de una tarjeta —`h1`, `h2`, un
`.meta` suelto— se apoya en él. `tests/test_tokens_contraste.py` mide el peor
caso ya resuelto: los tres colores de módulo y **los ocho acentos elegibles**,
en los dos temas, con `--text-primary` y `--text-secondary` encima. `--text-tertiary`
no se mide ahí porque vive dentro de las tarjetas, sobre `--bg-raised`.

### El cielo de la portada

La portada es la única pantalla sin módulo, así que su fondo puede decir algo:
el estado del cielo y si es de noche. Es **decoración**, no información —la
descripción, la probabilidad y las temperaturas las da el bloque del clima— pero
**ocupa la página entera**, no una banda. Antes moría al 58 % y se leía como un
tinte; el usuario lo reportó dos veces («fondo genérico», «falta el fondo
dinámico»).

| `data-cielo` | Tono | Claro, abajo (14 %) | Oscuro, abajo (22 %) |
| --- | --- | --- | --- |
| `sol` | `--cielo-sol` | `#FCF2DF` | `#4A3A14` |
| `nubes` | `--cielo-nubes` | `#EBEDEF` | `#34383D` |
| `lluvia` | `--cielo-lluvia` | `#E2EDF7` | `#1C3246` |
| `nieve` | `--cielo-nieve` | `#EDF3F7` | `#323C44` |

La noche **no es un quinto cielo**: es el mismo con otra luz. Por eso `data-noche`
no cambia el tono sino `--cielo-base`, la superficie sobre la que el tono se
mezcla, y la lleva a `--cielo-noche` (`#0E1626` en claro, `#070B12` en oscuro).
Antes ponía `--cielo-fondo: var(--cielo-lluvia)`, así que anochecer era pintar la
página de azul lluvia en vez de oscurecerla: el usuario lo dijo así, «si es de
noche que se escurezca». Con la base oscura, una nevada a las once de la noche
sale de noche y sigue siendo nieve.

El **alto** de la página lleva el velo multiplicado por `--cielo-peso` —2 de día,
3 de noche—, así que arriba el tono se ve el doble o el triple. Es lo que
convierte el fondo en un cielo y no en un tinte: al 14 % sobre blanco cualquier
color queda casi blanco, y ése era el «fondo genérico» que el usuario veía.

`nubes` tenía `--text-secondary`, el gris del texto. Un cielo encapotado no es el
gris del texto: tiene su propio tono, entre la nieve y la lluvia, y así se
distingue de los otros tres.

Encima del degradado va la **escena** (`.cielo-fondo`): nubes de dos trazos —una
masa suave y un contorno—, sol con rayos, luna y estrellas, lluvia y nieve. Un
solo trazo fino se leía como clip-art. La escena es `aria-hidden` y se dibuja con
JavaScript leyendo `data-cielo` y `data-noche` del `body`: sin JS no hay nubes,
pero la condición y la temperatura siguen escritas en el bloque del tiempo.

El cielo **vive en un solo sitio** (`ui/templates/_cielo.html`): la capa del
degradado, la definición de la nube y el script que dibuja la escena. Lo
incluyen la Portada y la pantalla del Clima, así que las dos enseñan el mismo
fondo y no pueden divergir.

El estado sale de la **condición de la hora actual**, no del resumen del día
(S4): el resumen es un promedio, y con él el fondo se quedaba gris toda la
jornada aunque a esta hora el cielo esté despejado. Sin dato horario —caché
vieja, `horas` vacío o `descripcion` en `None`— se cae a la descripción del día,
que es lo que había: el cielo no se inventa.

La noche **manda por orden**: `body[data-noche]` va después de los cuatro
estados y tiene la misma especificidad, así que un cielo de sol a las once de la
noche se pinta azul. Y manda también por encima de la condición de la hora. Se
calcula con el amanecer y el atardecer que ya trae el día (comparación de texto,
mismo formato) y, si faltan, por la hora: antes de las 7 o después de las 21.

**Sin previsión no hay `data-cielo`** y la portada se queda en `--bg-base`. No
se inventa un cielo despejado cuando no hay dato: eso sería afirmar algo que no
se sabe, el mismo error que pintar un 0 donde falta un número.

### Iconos

Un icono por módulo, en línea, en `ui/templates/_iconos.html` (macro
`icono(nombre)`). SVG a mano de 16 px, `stroke: currentColor`, sin fuente de
iconos, sin CDN y sin JavaScript: es una app local-first y un icono no justifica
añadir una dependencia.

El color sale de `--tono`, el mismo token que tiñe el velo del módulo, así que
un módulo tiene **un** color y no dos. En el menú y en los títulos de la portada
el icono es `var(--tono)`.

Los iconos son **decorativos** (`aria-hidden="true"`, `focusable="false"`): el
texto de al lado ya nombra el módulo, y un lector de pantalla no tiene que oír
«gráfico de líneas, Cartera». Portada y Opciones no llevan icono porque no son
módulos.

### El bloque del tiempo

El tiempo de la Portada es **una tarjeta más** de la rejilla (S2): la misma
`card widget`, el mismo título con icono y enlace al módulo, y el mismo sitio en
el orden que se configura en Opciones. No lleva tinte propio: el cielo ya es el
fondo de la página y un tinte encima lo ensuciaría. Dentro usa las clases de sus
hermanos —`.cifra` para la cifra grande, `.detalle` y `.pie` para lo secundario—
para que se lea como ellos.

La cifra grande es el **máximo** del día, no la temperatura de ahora: es el dato
que trae la previsión diaria, y decir otra cosa sería inventar.

### JavaScript

**Permitido donde mejore la función o la lectura**, en cualquier módulo. Antes
la casa lo evitaba por principio; el usuario levantó esa regla al pedir gráficos
interactivos. Las condiciones que quedan:

- La pantalla tiene que **entenderse sin él**. Lo que sólo el JS aporta es
detalle, no el contenido.
- Nada de dependencias ni CDN: el JS va en línea, en la plantilla.
- Lo decorativo sigue siendo `aria-hidden`, y `prefers-reduced-motion` se
  respeta en cualquier animación.

| Módulo | Icono |
| --- | --- |
| Cartera | maletín |
| Análisis | gráfico de líneas |
| Clima | sol |
| Finance | recibo |
| Lector | libro abierto |
| Notas | lápiz |
| Proyectos | rejilla de cuatro |
| Papers | documento con esquina doblada |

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
