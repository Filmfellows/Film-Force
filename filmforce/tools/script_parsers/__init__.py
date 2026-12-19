"""Unified screenplay parser entrypoint (.fountain, .fdx, .pdf)."""
from __future__ import annotations

from pathlib import Path

from filmforce.schemas.scene import ScriptDoc
from filmforce.tools.script_parsers.fdx import parse_fdx
from filmforce.tools.script_parsers.fountain import parse_fountain
from filmforce.tools.script_parsers.pdf import parse_pdf


def parse_script(path: str | Path) -> ScriptDoc:
    """Parse a screenplay file based on its extension."""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"Script file not found: {p}")
    ext = p.suffix.lower()
    if ext == ".fountain":
        return parse_fountain(p.read_text(encoding="utf-8"))
    if ext == ".fdx":
        return parse_fdx(p.read_text(encoding="utf-8"))
    if ext == ".pdf":
        return parse_pdf(p)
    raise ValueError(f"Unsupported script format '{ext}'. Supported: .fountain, .fdx, .pdf")


__all__ = ["parse_script", "parse_fountain", "parse_fdx", "parse_pdf"]
