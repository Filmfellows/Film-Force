from pathlib import Path

from fastapi.testclient import TestClient

from filmforce.agents.preproduction.breakdown import BreakdownAgent
from filmforce.agents.preproduction.shotlist import ShotListAgent
from filmforce.api.app import create_app
from filmforce.schemas.budget import RateCard
from filmforce.tools.budget.calculator import estimate_budget
from filmforce.tools.exporters.callsheet import render_callsheet_html
from filmforce.tools.scheduling.ortools_solver import build_schedule
from filmforce.tools.script_parsers.fountain import parse_fountain

SAMPLE = Path(__file__).resolve().parents[1] / "samples" / "the_last_reel.fountain"


def _sample_data():
    doc = parse_fountain(SAMPLE.read_text(encoding="utf-8"))
    bds = BreakdownAgent(offline=True).run_all(doc)
    shots = ShotListAgent(offline=True).run_all(doc, bds)
    sched = build_schedule(doc, bds, shots, use_ortools=False)
    return doc, bds, shots, sched


def test_estimate_budget_deterministic_and_cap_flag():
    _, bds, _, sched = _sample_data()
    est = estimate_budget(sched, bds, RateCard(contingency_pct=15.0, budget_cap=1000.0))
    assert est.days == sched.total_days
    assert est.subtotal == round(sum(i.total for i in est.line_items), 2)
    assert est.contingency == round(est.subtotal * 0.15, 2)
    assert est.grand_total == round(est.subtotal + est.contingency, 2)
    assert est.over_cap is True
    assert est.cap_delta > 0


def test_callsheet_escapes_untrusted_html():
    doc, bds, shots, sched = _sample_data()
    proj = {
        "title": "<script>alert(1)</script>",
        "script": doc.model_dump(),
        "breakdowns": [b.model_dump() for b in bds],
        "shotlists": [s.model_dump() for s in shots],
        "schedule": sched.model_dump(),
    }
    html_out = render_callsheet_html(proj, 1)
    assert "<script>alert(1)</script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    assert "DAY 1 of" in html_out


def test_api_budget_rates_and_callsheet(tmp_path: Path):
    client = TestClient(create_app(db_path=tmp_path / "b.db", sync_jobs=True))
    pid = client.post("/api/projects/demo", json={"offline": True}).json()["project_id"]

    r_rates = client.put(
        f"/api/projects/{pid}/budget/rates",
        json={"cast_day_rate": 1000, "contingency_pct": 20, "budget_cap": 5000},
    )
    assert r_rates.status_code == 200
    body = r_rates.json()
    assert body["rate_card"]["cast_day_rate"] == 1000
    assert body["budget"]["over_cap"] is True
    assert any("Budget exceeds cap" in c for c in body["conflicts"])

    r_cs = client.get(f"/api/projects/{pid}/callsheet/1")
    assert r_cs.status_code == 200
    assert "THE LAST REEL" in r_cs.text
    assert "Print / Save as PDF" in r_cs.text

    assert client.get(f"/api/projects/{pid}/callsheet/99").status_code == 404


def test_country_budget_presets_endpoint_and_india_rates(tmp_path: Path):
    client = TestClient(create_app(db_path=tmp_path / "p.db", sync_jobs=True))
    presets = client.get("/api/budget/presets").json()
    codes = {p["code"] for p in presets}
    assert {"US", "IN", "GB", "SG", "CA", "AU", "EU", "JP"} <= codes

    pid = client.post("/api/projects/demo", json={"offline": True}).json()["project_id"]
    india = next(p for p in presets if p["code"] == "IN")
    r = client.put(f"/api/projects/{pid}/budget/rates", json=india["rates"])
    assert r.status_code == 200
    body = r.json()
    assert body["rate_card"]["country"] == "IN"
    assert body["budget"]["currency"] == "INR"
    assert body["budget"]["grand_total"] > 0
