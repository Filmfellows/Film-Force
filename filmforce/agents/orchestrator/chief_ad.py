"""Chief AD orchestrator: inspects conflicts, answers questions, and executes safe director commands."""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from filmforce.core.agent_base import Agent, load_prompt, wrap_untrusted
from filmforce.core.llm import LLM
from filmforce.schemas.breakdown import SceneBreakdown
from filmforce.schemas.budget import RateCard
from filmforce.schemas.schedule import Schedule
from filmforce.tools.budget.calculator import estimate_budget

ActionType = Literal[
    "set_unavailable",
    "clear_unavailable",
    "set_split_scenes",
    "set_approval",
    "approve_all",
    "set_budget_param",
]


class ChiefADAction(BaseModel):
    type: ActionType
    character: str = ""
    days: list[int] = Field(default_factory=list)
    scene_number: int | None = None
    status: Literal["pending", "approved", "revision_requested"] = "approved"
    note: str = ""
    flag: bool | None = None
    param: Literal["contingency_pct", "budget_cap"] | None = None
    value: float | None = None


class ChiefADPlan(BaseModel):
    reply: str
    actions: list[ChiefADAction] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)


def detect_conflicts(project: dict[str, Any]) -> list[str]:
    """Deterministically detect scheduling, approval, safety, and budget conflicts."""
    conflicts: list[str] = []
    sched = Schedule.model_validate(project["schedule"])
    bds = [SceneBreakdown.model_validate(b) for b in project["breakdowns"]]
    sls = project.get("shotlists") or []
    rc = RateCard.model_validate(project.get("rate_card") or {})
    budget = estimate_budget(sched, bds, rc)

    if sched.status not in ("OPTIMAL", "FEASIBLE", "HEURISTIC"):
        conflicts.append(f"Schedule status is {sched.status}: check cast availability constraints.")

    for w in sched.warnings:
        conflicts.append(f"Schedule: {w}")

    pending = [sl["scene_number"] for sl in sls if sl.get("approval_status") == "pending"]
    revisions = [sl["scene_number"] for sl in sls if sl.get("approval_status") == "revision_requested"]
    if revisions:
        conflicts.append(f"Director requested revisions on scene(s): {', '.join(map(str, revisions))}.")
    if pending:
        conflicts.append(f"{len(pending)} scene shot list(s) still awaiting director approval ({', '.join(map(str, pending))}).")

    if sched.days:
        day1_scenes = set(sched.days[0].scenes)
        unapproved_day1 = sorted(day1_scenes & set(pending + revisions))
        if unapproved_day1:
            conflicts.append(f"Day 1 includes unapproved scene(s): {', '.join(map(str, unapproved_day1))}.")

    safety_scenes = [b.scene_number for b in bds if b.safety_notes]
    if safety_scenes:
        conflicts.append(f"Safety precautions required on scene(s): {', '.join(map(str, safety_scenes))}.")

    if budget.over_cap:
        conflicts.append(
            f"Budget exceeds cap by {budget.currency} {budget.cap_delta:,.2f} "
            f"(Est. {budget.grand_total:,.2f} vs cap {rc.budget_cap:,.2f})."
        )
    return conflicts


