"""Launch the FILM FORCE Web & Mobile PWA server."""
from __future__ import annotations

import argparse
import os

import uvicorn


def main() -> None:
    default_port = int(os.environ.get("PORT", "8000"))
    ap = argparse.ArgumentParser(description="Run the FILM FORCE web & mobile app server")
    ap.add_argument("--host", default="127.0.0.1", help="Bind host (use 0.0.0.0 only for LAN/container testing)")
    ap.add_argument("--port", type=int, default=default_port, help="Bind port (defaults to $PORT or 8000)")
    ap.add_argument("--reload", action="store_true", help="Auto-reload on code changes (development)")
    args = ap.parse_args()

    print(f"FILM FORCE app starting at http://{args.host}:{args.port}")
    uvicorn.run("filmforce.api.app:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
