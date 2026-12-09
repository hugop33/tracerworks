"""A worker's session that died in development (spec tracerworks-dev#24).

23/11 (#23): a worker's Claude session was killed by the kernel at its
scope's ceiling, in development, without a pull request. Its window gone,
tracerworks read « parked (stopped) » — the words of an operator's `stop` —,
and the chantier left the order: never resumed, no one told, for 1 h 12.

A session that died is READ, at each pass, from the world (`order.roles`):
its entry, its worktree, neither a window nor a `parked` or `set_aside` row.
This table only remembers each death — when, its resume, its cause — so that
`start-next` resumes it once and tells the worker what happened.

- ITS TIME: the last word of its Claude session (its log's last write), or
  the pass that first sees it gone — never before its last resume.
- ITS CAUSE: an OOM kill in the worker's scope (`oom_kill`, #1822, #2095)
  from `[waits] death_cause_minutes` before its death to `KILL_AFTER_WORD`
  after its last word; else unknown.
- ITS RESUME: its own Claude session, told when and why it died, what is not
  pushed nor committed, and to push first.
- TWICE: a death within `[waits] death_again_minutes` of its last resume is
  not resumed — the cause comes back; « session ended twice » and an alert
  (#26), until an explicit `start` forgets its deaths or the chantier leaves
  the order. A death later than that counts as a first.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from tracerworks import store, texts
from tracerworks.process import Runner
from tracerworks.settings import Settings, Waits
from tracerworks.usage import project_dir

#: An OOM kill this long after its session's last word is still its cause:
#: the kernel kills after the last write (23/11: 11:22:55, then 11:22:57).
KILL_AFTER_WORD = 2 * 60


@dataclass(frozen=True)
class Death:
    spec: int
    died_at: int
    resumed_at: int | None  # None: its resume waits
    cause: str | None  # the worker's scope an OOM kill hit; None: unknown

    @property
    def said_cause(self) -> str:
        """Its cause in the operator's words."""
        if self.cause is None:
            return texts.ENDED_CAUSE_UNKNOWN
        return texts.ENDED_CAUSE_OOM.format(unit=self.cause)


def deaths(settings: Settings) -> dict[int, list[Death]]:
    """Each spec's deaths, the oldest first; a base that cannot be read is
    raised (`order.BASE_ERRORS`): the caller says it."""
    with closing(store.connect(settings.history_db)) as db:
        return _deaths(db, settings.github_repo)


def _deaths(db: sqlite3.Connection, project: str) -> dict[int, list[Death]]:
    rows = db.execute(
        "SELECT spec, died_at, resumed_at, cause FROM session_death"
        " WHERE project = ? ORDER BY spec, died_at, id",
        (project,),
    ).fetchall()
    found: dict[int, list[Death]] = {}
    for spec, died_at, resumed_at, cause in rows:
        found.setdefault(int(spec), []).append(
            Death(int(spec), int(died_at), resumed_at, cause)
        )
    return found


def pending(history: Sequence[Death]) -> Death | None:
    """Its last death, while its resume waits; None: none waits."""
    if history and history[-1].resumed_at is None:
        return history[-1]
    return None


def resumed_just_before(history: Sequence[Death], waits: Waits) -> Death | None:
    """The death resumed just before its pending one, when that came within
    `death_again_minutes` of the resume (#26): dead twice, not resumed
    again; None: a first death, or none pending."""
    death = pending(history)
    if death is None or len(history) < 2:
        return None
    before = history[-2]
    within = waits.death_again_minutes * 60
    if before.resumed_at is None or death.died_at - before.resumed_at > within:
        return None
    return before


@dataclass(frozen=True)
class Twice:
    """A chantier whose session died twice (#26): its first death, resumed,
    and the second, not."""

    first: Death
    second: Death

    @property
    def spec(self) -> int:
        return self.second.spec

    @property
    def said_cause(self) -> str:
        return (self.second if self.second.cause else self.first).said_cause

    @property
    def after_resume(self) -> int:
        """Seconds from its resume to its second death."""
        return self.second.died_at - (self.first.resumed_at or self.first.died_at)


