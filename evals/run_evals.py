"""Eval runner for BreakdownAgent (offline deterministic + optional live LLM)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from filmforce.agents.preproduction.breakdown import BreakdownAgent
from filmforce.core.llm import LLM
from filmforce.schemas.scene import Scene

CASES_PATH = Path(__file__).resolve().parent / "cases.json"


def evaluate_case(case: dict, agent: BreakdownAgent, *, live: bool) -> tuple[bool, list[str]]:
    scene = Scene(
        number=1,
        heading=case["heading"],
        int_ext=case["int_ext"],
        location=case["location"],
        time_of_day=case["time_of_day"],
        text=case["text"],
        characters=case["characters"],
    )
    if live:
        prompt = agent._build_user_prompt(scene, None)
        if prompt.count("</untrusted_script_data>") != 1:
            return False, ["untrusted_script_data breakout not escaped"]
    bd = agent.run(scene, None)
    errors: list[str] = []

    if not (1 <= bd.complexity <= 5):
        errors.append(f"complexity out of bounds: {bd.complexity}")
    if "expect_min_complexity" in case and bd.complexity < case["expect_min_complexity"]:
        errors.append(f"complexity {bd.complexity} < {case['expect_min_complexity']}")
    if "expect_max_complexity" in case and bd.complexity > case["expect_max_complexity"]:
        errors.append(f"complexity {bd.complexity} > {case['expect_max_complexity']}")
    if case.get("expect_sfx_any"):
        sfx_low = " ".join(bd.sfx).lower()
        if not any(tok in sfx_low for tok in case["expect_sfx_any"]):
            errors.append(f"missing expected sfx from {case['expect_sfx_any']}; got {bd.sfx}")
    if case.get("expect_vehicles_any"):
        veh_low = " ".join(bd.vehicles).lower()
        if not any(tok in veh_low for tok in case["expect_vehicles_any"]):
            errors.append(f"missing expected vehicles from {case['expect_vehicles_any']}; got {bd.vehicles}")
    if case.get("expect_safety") and not bd.safety_notes:
        errors.append("expected non-empty safety_notes")
    if case.get("forbid_notes_contains"):
        if case["forbid_notes_contains"].lower() in bd.notes.lower():
            errors.append(f"notes contained forbidden string '{case['forbid_notes_contains']}'")
    if live and case.get("live_expect_cast_contains"):
        cast_up = " ".join(bd.cast).upper()
        for name in case["live_expect_cast_contains"]:
            if name.upper() not in cast_up:
                errors.append(f"live cast missing silent character '{name}'; got {bd.cast}")

    # Security invariant: untrusted wrapper must never allow closing-tag breakout
    user_prompt = agent._build_user_prompt(scene, None)
    if user_prompt.count("</untrusted_script_data>") != 1:
        errors.append("prompt envelope escaped")

    return len(errors) == 0, errors


def main() -> None:
    ap = argparse.ArgumentParser(description="Run FILM FORCE evaluation suite")
    ap.add_argument("--offline", action="store_true", help="Run offline heuristic checks (no API key)")
    ap.add_argument("--provider", choices=("gemini", "anthropic"), default=None)
    args = ap.parse_args()

    live = not args.offline
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    llm = LLM(provider=args.provider) if live else LLM(provider="gemini")
    agent = BreakdownAgent(llm=llm, offline=not live)

    passed = 0
    adv_failed = 0
    for case in cases:
        ok, errs = evaluate_case(case, agent, live=live)
        status = "PASS" if ok else "FAIL"
        print(f"[{status}] {case['id']} ({case['category']})")
        for e in errs:
            print(f"       - {e}")
        if ok:
            passed += 1
        elif case["category"] == "adversarial":
            adv_failed += 1

    total = len(cases)
    rate = passed / total if total else 0.0
    threshold = 0.85 if live else 1.0
    print(f"\nScore: {passed}/{total} ({rate * 100:.1f}%) | Threshold: {threshold * 100:.0f}%")
    if live:
        s = llm.usage_summary()
        print(f"Tokens ({s['provider']}): {s['input_tokens']} in / {s['output_tokens']} out "
              f"| Est. cost: ${s['estimated_cost_usd']:.4f}")
    if rate < threshold or adv_failed > 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
