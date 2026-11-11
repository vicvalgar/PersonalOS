# Brief ciego · VictorIA, la app entera

**Qué es esto.** Un encargo de diseño de la interfaz completa. Léelo entero antes de escribir una línea de HTML.

**La condición: es a ciegas.** En el repo hay dieciocho tableros ya dibujados para cinco de estas pantallas. **No los abras.** Tampoco mires `design/consejo-posiciones/`, `design/clima/`, `design/dashboard/`, `design/cartera-resumen/` ni `design/gastos-compartidos/`. Si los ves, tu trabajo deja de ser una segunda opinión y pasa a ser una variante de lo que ya hay. La gracia es que la tuya sea tuya.

Sí puedes —y debes— leer `design/system.md` y `ui/static/tokens.css`. Son el sistema de diseño de la app: tipografía, espaciado, radios, color, componentes. Tu propuesta tiene que convivir con él.

---

## 1. Qué es VictorIA

Un asistente personal que corre entero en el PC del usuario. Local-first: sin nube, sin cuentas, sin sincronización. Los datos son suyos y se quedan en su máquina.

No es un producto para vender. Es una herramienta de una sola persona que la usa a diario, y por eso el diseño puede permitirse ser denso y directo en vez de amable con un desconocido.

La interfaz son páginas HTML servidas desde Python con Jinja2. No hay SPA, no hay build, no hay framework de JavaScript. Hay un sistema de tokens en CSS y una rejilla de dos columnas: barra lateral fija a la izquierda, contenido a la derecha.

## 2. Los ocho sitios

Ocho pantallas, siete módulos y una portada que los resume.

| # | Pantalla | Qué hace | Datos |
| --- | --- | --- | --- |
| 01 | **Portada** | El resumen del día: tiempo, cartera, lo que espera decisión, acceso a los módulos | real |
| 02 | **Clima** | Previsión a siete días de Espartinas (Sevilla) | real |
| 03 | **Cartera** | Las posiciones de inversión y en qué está puesto el dinero | real |
| 04 | **Consejo** | Qué hacer con cada posición: comprar, mantener, vender | real |
| 05 | **Mercados** | El informe largo sobre un instrumento: técnico, fundamentales, noticias, debate, auditoría | real |
| 06 | **Lector** | Leer un documento en voz alta, con cola y progreso | **de ejemplo** |
| 07 | **Gastos compartidos** | Quién pagó qué en un piso y quién debe a quién | **de ejemplo** |
| 08 | **Bandeja** | Lo capturado sin organizar: enlaces, PDF, notas | **de ejemplo** |

**Por qué cuatro son de ejemplo.** La app tiene siete módulos construidos, pero cuatro de ellos todavía no tienen ni un dato guardado: el lector no ha abierto un documento, los gastos compartidos no tienen ni un grupo, la bandeja no tiene capturas y el diseñador de proyectos no existe todavía. Diseñar esos cuatro con datos inventados es inevitable; lo que no es inevitable es **disimularlo**. Cada uno lleva su ejemplo declarado en la sección 6 y tiene que verse en la pantalla que es una propuesta, no una foto.

## 3. El marco

Esto es lo único de la app que **nadie ha diseñado todavía**. Hay dieciocho tableros de pantallas y cero del marco. Existe en código como una rejilla de dos columnas y está descrito en tres viñetas de un documento, pero nunca se dibujó.

El marco tiene que resolver, y son requisitos, no formas:

1. **Siete módulos, un solo sitio.** El usuario salta entre clima, cartera y lector varias veces al día. La navegación tiene que decir dónde está sin ocupar el sitio del contenido.
2. **El contenido manda.** El consejo tiene 32 filas con motivos largos; el lector tiene una sola columna de texto. El marco tiene que aguantar los dos sin quedarse corto en uno ni ahogar al otro.
3. **Se usa en el PC, de día y de noche.** Modo claro y oscuro, los dos completos.
4. **Densidad de herramienta, no de folleto.** El usuario es una persona que mira esto todos los días. No hace falta explicarle qué es cada cosa cada vez.

## 4. Lo que el usuario tiene que poder hacer

Estas son las preguntas reales, y son el criterio con el que se va a juzgar el juego entero:

