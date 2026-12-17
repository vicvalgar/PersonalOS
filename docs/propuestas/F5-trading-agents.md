# F5 · TradingAgents aislado — propuesta de alcance

**Estado: propuesta, sin autorizar.** Y a diferencia de F6, esta propuesta **no se puede
aprobar todavía**: hay una contradicción de privacidad que tiene que resolver el usuario
antes de escribir una línea. Está en la sección «El bloqueo».

Fecha: 2026-11-08.

## Lo que el roadmap ya dice

`06_ROADMAP_Y_BACKLOG.md`:

> | **F5** · 2 sem | **TradingAgents** aislado | Un informe generado con coste medido |

El criterio de aceptación ya está escrito: **un informe generado, con el coste medido**. No
es «un agente que opera» ni «un sistema multiagente». Es un informe. Eso acota el alcance
más que cualquier documento que yo escriba.

Contexto relacionado: `docs/adr/006-contexto-por-tarea-y-escalado.md` admite un modelo chico
afinado «no antes de F5». O sea, F5 es la puerta donde se decide si hace falta un modelo
propio.

## Referencias: qué se toma y qué se descarta

Una corrida de investigación sobre repos por encima de 100 estrellas:

| Repo | ★ | Licencia | Qué es |
| --- | --- | --- | --- |
| `TauricResearch/TradingAgents` | 121.294 | Apache-2.0 | Framework multiagente que imita una firma de trading |
| `crewAIInc/crewAI` | ~60.000 | MIT | Orquestación de agentes con roles y tareas |
| `huggingface/smolagents` | ~30.200 | Apache-2.0 | Framework mínimo: el agente escribe código y llama herramientas |

**Lo que se toma**: el bucle mínimo de `smolagents` — un agente, un registro de herramientas
explícito, un paso de crítica. Nada más.

**Lo que se descarta**:

- **El grafo multiagente de TradingAgents y crewAI.** Debate recursivo, orquestador con
  estado, coste de tokens que no se ve venir. Y después no se saca.
- **Cualquier ruta de ejecución.** El agente no debe tener *ninguna* función de ejecución en
  su registro de herramientas. No es una regla de prompt que se pueda olvidar: es que la
  función no existe.
- **El estilo visual y el código.** Se lee la idea, se implementa en el idioma de este
  proyecto. Mismo criterio que en `odd/tasks/portada.md` L3.

## El bloqueo: privacidad

El informe de investigación proponía alimentar al agente con «una instantánea de posiciones
públicas». **No existen posiciones públicas.** El módulo Cartera está clasificado `private`
y el router de proveedores falla cerrado: los datos privados no salen de la máquina.

Entonces hay tres modelos posibles, y elegir uno es la decisión que desbloquea F5:

### Modelo A — Sólo datos públicos

El agente ve **tickers, precios, indicadores y tipos de cambio**. Nunca cantidades, nunca el
total, nunca el coste. Produce un análisis genérico de los instrumentos que ya tenés
mapeados.

- **A favor**: no requiere ninguna decisión de modelo local; el criterio de aceptación del
  roadmap se cumple igual; el router no se toca.
- **En contra**: el informe no sabe cuánto tenés de nada, así que no puede priorizar.

### Modelo B — LLM local

El agente ve la cartera completa, pero el modelo corre en tu máquina.

- **A favor**: el informe sí puede hablar de tu cartera.
- **En contra**: choca con Q11 (un denso ≤ 8B) y con Q7 (el portátil no tiene margen). Un
  modelo de 8B razonando sobre finanzas produce un texto que suena bien y no dice nada.

### Modelo C — Híbrido

Modelo local para lo que toca posiciones, modelo externo para el análisis de mercado público.

- **A favor**: lo mejor de los dos.
- **En contra**: dos rutas, dos costes, dos formas de fallar. Es el más caro de mantener y el
  más fácil de romper en silencio.

**Propuesta por defecto: A.** Es el único que no exige decidir antes un modelo local, y el
roadmap ya dijo que el entregable es un informe con coste medido — no un asesor que conoce
tu patrimonio.

### Decidido: modelo A, con Mistral

El usuario eligió el **modelo A** y pidió probarlo con **Mistral** («usamos mistral al menos
para probarlo si es útil»). Mistral ya está en `providers.yaml` para `internal` y `public`,
así que no hay configuración nueva.

**Lo que eso significa, escrito para que no se olvide:** el agente ve **tickers, precios,
indicadores y tipos de cambio**. No ve cantidades, ni el coste, ni el total, ni el nombre de
lo que tenés. Mistral es un proveedor externo: si el prompt llevara una posición, ese dato
saldría del equipo y violaría la regla dura 1. El router no lo permite, y el módulo tampoco
debe intentarlo.

