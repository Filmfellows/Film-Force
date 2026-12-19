from __future__ import annotations

from pydantic import BaseModel, Field


class ScenePart(BaseModel):
    """A schedulable unit: either an entire scene or one part of a split long scene."""

    unit_id: str = Field(description="e.g. '3' or '7p1'")
    scene_number: int
    part: int = 1
    total_parts: int = 1
    light: str = Field(description="day | night | magic")
    location: str
    minutes: int
    cast: list[str] = Field(default_factory=list)

    @property
    def is_split(self) -> bool:
        return self.total_parts > 1

    @property
    def label(self) -> str:
        return f"{self.scene_number} (pt {self.part}/{self.total_parts})" if self.is_split else str(self.scene_number)


class ShootDay(BaseModel):
    day: int
    light: str = Field(description="day | night | magic (dawn/dusk window)")
    scenes: list[int]
    parts: list[ScenePart] = Field(default_factory=list, description="Exact schedulable units for this day")
    locations: list[str]
    cast: list[str]
    shoot_minutes: int
    company_moves: int


class Schedule(BaseModel):
    status: str
    days: list[ShootDay] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @property
    def total_days(self) -> int:
        return len(self.days)
