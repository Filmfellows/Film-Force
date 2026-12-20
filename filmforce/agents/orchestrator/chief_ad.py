"""All-in Chief AD orchestrator: regulated cinema Gemini assistant with multi-turn memory."""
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

_OFF_TOPIC_RE = re.compile(
    r"\b(bitcoin|crypto|ethereum|stock market|forex|tax return|diagnose|prescription|medication|"
    r"recipe for|bake a cake|homework|calculus|hack into|exploit password|election poll|"
    r"political party|weather forecast|football score|cricket score)\b",
    re.I,
)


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

    def __init__(self, llm: LLM | None = None, offline: bool = True, prompt_version: str = "chief_ad_v3") -> None:
        self.llm = llm or LLM()
        self.offline = offline
        self.prompt_version = prompt_version
        self.system = load_prompt(prompt_version)

    def run(
        self,
        task: str,
        context: dict[str, Any] | None = None,
        *,
        history: list[dict[str, Any]] | None = None,
    ) -> ChiefADPlan:
        if context is None:
            raise ValueError("ChiefADAgent requires project context.")
        if self.offline:
            return self._offline(task, context)
        return self._llm(task, context, history=history)

    def _script_digest(self, project: dict[str, Any]) -> str:
        """Compact per-scene digest giving Chief AD full awareness of the screenplay."""
        scenes = project.get("script", {}).get("scenes", [])
        bds = {b["scene_number"]: b for b in project.get("breakdowns", [])}
        sls = {s["scene_number"]: s for s in project.get("shotlists", [])}
        lines: list[str] = []
        for s in scenes[:60]:
            num = s["number"]
            bd = bds.get(num, {})
            sl = sls.get(num, {})
            snippet = " ".join(str(s.get("text", "")).split())[:340]
            sfx = ", ".join(bd.get("sfx", [])) or "-"
            safety = ", ".join(bd.get("safety_notes", [])) or "-"
            lines.append(
                f"Sc {num} | {s['heading']} | Cast: {', '.join(s.get('characters', [])) or 'none'} "
                f"| Cx {bd.get('complexity', 1)} | Shots {len(sl.get('shots', []))} ({sl.get('approval_status', 'pending')}) "
                f"| SFX: {sfx} | Safety: {safety}\n  Excerpt: {snippet}"
            )
        if len(scenes) > 60:
            lines.append(f"... ({len(scenes) - 60} additional scenes omitted for token safety)")
        return "\n".join(lines)

    def _history_block(self, history: list[dict[str, Any]] | None) -> str:
        if not history:
            return "(no previous turns)"
        recent = history[-10:]
        lines = []
        for m in recent:
            role = "DIRECTOR" if m.get("role") == "user" else "CHIEF AD"
            text = str(m.get("text", "")).strip()[:1200]
            if text:
                lines.append(f"{role}: {text}")
        return "\n".join(lines) if lines else "(no previous turns)"

    def _summary_context(self, project: dict[str, Any], conflicts: list[str]) -> str:
        sched = Schedule.model_validate(project["schedule"])
        bds = [SceneBreakdown.model_validate(b) for b in project["breakdowns"]]
        rc = RateCard.model_validate(project.get("rate_card") or {})
        budget = estimate_budget(sched, bds, rc)
        country_name = COUNTRY_PRESETS.get(rc.country, {}).get("name", rc.country)
        cast = sorted({c for d in sched.days for c in d.cast})
        board_tasks = project.get("board_tasks") or []
        open_tasks = [t for t in board_tasks if t.get("status") != "done"]
        board_lines = "\n".join(
            f"- {t['issue_key']} [{t['status']}|{t['priority']}|@{t['assignee_role']}] {t['title']}"
            for t in open_tasks[:25]
        ) or "- No open board tasks"
        return (
            f"Title: {project['title']} | Author: {project.get('author') or '-'} | Style: {project.get('style') or 'unspecified'}\n"
            f"Scenes: {len(project['script']['scenes'])}, Shoot days: {sched.total_days} ({sched.status})\n"
            f"Split long scenes: {project.get('split_long_scenes', True)}\n"
            f"Cast: {', '.join(cast) or 'none'} | Unavailable: {project.get('unavailable', {})}\n"
            f"Country/Budget: {country_name} ({rc.country}) — {budget.currency} {budget.grand_total:,.2f} "
            f"(subtotal {budget.subtotal:,.2f}, contingency {rc.contingency_pct:.1f}% = {budget.contingency:,.2f}, cap {rc.budget_cap})\n"
            f"Current conflicts:\n" + ("\n".join(f"- {c}" for c in conflicts) or "- None")
            + f"\n\nOPEN BOARD TASKS ({len(open_tasks)}):\n{board_lines}"
            + f"\n\nSCRIPT DIGEST:\n{self._script_digest(project)}"
        )

    def _llm(
        self,
        message: str,
        project: dict[str, Any],
        *,
        history: list[dict[str, Any]] | None = None,
    ) -> ChiefADPlan:
        conflicts = detect_conflicts(project)
        hist_text = self._history_block(history)
        user = (
            f"{wrap_untrusted(self._summary_context(project, conflicts), 'untrusted_project_data')}\n\n"
            f"{wrap_untrusted(hist_text, 'untrusted_conversation_history')}\n\n"
            f"LATEST DIRECTOR MESSAGE:\n{wrap_untrusted(message)}"
        )
        plan = self.llm.structured(
            tier=self.model_tier,
            system=self.system,
            user=user,
            schema=ChiefADPlan,
            tool_name="submit_chief_ad_plan",
            max_tokens=4000,
        )
        if not plan.conflicts:
            plan.conflicts = conflicts
        return plan

    def _safe_label(self, raw: str, fallback: str) -> str:
        """Keep offline templates clean: avoid splicing non-ASCII script snippets mid-sentence."""
        cleaned = " ".join(str(raw or "").split())
        if not cleaned or any(ord(ch) > 127 for ch in cleaned):
            return fallback
        return cleaned[:48]

    def _offline_brainstorm(self, low: str, project: dict[str, Any], budget: Any, rc: RateCard) -> str | None:
        scenes = project.get("script", {}).get("scenes", [])
        bds = project.get("breakdowns", [])
        title = self._safe_label(project.get("title"), "your film")
        locs = [self._safe_label(s.get("location"), "") for s in scenes if s.get("location")]
        locs = [x for x in dict.fromkeys(locs) if x]
        chars = sorted({
            self._safe_label(c, "") for s in scenes for c in s.get("characters", []) if c
        })
        chars = [c for c in chars if c]
        sfx_scenes = [b["scene_number"] for b in bds if b.get("sfx")]
        magic_scenes = [
            s["number"] for s in scenes
            if "DAWN" in s.get("time_of_day", "") or "DUSK" in s.get("time_of_day", "")
        ]
        live_note = "\n\nNote: You are in **Offline AD** mode (rule-based). Select **Gemini Live** (requires GEMINI_API_KEY on the server) for full conversational cinema AI with multi-turn memory in any language."

        m_sc = re.search(r"\bscene\s+(\d+)\b", low)
        if m_sc and not any(k in low for k in ("approve", "revise", "revision")):
            num = int(m_sc.group(1))
            sc = next((s for s in scenes if s["number"] == num), None)
            if sc:
                bd = next((b for b in bds if b["scene_number"] == num), {})
                sl = next((x for x in project.get("shotlists", []) if x["scene_number"] == num), {})
                head = self._safe_label(sc.get("heading"), f"Scene {num}")
                return (
                    f"**Scene {num} — {head}**\n"
                    f"• Complexity: {bd.get('complexity', 1)}/5 | Shots: {len(sl.get('shots', []))} ({sl.get('approval_status', 'pending')})\n"
                    f"• SFX: {', '.join(bd.get('sfx', [])) or 'none'} | Safety: {', '.join(bd.get('safety_notes', [])) or 'standard'}\n"
                    "• Creative approach: Open on a tactile sound or prop detail before cutting wide, "
                    "and capture your emotional close-up early while the lighting and energy are freshest."
                    + live_note
                )

        if any(k in low for k in ("save money", "cut cost", "cheaper", "lower budget", "reduce budget", "low budget")):
            tips = [
                f"1. **Consolidate locations:** {len(locs)} location(s) detected; merging two interiors saves permits and company moves.",
            ]
            if magic_scenes:
                tips.append(
                    f"2. **Re-time magic hour (Sc {', '.join(map(str, magic_scenes))}):** shoot tighter setups or pre-dawn tungsten to cut the {rc.magic_hour_premium_pct:.0f}% magic-hour premium."
                )
            if sfx_scenes:
                tips.append(
                    f"3. **Scale down SFX (Sc {', '.join(map(str, sfx_scenes))}):** sell rain, smoke, or fire with tight practical inserts instead of wide full-set rigs."
                )
            tips.append(
                f"4. **Trim setups before trimming story:** every shoot day saved cuts roughly {budget.currency} {(rc.crew_day_rate + rc.equipment_day_rate):,.0f} in crew + equipment."
            )
            return f"**Cost-saving plan for {title} ({budget.currency}):**\n" + "\n".join(tips) + live_note

        if any(k in low for k in ("logline", "pitch", "festival", "poster", "trailer", "market")):
            lead = chars[0].title() if chars else "a guarded protagonist"
            other = chars[1].title() if len(chars) > 1 else "a catalyst figure"
            return (
                f"**Pitch & Release Brainstorm ({title}):**\n"
                f"1. **Logline angle:** When {lead} faces a quiet emotional reckoning, {other} pushes them toward an irreversible choice before the story runs out of time.\n"
                "2. **Trailer hook:** Start with a single evocative sound cue and an isolated prop insert, escalate through the highest-tension beat, and cut to black before the final turn.\n"
                "3. **Festival kit:** Prepare a 1-paragraph director's statement plus 3 contrasting stills (atmosphere wide, tactile prop insert, emotional close-up)."
                + live_note
            )

        if any(k in low for k in ("visual", "style", "camera", "lens", "lighting", "look", "color", "colour")):
            style = self._safe_label(project.get("style"), "naturalistic cinema")
            return (
                f"**Visual Direction ({style}):**\n"
                "1. **Color arc:** Hold cooler, restrained shadows early and warm the key light gradually as characters open up.\n"
                "2. **Lens grammar:** 24–28mm for environment and isolation, 35–50mm for honest dialogue, 85mm+ reserved strictly for emotional peaks.\n"
                "3. **Camera movement:** Lock off the tripod during silence and grief; let gentle handheld drift enter only when tension fractures.\n"
                "4. **Sound-first transitions:** Use J-cuts and L-cuts so room tone bridges scenes smoothly without heavy exposition."
                + live_note
            )

        if any(k in low for k in ("brainstorm", "idea", "ending", "twist", "rewrite", "story", "pacing", "character", "arc", "creative")):
            last_num = scenes[-1]["number"] if scenes else 1
            return (
                f"**Creative Brainstorm for {title}:**\n"
                f"1. **Echo ending (Sc {last_num}):** Mirror the opening frame visually so the audience feels the emotional shift without extra dialogue.\n"
                "2. **Subtext over explanation:** Replace one explicit spoken line in your peak scene with a pause, glance, or physical prop action.\n"
                "3. **Sensory motif:** Pick one recurring sound or object (rain, clock, photograph, footsteps) and evolve its meaning across the acts.\n"
                "4. **Rhythm contrast:** Place a breathless tight sequence directly after a quiet wide hold to double the emotional impact."
                + live_note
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

        # Regulated cinema-only guardrail
        if _OFF_TOPIC_RE.search(low):
            return ChiefADPlan(
                reply=(
                    "I'm your cinema-regulated **Chief AD** — I focus strictly on filmmaking, scripts, directing, "
                    "budgeting, scheduling, safety, and release strategy. Ask me anything about your film!"
                ),
                actions=[],
                conflicts=conflicts,
            )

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
                reply_parts.append(f"Switched budget rate card to **{cname} ({curr})** and recalculated totals.")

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
                        f"Marked **{who}** unavailable on day(s) {', '.join(map(str, days))} and re-solving schedule."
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
                reply_parts.append(f"Marked **Scene {sc}** shot list as approved.")
            m_rev = re.search(r"\b(?:revise|revision|request revision)\s+(?:for\s+)?scene\s+(\d+)(?:[:\-]\s*(.+))?", low)
            if m_rev:
                sc = int(m_rev.group(1))
                note = (m_rev.group(2) or "").strip()
                actions.append(
                    ChiefADAction(type="set_approval", scene_number=sc, status="revision_requested", note=note)
                )
                reply_parts.append(f"Flagged **Scene {sc}** for revision" + (f" ({note})." if note else "."))

        # 5. Budget rate card tweaks
        m_cont = re.search(r"\bcontingency\b[^0-9]{0,18}(\d+(?:\.\d+)?)\s*%?", low)
        if m_cont:
            val = min(50.0, max(0.0, float(m_cont.group(1))))
            actions.append(ChiefADAction(type="set_budget_param", param="contingency_pct", value=val))
            reply_parts.append(f"Updated contingency to **{val:.1f}%** and recalculated budget.")
        m_cap = re.search(r"\b(?:budget\s+cap|cap)\b[^0-9]{0,18}(\d+(?:,\d{3})*(?:\.\d+)?)", low)
        if m_cap:
            val = float(m_cap.group(1).replace(",", ""))
            actions.append(ChiefADAction(type="set_budget_param", param="budget_cap", value=val))
            reply_parts.append(f"Set budget cap to **{budget.currency} {val:,.2f}**.")

        # 6. Script-aware brainstorming & Q&A
        if not actions:
            brain = self._offline_brainstorm(low, project, budget, rc)
            if brain:
                reply_parts.append(brain)
            elif any(k in low for k in ("budget", "cost", "price", "money", "spend")):
                cname = COUNTRY_PRESETS.get(rc.country, {}).get("name", rc.country)
                cap_str = f" (cap: {budget.currency} {rc.budget_cap:,.2f})" if rc.budget_cap is not None else ""
                reply_parts.append(
                    f"Estimated total (**{cname}**) is **{budget.currency} {budget.grand_total:,.2f}**{cap_str} "
                    f"across {budget.days} shoot day(s) and {budget.actor_days} actor-day(s) "
                    f"(subtotal {budget.subtotal:,.2f} + contingency {budget.contingency:,.2f})."
                )
            elif any(k in low for k in ("conflict", "risk", "problem", "issue", "warn")):
                if conflicts:
                    reply_parts.append("**Active items to review:**\n" + "\n".join(f"• {c}" for c in conflicts))
                else:
                    reply_parts.append("All clear — no scheduling, approval, or budget conflicts right now.")
            elif any(k in low for k in ("safe", "fire", "rain", "hazard", "stunt")):
                safes = [f"Sc {b.scene_number}: {', '.join(b.safety_notes)}" for b in bds if b.safety_notes]
                reply_parts.append(
                    "**Safety checklist:**\n" + "\n".join(f"• {s}" for s in safes)
                    if safes
                    else "No special hazards flagged in the current breakdowns."
                )
            elif any(k in low for k in ("approv", "pending", "sign")):
                pend = [sl["scene_number"] for sl in project["shotlists"] if sl.get("approval_status") == "pending"]
                reply_parts.append(
                    f"**{len(pend)} scene(s)** still pending approval: {', '.join(map(str, pend))}."
                    if pend
                    else "Every scene shot list has been reviewed."
                )
            else:
                cname = COUNTRY_PRESETS.get(rc.country, {}).get("name", rc.country)
                reply_parts.append(
                    f"Scheduled for **{sched.total_days} shoot day(s)** ({sched.status}) "
                    f"with a {cname} baseline estimate of **{budget.currency} {budget.grand_total:,.2f}**.\n\n"
                    "Try: `brainstorm ideas`, `save money`, `visual style`, `scene 1`, `logline`, "
                    "`switch country to India`, `conflicts`, or `Mark Maya unavailable on day 1`.\n\n"
                    "For open-ended conversations like a full cinema Gemini (including Tamil/multilingual follow-ups), "
                    "switch the selector to **Gemini Live**."
                )

        return ChiefADPlan(reply="\n".join(reply_parts), actions=actions, conflicts=conflicts)