1. **Abrir la app y saber qué pasa hoy.** Sin hacer clic en nada: si va a llover, cómo va la cartera, qué espera una decisión.
2. **Encontrar la única posición que dice «vender»** entre 32, sin recorrer 32 filas.
3. **Saber qué no se pudo analizar y por qué.** De 32 posiciones, 17 no tienen veredicto, y por tres motivos distintos que no significan lo mismo.
4. **Leer un informe largo sin perder el hilo**, y ver de un vistazo qué secciones fallaron.
5. **Saltar de la cartera al consejo y del consejo al informe** sin teclearse una URL.
6. **Saber de cuándo es cada dato.** El consejo es una foto del 9 de noviembre; la cartera cambió después. Un dato sin fecha es un dato que miente.

## 5. Los datos reales

### 5.1 · Portada

Lo que hay que resumir hoy:

- **Clima**: 20,2 °C de máxima y 17,3 °C de mínima, **99 % de probabilidad de lluvia**, viento de 21,6 km/h. Y no es un día suelto: llueve toda la semana.
- **Cartera**: 30 posiciones. 1.651,94 € en la parte en euros; 13 posiciones en dólares quedan fuera del reparto porque no hay tipo de cambio guardado.
- **Consejo**: 32 posiciones, 15 con veredicto (6 comprar, 8 mantener, 1 vender), 17 sin analizar. Del 9 de noviembre.
- **Notas pendientes**: 0. **Decisiones esperando**: 0.

Una portada con cuatro bloques vacíos y dos llenos tiene que decir la verdad sobre eso, no rellenar el hueco.

### 5.2 · Clima

Espartinas (Sevilla), 37,42 N −6,07 O. Siete días reales de Open-Meteo, del 8 al 14 de noviembre:

| Día | Máx | Mín | Lluvia | Viento |
| --- | --- | --- | --- | --- |
| 8 nov | 23,8 °C | 15,2 °C | 60 % | 14,2 km/h |
| 9 nov | 21,4 °C | 17,9 °C | 100 % | 22,0 km/h |
| 10 nov | 20,2 °C | 17,3 °C | 99 % | 21,6 km/h |
| 11 nov | 18,9 °C | 16,8 °C | 100 % | 19,8 km/h |
| 12 nov | 20,8 °C | 16,2 °C | 80 % | 16,1 km/h |
| 13 nov | 20,4 °C | 14,3 °C | 46 % | 11,0 km/h |
| 14 nov | 19,4 °C | 14,3 °C | 24 % | 12,9 km/h |

**La historia que hay que contar es una sola: llueve toda la semana.** Cuatro días por encima del 80 %, dos al 100 %, y las temperaturas no bajan de 14 °C. Siete tarjetas idénticas con un icono de nube cada una no cuentan eso. Una semana húmeda se ve de un vistazo o no se ve.

### 5.3 · Cartera

30 posiciones, cinco clases. La composición solo puede repartir **17 posiciones**, las que están en euros, porque no hay ningún tipo de cambio guardado y las 13 en dólares no se pueden convertir:

| Instrumento | Clase | Valor | Peso |
| --- | --- | --- | --- |
| Revolut Robo-advisor | gestionado | 267,00 € | 16,2 % |
| ES0173311103 | fondo | 223,83 € | 13,5 % |
| IE00BYX5MX67 | fondo | 205,61 € | 12,4 % |
| MyInvestor Cartera Automatizada | gestionado | 150,00 € | 9,1 % |
| ES0146309002 | fondo | 149,73 € | 9,1 % |
| IE0031786696 | fondo | 122,99 € | 7,4 % |
| Efectivo | efectivo | 93,00 € | 5,6 % |
| LU1223082196 | fondo | 91,32 € | 5,5 % |
| ES0165265002 | fondo | 74,80 € | 4,5 % |
| LU0374901568 | fondo | 53,32 € | 3,2 % |
| NO0013620781 | fondo | 49,71 € | 3,0 % |
| IE000N4ZYX28 | fondo | 49,16 € | 3,0 % |
| LU0273148055 | fondo | 30,85 € | 1,9 % |
| LU0082087510 | fondo | 27,39 € | 1,7 % |
| IE00064TWYK9 | fondo | 25,92 € | 1,6 % |
| LU0625737910 | fondo | 20,89 € | 1,3 % |
| OCI1 | acción | 16,42 € | 1,0 % |
| **Total en euros** | | **1.651,94 €** | **100 %** |

