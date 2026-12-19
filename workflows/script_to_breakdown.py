"""MVP step 1: script file -> parsed scenes -> per-scene breakdown -> JSON + summary."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from filmforce.agents.preproduction.breakdown import BreakdownAgent
from filmforce.core.llm import LLM
from filmforce.tools.script_parsers import parse_script


def main() -> None:
    ap = argparse.ArgumentParser(description="FILM FORCE script breakdown")
    ap.add_argument("script", help="Path to a .fountain, .fdx, or .pdf screenplay")
    ap.add_argument("--offline", action="store_true", help="Skip the LLM; use keyword heuristics")
    ap.add_argument("--provider", choices=("gemini", "anthropic"), default=None,
                    help="LLM provider (defaults to FILMFORCE_PROVIDER or gemini)")
    ap.add_argument("--out", default="breakdown.json")
    args = ap.parse_args()

    doc = parse_script(args.script)
    llm = LLM(provider=args.provider) if not args.offline else LLM(provider="gemini")
    agent = BreakdownAgent(llm=llm, offline=args.offline)
    breakdowns = agent.run_all(doc)

    print(f"\n{doc.title}: {len(doc.scenes)} scenes\n")
    print(f"{'#':<3}{'Heading':<42}{'Eighths':<9}{'Cx':<4}Cast")
    for s, b in zip(doc.scenes, breakdowns):
        print(f"{s.number:<3}{s.heading[:40]:<42}{s.page_eighths:<9}{b.complexity:<4}{', '.join(b.cast)}")

    print("\nLocations (grouping basis for shoot days):")
    for loc, nums in doc.location_index().items():
        print(f"  {loc}: scenes {nums}")
    print("\nCharacters:")
    for ch, nums in doc.character_index().items():
        print(f"  {ch}: scenes {nums}")

    Path(args.out).write_text(
        json.dumps(
            {
                "script": doc.model_dump(),
                "breakdowns": [b.model_dump() for b in breakdowns],
                "run_meta": {"offline": args.offline, "llm": llm.usage_summary() if not args.offline else None},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nSaved -> {args.out}")
    if not args.offline:
        s = llm.usage_summary()
        print(f"Tokens ({s['provider']}): {s['input_tokens']} in / {s['output_tokens']} out "
              f"| Est. cost: ${s['estimated_cost_usd']:.4f} | Retries: {s['retries']}")


if __name__ == "__main__":
    main()
