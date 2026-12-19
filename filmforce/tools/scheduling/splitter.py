"""Split scenes that exceed a day's light window into schedulable ScenePart units."""
from __future__ import annotations

import math

from filmforce.schemas.schedule import ScenePart


def split_scene_parts(
    *,
    scene_number: int,
    total_minutes: int,
    light: str,
    location: str,
    cast: list[str],
    cap_minutes: int,
    allow_split: bool = True,
) -> tuple[list[ScenePart], list[str]]:
    """Return one or more ScenePart items fitting within `cap_minutes`.

    When `allow_split=True` and `total_minutes > cap_minutes`, the scene is split into
    balanced contiguous parts (e.g., 480 min across a 120 min dawn window -> 4 x 120 min).
    When `allow_split=False`, preserves legacy clamping behavior with a warning.
    """
    warnings: list[str] = []
    if total_minutes <= cap_minutes:
        return [
            ScenePart(
                unit_id=str(scene_number),
                scene_number=scene_number,
                part=1,
                total_parts=1,
                light=light,
                location=location,
                minutes=total_minutes,
                cast=sorted(cast),
            )
        ], warnings

    if not allow_split:
        warnings.append(
            f"Scene {scene_number} needs {total_minutes} min but a {light} day only has "
            f"{cap_minutes}; clamped. Consider splitting the scene across days."
        )
        return [
            ScenePart(
                unit_id=str(scene_number),
                scene_number=scene_number,
                part=1,
                total_parts=1,
                light=light,
                location=location,
                minutes=cap_minutes,
                cast=sorted(cast),
            )
        ], warnings

    n_parts = math.ceil(total_minutes / cap_minutes)
    base, rem = divmod(total_minutes, n_parts)
    parts: list[ScenePart] = []
    for idx in range(n_parts):
        mins = base + (1 if idx < rem else 0)
        parts.append(
            ScenePart(
                unit_id=f"{scene_number}p{idx + 1}",
                scene_number=scene_number,
                part=idx + 1,
                total_parts=n_parts,
                light=light,
                location=location,
                minutes=mins,
                cast=sorted(cast),
            )
        )
    warnings.append(
        f"Scene {scene_number} needs {total_minutes} min ({light} cap {cap_minutes} min); "
        f"automatically split into {n_parts} parts."
    )
    return parts, warnings
