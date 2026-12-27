---
name: PersonalOS / VictorIA
description: "Asistente personal local con estética de papel moneda (billete dólar) y libro mayor: algodón-lino, tinta calcográfica, doble filete editorial y cero gradientes decorativos"
colors:
  primary: "#1E563B"
  primary-dark: "#7BC496"
  texto-sobre-acento: "#F3F5EE"
  bg-base: "#E8ECE1"
  bg-raised: "#F3F5EE"
  bg-recessed: "#DDE3D4"
  text-primary: "#121E17"
  text-secondary: "#374A3E"
  text-tertiary: "#4F6356"
  separator: "#BDC7B5"
  border-strong: "#6A7B6E"
  estado-error: "#9B2C26"
  estado-aviso: "#87570E"
  estado-exito: "#1B5E3A"
  borde-aviso: "#87570E"
  cartera-up-claro: "#1B5E3A"
  cartera-dn-claro: "#9B2C26"
  cartera-canvas: "#DDE3D4"
  cartera-tile: "#F3F5EE"
  cielo-sol: "#B07A16"
  cielo-lluvia: "#2F5F7A"
  cielo-nieve: "#617F8F"
  cielo-nubes: "#5E6E66"
typography:
  display:
    fontFamily: "'Iowan Old Style', 'Palatino Linotype', 'Book Antiqua', Georgia, Cambria, serif"
    fontSize: "44px"
    fontWeight: 600
    lineHeight: 1.06
    letterSpacing: "-0.025em"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.5
  mono:
    fontFamily: "ui-monospace, 'Cascadia Mono', 'SFMono-Regular', Consolas, monospace"
    fontSize: "13px"
    fontWeight: 400
rounded:
  control: "4px"
  card: "6px"
  sheet: "10px"
---

# Design System: VictorIA / PersonalOS («Billete Dólar · Libro Mayor»)

## Principios

- **Papel moneda y tinta calcográfica**: fondo de algodón-lino `#E8ECE1`, hojas `#F3F5EE`, tinta verde-negra `#121E17` (15,61:1 sobre hoja) y acento Verde Tesoro `#1E563B` (7,80:1 con `#F3F5EE`). En oscuro, plancha de grabado `#0D1410` / `#151E18` con acento `#7BC496` (9,05:1 con `#0D1410`).
- **Editorial sin AI slop**: cero `radial-gradient`, cero tarjetas `linear-gradient`, cero sombras difusas, cero píldoras glassmorphism, cero arcoíris de iconos en la barra lateral y cero cejas `ALL CAPS`.
- **Doble filete de imprenta**: la cabecera de cada vista cierra con `3px double` en `--ui-line-strong`.
- **Tipografía local (cero CDN)**: Serif editorial (`Iowan Old Style`, `Palatino Linotype`, `Georgia`) para `.marca` y `h1`; Sans tabular (`font-variant-numeric: tabular-nums`) para cuerpo, cifras y tablas.
- **Iconos monocromos**: todos los enlaces de navegación van en tinta diluida; solo el enlace activo se destaca con lavado suave, filete izquierdo de `2px` e icono en `--accent`.
- **Acento configurable**: `app.css` referencia `--accent` y `--texto-sobre-acento` desde `tokens.css`, de modo que los 8 presets de `/opciones` (`actual` = Verde billete) funcionan en toda la app.

## Paleta medida (WCAG AA / AAA)

### Tema claro (*Cotton-Linen Currency Stock*)

| Rol | Token | Valor | Contraste |
| :--- | :--- | :--- | :--- |
| Fondo base | `--bg-base` / `--ui-bg` | `#E8ECE1` | Lienzo base |
| Hoja elevada | `--bg-raised` / `--ui-surface` | `#F3F5EE` | Filete 1 px |
| Receso | `--ui-surface-2` | `#DDE3D4` | Inputs, cabeceras de tabla |
| Tinta primaria | `--text-primary` | `#121E17` | 15,61:1 en hoja / 14,31:1 en fondo |
| Tinta secundaria | `--text-secondary` | `#374A3E` | 8,64:1 en hoja / 7,92:1 en fondo |
| Tinta terciaria | `--text-tertiary` | `#4F6356` | 5,88:1 en hoja / 5,39:1 en fondo |
| Filete | `--separator` | `#BDC7B5` | Separadores internos |
| Borde estructural | `--ui-line-strong` | `#6A7B6E` | 3,75:1 contra fondo |
| Acento principal | `--accent` | `#1E563B` | 7,80:1 con `#F3F5EE` |
| Positivo / Negativo / Aviso | `--cartera-up` / `--cartera-dn` / `--borde-aviso` | `#1B5E3A` / `#9B2C26` / `#87570E` | 7,05 / 6,87 / 5,62:1 |

### Tema oscuro (*Vault Engraving Plate*)

| Rol | Token | Valor | Contraste |
| :--- | :--- | :--- | :--- |
| Fondo base | `--bg-base` / `--ui-bg` | `#0D1410` | Plancha calcográfica |
| Placa elevada | `--bg-raised` / `--ui-surface` | `#151E18` | Filete 1 px |
| Receso | `--ui-surface-2` | `#1D2A22` | Inputs, cabeceras de tabla |
| Tinta primaria | `--text-primary` | `#E8ECE1` | 14,23:1 en placa / 15,58:1 en fondo |
| Tinta secundaria | `--text-secondary` | `#A7B8AC` | 8,20:1 en placa |
| Tinta terciaria | `--text-tertiary` | `#829588` | 5,37:1 en placa |
| Acento principal | `--accent` | `#7BC496` | 9,05:1 con `#0D1410` |
| Positivo / Negativo / Aviso | `--cartera-up` / `--cartera-dn` / `--borde-aviso` | `#6DCB8F` / `#EE7D75` / `#E2B45C` | 8,60 / 6,36 / 8,87:1 |

## Criterios operativos de interacción (Anti Web Slop)

Referencia curada de los 13 patrones aplicables de `antiwebslop.com/glosario`: [`docs/referencias/antiwebslop-ui.md`](docs/referencias/antiwebslop-ui.md).

- **Hover y teclado**: envolver los `:hover` en `@media (hover: hover) and (pointer: fine)`, no aplicar hover a filas no interactivas y replicar el estado en `:focus-visible`.
- **Sin tarjetas anidadas**: formularios o subbloques dentro de `.card` o `.panel` van planos.
- **Anclas bajo cabecera sticky**: `[id]` define `scroll-margin-top` (`24px` escritorio / `76px` móvil).
- **Feedback accesible**: `.aviso` lleva `role="status" aria-live="polite"` (o `role="alert"` en errores).
- **Transiciones y movimiento**: `@view-transition { navigation: auto; }` en CSS puro (200 ms), desactivado bajo `prefers-reduced-motion: reduce`.
- **Cielo en tiempo real**: `.cielo-capa` (`-2`) y `.cielo-fondo` (`-1`) son la única superficie atmosférica; muestran `sol`, `nubes`, `lluvia`, `nieve` y `data-noche` cuando hay previsión (y se omiten cuando no la hay).
