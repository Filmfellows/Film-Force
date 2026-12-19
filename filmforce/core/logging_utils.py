"""Structured logging helpers (never log API keys or raw confidential script bodies)."""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any


def emit_event(event: str, **fields: Any) -> None:
    """Emit a structured JSON log line to stderr when FILMFORCE_JSON_LOGS=1."""
    if os.environ.get("FILMFORCE_JSON_LOGS", "0") != "1":
        return
    record = {
        "ts": round(time.time(), 3),
        "event": event,
        **fields,
    }
    sys.stderr.write(json.dumps(record, default=str) + "\n")
    sys.stderr.flush()
