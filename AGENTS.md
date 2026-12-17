# PersonalOS — Reglas de trabajo del repositorio

Reglas operativas e invariantes verificadas del proyecto.

## Proveedores IA y Router (`providers.yaml`, `core/router.py`, `modules/trading/respaldo.py`)
- **Asesor Financiero sin Gemini ni proveedores de pago**: `modules/trading/respaldo.py` (`EXCLUIDOS_ASESOR` y `proveedores_rotacion`) debe excluir cualquier proveedor `gemini*` (`gemini`, `gemini-paid`, `gemini-free`, `gemini-free-2`). El Asesor rota únicamente APIs gratuitas activas con reseteo (`groq`, `cloudflare`, `openrouter`, `groq-2`, `openrouter-2`, `sambanova`). No añadir proveedores de pago ni créditos iniciales sin reseteo.
- **Modelo vivo de Gemini (OpenAI-compatible)**: usar `gemini-3-flash-preview` (`gemini-2.5-flash` devuelve HTTP 404 en `/v1beta/openai/chat/completions`).
- **`Router._elegir` falla cerrado**: si el primer candidato para `internal` en `providers.yaml` no tiene su clave en `.env`, el router rechaza la petición sin saltar al siguiente.
- **Lectura pública vs privada**: en `modules/reader/service.py`, resumir URLs externas va como `public`, mientras que PDFs y notas del vault van como `private` (solo escalan con `escalar=True` explícito del usuario).

## Trading y Cartera (`modules/trading/`)
- **Tandas y compactación**: mantener `MAX_CARACTERES_TANDA` en `modules/trading/debate.py` y filtrar el contexto por tanda (`_contexto_cartera_tanda`) para no exceder límites TPM gratuitos.
- **Fuera de análisis**: `sin_fuera_de_analisis()` excluye `fondo` y `gestionado` y recalcula también `concentracion`.

## UI Web sin JavaScript (`ui/templates/`)
- **`lector.html`, `notas.html`, `trading.html` y `opciones.html`** tienen tests de regresión que prohíben `<script`, `onclick=` y `javascript:`. Implementar acciones nuevas como `<form method="get">` o `<form method="post">` + `RedirectResponse(..., status_code=303)`.
- En `ui/templates/trading.html`, mantener `<li class="mapa-cuadro ..."></li>` estrictamente vacío por dentro.

## Vaults y entorno (`core/config.py`)
- `core/config.py` (`_resolver_ruta_vault`) resuelve el vault `general` usando `VICTORIA_VAULT_ROOT` cuando la ruta declarada no existe, tolerando errores de permisos en Linux no-root (`_es_directorio`).

## Verificación y secretos
- Nunca imprimir ni commitear secretos de `.env`.
- Antes de dar por terminado un cambio en Python/plantillas, ejecutar `python -m pytest -q` y `node --test nube/test/*.test.js` en la raíz del repo y mantener PowerShell 5.1 compatible (usar `;` o `if ($LASTEXITCODE -eq 0)` en lugar de `&&`).