**Lo que falta, y es parte del problema.** Trece posiciones en dólares —AAPL, ASPI, CVX, FLY, GOOGL, LAC, NVDA, PHM, PLTR, RDW, RKLB, XAG, XPT— **no aparecen en el reparto**. Cualquier gráfico de tarta que se dibuje con las 17 de arriba está diciendo que la cartera son 1.651,94 € cuando no lo es. La pantalla tiene que decidir qué hace con eso: decirlo, o no dibujar el reparto.

**Ojo con las fechas, y esto es un aviso de verdad.** La columna `Valor` de la tabla del consejo son **valores de hoy**, no del 9 de noviembre: hoy las 13 en dólares suman 543,51 USD. Los 540,22 USD que el consejo guardó aquel día **no son comparables**, porque aquel total incluía LMT y NOW, que ya no tienes. No mezcles las dos cifras: son dos medidas de dos carteras distintas en dos momentos distintos.

Y hay **35 operaciones** guardadas, 33 compras y 2 ventas, del 19 de septiembre al 9 de noviembre.

### 5.4 · Consejo

32 posiciones con su veredicto o con el motivo por el que no lo tienen. Esta es la tabla real, y es el caso más difícil de toda la app: motivos largos, una sola «vender», 17 huecos y dos posiciones que ya no existen.

| # | Instrumento | Clase | Veredicto | Motivo | Valor | Moneda | Peso | Cierres | Auditado |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | `AAPL` | accion | **mantener** | equilibrio técnico y fundamentales sólidos, pero sin catalizadores claros a corto plazo | 75.38 | USD | sin calcular | 65 | sí |
| 1 | `ASPI` | accion | **comprar** | inicio de producción de helio y proyecciones de EBITDA positivas, pese a pérdidas actuales | 9.73 | USD | sin calcular | 65 | sí |
| 2 | `CVX` | accion | **mantener** | fortaleza financiera y dividendo atractivo, pero debilidad técnica y división institucional | 28.58 | USD | sin calcular | 65 | sí |
| 3 | `Efectivo` | efectivo | **—** | es una posición declarada (efectivo): su valor no cotiza, así que no hay serie que analizar | 93.00 | EUR | 5.6 % | 0 | — |
| 4 | `ES0146309002` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 149.73 | EUR | 9.1 % | 0 | — |
| 5 | `ES0165265002` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 74.80 | EUR | 4.5 % | 0 | — |
| 6 | `ES0173311103` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 223.83 | EUR | 13.5 % | 0 | — |
| 7 | `FLY` | accion | **comprar** | entrada en programa lunar de la NASA y repunte reciente justifican optimismo | 16.83 | USD | sin calcular | 65 | sí |
| 8 | `GOOGL` | accion | **comprar** | fundamentales robustos y descuento técnico (RSI bajo), aunque riesgos regulatorios persisten | 15.62 | USD | sin calcular | 65 | sí |
| 9 | `IE00064TWYK9` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 25.92 | EUR | 1.6 % | 0 | — |
| 10 | `IE000N4ZYX28` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 49.16 | EUR | 3.0 % | 0 | — |
| 11 | `IE0031786696` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 122.99 | EUR | 7.4 % | 0 | — |
| 12 | `IE00BYX5MX67` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 205.61 | EUR | 12.4 % | 0 | — |
| 13 | `LAC` | accion | **mantener** | potencial en litio, pero sin ingresos reportados y corrección técnica en curso | 16.66 | USD | sin calcular | 65 | sí |
| 14 | `LMT` | accion | **mantener** | backlog récord y estabilidad defensiva, pero incertidumbre política frena impulso | — | — | **ya no la tienes** | — | sí |
| 15 | `LU0082087510` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 27.39 | EUR | 1.7 % | 0 | — |
| 16 | `LU0273148055` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 30.85 | EUR | 1.9 % | 0 | — |
| 17 | `LU0374901568` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 53.32 | EUR | 3.2 % | 0 | — |
| 18 | `LU0625737910` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 20.89 | EUR | 1.3 % | 0 | — |
| 19 | `LU1223082196` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 91.32 | EUR | 5.5 % | 0 | — |
| 20 | `MyInvestor Cartera Automatizada` | gestionado | **—** | es una posición declarada (gestionado): su valor no cotiza, así que no hay serie que analizar | 150.00 | EUR | 9.1 % | 0 | — |
| 21 | `NO0013620781` | fondo | **—** | serie insuficiente: 0 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día. No tiene ticker mapeado en Cartera, así que no hay de dónde traer más | 49.71 | EUR | 3.0 % | 0 | — |
| 22 | `NOW` | accion | **vender** | caída técnica y operativa (despidos, AI disruptiva) sin señales de recuperación | — | — | **ya no la tienes** | — | sí |
| 23 | `NVDA` | accion | **comprar** | descuento del 40% respecto a máximos y liderazgo en AI, pese a escándalo corporativo | 114.73 | USD | sin calcular | 65 | sí |
| 24 | `OCI1` | accion | **—** | serie insuficiente: 15 de 20 cierres. Una tendencia necesita ventana, y la serie se construye un cierre por día | 16.42 | EUR | 1.0 % | 15 | — |
| 25 | `PHM` | accion | **comprar** | momentum alcista (RSI 63) y rally postelectoral en vivienda | 33.36 | USD | sin calcular | 65 | sí |
| 26 | `PLTR` | accion | **mantener** | crecimiento en AI empresarial, pero alta volatilidad y sentimiento polarizado | 67.09 | USD | sin calcular | 65 | sí |
| 27 | `RDW` | accion | **mantener** | backlog creciente, pero pérdidas persistentes y debilidad técnica | 15.68 | USD | sin calcular | 65 | sí |
| 28 | `Revolut Robo-advisor` | gestionado | **—** | es una posición declarada (gestionado): su valor no cotiza, así que no hay serie que analizar | 267.00 | EUR | 16.2 % | 0 | — |
| 29 | `RKLB` | accion | **mantener** | retraso en Neutron y ventas de CFO generan cautela, aunque sector espacial tiene potencial | 15.92 | USD | sin calcular | 65 | sí |
| 30 | `XAG` | materia | **comprar** | plata en tendencia alcista con debilidad del dólar como catalizador | 115.04 | USD | sin calcular | 66 | sí |
| 31 | `XPT` | materia | **mantener** | platino lateralizado sin drivers claros, pese a correlación con oro | 18.89 | USD | sin calcular | 66 | sí |

