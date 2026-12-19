from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ShotSize = Literal["EWS", "WS", "MWS", "MS", "MCU", "CU", "ECU", "INSERT"]


class Shot(BaseModel):
    id: str = ""
    size: ShotSize
    angle: str = "eye-level"
    movement: str = "static"
    lens_mm: int | None = Field(None, description="Suggested focal length")
    subject: str = ""
    description: str
    purpose: str = Field("", description="Why this shot exists (story beat / emotion)")


class SceneShotList(BaseModel):
    scene_number: int
    shots: list[Shot]
    coverage_notes: str = ""
    approval_status: Literal["pending", "approved", "revision_requested"] = "pending"
