# Compromisos (versión propuesta.html)

No lo he visto renderizado: lo he escrito y revisado a mano, sin abrir un navegador.

**Ciego, con una salvedad.** No abrí `design/`. Al leer `tokens.css` la vista me enseñó el final (líneas 1722 a 1950), con el CSS del consejo ya implementado. Usé solo la capa de variables de las líneas 5 a 133, que está limpia. Mi agrupación de los fondos por motivo se parece a esa cola y no puedo garantizar que sea independiente.

## Tres datos corregidos
1. **Gastos:** 3 movimientos. Diego debe 54,40 €: 37,80 a Ana, 15,00 a Bruno y 1,60 a Carla. Un deudor y tres acreedores, el mínimo es tres.
2. **Dólares:** 543,51 USD es el valor de hoy de las 13 posiciones. El 540,22 USD del consejo del 9 nov incluye 15 posiciones, con LMT y NOW. No se mezclan, y Cartera lo explica así. Mi versión anterior daba 540,22 como total de hoy: ese fue mi error.
3. **NVDA:** ver abajo.

## Decisión sobre NVDA
Los dos veredictos van lado a lado, cada uno con su fecha (9 nov) y la marca «sin resolver». Aparece en Mercados, en la fila del consejo y en la portada, con enlace. **No elijo uno ni los promedio:** el informe dice Mantener y el consejo comprar, y es un defecto de producto, no de datos. **Pierdo** que la pantalla no responde a «¿qué hago con NVDA?»; esa respuesta saldría de unir los dos caminos de análisis. Tampoco sé cuál de los dos se calculó antes: el brief habla de 13 horas de diferencia, pero no del orden.

## Marco
Barra lateral de 220 px, plegable a un riel de 56 px con un checkbox y `:has()`. **La mantengo** porque con nueve secciones apiladas hace de índice y de «dónde estoy», y el riel devuelve el ancho al consejo. **Pierdo** que sin JS no se resalta el enlace de la sección activa, y que el riel solo enseña los números. Plegado y tema no se guardan al recargar: en la app real serían una preferencia de servidor.

## Tema
Sistema, claro y oscuro, con tres radios y `:has()`. Sin JS no persiste.

## Pantallas
- **Portada.** Gana: responde sin un clic. Pierde: son avisos, no un resumen limpio.
- **Clima.** Barra de lluvia con línea en el 80 %, sin icono ni escena. Las barras usan `--accent`: dejé `--cielo-lluvia`, que `system.md` reserva a trazos de escenas de clima.
- **Cartera.** Sin tarta a propósito. Pierde la visión del dinero entero. Los valores no traen fecha.
- **Consejo.** Las 15 con veredicto conservan fila y motivo propio. Solo se agrupan motivos literalmente idénticos: los 13 fondos y los 2 gestionados (Revolut y MyInvestor). Efectivo y OCI1 van sueltos porque su texto es distinto. Marca ▲ ▬ ▼ además de la palabra.
- **Mercados.** Solo hay texto real en tres secciones; las otras ocho son huecos declarados. Falla sentimiento, con el mensaje literal.
- **Lector.** Texto inventado de unas 300 palabras (seis párrafos), declarado como muestra. Es un fragmento, no el capítulo, y la barra de progreso (26 párrafos) no coincide con los seis mostrados.
- **Gastos, Bandeja.** Muestras declaradas. La cuarentena en el PDF es elección mía. En Bandeja, sin títulos inventados.
- **Designer.** Mínimo e inventado: nombre, tres párrafos y seis nodos los puse yo. Dibujarlo obligaba a inventar casi todo.

## ¿El sistema o las pantallas?
Faltan dos piezas: un sello de procedencia y fecha, y una marca de «muestra». Las construí con tokens existentes. Y la escala comprar/mantener/vender no se puede ver solo con color, así que va con marca y agrupación.

## ¿La misma app?
Sí por marco y tipografía, pero con dos idiomas: tablas densas (cartera, consejo, gastos, bandeja) y una sola cosa grande (portada, clima, lector).

## Segunda ronda
- **Adaptativo.** Sin ancho fijo. Barra de 220 px desde 1280, 180 px entre 900 y 1279, y por debajo de 900 un `<details>` «Menú» arriba y una sola columna. Por debajo de 600, un escalón menos de tipografía y clima, cartera, consejo y gastos pasan a filas apiladas. No lo he probado en un navegador: no puedo prometer que no desborde a 360 px, solo que está diseñado para no hacerlo.
- **Límite del menú.** En escritorio el `<details>` se muestra siempre gracias a `::details-content`; un navegador antiguo que no lo soporte esconde el menú. En móvil, al tocar un enlace el menú no se cierra solo (sin JS): hay que volver a pulsar «Menú».
- **Clima.** Grados, viento y lluvia, enteros; las coordenadas conservan decimales. «Cuatro días por encima del 80 %» era inexacto (el jueves es 80 % justo): ahora dice «al 80 % o más».
- **Tooltip de lluvia.** Cada barra enseña su valor al pasar el ratón o al enfocarla con teclado (`data-lluvia` y `title`). La línea del 80 % pasó a `::before` para dejar libre `::after`.
- **Lector y Bandeja.** Maqueta declarada, con rótulo y controles `disabled`. Elegí (b) también para Bandeja, que tenía el mismo defecto.
- **`--cielo-lluvia`.** `system.md` lo documenta como token de escenas del clima, no de gráficos; lo cambié por `--accent` para no dejar un color fuera de uso.
- **Gastos.** Columna «Pagó» con ancho mínimo y ajuste de palabra; en pantallas estrechas baja un escalón. Los nombres del fichero son Ana, Bruno, Carla y Diego; «Salda» no aparece.
