# ADR 003 · El dashboard como espina y los módulos como piezas enchufables

Fecha: 2026-11-06 · Estado: aceptado

## Contexto

El objetivo declarado es que VictorIA sea **un dashboard con todas las funciones integradas**. Ese es un estado final legítimo, pero es incompatible con la forma habitual de construirlo: si cada módulo se integra en el shell, el shell se vuelve el punto donde todo se toca, y el proyecto de una sola persona con 8–10 h/semana se atasca antes del tercer módulo.

La documentación ya fija dos ideas correctas: monolito modular, y cada módulo expone `commands` (escrituras idempotentes) y `queries` (lecturas). Lo que falta es la regla que hace que eso se sostenga cuando haya ocho módulos y uno esté a medio hacer.

A esto se suma el riesgo `R-A5`: la adenda añade Study, Project Designer, Markets y Fitness a un proyecto que ya tenía Core, Capture, Knowledge, Finance, Reader y Assistant.

## Decisión

El dashboard es la **espina**, no un módulo más. Cada módulo es una pieza que se enchufa a la espina y se puede desenchufar sin romperla.

### Estructura

```
modules/<nombre>/
  module.py      # contrato: commands, queries, clasificación de datos, requisitos
  models.py      # tablas propias del módulo
  service.py     # lógica, sin HTTP ni UI
  api.py         # rutas que exponen el contrato
  ui/            # panel del módulo
  tests/         # tests del módulo
```

Un solo archivo de registro (`modules/registry.py`) declara los módulos activos. Añadir un módulo toca **sólo su carpeta y esa línea de registro**.

### Reglas

1. **Un módulo se puede borrar sin romper el shell.** Si el dashboard no arranca sin un módulo, el módulo está mal hecho.
2. **Sin imports cruzados entre módulos.** La comunicación va por el bus de eventos o por el contrato. Si dos módulos necesitan hablarse directamente, lo que falta es un servicio en `core/`.
3. **Tablas propias y con prefijo.** `finance_*`, `knowledge_*`, `study_*`. Ningún módulo escribe en tablas de otro.
4. **El contrato declara la clasificación de sus datos** (`private`/`internal`/`public`, ver ADR 002). Un módulo que no la declara no se registra.
5. **El contrato declara si necesita LLM.** Si lo necesita, debe además ofrecer su ruta sin LLM (regla dura 7, verificada según ADR 004).
6. **El dashboard es usable con dos módulos.** El shell, la navegación y los estados vacíos se construyen en F1 con Core y Capture. Ningún módulo posterior puede exigir cambiar el shell.
7. **Estados vacíos y de error son parte del módulo**, no del shell. Un módulo sin estado vacío no está terminado.
8. **Un módulo a medio hacer se registra como inactivo**, no se deja a medias dentro del shell.

### Receta documentada

`docs/AÑADIR_MODULO.md` se escribe en F1 y se prueba creando un módulo de ejemplo trivial (`echo`) que se borra después. Si la receta no funciona con el módulo trivial, la arquitectura no está lista.

## Alternativas consideradas

- **Shell que conoce cada módulo.** Descartada: es la forma por defecto y es exactamente lo que hace que el proyecto se atasque.
- **Microservicios o plugins cargados dinámicamente en tiempo de ejecución.** Descartada por la regla de portabilidad y por complejidad: no hay motivo medido.
- **Monorepo con paquetes separados por módulo.** Descartada: añade gestión de dependencias internas sin beneficio para un solo desarrollador.
- **Construir los diez módulos en paralelo con subagentes.** Descartada: multiplica la superficie a mantener antes de que exista un dashboard usable.

## Consecuencias

**A favor**

- El objetivo «todo integrado» deja de ser una amenaza y pasa a ser una suma de piezas independientes.
- Un módulo atascado no bloquea a los demás.
- El dashboard está usable desde F1, con dos módulos, y cada fase añade valor visible.
- Borrar TradingAgents o cualquier experimento fallido es borrar una carpeta y una línea.

**En contra**

- Más ceremonia por módulo al principio (contrato, registro, estados vacíos).
- La regla de no imports cruzados obliga a veces a subir algo a `core/`. Es fricción sana, pero es fricción.
- El bus de eventos pasa a ser infraestructura crítica de F1, no un detalle.

## Enmienda (2026-11) · JavaScript opcional

El usuario levantó la prohibición absoluta de JavaScript (`odd/tasks/auditoria.md`): se mantiene **HTML renderizado en servidor como base** para que toda pantalla y dato sigan siendo legibles y funcionales sin JS, pero **se admite JavaScript donde mejore la funcionalidad o la visualización/lectura** (por ejemplo, interacciones del mosaico de Cartera, tarjetas/gráficos o controles de interfaz).
