---
name: VictorIA
description: "Asistente personal local con panel sobrio estilo Apple: un solo acento, tinta por opacidad y un cielo que dice el tiempo"
colors:
  primary: "#007AFF"
  texto-sobre-acento: "#000000"
  bg-base: "#FFFFFF"
  bg-raised: "#F2F2F7"
  text-primary: "rgba(0,0,0,0.88)"
  text-secondary: "rgba(0,0,0,0.66)"
  text-tertiary: "rgba(0,0,0,0.55)"
  separator: "rgba(0,0,0,0.10)"
  estado-error: "#FF3B30"
  estado-aviso: "#FF9500"
  estado-exito: "#34C759"
  borde-aviso: "#B45309"
  cartera-up-claro: "#1B6E33"
  cartera-dn-claro: "#B3261E"
  cartera-canvas: "#E9E4DB"
  cartera-tile: "#FAF8F3"
  cielo-sol: "#E8A317"
  cielo-lluvia: "#2E7CC4"
  cielo-nieve: "#7FA8C9"
  cielo-nubes: "#6E7F8F"
  persona-1: "#B4432A"
  persona-2: "#8A6300"
  persona-3: "#8E3B6B"
  persona-4: "#2F6B4F"
typography:
  display:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Inter', system-ui, sans-serif"
    fontSize: "76px"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "-0.04em"
  headline:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Inter', system-ui, sans-serif"
    fontSize: "34px"
    fontWeight: 700
    letterSpacing: "-0.02em"
  title:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Inter', system-ui, sans-serif"
    fontSize: "28px"
    fontWeight: 700
    letterSpacing: "-0.02em"
  subtitle:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Inter', system-ui, sans-serif"
    fontSize: "22px"
    fontWeight: 600
    letterSpacing: "-0.01em"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Inter', system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.5
  label:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Inter', system-ui, sans-serif"
    fontSize: "12px"
    fontWeight: 600
    letterSpacing: "0.04em"
  mono:
    fontFamily: "'SF Mono', 'JetBrains Mono', ui-monospace, monospace"
    fontSize: "13px"
    fontWeight: 400
rounded:
  control: "8px"
  card: "12px"
  sheet: "20px"
spacing:
  1: "4px"
  2: "8px"
  3: "12px"
  4: "16px"
  6: "24px"
  8: "32px"
  12: "48px"
components:
  button-primary:
    backgroundColor: "{colors.text-primary}"
    textColor: "{colors.bg-base}"
    rounded: "{rounded.control}"
    height: "44px"
    padding: "0 16px"
  button-secondary:
    backgroundColor: "{colors.bg-raised}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.control}"
    height: "44px"
    padding: "0 16px"
  input:
    backgroundColor: "{colors.bg-base}"
    textColor: "{colors.text-primary}"
    rounded: "{rounded.control}"
    padding: "12px"
  card:
    backgroundColor: "{colors.bg-raised}"
    rounded: "{rounded.card}"
---

# Design System: VictorIA

## Overview

**Creative North Star: "La estación local"**

VictorIA es un panel bajo techo: privado, propio y servido desde casa. El sistema se comporta como una estación de instrumentos doméstica: cada pantalla tiene **una** cifra que manda (la temperatura, el total de la cartera) y todo lo demás se aparta en una escala de tinta diluida. La jerarquía se hace con tamaño y peso de letra, nunca con adornos; el color es un recurso escaso: un acento azul, tres semánticos de estado que jamás van bajo texto, y el cielo de la portada como única expresión.

Los componentes son **refinados y discretos**: botón de relleno casi negro, bordes de 1 px donde antes había marcos, chips que confirman con el borde y no con un cambio de fondo. La soledad expresiva del sistema la tiene el **cielo**: la portada se tiñe con el estado real del tiempo —sol, lluvia, nieve, nubes, noche— y las escenas del clima se dibujan a trazo fino, sin relleno. Si una pantalla no tiene un motivo que venga del producto para llevar color, no lo lleva: ése es el conjunto entero.

Todo el aspecto vive en `ui/static/tokens.css`; cambiar acento, tipografía y radio es editar ese fichero y ver el cambio en todas las pantallas. En tema oscuro los valores derivan solos: fondo negro, capa `#1C1C1E`, tintes remezclados al 30 % sobre la capa elevada (sobre negro, teñir es restar), sombras más densas.

**Características clave:**

