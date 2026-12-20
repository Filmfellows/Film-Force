"""Tests for v0.4.0 RBAC profiles, Linear/Jira-style Department Board, and dual DB backend."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from filmforce.agents.orchestrator.chief_ad import ChiefADAgent
from filmforce.api.app import create_app
from filmforce.db.auth import hash_password, sign_session, verify_password, verify_session
from filmforce.db.backend import DBBackend, resolve_database_url
from filmforce.db.board import BoardStore, extract_mentions


def test_postgres_url_normalization_and_sql_adaptation(monkeypatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgres://user:pass@db.example.com:5432/filmforce")
    kind, url = resolve_database_url(None)
    assert kind == "postgres"
    assert url.startswith("postgresql://user:pass@")

    backend = DBBackend(db_path=None)
    assert backend.kind == "postgres"
    assert backend._adapt_sql("SELECT * FROM users WHERE id = ? AND role = ?") == (
        "SELECT * FROM users WHERE id = %s AND role = %s"
    )

    # Explicit SQLite path overrides env var
    monkeypatch.delenv("DATABASE_URL", raising=False)
    kind2, target2 = resolve_database_url("tmp_local.db")
    assert kind2 == "sqlite"
    assert target2.endswith("tmp_local.db")


def test_scrypt_and_signed_session_tokens() -> None:
    hashed = hash_password("SecurePass123!")
    assert hashed.startswith("scrypt$")
    assert verify_password("SecurePass123!", hashed) is True
    assert verify_password("WrongPass!", hashed) is False

    token = sign_session({"id": "u1", "role": "director"})
    payload = verify_session(token)
    assert payload is not None
    assert payload["uid"] == "u1"
    assert payload["role"] == "director"
    assert verify_session(token + "tamper") is None


def test_extract_mentions_normalizes_1stad() -> None:
    found = extract_mentions("Check with @DOP and @1stad plus @producer and @dop again.")
    assert found == ["dop", "first_ad", "producer"]


def test_rbac_auth_flow_and_board_workflow(tmp_path: Path) -> None:
    db_file = tmp_path / "rbac.db"
    app = create_app(db_path=db_file, sync_jobs=True, rate_limit_per_min=200, auth_required=True)

    # Unauthenticated access blocked
    anon = TestClient(app)
    assert anon.get("/api/health").json()["auth_required"] is True
    assert anon.get("/api/health").json()["db_backend"] == "sqlite"
    assert anon.get("/api/projects").status_code == 401
    me_anon = anon.get("/api/auth/me").json()
    assert me_anon["auth_required"] is True
    assert me_anon["has_users"] is False
    assert me_anon["user"] is None

    # First user becomes Director
    dir_client = TestClient(app)
    r_dir = dir_client.post(
        "/api/auth/register",
        json={"name": "Aria", "email": "aria@studio.test", "password": "DirectorPass!1"},
    )
    assert r_dir.status_code == 200
    assert r_dir.json()["user"]["role"] == "director"

    # Public signup without invite code is blocked
    stranger = TestClient(app)
    assert stranger.post(
        "/api/auth/register",
        json={"name": "Eve", "email": "eve@studio.test", "password": "Password123!"},
    ).status_code == 403
    assert stranger.post(
        "/api/auth/register",
        json={"name": "Eve", "email": "eve@studio.test", "password": "Password123!", "invite_code": "FF-NOPE99"},
    ).status_code == 403

    # Director creates role-scoped invites
    inv_crew = dir_client.post("/api/auth/invites", json={"role": "crew", "max_uses": 2}).json()
    inv_prod = dir_client.post("/api/auth/invites", json={"role": "producer", "max_uses": 1}).json()
    inv_dop = dir_client.post("/api/auth/invites", json={"role": "dop", "max_uses": 1}).json()

    crew_client = TestClient(app)
    assert crew_client.post(
        "/api/auth/register",
        json={"name": "Sam", "email": "sam@studio.test", "password": "CrewPass123!", "invite_code": inv_crew["code"]},
    ).json()["user"]["role"] == "crew"

    prod_client = TestClient(app)
    assert prod_client.post(
        "/api/auth/register",
        json={"name": "Maya", "email": "maya@studio.test", "password": "ProdPass123!", "invite_code": inv_prod["code"]},
    ).json()["user"]["role"] == "producer"

    dop_client = TestClient(app)
    assert dop_client.post(
        "/api/auth/register",
        json={"name": "Leo", "email": "leo@studio.test", "password": "DopPass123!", "invite_code": inv_dop["code"]},
    ).json()["user"]["role"] == "dop"

    # Director creates demo project
    job = dir_client.post("/api/projects/demo", json={"offline": True}).json()
    pid = job["project_id"]
    assert pid

    # Crew gets 403 on restricted endpoints
    assert crew_client.post("/api/projects/demo", json={"offline": True}).status_code == 403
    assert crew_client.get("/api/budget/presets").status_code == 403
    assert crew_client.put(f"/api/projects/{pid}/budget/rates", json={"country": "US"}).status_code == 403
    assert crew_client.post(f"/api/projects/{pid}/reschedule", json={"unavailable": "MAYA:1"}).status_code == 403
    assert crew_client.patch(f"/api/projects/{pid}/shotlists/1/approval", json={"status": "approved"}).status_code == 403
    assert crew_client.post(f"/api/projects/{pid}/chat", json={"message": "hi", "offline": True}).status_code == 403
    assert crew_client.get(f"/api/projects/{pid}/export/shotlist.csv").status_code == 403
    assert crew_client.get("/api/auth/members").status_code == 403
    assert crew_client.delete(f"/api/projects/{pid}").status_code == 403

    # Crew payload scrubs budget and rate card
    crew_proj = crew_client.get(f"/api/projects/{pid}").json()
    assert crew_proj["budget"] == {}
    assert crew_proj["rate_card"] == {}
    assert all("budget" not in c.lower() for c in crew_proj["conflicts"])

    # Producer can view/edit budget, cannot reschedule or approve
    assert prod_client.get("/api/budget/presets").status_code == 200
    assert prod_client.put(
        f"/api/projects/{pid}/budget/rates",
        json={"country": "IN", "currency": "INR", "cast_day_rate": 15000},
    ).status_code == 200
    assert prod_client.post(f"/api/projects/{pid}/reschedule", json={"unavailable": "MAYA:1"}).status_code == 403
    assert prod_client.patch(f"/api/projects/{pid}/shotlists/1/approval", json={"status": "approved"}).status_code == 403

    # DoP can view shots, cannot edit budget
    assert dop_client.get(f"/api/projects/{pid}/export/shotlist.csv").status_code == 200
    assert dop_client.get("/api/budget/presets").status_code == 403

    # Board seed idempotency
    seed1 = dir_client.post(f"/api/projects/{pid}/board/seed").json()
    count1 = seed1["created_count"]
    assert count1 > 0
    seed2 = dir_client.post(f"/api/projects/{pid}/board/seed").json()
    assert seed2["created_count"] == 0
    assert len(seed2["tasks"]) == count1

    # Crew creates task, moves it, comments with @dop mention
    created = crew_client.post(
        f"/api/projects/{pid}/board/tasks",
        json={"title": "Check rain tower pressure", "priority": "high", "assignee_role": "dop", "scene_number": 1},
    ).json()
    assert created["issue_key"].startswith("FF-")
    moved = crew_client.patch(f"/api/projects/{pid}/board/tasks/{created['id']}", json={"status": "in_prep"}).json()
    assert moved["status"] == "in_prep"
    commented = crew_client.post(
        f"/api/projects/{pid}/board/tasks/{created['id']}/comments",
        json={"body": "Need lens hoods ready @dop and @1stad"},
    ).json()
    assert commented["comment_count"] == 1
    assert commented["comments"][0]["mentions"] == ["dop", "first_ad"]

    # Requesting shot revision auto-creates a DoP task
    before_count = len(dir_client.get(f"/api/projects/{pid}/board").json()["tasks"])
    rev = dir_client.patch(
        f"/api/projects/{pid}/shotlists/1/approval",
        json={"status": "revision_requested", "note": "Add tighter close-up"},
    )
    assert rev.status_code == 200
    after_tasks = dir_client.get(f"/api/projects/{pid}/board").json()["tasks"]
    assert len(after_tasks) == before_count + 1
    assert any(t["assignee_role"] == "dop" and "Revise shot list for Sc 1" in t["title"] for t in after_tasks)

    # Chief AD summary context includes OPEN BOARD TASKS
    agent = ChiefADAgent(offline=True)
    dir_proj = dir_client.get(f"/api/projects/{pid}").json()
    ctx_summary = agent._summary_context(
        {**dir_proj, "board_tasks": after_tasks},
        dir_proj.get("conflicts", []),
    )
    assert "OPEN BOARD TASKS (" in ctx_summary
    assert "Revise shot list for Sc 1" in ctx_summary

    # Crew cannot delete tasks; Director can delete project and board data is cleaned
    assert crew_client.delete(f"/api/projects/{pid}/board/tasks/{created['id']}").status_code == 403
    assert dir_client.delete(f"/api/projects/{pid}").status_code == 200
    board_store: BoardStore = app.state.board_store
    assert board_store.list_board(pid)["tasks"] == []
