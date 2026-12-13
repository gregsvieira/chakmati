"""Where a browser job stopped, kept on disk so "continue" picks it up at that step and goes on from there (and not from the start)."""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path

MAX_AGE = 24 * 3600   # a session left this long ago is not offered any more: the page it was on is not what it was

_RESUME = re.compile(
    r"^\s*(?:(?:ok|certo|pode|ent[ãa]o|agora|por favor)[ ,]+)*"
    r"(?:continu\w+|retom\w+|prossig\w+|segu\w+)"
    r"(?:\s+(?:de onde (?:voc[êe] )?(?:parou|paramos)|por onde parou|da[ií]|daqui|a navega\w+|a tarefa|o que (?:estava|tava) fazendo))?"
    r"(?:\s+(?:a partir )?d[oe]\s+passo\s+(?P<step>\d{1,2}))?\W*$",
    re.IGNORECASE,
)


def resume_request(text: str) -> tuple[bool, int | None]:
    """Whether a message is only the person asking to go on with what was stopped, and from which step if they name one."""
    found = _RESUME.match(text or "")
    if not found or len(text) > 80:
        return False, None
    return True, int(found.group("step")) if found.group("step") else None


class ResumeStore:
    """The last browser session that did not finish: its task (with the goal and plan the person confirmed), the plan step it was on and the page."""

    def __init__(self, path: str | os.PathLike, clock=time.time) -> None:
        self._path = Path(path)
        self._clock = clock

    def save(self, task: str, step: int, total: int, url: str) -> None:
        data = {"task": task, "step": step, "total": total, "url": url, "at": self._clock()}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self._path.parent, prefix=".resume-")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False)
            os.replace(tmp, self._path)
        except OSError:   # not being able to remember must not stop the job
            pass

    def load(self) -> dict | None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(data, dict) or not isinstance(data.get("task"), str) or not data["task"]:
            return None
        if self._clock() - float(data.get("at", 0)) > MAX_AGE:
            return None
        return data

    def clear(self) -> None:
        try:
            self._path.unlink()
        except OSError:
            pass