- Un solo acento (`#007AFF` claro / `#0A84FF` oscuro), ocho presets elegibles, cada uno con su propio color de texto medido.
- Texto en tres niveles por opacidad, los tres medidos a AA (0.88 / 0.66 / 0.55).
- Separación por línea de 1 px y niveles tonales; sombras pequeñas y discretas.
- Controles de 44×44 px mínimos, foco visible de 2 px, siempre estados nombrados.
- Cuerpo a 15 px, cifras en mono con `tabular-nums` y márgenes en rejilla de 4 px.

## Colors

Una paleta de instrumento: blancos y grises de tinta para todo lo que lee, azul de sistema para lo que se toca, tres semánticos que solo hablan de estado, y un cuarteto de tonos de cielo que se reserva al dibujo.

### Primary

- **Azul de sistema** (`#007AFF` claro / `#0A84FF` oscuro): el acento del producto. Enlaces, barras activas, elementos gráficos, tinte de bloque con presencia. Ocho presets elegibles en Opciones (`azul`, `indigo`, `violeta`, `rosa`, `verde`, `ámbar`, `grafito`); cada preset declara su par `--accent` + `--texto-sobre-acento` porque el color que pasa AA depende del fondo.

### Secondary

Omitido: el proyecto tiene un solo acento, por diseño.

### Tertiary

- **Ocre sol** (`#E8A317` / oscuro `#F5C044`): disco y rayos del sol. Trazo de dibujo, nunca texto.
- **Azul lluvia** (`#2E7CC4` / `#5FA8E8`): gotas y barras de probabilidad. Nunca texto (4,38:1 sobre blanco no llega a AA).
- **Azul nieve** (`#7FA8C9` / `#A6C9E4`): copos y granizo.
- **Gris nubes** (`#6E7F8F` / `#8A9BAC`): nubes encapotadas; tono propio, no el gris del texto.
- **Colores de persona** (4 tokens, p1–p4: `#B4432A`, `#8A6300`, `#8E3B6B`, `#2F6B4F`): identidad de cada persona en gastos compartidos. Van en el punto y en el borde del gasto, nunca como fondo con texto encima.

### Neutral

- **Blanco hoja** (`#FFFFFF` / oscuro `#000000`): lienzo de la página (`--bg-base`).
- **Gris bruma** (`#F2F2F7` / `#1C1C1E`): capa elevada, tarjetas, barra lateral (`--bg-raised`).
- **Tinta** (negro al 88 % / blanco al 92 %): texto primario.
- **Tinta diluida** (al 66 %): texto secundario, descripciones.
- **Tinta remota** (al 55 % / 46 %): metadatos, encabezados de tabla.
- **Línea de humo** (negro al 10 % / blanco al 14 %): separadores de 1 px, borde de campo.

### Tonos de módulo

Cada módulo tiene **un** color, declarado una vez en `--tono` y usado por tres cosas que así no pueden desincronizarse: el velo de la página, el icono del menú lateral y el icono del bloque en la portada. El menú se lee como la leyenda del velo. Cartera lleva el verde de confirmación, Clima el ocre sol, Lector el azul lluvia, Finance la teja de persona 1, Papers la mostaza; Análisis y el resto llevan el acento. Portada y Opciones no son módulos: no llevan tono. La **rampa de series** (`--serie-1..6`) es datos, no identidad: cada paso es un `color-mix` del acento con la tinta (nada de paleta nueva; mezclar con el texto y no con el fondo aleja las porciones de la tarjeta en los dos temas), la identidad real la lleva la etiqueta con su porcentaje escrito, y la serie se numera **por clase, no por orden en pantalla**: esconder el efectivo no puede recolorear el resto.

### Semánticos (estado)

- **Rojo alarma** (`#FF3B30`), **Naranja prevención** (`#FF9500`), **Verde confirmación** (`#34C759`): solo estado. Como letra no pasan AA en claro; el estado va en el borde, el punto o la marca.
- **Ámbar borde** (`#B45309` claro / `#FF9500` oscuro): el borde del aviso, con un token propio porque un borde pide 3:1 contra dos fondos y el naranja de relleno da 2,20:1.

### La excepción del mosaico (tratamiento «Salón», elegido por el usuario · 2026-11-19)

El mosaico de Cartera es la pieza de comparación que el usuario eligió entre tres tableros medidos: **pared neutra cálida** con **pieza clara de porcelana** y texto oscuro; el verde de página se retiró (era el dolor del usuario: «no se apreciaba bien nada»). Estados: **Verde bosque** (`#1B6E33` claro / `#3ED17A` oscuro) y **Carmín** (`#B3261E` / `#FF6B5F`), por borde superior de 3 px, signo escrito (+/−) y flecha, nunca solo por color. Tokens propios del mosaico: lienzo **Lino** (`#E9E4DB` / `#16161A`), pieza **Porcelana** (`#FAF8F3` / `#26262B`), borde piedra (`#6E6A62` / `#8F8F97`), y tres niveles de texto de pieza (`0.88` / `0.66` / `0.60` de opacidad; el tercero es la tinta remota del «—» sin dato). Pares medidos: texto sobre porcelana 15,53:1, estados sobre porcelana 5,95/6,16:1, borde contra lino 4,25:1 (superan AA como texto y 3:1 como borde); ΔE76 entre estados: 179,8 claro / 113,9 oscuro. Fuente: `tokens.css` + `tests/test_tokens_contraste.py`, que mide toda la familia.