class ChiefADAgent(Agent):
    name = "chief_ad"
    department = "orchestration"
    model_tier = "standard"

    def __init__(self, llm: LLM | None = None, offline: bool = True) -> None:
        self.llm = llm or LLM()
        self.offline = offline
        self.system = load_prompt("chief_ad_v1")

    def run(self, task: str, context: dict[str, Any] | None = None) -> ChiefADPlan:
        if context is None:
            raise ValueError("ChiefADAgent requires project context.")
        if self.offline:
            return self._offline(task, context)
        return self._llm(task, context)

    def _summary_context(self, project: dict[str, Any], conflicts: list[str]) -> str:
        sched = Schedule.model_validate(project["schedule"])
        bds = [SceneBreakdown.model_validate(b) for b in project["breakdowns"]]
        rc = RateCard.model_validate(project.get("rate_card") or {})
        budget = estimate_budget(sched, bds, rc)
        cast = sorted({c for d in sched.days for c in d.cast})
        return (
            f"Title: {project['title']}\n"
            f"Scenes: {len(project['script']['scenes'])}, Shoot days: {sched.total_days} ({sched.status})\n"
            f"Split long scenes: {project.get('split_long_scenes', True)}\n"
            f"Cast: {', '.join(cast)}\n"
            f"Unavailable: {project.get('unavailable', {})}\n"
            f"Budget estimate: {budget.currency} {budget.grand_total:,.2f} "
            f"(subtotal {budget.subtotal:,.2f}, contingency {budget.contingency:,.2f}, cap {rc.budget_cap})\n"
            f"Current conflicts:\n" + "\n".join(f"- {c}" for c in conflicts)
        )

    def _llm(self, message: str, project: dict[str, Any]) -> ChiefADPlan:
        conflicts = detect_conflicts(project)
        user = (
            f"PROJECT SUMMARY:\n{self._summary_context(project, conflicts)}\n\n"
            f"DIRECTOR MESSAGE:\n{wrap_untrusted(message)}"
        )
        plan = self.llm.structured(
            tier=self.model_tier,
            system=self.system,
            user=user,
            schema=ChiefADPlan,
            tool_name="submit_chief_ad_plan",
        )
        if not plan.conflicts:
            plan.conflicts = conflicts
        return plan

    def _offline(self, message: str, project: dict[str, Any]) -> ChiefADPlan:
        msg = message.strip()
        low = msg.lower()
        conflicts = detect_conflicts(project)
        sched = Schedule.model_validate(project["schedule"])
        bds = [SceneBreakdown.model_validate(b) for b in project["breakdowns"]]
        rc = RateCard.model_validate(project.get("rate_card") or {})
        budget = estimate_budget(sched, bds, rc)
        actions: list[ChiefADAction] = []
        reply_parts: list[str] = []

        # 1. Cast unavailability commands
        if re.search(r"\b(clear|reset)\b.*\b(unavail|avail)", low):
            actions.append(ChiefADAction(type="clear_unavailable"))
            reply_parts.append("Cleared all cast unavailability constraints and re-scheduled.")
        else:
            m_unavail = re.search(
                r"\b(?:mark|set|put)?\s*([a-z][a-z' -]{1,24}?)\s+(?:is\s+)?unavailable\s+(?:on\s+)?(?:day[s]?\s*)?([\d,\s]+)",
                low,
            )
            if m_unavail:
                who = m_unavail.group(1).strip().upper()
                # Remove leading filler words like "please"
                who = re.sub(r"^(?:PLEASE|CAN YOU|MARK|SET|MAKE)\s+", "", who).strip()
                days = [int(x) for x in re.findall(r"\d+", m_unavail.group(2)) if 1 <= int(x) <= 365]
                if who and days:
                    actions.append(ChiefADAction(type="set_unavailable", character=who, days=days))
                    reply_parts.append(f"Marked {who} unavailable on day(s) {', '.join(map(str, days))} and re-solving schedule.")

        # 2. Scene splitting toggle
        if re.search(r"\b(disable|turn off|stop)\b.*\bsplit", low):
            actions.append(ChiefADAction(type="set_split_scenes", flag=False))
            reply_parts.append("Disabled automatic scene splitting and re-solved (legacy clamp mode).")
        elif re.search(r"\b(enable|turn on|allow)\b.*\bsplit", low):
            actions.append(ChiefADAction(type="set_split_scenes", flag=True))
            reply_parts.append("Enabled automatic scene splitting across light windows and re-solved.")

        # 3. Director approval commands
        if re.search(r"\bapprove\s+all\b", low):
            actions.append(ChiefADAction(type="approve_all"))
            reply_parts.append("Approved all scene shot lists.")
        else:
            m_app = re.search(r"\bapprove\s+scene\s+(\d+)\b", low)
            if m_app:
                sc = int(m_app.group(1))
                actions.append(ChiefADAction(type="set_approval", scene_number=sc, status="approved"))
                reply_parts.append(f"Marked Scene {sc} shot list as approved.")
            m_rev = re.search(r"\b(?:revise|revision|request revision)\s+(?:for\s+)?scene\s+(\d+)(?:[:\-]\s*(.+))?", low)
            if m_rev:
                sc = int(m_rev.group(1))
                note = (m_rev.group(2) or "").strip()
                actions.append(
                    ChiefADAction(type="set_approval", scene_number=sc, status="revision_requested", note=note)
                )
                reply_parts.append(f"Flagged Scene {sc} for revision" + (f" ({note})." if note else "."))

        # 4. Budget rate card tweaks
        m_cont = re.search(r"\bcontingency\b[^0-9]{0,18}(\d+(?:\.\d+)?)\s*%?", low)
        if m_cont:
            val = min(50.0, max(0.0, float(m_cont.group(1))))
            actions.append(ChiefADAction(type="set_budget_param", param="contingency_pct", value=val))
            reply_parts.append(f"Updated contingency to {val:.1f}% and recalculated budget.")
        m_cap = re.search(r"\b(?:budget\s+cap|cap)\b[^0-9]{0,18}(\d+(?:,\d{3})*(?:\.\d+)?)", low)
        if m_cap:
            val = float(m_cap.group(1).replace(",", ""))
            actions.append(ChiefADAction(type="set_budget_param", param="budget_cap", value=val))
            reply_parts.append(f"Set budget cap to {budget.currency} {val:,.2f}.")

        # 5. Informational Q&A if no write command matched (or combined)
        if not actions:
            if any(k in low for k in ("budget", "cost", "price", "money", "spend")):
                cap_str = f" (cap: {budget.currency} {rc.budget_cap:,.2f})" if rc.budget_cap is not None else ""
                reply_parts.append(
                    f"Estimated total is {budget.currency} {budget.grand_total:,.2f}{cap_str} "
                    f"across {budget.days} shoot day(s) and {budget.actor_days} actor-day(s) "
                    f"(subtotal {budget.subtotal:,.2f} + contingency {budget.contingency:,.2f})."
                )
            elif any(k in low for k in ("conflict", "risk", "problem", "issue", "warn")):
                if conflicts:
                    reply_parts.append("I found these active items to review:\n" + "\n".join(f"• {c}" for c in conflicts))
                else:
                    reply_parts.append("All clear — no scheduling, approval, or budget conflicts right now.")
            elif any(k in low for k in ("safe", "fire", "rain", "hazard", "stunt")):
                safes = [f"Sc {b.scene_number}: {', '.join(b.safety_notes)}" for b in bds if b.safety_notes]
                reply_parts.append(
                    "Safety checklist:\n" + "\n".join(f"• {s}" for s in safes)
                    if safes
                    else "No special hazards flagged in the current breakdowns."
                )
            elif any(k in low for k in ("approv", "pending", "sign")):
                pend = [sl["scene_number"] for sl in project["shotlists"] if sl.get("approval_status") == "pending"]
                reply_parts.append(
                    f"{len(pend)} scene(s) still pending approval: {', '.join(map(str, pend))}."
                    if pend
                    else "Every scene shot list has been reviewed."
                )
            else:
                reply_parts.append(
                    f"{project['title']} is scheduled for {sched.total_days} shoot day(s) ({sched.status}) "
                    f"at an estimated {budget.currency} {budget.grand_total:,.2f}. "
                    "Try: 'conflicts', 'budget', 'safety', 'Mark Maya unavailable on day 1', "
                    "'Approve scene 2', or 'Set contingency to 15%'."
                )

        return ChiefADPlan(reply="\n".join(reply_parts), actions=actions, conflicts=conflicts)
