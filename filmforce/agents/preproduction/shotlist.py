"""Shot List agent: (Scene, SceneBreakdown) -> SceneShotList."""
from __future__ import annotations

import string
from concurrent.futures import ThreadPoolExecutor

from filmforce.core.agent_base import Agent, load_prompt, wrap_untrusted
from filmforce.core.llm import LLM
from filmforce.schemas.breakdown import SceneBreakdown
from filmforce.schemas.scene import Scene, ScriptDoc
from filmforce.schemas.shot import SceneShotList, Shot


def _shot_suffix(index: int) -> str:
    """0->A, 25->Z, 26->AA, 27->AB (never wraps/collides past 26 shots)."""
    letters = string.ascii_uppercase
    out = ""
    n = index + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out = letters[rem] + out
    return out


class ShotListAgent(Agent):
    name = "shot_list"
    department = "preproduction"
    model_tier = "standard"
    requires_approval = True   # creative output: director signs off

    def __init__(
        self,
        llm: LLM | None = None,
        offline: bool = False,
        style: str = "",
        workers: int = 4,
        prompt_version: str = "shotlist_v2",
    ):
        self.llm = llm or LLM()
        self.offline = offline
        self.style = style
        self.workers = workers
        self.prompt_version = prompt_version
        self.system = load_prompt(prompt_version)

    def run(self, task: tuple[Scene, SceneBreakdown], context: ScriptDoc | None = None) -> SceneShotList:
        scene, bd = task
        result = self._offline(scene, bd) if self.offline else self._llm(scene, bd)
        for i, shot in enumerate(result.shots):
            shot.id = f"{scene.number}{_shot_suffix(i)}"
        result.scene_number = scene.number
        result.approval_status = "pending"
        return result

    def run_all(self, doc: ScriptDoc, breakdowns: list[SceneBreakdown]) -> list[SceneShotList]:
        pairs = list(zip(doc.scenes, breakdowns))
        if self.offline:
            return [self.run(p, doc) for p in pairs]
        effective_workers = 1 if (self.llm.rpm > 0 and self.llm.rpm <= 15) else self.workers
        if effective_workers == 1:
            return [self.run(p, doc) for p in pairs]
        with ThreadPoolExecutor(max_workers=effective_workers) as pool:
            return list(pool.map(lambda p: self.run(p, doc), pairs))

    def _build_user_prompt(self, scene: Scene, bd: SceneBreakdown) -> str:
        style = f"Director's style notes: {self.style}\n\n" if self.style else ""
        return (
            f"{style}Scene {scene.number}: {scene.heading}\n\n"
            f"BREAKDOWN:\n{bd.model_dump_json(indent=1)}\n\n"
            f"{wrap_untrusted(scene.text)}"
        )

    def _llm(self, scene: Scene, bd: SceneBreakdown) -> SceneShotList:
        user = self._build_user_prompt(scene, bd)
        return self.llm.structured(
            tier=self.model_tier,
            system=self.system,
            user=user,
            schema=SceneShotList,
            tool_name="submit_shot_list",
        )

    def _offline(self, scene: Scene, bd: SceneBreakdown) -> SceneShotList:
        """Classic coverage skeleton so the pipeline runs without an API key."""
        shots = [
            Shot(
                size="WS" if scene.int_ext == "EXT" else "MWS",
                lens_mm=24,
                description=f"Master of {scene.location}",
                purpose="Establish space and geography",
            )
        ]
        for who in scene.characters[:3]:
            shots.append(
                Shot(
                    size="MS",
                    lens_mm=35,
                    subject=who,
                    description=f"Medium on {who}",
                    purpose="Performance coverage",
                )
            )
            shots.append(
                Shot(
                    size="CU",
                    lens_mm=50,
                    subject=who,
                    description=f"Close-up on {who}",
                    purpose="Emotional beat",
                )
            )
        if bd.sfx:
            shots.append(
                Shot(
                    size="INSERT",
                    lens_mm=85,
                    description=f"Insert of effect: {bd.sfx[0]}",
                    purpose="Sell the practical effect",
                )
            )
        return SceneShotList(
            scene_number=scene.number,
            shots=shots,
            coverage_notes="Offline skeleton: replace with AI/director coverage.",
        )