### Named Rules

**La Regla del Texto Oscuro.** Toda superficie rellena lleva texto oscuro, nunca blanco: el acento da 4,02:1 con blanco y AA pide 4,5. Un botón verde con texto blanco incumple aquí; el botón primario es casi negro con texto blanco hoja.

**La Regla del Acento Raro.** Un solo acento y con apetito contenido: la selección de navegación se marca con un lavado del 10 % de tinta y una barra de 3 px, no con un relleno de acento. Su rareza es lo que le da voz.

**La Regla del Tinte Bajo.** Cada tinte es un `color-mix` al 10 % de un token con el fondo (30 % sobre la capa en oscuro). Distingue bloques, no compite con el contenido; el tinte nunca sustituye al estado.

## Typography

**Display Font / Body Font:** pila del sistema (`-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'Inter', system-ui, sans-serif`). Sin webfonts: la estación no carga nada externo.
**Label/Mono Font:** `SF Mono, JetBrains Mono, ui-monospace` para cifras, fechas, rutas y metadatos.

**Carácter:** tipografía de instrumento: neutra, sin personalidad que estorbe, con la escala haciendo toda la jerarquía. отношению peso y tamaño mandan; el color nunca compite.

### Hierarchy

- **Display** (700, 76 px, línea 1, -0.04 em, tabular): la cifra protagonista. Una por pantalla; no es texto, no se usa para leer.
- **Headline** (700, 34 px, -0.02 em): título de página (`h1`).
- **Title** (700, 28 px, -0.02 em): encabezado de sección (`h2`).
- **Subtitle** (600, 22 px, -0.01 em): título de panel o bloque.
- **Body** (400, 15 px, 1.5): cuerpo. Medida de lectura acotada a 62ch en Lector y resúmenes.
- **Label** (600, 12 px, 0.04 em, versalitas): etiquetas de formulario y encabezados de lista.
- **Mono** (400, 13 px): cifras tabulares, fechas, códigos; también metadatos al pie (12 px en terciario).

### Named Rules

**La Regla de la Cifra Protagonista.** El 76 px es un rol, no un tamaño: un número que manda por pantalla, una sola vez. Todo lo demás que parezca importante baja a 34. El rol tiene dos toques: mono con `tabular-nums` en el widget del clima de la portada (`.grados`), sans en la vista completa del clima (`.hoy-grados`), y la unidad va en superíndice a 22 px.

### La escala en móvil denso

Por debajo de 600 px la escala baja un escalón de tipografía **sobre `main`** (11 / 12 / 14 / 15 / 19 / 24 / 28 / 56), nunca sobre `:root`: la barra lateral y el menú móvil, que viven fuera del contenido, conservan su tamaño. Las tablas densas apilan cada fila y la etiqueta de columna pasa a escribirse dentro de la fila (`.etiqueta-campo`): un valor sin su etiqueta no dice qué es.

## Layout

Rejilla de escritorio en dos columnas: barra lateral de módulos (220 px; 180 px entre 900–1279) + contenido fluido con `minmax(0, 1fr)` (el mínimo 0 es doctrina: una cadena larga parte su contenedor, nunca lo ensancha). El contenido se centra con tope de 1200 px y respira 48/32 px arriba y a los lados (24/16 en móvil). Rejilla de espaciado de 4 px, siete escalones: 4, 8, 12, 16, 24, 32, 48.

- **Escritorio**: barra lateral pegajosa de 100 vh, translúcida con desenfoque de 20 px; la banda del título se pega arriba al correr y el contenido pasa por debajo.
- **< 900 px**: la barra desaparece; su lugar lo ocupa una cabecera pegajosa con menú `<details>`, mismo fondo con desenfoque.
- **Móvil (< 700–900 px)**: rejillas reducidas (días 2 columnas, datos del día 3 columnas); la franja de 24 horas se desplaza en horizontal con mínimo de 600 px en vez de encogerse.
- **Estado por módulo**: cada módulo tiñe la página con un velo al 6 % de su color (12 % en oscuro); la portada no lleva módulo y su fondo es el cielo.
- **Portada**: rejilla dos columnas (pista de 300 px + contenido fluido); si el usuario oculta los bloques de una columna, la otra ocupa el ancho entero. Los bloques se ordenan desde Opciones; el bloque del tiempo es uno más de la rejilla.

