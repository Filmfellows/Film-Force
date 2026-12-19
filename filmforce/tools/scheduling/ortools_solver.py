"""Shooting-schedule solver (OR-Tools CP-SAT with pure-Python greedy fallback).

Assigns every scene (or split scene part) to a shoot day so that:
  * a day never mixes light conditions (day / night / dawn-dusk "magic")
  * a day's work (shots + company moves) fits the working hours for its light
  * cast marked unavailable on a day are never called that day
Then minimises: number of days  >>  actor-days (cost)  >  location visits (company moves).
"""
from __future__ import annotations

try:  # OR-Tools ships a native library that some locked-down systems block
    from ortools.sat.python import cp_model
except (ImportError, OSError):
    cp_model = None

from filmforce.schemas.breakdown import SceneBreakdown
from filmforce.schemas.scene import ScriptDoc
from filmforce.schemas.schedule import ScenePart, Schedule, ShootDay
from filmforce.schemas.shot import SceneShotList
from filmforce.tools.scheduling.splitter import split_scene_parts

DEFAULT_CAPS = {"day": 600, "night": 600, "magic": 120}   # usable minutes per day by light


def light_class(time_of_day: str) -> str:
    t = time_of_day.upper()
    if "NIGHT" in t:
        return "night"
    if any(w in t for w in ("DAWN", "DUSK", "SUNSET", "SUNRISE", "MAGIC")):
        return "magic"
    return "day"


def scene_minutes(n_shots: int, complexity: int) -> int:
    """Rough on-set time: per-shot time grows with complexity (lighting, effects, safety)."""
    return n_shots * (20 + 15 * (complexity - 1))


def build_schedule(
    doc: ScriptDoc,
    breakdowns: list[SceneBreakdown],
    shotlists: list[SceneShotList],
    *,
    unavailable: dict[str, set[int]] | None = None,
    move_minutes: int = 60,
    caps: dict[str, int] | None = None,
    time_limit: float = 15.0,
    use_ortools: bool | None = None,
    split_long_scenes: bool = True,
) -> Schedule:
    caps = caps or DEFAULT_CAPS
    unavailable = {k.upper(): set(v) for k, v in (unavailable or {}).items()}
    bd = {b.scene_number: b for b in breakdowns}
    sl = {s.scene_number: s for s in shotlists}
    warnings: list[str] = []

    units: list[ScenePart] = []
    for s in doc.scenes:
        kd = light_class(s.time_of_day)
        raw_minutes = scene_minutes(len(sl[s.number].shots), bd[s.number].complexity)
        cast_set = sorted({c.upper() for c in (*s.characters, *bd[s.number].cast)})
        parts, part_warnings = split_scene_parts(
            scene_number=s.number,
            total_minutes=raw_minutes,
            light=kd,
            location=s.location,
            cast=cast_set,
            cap_minutes=caps[kd],
            allow_split=split_long_scenes,
        )
        units.extend(parts)
        warnings.extend(part_warnings)

    if not units:
        return Schedule(status="OPTIMAL", days=[], warnings=warnings)

    want_cpsat = cp_model is not None if use_ortools is None else use_ortools
    if want_cpsat and cp_model is None:
        warnings.append("OR-Tools is unavailable on this machine; using the built-in scheduler.")
        want_cpsat = False
    if not want_cpsat:
        if use_ortools is None and cp_model is None:
            warnings.append(
                "OR-Tools could not be loaded (blocked or not installed); used the built-in "
                "scheduler. It is valid but may use more days than the optimal schedule."
            )
        return _solve_greedy(units, caps, unavailable, move_minutes, warnings)

    locs = sorted({u.location for u in units})
    actors = sorted({a for u in units for a in u.cast})
    unit_ids = [u.unit_id for u in units]
    by_id = {u.unit_id: u for u in units}
    D = len(units) + max((max(v, default=0) for v in unavailable.values()), default=0)

    m = cp_model.CpModel()
    x = {(uid, d): m.NewBoolVar(f"x_{uid}_{d}") for uid in unit_ids for d in range(D)}
    used = [m.NewBoolVar(f"used_{d}") for d in range(D)]
    k = {(d, kd): m.NewBoolVar(f"k_{d}_{kd}") for d in range(D) for kd in caps}
    lv = {(loc, d): m.NewBoolVar(f"l_{i}_{d}") for i, loc in enumerate(locs) for d in range(D)}
    cv = {(act, d): m.NewBoolVar(f"c_{i}_{d}") for i, act in enumerate(actors) for d in range(D)}

    for u in units:
        m.AddExactlyOne(x[u.unit_id, d] for d in range(D))
        for d in range(D):
            m.Add(x[u.unit_id, d] <= used[d])
            m.Add(x[u.unit_id, d] <= k[d, u.light])
            m.Add(x[u.unit_id, d] <= lv[u.location, d])
            for a in u.cast:
                m.Add(x[u.unit_id, d] <= cv[a, d])
                if (d + 1) in unavailable.get(a, ()):
                    m.Add(x[u.unit_id, d] == 0)

    # Keep split parts of the same scene in chronological day order (no gaps needed)
    parts_by_scene: dict[int, list[ScenePart]] = {}
    for u in units:
        if u.is_split:
            parts_by_scene.setdefault(u.scene_number, []).append(u)
    for parts in parts_by_scene.values():
        parts.sort(key=lambda p: p.part)
        for p1, p2 in zip(parts, parts[1:]):
            day1 = sum(d * x[p1.unit_id, d] for d in range(D))
            day2 = sum(d * x[p2.unit_id, d] for d in range(D))
            m.Add(day1 <= day2)

    for d in range(D):
        m.Add(sum(k[d, kd] for kd in caps) == used[d])
        m.Add(
            sum(by_id[uid].minutes * x[uid, d] for uid in unit_ids)
            + move_minutes * sum(lv[loc, d] for loc in locs)
            <= sum(caps[kd] * k[d, kd] for kd in caps) + move_minutes * used[d]
        )
        if d + 1 < D:
            m.Add(used[d] >= used[d + 1])

    m.Minimize(10000 * sum(used) + 20 * sum(cv.values()) + 10 * sum(lv.values()))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.num_workers = 8
    status = solver.Solve(m)
    name = solver.StatusName(status)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return Schedule(status=name, warnings=warnings + ["No feasible schedule: check availability constraints."])

    order = {loc: i for i, loc in enumerate(locs)}
    days: list[ShootDay] = []
    for d in range(D):
        if not solver.Value(used[d]):
            continue
        todo = sorted(
            (by_id[uid] for uid in unit_ids if solver.Value(x[uid, d])),
            key=lambda u: (order[u.location], u.scene_number, u.part),
        )
        dl = list(dict.fromkeys(u.location for u in todo))
        scene_nums = list(dict.fromkeys(u.scene_number for u in todo))
        days.append(
            ShootDay(
                day=len(days) + 1,
                light=todo[0].light,
                scenes=scene_nums,
                parts=todo,
                locations=dl,
                cast=sorted({a for u in todo for a in u.cast}),
                shoot_minutes=sum(u.minutes for u in todo) + move_minutes * (len(dl) - 1),
                company_moves=len(dl) - 1,
            )
        )
    return Schedule(status=name, days=days, warnings=warnings)


