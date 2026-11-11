# El marco adaptativo: barra lateral y menú móvil

Estado: **abierta** (2026-11-10). La dirección visual es `design/claude/v2/v2.1/propuesta.html`, aprobada por el usuario tras medirla. El alcance es solo el **marco**: la barra lateral, la cabecera y la rejilla. Las pantallas ya existen y no se rehacen.

Hoy `.shell` es `grid-template-columns: 220px 1fr` y **ninguna media query la toca**: la barra nunca se pliega y en un móvil de 360 px se come 220. Es el único hueco real de la interfaz — hay 18 tableros de pantallas y cero del marco.

## Specs

**S1 — Ancho de la barra por tramo.** «Le falta. que ocupe la totalidad de la pantalla, o mejor dicho que sea adaptativa, ya que ahora mismo no lo es.» (el usuario, 2026-11-10). De 1280 px para arriba, 220 px. Entre 900 y 1279, 180 px. El contenido ocupa el resto y nunca se comprime por debajo de su mínimo.

**S2 — Por debajo de 900 px, menú.** La barra desaparece y en su lugar va un `<details>` rotulado «Menú» en una cabecera superior, a ancho completo. Al desplegarse, el panel ocupa el ancho completo y los enlaces se leen enteros. Sin JavaScript: el proyecto es cero-JS en las pantallas.

**S3 — Nada desborda.** A 360, 500, 900 y 1440 px de ancho, `document.documentElement.scrollWidth` no puede superar `clientWidth`. Se mide, no se supone.

**S4 — Por debajo de 600 px, densidad.** Un escalón menos de tipografía, y las tablas densas —clima, cartera, consejo, gastos— pasan a filas apiladas en vez de scroll horizontal. No se esconde ningún dato necesario para decidir.

**Fuera de alcance, a propósito:** plegar la barra a un riel de 56 px con la elección persistida. Necesita un almacén de preferencias de servidor que todavía no existe, y ese almacén es el panel de opciones. Hacerlo aquí sería inventarlo dos veces.

## Tasks

- **T1 · S1 · inline · `17e89bc` — HECHA.** Media queries del ancho de la barra en `ui/static/tokens.css`: 220 px desde 1280, 180 px entre 900 y 1279. Sin tocar el marcado. Además `.shell` pasa a `minmax(0, 1fr)`: con `1fr` el mínimo del carril es `auto` y una cadena larga sin punto de corte desborda la página.
- **T2 · S2 · inline · `17e89bc` — HECHA.** Menú `<details>` en `ui/templates/base.html` para menos de 900 px. Los enlaces se escriben una vez en la macro `navegacion()` y se pintan dos; el que no se ve queda en `display:none`. **No se usa `::details-content`**: en un navegador que no lo soporte escondería el menú también en escritorio, que es peor que no plegarlo.
- **T3 · S4 · worker · `17e89bc` — HECHA.** Filas apiladas y un escalón de tipografía por debajo de 600 px en las cuatro pantallas densas. El escalón se declara sobre `main`, así que la barra y el menú conservan su tamaño. Se retiró la regla de 640 px que escondía `.composicion-valor` y `.composicion-carril`: ocultaba el valor en euros, que es el dato que decide.
- **T4 · S3 · worker · `17e89bc` — HECHA.** Medición con Chrome headless: cero desbordamiento en 20 combinaciones (cinco pantallas × 360, 500, 900 y 1440), más 600, 620, 640, 700 y 899. Chrome no baja de 500 px de ventana, así que las filas de 360 se midieron con viewport real 500 y así se declaran.

## Log

**L1.** «Le falta. que ocupe la totalidad de la pantalla, o mejor dicho que sea adaptativa, ya que ahora mismo no lo es.» — el usuario, 2026-11-10, sobre la propuesta de Claude.

**L2.** «Sustituye sí porfavor» — el usuario aprueba que `v2.1` pase a ser la referencia visual de la app. No es una reescritura: la mayor parte de las pantallas ya está implementada y no cambia.

**L3.** Medido antes de empezar, sobre la propuesta: cero desbordamiento a 1440, 900 y 500; menú móvil a ancho completo (panel 500/500 a 500 px, 868/868 a 884). Tres mediciones anteriores de esta sesión fueron falsas por medir objetos que no estaban en el estado supuesto — un 403 de Cloudflare que era del transporte, un `className` recortado que ocultó el `.n` del `nowrap`, y un `<details>` cerrado que devolvía un ancho inventado. Antes de creer una medición, comprobar que el objeto medido está renderizado y completo.
