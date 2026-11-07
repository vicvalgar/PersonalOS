# VictorIA · D1 — Project Designer

Fecha: 2026-11-06 · Piloto: búsqueda de prácticas

## 1. Qué exige el experimento

De `06_ROADMAP_Y_BACKLOG.md` F3:

> **Project Designer** (piloto: búsqueda de prácticas) · Idea → diagrama renderizado →
> paquete de proyecto

Insumo real: `master:Prácticas/Ideas.md`, que contiene seis empresas:

```
Aerotecnic/Aercal · Empresa Manolo · Indra · Alejandro Espinar · Talenco Teca · UrbaSer
```

## 2. El hallazgo: el producto es la plantilla, no el modelo

Lo primero que aparece al diseñar esto es que **un brief es un formulario**. Ocho
secciones fijas, un diagrama y una lista de huecos. El modelo ahorra tipeo; no aporta
estructura.

Eso cambia el diseño del módulo:

| Sin modelo | Con modelo |
| --- | --- |
| Formulario con las ocho secciones | Igual, pero prellenado desde la idea |
| El diagrama se escribe a mano | El diagrama se propone y se corrige |
| Funciona siempre | Necesita proveedor disponible |

**La ruta sin LLM es el producto.** El modelo es una comodidad. Si el módulo no
funciona con el modelo apagado, está mal diseñado (regla dura 7). Ya está escrito así
en `prompts/brief_proyecto.md`.

## 3. Lo que se armó

`prompts/brief_proyecto.md`, con las cinco secciones obligatorias del ADR 006 §2:
rol, contrato de contexto, formato de salida, regla de cita y regla de ignorancia.
Más los parámetros de muestreo, que en este caso son deliberadamente conservadores
(`temperature: 0.3`) porque un brief es un documento de trabajo.

La regla que más importa es la de ignorancia aplicada a los huecos:

> Si la idea es demasiado vaga para llenar una sección, **no la rellenes**. Escribí
> `pendiente: <qué falta>` y agregalo a «Huecos».

Un brief con huecos declarados sirve. Uno con relleno inventado arruina el proyecto
antes de empezar.

## 4. El piloto, ejecutado a mano

Aplicando la plantilla a `Ideas.md` sin modelo, para verificar que la estructura se
sostiene sola:

### Búsqueda de prácticas

**1. Problema**
Hay seis empresas anotadas y ningún registro de a quién se escribió, cuándo, con qué
versión del CV ni qué contestó. La información vive en la cabeza y en el correo.

**2. Resultado buscado**
Poder responder en diez segundos: a cuántas empresas escribí, cuáles no contestaron,
cuál es la próxima acción de cada una y con qué CV.

**3. Alcance**
**Dentro**: las seis empresas, estado por empresa, fecha del último contacto, próxima
acción, versión de CV enviada.
**Fuera**: portales de empleo, scraping de ofertas, envío automático de correos,
seguimiento de entrevistas técnicas.

**4. Piezas**

| Pieza | Qué hace | ¿Necesita IA? |
| --- | --- | --- |
| Lista de empresas | Alta, baja y edición | No |
| Estado por empresa | `sin_contactar`, `enviado`, `respondido`, `entrevista`, `cerrado` | No |
| Historial de contactos | Fecha, canal, versión de CV, notas | No |
| Vista de próxima acción | Qué toca hoy, ordenado por fecha | No |
| Redacción del primer correo | Borrador a partir de la empresa y el CV | Sí, opcional |

**5. Diagrama**

```mermaid
flowchart LR
    A[Ideas.md<br/>6 empresas] --> B[Alta de empresa]
    B --> C[Estado + fecha]
    C --> D{Vista de próxima acción}
    D -->|toca escribir| E[Borrador de correo]
    E -.opcional.-> F[Modelo local o Mistral]
    C --> G[Historial de contactos]
    G --> D
    H[CV.md] --> E
```

**6. Primer paso**
Crear la tabla de empresas con las seis de `Ideas.md` y una columna de estado. Sin
interfaz, un archivo o una tabla. Observable: seis filas con `sin_contactar`.

**7. Preguntas abiertas**
- ¿Vive dentro de VictorIA como módulo, o como carpeta de proyecto con archivos?
- ¿El estado se edita a mano o se deriva del historial de contactos?

**8. Huecos**
- La idea no dice qué versión de CV se envió a cada empresa, y `CV.md` es un solo
  archivo. Si hay varias versiones, falta decidirlo.
- No hay fecha de inicio. Sin fecha, «próxima acción» no tiene referencia.

## 5. Veredicto

**La plantilla funciona sin modelo.** Las ocho secciones se llenan con lo que hay en
`Ideas.md` y el resto queda declarado como hueco, que es exactamente lo que debe
pasar. El diagrama Mermaid se escribe a mano en dos minutos.

Lo que el modelo aportaría: prellenar el brief desde una idea desordenada, y redactar
el borrador de correo. Ambas cosas son comodidad, no capacidad.

**El piloto revela dos huecos reales del proyecto** (versiones de CV, fecha de
referencia) que ninguna plantilla puede suponer. Ese es el valor del ejercicio: la
plantilla los hace visibles antes de escribir código.

## 6. Lo que falta

- **No se probó con modelo.** Sería la misma medición que M1c: ¿el brief generado
  respeta la regla de ignorancia o rellena los huecos con invenciones? Es el riesgo
  principal del módulo y hay que medirlo antes de construirlo.
- **No se probó Mermaid renderizado.** El diagrama es sintácticamente válido, pero no
  se comprobó en un renderizador.
- **No se decidió dónde vive** un proyecto del Designer: `Proyectos/<slug>/` en el
  vault (como propone `04_VAULT_OBSIDIAN.md` §4) o un módulo de VictorIA. Son dos
  cosas distintas y la pregunta está abierta.

## 7. Recomendación

Construir el Designer en F3 como **formulario primero, modelo después**. La tentación
es al revés, y es la que produce un módulo que no funciona cuando el proveedor falla.