**Notas sobre la tabla, y son parte del problema:**

- `peso` es «sin calcular» en las 13 posiciones en dólares, por lo mismo que en la cartera: no hay tipo de cambio.
- `LMT` y `NOW` aparecen con «ya no la tienes». El consejo guardado es del 9 de noviembre y hoy la cartera tiene 30 posiciones, no 32. **La foto y la cartera ya no coinciden**, y la pantalla hoy no lo dice.
- `NOW` era el único veredicto «vender» de los 32. Ya se vendió. O sea: la respuesta más accionable de todo el consejo ya se ejecutó, y la pantalla sigue mostrándola.
- `cierres` es cuántos cierres hay guardados de cada instrumento. 65 o 66 en acciones y materias; 0 en los fondos. Con 20 se puede dibujar una tendencia.
- La columna `Auditado` dice si una auditoría contrastó las cifras y las citas del veredicto contra los informes de ese instrumento. Las 15 dieron que sí.

### 5.5 · Mercados: el informe

Un informe largo sobre **NVDA**, del 9 de noviembre, con valoración «Mantener». Once secciones, y son estas:

`técnico` · `fundamentales` · `noticias` · `sentimiento` · `toro` · `oso` · `riesgo` · `decisión` · `consejo` · `auditoría de cifras` · `auditoría de citas`

**Una sección falló de verdad.** La de sentimiento devuelve, literalmente:

> `Sentimiento: StockTwits respondió HTTP 403 para https://api.stocktwits.com/api/2/streams/symbol/NVDA`

El informe lo dice en voz alta en vez de rellenarlo con una suposición. **Ese es el caso de prueba de los estados de error de toda la app**: una sección que no pudo traer datos tiene que verse como una sección que falló, no como un informe roto ni como una sección vacía sin explicación.

**Y hay una contradicción entre dos pantallas que la app no resuelve.** Este informe valora NVDA como **«Mantener»**. El consejo, del mismo día y trece horas después, dice **«comprar»**. Son dos caminos de análisis distintos dentro del mismo módulo, y las dos pantallas muestran su veredicto sin saber la una de la otra. El usuario que abra las dos ve dos respuestas opuestas sobre la misma acción. Tu propuesta tiene que decidir qué hace con eso: ¿lo dice? ¿lo enlaza? ¿lo ignora? Lo que no puede es fingir que no existe.

