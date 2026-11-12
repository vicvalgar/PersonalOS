# Encargo: la Portada de VictorIA

Pegá **todo este documento** en un modelo con visión. No hace falta adjuntar
nada: los tokens reales están abajo, copiados del fichero fuente.

---

## 1. Qué es VictorIA

Asistente personal modular que corre en local, en castellano. Un dashboard con
módulos: Portada, Cartera, Análisis, Clima, Notas, AvaricIA (gastos), Proyectos,
Lector, Papers y TutorIA. Tema claro y oscuro, acento elegible entre ocho presets.

**La Portada es la pantalla que se abre todos los días.** Muestra, en orden de
importancia: la fecha, el tiempo de hoy en Espartinas (Sevilla), el estado de la
cartera, lo que espera en la bandeja y lo que pide una decisión.

Stack real: HTML plano servido por FastAPI, sin framework de frontend, sin build.
Los tokens son variables CSS.

## 2. Los cuatro problemas, en palabras del usuario

1. **«A la portada le falta el fondo dinámico en función del tiempo.»** El fondo
   tiene que seguir al cielo real del día —sol, nubes, lluvia, nieve— y a la
   noche. Hoy hay un degradado que se apaga a los 45 % de la altura y se lee como
   un tinte, no como un cielo.
2. **«El banner donde pone portada es feo.»** Su propuesta: **una minisla con
   forma de móvil** (iPhone o Android) que contenga lo del tiempo, con el fondo
   alrededor. Es la pieza central del encargo.
3. **«El fondo del clima también es un poquito feo y las nubes no me gustan del
   todo.»** Las nubes actuales son un trazo fino de un solo color. Quiere algo
   mejor, sin caer en el clip-art.
4. **«Tiene minúsculas, al menos el del día de hoy, y no me gusta las
   minúsculas.»** Ningún título ni etiqueta en minúscula inicial.

## 3. Los tokens reales

No inventes colores, tamaños ni radios. Si algo no alcanza, decilo en vez de
improvisar.

### Tipografía

```
--font-sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", system-ui, sans-serif;
--font-mono: "SF Mono", "JetBrains Mono", ui-monospace, monospace;

--text-xs: 12px;  --text-sm: 13px;  --text-base: 15px; --text-md: 17px;
--text-lg: 22px;  --text-xl: 28px; --text-2xl: 34px;
--text-display: 76px;   /* cifra protagonista: la temperatura. No se usa para leer. */
```

### Espaciado y radios

```
--space-1: 4px;  --space-2: 8px;  --space-3: 12px; --space-4: 16px;
--space-6: 24px; --space-8: 32px; --space-12: 48px;

--radius-control: 8px; --radius-card: 12px; --radius-sheet: 20px;
```

### Color — tema claro

```
--accent: #007AFF;
--texto-sobre-acento: #000000;   /* sobre el acento, negro: el blanco da 4,02:1 y AA pide 4,5 */
--color-danger:  #FF3B30;
--color-warning: #FF9500;
--color-success: #34C759;
--borde-aviso:   #B45309;        /* el naranja de relleno como borde daba 2,20:1 */

--bg-base:   #FFFFFF;
--bg-raised: #F2F2F7;
--text-primary:   rgba(0,0,0,0.88);
--text-secondary: rgba(0,0,0,0.66);
--text-tertiary:  rgba(0,0,0,0.55);
--separator:      rgba(0,0,0,0.10);
```

### Color — tema oscuro

```
--accent: #0A84FF;
--texto-sobre-acento: #000000;
--borde-aviso: #FF9500;

--bg-base:   #000000;
--bg-raised: #1C1C1E;
--text-primary:   rgba(255,255,255,0.92);
--text-secondary: rgba(255,255,255,0.66);
--text-tertiary:  rgba(255,255,255,0.46);
--separator:      rgba(255,255,255,0.14);
```

### Paleta del cielo

Es trazo de dibujo, no acento ni estado. Las nubes se dibujan con
`--text-primary`; el color es el acento del dibujo, no su relleno.

```
claro:  --cielo-sol #E8A317 · --cielo-lluvia #2E7CC4 · --cielo-nieve #7FA8C9 · --cielo-nubes #6E7F8F
oscuro: --cielo-sol #F5C044 · --cielo-lluvia #5FA8E8 · --cielo-nieve #A6C9E4 · --cielo-nubes #8A9BAC
```

