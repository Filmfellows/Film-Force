"""Dual database backend adapter: SQLite (WAL) locally, PostgreSQL (psycopg 3) in cloud.

Set `DATABASE_URL=postgresql://...` (Neon, Supabase, Render Postgres, Cloud SQL) to switch
automatically from SQLite to PostgreSQL with zero application code changes.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


def resolve_database_url(db_path: str | Path | None = None) -> tuple[str, str]:
    """Return ('postgres', url) or ('sqlite', path_str)."""
    env_url = (os.environ.get("DATABASE_URL") or os.environ.get("FILMFORCE_DATABASE_URL") or "").strip()
    if db_path is None and env_url.startswith(("postgres://", "postgresql://")):
        # Normalize legacy postgres:// scheme for psycopg 3
        if env_url.startswith("postgres://"):
            env_url = "postgresql://" + env_url[len("postgres://") :]
        return "postgres", env_url

    if db_path is not None:
        path = Path(db_path)
    elif os.environ.get("FILMFORCE_DB_PATH"):
        path = Path(os.environ["FILMFORCE_DB_PATH"])
    else:
        path = Path(__file__).resolve().parents[2] / "data" / "filmforce.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    return "sqlite", str(path)


class _CursorResult:
    def __init__(self, rows: list[dict[str, Any]], rowcount: int) -> None:
        self._rows = rows
        self.rowcount = rowcount

    def fetchone(self) -> dict[str, Any] | None:
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list[dict[str, Any]]:
        return self._rows


class DBBackend:
    """Thin parameterized SQL runner supporting SQLite '?' placeholders on both engines."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self.kind, self.target = resolve_database_url(db_path)
        self._lock = threading.Lock()

    def _adapt_sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.kind == "postgres" else sql

    @contextmanager
    def connect(self) -> Iterator[Any]:
        if self.kind == "postgres":
            try:
                import psycopg
                from psycopg.rows import dict_row
            except ImportError as exc:
                raise RuntimeError(
                    "PostgreSQL DATABASE_URL detected, but 'psycopg' is not installed. "
                    "Install with: python -m pip install -e '.[postgres]'"
                ) from exc
            with psycopg.connect(self.target, row_factory=dict_row, autocommit=False) as conn:
                yield conn
                conn.commit()
        else:
            with self._lock:
                conn = sqlite3.connect(self.target, timeout=15.0, check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA foreign_keys=ON")
                try:
                    yield conn
                    conn.commit()
                finally:
                    conn.close()

    def execute_script(self, statements: list[str]) -> None:
        with self.connect() as conn:
            for stmt in statements:
                if stmt.strip():
                    conn.execute(stmt)

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> _CursorResult:
        adapted = self._adapt_sql(sql)
        with self.connect() as conn:
            cur = conn.execute(adapted, params)
            rows: list[dict[str, Any]] = []
            if cur.description is not None:
                rows = [dict(r) for r in cur.fetchall()]
            return _CursorResult(rows=rows, rowcount=cur.rowcount or 0)

    def query_one(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> dict[str, Any] | None:
        return self.execute(sql, params).fetchone()

    def query_all(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> list[dict[str, Any]]:
        return self.execute(sql, params).fetchall()
