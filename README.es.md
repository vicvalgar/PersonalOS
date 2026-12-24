<p align="center">
  <img src="docs/assets/logo.png" alt="PersonalOS Emblem" width="180" />
</p>

# PersonalOS

**Asistente personal y segundo cerebro modular, *local-first* y orientado a la privacidad.**

🇬🇧 [Read in English](README.md) · 🇪🇸 **Español**

[![CI](https://github.com/Grimaldus-7/PersonalOS/actions/workflows/ci.yml/badge.svg)](https://github.com/Grimaldus-7/PersonalOS/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-SSR%20sin%20JS-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL%20%2B%20FTS5-003B57?logo=sqlite&logoColor=white)
![Cloudflare Workers](https://img.shields.io/badge/Cloudflare%20Workers-Buz%C3%B3n%20Cloud-F38020?logo=cloudflare&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)

PersonalOS centraliza en una única aplicación web autoalojada la captura rápida de ideas, búsqueda sobre vaults de Obsidian, finanzas personales y gastos compartidos, seguimiento de cartera con un consejo multi-agente, lectura en voz alta (TTS), agenda y meteorología. La inteligencia artificial actúa como una **capa opcional con enrutado estricto por privacidad**: todos los módulos funcionan sin red y ningún dato marcado como privado sale de la máquina.

---

## Por qué nació este proyecto

PersonalOS nació de una necesidad muy real: entre los estudios, notas repartidas por todas partes, gastos compartidos, cartera, lecturas pendientes y tareas del día, llevar tantas cosas en la cabeza a la vez acababa haciéndome difícil organizarme. Quería un único espacio rápido, privado y hecho a mi medida para usarlo cada día — y construirlo desde cero se convirtió en mi laboratorio para aprender arquitectura de software, IA local, privacidad por diseño y autoalojamiento en hardware real.

---

## Vista rápida

> Capturas generadas en modo demo con datos sintéticos (`scripts/datos_de_ejemplo.py`), sin claves API ni vaults reales.

| Portada (Centro de mando) | Cartera de Inversiones |
| :---: | :---: |
| ![Portada de PersonalOS](docs/assets/portada.png) | ![Cartera en PersonalOS](docs/assets/cartera.png) |

| Finanzas y Gastos Compartidos | Lector + TTS |
| :---: | :---: |
| ![Gastos compartidos en PersonalOS](docs/assets/gastos.png) | ![Lector de artículos en PersonalOS](docs/assets/lector.png) |

---

## Módulos principales

| Módulo | Qué hace | Ruta / Componente |
| :--- | :--- | :--- |
| **Portada y Clima** | Centro de mando diario con estado de cartera, bandeja, agenda y escena meteorológica | `app.py`, `modules/weather/` |
| **Captura y Segundo Cerebro** | Bandeja web y móvil, ingesta de notas/enlaces e índice de búsqueda sobre vaults de Obsidian con SQLite FTS5 | `modules/capture/`, `core/cerebro.py` |
| **Finanzas y Gastos** | Cuentas personales, presupuestos, deudas y reparto de gastos compartidos con liquidación mínima | `modules/finance/` |
| **Cartera y Consejo Multi-Agente** | Seguimiento de posiciones y fondos más análisis por comité de agentes con citas verificables | `modules/markets/`, `modules/trading/` |
| **Lector + TTS** | Extracción limpia de artículos web, PDFs y notas con síntesis de voz local (Kokoro ONNX) o Edge TTS | `modules/reader/` |
| **Agenda y Recordatorios** | Vista diaria, recordatorios e integración opcional con Google Calendar | `modules/agenda/`, `core/recordatorios.py` |
| **Buzón Cloud y Bot Telegram** | Bot nativo en Telegram más receptor webhook en Cloudflare Workers cuando el servidor está apagado | `core/telegram.py`, `nube/` |
| **Operación Edge 24/7** | Despliegue en servidor Android ARM64 (Termux + Ubuntu `proot`), inferencia local `llama-server` y acceso por Tailscale | `scripts/` |

---

## Arquitectura

```mermaid
flowchart LR
    U["Navegador / PWA (SSR sin JS)"] --> API["FastAPI + Jinja2 (app.py y routers)"]
    TG["Bot Telegram nativo (core/telegram.py)"] --> API

    API --> REG["Registro tolerante a fallos (modules/registry.py)"]
    REG --> MODS["Módulos (capture, finance, markets, trading, reader, agenda, weather)"]

    API --> DB["SQLite WAL + FTS5 (core/db.py)"]
    MODS --> DB
    MODS --> VAULT["Vaults Obsidian (Markdown + Syncthing)"]

    MODS --> ROUTER["Router IA Fail-Closed (core/router.py)"]
    ROUTER -->|"private"| LOCAL["Inferencia local (llama-server / ARM64)"]
    ROUTER -->|"internal"| PAID["Proveedor autorizado (providers.yaml)"]
    ROUTER -->|"public"| FREE["Rotación gratuita (Groq, Cloudflare, OpenRouter, SambaNova)"]

    TGW["Webhook Telegram"] --> CF["Cloudflare Worker (nube/)"]
    CF --> API
```

---

## Decisiones de ingeniería destacadas

- **Router de IA *fail-closed* por nivel de privacidad** (`core/router.py`, `providers.yaml`, [ADR 002](docs/adr/002-router-de-ia-fallo-cerrado.md)): cada llamada declara su clasificación (`private`, `internal`, `public`). Si el proveedor requerido para ese nivel no está disponible o carece de clave, la petición se rechaza en lugar de degradarse silenciosamente a un tercero.
- **Interfaz web server-rendered sin JavaScript** (`ui/templates/`, `ui/static/tokens.css`): toda la interacción usa formularios HTML estándar y respuestas `303 See Other`, con tests de regresión que impiden introducir `<script>`, `onclick` o `javascript:`. El tema completo (colores, tipografía, radios y modo claro/oscuro) se controla desde `tokens.css`.
- **Núcleo desacoplado y tolerante a fallos** (`modules/registry.py`, [ADR 003](docs/adr/003-dashboard-como-espina.md)): el shell no importa módulos concretos por nombre ni cae si falta un vault, un buzón externo o una clave de API.
- **Consejo financiero con control de presupuesto de tokens**: el módulo de trading compacta el contexto por tandas (`MAX_CARACTERES_TANDA`), verifica citas literales y restringe la rotación a proveedores gratuitos configurados (`modules/trading/respaldo.py`, `modules/trading/debate.py`).
- **Infraestructura híbrida PC + smartphone reciclado**: diseñado para correr tanto en escritorio Windows/Linux como 24/7 en un dispositivo Android ARM64 (Termux + Ubuntu `proot`, `llama-server` local, `whisper.cpp` para STT, Syncthing, Tailscale y backups WAL verificados con `PRAGMA integrity_check`).

---

## Trade-offs y lo que aprendí

| Decisión | Trade-off | Aprendizaje real |
| :--- | :--- | :--- |
| **Formularios HTML desde Python sin un frontend aparte** | Formularios sencillos y recarga de página en lugar de widgets complejos en el navegador | Tenerlo todo en un solo proyecto Python evitó mantener dos aplicaciones separadas y dejó las pantallas más fáciles de probar |
| **Notas en Markdown + índice SQLite reconstruible ([ADR 001](docs/adr/001-tres-planos-de-datos.md))** | Al sincronizar archivos con Syncthing pueden aparecer copias de conflicto (`.sync-conflict-*`) y el buscador se detiene hasta resolverlas | Nunca sincronizar un archivo SQLite entre dispositivos: guardar las notas en `.md` y reconstruir el índice local evita bases de datos corruptas |
| **Revisar cifras en Python frente a prohibir cosas en el prompt (`modules/trading/debate.py`)** | Una comprobación extra en Python (`verificacion.py`) y etiquetar las fuentes ([ADR 006](docs/adr/006-contexto-por-tarea-y-escalado.md)) | Decirle al modelo *«no inventes estos temas»* hacía que los mencionara todavía más; funcionó mucho mejor darle una regla corta positiva (*«usa sólo los informes de abajo»*) y comprobar los números después en Python |

---

## Arranque rápido en modo demo (< 1 minuto)

No necesitas claves de API ni vaults reales para probar la aplicación.

### Opción A — Docker Compose (1 comando)

```bash
git clone https://github.com/Grimaldus-7/PersonalOS.git
cd PersonalOS
docker compose up --build
```

### Opción B — Python local

```bash
git clone https://github.com/Grimaldus-7/PersonalOS.git
cd PersonalOS
python -m venv .venv
# Linux / macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements-server.txt
python scripts/datos_de_ejemplo.py --dir ./demo-data
VICTORIA_ENV=demo VICTORIA_DATA_DIR=./demo-data VICTORIA_VAULT_ROOT=./demo-data/vault-demo python -m uvicorn app:app --port 8000
```

> Si también quieres síntesis de voz 100 % local con Kokoro ONNX en escritorio, instala `pip install -r requirements.txt`.

En Windows PowerShell:

```powershell
python scripts/datos_de_ejemplo.py --dir .\demo-data
$env:VICTORIA_ENV = "demo"
$env:VICTORIA_DATA_DIR = ".\demo-data"
$env:VICTORIA_VAULT_ROOT = ".\demo-data\vault-demo"
python -m uvicorn app:app --port 8000
```

Abre `http://127.0.0.1:8000/` (o `/modulo/cartera`, `/modulo/finance`, `/modulo/lector`). Para configuración avanzada, copia `.env.example` a `.env`.

---

## Estructura del repositorio

```text
PersonalOS/
├── app.py                     # Punto de entrada FastAPI y shell principal
├── core/                      # BD SQLite/FTS5, router IA, config, acceso, backups, cerebro
├── modules/                   # Módulos desacoplados (agenda, capture, finance, markets, reader, trading, weather)
├── ui/                        # Plantillas Jinja2 sin JS y tokens CSS de diseño
├── nube/                      # Cloudflare Worker (receptor webhook Telegram y cron) + tests Node
├── scripts/                   # Semilla demo, despliegue móvil y backups automáticos
├── tests/                     # Suite consolidada de pruebas unitarias, integración y UI SSR
├── docs/                      # ADRs de arquitectura, configuración, assets y archivo histórico
├── .github/workflows/ci.yml   # Integración continua (pytest + node --test)
├── .env.example               # Plantilla de variables de entorno sin secretos
├── providers.yaml             # Declaración de proveedores IA y niveles de privacidad
├── vaults.yaml                # Declaración de vaults Obsidian y techos de clasificación
└── LICENSE                    # Licencia MIT
```

---

## Tests y verificación

El proyecto cuenta con suites independientes para el backend Python y el Worker en Cloudflare, ejecutadas automáticamente en [CI](.github/workflows/ci.yml):

```bash
# Backend, módulos, router de privacidad, UI SSR y contraste AA
python -m pytest -q

# Cloudflare Worker (buzón y cron matinal)
node --test nube/test/*.test.js
```

---

## Documentación técnica

- [Registros de decisión de arquitectura (ADRs)](docs/adr/)
- [Diseño del sistema y tokens](DESIGN.md) · [Definición de producto](PRODUCT.md)
- [Configuración](docs/CONFIGURACION.md) · [Cómo añadir un módulo](docs/A%C3%91ADIR_MODULO.md)
- **Para agentes IA**: [llms.txt](llms.txt) · [AGENTS.md](AGENTS.md)
