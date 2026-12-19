from pathlib import Path

from filmforce.agents.preproduction.breakdown import BreakdownAgent
from filmforce.agents.preproduction.shotlist import ShotListAgent, _shot_suffix
from filmforce.tools.exporters.schedule_export import schedule_to_markdown
from filmforce.tools.scheduling.ortools_solver import DEFAULT_CAPS, build_schedule, light_class, scene_minutes
from filmforce.tools.scheduling.splitter import split_scene_parts
from filmforce.tools.script_parsers.fountain import parse_fountain

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "the_last_reel.fountain"


def _pipeline(**kw):
    doc = parse_fountain(SAMPLE.read_text(encoding="utf-8"))
    bds = BreakdownAgent(offline=True).run_all(doc)
    shots = ShotListAgent(offline=True).run_all(doc, bds)
    return doc, bds, shots, build_schedule(doc, bds, shots, **kw)


def test_shot_ids_and_coverage():
    _, _, shots, _ = _pipeline()
    assert all(len(s.shots) >= 3 for s in shots)
    assert shots[0].shots[0].id == "1A"
    assert all(s.approval_status == "pending" for s in shots)
    assert _shot_suffix(25) == "Z" and _shot_suffix(26) == "AA"


def test_every_scene_scheduled_in_legacy_clamp_mode():
    doc, _, _, sched = _pipeline(split_long_scenes=False)
    assert sched.status in ("OPTIMAL", "FEASIBLE", "HEURISTIC")
    flat = [n for d in sched.days for n in d.scenes]
    assert sorted(flat) == [s.number for s in doc.scenes]
    assert any("clamped" in w for w in sched.warnings)


def test_long_magic_scene_is_split_across_days():
    doc, bds, shots, sched = _pipeline(split_long_scenes=True, use_ortools=False)
    sc7_parts = [p for d in sched.days for p in d.parts if p.scene_number == 7]
    expected_total = scene_minutes(len(shots[6].shots), bds[6].complexity)
    assert len(sc7_parts) > 1
    assert sum(p.minutes for p in sc7_parts) == expected_total
    assert all(p.minutes <= DEFAULT_CAPS["magic"] for p in sc7_parts)
    md = schedule_to_markdown(doc, sched)
    assert "pt 1/" in md


def test_never_mixes_light_and_respects_hours():
    doc, _, _, sched = _pipeline()
    tod = {s.number: s.time_of_day for s in doc.scenes}
    for d in sched.days:
        assert len({light_class(tod[n]) for n in d.scenes}) == 1
        assert d.shoot_minutes <= DEFAULT_CAPS[d.light] + 60 * d.company_moves + 1


def test_cast_unavailability_respected():
    _, _, _, sched = _pipeline(unavailable={"MAYA": {1}})
    day1 = sched.days[0]
    assert "MAYA" not in day1.cast


def test_fallback_scheduler_is_valid_without_ortools():
    doc, _, _, sched = _pipeline(use_ortools=False)
    assert sched.status == "HEURISTIC"
    scheduled_scenes = sorted({n for d in sched.days for n in d.scenes})
    assert scheduled_scenes == [s.number for s in doc.scenes]
    tod = {s.number: s.time_of_day for s in doc.scenes}
    for d in sched.days:
        assert len({light_class(tod[n]) for n in d.scenes}) == 1


def test_fallback_respects_cast_unavailability():
    _, _, _, sched = _pipeline(use_ortools=False, unavailable={"MAYA": {1, 2}})
    for d in sched.days:
        if d.day in (1, 2):
            assert "MAYA" not in d.cast


def test_pipeline_survives_missing_ortools(monkeypatch):
    import filmforce.tools.scheduling.ortools_solver as solver

    monkeypatch.setattr(solver, "cp_model", None)
    _, _, _, sched = _pipeline()
    assert sched.status == "HEURISTIC" and sched.total_days >= 1


def test_splitter_balances_minutes_evenly():
    parts, warnings = split_scene_parts(
        scene_number=7, total_minutes=250, light="magic", location="Cinema", cast=["MAYA"], cap_minutes=120
    )
    assert [p.minutes for p in parts] == [84, 83, 83]
    assert sum(p.minutes for p in parts) == 250
    assert warnings and "split into 3 parts" in warnings[0]
