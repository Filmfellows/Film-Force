"""Human-readable exports: stripboard-style schedule (Markdown) and shot list (CSV)."""
from __future__ import annotations

import csv
from pathlib import Path

from filmforce.schemas.scene import ScriptDoc
from filmforce.schemas.schedule import Schedule
from filmforce.schemas.shot import SceneShotList


def schedule_to_markdown(doc: ScriptDoc, schedule: Schedule) -> str:
    heads = {s.number: s.heading for s in doc.scenes}
    out = [
        f"# Shooting Schedule: {doc.title}",
        "",
        f"Solver status: **{schedule.status}** | Shoot days: **{schedule.total_days}**",
        "",
    ]
    for d in schedule.days:
        out += [
            f"## Day {d.day} ({d.light.upper()}), {d.shoot_minutes / 60:.1f} h, "
            f"{d.company_moves} company move(s)",
            f"Cast: {', '.join(d.cast) or '-'}",
            "",
        ]
        if d.parts:
            for p in d.parts:
                tag = f"Sc {p.label}"
                mins = f" ({p.minutes} min)" if p.is_split else ""
                out.append(f"- {tag}: {heads[p.scene_number]}{mins}")
            out.append("")
        else:
            out += [f"- Sc {n}: {heads[n]}" for n in d.scenes] + [""]
    if schedule.warnings:
        out += ["## Warnings"] + [f"- {w}" for w in schedule.warnings]
    return "\n".join(out)


def shotlist_to_csv(path: str | Path, shotlists: list[SceneShotList]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow([
            "shot",
            "scene",
            "size",
            "angle",
            "movement",
            "lens_mm",
            "subject",
            "description",
            "purpose",
            "approval_status",
        ])
        for sl in shotlists:
            for s in sl.shots:
                w.writerow([
                    s.id,
                    sl.scene_number,
                    s.size,
                    s.angle,
                    s.movement,
                    s.lens_mm or "",
                    s.subject,
                    s.description,
                    s.purpose,
                    sl.approval_status,
                ])