## Elevation & Depth

Profundidad tonal, no de sombra: las capas se distinguen por nivel de fondo (página → capa elevada → tinte) y por líneas de 1 px, nunca por marcos gruesos. Las sombras son un susurro: solo dos valores, y en oscuro se densifican porque el negro las come. Las barras translúcidas (lateral, banda del título) son las únicas superficies con `backdrop-filter`, y todas llevan color sólido de respaldo donde no hay soporte: nunca texto sobre un fondo que puede quedar ilegible.

### Shadow Vocabulary

- **Sombra de reposo** (`0 1px 2px rgba(0,0,0,0.05)` / oscuro `0.40`): tarjeta y fila en paz.
- **Sombra de atención** (`0 4px 16px rgba(0,0,0,0.08)` / `0.55`): hoja modal y tarjeta abierta o con hover.

### Named Rules

**La Regla de la Línea sobre el Marco.** La separación la hace la línea de 1 px, no el borde de la caja. El borde de un aviso es la excepción y por eso tiene token propio con contraste medido.

## Shapes

Tres radios y ni uno más: **8 px** para controles y campos, **12 px** para tarjetas y listas agrupadas, **20 px** para hojas modales. Sin esquinas continuas (se retiraron de la guía como aspiración: CSS no las soporta y la aproximación no aporta). Los bordes de relleno son de 1 px en color de línea; los bordes de estado van a la izquierda, de 3 px (aviso, gasto de persona, fila de veredicto). Las escenas del clima tienen una forma propia: trazo de 2,2 px que no escala con la caja (`vector-effect: non-scaling-stroke`), el mismo dibujo en todos los tamaños.

## Components

### Botones

Refinados y discretos: el primario no es el acento, es tinta casi negra que se retira al 86 % al pasar el puntero.

- **Shape:** radio de control (8 px), alto mínimo 44 px, relleno horizontal 16 px.
- **Primario:** fondo tinta (`--text-primary`), texto blanco hoja (`--bg-base`). AA en los dos temas.
- **Secundario:** fondo de capa elevada, texto primario, borde de 1 px en tinta diluida.
- **Hover / Focus:** opacidad 0,86 en 200 ms con curva spring; anillo de 2 px en acento con offset de 2 px (`:focus-visible`).
- **Disabled:** opacidad 0,5, cursor normal.

### Tarjetas y contenedores

- **Corner Style:** 12 px.
- **Background:** capa elevada (`--bg-raised`), tinte de módulo en la portada.
- **Shadow Strategy:** sombra de reposo; mediana solo en tarjeta de día abierta o con hover.
- **Border:** 1 px en línea de humo.
- **Internal Padding:** 24 px; cabeceras y filas propias acotan.

### Listas agrupadas (`.fila`)

La lista tipo Ajustes es el armazón de media pantalla: fila en rejilla `110px / 1fr / auto`, mínimo 44 px, separadas por línea de 1 px; columna de encabezado en versalitas de 12 px y fila de total con borde superior de 2 px.

### Inputs / Campos

- **Style:** fondo blanco hoja, borde de 1 px (línea de humo; en los formularios del tablero de gastos el borde sube a tinta diluida porque el borde es información), radio 8 px, relleno 12 px.
- **Focus:** anillo de acento de 2 px con offset.
- **Etiqueta:** versalitas 12 px; el campo vuelve a caja normal.
- **Error:** texto específico junto al campo, nunca «Error de validación».

### Navegación

Barra lateral en capa elevada: fila de icono de 16 px (SVG en línea, `currentColor`) + palabra, 44 px de alto. Inactiva en tinta diluida; al hover, primario. Activa: lavado del 10 % de tinta, peso 600 y barra interior de 3 px en el tono del módulo. Móvil: cabecera pegajosa con menú desplegable.

### Chips (persona, gasto, sección de acento)

- **Style:** píldora con fondo blanco hoja, borde de 1 px en tinta diluida, radio 8 px, mínimo 44 px; punto de 10 px con el color de persona.
- **Estado:** la casilla real va encima, transparente (`:focus-within` muestra el anillo en el chip); seleccionada, borde de 2 px en acento y peso 600. El color del estado viaja por el borde, no por el fondo.

### Aviso

Bloque que espera una decisión: tinte de prevención al 10 %, borde izquierdo de 3 px en ámbar borde, texto secundario de 13 px. Pieza de estado por antonomasia: el color va en el borde, la letra se queda en los niveles de tinta.

