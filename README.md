<p align="center">
  <img src="docs/assets/logo.png" alt="PersonalOS" width="180" />
</p>

# PersonalOS

A modular, local-first personal assistant and second brain focused on privacy.

🇬🇧 **English** · 🇪🇸 [Leer en Español](README.es.md)

[![CI](https://github.com/Grimaldus-7/PersonalOS/actions/workflows/ci.yml/badge.svg)](https://github.com/Grimaldus-7/PersonalOS/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Zero--JS%20SSR-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL%20%2B%20FTS5-003B57?logo=sqlite&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)

## Why I built this

I had an old phone lying around and thought: why not run my own assistant on it instead of handing my whole life over to third-party companies? Between university work, scattered notes, shared expenses, investments, and reading lists, juggling five separate apps was getting messy. So I put everything into one self-hosted tool that works offline and does not require paid APIs (though it supports both free-tier rotation and optional paid providers), keeping AI as an optional layer that only sees data when allowed.

## Quick preview

Screenshots captured in demo mode using synthetic data (`scripts/datos_de_ejemplo.py`), with no API keys or real vaults.

| Home | Portfolio |
| :---: | :---: |
| ![PersonalOS Dashboard](docs/assets/portada.png) | ![Portfolio in PersonalOS](docs/assets/cartera.png) |

| Finance & shared expenses | Reader + TTS |
| :---: | :---: |
| ![Shared Expenses in PersonalOS](docs/assets/gastos.png) | ![Article Reader in PersonalOS](docs/assets/lector.png) |

## What it includes

| Module | What it does | Path |
| :--- | :--- | :--- |
| **Home & weather** | Daily overview, agenda, inbox, and weather forecast | `app.py`, `modules/weather/` |
| **Capture & second brain** | Notes, links, and hybrid search (FTS5 + vectors) over Obsidian | `modules/capture/`, `core/cerebro.py` |
| **Finance** | Accounts, budgets, debts, and Tricount-style expense splitting | `modules/finance/` |
| **Portfolio & AI council** | Holdings, evolution charts, and multi-agent debate with citation checks | `modules/markets/`, `modules/trading/` |
| **Reader + audio** | Web articles, PDFs, and notes with local Kokoro or Edge TTS | `modules/reader/` |
| **Agenda & Telegram** | Reminders, optional Google Calendar, and Cloudflare Worker inbox | `modules/agenda/`, `core/telegram.py`, `nube/` |
| **Proactive pulses & cards** | Deterministic nudges (weather, dates, price alerts, Wrapped) and PNG cards | `core/pulsos.py`, `core/pulsos_v2.py`, `core/visual_cards_v2.py` |

## How it is built

```mermaid
flowchart LR
    U["Browser / PWA (no JS)"] --> API["FastAPI + Jinja2"]
    TG["Telegram"] --> API
    TGW["Telegram Webhook"] --> CF["Cloudflare Worker (nube/)"] --> API
    API --> MODS["Isolated modules (modules/)"]
    MODS --> DB["SQLite WAL + FTS5"]
    MODS --> VAULT["Obsidian Vault (.md + Syncthing)"]
    MODS --> ROUTER["AI Router (core/router.py)"]
    ROUTER -->|"private"| LOCAL["Local llama-server"]
    ROUTER -->|"internal"| PAID["Authorized provider"]
    ROUTER -->|"public"| FREE["Free-tier APIs"]
```

A few decisions that worked well in practice (and that I keep learning from as I build this):

- **Fail-closed privacy router (`core/router.py`)**: every call declares `private`, `internal`, or `public`. If the allowed provider is missing or down, the request is rejected instead of falling back to an untrusted third party.
- **Server-rendered HTML without JavaScript**: all pages use plain HTML forms and `303` redirects, backed by tests that forbid `<script>`, `onclick`, and `javascript:`. One Python codebase instead of two separate apps.
- **Plain Markdown notes + rebuildable index**: notes live in `.md` files and SQLite holds only the search index. Syncing through Syncthing avoids corrupted databases (at the cost of occasionally resolving `.sync-conflict-*` copies).
- **Verify numbers in Python**: telling an LLM *"don't invent X"* made it mention X more often. A short positive rule paired with Python checks (`modules/trading/verificacion.py`) worked much better.
- **Recycled phone as a 24/7 server**: runs on desktop PCs or on an old Android ARM64 device via Termux, Ubuntu `proot`, `llama-server`, `whisper.cpp`, Tailscale, and integrity-checked SQLite WAL backups.

## Quickstart (demo mode)

With Docker:

```bash
git clone https://github.com/Grimaldus-7/PersonalOS.git
cd PersonalOS
docker compose up --build
```

With local Python (Linux / macOS):

```bash
git clone https://github.com/Grimaldus-7/PersonalOS.git
cd PersonalOS
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-server.txt
python scripts/datos_de_ejemplo.py --dir ./demo-data
VICTORIA_ENV=demo VICTORIA_DATA_DIR=./demo-data VICTORIA_VAULT_ROOT=./demo-data/vault-demo python -m uvicorn app:app --port 8000
```

In Windows PowerShell:

```powershell
python scripts/datos_de_ejemplo.py --dir .\demo-data
$env:VICTORIA_ENV = "demo"
$env:VICTORIA_DATA_DIR = ".\demo-data"
$env:VICTORIA_VAULT_ROOT = ".\demo-data\vault-demo"
python -m uvicorn app:app --port 8000
```

For local Kokoro ONNX voice synthesis on desktop, use `pip install -r requirements.txt`. Open `http://127.0.0.1:8000/`. For real use, copy `.env.example` to `.env`.

## Tests and docs

```bash
python -m pytest -q
node --test nube/test/*.test.js
```

More details in [docs/adr/](docs/adr/), [docs/CONFIGURACION.md](docs/CONFIGURACION.md), [docs/AÑADIR_MODULO.md](docs/A%C3%91ADIR_MODULO.md), [DESIGN.md](DESIGN.md), and [AGENTS.md](AGENTS.md). Licensed under [MIT](LICENSE).
