# VictorIA · Guía de UI (estilo Apple)

Versión 1.0 · 6-nov-2026

## Objetivo
Una interfaz sobria, legible y coherente, inspirada en las pautas de diseño de Apple, sin el aspecto genérico de «IA slop». Todo el aspecto sale de **un fichero de tokens** para que una versión nueva sea cambiar valores, no rehacer pantallas.

## 1. Principios
1. **Claridad**: jerarquía por tamaño y peso de letra, no por adornos.
2. **Deferencia**: el contenido manda; los controles se retiran.
3. **Profundidad sutil**: capas y sombras suaves, desenfoque de fondo solo en barras y hojas.
4. **Consistencia**: mismos componentes, mismos espacios, mismas reglas en todos los módulos.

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
| Sombras | Una sola escala (sm, md) | Muy suaves |
| Movimiento | 200–300 ms, curvas tipo *spring*; respetar «reducir movimiento» | |

Los valores son un punto de partida; el agente puede ajustarlos tras el experimento UI1.

## 3. Estructura y navegación
- **Escritorio**: barra lateral izquierda (módulos) + área de contenido + panel inspector opcional a la derecha. Título grande que se contrae al hacer scroll.
- **Móvil**: barra de pestañas inferior (máx. 5), hojas modales desde abajo, gestos nativos del navegador.
- Barras superiores e inferiores translúcidas con desenfoque; el resto, planas.

## 4. Componentes
- Lista agrupada tipo «Ajustes», campos de búsqueda, segmentados para vistas, interruptores, menús contextuales, hojas modales, *toasts* discretos.
- Base técnica sugerida **[R]**: componentes sin estilo (p. ej. Radix) o equivalentes accesibles, estilizados con los tokens. Evitar usar un kit con su tema por defecto sin adaptarlo.
- Iconos de trazo fino y coherentes (un solo conjunto). Sin emojis como iconos en la interfaz.

## 5. Qué evitar (lista anti-slop)
- Gradientes morados o azul-violeta, brillos y «glow».
- Tarjetas idénticas en rejilla con icono arriba y tres líneas de texto de relleno.
- Exceso de *glassmorphism*, sombras fuertes, bordes de colores.
- Encabezados con emojis, texto de ejemplo, lenguaje promocional.
- Más de un color de acento.
- Animaciones largas o que bloqueen.

## 6. Contenido y estados
- Texto breve, en español, voz neutra y precisa.
- Cada pantalla define estado vacío, cargando, error y «no disponible sin el PC».
- Las respuestas de IA muestran **la cita original** junto al texto y la clasificación de datos usada.

## 7. Accesibilidad
Contraste AA, foco visible, navegación por teclado, tamaños dinámicos, modo claro y oscuro, reducción de movimiento.

## 8. Visualización de proyectos y datos
- Diagramas (Mermaid) con el mismo tema: fuentes y colores desde tokens.
- Gráficas sobrias: una paleta corta, ejes discretos, sin 3D.

## 9. Criterio de aceptación
Cambiar el acento, la tipografía y el radio editando solo `tokens.css` y ver el cambio en todas las pantallas.
