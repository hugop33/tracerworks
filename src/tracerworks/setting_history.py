"""The settings changed in the Settings tab, in the history base (spec
tracerworks-dev#123, ticket #129, P8: before it, the service's journal only).

`serve` writes a line per setting changed by a `POST /settings` — when, by
whom, its project (the repository, as every project's row of the base; NULL:
the machine's), its key, its value in force before and after, in JSON, and
whether it went back to its default (« Use the project file »). A value as
it was writes none. The tab reads back when each setting was last changed
(its badge, « Changed here 3 h ago ») and each scope's last change (its row
of the table, « Last change »). The journal keeps its `setting …` line.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from tracerworks import store


@dataclass(frozen=True)
class Change:
    """A setting changed: its value in force before and after."""

    key: str
    before: object
    after: object
    #: taken back to its default: the state file no longer holds it
    to_default: bool


@dataclass(frozen=True)
class History:
    #: (project, key) → when it was last changed; project None: the machine
    set_at: Mapping[tuple[str | None, str], int] = field(default_factory=dict)
    #: project → its last change, any key; None: the machine
    last: Mapping[str | None, int] = field(default_factory=dict)


def _json(value: object) -> str:
    return json.dumps(
        list(value) if isinstance(value, tuple) else value, ensure_ascii=False
    )


def record(
    db: sqlite3.Connection,
    at: int,
    who: str,
    project: str | None,
    changes: Sequence[Change],
) -> None:
    """A line per change, in one transaction."""
    rows: list[dict[str, object]] = [
        {
            "at": at,
            "who": who,
            "project": project,
            "key": change.key,
            "before": _json(change.before),
            "after": _json(change.after),
            "to_default": int(change.to_default),
        }
        for change in changes
    ]
    with db:
        db.execute("BEGIN IMMEDIATE")
        store.insert(db, "setting_change", rows)


def read(db: sqlite3.Connection) -> History:
    set_at: dict[tuple[str | None, str], int] = {}
    last: dict[str | None, int] = {}
    query = "SELECT project, key, max(at) FROM setting_change GROUP BY project, key"
    for project, key, at in db.execute(query):
        set_at[(project, key)] = at
        last[project] = max(at, last.get(project, at))
    return History(set_at, last)
