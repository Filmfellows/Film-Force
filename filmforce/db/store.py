"""Repository for FILM FORCE projects, approvals, and background jobs (SQLite & PostgreSQL)."""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path
from typing import Any

from filmforce.db.backend import DBBackend


class ProjectStore:
    """Parameterized project/job store backed by DBBackend (SQLite WAL or PostgreSQL)."""

    def __init__(self, db_path: str | Path | None = None, *, db: DBBackend | None = None) -> None:
        self.db = db if db is not None else DBBackend(db_path=db_path)
        self.db_path = Path(self.db.target) if self.db.kind == "sqlite" else None
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.execute_script([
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
                created_at DOUBLE PRECISION NOT NULL,
                updated_at DOUBLE PRECISION NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL,
                stage TEXT NOT NULL,
                progress INTEGER NOT NULL DEFAULT 0,
                message TEXT NOT NULL DEFAULT '',
                project_id TEXT,
                error TEXT,
                created_at DOUBLE PRECISION NOT NULL,
                updated_at DOUBLE PRECISION NOT NULL
            )
            """,
        ])
        # Safe additive migrations for older local SQLite DB files
        if self.db.kind == "sqlite":
            cols = {r["name"] for r in self.db.query_all("PRAGMA table_info(projects)")}
            for col_name, default_sql in (
                ("rate_card_json", "'{}'"),
                ("chat_json", "'[]'"),
                ("decisions_json", "'[]'"),
            ):
                if col_name not in cols:
                    self.db.execute(
                        f"ALTER TABLE projects ADD COLUMN {col_name} TEXT NOT NULL DEFAULT {default_sql}"
                    )

    # ---- Jobs ------------------------------------------------------------
    def create_job(self, stage: str = "queued", message: str = "Queued") -> dict[str, Any]:
        now = time.time()
        job_id = uuid.uuid4().hex[:12]
        self.db.execute(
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
        self.db.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE id = ?", vals)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return self.db.query_one("SELECT * FROM jobs WHERE id = ?", (job_id,))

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
        self.db.execute(
            """
            INSERT INTO projects (
                id, title, author, source_filename, provider, offline, style,
                split_long_scenes, unavailable_json, script_json, breakdowns_json,
                shotlists_json, schedule_json, approvals_json, rate_card_json,
                chat_json, decisions_json, run_meta_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', '[]', '[]', ?, ?, ?)
            """,
            (
                pid, title, author, source_filename, provider, int(offline), style,
                int(split_long_scenes), json.dumps(unavailable), json.dumps(script),
                json.dumps(breakdowns), json.dumps(shotlists), json.dumps(schedule),
                json.dumps(approvals), json.dumps(run_meta), now, now,
            ),
        )
        return self.get_project(pid)  # type: ignore[return-value]

    def list_projects(self) -> list[dict[str, Any]]:
        rows = self.db.query_all("SELECT * FROM projects ORDER BY updated_at DESC")
        return [self._summarize_row(r) for r in rows]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM projects WHERE id = ?", (project_id,))
        return self._hydrate_row(row) if row else None

    def delete_project(self, project_id: str) -> bool:
        return self.db.execute("DELETE FROM projects WHERE id = ?", (project_id,)).rowcount > 0

    def update_approval(
        self,
        project_id: str,
        scene_number: int,
        status: str,
        note: str = "",
    ) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM projects WHERE id = ?", (project_id,))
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
        self.db.execute(
            "UPDATE projects SET shotlists_json = ?, approvals_json = ?, updated_at = ? WHERE id = ?",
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
        cur = self.db.execute(
            """
            UPDATE projects
            SET schedule_json = ?, unavailable_json = ?, split_long_scenes = ?, updated_at = ?
            WHERE id = ?
            """,
            (json.dumps(schedule), json.dumps(unavailable), int(split_long_scenes), time.time(), project_id),
        )
        if cur.rowcount == 0:
            return None
        return self.get_project(project_id)

    def update_rate_card(self, project_id: str, rate_card: dict[str, Any]) -> dict[str, Any] | None:
        cur = self.db.execute(
            "UPDATE projects SET rate_card_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(rate_card), time.time(), project_id),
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
        row = self.db.query_one(
            "SELECT chat_json, decisions_json FROM projects WHERE id = ?", (project_id,)
        )
        if not row:
            return None
        chat = json.loads(row["chat_json"] or "[]")
        decs = json.loads(row["decisions_json"] or "[]")
        chat.extend(messages)
        chat = chat[-100:]
        if decisions:
            decs.extend(decisions)
            decs = decs[-200:]
        self.db.execute(
            "UPDATE projects SET chat_json = ?, decisions_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(chat), json.dumps(decs), time.time(), project_id),
        )
        return self.get_project(project_id)

    def clear_chat(self, project_id: str) -> dict[str, Any] | None:
        cur = self.db.execute(
            "UPDATE projects SET chat_json = '[]', updated_at = ? WHERE id = ?",
            (time.time(), project_id),
        )
        if cur.rowcount == 0:
            return None
        return self.get_project(project_id)

    # ---- Hydration helpers -----------------------------------------------
    def _summarize_row(self, row: dict[str, Any]) -> dict[str, Any]:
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

    def _hydrate_row(self, row: dict[str, Any]) -> dict[str, Any]:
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
            "rate_card": json.loads(row.get("rate_card_json") or "{}"),
            "chat": json.loads(row.get("chat_json") or "[]"),
            "decisions": json.loads(row.get("decisions_json") or "[]"),
            "run_meta": json.loads(row["run_meta_json"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }
