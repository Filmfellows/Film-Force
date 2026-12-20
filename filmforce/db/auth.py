"""Role-based production profiles (RBAC), salted scrypt password hashing, and signed sessions."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import uuid
from typing import Any

from filmforce.db.backend import DBBackend

ROLES: dict[str, dict[str, Any]] = {
    "director": {
        "label": "Director",
        "short": "DIR",
        "mention": "@director",
        "tabs": ["projects", "graph", "schedule", "breakdowns", "shots", "board", "budget", "chief", "studio"],
        "perms": {
            "view_projects", "upload", "delete_project", "approve", "reschedule",
            "view_budget", "edit_budget", "view_shots", "view_graph", "use_chief",
            "view_studio", "manage_invites", "view_board", "edit_board", "comment",
        },
    },
    "first_ad": {
        "label": "1st AD",
        "short": "1AD",
        "mention": "@1stad",
        "tabs": ["projects", "graph", "schedule", "breakdowns", "shots", "board", "chief"],
        "perms": {
            "view_projects", "reschedule", "view_shots", "view_graph", "use_chief",
            "view_board", "edit_board", "comment",
        },
    },
    "producer": {
        "label": "Line Producer",
        "short": "PROD",
        "mention": "@producer",
        "tabs": ["projects", "schedule", "breakdowns", "board", "budget", "chief"],
        "perms": {
            "view_projects", "view_budget", "edit_budget", "use_chief",
            "view_board", "edit_board", "comment",
        },
    },
    "dop": {
        "label": "DoP / Camera",
        "short": "DOP",
        "mention": "@dop",
        "tabs": ["projects", "graph", "schedule", "breakdowns", "shots", "board"],
        "perms": {
            "view_projects", "view_shots", "view_graph", "view_board", "edit_board", "comment",
        },
    },
    "crew": {
        "label": "Crew / Viewer",
        "short": "CREW",
        "mention": "@crew",
        "tabs": ["projects", "board", "schedule", "breakdowns"],
        "perms": {
            "view_projects", "view_board", "edit_board", "comment",
        },
    },
}

DEFAULT_ROLE_LIST = list(ROLES.keys())
SESSION_COOKIE = "ff_session"
SESSION_TTL_SECONDS = 60 * 60 * 24 * 14  # 14 days

# Process-local fallback secret when FILMFORCE_AUTH_SECRET is unset (dev only)
_EPHEMERAL_SECRET = secrets.token_urlsafe(32)


def _auth_secret() -> bytes:
    raw = os.environ.get("FILMFORCE_AUTH_SECRET", "").strip()
    return (raw or _EPHEMERAL_SECRET).encode("utf-8")


def hash_password(password: str) -> str:
    """Memory-hard scrypt hash using Python stdlib (no native C-ext build issues on Windows)."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_b64, dk_b64 = stored.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = base64.b64decode(salt_b64)
        expected = base64.b64decode(dk_b64)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def sign_session(user: dict[str, Any]) -> str:
    payload = {
        "uid": user["id"],
        "role": user["role"],
        "exp": int(time.time()) + SESSION_TTL_SECONDS,
    }
    body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).rstrip(b"=")
    sig = hmac.new(_auth_secret(), body, hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).rstrip(b"=")
    return f"{body.decode()}.{sig_b64.decode()}"


def verify_session(token: str) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    try:
        body_s, sig_s = token.split(".", 1)
        expected_sig = hmac.new(_auth_secret(), body_s.encode(), hashlib.sha256).digest()
        actual_sig = base64.urlsafe_b64decode(sig_s + "=" * (-len(sig_s) % 4))
        if not hmac.compare_digest(actual_sig, expected_sig):
            return None
        payload = json.loads(base64.urlsafe_b64decode(body_s + "=" * (-len(body_s) % 4)))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


def public_user(row: dict[str, Any]) -> dict[str, Any]:
    meta = ROLES.get(row["role"], ROLES["crew"])
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "role_label": meta["label"],
        "role_short": meta["short"],
        "mention": meta["mention"],
        "tabs": meta["tabs"],
        "permissions": sorted(meta["perms"]),
        "created_at": row["created_at"],
    }


def has_perm(user: dict[str, Any] | None, perm: str) -> bool:
    if user is None:
        return False
    meta = ROLES.get(user.get("role", ""), {})
    return perm in meta.get("perms", set())


def role_catalog() -> list[dict[str, Any]]:
    return [
        {
            "role": key,
            "label": meta["label"],
            "short": meta["short"],
            "mention": meta["mention"],
            "tabs": meta["tabs"],
            "permissions": sorted(meta["perms"]),
        }
        for key, meta in ROLES.items()
    ]


