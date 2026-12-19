# FILM FORCE

An AI assistant-director team for filmmakers — **Web + Mobile Progressive Web App (PWA)** and CLI pipeline. Schema-first Pydantic contracts, dual-provider LLM layer, OR-Tools + fallback scheduling, and explicit director approval gates.

## Features (v0.3.0)
- **Web + Mobile App (PWA):** Responsive cinema-studio dashboard with desktop sidebar and mobile bottom tab bar. Install directly onto iOS Safari / Android Chrome / Desktop via **Add to Home Screen** (`manifest.webmanifest` + offline shell service worker).
- **FastAPI Backend + SQLite:** Local persistence (`data/filmforce.db`, WAL mode, swap-ready for PostgreSQL + `pgvector`), async job runner with progress polling, instant no-LLM rescheduling, and export downloads (`schedule.md`, `shotlist.csv`, `project.json`).
- **Human Approval Gate:** Director approves or requests revisions per scene shot list with notes, persisted with timestamps.
- **Script parsers:** `.fountain`, `.fdx` (Final Draft XML with `DOCTYPE`/`ENTITY` protection), and `.pdf` (`pypdf`).
- **Dual-provider LLM layer:** Google Gemini (`google-genai`) and Anthropic (`anthropic`) with model tiering, thread-safe RPM pacing, retries + exponential backoff, timeouts, call/token caps, cost estimates, and structured JSON logging.
- **Scene splitting:** Long scenes exceeding a light window (e.g., Scene 7 dawn 480 min → four 120 min magic-hour parts) are automatically split instead of silently clamped.
- **Hardened security:** Server-side API keys only (health endpoint exposes booleans, never values), upload allowlist (5 MB max), rate limiting, strict CSP & security headers, and `wrap_untrusted()` prompt-injection framing.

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
$env:FILMFORCE_GEMINI_MODEL="gemini-2.5-flash"   # optional override
$env:FILMFORCE_GEMINI_RPM="4"                    # free-tier pacing
```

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
docker build -t filmforce:0.3.0 .
docker run --rm -p 8000:8000 -e GEMINI_API_KEY -v "$(pwd)/data:/app/data" filmforce:0.3.0
```

## Troubleshooting
| Error | Fix |
|---|---|
| `pip.exe` / `.dll` blocked on Windows | Run `python -m pip`, `python -m pytest`; fallback scheduler activates automatically if OR-Tools cannot load |
| Gemini `404` model not found | Set `$env:FILMFORCE_GEMINI_MODEL="gemini-2.5-flash"` and retry |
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
- [x] FastAPI backend + SQLite persistence + responsive Web & Mobile PWA + approval inbox
- [x] Unit, API & prompt-injection tests + evals + Dockerfile + CI workflow
- [ ] Live Gemini verification run on your machine (`GEMINI_API_KEY`)
- [ ] Budget agent + rate card calculator + call sheet PDF
- [ ] PostgreSQL + pgvector migration & Cloud Run deployment + Langfuse/Sentry
- [ ] "Chief AD" orchestrator chat, production-day tools, post-production, release
