<p align="center">
  <img src="docs/assets/logo.png" alt="PersonalOS Emblem" width="180" />
</p>

# PersonalOS

**Modular, local-first, privacy-focused personal AI assistant and second brain.**

🇬🇧 **English** · 🇪🇸 [Leer en Español](README.es.md)

[![CI](https://github.com/Grimaldus-7/PersonalOS/actions/workflows/ci.yml/badge.svg)](https://github.com/Grimaldus-7/PersonalOS/actions/workflows/ci.yml)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Zero--JS%20SSR-009688?logo=fastapi&logoColor=white)
![SQLite](https://img.shields.io/badge/SQLite-WAL%20%2B%20FTS5-003B57?logo=sqlite&logoColor=white)
![Cloudflare Workers](https://img.shields.io/badge/Cloudflare%20Workers-Cloud%20Inbox-F38020?logo=cloudflare&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)

PersonalOS brings quick capture, Obsidian vault search, personal finance and expense splitting, portfolio tracking with a multi-agent investment council, text-to-speech reading, agenda, and weather into one self-hosted web app. AI is treated as an **optional, strictly privacy-tiered layer**: every module works offline, and data classified as private never leaves your machine.

---

## Why I Built This

PersonalOS started from a very real personal need: juggling studies, scattered notes, shared expenses, investments, reading lists, and daily tasks meant keeping too many things in my head across too many disconnected apps. I wanted one fast, private workspace I genuinely enjoyed opening every day — and building it from scratch became my playground to learn software architecture, local AI, privacy-by-design, and self-hosting on real hardware.

---

## Quick Preview

> Screenshots generated in demo mode using synthetic data (`scripts/datos_de_ejemplo.py`) — zero API keys or personal vaults required.

| Dashboard (Home) | Investment Portfolio |
| :---: | :---: |
| ![PersonalOS Dashboard](docs/assets/portada.png) | ![Portfolio in PersonalOS](docs/assets/cartera.png) |

| Personal Finance & Shared Expenses | Reader + TTS |
| :---: | :---: |
| ![Shared Expenses in PersonalOS](docs/assets/gastos.png) | ![Article Reader in PersonalOS](docs/assets/lector.png) |

---

## Core Modules

| Module | What it does | Path / Component |
| :--- | :--- | :--- |
| **Dashboard & Weather** | Daily command center with portfolio status, inbox, agenda, and weather scene | `app.py`, `modules/weather/` |
| **Capture & Second Brain** | Web/mobile inbox, link/note ingestion, and hybrid search over Obsidian vaults via SQLite FTS5 | `modules/capture/`, `core/cerebro.py` |
| **Personal Finance & Expenses** | Accounts, budgets, personal debts, and Tricount-style expense splitting with minimal settlements | `modules/finance/` |
| **Portfolio & Multi-Agent Council** | Holdings/funds tracker plus multi-agent debate committee with verbatim citation auditing | `modules/markets/`, `modules/trading/` |
| **Reader + TTS** | Clean extraction from web articles, PDFs, and notes with local TTS (Kokoro ONNX) or Edge TTS | `modules/reader/` |
| **Agenda & Reminders** | Daily view, local reminders, and optional Google Calendar integration | `modules/agenda/`, `core/recordatorios.py` |
| **Telegram Bot & Cloud Inbox** | Built-in Telegram bot paired with a Cloudflare Worker webhook buffer when the server is offline | `core/telegram.py`, `nube/` |
| **24/7 Edge Deployment** | Runs on recycled Android ARM64 hardware (Termux + Ubuntu `proot`), local `llama-server`, and Tailscale | `scripts/` |

---

## Architecture

```mermaid
flowchart LR
    U["Browser / PWA (Zero-JS SSR)"] --> API["FastAPI + Jinja2 (app.py and routers)"]
    TG["Built-in Telegram Bot (core/telegram.py)"] --> API

    API --> REG["Fault-Tolerant Registry (modules/registry.py)"]
    REG --> MODS["Modules (capture, finance, markets, trading, reader, agenda, weather)"]

    API --> DB["SQLite WAL + FTS5 (core/db.py)"]
    MODS --> DB
    MODS --> VAULT["Obsidian Vaults (Markdown + Syncthing)"]

    MODS --> ROUTER["Fail-Closed AI Router (core/router.py)"]
    ROUTER -->|"private"| LOCAL["Local Inference (llama-server / ARM64)"]
    ROUTER -->|"internal"| PAID["Authorized Provider (providers.yaml)"]
    ROUTER -->|"public"| FREE["Free-Tier Rotation (Groq, Cloudflare, OpenRouter, SambaNova)"]

    TGW["Telegram Webhook"] --> CF["Cloudflare Worker (nube/)"]
    CF --> API
```

---

## Key Engineering Decisions

- **Fail-closed, privacy-tiered AI router** (`core/router.py`, `providers.yaml`, [ADR 002](docs/adr/002-router-de-ia-fallo-cerrado.md)): every call declares a data classification (`private`, `internal`, `public`). If the authorized provider for that tier lacks credentials or is unreachable, the request is rejected rather than silently falling back to an untrusted third party.
- **Zero-JavaScript server-rendered UI** (`ui/templates/`, `ui/static/tokens.css`): all interactions use standard HTML forms and `303 See Other` redirects, enforced by automated tests that forbid `<script>`, `onclick`, and `javascript:`. Full theming (colors, typography, radii, light/dark modes) lives in `tokens.css` and `app.css`.
- **Fault-isolated modular core** (`modules/registry.py`, [ADR 003](docs/adr/003-dashboard-como-espina.md)): the shell never hard-imports individual modules by name and degrades gracefully when a vault, external inbox, or API key is missing.
- **Token-budgeted financial council**: the trading module compacts portfolio context into bounded batches (`MAX_CARACTERES_TANDA`), audits verbatim citations, and restricts rotation to configured free-tier APIs (`modules/trading/respaldo.py`, `modules/trading/debate.py`).
- **Hybrid desktop + recycled smartphone edge infrastructure**: runs on Windows/Linux desktops as well as 24/7 on a recycled Android ARM64 device (Termux + Ubuntu `proot`, local `llama-server`, `whisper.cpp` STT, Syncthing, Tailscale, and integrity-checked SQLite WAL backups).

---

## Trade-offs & What I Learned

| Decision | Trade-off | What I Learned |
| :--- | :--- | :--- |
| **Python HTML forms instead of a separate React frontend** | Simple HTML forms and full page loads instead of interactive client-side widgets | Keeping everything inside one Python codebase eliminated maintaining two separate apps and kept screens predictable and easy to test |
| **Plain Markdown notes + rebuildable SQLite index ([ADR 001](docs/adr/001-tres-planos-de-datos.md))** | Syncing files with Syncthing can leave `.sync-conflict-*` copies, so indexing pauses until conflicts are resolved | Never sync a SQLite file across machines; keeping notes in plain `.md` files and rebuilding the search index per device prevents database corruption |
| **Python post-checks instead of "don't invent X" prompts (`modules/trading/debate.py`)** | An extra Python verification step (`verificacion.py`) and explicit `[SOURCE]` tags ([ADR 006](docs/adr/006-contexto-por-tarea-y-escalado.md)) | Telling an LLM *"don't invent these topics"* actually primed it to mention them **more**; keeping one short positive rule (*"use only the reports below"*) and auditing numbers afterward in Python worked far better |

---

## Quickstart (Demo Mode in < 1 minute)

No API keys or Obsidian vaults required.

### Option A — Docker Compose (1 command)

```bash
git clone https://github.com/Grimaldus-7/PersonalOS.git
cd PersonalOS
docker compose up --build
```

### Option B — Local Python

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

> To enable 100% local Kokoro ONNX voice synthesis on desktop, install `pip install -r requirements.txt`.

In Windows PowerShell:

```powershell
python scripts/datos_de_ejemplo.py --dir .\demo-data
$env:VICTORIA_ENV = "demo"
$env:VICTORIA_DATA_DIR = ".\demo-data"
$env:VICTORIA_VAULT_ROOT = ".\demo-data\vault-demo"
python -m uvicorn app:app --port 8000
```

Open `http://127.0.0.1:8000/` (or `/modulo/cartera`, `/modulo/finance`, `/modulo/lector`). For full setup, copy `.env.example` to `.env`.

---

## Repository Layout

```text
PersonalOS/
├── app.py                     # FastAPI entrypoint and dashboard shell
├── core/                      # SQLite/FTS5 DB, fail-closed AI router, config, auth, backups, second brain
├── modules/                   # Decoupled modules (agenda, capture, finance, markets, reader, trading, weather)
├── ui/                        # Zero-JS Jinja2 templates and CSS design tokens
├── nube/                      # Cloudflare Worker (Telegram webhook buffer & morning cron) + Node tests
├── scripts/                   # Demo seeder, mobile deployment, and automated backups
├── tests/                     # Consolidated unit, integration, and zero-JS SSR test suite
├── docs/                      # Architecture Decision Records (ADRs), config guides, assets, and archive
├── .github/workflows/ci.yml   # GitHub Actions CI (pytest + node --test)
├── .env.example               # Secret-free environment variable template
├── providers.yaml             # AI provider declarations and privacy tiers
├── vaults.yaml                # Obsidian vault declarations and classification ceilings
└── LICENSE                    # MIT License
```

---

## Testing & CI

Both the Python backend and Cloudflare Worker have independent test suites executed automatically in [CI](.github/workflows/ci.yml):

```bash
# Backend, modules, privacy router, and zero-JS SSR checks
python -m pytest -q

# Cloudflare Worker (webhook inbox and morning cron)
node --test nube/test/*.test.js
```

---

## Technical Documentation

- [Architecture Decision Records (ADRs)](docs/adr/)
- [Design System & Tokens](DESIGN.md) · [Product Definition](PRODUCT.md)
- [Configuration Guide](docs/CONFIGURACION.md) · [Adding a Module](docs/A%C3%91ADIR_MODULO.md)
- **For AI Agents**: [llms.txt](llms.txt) · [AGENTS.md](AGENTS.md)
