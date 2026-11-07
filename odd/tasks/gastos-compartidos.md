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
| T1 | Tokens: `--persona-1..4` y arreglar `--text-tertiary`, que no cumple AA | S3, S5 | inline | — |
| T2 | Servicio: repartir entre participantes y liquidación mínima | S6, S7 | worker | — |
| T3 | Pantalla Tricount en `/modulo/finance` según el tablero 01 | S1, S2, S5, S6, S7 | worker | — |
| T4 | Mover lo personal a `/modulo/finance/personal` | S8 | worker | — |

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

L6. Pendiente anotado, no resuelto: los demás puntos del pedido de L1 siguen
    abiertos y no entran en esta feature. Son: el clima sin imágenes, renombrar
    «Captura» a «Notas», el gráfico resumen de cartera, explicar «asignar
    ticker», errores con sugerencias cuando no se encuentra un instrumento, y el
    módulo cuaderno (que el roadmap difirió a propósito).
