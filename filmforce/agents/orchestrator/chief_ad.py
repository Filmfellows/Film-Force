"""All-in Chief AD orchestrator: script-aware assistant, creative brainstormer, and command runner."""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

from filmforce.core.agent_base import Agent, load_prompt, wrap_untrusted
from filmforce.core.llm import LLM
from filmforce.schemas.breakdown import SceneBreakdown
from filmforce.schemas.budget import RateCard
from filmforce.schemas.schedule import Schedule
from filmforce.tools.budget.calculator import (
    COUNTRY_PRESETS,
    estimate_budget,
    resolve_country_code,
)

ActionType = Literal[
    "set_unavailable",
    "clear_unavailable",
    "set_split_scenes",
    "set_approval",
    "approve_all",
    "set_budget_param",
    "set_country",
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
    country: str | None = None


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
        conflicts.append(
            f"{len(pending)} scene shot list(s) still awaiting director approval ({', '.join(map(str, pending))})."
        )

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

    def __init__(self, llm: LLM | None = None, offline: bool = True, prompt_version: str = "chief_ad_v2") -> None:
        self.llm = llm or LLM()
        self.offline = offline
        self.prompt_version = prompt_version
        self.system = load_prompt(prompt_version)

    def run(self, task: str, context: dict[str, Any] | None = None) -> ChiefADPlan:
        if context is None:
            raise ValueError("ChiefADAgent requires project context.")
        if self.offline:
            return self._offline(task, context)
        return self._llm(task, context)

    def _script_digest(self, project: dict[str, Any]) -> str:
        """Compact per-scene digest giving Chief AD full awareness of the screenplay."""
        scenes = project.get("script", {}).get("scenes", [])
        bds = {b["scene_number"]: b for b in project.get("breakdowns", [])}
        sls = {s["scene_number"]: s for s in project.get("shotlists", [])}
        lines: list[str] = []
        for s in scenes[:40]:  # cap to keep context bounded for long features
            num = s["number"]
            bd = bds.get(num, {})
            sl = sls.get(num, {})
            snippet = " ".join(str(s.get("text", "")).split())[:220]
            sfx = ", ".join(bd.get("sfx", [])) or "-"
            safety = ", ".join(bd.get("safety_notes", [])) or "-"
            lines.append(
                f"Sc {num} | {s['heading']} | Cast: {', '.join(s.get('characters', [])) or 'none'} "
                f"| Cx {bd.get('complexity', 1)} | Shots {len(sl.get('shots', []))} ({sl.get('approval_status', 'pending')}) "
                f"| SFX: {sfx} | Safety: {safety}\n  Excerpt: {snippet}"
            )
        if len(scenes) > 40:
            lines.append(f"... ({len(scenes) - 40} additional scenes omitted for token safety)")
        return "\n".join(lines)

    def _summary_context(self, project: dict[str, Any], conflicts: list[str]) -> str:
        sched = Schedule.model_validate(project["schedule"])
        bds = [SceneBreakdown.model_validate(b) for b in project["breakdowns"]]
        rc = RateCard.model_validate(project.get("rate_card") or {})
        budget = estimate_budget(sched, bds, rc)
        country_name = COUNTRY_PRESETS.get(rc.country, {}).get("name", rc.country)
        cast = sorted({c for d in sched.days for c in d.cast})
        return (
            f"Title: {project['title']} | Style: {project.get('style') or 'unspecified'}\n"
            f"Scenes: {len(project['script']['scenes'])}, Shoot days: {sched.total_days} ({sched.status})\n"
            f"Split long scenes: {project.get('split_long_scenes', True)}\n"
            f"Cast: {', '.join(cast) or 'none'} | Unavailable: {project.get('unavailable', {})}\n"
            f"Country/Budget: {country_name} ({rc.country}) — {budget.currency} {budget.grand_total:,.2f} "
            f"(subtotal {budget.subtotal:,.2f}, contingency {rc.contingency_pct:.1f}% = {budget.contingency:,.2f}, cap {rc.budget_cap})\n"
            f"Current conflicts:\n" + ("\n".join(f"- {c}" for c in conflicts) or "- None")
            + f"\n\nSCRIPT DIGEST:\n{self._script_digest(project)}"
        )

    def _llm(self, message: str, project: dict[str, Any]) -> ChiefADPlan:
        conflicts = detect_conflicts(project)
        user = (
            f"{wrap_untrusted(self._summary_context(project, conflicts), 'untrusted_project_data')}\n\n"
            f"DIRECTOR MESSAGE:\n{wrap_untrusted(message)}"
        )
        plan = self.llm.structured(
            tier=self.model_tier,
            system=self.system,
            user=user,
            schema=ChiefADPlan,
            tool_name="submit_chief_ad_plan",
            max_tokens=2500,
        )
        if not plan.conflicts:
            plan.conflicts = conflicts
        return plan

    def _offline_brainstorm(self, low: str, project: dict[str, Any], budget: Any, rc: RateCard) -> str | None:
        scenes = project.get("script", {}).get("scenes", [])
        bds = project.get("breakdowns", [])
        title = project.get("title", "Your film")
        locs = list(dict.fromkeys(s.get("location", "") for s in scenes if s.get("location")))
        chars = sorted({c for s in scenes for c in s.get("characters", [])})
        sfx_scenes = [b["scene_number"] for b in bds if b.get("sfx")]
        magic_scenes = [s["number"] for s in scenes if "DAWN" in s.get("time_of_day", "") or "DUSK" in s.get("time_of_day", "")]

        # Scene-specific deep dive (e.g., "tell me about scene 6" / "ideas for scene 3")
        m_sc = re.search(r"\bscene\s+(\d+)\b", low)
        if m_sc and not any(k in low for k in ("approve", "revise", "revision")):
            num = int(m_sc.group(1))
            sc = next((s for s in scenes if s["number"] == num), None)
            if sc:
                bd = next((b for b in bds if b["scene_number"] == num), {})
                sl = next((x for x in project.get("shotlists", []) if x["scene_number"] == num), {})
                excerpt = " ".join(str(sc.get("text", "")).split())[:260]
                return (
                    f"Scene {num} — {sc['heading']}\n"
                    f"• Beat / Excerpt: {excerpt}...\n"
                    f"• Cast: {', '.join(sc.get('characters', [])) or 'silent / visual'} | Complexity {bd.get('complexity', 1)}/5 | {len(sl.get('shots', []))} shots\n"
                    f"• SFX: {', '.join(bd.get('sfx', [])) or 'none'} | Safety: {', '.join(bd.get('safety_notes', [])) or 'standard'}\n"
                    f"• Creative idea: Open on a tactile sound/detail before cutting wide to orient the audience, "
                    f"and lock your emotional close-up early while the energy/light is fresh."
                )

        if any(k in low for k in ("save money", "cut cost", "cheaper", "lower budget", "reduce budget", "low budget")):
            tips = [
                f"1. Consolidate locations: you currently have {len(locs)} location(s) ({', '.join(locs[:4])}); combining two interiors cuts company moves and permits.",
            ]
            if magic_scenes:
                tips.append(
                    f"2. Re-time magic-hour scene(s) {', '.join(map(str, magic_scenes))} to pre-dawn tungsten/day-for-dusk or split fewer wide shots — saves the {rc.magic_hour_premium_pct:.0f}% magic-hour turnaround premium."
                )
            if sfx_scenes:
                tips.append(
                    f"3. Practical-to-minimal SFX on scene(s) {', '.join(map(str, sfx_scenes))}: shoot tight inserts for rain/smoke/fire instead of wide full-street rigs."
                )
            tips.append(
                f"4. Trim setups before trimming story: every day shaved saves roughly {budget.currency} {(rc.crew_day_rate + rc.equipment_day_rate):,.0f} in crew + kit."
            )
            return f"Cost-saving ideas for {title} ({budget.currency}):\n" + "\n".join(tips)

        if any(k in low for k in ("logline", "pitch", "festival", "poster", "trailer", "market")):
            lead = chars[0].title() if chars else "the protagonist"
            other = chars[1].title() if len(chars) > 1 else "an unexpected ally"
            return (
                f"Pitch & Release Brainstorm for {title}:\n"
                f"1. Logline angle: When {lead} uncovers something fragile inside {locs[0] if locs else 'a fading world'}, "
                f"{other} forces a choice before dawn changes everything.\n"
                f"2. Trailer hook: Open on a single ambient sound + one mysterious object insert, escalate through your highest-tension scene"
                f"{f' (Sc {sfx_scenes[-1]})' if sfx_scenes else ''}, cut to black before the final reveal.\n"
                f"3. Festival note: Pair a strong director's statement with 3 high-contrast stills (one wide atmosphere, one tactile prop insert, one emotional close-up)."
            )

        if any(k in low for k in ("visual", "style", "camera", "lens", "lighting", "look", "color", "colour")):
            style = project.get("style") or "naturalistic handheld"
            return (
                f"Visual Direction Brainstorm ({style}):\n"
                f"1. Contrast rule: Keep early scenes cooler/tighter and let warmth bloom as {', '.join(c.title() for c in chars[:2]) or 'the characters'} connect.\n"
                f"2. Lens progression: 24–28mm for space & isolation, 35–50mm for human dialogue, 85mm+ only for turning-point inserts and emotional peaks.\n"
                f"3. Movement rule: Stay locked-off during moments of stillness; reserve handheld drift for panic, fire/rain, or unresolved tension.\n"
                f"4. Switch to **Gemini Live** mode in the dropdown for deeper shot-by-shot visual references tailored to every line of your script."
            )

        if any(k in low for k in ("brainstorm", "idea", "ending", "twist", "rewrite", "story", "pacing", "character", "arc", "creative")):
            last_num = scenes[-1]["number"] if scenes else 1
            return (
                f"Creative Brainstorm for {title}:\n"
                f"1. Alternate ending twist (Sc {last_num}): Instead of resolving everything cleanly, end on a quiet unanswered frame that echoes Scene 1's opening image.\n"
                f"2. Raise mid-point stakes: Add a ticking clock or subtle physical clue in the middle act so the transition into the climax feels urgent.\n"
                f"3. Subtext pass: Look at your highest-dialogue scene and replace 1–2 spoken explanations with a single prop action or silence.\n"
                f"4. Contrast the locations: Use sound bridges (L-cuts / J-cuts) to glue {locs[0] if locs else 'Scene 1'} into the next scene effortlessly.\n"
                f"5. Tip: Switch the mode selector to **Gemini Live** for full co-writer brainstorming across your exact dialogue and beats."
            )

        return None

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

        # 1. Country / currency switch command
        m_country = re.search(
            r"\b(?:switch|change|set|use)\b.*\b(?:country|budget|rates|currency|market)\s+(?:to|for|in)?\s*([a-z .]+)",
            low,
        )
        if m_country:
            code = resolve_country_code(m_country.group(1).strip(" .!?"))
            if code:
                cname = COUNTRY_PRESETS[code]["name"]
                curr = COUNTRY_PRESETS[code]["currency"]
                actions.append(ChiefADAction(type="set_country", country=code))
                reply_parts.append(f"Switched budget rate card to {cname} ({curr}) and recalculated totals.")

        # 2. Cast unavailability commands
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
                who = re.sub(r"^(?:PLEASE|CAN YOU|MARK|SET|MAKE)\s+", "", who).strip()
                days = [int(x) for x in re.findall(r"\d+", m_unavail.group(2)) if 1 <= int(x) <= 365]
                if who and days:
                    actions.append(ChiefADAction(type="set_unavailable", character=who, days=days))
                    reply_parts.append(
                        f"Marked {who} unavailable on day(s) {', '.join(map(str, days))} and re-solving schedule."
                    )

        # 3. Scene splitting toggle
        if re.search(r"\b(disable|turn off|stop)\b.*\bsplit", low):
            actions.append(ChiefADAction(type="set_split_scenes", flag=False))
            reply_parts.append("Disabled automatic scene splitting and re-solved (legacy clamp mode).")
        elif re.search(r"\b(enable|turn on|allow)\b.*\bsplit", low):
            actions.append(ChiefADAction(type="set_split_scenes", flag=True))
            reply_parts.append("Enabled automatic scene splitting across light windows and re-solved.")

        # 4. Director approval commands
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

        # 5. Budget rate card tweaks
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

        # 6. Script-aware brainstorming & Q&A when no command matched
        if not actions:
            brain = self._offline_brainstorm(low, project, budget, rc)
            if brain:
                reply_parts.append(brain)
            elif any(k in low for k in ("budget", "cost", "price", "money", "spend")):
                cname = COUNTRY_PRESETS.get(rc.country, {}).get("name", rc.country)
                cap_str = f" (cap: {budget.currency} {rc.budget_cap:,.2f})" if rc.budget_cap is not None else ""
                reply_parts.append(
                    f"Estimated total ({cname}) is {budget.currency} {budget.grand_total:,.2f}{cap_str} "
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
                cname = COUNTRY_PRESETS.get(rc.country, {}).get("name", rc.country)
                reply_parts.append(
                    f"{project['title']} is scheduled for {sched.total_days} shoot day(s) ({sched.status}) "
                    f"with a {cname} baseline estimate of {budget.currency} {budget.grand_total:,.2f}. "
                    "Try: 'brainstorm ideas', 'save money', 'visual style', 'scene 6', 'logline', "
                    "'switch country to India', 'conflicts', or 'Mark Maya unavailable on day 1'."
                )

        return ChiefADPlan(reply="\n".join(reply_parts), actions=actions, conflicts=conflicts)
