"""Thread-safe SQLite repository for FILM FORCE projects, approvals, and background jobs."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any


def default_db_path() -> Path:
    env_path = os.environ.get("FILMFORCE_DB_PATH")
    if env_path:
        return Path(env_path)
    return Path(__file__).resolve().parents[2] / "data" / "filmforce.db"


class ProjectStore:
    """Simple parameterized SQLite store using WAL mode for concurrent reads/writes."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else default_db_path()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    author TEXT NOT NULL DEFAULT '',
                    source_filename TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    offline INTEGER NOT NULL DEFAULT 1,
                    style TEXT NOT NULL DEFAULT '',
                    split_long_scenes INTEGER NOT NULL DEFAULT 1,
                    unavailable_json TEXT NOT NULL DEFAULT '{}',
                    script_json TEXT NOT NULL,
                    breakdowns_json TEXT NOT NULL,
                    shotlists_json TEXT NOT NULL,
                    schedule_json TEXT NOT NULL,
                    approvals_json TEXT NOT NULL DEFAULT '{}',
                    rate_card_json TEXT NOT NULL DEFAULT '{}',
                    chat_json TEXT NOT NULL DEFAULT '[]',
                    decisions_json TEXT NOT NULL DEFAULT '[]',
                    run_meta_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0,
                    message TEXT NOT NULL DEFAULT '',
                    project_id TEXT,
                    error TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                """
            )
            # Safe additive migrations for existing SQLite databases created by earlier versions
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(projects)").fetchall()}
            for col_name, default_sql in (
                ("rate_card_json", "'{}'"),
                ("chat_json", "'[]'"),
                ("decisions_json", "'[]'"),
            ):
                if col_name not in cols:
                    conn.execute(f"ALTER TABLE projects ADD COLUMN {col_name} TEXT NOT NULL DEFAULT {default_sql}")

    # ---- Jobs ------------------------------------------------------------
    def create_job(self, stage: str = "queued", message: str = "Queued") -> dict[str, Any]:
        now = time.time()
        job_id = uuid.uuid4().hex[:12]
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (id, status, stage, progress, message, created_at, updated_at)
                VALUES (?, 'running', ?, 5, ?, ?, ?)
                """,
                (job_id, stage, message, now, now),
            )
        return self.get_job(job_id)  # type: ignore[return-value]

    def update_job(
        self,
        job_id: str,
        *,
        status: str | None = None,
        stage: str | None = None,
        progress: int | None = None,
        message: str | None = None,
        project_id: str | None = None,
        error: str | None = None,
    ) -> None:
        sets = ["updated_at = ?"]
        vals: list[Any] = [time.time()]
        if status is not None:
            sets.append("status = ?")
            vals.append(status)
        if stage is not None:
            sets.append("stage = ?")
            vals.append(stage)
        if progress is not None:
            sets.append("progress = ?")
            vals.append(int(progress))
        if message is not None:
            sets.append("message = ?")
            vals.append(message)
        if project_id is not None:
            sets.append("project_id = ?")
            vals.append(project_id)
        if error is not None:
            sets.append("error = ?")
            vals.append(error)
        vals.append(job_id)
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id = ?", vals)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None

    # ---- Projects --------------------------------------------------------
    def save_project(
        self,
        *,
        title: str,
        author: str,
        source_filename: str,
        provider: str,
        offline: bool,
        style: str,
        split_long_scenes: bool,
        unavailable: dict[str, list[int]],
        script: dict[str, Any],
        breakdowns: list[dict[str, Any]],
        shotlists: list[dict[str, Any]],
        schedule: dict[str, Any],
        run_meta: dict[str, Any],
        project_id: str | None = None,
    ) -> dict[str, Any]:
        pid = project_id or uuid.uuid4().hex[:12]
        now = time.time()
        approvals = {
            str(sl["scene_number"]): {
                "status": sl.get("approval_status", "pending"),
                "note": "",
                "updated_at": now,
            }
            for sl in shotlists
        }
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO projects (
                    id, title, author, source_filename, provider, offline, style,
                    split_long_scenes, unavailable_json, script_json, breakdowns_json,
                    shotlists_json, schedule_json, approvals_json, run_meta_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    title,
                    author,
                    source_filename,
                    provider,
                    int(offline),
                    style,
                    int(split_long_scenes),
                    json.dumps(unavailable),
                    json.dumps(script),
                    json.dumps(breakdowns),
                    json.dumps(shotlists),
                    json.dumps(schedule),
                    json.dumps(approvals),
                    json.dumps(run_meta),
                    now,
                    now,
                ),
            )
        return self.get_project(pid)  # type: ignore[return-value]

    def list_projects(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM projects ORDER BY updated_at DESC"
            ).fetchall()
        return [self._summarize_row(row) for row in rows]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return self._hydrate_row(row) if row else None

    def delete_project(self, project_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        return cur.rowcount > 0

    def update_approval(
        self,
        project_id: str,
        scene_number: int,
        status: str,
        note: str = "",
    ) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            if not row:
                return None
            shotlists = json.loads(row["shotlists_json"])
            approvals = json.loads(row["approvals_json"])
            found = False
            for sl in shotlists:
                if sl["scene_number"] == scene_number:
                    sl["approval_status"] = status
                    found = True
                    break
            if not found:
                raise KeyError(f"Scene {scene_number} not found in project {project_id}")
            now = time.time()
            approvals[str(scene_number)] = {
                "status": status,
                "note": note.strip()[:1000],
                "updated_at": now,
            }
            conn.execute(
                """
                UPDATE projects
                SET shotlists_json = ?, approvals_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (json.dumps(shotlists), json.dumps(approvals), now, project_id),
            )
        return self.get_project(project_id)

    def update_schedule(
        self,
        project_id: str,
        *,
        schedule: dict[str, Any],
        unavailable: dict[str, list[int]],
        split_long_scenes: bool,
    ) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                UPDATE projects
                SET schedule_json = ?, unavailable_json = ?, split_long_scenes = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    json.dumps(schedule),
                    json.dumps(unavailable),
                    int(split_long_scenes),
                    now,
                    project_id,
                ),
            )
            if cur.rowcount == 0:
                return None
        return self.get_project(project_id)

    def update_rate_card(self, project_id: str, rate_card: dict[str, Any]) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE projects SET rate_card_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(rate_card), now, project_id),
            )
            if cur.rowcount == 0:
                return None
        return self.get_project(project_id)

    def append_chat_and_decisions(
        self,
        project_id: str,
        *,
        messages: list[dict[str, Any]],
        decisions: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT chat_json, decisions_json FROM projects WHERE id = ?", (project_id,)
            ).fetchone()
            if not row:
                return None
            chat = json.loads(row["chat_json"] or "[]")
            decs = json.loads(row["decisions_json"] or "[]")
            chat.extend(messages)
            chat = chat[-100:]  # keep bounded history
            if decisions:
                decs.extend(decisions)
                decs = decs[-200:]
            conn.execute(
                "UPDATE projects SET chat_json = ?, decisions_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(chat), json.dumps(decs), now, project_id),
            )
        return self.get_project(project_id)

    def clear_chat(self, project_id: str) -> dict[str, Any] | None:
        now = time.time()
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE projects SET chat_json = '[]', updated_at = ? WHERE id = ?",
                (now, project_id),
            )
            if cur.rowcount == 0:
                return None
        return self.get_project(project_id)

    # ---- Hydration helpers -----------------------------------------------
    def _summarize_row(self, row: sqlite3.Row) -> dict[str, Any]:
        script = json.loads(row["script_json"])
        shotlists = json.loads(row["shotlists_json"])
        schedule = json.loads(row["schedule_json"])
        run_meta = json.loads(row["run_meta_json"])
        llm_meta = run_meta.get("llm") or {}
        approved = sum(1 for sl in shotlists if sl.get("approval_status") == "approved")
        revision = sum(1 for sl in shotlists if sl.get("approval_status") == "revision_requested")
        total_shots = sum(len(sl.get("shots", [])) for sl in shotlists)
        return {
            "id": row["id"],
            "title": row["title"],
            "author": row["author"],
            "source_filename": row["source_filename"],
            "provider": row["provider"],
            "offline": bool(row["offline"]),
            "scene_count": len(script.get("scenes", [])),
            "total_shots": total_shots,
            "total_days": len(schedule.get("days", [])),
            "solver_status": schedule.get("status", "UNKNOWN"),
            "approved_scenes": approved,
            "revision_scenes": revision,
            "estimated_cost_usd": llm_meta.get("estimated_cost_usd", 0.0),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def _hydrate_row(self, row: sqlite3.Row) -> dict[str, Any]:
        keys = row.keys()
        return {
            "id": row["id"],
            "title": row["title"],
            "author": row["author"],
            "source_filename": row["source_filename"],
            "provider": row["provider"],
            "offline": bool(row["offline"]),
            "style": row["style"],
            "split_long_scenes": bool(row["split_long_scenes"]),
            "unavailable": json.loads(row["unavailable_json"]),
            "script": json.loads(row["script_json"]),
            "breakdowns": json.loads(row["breakdowns_json"]),
            "shotlists": json.loads(row["shotlists_json"]),
            "schedule": json.loads(row["schedule_json"]),
            "approvals": json.loads(row["approvals_json"]),
            "rate_card": json.loads(row["rate_card_json"]) if "rate_card_json" in keys else {},
            "chat": json.loads(row["chat_json"]) if "chat_json" in keys else [],
            "decisions": json.loads(row["decisions_json"]) if "decisions_json" in keys else [],
            "run_meta": json.loads(row["run_meta_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
