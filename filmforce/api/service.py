"""Application service layer wrapping the FILM FORCE pipeline engine."""
from __future__ import annotations

import csv
import io
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from filmforce.agents.orchestrator.chief_ad import ChiefADAgent, detect_conflicts
from filmforce.agents.preproduction.breakdown import BreakdownAgent
from filmforce.agents.preproduction.shotlist import ShotListAgent
from filmforce.core.llm import LLM
from filmforce.core.logging_utils import emit_event
from filmforce.db.store import ProjectStore
from filmforce.schemas.breakdown import SceneBreakdown
from filmforce.schemas.budget import RateCard
from filmforce.schemas.scene import ScriptDoc
from filmforce.schemas.schedule import Schedule
from filmforce.schemas.shot import SceneShotList
from filmforce.tools.budget.calculator import (
    COUNTRY_PRESETS,
    estimate_budget,
    rate_card_for_country,
)
from filmforce.tools.exporters.schedule_export import schedule_to_markdown
from filmforce.tools.scheduling.ortools_solver import build_schedule, cp_model
from filmforce.tools.script_parsers import parse_script

SAMPLE_SCRIPT_PATH = Path(__file__).resolve().parents[2] / "samples" / "the_last_reel.fountain"


def is_ortools_available() -> bool:
    return cp_model is not None


def is_pdf_available() -> bool:
    try:
        import pypdf  # noqa: F401
        return True
    except ImportError:
        return False


def provider_configured(name: str) -> bool:
    if name == "gemini":
        return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
    if name == "anthropic":
        return bool(os.environ.get("ANTHROPIC_API_KEY"))
    return False


def serialize_unavailable(unavail: dict[str, set[int]]) -> dict[str, list[int]]:
    return {k: sorted(v) for k, v in unavail.items()}


def run_pipeline_from_bytes(
    *,
    raw_bytes: bytes,
    filename: str,
    provider: str,
    offline: bool,
    style: str,
    unavailable: dict[str, set[int]],
    split_long_scenes: bool,
    on_progress: Any = None,
) -> dict[str, Any]:
    """Execute parse -> breakdown -> shotlist -> schedule and return persistable payload."""
    suffix = Path(filename).suffix.lower() or ".fountain"

    def progress(stage: str, pct: int, msg: str) -> None:
        if on_progress is not None:
            on_progress(stage, pct, msg)

    progress("parsing", 15, f"Parsing {filename}...")
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(raw_bytes)
        tmp_path = Path(tmp.name)
    try:
        doc = parse_script(tmp_path)
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass

    if not doc.scenes:
        raise ValueError("No scenes detected in script. Check scene headings (INT./EXT.).")

    llm = LLM(provider=provider)
    progress("breakdown", 35, f"Breaking down {len(doc.scenes)} scenes ({'offline' if offline else provider})...")
    bds = BreakdownAgent(llm=llm, offline=offline).run_all(doc)

    progress("shotlist", 65, f"Designing shot lists for {len(doc.scenes)} scenes...")
    shots = ShotListAgent(llm=llm, offline=offline, style=style).run_all(doc, bds)

    progress("scheduling", 88, "Optimizing shoot schedule...")
    sched = build_schedule(
        doc,
        bds,
        shots,
        unavailable=unavailable,
        split_long_scenes=split_long_scenes,
    )

    run_meta = {
        "offline": offline,
        "split_long_scenes": split_long_scenes,
        "llm": llm.usage_summary() if not offline else None,
    }
    emit_event(
        "pipeline_complete",
        filename=filename,
        scenes=len(doc.scenes),
        shots=sum(len(s.shots) for s in shots),
        days=sched.total_days,
        offline=offline,
        provider=provider,
    )
    return {
        "title": doc.title,
        "author": doc.author,
        "source_filename": filename,
        "provider": provider,
        "offline": offline,
        "style": style,
        "split_long_scenes": split_long_scenes,
        "unavailable": serialize_unavailable(unavailable),
        "script": doc.model_dump(),
        "breakdowns": [b.model_dump() for b in bds],
        "shotlists": [s.model_dump() for s in shots],
        "schedule": sched.model_dump(),
        "run_meta": run_meta,
    }