def _twice(history: Sequence[Death], waits: Waits) -> Twice | None:
    before = resumed_just_before(history, waits)
    return None if before is None else Twice(before, history[-1])


def dead_twice(settings: Settings) -> frozenset[int]:
    """The specs whose session died twice; raised like `deaths`."""
    return frozenset(
        spec
        for spec, history in deaths(settings).items()
        if _twice(history, settings.waits) is not None
    )


def twice_in(db: sqlite3.Connection, project: str, waits: Waits) -> list[Twice]:
    """The chantiers still in the order whose session died twice, for the
    alert (#26): a `start` forgets their deaths, `stop` and `clean` take
    them out of the order — either ends the episode."""
    entered = {
        int(spec)
        for (spec,) in db.execute(
            "SELECT spec FROM entry WHERE project = ?", (project,)
        )
    }
    return [
        twice
        for spec, history in sorted(_deaths(db, project).items())
        if spec in entered and (twice := _twice(history, waits)) is not None
    ]


@dataclass(frozen=True)
class Seen:
    """A chantier whose session ended, as a pass sees it."""

    death: Death  # its death waiting for its resume
    new: bool  # recorded by this pass
    twice: Twice | None  # within hours of its last resume: not resumed (#26)


def see(
    settings: Settings,
    spec: int,
    worktree: Path,
    history: Sequence[Death],
    transcripts_root: Path,
    now: float,
) -> Seen:
    """Its death waiting for its resume — recorded now, its time and cause,
    if this pass is the first to see it. Raised like `deaths`."""
    death = pending(history)
    new = death is None
    if death is None:
        died_at = time_of_death(transcripts_root, worktree, history, now)
        death = record(settings, spec, died_at, cause_of(settings, spec, died_at, now))
        history = [*history, death]
    return Seen(death, new, _twice(history, settings.waits))


def record(settings: Settings, spec: int, died_at: int, cause: str | None) -> Death:
    with closing(store.connect(settings.history_db)) as db:
        db.execute(
            "INSERT OR IGNORE INTO session_death (project, spec, died_at, cause)"
            " VALUES (?, ?, ?, ?)",
            (settings.github_repo, spec, died_at, cause),
        )
    return Death(spec, died_at, None, cause)


def mark_resumed(settings: Settings, death: Death, now: float) -> None:
    """Its resume done, and its cause if found since."""
    with closing(store.connect(settings.history_db)) as db:
        db.execute(
            "UPDATE session_death SET resumed_at = ?, cause = ?"
            " WHERE project = ? AND spec = ? AND died_at = ?",
            (int(now), death.cause, settings.github_repo, death.spec, death.died_at),
        )


def unmark(settings: Settings, death: Death) -> None:
    """Its resume failed after all: it waits again."""
    with closing(store.connect(settings.history_db)) as db:
        db.execute(
            "UPDATE session_death SET resumed_at = NULL"
            " WHERE project = ? AND spec = ? AND died_at = ?",
            (settings.github_repo, death.spec, death.died_at),
        )


def forget(settings: Settings, spec: int) -> None:
    """An explicit `start`: its deaths count no more."""
    with closing(store.connect(settings.history_db)) as db:
        db.execute(
            "DELETE FROM session_death WHERE project = ? AND spec = ?",
            (settings.github_repo, spec),
        )


def time_of_death(
    transcripts_root: Path, worktree: Path, history: Sequence[Death], now: float
) -> int:
    """The last write of the worktree's newest Claude session; `now` without
    one, or when it is older than the last resume (the resumed session died
    before a word)."""
    folder = project_dir(transcripts_root, worktree)
    try:
        logs = [p.stat().st_mtime for p in folder.glob("*.jsonl") if p.is_file()]
    except OSError:
        logs = []
    last = int(min(max(logs), now)) if logs else int(now)
    resumed = max((d.resumed_at or 0 for d in history), default=0)
    return last if last > resumed else int(now)


def cause_of(settings: Settings, spec: int, died_at: int, now: float) -> str | None:
    """The worker's scope an OOM kill hit from `death_cause_minutes` before
    its death to `KILL_AFTER_WORD` after it — never a kill of after its
    death; None: none, unknown. Raised like `deaths`."""
    since = died_at - settings.waits.death_cause_minutes * 60
    return _oom_cause(settings, spec, since, int(min(now, died_at + KILL_AFTER_WORD)))


