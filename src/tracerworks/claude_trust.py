"""Claude Code's trust of a folder, given before its first worker (spec
tracerworks-dev#9).

Claude Code asks « Do you trust this folder? » the first time it opens in a
repository — its default answer exits — and a worker launched there waits on
it for nobody. It keeps the answer in its global configuration, `~/.claude.json`
(`$CLAUDE_CONFIG_DIR/.claude.json` when that is set), under
`projects[<folder>].hasTrustDialogAccepted` (Claude Code 2.1.327, measured on
18/11), and a main clone's answer holds for its worktrees (measured 26/09).

`project add` gives it for the project's main clone. Claude Code rewrites that
file while it runs: the key is set in a fresh reading, the file written beside
and renamed over (its mode kept), then read back — a write lost to a session
writing at the same instant is tried again. A file it cannot read is never
overwritten.
"""

from __future__ import annotations

import enum
import json
import os
from pathlib import Path
from typing import Any

KEY = "hasTrustDialogAccepted"
ATTEMPTS = 3


class Trust(enum.Enum):
    GIVEN = "given"
    ALREADY = "already"
    #: Claude Code never ran here: nothing to write into
    NO_CONFIG = "no configuration"
    UNREADABLE = "unreadable"
    #: written, but read back without it each time (sessions writing over)
    LOST = "lost"


def config_file() -> Path:
    folder = os.environ.get("CLAUDE_CONFIG_DIR")
    if folder:
        return Path(folder).expanduser() / ".claude.json"
    return Path(os.environ.get("HOME", str(Path.home()))) / ".claude.json"


def _read(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _trusted(data: dict[str, Any], folder: str) -> bool:
    projects = data.get("projects")
    entry = projects.get(folder) if isinstance(projects, dict) else None
    return isinstance(entry, dict) and entry.get(KEY) is True


def trust(folder: Path) -> Trust:
    path = config_file()
    if not path.exists():
        return Trust.NO_CONFIG
    name = str(folder)
    for attempt in range(ATTEMPTS):
        data = _read(path)
        if data is None:
            return Trust.UNREADABLE
        if _trusted(data, name):
            return Trust.ALREADY if attempt == 0 else Trust.GIVEN
        projects = data.setdefault("projects", {})
        if not isinstance(projects, dict):
            return Trust.UNREADABLE
        entry = projects.setdefault(name, {})
        if not isinstance(entry, dict):
            return Trust.UNREADABLE
        entry[KEY] = True
        tmp = path.parent / f".{path.name}.tracerworks.{os.getpid()}"
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.chmod(path.stat().st_mode & 0o777)
        tmp.replace(path)
        read_back = _read(path)
        if read_back is not None and _trusted(read_back, name):
            return Trust.GIVEN
    return Trust.LOST