def start_pipeline_job(
    store: ProjectStore,
    *,
    raw_bytes: bytes,
    filename: str,
    provider: str,
    offline: bool,
    style: str,
    unavailable: dict[str, set[int]],
    split_long_scenes: bool,
    sync: bool = False,
) -> dict[str, Any]:
    """Run pipeline synchronously (tests / fast offline) or in a background thread."""
    job = store.create_job(stage="queued", message=f"Starting pipeline for {filename}...")

    def _worker() -> None:
        try:
            payload = run_pipeline_from_bytes(
                raw_bytes=raw_bytes,
                filename=filename,
                provider=provider,
                offline=offline,
                style=style,
                unavailable=unavailable,
                split_long_scenes=split_long_scenes,
                on_progress=lambda stage, pct, msg: store.update_job(
                    job["id"], stage=stage, progress=pct, message=msg
                ),
            )
            project = store.save_project(**payload)
            store.update_job(
                job["id"],
                status="completed",
                stage="done",
                progress=100,
                message=f"Ready: {project['title']} ({len(project['schedule']['days'])} shoot days)",
                project_id=project["id"],
            )
        except Exception as exc:
            emit_event("pipeline_error", job_id=job["id"], error=type(exc).__name__)
            store.update_job(
                job["id"],
                status="failed",
                stage="error",
                progress=100,
                message="Pipeline failed.",
                error=str(exc),
            )

    if sync:
        _worker()
        return store.get_job(job["id"])  # type: ignore[return-value]

    t = threading.Thread(target=_worker, daemon=True, name=f"ff-job-{job['id']}")
    t.start()
    return store.get_job(job["id"])  # type: ignore[return-value]


def reschedule_project_data(
    project: dict[str, Any],
    *,
    unavailable: dict[str, set[int]],
    split_long_scenes: bool,
    move_minutes: int = 60,
) -> dict[str, Any]:
    doc = ScriptDoc.model_validate(project["script"])
    bds = [SceneBreakdown.model_validate(b) for b in project["breakdowns"]]
    shots = [SceneShotList.model_validate(s) for s in project["shotlists"]]
    sched = build_schedule(
        doc,
        bds,
        shots,
        unavailable=unavailable,
        move_minutes=move_minutes,
        split_long_scenes=split_long_scenes,
    )
    return sched.model_dump()


def enrich_project(project: dict[str, Any]) -> dict[str, Any]:
    """Attach computed budget estimate, rate card defaults, and live conflict list."""
    rc = RateCard.model_validate(project.get("rate_card") or {})
    sched = Schedule.model_validate(project["schedule"])
    bds = [SceneBreakdown.model_validate(b) for b in project["breakdowns"]]
    budget = estimate_budget(sched, bds, rc)
    out = dict(project)
    out["rate_card"] = rc.model_dump()
    out["budget"] = budget.model_dump()
    out["conflicts"] = detect_conflicts(out)
    return out


