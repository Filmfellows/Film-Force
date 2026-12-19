"""Final Draft (.fdx) XML screenplay parser using the Python standard library."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET

from filmforce.schemas.scene import Scene, ScriptDoc
from filmforce.tools.script_parsers.fountain import _clean_cue, _int_ext, _match_heading

_WORDS_PER_PAGE = 180
_UNSAFE_XML_RE = re.compile(r"<!(DOCTYPE|ENTITY)\b", re.I)


def _para_text(para: ET.Element) -> str:
    return "".join(t.text or "" for t in para.findall("Text")).strip()


def parse_fdx(xml_text: str) -> ScriptDoc:
    """Parse Final Draft XML text into a typed ScriptDoc.

    Rejects DOCTYPE/ENTITY declarations to guard against XML entity expansion attacks.
    """
    if _UNSAFE_XML_RE.search(xml_text):
        raise ValueError("Unsafe XML declaration (DOCTYPE/ENTITY) rejected in FDX input.")

    root = ET.fromstring(xml_text)
    title = "Untitled"
    author = ""

    # Best-effort title page extraction
    tp = root.find(".//TitlePage/Content")
    if tp is not None:
        paras = [_para_text(p) for p in tp.findall("Paragraph") if _para_text(p)]
        if paras:
            title = paras[0]
        for idx, text in enumerate(paras):
            if text.lower().rstrip(":") in ("by", "written by", "author") and idx + 1 < len(paras):
                author = paras[idx + 1]
                break

    content = root.find("Content")
    paragraphs = content.findall("Paragraph") if content is not None else root.findall(".//Paragraph")

    scenes: list[dict] = []
    cur: dict | None = None

    for para in paragraphs:
        ptype = (para.attrib.get("Type") or "").strip()
        text = _para_text(para)
        if not text:
            continue

        if ptype == "Scene Heading":
            head = _match_heading(text)
            if head:
                prefix, rest = head
            else:
                prefix, rest = "INT", text
            loc, _, tod = rest.rpartition(" - ")
            if not loc:
                loc, tod = rest, ""
            cur = {
                "number": len(scenes) + 1,
                "heading": f"{prefix.rstrip('.')}. {rest}",
                "int_ext": _int_ext(prefix),
                "location": loc.strip().title(),
                "time_of_day": tod.strip().upper(),
                "lines": [],
                "characters": [],
                "dialogue_lines": 0,
            }
            scenes.append(cur)
            continue

        if cur is None:
            continue
        cur["lines"].append(text)
        if ptype == "Character":
            name = _clean_cue(text)
            if name and name not in cur["characters"]:
                cur["characters"].append(name)
        elif ptype == "Dialogue":
            cur["dialogue_lines"] += 1

    built = []
    for s in scenes:
        body = "\n".join(s["lines"])
        words = len(body.split())
        eighths = max(1, round(words / _WORDS_PER_PAGE * 8))
        built.append(
            Scene(
                number=s["number"],
                heading=s["heading"],
                int_ext=s["int_ext"],
                location=s["location"],
                time_of_day=s["time_of_day"],
                text=body,
                characters=s["characters"],
                dialogue_lines=s["dialogue_lines"],
                page_eighths=eighths,
            )
        )
    return ScriptDoc(title=title, author=author, scenes=built)