def _solve_greedy(
    units: list[ScenePart],
    caps: dict[str, int],
    unavailable: dict[str, set[int]],
    move_minutes: int,
    warnings: list[str],
) -> Schedule:
    """Dependency-free fallback: keep same-location units together and pack into days.

    Valid (same hard constraints as the CP-SAT model) but not guaranteed minimum days.
    """
    order = list(caps)
    ordered = sorted(units, key=lambda u: (order.index(u.light), u.location, u.scene_number, u.part))
    days: list[dict] = []

    def total(day: dict, extra_work: int = 0, extra_loc: str | None = None) -> int:
        locs = day["locs"] | ({extra_loc} if extra_loc else set())
        return day["work"] + extra_work + move_minutes * (len(locs) - 1)

    for u in ordered:
        candidates = []
        for i, d in enumerate(days):
            if d["kind"] != u.light:
                continue
            if any((i + 1) in unavailable.get(a, ()) for a in u.cast):
                continue
            if total(d, u.minutes, u.location) > caps[u.light]:
                continue
            candidates.append((u.location not in d["locs"], i))
        if candidates:
            d = days[min(candidates)[1]]
        else:
            d = {"kind": u.light, "units": [], "locs": set(), "work": 0}
            days.append(d)
            while any(len(days) in unavailable.get(a, ()) for a in u.cast):
                days[-1] = {"kind": "gap", "units": [], "locs": set(), "work": 0}
                days.append(d)
                warnings.append(f"Day {len(days) - 1} left empty because cast are unavailable.")
        d["units"].append(u)
        d["locs"].add(u.location)
        d["work"] += u.minutes

    result: list[ShootDay] = []
    for i, d in enumerate(days):
        if not d["units"]:
            continue
        todo = sorted(d["units"], key=lambda u: (u.location, u.scene_number, u.part))
        dl = list(dict.fromkeys(u.location for u in todo))
        scene_nums = list(dict.fromkeys(u.scene_number for u in todo))
        result.append(
            ShootDay(
                day=i + 1,
                light=d["kind"],
                scenes=scene_nums,
                parts=todo,
                locations=dl,
                cast=sorted({a for u in todo for a in u.cast}),
                shoot_minutes=d["work"] + move_minutes * (len(dl) - 1),
                company_moves=len(dl) - 1,
            )
        )
    return Schedule(status="HEURISTIC", days=result, warnings=warnings)
