# Encargo: el rediseño de Cartera

Pegá **todo este documento** en un modelo con visión. No hace falta adjuntar
nada: los tokens reales están abajo, copiados del fichero fuente.

---

## 1. Qué es VictorIA

Asistente personal modular que corre en local, en castellano. Un dashboard con
módulos: Portada, Cartera, Análisis, Clima, Notas, AvaricIA (gastos), Proyectos,
Lector, Papers y TutorIA. Tema claro y oscuro, acento elegible entre ocho presets.

Stack real: HTML plano servido por FastAPI, sin framework de frontend, sin build.
Los tokens son variables CSS. JavaScript permitido, pero la pantalla tiene que
entenderse sin él.

## 2. La pantalla

`/modulo/cartera` es donde el usuario mira su patrimonio. Hoy, de arriba abajo:

1. **Composición** — un anillo (donut) del reparto por instrumento, con el total
   en el centro, y debajo una lista de filas: nombre, código, clase, una barra
   horizontal con el peso, y el porcentaje.
2. **Peso por clase** — una barra apilada por clase de activo, con su leyenda.
3. **Tabla de posiciones** — instrumento, ticker, clase, veredicto.
4. **Precios** — de cuándo es cada precio.
5. **Asignar ticker** y **Nueva operación** — dos formularios.

Datos reales de hoy: 30 posiciones, 16 instrumentos con ticker, 13 fondos
identificados por ISIN sin nombre, valor total en euros, y una concentración
máxima del 12,5 % en un solo instrumento.

## 3. El problema, en palabras del usuario

**«En general todo como está representado, es feote y quiero un rediseño.»**

No señaló un defecto concreto: le parece pobre la representación entera. Eso
significa que el encargo **no es arreglar un bloque**, es proponer cómo debería
verse una pantalla de patrimonio que dé gusto mirar.

Lo que sí dijo antes, y sigue valiendo:
- **«variedad de gráficos como pie chart etc y que sean interactivos»** — ya hay
  un anillo; quiere más registros visuales, no un solo tipo de gráfico.
- **«que el cuadro de peso de cada accion y el recuadro de abajo con los gráficos
  interactivos sobrarian»** — la pantalla tiene demasiado, y parte sobra.
- **«falta nombres de los fondos, no sus códigos»** — el nombre manda, el código
  es contexto.

## 4. Los tokens reales

No inventes colores, tamaños ni radios. Si algo no alcanza, decilo.

### Tipografía

```
--font-sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", system-ui, sans-serif;
--font-mono: "SF Mono", "JetBrains Mono", ui-monospace, monospace;

--text-xs: 12px;  --text-sm: 13px; --text-base: 15px; --text-md: 17px;
--text-lg: 22px;  --text-xl: 28px; --text-2xl: 34px;
--text-display: 76px;   /* cifra protagonista. No se usa para leer. */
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
--texto-sobre-acento: #000000;
--color-danger:  #FF3B30;
--color-warning: #FF9500;
--color-success: #34C759;
--borde-aviso:   #B45309;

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

### La rampa de series

La casa tiene **un solo acento y ninguna paleta categórica**. Para separar
porciones contiguas hay seis pasos que son un `color-mix` del acento con el
texto, no colores nuevos:

```
serie-1: var(--accent)
serie-2: color-mix(in srgb, var(--accent) 72%, var(--text-primary))
serie-3: color-mix(in srgb, var(--accent) 48%, var(--text-primary))
serie-4: color-mix(in srgb, var(--accent) 30%, var(--text-primary))
serie-5: color-mix(in srgb, var(--accent) 16%, var(--text-primary))
serie-6: color-mix(in srgb, var(--accent) 8%,  var(--text-primary))
```

Pasadas seis porciones la rampa se repite. **El nombre y el importe identifican
la porción, nunca el color.**

### Sombras y movimiento

```
claro:  --shadow-sm: 0 1px 2px rgba(0,0,0,0.05);  --shadow-md: 0 4px 16px rgba(0,0,0,0.08);
oscuro: --shadow-sm: 0 1px 2px rgba(0,0,0,0.40);  --shadow-md: 0 4px 16px rgba(0,0,0,0.55);

--dur-fast: 200ms; --dur-base: 300ms;
--ease-spring: cubic-bezier(0.32, 0.72, 0, 1);
```

## 5. Reglas de la casa

- **Un solo acento, ninguna paleta categórica.** La identidad la lleva la
  etiqueta, no el color.
- **Sólo los tokens de arriba.** Nada de valores literales nuevos.
- **Contraste AA como mínimo en los dos temas.** El proyecto mide el contraste de
  verdad, no lo estima.
- **Un solo fichero HTML por dirección**, autocontenido: CSS, JS y SVG en línea.
  Sin URLs externas, sin CDN, sin fuentes ni imágenes remotas.
- **JavaScript permitido** si mejora la función o la lectura, pero la pantalla
  tiene que entenderse sin él.
- **Los números mandan.** Una barra, un anillo o un color son decoración: el
  importe y el porcentaje van siempre escritos.
- **Iconos: SVG en línea de 16 px.** Nunca emojis.
- **`prefers-reduced-motion` respetado.**
- **Accesible**: elementos semánticos, foco visible, `aria-hidden` en lo
  decorativo.

## 6. Contenido real para las maquetas

Nada de lorem ipsum.

- **Total: 48.320 €**, hoy **+1,8 %**.
- 30 posiciones, 16 instrumentos con ticker, 13 fondos por ISIN.
- Concentración máxima: **12,5 %** en un solo instrumento.
- Instrumentos de ejemplo: `NVDA` (Nvidia, 12,5 %), `AAPL` (Apple, 9,1 %),
  `IE00B4L5Y983` (fondo indexado, 8,4 %), `PL=F` (platino, 4,2 %), `MSFT`
  (Microsoft, 3,8 %).
- Clases: acciones 52 %, fondos 31 %, materias primas 9 %, liquidez 8 %.
- Un precio lleva **4 días sin actualizarse**: es un aviso real, no un adorno.

## 7. Qué devolver

**Tres direcciones claramente distintas**, no tres variantes del mismo dibujo.
Cada una en su fichero HTML autocontenido, para 1440 × 900, y con una versión
que se sostenga a 390 px de ancho.

Para cada dirección, una línea diciendo **qué gana y qué pierde**.

No tienen que conservar los cinco bloques de hoy: si un bloque sobra, decilo y
quitálo. Lo que **no** se puede perder es: el total, la composición con sus
proporciones, el peso por clase, las posiciones y el aviso de un precio viejo.

## 8. Cómo se juzga

1. ¿Da gusto mirarla? Ése es el encargo, no un extra.
2. ¿Se entiende el patrimonio en cinco segundos sin leer todo?
3. ¿Se distingue qué pesa mucho de qué pesa poco, sin depender del color?
4. ¿Aguanta 30 posiciones sin volverse una lista interminable?
5. ¿Aguanta el tema oscuro sin que los gráficos se hundan en el negro?

## 9. Qué no hacer

- No rehagas la navegación lateral ni los otros módulos.
- No cambies la estructura de los datos: la pantalla pinta lo que el backend ya
  entrega.
- No propongas un framework ni un build.
- No uses emojis como iconos.
- No inventes una paleta.
