"""Pipeline: script -> breakdown -> shot list -> shooting schedule -> exported files."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from filmforce.agents.preproduction.breakdown import BreakdownAgent
from filmforce.agents.preproduction.shotlist import ShotListAgent
from filmforce.core.llm import LLM
from filmforce.tools.exporters.schedule_export import schedule_to_markdown, shotlist_to_csv
from filmforce.tools.scheduling.ortools_solver import build_schedule
from filmforce.tools.script_parsers import parse_script


def parse_unavailable(items: list[str]) -> dict[str, set[int]]:
    """'MAYA:1,2' -> {'MAYA': {1, 2}}"""
    out: dict[str, set[int]] = {}
    for it in items:
        name, _, days = it.partition(":")
        out[name.strip().upper()] = {int(d) for d in days.split(",") if d.strip()}
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="FILM FORCE: script to schedule")
    ap.add_argument("script", help="Path to a .fountain, .fdx, or .pdf screenplay")
    ap.add_argument("--offline", action="store_true", help="No LLM; heuristic breakdown and coverage")
    ap.add_argument("--provider", choices=("gemini", "anthropic"), default=None,
                    help="LLM provider (defaults to FILMFORCE_PROVIDER or gemini)")
    ap.add_argument("--style", default="", help="Director's visual style notes for the shot list")
    ap.add_argument("--unavailable", action="append", default=[], metavar="NAME:DAY,DAY",
                    help="Cast unavailable on given shoot days, e.g. MAYA:1")
    ap.add_argument("--no-split", action="store_true",
                    help="Disable automatic splitting of scenes exceeding a light window (legacy clamp mode)")
    ap.add_argument("--max-calls", type=int, default=None, help="Override per-run LLM call safety cap")
    ap.add_argument("--out-dir", default="output")
    a = ap.parse_args()

    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    doc = parse_script(a.script)
    llm = LLM(provider=a.provider, max_calls=a.max_calls)
    bds = BreakdownAgent(llm=llm, offline=a.offline).run_all(doc)
    shots = ShotListAgent(llm=llm, offline=a.offline, style=a.style).run_all(doc, bds)
    sched = build_schedule(
        doc,
        bds,
        shots,
        unavailable=parse_unavailable(a.unavailable),
        split_long_scenes=not a.no_split,
    )

    md = schedule_to_markdown(doc, sched)
    (out / "schedule.md").write_text(md, encoding="utf-8")
    shotlist_to_csv(out / "shotlist.csv", shots)
    (out / "project.json").write_text(
        json.dumps(
            {
                "script": doc.model_dump(),
                "breakdowns": [b.model_dump() for b in bds],
                "shotlists": [s.model_dump() for s in shots],
                "schedule": sched.model_dump(),
                "run_meta": {
                    "offline": a.offline,
                    "split_long_scenes": not a.no_split,
                    "llm": llm.usage_summary() if not a.offline else None,
                },
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    print(md)
    print(f"\nTotal shots: {sum(len(s.shots) for s in shots)}  ->  files in {out}/")
    if not a.offline:
        s = llm.usage_summary()
        print(f"Tokens ({s['provider']}): {s['input_tokens']} in / {s['output_tokens']} out "
              f"| Est. cost: ${s['estimated_cost_usd']:.4f} | Retries: {s['retries']}")


if __name__ == "__main__":
    main()
