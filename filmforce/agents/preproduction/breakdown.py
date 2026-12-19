"""Script Breakdown agent: Scene -> SceneBreakdown (LLM mode, with offline heuristic fallback)."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

from filmforce.core.agent_base import Agent, load_prompt, wrap_untrusted
from filmforce.core.llm import LLM
from filmforce.schemas.breakdown import SceneBreakdown
from filmforce.schemas.scene import Scene, ScriptDoc

_KEYWORDS = {
    "sfx": ["rain", "smoke", "fire", "flame", "foam", "steam", "fog", "explosion"],
    "vehicles": ["taxi", "car", "truck", "bus", "fire engine", "van", "motorbike"],
    "extras": ["crowd", "patrons", "extras", "firefighters", "audience", "passersby"],
    "stunts": ["fall", "fight", "crash", "jump", "chase"],
}


class BreakdownAgent(Agent):
    name = "script_breakdown"
    department = "preproduction"
    model_tier = "standard"

    def __init__(
        self,
        llm: LLM | None = None,
        offline: bool = False,
        workers: int = 4,
        prompt_version: str = "breakdown_v2",
    ):
        self.llm = llm or LLM()
        self.offline = offline
        self.workers = workers
        self.prompt_version = prompt_version
        self.system = load_prompt(prompt_version)

    def run(self, task: Scene, context: ScriptDoc | None = None) -> SceneBreakdown:
        return self._offline(task) if self.offline else self._llm(task, context)

    def run_all(self, doc: ScriptDoc) -> list[SceneBreakdown]:
        if self.offline:
            return [self.run(s, doc) for s in doc.scenes]
        # Respect free-tier pacing by running sequentially when RPM pacing is tight
        effective_workers = 1 if (self.llm.rpm > 0 and self.llm.rpm <= 15) else self.workers
        if effective_workers == 1:
            return [self.run(s, doc) for s in doc.scenes]
        with ThreadPoolExecutor(max_workers=effective_workers) as pool:
            return list(pool.map(lambda s: self.run(s, doc), doc.scenes))

    # ---- LLM mode -------------------------------------------------------
    def _build_user_prompt(self, scene: Scene, doc: ScriptDoc | None) -> str:
        ctx = ""
        if doc:
            ctx = (
                f"Film: {doc.title}. {len(doc.scenes)} scenes. "
                f"Principal characters: {', '.join(doc.character_index())}.\n"
            )
        header = (
            f"{ctx}Scene {scene.number}: {scene.heading}\n"
            f"Characters with dialogue: {', '.join(scene.characters) or 'none'}\n\n"
        )
        return header + wrap_untrusted(scene.text)

    def _llm(self, scene: Scene, doc: ScriptDoc | None) -> SceneBreakdown:
        user = self._build_user_prompt(scene, doc)
        result = self.llm.structured(
            tier=self.model_tier,
            system=self.system,
            user=user,
            schema=SceneBreakdown,
            tool_name="submit_breakdown",
        )
        result.scene_number = scene.number
        return result

    # ---- Offline heuristic (no API key; for tests and demos) ------------
    def _offline(self, scene: Scene) -> SceneBreakdown:
        low = scene.text.lower()
        found = {
            k: [w for w in words if re.search(rf"\b{re.escape(w)}\b", low)]
            for k, words in _KEYWORDS.items()
        }
        safety = []
        if any(w in low for w in ("fire", "flame", "nitrate", "flammable")):
            safety.append("Fire/flammable material precaution required")
        if "rain" in found["sfx"]:
            safety.append("Wet-down / electrical protection required")
        if found["vehicles"]:
            safety.append("Picture vehicle lock-up & traffic control")
        score = 1 + (scene.int_ext != "INT") + (scene.time_of_day in {"NIGHT", "DAWN", "DUSK"})
        score += bool(found["sfx"]) + bool(found["vehicles"]) + (len(found["extras"]) > 0)
        return SceneBreakdown(
            scene_number=scene.number,
            cast=list(scene.characters),
            extras=found["extras"],
            vehicles=found["vehicles"],
            sfx=found["sfx"],
            stunts=found["stunts"],
            safety_notes=safety,
            complexity=min(5, score),
            notes="Offline heuristic (keyword-based). Run without --offline for a full AI breakdown.",
        )