def execute_chief_ad_turn(
    store: ProjectStore,
    project_id: str,
    *,
    message: str,
    offline: bool,
    provider: str,
    board_tasks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Run one Chief AD chat turn, execute validated actions, and log director decisions."""
    proj = store.get_project(project_id)
    if not proj:
        raise KeyError("Project not found.")
    enriched = enrich_project(proj)
    if board_tasks is not None:
        enriched["board_tasks"] = board_tasks
    llm = LLM(provider=provider)
    agent = ChiefADAgent(llm=llm, offline=offline)
    plan = agent.run(message, enriched, history=proj.get("chat", []))

    executed: list[str] = []
    decision_entries: list[dict[str, Any]] = []
    now = time.time()
    need_reschedule = False
    unavail = {k: set(v) for k, v in (proj.get("unavailable") or {}).items()}
    split_scenes = bool(proj.get("split_long_scenes", True))
    rate_card = RateCard.model_validate(proj.get("rate_card") or {})
    rate_changed = False

    for act in plan.actions:
        if act.type == "clear_unavailable":
            unavail = {}
            need_reschedule = True
            summary = "Cleared all cast unavailability."
            executed.append(summary)
            decision_entries.append({"ts": now, "action": act.type, "summary": summary})
        elif act.type == "set_unavailable" and act.character and act.days:
            who = act.character.strip().upper()
            valid_days = {int(d) for d in act.days if 1 <= int(d) <= 365}
            if valid_days:
                unavail.setdefault(who, set()).update(valid_days)
                need_reschedule = True
                summary = f"Marked {who} unavailable on day(s) {', '.join(map(str, sorted(valid_days)))}."
                executed.append(summary)
                decision_entries.append({"ts": now, "action": act.type, "summary": summary})
        elif act.type == "set_split_scenes" and act.flag is not None:
            split_scenes = bool(act.flag)
            need_reschedule = True
            summary = f"Set split_long_scenes = {split_scenes}."
            executed.append(summary)
            decision_entries.append({"ts": now, "action": act.type, "summary": summary})
        elif act.type == "approve_all":
            for sl in proj.get("shotlists", []):
                store.update_approval(project_id, sl["scene_number"], "approved", "Approved via Chief AD")
            summary = f"Approved all {len(proj.get('shotlists', []))} scene shot lists."
            executed.append(summary)
            decision_entries.append({"ts": now, "action": act.type, "summary": summary})
        elif act.type == "set_approval" and act.scene_number is not None:
            try:
                store.update_approval(project_id, act.scene_number, act.status, act.note)
                summary = f"Scene {act.scene_number} -> {act.status}" + (f" ({act.note})" if act.note else "")
                executed.append(summary)
                decision_entries.append({"ts": now, "action": act.type, "summary": summary})
            except KeyError:
                executed.append(f"Skipped: Scene {act.scene_number} not found.")
        elif act.type == "set_budget_param" and act.param and act.value is not None:
            if act.param == "contingency_pct":
                rate_card.contingency_pct = min(50.0, max(0.0, float(act.value)))
                rate_changed = True
                summary = f"Contingency set to {rate_card.contingency_pct:.1f}%."
                executed.append(summary)
                decision_entries.append({"ts": now, "action": act.type, "summary": summary})
            elif act.param == "budget_cap":
                rate_card.budget_cap = max(0.0, float(act.value))
                rate_changed = True
                summary = f"Budget cap set to {rate_card.currency} {rate_card.budget_cap:,.2f}."
                executed.append(summary)
                decision_entries.append({"ts": now, "action": act.type, "summary": summary})
        elif act.type == "set_country" and act.country:
            try:
                rate_card = rate_card_for_country(act.country, preserve_cap=None)
                rate_changed = True
                cname = COUNTRY_PRESETS[rate_card.country]["name"]
                summary = f"Switched budget country to {cname} ({rate_card.currency})."
                executed.append(summary)
                decision_entries.append({"ts": now, "action": act.type, "summary": summary})
            except ValueError:
                executed.append(f"Skipped: unsupported country '{act.country}'.")

    if need_reschedule:
        fresh = store.get_project(project_id)
        if fresh:
            sched_dict = reschedule_project_data(
                fresh,
                unavailable=unavail,
                split_long_scenes=split_scenes,
            )
            store.update_schedule(
                project_id,
                schedule=sched_dict,
                unavailable=serialize_unavailable(unavail),
                split_long_scenes=split_scenes,
            )

    if rate_changed:
        store.update_rate_card(project_id, rate_card.model_dump())

    updated_proj = enrich_project(store.get_project(project_id))  # type: ignore[arg-type]
    conflicts_after = updated_proj["conflicts"]

    store.append_chat_and_decisions(
        project_id,
        messages=[
            {"role": "user", "text": message.strip(), "ts": now},
            {
                "role": "assistant",
                "text": plan.reply,
                "actions": executed,
                "ts": time.time(),
            },
        ],
        decisions=decision_entries,
    )
    final_proj = enrich_project(store.get_project(project_id))  # type: ignore[arg-type]
    return {
        "reply": plan.reply,
        "actions_executed": executed,
        "conflicts": conflicts_after,
        "project": final_proj,
    }


def render_schedule_md(project: dict[str, Any]) -> str:
    from filmforce.schemas.schedule import Schedule

    doc = ScriptDoc.model_validate(project["script"])
    sched = Schedule.model_validate(project["schedule"])
    return schedule_to_markdown(doc, sched)


def render_shotlist_csv(project: dict[str, Any]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([
        "shot",
        "scene",
        "size",
        "angle",
        "movement",
        "lens_mm",
        "subject",
        "description",
        "purpose",
        "approval_status",
        "director_note",
    ])
    approvals = project.get("approvals") or {}
    for sl in project.get("shotlists", []):
        sc_num = sl["scene_number"]
        note = (approvals.get(str(sc_num)) or {}).get("note", "")
        status = sl.get("approval_status", "pending")
        for s in sl.get("shots", []):
            w.writerow([
                s.get("id", ""),
                sc_num,
                s.get("size", ""),
                s.get("angle", ""),
                s.get("movement", ""),
                s.get("lens_mm") or "",
                s.get("subject", ""),
                s.get("description", ""),
                s.get("purpose", ""),
                status,
                note,
            ])
    return buf.getvalue()
