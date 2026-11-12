# Encargo: la Portada de VictorIA

Brief para un modelo externo con visión. Pegá este documento y adjuntá los dos
ficheros que se nombran al final. Lo que devuelvas se integra y se mide acá.

## Qué es la app

VictorIA es un asistente personal modular que corre en local, en castellano. Un
dashboard con módulos: Portada, Cartera, Análisis, Clima, Notas, AvaricIA
(gastos), Proyectos, Lector, Papers y TutorIA. Tema claro y oscuro, con acento
elegible entre ocho presets.

**La Portada es la pantalla que se abre todos los días.** Muestra, en este orden
de importancia: la fecha, el tiempo de hoy en Espartinas (Sevilla), el estado de
la cartera, lo que espera en la bandeja y lo que pide una decisión.

## Los cuatro problemas, en palabras del usuario

1. **«A la portada le falta el fondo dinámico en función del tiempo.»** El fondo
   tiene que seguir al cielo real del día —sol, nubes, lluvia, nieve— y a la
   noche. Hoy hay un degradado arriba que se apaga a los 45 % de la altura y se
   lee como un tinte, no como un cielo.
2. **«El banner donde pone portada es feo.»** Su propuesta: **una minisla con
   forma de móvil** (iPhone o Android) que contenga lo del tiempo, y el fondo
   alrededor. Es la pieza central del encargo.
3. **«El fondo del clima también es un poquito feo y las nubes no me gustan del
   todo.»** Las nubes actuales son un trazo fino de un solo color. Quiere algo
   mejor, sin caer en el clip-art.
4. **«Tiene minúsculas, al menos el del día de hoy, y no me gusta las
   minúsculas.»** Ningún título ni etiqueta en minúscula inicial. Los textos
   empiezan en mayúscula.

## Restricciones de la casa

- **Sólo los tokens del sistema.** Los colores, radios, sombras y tipografía
  salen de `ui/static/tokens.css` (adjunto). No inventes colores nuevos: si algo
  no alcanza, decilo en vez de improvisar.
- **Contraste AA como mínimo**, en tema claro y en oscuro. El proyecto mide el
  contraste de verdad, no lo estima.
- **Un solo fichero HTML por dirección**, autocontenido: CSS, JS y SVG en línea.
  Sin URLs externas, sin CDN, sin fuentes remotas, sin imágenes remotas.
- **JavaScript sí está permitido** si mejora la función o la lectura. Se prefiere
  que la pantalla se entienda sin él.
- **Contenido real, no relleno.** Nada de lorem ipsum. Usá: hoy es 12 de
  noviembre, Espartinas, 14 °C, nubes, 20 % de probabilidad de lluvia; una
  cartera de 16 instrumentos con un valor total; dos notas en la bandeja.
- **`prefers-reduced-motion` respetado** en cualquier animación.
- **Accesible**: elementos semánticos, foco visible, `aria-hidden` en lo
  decorativo.

## Qué devolver

**Tres direcciones claramente distintas**, no tres variantes del mismo dibujo.
Cada una en su fichero HTML autocontenido, pensado para 1440 × 900, y con una
versión que se sostenga a 390 px de ancho (móvil).

Para cada dirección, una línea diciendo **qué gana y qué pierde**.

Las tres tienen que resolver los cuatro problemas; lo que cambia entre ellas es
la estrategia visual, no la lista de tareas.

## Cómo se juzga

1. ¿El fondo se lee como un cielo y no como un tinte?
2. ¿La minisla se reconoce como un móvil sin ser un mockup de móvil?
3. ¿Se entiende qué tiempo hace sin leer el texto?
4. ¿Alguien que abre la app a las 8 de la mañana sabe en cinco segundos cómo
   está el día?
5. ¿Aguanta el tema oscuro sin que el cielo reste luz? En negro el cielo viejo
   oscurecía la página más que sus propias tarjetas: eso fue un error ya pagado.

## Qué no hacer

- No rehagas la navegación lateral ni el resto de los módulos.
- No cambies la estructura de los datos: la pantalla pinta lo que el backend ya
  entrega.
- No propongas un framework ni un build. Es HTML plano servido por FastAPI.
- No uses emojis como iconos.

## Adjuntos

1. `ui/static/tokens.css` — los tokens reales, con los comentarios que explican
   por qué cada valor es el que es.
2. `design/system.md` — el sistema de diseño escrito, con las reglas de
   componentes.

Opcional, si querés ver el estado actual: `ui/templates/portada.html` y
`design/dashboard/01-columna-diaria.html`.
