# FILM FORCE Evals

Evaluation suite checking happy paths, edge cases, and prompt-injection resilience.

Run offline (CI-safe, deterministic, no API key):
```bash
python -m evals.run_evals --offline
```

Run live against Gemini (requires `GEMINI_API_KEY`):
```bash
python -m evals.run_evals --provider gemini
```

Pass threshold: **100%** for offline checks (structural & security invariants) and **>= 85%** for live LLM checks (with 100% required on adversarial/prompt-injection checks).