El cielo se mezcla sobre una base y con un velo, que cambian por tema:

```
claro:  --velo-cielo: 14%;  --cielo-base: var(--bg-base);    /* #FFFFFF */
oscuro: --velo-cielo: 22%;  --cielo-base: var(--bg-raised);  /* #1C1C1E */
```

### Tintes de bloque

Sólo dos, y son una mezcla de un token con la base, no colores nuevos:

```
claro:  --tinte-cartera: success 10% sobre --bg-base
        --tinte-notas:   accent  10% sobre --bg-base
        --tinte-dias:    cielo-sol 10% sobre --bg-base
        --tinte-aviso:   warning 10% sobre --bg-base
oscuro: los mismos al 30 % (aviso al 20 %), mezclados sobre --bg-raised
```

### Sombras y movimiento

```
claro:  --shadow-sm: 0 1px 2px rgba(0,0,0,0.05);  --shadow-md: 0 4px 16px rgba(0,0,0,0.08);
oscuro: --shadow-sm: 0 1px 2px rgba(0,0,0,0.40);  --shadow-md: 0 4px 16px rgba(0,0,0,0.55);

--dur-fast: 200ms; --dur-base: 300ms;
--ease-spring: cubic-bezier(0.32, 0.72, 0, 1);
```

## 4. Reglas de la casa

- **Un solo acento, y ninguna paleta categórica.** La identidad la lleva la
  etiqueta, no el color. No hay un color por módulo dentro de una tarjeta.
- **Sólo los tokens de arriba.** Nada de valores literales nuevos.
- **Contraste AA como mínimo en los dos temas.** El proyecto mide el contraste de
  verdad, no lo estima.
- **En oscuro el cielo se mezcla sobre `--bg-raised`, nunca sobre negro.** Sobre
  negro el cielo **restaba** luz: la portada se veía más oscura que sus propias
  tarjetas. Ese error ya se pagó una vez.
- **Un solo fichero HTML por dirección**, autocontenido: CSS, JS y SVG en línea.
  Sin URLs externas, sin CDN, sin fuentes remotas, sin imágenes remotas.
- **JavaScript está permitido** si mejora la función o la lectura, pero la
  pantalla tiene que entenderse sin él.
- **Iconos: SVG en línea de 16 px.** Nunca emojis.
- **`prefers-reduced-motion` respetado** en cualquier animación.
- **Accesible**: elementos semánticos, foco visible, `aria-hidden` en lo
  decorativo.

## 5. Contenido real para las maquetas

Nada de lorem ipsum.

- Hoy es **12 de noviembre**. Espartinas, Sevilla.
- Tiempo: **14 °C**, nubes, **20 % de probabilidad de lluvia**, máxima 18 °C,
  mínima 9 °C.
- Cartera: 16 instrumentos, valor total **48.320 €**, hoy **+1,8 %**.
- Bandeja: **2 notas** esperando.
- Una decisión pendiente: un precio que lleva días sin actualizarse.

## 6. Qué devolver

**Tres direcciones claramente distintas**, no tres variantes del mismo dibujo.
Cada una en su fichero HTML autocontenido, para 1440 × 900, y con una versión que
se sostenga a 390 px de ancho.

Para cada dirección, una línea diciendo **qué gana y qué pierde**.

Las tres resuelven los cuatro problemas; lo que cambia es la estrategia visual.

## 7. Cómo se juzga

1. ¿El fondo se lee como un cielo y no como un tinte?
2. ¿La minisla se reconoce como un móvil sin ser un mockup de móvil?
3. ¿Se entiende qué tiempo hace sin leer el texto?
4. ¿Alguien que abre la app a las 8 de la mañana sabe en cinco segundos cómo está
   el día?
5. ¿Aguanta el tema oscuro sin que el cielo reste luz?

## 8. Qué no hacer

- No rehagas la navegación lateral ni el resto de los módulos.
- No cambies la estructura de los datos: la pantalla pinta lo que el backend ya
  entrega.
- No propongas un framework ni un build.
- No uses emojis como iconos.
- No inventes una paleta.