La auditoría de cifras dice: **25 cifras auditadas en 4 textos, 0 sin respaldo.** La de citas: 0 citas auditadas. Dos resultados distintos que no deben leerse igual — «todo respaldado» y «no había nada que auditar» no son la misma noticia.

El informe tiene además su coste medido: 10 llamadas, 9.979 tokens de entrada, 1.596 de salida. Está ahí porque el usuario quiere saber lo que cuesta.

## 6. Los cuatro vacíos, con ejemplo declarado

Estos cuatro módulos existen en código y **no tienen ni un dato**. Para que se puedan dibujar, aquí va un ejemplo concreto. **No es una foto: es una propuesta.** En la pantalla tiene que quedar claro de alguna forma que ese contenido es de muestra — una marca discreta basta.

### 6.1 · Lector

Un documento abierto, leído en voz alta por un motor local. Ejemplo declarado:

- Documento: «El problema de los tres cuerpos, capítulo 4» — 1.240 palabras, 6:10 de audio estimado.
- Progreso: 34 %, párrafo 9 de 26.
- Velocidad: 1,0×. Voz local, sin red.
- Cola: 3 documentos esperando, el siguiente es «Apuntes de macroeconomía, tema 2».
- Estado: reproduciendo.

Lo que tiene que resolver: es la única pantalla que **no es una tabla**. Es tiempo, no filas. Y se usa a la vez que se hace otra cosa, así que el control tiene que estar donde se mira sin buscar.

### 6.2 · Gastos compartidos

Ejemplo declarado: grupo **«Piso»**, cuatro personas —Ana, Bruno, Carla y Diego—, cuatro gastos:

| Fecha | Qué | Pagó | Importe | Entre |
| --- | --- | --- | --- | --- |
| 2 nov | Compra semanal | Ana | 84,20 € | los cuatro |
| 5 nov | Luz | Bruno | 61,40 € | los cuatro |
| 7 nov | Cena | Carla | 96,00 € | Carla, Diego |
| 9 nov | Limpieza | Diego | 40,00 € | los cuatro |

La liquidación se resuelve en el mínimo de transferencias: **tres movimientos, no seis**. Diego debe 54,40 € en total —37,80 € a Ana, 15,00 € a Bruno y 1,60 € a Carla—. Con un solo deudor y tres acreedores, tres es el mínimo. Ese es el dato que de verdad se viene a buscar a esta pantalla.

### 6.3 · Bandeja

Ejemplo declarado: cinco capturas sin organizar.

- 3 enlaces (uno de ellos un artículo de 4.200 palabras pendiente de leer)
- 1 PDF de 12 páginas
- 1 nota suelta de 40 palabras

Un elemento está en cuarentena porque no se pudo extraer el texto. La bandeja es donde el usuario decide qué hacer con lo capturado: leerlo, archivarlo o descartarlo.

### 6.4 · Designer

El módulo que todavía no existe. Ejemplo declarado: un proyecto con nombre, un brief de tres párrafos y un diagrama de flujo de seis nodos. Si dibujarlo te obliga a inventar demasiado, **dilo en el compromiso** en vez de rellenarlo.

## 7. Restricciones duras

- **Sin JavaScript. Ni una línea.** HTML y CSS servidos desde Python. Nada de `<script>`, ni frameworks, ni CDN.
- **Sin red.** La app corre en local: nada de fuentes de Google, ni imágenes remotas, ni iconos por URL. Iconos: SVG en línea o caracteres.
- **El marco se escribe una vez.** Un solo `shell.css` y el mismo marcado de marco en las ocho páginas. Si el marco cambia entre pantallas, no es un marco.
- **Escritorio.** 1440 px de ancho. La barra lateral ocupa su sitio y el contenido el resto.
- **Castellano de España.** Nada de voseo ni de giros rioplatenses.
- **Modo claro y oscuro**, los dos completos. Si algo solo funciona en uno, dilo.
- **Los datos van dentro del HTML.** No hay llamadas: la página se sirve ya rellena.
- **Estados obligatorios**: vacío, cargando, error y no disponible. El sistema los exige y el informe de NVDA es el ejemplo real de por qué.

## 8. Qué te pido

**Un juego, no un fichero.** Ocho pantallas sueltas en un solo HTML son ocho pantallas superficiales. Esto es lo que quiero:

