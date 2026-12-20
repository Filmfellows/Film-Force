from pathlib import Path

from fastapi.testclient import TestClient

from filmforce.agents.orchestrator.chief_ad import ChiefADAgent, ChiefADPlan
from filmforce.api.app import create_app


class _CaptureLLM:
    rpm = 0

    def __init__(self):
        self.last_system = ""
        self.last_user = ""

    def structured(self, *, tier, system, user, schema, tool_name="submit", max_tokens=2000):
        self.last_system = system
        self.last_user = user
        return ChiefADPlan(reply="Live regulated cinema reply.")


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

    # Brainstorm ideas across the script
    r6 = client.post(
        f"/api/projects/{pid}/chat",
        json={"message": "Brainstorm fresh creative ideas for this script", "offline": True},
    )
    assert r6.status_code == 200
    assert "THE LAST REEL" in r6.json()["reply"]

    # Scene-specific deep dive
    r7 = client.post(
        f"/api/projects/{pid}/chat",
        json={"message": "Tell me about scene 6", "offline": True},
    )
    assert r7.status_code == 200
    assert "PROJECTION BOOTH" in r7.json()["reply"]

    # Switch budget country via Chief AD
    r8 = client.post(
        f"/api/projects/{pid}/chat",
        json={"message": "Switch country to India", "offline": True},
    )
    assert r8.status_code == 200
    assert r8.json()["project"]["rate_card"]["country"] == "IN"
    assert r8.json()["project"]["budget"]["currency"] == "INR"

    # Regulated cinema-only guardrail declines off-topic query
    r9 = client.post(
        f"/api/projects/{pid}/chat",
        json={"message": "Should I buy bitcoin today?", "offline": True},
    )
    assert r9.status_code == 200
    assert "cinema-regulated" in r9.json()["reply"].lower()

    # Clear chat keeps Decision Log intact
    r_clr = client.delete(f"/api/projects/{pid}/chat")
    assert r_clr.status_code == 200
    assert r_clr.json()["chat"] == []
    assert len(r_clr.json()["decisions"]) >= 3


def test_chief_ad_live_mode_passes_conversation_history_and_regulation(tmp_path: Path):
    client = TestClient(create_app(db_path=tmp_path / "m.db", sync_jobs=True))
    pid = client.post("/api/projects/demo", json={"offline": True}).json()["project_id"]
    proj = client.get(f"/api/projects/{pid}").json()

    fake_llm = _CaptureLLM()
    agent = ChiefADAgent(llm=fake_llm, offline=False)
    history = [
        {"role": "user", "text": "Give me 3 ending ideas."},
        {"role": "assistant", "text": "1. Quiet sunrise. 2. Open projector reel. 3. Empty marquee."},
    ]
    plan = agent.run("Expand idea #2 with a darker tone", proj, history=history)
    assert plan.reply == "Live regulated cinema reply."
    assert "SCOPE & REGULATION" in fake_llm.last_system
    assert "Open projector reel" in fake_llm.last_user
    assert "<untrusted_conversation_history>" in fake_llm.last_user
    assert "Expand idea #2 with a darker tone" in fake_llm.last_user


def test_chief_ad_offline_handles_non_english_title_cleanly(tmp_path: Path):
    client = TestClient(create_app(db_path=tmp_path / "ta.db", sync_jobs=True))
    tamil = "Title: மௌன நிழல்\n\nINT. ROOM - NIGHT\n\nஅவன் ஜன்னல் வழியே பார்க்கிறான்.\n".encode("utf-8")
    job = client.post(
        "/api/projects",
        files={"file": ("tamil.fountain", tamil, "text/plain")},
        data={"offline": "true", "provider": "gemini"},
    ).json()
    pid = job["project_id"]
    reply = client.post(
        f"/api/projects/{pid}/chat",
        json={"message": "Brainstorm fresh creative ideas for this script", "offline": True},
    ).json()["reply"]
    assert "your film" in reply
    assert "ஜன்னல்" not in reply  # no garbled mid-sentence splicing in offline English template
