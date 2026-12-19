"""API security controls: upload validation, filename sanitization, rate limits, headers."""
from __future__ import annotations

import re
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import HTTPException, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

ALLOWED_SCRIPT_EXTS = {".fountain", ".fdx", ".pdf"}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def sanitize_filename(name: str, fallback: str = "script.fountain") -> str:
    """Strip directories and unsafe characters from upload/export filenames."""
    base = Path(name or fallback).name
    cleaned = _SAFE_NAME_RE.sub("_", base).strip("._")
    return cleaned[:120] or fallback


def validate_upload(filename: str, size_bytes: int) -> str:
    safe_name = sanitize_filename(filename)
    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_SCRIPT_EXTS:
        allowed = ", ".join(sorted(ALLOWED_SCRIPT_EXTS))
        raise HTTPException(status_code=400, detail=f"Unsupported file type '{ext}'. Allowed: {allowed}")
    if size_bytes == 0:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if size_bytes > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds 5 MB limit.")
    return safe_name


def parse_unavailable_spec(spec: str) -> dict[str, set[int]]:
    """Parse 'MAYA:1,2; MARCUS:3' (or newline-separated) into {'MAYA': {1, 2}, 'MARCUS': {3}}."""
    out: dict[str, set[int]] = {}
    if not spec or not spec.strip():
        return out
    tokens = re.split(r"[;\n]+", spec.strip())
    for item in tokens:
        item = item.strip()
        if not item:
            continue
        if ":" not in item:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid unavailability entry '{item}'. Expected format NAME:DAY,DAY (e.g. MAYA:1,2).",
            )
        name, _, days_raw = item.partition(":")
        clean_name = name.strip().upper()
        if not clean_name:
            raise HTTPException(status_code=400, detail=f"Missing character name in '{item}'.")
        days: set[int] = set()
        for tok in days_raw.split(","):
            tok = tok.strip()
            if not tok:
                continue
            try:
                day_num = int(tok)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=f"Invalid day '{tok}' in '{item}'.") from exc
            if day_num < 1 or day_num > 365:
                raise HTTPException(status_code=400, detail=f"Day {day_num} out of range (1-365).")
            days.add(day_num)
        if days:
            out.setdefault(clean_name, set()).update(days)
    return out


class SlidingWindowRateLimiter:
    """Thread-safe per-key sliding-window rate limiter for local/single-instance API protection."""

    def __init__(self, max_requests: int = 20, window_seconds: float = 60.0) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str) -> None:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            dq = self._hits[key]
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= self.max_requests:
                raise HTTPException(
                    status_code=429,
                    detail=f"Rate limit exceeded ({self.max_requests} requests per {int(self.window_seconds)}s). Please wait.",
                )
            dq.append(now)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Apply conservative browser security headers to all HTTP responses."""

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; manifest-src 'self'; worker-src 'self'; "
            "base-uri 'self'; frame-ancestors 'none'",
        )
        return response
