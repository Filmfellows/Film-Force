"""Common contract every FILM FORCE agent follows."""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

PROMPT_DIR = Path(__file__).resolve().parents[2] / "prompts"


def load_prompt(name: str) -> str:
    path = PROMPT_DIR / f"{name}.md"
    if not path.is_file():
        raise FileNotFoundError(f"Prompt file not found: {path}")
    return path.read_text(encoding="utf-8")


def wrap_untrusted(text: str, tag: str = "untrusted_script_data") -> str:
    """Wrap external screenplay/file data in explicit tags so prompts treat it as data only.

    Escapes any embedded closing tag so untrusted text cannot break out of the envelope.
    """
    safe = text.replace(f"</{tag}>", f"<\\/{tag}>")
    return f"<{tag}>\n{safe}\n</{tag}>"


class Agent(ABC):
    name: str = "agent"
    department: str = "general"
    model_tier: str = "standard"      # deep | standard | fast
    requires_approval: bool = False   # if True, orchestrator holds output for director sign-off

    @abstractmethod
    def run(self, task: Any, context: Any = None) -> Any:
        """Take a typed task + project context, return a typed result."""