def _oom_cause(settings: Settings, spec: int, since: int, until: int) -> str | None:
    prefix = f"{settings.conventions.unit_name(spec)}-"
    with closing(store.connect(settings.history_db)) as db:
        rows = db.execute(
            "SELECT unit FROM oom_kill WHERE at BETWEEN ? AND ? ORDER BY at DESC",
            (since, until),
        ).fetchall()
    return next(
        (
            str(unit)
            for (unit,) in rows
            if str(unit).startswith(prefix) and str(unit).endswith(".scope")
        ),
        None,
    )


@dataclass(frozen=True)
class Unsaved:
    """What its worktree holds that the remote does not. None: unreadable."""

    commits: list[str] | None
    never_pushed: bool
    files: list[str] | None


def unsaved(runner: Runner, worktree: Path, base_ref: str) -> Unsaved:
    """`git log @{upstream}..` — or, never pushed, the branch's own commits
    — and `git status --short`."""
    git = ["git", "-C", str(worktree)]
    log = runner([*git, "log", "--oneline", "@{upstream}.."])
    never = not log.ok
    if never:
        log = runner([*git, "log", "--oneline", f"{base_ref}..HEAD"])
    status = runner([*git, "status", "--short"])
    return Unsaved(
        log.stdout.splitlines() if log.ok else None,
        never,
        [line.rstrip() for line in status.stdout.splitlines() if line.strip()]
        if status.ok
        else None,
    )


#: Why a worker whose session died is resumed — French, as every instruction
#: to a worker; a file it is told to read, like the reason of a set-aside one.
RESUME = (
    "Reprise de ta session : elle est morte le {when}, sans que personne ne"
    " l'arrête (sa fenêtre a disparu). tracerworks la rouvre, une fois.\n\n"
    "{cause}\n\n{commits}\n\n{files}\n\n"
    "Pousse d'abord (git push) ce qui n'est pas poussé, puis reprends ton"
    " ticket : relis l'état réel (git status, git log, le ticket de tête et"
    " ses commentaires) avant de continuer là où tu en étais.\n"
)
CAUSE_OOM = (
    "Cause : le noyau a tué un processus de ton scope ({unit}) faute de"
    " mémoire (oom_kill), dans les {minutes} min avant sa mort. Lance une"
    " seule série de tests à la fois."
)
CAUSE_UNKNOWN = (
    "Cause inconnue : aucun oom_kill de ton scope dans les {minutes} min avant sa mort."
)
COMMITS = "Commits non poussés (git log @{{upstream}}..) :\n{lines}"
COMMITS_NEVER = "Branche jamais poussée ; ses commits (git log {base}..HEAD) :\n{lines}"
NO_COMMIT = "Aucun commit non poussé."
FILES = "Fichiers non commités (git status --short) :\n{lines}"
NO_FILE = "Aucun fichier non commité."
UNREADABLE = "{what} : illisibles (git n'a pas répondu)."
WHEN = "%d/%m à %Hh%M"


def _listed(lines: list[str]) -> str:
    return "\n".join(f"    {line}" for line in lines)


def resume_text(death: Death, found: Unsaved, minutes: int, base_ref: str) -> str:
    cause = (
        CAUSE_UNKNOWN.format(minutes=minutes)
        if death.cause is None
        else CAUSE_OOM.format(unit=death.cause, minutes=minutes)
    )
    if found.commits is None:
        commits = UNREADABLE.format(what="Commits non poussés")
    elif found.never_pushed:
        commits = COMMITS_NEVER.format(
            base=base_ref, lines=_listed(found.commits) or f"    {NO_COMMIT}"
        )
    elif found.commits:
        commits = COMMITS.format(lines=_listed(found.commits))
    else:
        commits = NO_COMMIT
    if found.files is None:
        files = UNREADABLE.format(what="Fichiers non commités")
    else:
        files = FILES.format(lines=_listed(found.files)) if found.files else NO_FILE
    when = datetime.fromtimestamp(death.died_at).strftime(WHEN)
    return RESUME.format(when=when, cause=cause, commits=commits, files=files)