Si en algún momento el informe tiene que hablar de **tu** cartera y no de los instrumentos,
la única salida es el modelo B: un LLM local. Eso es otra decisión, y no está tomada.

## Lo que entra

1. Un módulo removible `modules/trading/`, sin imports cruzados (ADR 003).
2. Un **informe en Markdown** renderizado por Jinja, con la misma tipografía que el resto.
3. **Coste medido y visible**: tokens de entrada y salida, latencia, y el precio en euros si
   el proveedor lo publica.
4. Herramientas de **sólo lectura** sobre datos que ya existen: precios, histórico de
   cierres, tipos del BCE.
5. Un aviso en la propia pantalla: esto es un texto generado, no una recomendación.

## Lo que NO entra

- **Ejecutar operaciones.** No hay función, no hay ruta, no hay credencial de broker.
- **Conectar con un broker.** Ni de sólo lectura.
- **Datos privados**, bajo el modelo A.
- **Debate multiagente recursivo.** Un agente y un crítico, no cinco roles discutiendo.
- **Operar en el mercado simulado.** Eso es el paper de TradingAgents, no este proyecto.
- **Programar corridas en segundo plano.** Se pide con un botón.

## Decisiones abiertas

| ID | Decisión | Propuesta por defecto | Bloquea |
| --- | --- | --- | --- |
| **P6** | Modelo de privacidad: A, B o C | **Decidido: A** — sólo datos públicos. Ver arriba | — |
| **P7** | ¿Qué herramientas además de precios? ¿Noticias? ¿Fundamentales? | Sólo lo que ya está en la base: precios, histórico, tipos. Nada nuevo que descargar | Nada |
| **P8** | ¿Cuándo corre? | A pedido, con un botón. Nunca solo | Nada |
| **P9** | ¿Dónde vive el informe? | En SQLite, con fecha y coste. No en el vault: no es conocimiento, es una corrida | Nada |
| **P10** | ¿Qué proveedor usa? | **Decidido: Mistral**, que ya sirve `internal` y `public` en `providers.yaml`. Se mide y se compara | — |

## Dependencias y coste

- **Cero paquetes nuevos** si el bucle se escribe a mano sobre el router que ya existe.
- `smolagents` (~2,5 MB, Apache-2.0) sólo si se prefiere no escribirlo. Mi recomendación: no
  agregarlo. El bucle mínimo son unas cien líneas y así no se hereda un framework.
- **Coste por corrida**: desconocido hasta medirlo, y medirlo *es* el criterio de aceptación.
  Un informe con un modelo grande sobre tres tickers debería costar céntimos; si cuesta
  euros, el diseño está mal.

## Riesgos

- **Item 3 (contratos compartidos).** El módulo usa el router, no lo cambia. Si necesita
  cambiarlo, es otra tarea y otro commit.
- **Item 1 (datos).** No escribe nada del usuario. La tabla del informe es nueva y propia.
- **Alucinación.** Un informe que suena seguro y está mal es peor que no tener informe. Por
  eso el aviso va en la pantalla, no en la letra chica.
- **Coste descontrolado.** Mitigación: tope de tokens por corrida, y el coste a la vista.

## Cómo sabemos que funciona

1. Un informe generado sobre **tres tickers reales** de la cartera.
2. El coste medido y mostrado en la pantalla del informe.
3. El módulo se puede quitar y la app arranca igual (ADR 003).
4. Con el router sin proveedores disponibles, el módulo **falla cerrado** y lo dice; no
   inventa un informe.
5. Con el modelo A, ningún dato de posición aparece en el prompt. Verificable: el prompt se
   registra y se revisa.

## Qué nos haría abandonarlo

- Si el informe no es mejor que leer el precio y el histórico, que es gratis.
- Si el coste por corrida no es trivial.
- Si para que sirva hay que darle la cartera (modelo B) y el modelo local no da la talla.

En cualquiera de los tres: se borra el módulo. El roadmap ya lo llamó «experimento acotado;
si no convence, se borra».

## Actualización Q14 (2026-11-24 / 2026-11-26)

- **Desbloqueo de cartera real (`Q14`):** el usuario autorizó explícitamente que las posiciones reales de la cartera salgan a proveedores externos de IA, manteniendo el registro obligatorio en `router_tool_call_log` (ADR 006 §1).
- **Respaldo sin dependencia única de Mistral:** `modules/trading/respaldo.py` soporta el escalado explícito por la cadena `groq → openrouter → gemini` cuando Mistral no está disponible, y `consejo_posiciones(..., incluir_cartera=True)` permite incluir las posiciones reales en el consejo principal desde `trading.html`.
