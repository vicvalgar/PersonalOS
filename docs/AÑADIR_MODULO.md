# Añadir un módulo

Receta escrita siguiendo los dos módulos que existen (Clima y Captura). Si algo
de esto no funciona, la arquitectura está mal, no la receta.

## La regla que hace que esto escale

Un módulo se puede **borrar** sin romper el dashboard. Si el shell no arranca sin
él, el módulo está mal hecho (ADR 003, regla 1).

## Los cinco pasos

### 1. Crear la carpeta

```
modules/<nombre>/
  __init__.py       # vacío
  service.py        # la lógica, sin HTTP y sin UI
  module.py         # el contrato
  tests/            # o tests/test_<nombre>.py en la raíz
```

`service.py` no importa FastAPI ni Jinja. Se puede probar solo, y por eso se
prueba.

### 2. Declarar el contrato en `module.py`

```python
from core.module import ModuloBase
from . import service

TABLAS = ["CREATE TABLE IF NOT EXISTS <prefijo>_lo_que_sea (...);"]

class MiModulo(ModuloBase):
    def __init__(self, conn_provider):
        super().__init__(
            nombre="mimodulo",          # sin acentos, sin espacios
            titulo="Mi módulo",         # lo que se ve en la barra lateral
            clasificacion="private",    # private | internal | public
            necesita_llm=False,         # si True, hace falta ruta_sin_llm
            tablas=TABLAS,
            prefijo_tablas="mimodulo",  # toda tabla debe empezar por esto
        )
        self._conn_provider = conn_provider

    def queries(self):
        return {"algo": self.algo}

    def commands(self):
        return {"hacer": self.hacer}   # escrituras idempotentes
```

**La clasificación no es decorativa.** `private` significa que el dato no sale de
tus dispositivos. Si el módulo manda algo a un proveedor externo, la clasificación
tiene que ser `internal` o `public`, y el router lo va a hacer cumplir.

### 3. Registrarlo

Una línea en `modules/registry.py`:

```python
from .mimodulo.module import MiModulo

candidatos = [
    Clima(conn_provider),
    Captura(config.vaults if config else ()),
    MiModulo(conn_provider),        # <-- aquí
]
```

**Ese es el único archivo que hay que tocar.** Si necesitás tocar otro, el módulo
está acoplado.

### 4. La vista

`ui/templates/<nombre>.html` extendiendo `base.html`, y una ruta en `app.py`:

```python
@app.get("/modulo/mimodulo", response_class=HTMLResponse)
def vista_mimodulo(request: Request):
    m = next((x for x in modulos if x.nombre == "mimodulo"), None)
    if m is None:
        return plantillas.TemplateResponse(request, "vacio.html", _contexto(request, activo=""))
    return plantillas.TemplateResponse(
        request, "mimodulo.html",
        _contexto(request, activo="mimodulo", datos=m.queries()["algo"]()),
    )
```

La barra lateral se genera sola desde el registro: no hay que añadir el enlace.

### 5. Los tests

Mínimo, por cada módulo:

1. **El contrato**: `validar(m)` no lanza, la clasificación es válida, las tablas
   llevan el prefijo.
2. **El camino feliz** de cada query y cada command.
3. **El camino de error**: qué pasa cuando falta el dato, no hay red, o el vault
   no está.
4. **La idempotencia**, si tiene commands: llamarlo dos veces no duplica.
5. **La ruta sin LLM**, si declara necesitar LLM.

## Las trampas que ya nos costaron un bug

| Trampa | Qué pasa | Cómo evitarlo |
| --- | --- | --- |
| Conexión SQLite en `__init__` | `SQLite objects created in a thread can only be used in that same thread` | Recibí un **proveedor** de conexión y abrí una por consulta |
| `TemplateResponse("x.html", ctx)` | `TypeError: unhashable type: 'dict'` | `TemplateResponse(request, "x.html", ctx)` |
| Tabla sin prefijo | El registro la rechaza | Toda tabla empieza por `<prefijo>_` |
| Clasificación inventada | `ValueError` al construir | Usá `private`, `internal` o `public` |
| Escribir en notas del usuario | Rompe la regla dura 3 | Escribí sólo en archivos que el módulo posee |
| Confiar en los tests | Los dos bugs de arriba pasaban los tests | Levantá el servidor y usalo |

## Cómo comprobar que quedó bien

```bash
python -m pytest tests/ -q          # todo verde
python -m uvicorn app:app --port 8000
```

Y después:

1. Abrí el dashboard y verificá que el módulo aparece en la barra lateral.
2. **Comentá su línea en `registry.py`** y recargá. El dashboard tiene que seguir
   funcionando. Si no, el módulo está acoplado al shell.
3. Volvé a descomentarla.

El paso 2 es el que distingue un módulo de un parche.

## Lo que un módulo NO hace

- No importa otro módulo. Si dos necesitan hablarse, lo que falta es un servicio
  en `core/`.
- No escribe en tablas de otro módulo.
- No conoce el shell ni la barra lateral.
- No decide clasificaciones ajenas: cada uno declara la suya.
