from pathlib import Path

from fastapi.testclient import TestClient

from filmforce.api.app import create_app


def _make_client(tmp_path: Path, **kw) -> TestClient:
    app = create_app(db_path=tmp_path / "test.db", sync_jobs=True, **kw)
    return TestClient(app)


def test_health_and_security_headers_never_leak_keys(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "super-secret-value-never-leak")
    client = _make_client(tmp_path)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["gemini_configured"] is True
    assert "super-secret-value" not in resp.text
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["x-frame-options"] == "DENY"
    assert "default-src 'self'" in resp.headers["content-security-policy"]


def test_pwa_shell_routes(tmp_path: Path):
    client = _make_client(tmp_path)
    r_index = client.get("/")
    assert r_index.status_code == 200 and "FILM FORCE" in r_index.text
    assert 'rel="manifest"' in r_index.text

    r_manifest = client.get("/manifest.webmanifest")
    assert r_manifest.status_code == 200
    assert r_manifest.json()["display"] == "standalone"

    r_sw = client.get("/sw.js")
    assert r_sw.status_code == 200 and "CACHE_NAME" in r_sw.text

    r_icon = client.get("/static/icon.svg")
    assert r_icon.status_code == 200 and "<svg" in r_icon.text


def test_demo_project_approval_reschedule_export_and_delete(tmp_path: Path):
    client = _make_client(tmp_path)

    # Create demo project offline
    r_job = client.post(
        "/api/projects/demo",
        json={"offline": True, "split_long_scenes": True, "unavailable": ""},
    )
    assert r_job.status_code == 202
    job = r_job.json()
    assert job["status"] == "completed"
    pid = job["project_id"]
    assert pid

    # List & detail
    listed = client.get("/api/projects").json()
    assert len(listed) == 1 and listed[0]["title"] == "THE LAST REEL"
    detail = client.get(f"/api/projects/{pid}").json()
    assert len(detail["script"]["scenes"]) == 7
    assert detail["split_long_scenes"] is True

    # Director approval gate persists
    r_app = client.patch(
        f"/api/projects/{pid}/shotlists/1/approval",
        json={"status": "approved", "note": "Keep wide rainy opener."},
    )
    assert r_app.status_code == 200
    updated = r_app.json()
    assert updated["shotlists"][0]["approval_status"] == "approved"
    assert updated["approvals"]["1"]["note"] == "Keep wide rainy opener."

    # Instant reschedule with cast unavailability
    r_resched = client.post(
        f"/api/projects/{pid}/reschedule",
        json={"unavailable": "MAYA:1", "split_long_scenes": True},
    )
    assert r_resched.status_code == 200
    resched = r_resched.json()
    assert "MAYA" not in resched["schedule"]["days"][0]["cast"]

    # Exports
    r_md = client.get(f"/api/projects/{pid}/export/schedule.md")
    assert r_md.status_code == 200 and "THE LAST REEL" in r_md.text
    assert "attachment;" in r_md.headers["content-disposition"]

    r_csv = client.get(f"/api/projects/{pid}/export/shotlist.csv")
    assert r_csv.status_code == 200
    assert "Keep wide rainy opener." in r_csv.text
    assert "approved" in r_csv.text

    r_json = client.get(f"/api/projects/{pid}/export/project.json")
    assert r_json.status_code == 200 and r_json.json()["id"] == pid

    # Delete
    assert client.delete(f"/api/projects/{pid}").status_code == 200
    assert client.get(f"/api/projects/{pid}").status_code == 404


def test_upload_fountain_and_reject_invalid_inputs(tmp_path: Path):
    client = _make_client(tmp_path)

    # Reject bad extension
    r_bad_ext = client.post(
        "/api/projects",
        files={"file": ("script.exe", b"not-a-script", "application/octet-stream")},
        data={"offline": "true", "provider": "gemini"},
    )
    assert r_bad_ext.status_code == 400

    # Reject invalid unavailability format
    r_bad_unavail = client.post(
        "/api/projects/demo",
        json={"offline": True, "unavailable": "MAYA_NO_COLON"},
    )
    assert r_bad_unavail.status_code == 400

    # Reject live mode when key missing
    r_no_key = client.post(
        "/api/projects/demo",
        json={"offline": False, "provider": "anthropic"},
    )
    assert r_no_key.status_code == 400

    # Valid Fountain upload
    mini = b"Title: QUICK TEST\n\nINT. STUDIO - DAY\n\nALEX\nRolling!\n"
    r_ok = client.post(
        "/api/projects",
        files={"file": ("../quick_test.fountain", mini, "text/plain")},
        data={"offline": "true", "provider": "gemini"},
    )
    assert r_ok.status_code == 202
    job = r_ok.json()
    assert job["status"] == "completed"
    proj = client.get(f"/api/projects/{job['project_id']}").json()
    assert proj["title"] == "QUICK TEST"
    assert "/" not in proj["source_filename"] and "\\" not in proj["source_filename"]


def test_rate_limiter_blocks_burst(tmp_path: Path):
    client = _make_client(tmp_path, rate_limit_per_min=2)
    assert client.post("/api/projects/demo", json={"offline": True}).status_code == 202
    assert client.post("/api/projects/demo", json={"offline": True}).status_code == 202
    assert client.post("/api/projects/demo", json={"offline": True}).status_code == 429
