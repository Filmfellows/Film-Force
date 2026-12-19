from pathlib import Path

from fastapi.testclient import TestClient

from filmforce.api.app import create_app


def test_chief_ad_chat_executes_commands_and_logs_decisions(tmp_path: Path):
    client = TestClient(create_app(db_path=tmp_path / "c.db", sync_jobs=True))
    pid = client.post("/api/projects/demo", json={"offline": True}).json()["project_id"]

    # Ask for conflicts
    r1 = client.post(
        f"/api/projects/{pid}/chat",
        json={"message": "What conflicts need attention?", "offline": True},
    )
    assert r1.status_code == 200
    assert r1.json()["conflicts"]

    # Mark Maya unavailable on day 1
    r2 = client.post(
        f"/api/projects/{pid}/chat",
        json={"message": "Mark Maya unavailable on day 1", "offline": True},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert any("MAYA" in a for a in d2["actions_executed"])
    assert "MAYA" not in d2["project"]["schedule"]["days"][0]["cast"]

    # Approve scene 2
    r3 = client.post(
        f"/api/projects/{pid}/chat",
        json={"message": "Approve scene 2", "offline": True},
    )
    assert r3.status_code == 200
    assert r3.json()["project"]["shotlists"][1]["approval_status"] == "approved"

    # Update contingency via chat
    r4 = client.post(
        f"/api/projects/{pid}/chat",
        json={"message": "Set contingency to 15%", "offline": True},
    )
    assert r4.status_code == 200
    assert r4.json()["project"]["rate_card"]["contingency_pct"] == 15.0

    # Check decision log persisted
    decs = client.get(f"/api/projects/{pid}/decisions").json()
    assert len(decs) == 3

    # Clear unavailability
    r5 = client.post(
        f"/api/projects/{pid}/chat",
        json={"message": "Clear unavailability", "offline": True},
    )
    assert r5.status_code == 200
    assert r5.json()["project"]["unavailable"] == {}
