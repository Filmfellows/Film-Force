"""Typed objects for a parsed script. Every agent reads/writes these, never loose text."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Scene(BaseModel):
    number: int
    heading: str
    int_ext: Literal["INT", "EXT", "INT/EXT"]
    location: str
    time_of_day: str
    text: str = Field(description="Full scene text: action, cues, dialogue")
    characters: list[str] = Field(default_factory=list)
    dialogue_lines: int = 0
    page_eighths: int = Field(1, description="Approx. length in eighths of a page")


class ScriptDoc(BaseModel):
    title: str = "Untitled"
    author: str = ""
    scenes: list[Scene] = Field(default_factory=list)

    def character_index(self) -> dict[str, list[int]]:
        """Character -> scene numbers they appear in."""
        idx: dict[str, list[int]] = {}
        for s in self.scenes:
            for c in s.characters:
                idx.setdefault(c, []).append(s.number)
        return idx

    def location_index(self) -> dict[str, list[int]]:
        """Location -> scene numbers (the basis for grouping shoot days)."""
        idx: dict[str, list[int]] = {}
        for s in self.scenes:
            idx.setdefault(s.location, []).append(s.number)
        return idx
