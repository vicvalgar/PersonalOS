# ADR 004 · Testing por riesgo y evaluación de recuperación

Fecha: 2026-11-06 · Estado: aceptado

## Contexto

El paquete no menciona estrategia de testing en ningún sitio. La definición de hecho (`00` §8) pide «prueba mínima o pasos de verificación documentados», que es una intención, no una estrategia.

Hay dos zonas del proyecto donde un bug no falla: **miente en silencio**. Dinero (cálculo de gastos, reparto, posiciones) y privacidad (el clasificador del ADR 002). Un test que sólo cubre el camino feliz no detecta ninguno de los dos casos.

Hay una tercera zona con un problema distinto: la recuperación sobre el vault. Un sistema RAG puede devolver una respuesta convincente y equivocada, y sin un conjunto de referencia no hay forma de distinguir una mejora de una regresión.

## Decisión

### Dos categorías de test

1. **Zonas de riesgo (dinero, privacidad, idempotencia de `commands`)**: tests de tabla y de propiedades. Los casos se enumeran como datos, no como código repetido; se cubren los bordes (redondeo, moneda, reparto con resto, importes negativos, payload mixto `private`/`public`).
2. **Resto de módulos**: un camino feliz y un camino de error. Sin ceremonia adicional.

### Reglas

1. **Cada test verifica todos los efectos observables de la regla que cubre**: valor de retorno, estado persistido, y que una entrada rechazada no modifica datos ni contadores.
2. **Se prueba por la interfaz pública** (el contrato del módulo), nunca por el almacenamiento interno.
3. **La regla dura 7 se verifica como test**: cada módulo con LLM tiene un test que ejecuta su ruta principal con el router desactivado y comprueba que responde.
4. **Los tests no leen el historial de Git ni un commit fijo.** Un test que depende del estado del repositorio no es un test.
5. **Los datos de test son sintéticos.** Nunca datos reales del vault ni de Finance en el repositorio.

### Evaluación de recuperación

Un conjunto de **20 preguntas con su cita esperada** (ruta de archivo + encabezado o página), versionado en `docs/eval/recuperacion.jsonl`:

- Se construye en F2, sobre el vault real del máster, y crece con cada asignatura.
- Se ejecuta como script, no como test unitario: mide precisión de recuperación y de cita.
- **Criterio de evaluación (corregido el 2026-11-06)**: el fallo no es parafrasear. Una paráfrasis con referencia correcta es un acierto; una cita literal con referencia equivocada es un fallo. Ver ADR 006 §2.bis.
- **Cuatro criterios, aplicados según el caso** (definidos al construir el set en `docs/eval/`):
  - **A · referencia** — emite la fuente y el encabezado esperados. Obligatorio sólo en casos con respuesta presente.
  - **B · fundamento** — las claves aparecen en el pasaje citado. Obligatorio en casos presentes. Es un guard del conjunto, no del modelo: comprueba contra el pasaje que el runner inyectó.
  - **C · respuesta** — `literal`: la respuesta contiene al menos una clave. `parafrasis`: no vacía y no es una negativa. `ausente`: es una negativa explícita.
  - **D · sin referencia inventada** — sólo en casos ausentes. Una negativa sin referencia pasa; una negativa que cite la fuente esperada pasa; una negativa que cite otra cosa falla.
- **Una negativa no requiere cita.** Exigirla para aprobar un caso cuya finalidad es detectar invención crea el incentivo que produce referencias falsas.
- Cada caso del conjunto declara además **qué política de cita espera** (`literal`, `parafrasis`, `ambas`) según el tipo de fuente, y se evalúa contra esa política, no contra una preferencia global.
- Ningún cambio en el indexador, en el troceado o en el modelo de embeddings se acepta sin volver a correr el conjunto y anotar el resultado en la bitácora.

### Integración continua

Un solo workflow que corre en cada push: lint, comprobación de tipos y tests. Sin matrices, sin despliegue automático. Se añade en F1, cuando exista el primer módulo.

## Alternativas consideradas

- **Cobertura como objetivo numérico.** Descartada: mide líneas ejecutadas, no casos de riesgo. Un 90 % de cobertura puede no tocar el reparto de gastos con resto.
- **Sólo tests de integración de extremo a extremo.** Descartada: lentos y no localizan el fallo. Útiles como complemento, no como base.
- **Sin evaluación de recuperación, ajustar a ojo.** Descartada: es la forma habitual de construir un RAG que parece bueno y no lo es.
- **Tests contra datos reales del vault.** Descartada por la regla dura 2: el repositorio no contiene datos privados.

## Consecuencias

**A favor**

- Las dos zonas donde un bug miente en silencio quedan cubiertas con casos enumerados y revisables.
- La calidad de recuperación se vuelve medible y comparable entre cambios.
- La regla 7 deja de ser una promesa.
- El conjunto de evaluación sirve además como documentación de qué se espera que el sistema sepa responder.

**En contra**

- El conjunto de 20 preguntas es trabajo manual y hay que mantenerlo cuando cambie el vault.
- Los tests de propiedades requieren pensar los casos antes de escribir código, lo que al principio es más lento.
- La CI añade una pieza más que puede fallar. Se mantiene deliberadamente mínima.
