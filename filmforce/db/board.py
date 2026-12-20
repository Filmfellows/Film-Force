"""Linear/Jira-style Department Board, threaded comments, @mentions, and activity log."""
from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any

from filmforce.db.backend import DBBackend

TASK_STATUSES = ("todo", "in_prep", "in_review", "done")
TASK_PRIORITIES = ("low", "normal", "high", "critical")
_MENTION_RE = re.compile(r"@(director|1stad|first_ad|producer|dop|crew)\b", re.I)


def extract_mentions(text: str) -> list[str]:
    found = []
    for m in _MENTION_RE.findall(text or ""):
        norm = "first_ad" if m.lower() == "1stad" else m.lower()
        if norm not in found:
            found.append(norm)
    return found


class BoardStore:
    """Stores lean department tickets, comments, and activity feed per project."""

    def __init__(self, db: DBBackend) -> None:
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.execute_script([
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                issue_key TEXT NOT NULL,
                seq INTEGER NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'todo',
                priority TEXT NOT NULL DEFAULT 'normal',
                assignee_role TEXT NOT NULL DEFAULT 'crew',
                scene_number INTEGER,
                shoot_day INTEGER,
                source_tag TEXT NOT NULL DEFAULT '',
                created_by TEXT NOT NULL DEFAULT 'System',
                created_at DOUBLE PRECISION NOT NULL,
                updated_at DOUBLE PRECISION NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS task_comments (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                task_id TEXT NOT NULL,
                author_name TEXT NOT NULL,
                author_role TEXT NOT NULL,
                body TEXT NOT NULL,
                mentions_json TEXT NOT NULL DEFAULT '[]',
                created_at DOUBLE PRECISION NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS activity_log (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                actor_name TEXT NOT NULL,
                actor_role TEXT NOT NULL,
                summary TEXT NOT NULL,
                created_at DOUBLE PRECISION NOT NULL
            )
            """,
        ])

    def _next_seq(self, project_id: str) -> int:
        row = self.db.query_one("SELECT MAX(seq) AS max_seq FROM tasks WHERE project_id = ?", (project_id,))
        val = row["max_seq"] if row else None
        return int(val or 0) + 1

    def log_activity(self, project_id: str, actor_name: str, actor_role: str, summary: str) -> None:
        self.db.execute(
            """
            INSERT INTO activity_log (id, project_id, actor_name, actor_role, summary, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (uuid.uuid4().hex[:12], project_id, actor_name, actor_role, summary[:300], time.time()),
        )

    def create_task(
        self,
        *,
        project_id: str,
        title: str,
        description: str = "",
        status: str = "todo",
        priority: str = "normal",
        assignee_role: str = "crew",
        scene_number: int | None = None,
        shoot_day: int | None = None,
        source_tag: str = "",
        created_by: str = "Director",
        actor_role: str = "director",
    ) -> dict[str, Any]:
        if status not in TASK_STATUSES:
            raise ValueError(f"Invalid status '{status}'.")
        if priority not in TASK_PRIORITIES:
            raise ValueError(f"Invalid priority '{priority}'.")
        seq = self._next_seq(project_id)
        issue_key = f"FF-{seq}"
        tid = uuid.uuid4().hex[:12]
        now = time.time()
        self.db.execute(
            """
            INSERT INTO tasks (
                id, project_id, issue_key, seq, title, description, status, priority,
                assignee_role, scene_number, shoot_day, source_tag, created_by,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                tid, project_id, issue_key, seq, title.strip()[:160], description.strip()[:1000],
                status, priority, assignee_role, scene_number, shoot_day, source_tag,
                created_by, now, now,
            ),
        )
        self.log_activity(project_id, created_by, actor_role, f"Created {issue_key}: {title.strip()[:80]}")
        return self.get_task(tid)  # type: ignore[return-value]

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not row:
            return None
        comments = self.db.query_all(
            "SELECT * FROM task_comments WHERE task_id = ? ORDER BY created_at ASC",
            (task_id,),
        )
        out = dict(row)
        out["comments"] = [
            {
                "id": c["id"],
                "author_name": c["author_name"],
                "author_role": c["author_role"],
                "body": c["body"],
                "mentions": json.loads(c["mentions_json"] or "[]"),
                "created_at": c["created_at"],
            }
            for c in comments
        ]
        out["comment_count"] = len(out["comments"])
        return out

    def list_board(self, project_id: str) -> dict[str, Any]:
        task_rows = self.db.query_all(
            "SELECT * FROM tasks WHERE project_id = ? ORDER BY seq DESC",
            (project_id,),
        )
        comment_rows = self.db.query_all(
            "SELECT * FROM task_comments WHERE project_id = ? ORDER BY created_at ASC",
            (project_id,),
        )
        by_task: dict[str, list[dict[str, Any]]] = {}
        for c in comment_rows:
            by_task.setdefault(c["task_id"], []).append({
                "id": c["id"],
                "author_name": c["author_name"],
                "author_role": c["author_role"],
                "body": c["body"],
                "mentions": json.loads(c["mentions_json"] or "[]"),
                "created_at": c["created_at"],
            })
        tasks = []
        for r in task_rows:
            item = dict(r)
            item["comments"] = by_task.get(r["id"], [])
            item["comment_count"] = len(item["comments"])
            tasks.append(item)

        activity = self.db.query_all(
            "SELECT * FROM activity_log WHERE project_id = ? ORDER BY created_at DESC LIMIT 25",
            (project_id,),
        )
        return {
            "tasks": tasks,
            "activity": [dict(a) for a in activity],
        }

    def update_task(
        self,
        task_id: str,
        *,
        status: str | None = None,
        priority: str | None = None,
        assignee_role: str | None = None,
        title: str | None = None,
        description: str | None = None,
        actor_name: str = "User",
        actor_role: str = "crew",
    ) -> dict[str, Any] | None:
        existing = self.db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not existing:
            return None
        sets = ["updated_at = ?"]
        vals: list[Any] = [time.time()]
        changes: list[str] = []
        if status is not None:
            if status not in TASK_STATUSES:
                raise ValueError(f"Invalid status '{status}'.")
            sets.append("status = ?")
            vals.append(status)
            if status != existing["status"]:
                changes.append(f"status → {status.replace('_', ' ').title()}")
        if priority is not None:
            if priority not in TASK_PRIORITIES:
                raise ValueError(f"Invalid priority '{priority}'.")
            sets.append("priority = ?")
            vals.append(priority)
            if priority != existing["priority"]:
                changes.append(f"priority → {priority}")
        if assignee_role is not None:
            sets.append("assignee_role = ?")
            vals.append(assignee_role)
            if assignee_role != existing["assignee_role"]:
                changes.append(f"owner → {assignee_role}")
        if title is not None:
            sets.append("title = ?")
            vals.append(title.strip()[:160])
        if description is not None:
            sets.append("description = ?")
            vals.append(description.strip()[:1000])
        vals.append(task_id)
        self.db.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id = ?", vals)
        if changes:
            self.log_activity(
                existing["project_id"],
                actor_name,
                actor_role,
                f"{existing['issue_key']}: {', '.join(changes)}",
            )
        return self.get_task(task_id)

    def delete_task(self, task_id: str, actor_name: str = "Director", actor_role: str = "director") -> bool:
        existing = self.db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not existing:
            return False
        self.db.execute("DELETE FROM task_comments WHERE task_id = ?", (task_id,))
        self.db.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self.log_activity(existing["project_id"], actor_name, actor_role, f"Deleted {existing['issue_key']}")
        return True

    def add_comment(
        self,
        *,
        task_id: str,
        author_name: str,
        author_role: str,
        body: str,
    ) -> dict[str, Any] | None:
        task = self.db.query_one("SELECT * FROM tasks WHERE id = ?", (task_id,))
        if not task:
            return None
        clean = body.strip()[:1000]
        if not clean:
            raise ValueError("Comment cannot be empty.")
        mentions = extract_mentions(clean)
        cid = uuid.uuid4().hex[:12]
        now = time.time()
        self.db.execute(
            """
            INSERT INTO task_comments (id, project_id, task_id, author_name, author_role, body, mentions_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (cid, task["project_id"], task_id, author_name, author_role, clean, json.dumps(mentions), now),
        )
        m_txt = f" (tagged {', '.join('@' + m for m in mentions)})" if mentions else ""
        self.log_activity(task["project_id"], author_name, author_role, f"Commented on {task['issue_key']}{m_txt}")
        return self.get_task(task_id)

    def seed_from_project(
        self,
        project: dict[str, Any],
        *,
        actor_name: str = "Chief AD",
        actor_role: str = "director",
    ) -> int:
        """Idempotently auto-create lean department prep tasks from Breakdown + Safety + Approvals."""
        pid = project["id"]
        existing_tags = {
            r["source_tag"]
            for r in self.db.query_all(
                "SELECT source_tag FROM tasks WHERE project_id = ? AND source_tag != ''",
                (pid,),
            )
        }
        day_by_scene: dict[int, int] = {}
        for d in project.get("schedule", {}).get("days", []):
            for sc_num in d.get("scenes", []):
                day_by_scene.setdefault(sc_num, int(d["day"]))

        created = 0

        def ensure(tag: str, title: str, role: str, priority: str, sc_num: int | None, desc: str = "") -> None:
            nonlocal created
            if tag in existing_tags:
                return
            self.create_task(
                project_id=pid,
                title=title,
                description=desc,
                status="todo",
                priority=priority,
                assignee_role=role,
                scene_number=sc_num,
                shoot_day=day_by_scene.get(sc_num) if sc_num is not None else None,
                source_tag=tag,
                created_by=actor_name,
                actor_role=actor_role,
            )
            existing_tags.add(tag)
            created += 1

        for bd in project.get("breakdowns", []):
            sc = bd["scene_number"]
            if bd.get("safety_notes"):
                ensure(
                    f"safety:{sc}",
                    f"Safety prep for Sc {sc}",
                    "first_ad",
                    "critical",
                    sc,
                    "; ".join(bd["safety_notes"]),
                )
            if bd.get("sfx"):
                ensure(
                    f"sfx:{sc}",
                    f"Rig practical SFX ({', '.join(bd['sfx'][:2])}) — Sc {sc}",
                    "crew",
                    "high",
                    sc,
                    "SFX needed: " + ", ".join(bd["sfx"]),
                )
            if bd.get("vehicles"):
                ensure(
                    f"veh:{sc}",
                    f"Lock picture vehicle ({', '.join(bd['vehicles'][:2])}) — Sc {sc}",
                    "producer",
                    "normal",
                    sc,
                    "Vehicles: " + ", ".join(bd["vehicles"]),
                )

        # Surface unapproved Day 1 scenes as high-priority review items for Director
        if project.get("schedule", {}).get("days"):
            day1 = set(project["schedule"]["days"][0].get("scenes", []))
            for sl in project.get("shotlists", []):
                sc = sl["scene_number"]
                if sc in day1 and sl.get("approval_status") != "approved":
                    ensure(
                        f"approve:{sc}",
                        f"Approve Day 1 shot list — Sc {sc}",
                        "director",
                        "high",
                        sc,
                        "Creative sign-off required before Day 1 call sheet lock.",
                    )

        return created

    def delete_project_data(self, project_id: str) -> None:
        self.db.execute("DELETE FROM task_comments WHERE project_id = ?", (project_id,))
        self.db.execute("DELETE FROM tasks WHERE project_id = ?", (project_id,))
        self.db.execute("DELETE FROM activity_log WHERE project_id = ?", (project_id,))