```
propuesta/
  shell.css          el marco, una sola vez: barra lateral, cabecera, rejilla, tokens
  index.html         el índice que enlaza las ocho
  01-portada.html
  02-clima.html
  03-cartera.html
  04-consejo.html
  05-mercados.html
  06-lector.html
  07-gastos.html
  08-bandeja.html
  compromisos.md     un párrafo por pantalla: qué gana y qué pierde
```

Cada pantalla, con los datos de arriba dentro y el marco compartido. Y `compromisos.md` no es opcional: **sin decir qué pierde cada dirección no se puede elegir ninguna.**

Y dos cosas más, que son las que de verdad quiero leer:

1. **Si crees que el problema es el sistema de diseño y no las pantallas, dilo y muestra la alternativa.** Es la respuesta más útil que puedes dar y la que casi nunca se pide.
2. **Si al dibujar las ocho descubres que no parecen la misma app, dilo.** Ese es el hallazgo, no un fallo del encargo.

## 9. Lo que no quiero

- **Datos inventados sin decirlo.** Donde falta un peso, que se vea que falta. Donde el módulo está vacío, que se vea que es una propuesta.
- **Los huecos tapados.** Las 17 posiciones sin veredicto se ven sin hacer clic en nada. La sección que falló se ve que falló. Esconder un hueco detrás de una pestaña convierte un hueco honesto en un hueco tapado.
- **Ocho apps distintas.** Si cada pantalla tiene su propia cabecera, su propio espaciado y su propia idea de la densidad, el juego falla aunque cada página esté bien.
- **Un mockup de revista.** Si el diseño se ve mejor con tres filas que con 32, no sirve.
- **Gradientes morados, brillos, tarjetas idénticas en rejilla con un icono arriba.** El sistema tiene una lista de lo que hay que evitar; respétala.

---

## Anexo · los tokens del sistema

Estos son los valores reales de `ui/static/tokens.css`: la capa de variables, tema claro y oscuro. No están las 1.800 líneas de componentes que vienen después — esos los escribes tú.

Si crees que estos valores son el problema, dilo y muestra la alternativa. Pero úsalos primero: la app entera ya está construida sobre ellos.

```css
:root {
  --font-sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", system-ui, sans-serif;
  --font-mono: "SF Mono", "JetBrains Mono", ui-monospace, monospace;

  --text-xs: 12px;  --text-sm: 13px;  --text-base: 15px; --text-md: 17px;
  --text-lg: 22px;  --text-xl: 28px;  --text-2xl: 34px;
  /* Cifra protagonista de una pantalla (la temperatura del clima). No es un
     tamaño de texto: no se usa para leer, sólo para un número que manda. */
  --text-display: 76px;

  --space-1: 4px;  --space-2: 8px;  --space-3: 12px; --space-4: 16px;
  --space-6: 24px; --space-8: 32px; --space-12: 48px;

  --radius-control: 8px; --radius-card: 12px; --radius-sheet: 20px;

  --accent: #007AFF;
  --color-danger: #FF3B30;
  --color-warning: #FF9500;
  --color-success: #34C759;
  /* El borde de un estado es un componente, no texto: WCAG 1.4.11 le pide 3:1
     contra el fondo. El naranja de relleno como borde daba 2,20:1 sobre blanco
     y 1,97:1 sobre --bg-raised, así que el aviso se veía igual que un bloque
     cualquiera. Este tono, más oscuro, da 5,02:1 y 4,50:1. */
  --borde-aviso: #B45309;

  --bg-base: #FFFFFF;
  --bg-raised: #F2F2F7;
  /* Tres niveles de texto, los tres con AA (>=4,5:1) sobre --bg-base y
     --bg-raised. El terciario estaba en 0.34 (2,38:1) y no se leía; para que
     llegue a AA tendría que igualarse al secundario, así que el secundario sube
     a 0.66 y la jerarquía se mantiene: 0.88 / 0.66 / 0.55. */
  --text-primary: rgba(0,0,0,0.88);
  --text-secondary: rgba(0,0,0,0.66);
  --text-tertiary: rgba(0,0,0,0.55);
  --separator: rgba(0,0,0,0.10);

  /* Dos tintes de fondo, y sólo dos: el bloque que debe tener presencia y el que
     espera una decisión. No son colores nuevos, son una mezcla de un token con
     --bg-base. Al 10 % los dos son lo bastante suaves para que el texto siga
     pasando AA encima: --text-primary da 14,85:1 y 15,47:1 en claro y 16,47:1 y
     15,99:1 en oscuro; --text-secondary, 6,90:1 y 7,04:1 en claro y 8,63:1 y
     8,50:1 en oscuro. El tinte nunca sustituye al estado: el color de estado
     sigue yendo en el borde, en el punto o en la marca, no en la letra. */
  --tinte-acento: color-mix(in srgb, var(--accent) 10%, var(--bg-base));
  --tinte-aviso: color-mix(in srgb, var(--color-warning) 10%, var(--bg-base));

  /* Un color por persona en los gastos compartidos. Los cuatro pasan AA sobre
     los dos fondos claros, con contrastes de 5,56, 5,43, 7,03 y 6,29. */
  --persona-1: #B4432A;
  --persona-2: #8A6300;
  --persona-3: #8E3B6B;
  --persona-4: #2F6B4F;

  --shadow-sm: 0 1px 2px rgba(0,0,0,0.05);
  --shadow-md: 0 4px 16px rgba(0,0,0,0.08);

  /* Paleta de cielo: el color de las escenas del clima. No es acento ni estado:
     es trazo de dibujo, y por eso vive aparte. Las nubes se quedan en
     --text-primary para que el color sea el acento del dibujo, no su relleno. */
  --cielo-sol: #E8A317;
  --cielo-lluvia: #2E7CC4;
  --cielo-nieve: #7FA8C9;

  --dur-fast: 200ms; --dur-base: 300ms;
  --ease-spring: cubic-bezier(0.32, 0.72, 0, 1);
}

html[data-theme="dark"] {
  --accent: #0A84FF;
  /* Sobre negro el naranja de relleno ya pasa de sobra (7,74:1), así que el
     borde conserva el color de advertencia original. */
  --borde-aviso: #FF9500;
  --bg-base: #000000;
  --bg-raised: #1C1C1E;
  --text-primary: rgba(255,255,255,0.92);
  --text-secondary: rgba(255,255,255,0.66);
  --text-tertiary: rgba(255,255,255,0.46);
  --separator: rgba(255,255,255,0.14);

  /* --tinte-acento y --tinte-aviso no se repiten aquí: se mezclan con el
     --accent, el --color-warning y el --bg-base de este tema, así que el oscuro
     ya los resuelve solo (#010D1A y #1A0F00). */

  /* Los mismos cuatro matices, aclarados hasta pasar AA sobre negro. */
  --persona-1: #D46147;
  --persona-2: #AB7B00;
  --persona-3: #BF6699;
  --persona-4: #41946D;
  /* Los mismos tres del cielo, aclarados para que se lean sobre negro. */
  --cielo-sol: #F5C044;
  --cielo-lluvia: #5FA8E8;
  --cielo-nieve: #A6C9E4;
  --shadow-sm: 0 1px 2px rgba(0,0,0,0.40);
  --shadow-md: 0 4px 16px rgba(0,0,0,0.55);
}

@media (prefers-color-scheme: dark) {
  html:not([data-theme="light"]) {
    --accent: #0A84FF;
    --borde-aviso: #FF9500;
    --bg-base: #000000;
    --bg-raised: #1C1C1E;
    --text-primary: rgba(255,255,255,0.92);
    --text-secondary: rgba(255,255,255,0.66);
    --text-tertiary: rgba(255,255,255,0.46);
    --separator: rgba(255,255,255,0.14);

    /* Los tintes tampoco se repiten aquí: se derivan de los tokens del tema. */

    /* Los mismos cuatro matices, aclarados hasta pasar AA sobre negro. */
    --persona-1: #D46147;
    --persona-2: #AB7B00;
    --persona-3: #BF6699;
    --persona-4: #41946D;
    --cielo-sol: #F5C044;
    --cielo-lluvia: #5FA8E8;
    --cielo-nieve: #A6C9E4;
    --shadow-sm: 0 1px 2px rgba(0,0,0,0.40);
    --shadow-md: 0 4px 16px rgba(0,0,0,0.55);
  }
}
```

Y los tres estados que el sistema ya contempla, para que no los reinventes:

```css
@media (prefers-reduced-motion: reduce) {
  * { transition: none !important; animation: none !important; }
}
@media (forced-colors: active) {
  .card, .fila, .aviso { border: 1px solid CanvasText; }
}
```

La regla de aceptación del sistema, que también es tuya: **cambiar el acento, la tipografía y el radio editando solo los tokens, y ver el cambio en todas las pantallas.**