class AuthStore:
    """User accounts and role-scoped invite codes (works on both SQLite and PostgreSQL)."""

    def __init__(self, db: DBBackend) -> None:
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.execute_script([
            """
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                created_at DOUBLE PRECISION NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS invites (
                code TEXT PRIMARY KEY,
                role TEXT NOT NULL,
                created_by TEXT NOT NULL,
                max_uses INTEGER NOT NULL DEFAULT 5,
                uses INTEGER NOT NULL DEFAULT 0,
                expires_at DOUBLE PRECISION NOT NULL,
                created_at DOUBLE PRECISION NOT NULL
            )
            """,
        ])

    def user_count(self) -> int:
        row = self.db.query_one("SELECT COUNT(*) AS cnt FROM users")
        return int(row["cnt"]) if row else 0

    def get_user_by_id(self, user_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM users WHERE id = ?", (user_id,))
        return public_user(row) if row else None

    def list_users(self) -> list[dict[str, Any]]:
        rows = self.db.query_all("SELECT * FROM users ORDER BY created_at ASC")
        return [public_user(r) for r in rows]

    def create_user(
        self,
        *,
        name: str,
        email: str,
        password: str,
        invite_code: str = "",
    ) -> dict[str, Any]:
        norm_email = email.strip().lower()
        clean_name = name.strip()[:80]
        if not clean_name or "@" not in norm_email:
            raise ValueError("Valid name and email are required.")
        if len(password) < 8:
            raise ValueError("Password must be at least 8 characters.")
        if self.db.query_one("SELECT id FROM users WHERE email = ?", (norm_email,)):
            raise ValueError("An account with this email already exists.")

        count = self.user_count()
        if count == 0:
            role = "director"  # First registered account owns the studio
        else:
            code = invite_code.strip().upper()
            if not code:
                raise PermissionError("An invite code from the Director is required to join.")
            inv = self.db.query_one("SELECT * FROM invites WHERE code = ?", (code,))
            if not inv:
                raise PermissionError("Invalid invite code.")
            if float(inv["expires_at"]) < time.time():
                raise PermissionError("This invite code has expired.")
            if int(inv["uses"]) >= int(inv["max_uses"]):
                raise PermissionError("This invite code has reached its usage limit.")
            role = inv["role"]
            self.db.execute("UPDATE invites SET uses = uses + 1 WHERE code = ?", (code,))

        uid = uuid.uuid4().hex[:12]
        now = time.time()
        self.db.execute(
            """
            INSERT INTO users (id, name, email, password_hash, role, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (uid, clean_name, norm_email, hash_password(password), role, now),
        )
        return self.get_user_by_id(uid)  # type: ignore[return-value]

    def authenticate(self, email: str, password: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM users WHERE email = ?", (email.strip().lower(),))
        if not row or not verify_password(password, row["password_hash"]):
            return None
        return public_user(row)

    def update_user_role(self, user_id: str, new_role: str) -> dict[str, Any] | None:
        if new_role not in ROLES:
            raise ValueError(f"Unsupported role '{new_role}'.")
        cur = self.db.execute("UPDATE users SET role = ? WHERE id = ?", (new_role, user_id))
        if cur.rowcount == 0:
            return None
        return self.get_user_by_id(user_id)

    def create_invite(
        self,
        *,
        role: str,
        created_by: str,
        max_uses: int = 5,
        ttl_hours: int = 168,
    ) -> dict[str, Any]:
        if role not in ROLES or role == "director":
            raise ValueError("Invite role must be one of: first_ad, producer, dop, crew.")
        code = f"FF-{secrets.token_hex(2).upper()}{secrets.randbelow(90) + 10}"
        now = time.time()
        expires = now + ttl_hours * 3600
        self.db.execute(
            """
            INSERT INTO invites (code, role, created_by, max_uses, uses, expires_at, created_at)
            VALUES (?, ?, ?, ?, 0, ?, ?)
            """,
            (code, role, created_by, max(1, min(100, max_uses)), expires, now),
        )
        return {
            "code": code,
            "role": role,
            "role_label": ROLES[role]["label"],
            "max_uses": max_uses,
            "uses": 0,
            "expires_at": expires,
        }

    def list_invites(self) -> list[dict[str, Any]]:
        rows = self.db.query_all("SELECT * FROM invites ORDER BY created_at DESC")
        return [
            {
                "code": r["code"],
                "role": r["role"],
                "role_label": ROLES.get(r["role"], {}).get("label", r["role"]),
                "max_uses": int(r["max_uses"]),
                "uses": int(r["uses"]),
                "expires_at": float(r["expires_at"]),
            }
            for r in rows
        ]

    def delete_invite(self, code: str) -> bool:
        return self.db.execute("DELETE FROM invites WHERE code = ?", (code.strip().upper(),)).rowcount > 0
