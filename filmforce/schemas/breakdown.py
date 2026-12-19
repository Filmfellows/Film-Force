"""Per-scene production breakdown: what each department needs to prepare."""
from __future__ import annotations

from pydantic import BaseModel, Field


class SceneBreakdown(BaseModel):
    scene_number: int
    cast: list[str] = Field(default_factory=list, description="Speaking/named characters")
    extras: list[str] = Field(default_factory=list, description="Background actors, e.g. 'late patrons x5'")
    props: list[str] = Field(default_factory=list)
    set_dressing: list[str] = Field(default_factory=list)
    wardrobe: list[str] = Field(default_factory=list)
    vehicles: list[str] = Field(default_factory=list)
    sfx: list[str] = Field(default_factory=list, description="Practical/special effects: rain, fire, smoke")
    vfx: list[str] = Field(default_factory=list, description="Post/digital effects")
    stunts: list[str] = Field(default_factory=list)
    animals: list[str] = Field(default_factory=list)
    special_equipment: list[str] = Field(default_factory=list, description="Rain tower, crane, etc.")
    sound_notes: list[str] = Field(default_factory=list)
    safety_notes: list[str] = Field(default_factory=list)
    mood: str = ""
    complexity: int = Field(1, ge=1, le=5, description="1 = simple, 5 = very demanding")
    notes: str = ""
