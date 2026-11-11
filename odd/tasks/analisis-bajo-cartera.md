# El análisis, debajo de la cartera

Estado: **abierta** (2026-11-11). Rama `slice/17-analisis`. Alcance: la entrada de
Análisis en la navegación, la pantalla del consejo y su botón de corrida. No se
toca el motor de análisis ni el de cartera.

Hoy Análisis es el octavo enlace de la barra, con Finance y Lector en medio, y en
la pantalla del consejo el botón que corre el modelo vive al final del documento,
después de la lectura de redes. Las posiciones de la cartera salen repartidas en
tres secciones por veredicto, así que «lo que tengo» no se lee en ningún sitio.

## Specs

**S1 — Debajo de la cartera.** «El analisis debe de estar como modulo debajo de la
cartera». En la navegación, la entrada de Análisis va inmediatamente después de
Cartera, en las dos barras (escritorio y móvil, que salen de la misma macro).

**S2 — Mis posiciones, más fácilmente.** «mis posiciones que ya tengo deben de
mostrarse más facilmente». En la pantalla del consejo, lo que el usuario tiene se
lee en una lista propia y seguida —instrumento, ticker, clase y veredicto—, antes
de las secciones por veredicto. Una posición que no está en la cartera no entra en
esa lista. No se inventa ningún dato: sale de la corrida y de la composición que
ya calcula el módulo.

**S3 — Un botón que analiza toda la cartera.** «incluyen un boton que muestre toda
mi cartera analizada». El botón que corre el consejo se ve en la cabecera de la
pantalla, no al final del documento. Sigue avisando de lo que cuesta antes de
pulsarlo.

**S4 — Aviso si ya se ha hecho hoy.** «COn un aviso si ya se ha hecho en el día».
Si la última corrida es de hoy, la cabecera lo dice con su hora, y el botón pasa a
leerse como una nueva corrida, no como la primera.

## Tasks

- **T1 · S1 · inline · —** Orden del registro de módulos: `trading` justo después
  de `cartera`. Sin tocar la macro de navegación, que ya recorre el registro.
- **T2 · S2 · worker · —** La lista de lo que tienes en `trading.html`, antes de
  las secciones por veredicto, con su CSS en `tokens.css`.
- **T3 · S3-S4 · worker · —** Cabecera del consejo: botón arriba, aviso de la
  corrida de hoy con su hora, y el aviso de coste antes del botón.

## Log

**L1.** «El analisis debe de estar como modulo dejabo de la cartera y mis
posiciones que ya tengo deben de mostrarse más facilmente, incluyen un boton que
muestre toda mi cartera analizada. COn un aviso si ya se ha hecho en el día.» —
el usuario, 2026-11-11.