### Widget de la portada

Cada bloque es un módulo y su título es también la puerta al módulo: no gasta una fila de acceso. La tarjeta lleva el tinte del módulo (`.widget.tinte-*`, la excepción a "las cajas no se tiñen") y dentro el terciario se redefine a secundario: sobre el tinte medido no llegaba a AA, y así cualquier `.meta` sube sin tocar una plantilla.

- **Título:** 17 px, peso 600, tinta; icono del módulo delante en su tono, subrayado al hover en el span del enlace.
- **Padding:** 16 / 24 px.
- **Contenido:** la `.cifra` grande del módulo, `.detalle` y `.pie` para lo secundario, y el vacío como frase (no como pantalla): alineado a la izquierda, padding `8 / 0 / 0`, sin bloque de nada gris.

### Fila de veredicto (el consejo de Análisis)

Rejilla de nombre · insignia · veredicto · motivo (`1fr / auto / auto / 1,4fr`), alineada por la línea base, borde izquierdo de 3 px. Es el caso de estudio del sistema sobre el color como estado:

- **Insignia de clase:** píldora mono de 12 px, fondo blanco hoja, borde de línea de humo. Dice lo que la posición es, sin traducir ni adivinar.
- **Veredicto:** otra píldora mono de 12 px, peso 600. **Nunca lleva color de estado**: pintar "comprar" de verde afirmaría una dirección que el motivo todavía no dijo. Lo que distingue un veredicto sostenido de uno flojo es la marca o el borde, no el tono.
- **Sin respaldo:** borde izquierdo en ámbar borde, tinte de aviso y texto en tinta; más la **marca** escrita («sin respaldo», «sin auditar») en versalitas de 12 px sobre la misma pareja de borde y tinte.
- **Sin veredicto:** "Sin veredicto" en cursiva y tinta remota, sin disfraz.

### Componentes firma

- **El cielo de la portada**: la única pantalla sin módulo tiñe su fondo con el estado real del tiempo, en un degradado que pesa el doble o el triple arriba, y encima la escena SVG dibujada por JS (`aria-hidden`), visible en Portada y Clima desde una sola plantilla (`_cielo.html`). Sin previsión no hay cielo: el fondo no se inventa.
- **La franja de 24 horas**: SVG de la curva de temperatura bajo una rejilla de 24 celdas transparentes con tooltip por CSS (`:hover` y `:focus`, sin JavaScript); toggles anclados a los bordes para no salirse de la tarjeta.
- **El mosaico de la Cartera (treemap)**: dos superficies y un borde, sin tarjeta alrededor; el estado sube/baja es el único semántico que va como letra, con ΔE76 medido entre ellos.
- **Las escenas del clima**: dibujo a trazo fino 2,2 px; la paleta de cielo colorea solo el sol y las gotas, las nubes se quedan en tinta.

## Do's and Don'ts

### Do:

- **Do** jerarquizar con tamaño y peso: una cifra protagonista por pantalla y todo lo demás en su escala.
- **Do** esperar estados nombrados en todo control: hover, active, focus-visible, disabled, loading, error, seleccionado.
- **Do** mantener los 44×44 px mínimos y el foco visible de 2 px en acento.
- **Do** definir en cada pantalla los cuatro estados: vacío, cargando, error y «no disponible sin el PC».
- **Do** citar la fuente junto a la respuesta de IA, con su clasificación de datos.
- **Do** escribir en voz activa: sin muletillas, etiquetas con verbo y errores específicos junto al problema.
- **Do** apilar las tablas densas en móvil por debajo de 600 px, con la etiqueta de columna escrita en cada fila.
- **Do** elegir tono de módulo una vez en `--tono` y reutilizarlo en velo, icono del menú e icono del bloque.

### Don't:

- **Don't** usar texto blanco sobre un relleno de acento o semántico: 4,02:1, y AA pide 4,5.
- **Don't** comunicar estado solo con color: etiqueta, icono o forma siempre.
- **Don't** dar el tratamiento primario a una acción destructiva, ni más de una acción prominente por vista.
- **Don't** añadir un segundo acento, gradientes morados, brillos o glassmorphism más allá de las barras.
- **Don't** teñir las tarjetas de un módulo: el color va en la página (velo) y en el icono; el tinte de tarjeta es privativo de la portada.
- **Don't** poner emojis como iconos ni adornos en encabezados; iconografía de trazo fino, un conjunto.
- **Don't** usar guiones largos en el texto de interfaz, ni «no es X, es Y», ni adverbios de modo.
