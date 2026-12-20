# FILM FORCE

An AI assistant-director team for filmmakers — **Web + Mobile Progressive Web App (PWA)** and CLI pipeline. Schema-first Pydantic contracts, dual-provider LLM layer, OR-Tools + fallback scheduling, and explicit director approval gates.

## Features (v0.4.0)
- **Role-Based Production Profiles (RBAC):** 5 production roles (`Director`, `1st AD`, `Line Producer`, `DoP / Camera`, `Crew / Viewer`) with salted `scrypt` password hashing, signed `HttpOnly` session cookies, and real server-side `401`/`403` enforcement. The first registered account becomes **Director**; crew join via Director-generated role-scoped invite codes (`FF-XXXX`). Roles without `view_budget` have budgets, rate cards, and budget conflicts stripped server-side.
- **Department Board & Comments:** Linear/Jira-style 4-column board (`To Do`, `In Prep`, `In Review`, `Done`) with `FF-1` keys, 1-tap status advance, idempotent **Auto-Create from Breakdown**, threaded comments with `@role` mentions (`@director`, `@1stad`, `@producer`, `@dop`, `@crew`), activity feed, automatic DoP fix ticket creation when requesting shot revisions, and Chief AD awareness of open board tasks.
- **Dual SQLite / PostgreSQL Backend:** Uses local SQLite (`data/filmforce.db`, WAL mode) by default and automatically switches to **PostgreSQL** (`psycopg[binary]`) when `DATABASE_URL` starts with `postgres://` or `postgresql://`.
- **Web + Mobile App (PWA):** Responsive Fellow Films liquid-glass studio dashboard with desktop sidebar, mobile bottom tab bar, interactive Obsidian-style `Story Graph`, and offline shell service worker.
- **Country-Aware Budgeting & Call Sheets:** Deterministic calculator across 8 markets (`US`, `IN`, `GB`, `SG`, `CA`, `AU`, `EU`, `JP`) plus printable HTML/PDF daily call sheets.
- **Chief AD Orchestrator:** Regulated cinema-only multi-turn AI assistant (`gemini-3.5-flash-lite` default) plus instant Offline AD commands and Decision Log.
- **Script parsers & Dual LLM:** `.fountain`, `.fdx` (XML entity-safe), and `.pdf` (`pypdf`); Google Gemini + Anthropic with RPM pacing, retries, caps, cost tracking, and `wrap_untrusted()` prompt-injection framing.

## Setup (Windows & POSIX)

Use `python -m pip` / `python -m pytest` on Windows (avoids Application Control blocks on small `.exe` launchers):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,all]"
```

POSIX:
```bash
python -m venv .venv && source .venv/bin/activate
python -m pip install -e ".[dev,all]"
```

Copy `.env.example` to `.env` (never commit `.env`) and set keys in your shell:
```powershell
$env:GEMINI_API_KEY="your-gemini-key"
$env:FILMFORCE_GEMINI_MODEL="gemini-3.5-flash-lite"   # optional override
$env:FILMFORCE_GEMINI_RPM="4"                         # free-tier pacing

# Optional: Enable RBAC login gate & persistent PostgreSQL (Neon / Supabase / Render)
$env:FILMFORCE_AUTH_REQUIRED="1"
$env:FILMFORCE_AUTH_SECRET="your-random-32-byte-secret"
$env:DATABASE_URL="postgresql://user:pass@host/dbname?sslmode=require"
```

> **Local dev default:** When `FILMFORCE_AUTH_REQUIRED` is unset (`0`), the app runs in **Local Director Mode** with no login required so single-user prototyping and automated tests work out of the box. In cloud deployments (`render.yaml`), `FILMFORCE_AUTH_REQUIRED="1"` is enabled automatically — the first visitor registers as the studio **Director**.

> **Privacy note:** Google's Gemini free tier may use prompts to improve its products. Use a paid API key for confidential scripts.

## Run the Web & Mobile App

```powershell
python -m workflows.run_app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000` in your desktop browser.

To test on a **phone on the same Wi-Fi** (local LAN only):
```powershell
python -m workflows.run_app --host 0.0.0.0 --port 8000
```
Open `http://<your-computer-lan-ip>:8000` on iOS Safari or Android Chrome and tap **Add to Home Screen**.

## Run CLI, Tests & Evals

```powershell
# All unit, integration & API tests
python -m pytest -v

# Lint
python -m ruff check filmforce workflows evals tests

# Offline evals (or --provider gemini)
python -m evals.run_evals --offline

# Offline end-to-end CLI pipeline
python -m workflows.script_to_schedule samples/the_last_reel.fountain --offline

# Live Gemini CLI pipeline
python -m workflows.script_to_schedule samples/the_last_reel.fountain --provider gemini --style "handheld, warm tungsten, 35mm grain"
```

## Docker (App Server)

```bash
docker build -t filmforce:0.4.0 .
docker run --rm -p 8000:8000 -e GEMINI_API_KEY -e FILMFORCE_AUTH_REQUIRED=1 -e FILMFORCE_AUTH_SECRET -e DATABASE_URL -v "$(pwd)/data:/app/data" filmforce:0.4.0
```

## Troubleshooting
| Error | Fix |
|---|---|
| `pip.exe` / `.dll` blocked on Windows | Run `python -m pip`, `python -m pytest`; fallback scheduler activates automatically if OR-Tools cannot load |
| Gemini `404` model not found | Set `$env:FILMFORCE_GEMINI_MODEL="gemini-3.5-flash-lite"` and retry |
| Gemini `429` quota exceeded | Wait a minute or lower `$env:FILMFORCE_GEMINI_RPM="2"` |
| Budget cap exceeded | Increase `$env:FILMFORCE_MAX_CALLS` or `$env:FILMFORCE_MAX_TOKENS` |
| Live mode says API key not set | Set `$env:GEMINI_API_KEY` in the same terminal before starting `run_app` |

## Rollback
- Revert prompts: pass `prompt_version="breakdown_v1"` / `"shotlist_v1"` or edit `config/settings.yaml`.
- Revert scheduling behavior: toggle off **Split long scenes** in the UI or pass `--no-split` on the CLI.
- Revert container release: run the previous image tag (e.g., `filmforce:0.2.0`).

## Roadmap Status
- [x] Fountain, FDX, and PDF parsers
- [x] Dual-provider LLM layer (Gemini + Anthropic) with pacing, retries, caps, and cost tracking
- [x] Hardened Breakdown & Shot List agents (`v2` prompts) + offline mode
- [x] Scene splitting + OR-Tools & greedy fallback schedulers
- [x] FastAPI backend + responsive Web & Mobile PWA + Obsidian Story Graph + approval inbox
- [x] Country-aware Budget calculator + printable HTML/PDF call sheets
- [x] Chief AD regulated cinema orchestrator (multi-turn Gemini + Offline AD)
- [x] Role-Based Production Profiles (RBAC), invite codes, and server-side budget scrubbing
- [x] Linear/Jira-style Department Board, threaded comments, `@role` mentions & breakdown seeding
- [x] Dual SQLite / PostgreSQL backend adapter (`DATABASE_URL`)
- [x] Unit, API, RBAC, Board & prompt-injection tests + evals + Dockerfile + CI workflow + Render deploy
- [ ] Set free `DATABASE_URL` (Neon or Supabase) in Render Environment for persistent cloud storage across deploys
- [ ] Add `pgvector` semantic search & Langfuse/Sentry observability
