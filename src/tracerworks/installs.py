"""The tool's installations, the deployments of its own project (spec
tracerworks-dev#38): `[github] deploy_install`.

Each `tracerworks self-update` that changes the installed commit of the tool is
a deployment of the project whose repository the tool comes from, dated,
with that commit. They are read where `self-update` leaves them, the install
folder — past ones as well as the next ones:

- one copy per installation, named by its commit (`<sha>`), by the tool's and
  the project file's (`<tool sha>-<file sha>`), or, on a machine of several
  projects, by a digest — its tool's commit then in `.machine.json`; dated by
  the file system, when it was extracted;
- `current`, the link `self-update` swaps at each change: its own time is the
  switch back to a copy already there.

A copy that kept the tool's commit (only a project file changed) is no
installation; a `self-update` that changed nothing writes nothing. Each one is
recorded once in `deployment` (`kind` = 'install', no run), its link the
commit on GitHub.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from tracerworks import store

#: A tool's commit, as git names it.
SHA = re.compile(r"[0-9a-f]{40}")
#: What `self-update` leaves beside the copies (`self_update.MANIFEST`).
MANIFEST = ".machine.json"


def _tool_of(copy: Path) -> str | None:
    try:
        tool = json.loads((copy / MANIFEST).read_text(encoding="utf-8"))["tool"]
    except (OSError, ValueError, KeyError, TypeError):
        tool = copy.name.partition("-")[0]
    return tool if isinstance(tool, str) and SHA.fullmatch(tool) else None


def read(folder: Path) -> list[tuple[int, str]]:
    """Each installation (time, the tool's commit), oldest first; a copy that
    kept the commit of the one before it is none."""
    seen: list[tuple[int, str]] = []
    try:
        entries = list(folder.iterdir())
    except OSError:
        return []
    for entry in entries:
        if entry.name.startswith(".") or entry.name == "current":
            continue
        tool = _tool_of(entry) if entry.is_dir() else None
        if tool is not None:
            seen.append((int(entry.stat().st_mtime), tool))
    link = folder / "current"
    if link.is_symlink():
        tool = _tool_of(folder / link.readlink())
        if tool is not None:
            seen.append((int(link.lstat().st_mtime), tool))
    found: list[tuple[int, str]] = []
    for at, tool in sorted(seen):
        if not found or found[-1][1] != tool:
            found.append((at, tool))
    return found


def latest(db: sqlite3.Connection, project: str) -> tuple[int, str] | None:
    """The project's latest installation recorded: (time, its link)."""
    row = db.execute(
        "SELECT at, url FROM deployment WHERE project = ? AND kind = 'install'"
        " ORDER BY at DESC LIMIT 1",
        (project,),
    ).fetchone()
    return None if row is None else (int(row[0]), str(row[1]))


def record(db: sqlite3.Connection, project: str, folder: Path) -> int:
    """The installations not in the base yet, each once: one whose commit is
    already the installed one at its time is none. The rows written."""
    written = 0
    for at, sha in read(folder):
        last = db.execute(
            "SELECT head_sha FROM deployment WHERE project = ? AND kind = 'install'"
            " AND at <= ? ORDER BY at DESC LIMIT 1",
            (project, at),
        ).fetchone()
        if last is not None and last[0] == sha:
            continue
        written += store.insert(
            db,
            "deployment",
            [{"project": project, "kind": "install", "head_sha": sha, "at": at,
              "url": f"https://github.com/{project}/commit/{sha}"}],
        )  # fmt: skip
    return written
