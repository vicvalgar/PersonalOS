# Gastos compartidos (Tricount) como pantalla principal

Rehacer Finance alrededor de lo único que el usuario quiere usar a diario: un
grupo, gente, gastos, y quién le debe a quién. Lo personal (cuentas, categorías,
presupuesto) pasa a una página secundaria.

## Specs

S1. El modelo mental del usuario es Tricount, no un gestor de finanzas.
    Verbatim: «Yo lo que quiero sobre todo es como un tricount.»

S2. La pantalla actual no se entiende. Verbatim: «finanzas también me parece un
    lío Y poco entendible».

S3. El aspecto es pobre y sin color. Verbatim: «en sí la página está un poco fea
    la verdad Le falta colores».

S4. El céntimo del reparto se redondea **en pantalla**, nunca en el dato.
    Verbatim: «Lo redondea». La base sigue guardando partes que suman el importe
    exacto (`sum(split) = amount`, S2 del documento de Finance); la vista muestra
    una cifra redondeada y la marca como aproximada cuando no es exacta.

S5. La dirección visual elegida es la 01. Verbatim: «me gusta el de Tarjetas
    cálidas». Fuente: `design/gastos-compartidos/01-tarjetas-calidas.html`.

S6. Al añadir un gasto se elige **quién pagó** y **quiénes participan**. Hoy el
    reparto es siempre entre todos los miembros, y eso no es Tricount: en una
    cena de cinco puede haber pagado uno y cenado tres.

S7. El resultado se muestra como **quién debe a quién con el menor número de
    transferencias**, no como un saldo por persona que hay que interpretar.

S8. Lo personal no desaparece: se mueve. Cuentas, movimientos, categorías,
    presupuesto y deudas pasan a `/modulo/finance/personal`.

## Tasks

| ID | Qué | Specs | Ruta | Commit |
| --- | --- | --- | --- | --- |
| T1 | Tokens: `--persona-1..4` y arreglar `--text-tertiary`, que no cumple AA | S3, S5 | inline | 3af4411 |
| T2 | Servicio: repartir entre participantes y liquidación mínima | S6, S7 | worker | a177cc0 |
| T3 | Pantalla Tricount en `/modulo/finance` según el tablero 01 | S1, S2, S5, S6, S7 | worker | 9be43a9 |
| T4 | Mover lo personal a `/modulo/finance/personal` | S8 | worker | 9be43a9 |

## Log

L1. Pedido del usuario, verbatim: «No sé donde está el resto de modulos de
    VictorIA? Ej cuaderno? El clima se ve feo poco estetetico sin imagenes.
    Captura se deberia de llamar notas en todo caso? La cartera no incluye ningún
    gráfico resumen Con todas las posiciones A ver más no sé qué significa lo de
    asignar ticker Y para nuevas operaciones Ponte que no encuentra algo como sexy
    me he equivocado O es que no existe No hay recomendaciones para la entrada ?
    Por otro lado finanzas también me parece un lío Y poco entendible Yo lo que
    quiero sobre todo es como un tricount. Y en sí la página está un poco fea la
    verdad Le falta colores»

L2. Decisión de orden, 2026-11-07. Se ofrecieron tres caminos (diseño primero,
    Tricount ya, o sólo arreglos baratos) y el usuario eligió «Diseño primero,
    después Tricount». Motivo: si se rehace la pantalla antes de decidir el
    aspecto, se construye dos veces.

L3. Elección, verbatim: «1. Lo redondea y me gusta el de Tarjetas cálidas». El
    tablero elegido es `design/gastos-compartidos/01-tarjetas-calidas.html`; los
    otros dos quedan como alternativas descartadas.

L4. Consecuencia aceptada de S5: la dirección 01 propone cuatro tokens nuevos
    (`--persona-1..4`) porque el sistema tiene un solo acento y la dirección pide
    un color por persona. Se aceptan como tokens del sistema en T1, no como
    valores sueltos del tablero.

L5. Hallazgo del diseño, 2026-11-07. El tablero destapó que `--text-tertiary`
    (2,38:1) no cumple AA y que la app lo usa hoy. Se arregla en T1 porque la
    pantalla nueva no puede nacer incumpliendo.

L7. Cierre, 2026-11-07. Cuatro tareas, 428 tests. Verificado de punta a punta por
    la API con el caso del tablero: los cuatro gastos entran con sus repartos
    exactos (1180×4, 2000×3, 1457/1458/1458/1457, 375×2), el total marca 173,00 €
    y la pantalla responde «Con 3 transferencias el grupo queda a cero» con
    Abraham→Marta 31,93, Abraham→Luis 10,69 y Ana→Luis 2,93. La marca «≈»
    aparece sólo en Luz, que es la única con partes distintas.

L8. Hallazgos de T3 que se aceptaron sin pedirlos: la plantilla usaba `.btn` sin
    que existiera estilo, y el borde de los campos iba en `--separator`, que no
    llega al 3:1 que WCAG 1.4.11 pide para elementos no textuales. Ambos
    corregidos con tokens. Y el importe de una liquidación no lo manda el botón:
    se lee de `liquidacion_minima`, así que la pantalla no puede inventarlo.

L9. El worker de T3 se colgó a los 4 minutos de una llamada de shell, pero el
    código estaba terminado: 428 tests en verde. Se verificó el flujo completo a
    mano antes de commitear. Un timeout del worker no significa trabajo a medias;
    comprobarlo cuesta menos que rehacerlo.

L6. Pendiente anotado, no resuelto: los demás puntos del pedido de L1 siguen
    abiertos y no entran en esta feature. Son: el clima sin imágenes, renombrar
    «Captura» a «Notas», el gráfico resumen de cartera, explicar «asignar
    ticker», errores con sugerencias cuando no se encuentra un instrumento, y el
    módulo cuaderno (que el roadmap difirió a propósito).
