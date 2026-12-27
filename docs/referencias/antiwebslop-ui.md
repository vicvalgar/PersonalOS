# Guía operativa de UI · Curación de Anti Web Slop

Referencia: [antiwebslop.com/glosario](https://antiwebslop.com/glosario) (36 patrones).
Complementa a [`DESIGN.md`](../../DESIGN.md) («Billete Dólar · Libro Mayor»).

PersonalOS es una **estación local de trabajo diario**, no una landing de marketing.
Se adoptan **13 patrones** con criterios comprobables y se descartan los otros **23**.

## Patrones adoptados (13)

| Patrón | Regla operativa en PersonalOS |
| --- | --- |
| **Above the fold** | Revisar `390×844`, `1440×900` y `1920×1080`: el dato real entra en la primera pantalla sin alturas fijas ni flechas de scroll. |
| **Bento grid** | Una cosa por bloque; nada de tarjetas repetidas con relleno; una columna por prioridad en móvil. |
| **Card** | **Nunca una tarjeta dentro de otra** (`.card .formulario` y `.panel .formulario` van planos). |
| **CTA** | Un solo botón primario por vista; verbo + resultado; objetivos táctiles `≥ 44×44 px`. |
| **Navbar** | Destinos agrupados semánticamente (`Hoy`, `Finanzas`, `Conocimiento`, `Sistema`) respetando el orden configurable; `aria-current="page"`. |
| **Hamburger menu** | Botón «Menú» `≥ 44×44 px`, barra móvil compacta, `<details>`/`<summary>` nativo sin JS. |
| **Sticky header** | `scroll-margin-top` en destinos de ancla (`24px` escritorio / `76px` móvil bajo cabecera sticky). |
| **Accordion** | `<details>`/`<summary>` nativos con indicador `+`/`−` claro y área táctil `≥ 44px`. |
| **Tabs** | Scroll horizontal claro en móvil y estado activo distinguido más allá del color (`aria-current`/`aria-pressed` + borde y peso). |
| **Hover** | Todos los `:hover` dentro de `@media (hover: hover) and (pointer: fine)` con paridad en `:focus-visible`; sin hover en filas no clicables. |
| **Microinteraction** | Feedback de 160 ms sin rebote; avisos `.aviso` con `role="status" aria-live="polite"` (o `role="alert"` en errores). |
| **Page transition** | `@view-transition { navigation: auto; }` en CSS puro (200 ms, apagado con `prefers-reduced-motion: reduce`). |
| **Number counter** *(solo rigor)* | Sin animar cifras; `tabular-nums`, unidad y fecha/fuente siempre visibles. |

## Cielo real de Portada y Clima

El fondo de Portada y Clima (`.cielo-capa` `z-index: -2` + `.cielo-fondo` `z-index: -1`) es la única superficie atmosférica con degradado de cielo; refleja el estado real devuelto por `tiempo.cielo` (`sol`, `nubes`, `lluvia`, `nieve`, `data-noche`). Si no hay previsión, no se dibuja nada (sin inventar nubes).

## Patrones descartados (23)

- **Marketing / decorativos (19)**: `3D website`, `Cursor trail`, `Custom cursor`, `Dither and pixels`, `Footer`, `Hero`, `Marquee`, `Parallax`, `Preloader`, `Scroll reveal`, `Scrollytelling`, `Shared element`, `Social proof`, `Split text`, `Stacking cards`, `Sticky scroll`, `Text reveal on scroll`, `Typewriter effect`, `Zoom on scroll`.
- **Condicionales (4)**: `Modal` (solo `<dialog>` nativo), `Carousel` (evitar; `scroll-snap` manual), `Horizontal scroll` (solo series ordenadas), `Drag and drop` (botones `Subir`/`Bajar` sin JS).
