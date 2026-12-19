"""Minimal, dependable Fountain parser: title page, scene headings, character cues, dialogue."""
from __future__ import annotations

import re

from filmforce.schemas.scene import Scene, ScriptDoc

_HEADING_RE = re.compile(
    r"^(INT\./EXT\.|EXT\./INT\.|INT/EXT\.?|EXT/INT\.?|I/E\.?|INT\.?|EXT\.?)\s+(.*)$", re.I
)
_SCENE_NUM_RE = re.compile(r"\s*#[\w.\-]+#\s*$")
_WORDS_PER_PAGE = 180


def _match_heading(line: str):
    forced = line.startswith(".") and not line.startswith("..")
    m = _HEADING_RE.match(line)
    if m:
        return m.group(1).upper(), m.group(2)
    if forced:
        return "INT", line[1:]
    return None


def _int_ext(prefix: str) -> str:
    p = prefix.upper().rstrip(".")
    if "/" in p or p == "I/E":
        return "INT/EXT"
    return "EXT" if p.startswith("EXT") else "INT"


def _is_cue(line: str) -> bool:
    if line.startswith("@"):
        return True
    core = re.sub(r"\(.*?\)", "", line).strip()
    return (
        bool(core)
        and core == core.upper()
        and any(ch.isalpha() for ch in core)
        and not core.endswith("TO:")
        and len(core) < 40
        and not line.startswith(("!", ">", "="))
    )


def _clean_cue(line: str) -> str:
    return re.sub(r"\(.*?\)", "", line).replace("^", "").lstrip("@").strip()


def parse_fountain(text: str) -> ScriptDoc:
    lines = text.replace("\r\n", "\n").split("\n")
    meta: dict[str, str] = {}
    i = 0
    if lines and re.match(r"^[A-Za-z ]+:", lines[0]):
        while i < len(lines) and lines[i].strip():
            m = re.match(r"^([A-Za-z ]+):\s*(.*)$", lines[i])
            if m:
                meta[m.group(1).strip().lower()] = m.group(2).strip()
            i += 1

    scenes: list[dict] = []
    cur: dict | None = None
    in_dialogue = False

    for j in range(i, len(lines)):
        line = lines[j].strip()
        prev_blank = j == 0 or not lines[j - 1].strip()
        if not line:
            in_dialogue = False
            continue
        if set(line) == {"="} or line.startswith("[["):
            continue

        head = _match_heading(line) if prev_blank else None
        if head:
            prefix, rest = head
            rest = _SCENE_NUM_RE.sub("", rest).strip()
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
            in_dialogue = False
            continue

        if cur is None:
            continue
        cur["lines"].append(line)

        if in_dialogue:
            if not (line.startswith("(") and line.endswith(")")):
                cur["dialogue_lines"] += 1
            continue

        nxt = lines[j + 1].strip() if j + 1 < len(lines) else ""
        if prev_blank and nxt and _is_cue(line):
            name = _clean_cue(line)
            if name and name not in cur["characters"]:
                cur["characters"].append(name)
            in_dialogue = True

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
    return ScriptDoc(title=meta.get("title", "Untitled"), author=meta.get("author", ""), scenes=built)
