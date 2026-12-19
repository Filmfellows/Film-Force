"""PDF screenplay parser (delegates text extraction to optional `pypdf`, then parses as Fountain)."""
from __future__ import annotations

from pathlib import Path

from filmforce.schemas.scene import ScriptDoc
from filmforce.tools.script_parsers.fountain import parse_fountain


def parse_pdf(path: str | Path) -> ScriptDoc:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError(
            "PDF parsing requires optional dependency 'pypdf'. Install with: python -m pip install -e '.[pdf]'"
        ) from exc

    p = Path(path)
    reader = PdfReader(str(p))
    pages_text = [(page.extract_text() or "") for page in reader.pages]
    doc = parse_fountain("\n\n".join(pages_text))
    if doc.title == "Untitled":
        doc.title = p.stem.replace("_", " ").upper()
    return doc
