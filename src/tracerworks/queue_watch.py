"""The queue, live (spec tracerworks-dev#176).

`serve` reads the issues every five minutes at best: a spec just labelled for
launch was missing from QUEUE until then. While someone watches, each
project's list of specs to launch is asked of GitHub every `QUEUE_EVERY`, as a
conditional request: unchanged, GitHub answers 304 and the quota does not move.
Changed, the project's columns are read again and laid on the last snapshot.

The list unchanged does not prove the page right: a full pass may have read the
issues between a label put and taken off, both unseen here. So the list is also
compared to the one the snapshot was built from (`labelled`); a difference is
read again once — one that stays is GitHub's own, not a change.
"""

from __future__ import annotations

import functools
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from tracerworks.github import labelled_issues
from tracerworks.process import CommandError, Runner
from tracerworks.serve import SnapshotCache
from tracerworks.settings import Settings
from tracerworks.snapshot import part_of, with_columns

QUEUE_EVERY = 10.0

#: A project's columns read now, over its part of the last snapshot; None:
#: GitHub did not give its issues.
Columns = Callable[[Settings, Mapping[str, Any]], dict[str, Any] | None]


@dataclass(frozen=True)
class _Listed:
    """A project's last list, and its difference already read again."""

    etag: str | None = None
    specs: frozenset[int] = frozenset()
    off: frozenset[int] = frozenset()


class QueueWatch:
    """One look a second (`step`), from one thread: never two requests in
    flight. `ready`: whether the first full pass read this project — before
    it, there is nothing to lay a queue on."""

    def __init__(
        self,
        runner: Runner,
        projects: Sequence[Settings],
        cache: SnapshotCache,
        columns: Columns,
        ready: Callable[[Settings], bool],
        clock: Callable[[], float],
        said: Callable[[str], None],
    ) -> None:
        self._runner = runner
        self._projects = projects
        self._cache = cache
        self._columns = columns
        self._ready = ready
        self._clock = clock
        self._said = said
        self._asked_at: float | None = None
        self._listed: dict[str, _Listed] = {}
        self._failed: dict[str, str] = {}

    def step(self) -> None:
        now = self._clock()
        if self._asked_at is not None and now - self._asked_at < QUEUE_EVERY:
            return
        if not self._cache.watched():
            return
        self._asked_at = now
        for project in self._projects:
            if not self._ready(project):
                continue
            try:
                self._check(project)
                self._failed.pop(project.slug, None)
            except Exception as exc:  # the queue shown stays; asked again next time
                reason = f"{project.slug}: {exc or type(exc).__name__}"
                if self._failed.get(project.slug) != reason:
                    self._said(reason)  # once, not every ten seconds
                self._failed[project.slug] = reason

    def _check(self, project: Settings) -> None:
        last = self._listed.get(project.slug, _Listed())
        labels = (project.ready_label, project.launch_label)
        answer = labelled_issues(self._runner, project.github_repo, labels, last.etag)
        etag, specs = answer or (last.etag, last.specs)
        part = part_of(self._cache.last() or {}, project.slug)
        shown = part.get("labelled")
        off = specs ^ frozenset(shown or ())
        if answer is None and shown is not None and (not off or off == last.off):
            self._listed[project.slug] = _Listed(etag, specs, off)
            return
        columns = self._columns(project, part)
        if columns is None:
            raise CommandError("the open issues could not be read")
        change = functools.partial(with_columns, slug=project.slug, columns=columns)
        self._cache.lay(project.slug, change)
        # a list just changed has had no second reading yet
        seen = off if answer is None else frozenset[int]()
        self._listed[project.slug] = _Listed(etag, specs, seen)

    def keep_watching(self, stop: threading.Event, every: float = 1.0) -> None:
        while not stop.wait(every):
            self.step()
