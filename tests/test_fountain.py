from pathlib import Path

from filmforce.agents.preproduction.breakdown import BreakdownAgent
from filmforce.tools.script_parsers.fountain import parse_fountain

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "the_last_reel.fountain"


def _doc():
    return parse_fountain(SAMPLE.read_text(encoding="utf-8"))


def test_title_and_scene_count():
    doc = _doc()
    assert doc.title == "THE LAST REEL"
    assert len(doc.scenes) == 7


def test_heading_parsing():
    s1 = _doc().scenes[0]
    assert s1.int_ext == "EXT"
    assert s1.location == "Orchard Cinema"
    assert s1.time_of_day == "NIGHT"


def test_characters_found():
    idx = _doc().character_index()
    assert {"MARCUS", "MAYA"} <= set(idx)
    assert "MARCUS TAN" not in idx  # action-line introductions are not cues
    assert idx["MAYA"] == [4, 5, 6, 7]


def test_location_grouping():
    locs = _doc().location_index()
    assert locs["Orchard Cinema"] == [1, 7]
    assert locs["Projection Booth"] == [2, 6]


def test_offline_breakdown_flags_effects_and_safety():
    doc = _doc()
    bds = BreakdownAgent(offline=True).run_all(doc)
    assert len(bds) == 7
    assert "rain" in bds[0].sfx and "taxi" in bds[0].vehicles
    assert bds[5].complexity >= 2  # the fire scene
    assert any("fire" in n.lower() for n in bds[5].safety_notes)
    assert "car" not in bds[5].vehicles  # regression: 'carefully' must not match 'car'
