<p align="center">
  <img src="docs/assets/logo.png" alt="PersonalOS" width="180" />
</p>

# PersonalOS

Asistente personal y segundo cerebro modular, local y pensado para la privacidad.

🇬🇧 [Read in English](README.md) · 🇪🇸 **Español**

[![CI](https://github.com/Grimaldus-7/PersonalOS/actions/workflows/ci.yml/badge.svg)](https://github.com/Grimaldus-7/PersonalOS/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-SSR%20sin%20JS-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL%20%2B%20FTS5-003B57?logo=sqlite&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)

## Por qué construí esto

Tenía un móvil antiguo por ahí tirado y pensé que por qué no montarlo ahí en vez de exponer toda mi vida en servidores de empresas de terceros. Además, entre los estudios, notas repartidas, gastos compartidos, cartera y lecturas pendientes, me resultaba incómodo depender de cinco aplicaciones distintas. Por lo que decidí juntarlo todo en un solo proyecto que funcione sin conexión y sin obligar a pagar APIs (aunque admite tanto rotación gratuita como proveedores de pago opcionales), dejando la IA como una capa opcional que solo recibe datos cuando se le permite.

## Vista rápida

Capturas en modo demo con datos sintéticos (`scripts/datos_de_ejemplo.py`), sin claves ni vaults reales.

| Portada | Cartera |
| :---: | :---: |
| ![Portada de PersonalOS](docs/assets/portada.png) | ![Cartera en PersonalOS](docs/assets/cartera.png) |

| Finanzas y gastos compartidos | Lector + TTS |
| :---: | :---: |
| ![Gastos compartidos en PersonalOS](docs/assets/gastos.png) | ![Lector de artículos en PersonalOS](docs/assets/lector.png) |

## Qué incluye

| Módulo | Qué hace | Dónde |
| :--- | :--- | :--- |
| **Portada y clima** | Resumen diario, agenda, bandeja y previsión meteorológica | `app.py`, `modules/weather/` |
| **Captura y segundo cerebro** | Notas, enlaces y búsqueda híbrida (FTS5 + vectores) sobre Obsidian | `modules/capture/`, `core/cerebro.py` |
| **Finanzas** | Cuentas, presupuestos, deudas y gastos compartidos tipo Tricount | `modules/finance/` |
| **Cartera y consejo IA** | Posiciones, evolución y comité de análisis con citas verificadas | `modules/markets/`, `modules/trading/` |
| **Lector + audio** | Artículos, PDFs y notas con síntesis de voz (Kokoro local o Edge TTS) | `modules/reader/` |
| **Agenda y Telegram** | Recordatorios, Google Calendar opcional y buzón en Cloudflare Workers | `modules/agenda/`, `core/telegram.py`, `nube/` |
| **Proactividad y tarjetas** | Avisos deterministas (clima, fechas, precios, Wrapped) y láminas PNG | `core/pulsos.py`, `core/pulsos_v2.py`, `core/visual_cards_v2.py` |

## Cómo está montado

```mermaid
flowchart LR
    U["Navegador / PWA (sin JS)"] --> API["FastAPI + Jinja2"]
    TG["Telegram"] --> API
    TGW["Webhook Telegram"] --> CF["Cloudflare Worker (nube/)"] --> API
    API --> MODS["Módulos aislados (modules/)"]
    MODS --> DB["SQLite WAL + FTS5"]
    MODS --> VAULT["Vault Obsidian (.md + Syncthing)"]
    MODS --> ROUTER["Router IA (core/router.py)"]
    ROUTER -->|"private"| LOCAL["llama-server local"]
    ROUTER -->|"internal"| PAID["Proveedor autorizado"]
    ROUTER -->|"public"| FREE["APIs gratuitas"]
```

Algunas decisiones que me sirvieron al construirlo y de las que voy aprendiendo sobre la marcha:

- **Privacidad en el router (`core/router.py`)**: cada llamada declara si el dato es `private`, `internal` o `public`. Si el proveedor permitido no está disponible o falta su clave, la llamada se bloquea en vez de mandarse a un tercero.
- **HTML desde Python sin JavaScript**: toda la web usa formularios normales y redirecciones `303`, con tests que evitan `<script>`, `onclick` o `javascript:`. Así no hay que mantener dos aplicaciones distintas.
- **Notas en Markdown e índice aparte**: las notas viven en archivos `.md` y SQLite solo guarda el índice reconstruible. Sincronizar con Syncthing evita corromper la base de datos (aunque a veces toca resolver archivos `.sync-conflict-*`).
- **Comprobar cifras en código**: en el módulo de cartera, pedirle al modelo que no inventara datos no funcionaba bien. Funciona mejor darle una regla corta positiva y auditar los números después en Python (`modules/trading/verificacion.py`).
- **Móvil reciclado 24/7**: corre tanto en PC como en un Android ARM64 con Termux, Ubuntu `proot`, `llama-server`, `whisper.cpp`, Tailscale y backups con `PRAGMA integrity_check`.

## Arranque rápido (modo demo)

Con Docker:

```bash
git clone https://github.com/Grimaldus-7/PersonalOS.git
cd PersonalOS
docker compose up --build
```

Con Python local (Linux / macOS):

```bash
git clone https://github.com/Grimaldus-7/PersonalOS.git
cd PersonalOS
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-server.txt
python scripts/datos_de_ejemplo.py --dir ./demo-data
VICTORIA_ENV=demo VICTORIA_DATA_DIR=./demo-data VICTORIA_VAULT_ROOT=./demo-data/vault-demo python -m uvicorn app:app --port 8000
```

En Windows PowerShell:

```powershell
python scripts/datos_de_ejemplo.py --dir .\demo-data
$env:VICTORIA_ENV = "demo"
$env:VICTORIA_DATA_DIR = ".\demo-data"
$env:VICTORIA_VAULT_ROOT = ".\demo-data\vault-demo"
python -m uvicorn app:app --port 8000
```

Para voz local con Kokoro ONNX en escritorio usa `pip install -r requirements.txt`. Abre `http://127.0.0.1:8000/`. Para uso real, copia `.env.example` a `.env`.

## Tests y documentación

```bash
python -m pytest -q
node --test nube/test/*.test.js
```

Más detalle en [docs/adr/](docs/adr/), [docs/CONFIGURACION.md](docs/CONFIGURACION.md), [docs/AÑADIR_MODULO.md](docs/A%C3%91ADIR_MODULO.md), [DESIGN.md](DESIGN.md) y [AGENTS.md](AGENTS.md). Licencia [MIT](LICENSE).
