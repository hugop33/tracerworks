"""The factory's order (#1823): one rank for every chantier, at most
`in_flight` of them in the factory, and `max_workers` sessions for the best
ranked that have work. It replaced the lanes (#1261).

- IN FLIGHT: a chantier with a role — IN DEV (its window is open), IN CI
  (parked: a `parked` row, no window), SET ASIDE (a `set_aside` row, no
  window: its session closed so that a better ranked red is fixed first) or
  SESSION ENDED (its entry and its worktree, and neither a window nor a row:
  its session died and no one stopped it — `stop` takes its entry away;
  spec tracerworks-dev#24). At most `in_flight` (6): the queue starts
  nothing above it.
- THE ORDER: the chantiers in flight by their entry into the factory (the
  `entry` table, written at launch; the oldest first), then the queue, as
  `start-next` takes it (`priority` first, then the oldest). A spec's
  priority counts when it enters: the queue takes it first.
- SET ASIDE FOR A MERGE (spec tracerworks-dev#75): a chantier whose every
  open ticket waits, one for another chantier (`for_spec`) not merged yet —
  `clean` closed its session. It keeps its place, but claims NO session,
  nor passes before a new spec, until that chantier is merged (its issue
  closed); then it is resumed as any set aside, told to merge the base
  first.
- WAITING FOR A PLACE: a spec whose `start` the order refused (a
  `place_wait` row, #2118). It takes the next free place after a red to fix
  and a chantier set aside, before any new spec — the oldest request first.
- SESSIONS: at most `max_workers` windows. A red to fix, then a chantier
  set aside or whose session ended (the best ranked first), take a free
  session before any new chantier; with none free, a red
  PREEMPTS the most recent chantier in dev ranked after it, at a safe point
  (its worker at rest, or the red waiting for `PREEMPT_WAIT` already), never
  one resumed less than `HOLD` ago — no back and forth —, nor one whose
  worker waits on a background job of its own (spec tracerworks-dev#101).
  A LOWERED LIMIT applies itself (spec tracerworks-dev#154): while the
  machine has more chantiers in dev than `max_workers`, each pass sets the
  most recent of the machine aside, by the same safe point — the wait
  counted from the first pass that saw the machine above its limit — and it
  is resumed as any set aside, once a session frees. One action a pass: a
  red's preemption first.

The roles are rebuilt at each call, from the windows and the base, never
stored: after a crash or a reboot the next pass sees the new reality.

ONE MACHINE, SEVERAL PROJECTS (spec tracerworks-dev#3): each project keeps its
own order, and the chantiers of the others (`Held`) count against the
machine's limits — its `in_flight` and its `max_workers` sessions; the
project's own `in_flight` (`bound`) holds it alone. Entries are times: a red
preempts the most recent chantier in dev entered after it, of any project.
"""

from __future__ import annotations

import dataclasses
import enum
import sqlite3
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from tracerworks import session_death, store, texts
from tracerworks.observe import Worker
from tracerworks.settings import Settings

#: A red preempts a worker still working once it has waited this long (s).
PREEMPT_WAIT = 10 * 60
#: A chantier resumed keeps its session at least this long (s).
HOLD = 20 * 60


class Role(enum.Enum):
    DEVELOPMENT = texts.ROLE_DEVELOPMENT
    CI = texts.ROLE_CI
    SET_ASIDE = texts.ROLE_SET_ASIDE
    SESSION_ENDED = texts.ROLE_SESSION_ENDED

    @property
    def key(self) -> str:
        """Its name in `status --json`."""
        return self.name.lower()


@dataclass(frozen=True)
class SetAside:
    spec: int
    session: str
    set_aside_at: int
    #: the red it made way for — or the chantier whose merge it waits for,
    #: `blocker` set; None: the operator's
    for_spec: int | None
    #: spec tracerworks-dev#75: its ticket that waits, and for which issue
    ticket: int | None = None
    blocker: int | None = None
    #: why, said in its history — a lowered sessions limit (spec
    #: tracerworks-dev#154); None: the red, the merge or the operator
    why: str | None = None

    @property
    def short_session(self) -> str:
        return self.session[:8]

    @property
    def waits_merge(self) -> bool:
        """Set aside until `for_spec` is merged (spec tracerworks-dev#75)."""
        return self.blocker is not None and self.for_spec is not None

    def waits(self) -> str:
        """« #2861 waits for #2858 (#2857) »: what it waits for."""
        return waits_words(self.ticket, self.blocker, self.for_spec)


def waits_words(ticket: int | None, blocker: int | None, spec: int | None) -> str:
    """A ticket and what it waits for, the chantier named when it is not the
    blocker itself (spec tracerworks-dev#75)."""
    if spec is None or spec == blocker:
        return texts.TICKET_WAITS_ON_ITSELF.format(ticket=ticket, blocker=blocker)
    return texts.TICKET_WAITS_ON.format(ticket=ticket, blocker=blocker, spec=spec)


#: What a session closed keeps, and what it does not (spec
#: tracerworks-dev#101; 01/12, #2903's replay cut by a red): the same words
#: whether a job died or not — nothing of it is recorded.
KEPT_NOT_JOBS = (
    " Ta session a été fermée : sont gardés ton worktree, ta branche, tes"
    " fichiers non commités et la conversation. Un job lancé en arrière-plan"
    " avant la fermeture s'est arrêté avec elle, et sa notification ne viendra"
    " pas : relis sa sortie, et relance-le sous un `timeout` s'il le faut."
)
#: Why a chantier set aside is resumed — French, as every instruction to a
#: worker; a file it is told to read, like the reason of a parked one.
SET_ASIDE_RESUME = (
    "Reprise de ta session : tracerworks l'avait mise de côté le {when} {why}."
    " Une session est libre de nouveau : tu reprends."
    + KEPT_NOT_JOBS
    + " Le dépôt et GitHub ont pu bouger entre-temps : relis d'abord l'état réel"
    " (git status, git log, ta PR et ses checks s'il y en a une, le ticket de"
    " tête et ses commentaires) avant de continuer là où tu en étais.\n"
)
WHY_FOR_RED = "pour laisser le chantier #{red}, mieux classé, corriger sa CI rouge"
WHY_BY_HAND = "à la demande de {operator}"
WHEN = "%d/%m à %Hh%M"
#: spec tracerworks-dev#75: set aside while its tickets waited for another
#: chantier, resumed once that one is merged
MERGED_RESUME = (
    "Reprise de ta session : tracerworks l'avait mise de côté le {when}, ton"
    " ticket #{ticket} attendant #{blocker}{of} et aucun autre ticket n'étant"
    " libre. {where} D'abord, fusionne `{base}` dans ta branche (git fetch,"
    " puis git merge {base}, conflits résolus et la suite verte), puis"
    " continue avec #{ticket}.{after}"
    + KEPT_NOT_JOBS
    + " Relis l'état réel (git status, git log, le ticket et ses commentaires)"
    " avant de continuer.\n"
)
WHERE_MERGED = "Le chantier #{spec} est fusionné : son code est sur `{base}`."
WHERE_CHAINED = (
    "Le chantier #{spec} est prêt, sa PR #{pull} prête et pas encore fusionnée :"
    " son code est sur la branche `{base}`, pas encore sur la base."
)
AFTER_CHAINED = (
    " Ta PR, ouverte prête à la fin, restera hors de la file jusqu'à la fusion"
    " de #{pull} (le verrou de la file), puis tracerworks la mettra à jour : ne"
    " fusionne pas la base à la main d'ici là."
)


def resume_text(
    record: SetAside, operator: str, base: str, pull: int | None = None
) -> str:
    """`base`: where the awaited chantier's code is — the base, merged; its
    branch, chainable (`pull`: its pull request)."""
    when = datetime.fromtimestamp(record.set_aside_at).strftime(WHEN)
    if record.waits_merge:
        of = "" if record.blocker == record.for_spec else f" (#{record.for_spec})"
        spec = record.for_spec
        where = (
            WHERE_MERGED.format(spec=spec, base=base)
            if pull is None
            else WHERE_CHAINED.format(spec=spec, pull=pull, base=base)
        )
        after = "" if pull is None else AFTER_CHAINED.format(pull=pull)
        return MERGED_RESUME.format(
            when=when, ticket=record.ticket, blocker=record.blocker, of=of,
            where=where, base=base, after=after,
        )  # fmt: skip
    why = (
        WHY_BY_HAND.format(operator=operator)
        if record.for_spec is None
        else WHY_FOR_RED.format(red=record.for_spec)
    )
    return SET_ASIDE_RESUME.format(when=when, why=why)


def describe_when(at: int) -> str:
    return datetime.fromtimestamp(at).strftime("%d/%m %H:%M")


def ordinal(n: int) -> str:
    """1st, 2nd, 3rd, 4th… 11th, 12th, 13th, 21st."""
    if 11 <= n % 100 <= 13:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


@dataclass(frozen=True)
class Held:
    """A chantier in flight of another project of the machine (spec
    tracerworks-dev#3), as its own order reads it."""

    slug: str
    spec: int
    role: Role
    entered: int

    @property
    def name(self) -> str:
        return f"{self.slug}#{self.spec}"


@dataclass(frozen=True)
class Factory:
    roles: Mapping[int, Role]
    entered: Mapping[int, int]  # spec → its entry; every chantier in flight has one
    set_aside: Mapping[int, SetAside]
    limit: int  # chantiers in flight, on the whole machine
    sessions_max: int  # windows, on the whole machine
    place_waits: Mapping[int, int] = dataclasses.field(default_factory=dict)
    #: the project's own limit on its chantiers in flight; None: the machine's
    bound: int | None = None
    #: the machine's other projects' chantiers in flight
    elsewhere: tuple[Held, ...] = ()
    #: on a machine of several projects, its project's slug: the sessions
    #: are the machine's, each chantier in dev said `<slug>#<n>`
    slug: str = ""
    #: whose session ended twice within hours of its resume (#26): not
    #: resumed by itself
    twice: frozenset[int] = frozenset()

    @property
    def waiting(self) -> list[int]:
        """The specs waiting for a place (#2118), the oldest request first."""
        return sorted(self.place_waits, key=lambda s: (self.place_waits[s], s))

    def place_wait(self, spec: int) -> dict[str, int] | None:
        """Its rank among the specs waiting for a place, and since when;
        None: it does not wait."""
        if spec not in self.place_waits:
            return None
        return {"rank": self.waiting.index(spec) + 1, "since": self.place_waits[spec]}

    def describe_waits(self) -> list[str]:
        """One line per spec waiting for a place, the next to start first."""
        return [
            texts.PLACE_WAIT_LINE.format(
                rank=ordinal(i + 1), n=s, since=describe_when(self.place_waits[s])
            )
            for i, s in enumerate(self.waiting)
        ]

    @property
    def ranked(self) -> list[int]:
        """The chantiers in flight, best first: by entry, then spec."""
        return sorted(self.roles, key=lambda s: (self.entered.get(s, 0), s))

    def rank(self, spec: int) -> int | None:
        order = self.ranked
        return order.index(spec) + 1 if spec in order else None

    @property
    def in_flight(self) -> int:
        return len(self.roles)

    @property
    def in_dev(self) -> list[int]:
        return [s for s in self.ranked if self.roles[s] is Role.DEVELOPMENT]

    @property
    def ended(self) -> list[int]:
        """Whose session died in development (spec tracerworks-dev#24), best
        ranked first."""
        return [s for s in self.ranked if self.roles[s] is Role.SESSION_ENDED]

    @property
    def dev_elsewhere(self) -> list[Held]:
        """The other projects' chantiers in dev, by their entry."""
        dev = [h for h in self.elsewhere if h.role is Role.DEVELOPMENT]
        return sorted(dev, key=lambda h: (h.entered, h.slug, h.spec))

    @property
    def sessions_busy(self) -> int:
        """The machine's windows: its chantiers in dev, of every project."""
        return len(self.in_dev) + len(self.dev_elsewhere)

    @property
    def sessions_free(self) -> int:
        return max(0, self.sessions_max - self.sessions_busy)

    def why_full(self, spec: int | None = None, over_limit: bool = False) -> str | None:
        """Why no new chantier — nor `spec` — may start; None: one may. A
        chantier already in flight adds nothing to the count: only a
        session may hold it back; nor does one the operator starts
        `--over-limit` (#2118), `start` only. The machine's limit counts
        every project's chantiers; the project's own, its alone."""
        if spec in self.roles or over_limit:
            return self.why_no_session()
        machine = self.in_flight + len(self.elsewhere)
        if machine >= self.limit:
            return texts.ORDER_FULL.format(n=machine, limit=self.limit)
        if self.bound is not None and self.in_flight >= self.bound:
            return texts.PROJECT_FULL.format(n=self.in_flight, limit=self.bound)
        return self.why_no_session()

    @property
    def at_its_bound(self) -> bool:
        """Its own limit reached (spec tracerworks-dev#3): a reason of its
        own, never the machine's."""
        return self.bound is not None and self.in_flight >= self.bound

    def why_no_session(self) -> str | None:
        if self.sessions_free:
            return None
        return texts.SESSIONS_FULL.format(
            n=self.sessions_busy, max=self.sessions_max, held=self.describe_dev()
        )

    def victim(self, red: int, safe: Callable[[int], bool]) -> int | None:
        """The chantier a red preempts: the most recent in dev ranked after
        it whose session may close now (`safe`); None: none — the red waits."""
        found = self.machine_victim(red, safe, lambda held: False)
        return found if isinstance(found, int) else None

    def machine_victim(
        self,
        red: int,
        safe: Callable[[int], bool],
        safe_elsewhere: Callable[[Held], bool],
    ) -> int | Held | None:
        """The victim on the whole machine (spec tracerworks-dev#3): the
        most recent chantier in dev entered after the red, of any project,
        whose session may close now; None: none — the red waits."""
        rank = self.rank(red)
        mark = self.entered.get(red)
        for who in self._dev_most_recent_first():
            if isinstance(who, Held):
                if mark is not None and who.entered <= mark:
                    continue
                if safe_elsewhere(who):
                    return who
            elif (rank is None or (self.rank(who) or 0) > rank) and safe(who):
                return who
        return None

    def _dev_most_recent_first(self) -> list[int | Held]:
        """The machine's chantiers in dev, of every project, the most
        recent entry first."""
        here: list[tuple[tuple[int, int], int | Held]] = [
            ((self.entered.get(s, 0), s), s) for s in self.in_dev
        ]
        there: list[tuple[tuple[int, int], int | Held]] = [
            ((h.entered, h.spec), h) for h in self.dev_elsewhere
        ]
        ranked = sorted(here + there, key=lambda t: t[0], reverse=True)
        return [who for _, who in ranked]

    def over_sessions(
        self,
        safe: Callable[[int], bool],
        safe_elsewhere: Callable[[Held], bool] = lambda held: False,
    ) -> list[int | Held]:
        """The chantiers a lowered sessions limit sets aside (spec
        tracerworks-dev#154): the most recent in dev of the whole machine,
        by their entry, as many as sessions too many, those whose session
        may not close now (`safe`) skipped; none at or under the limit."""
        too_many = self.sessions_busy - self.sessions_max
        found: list[int | Held] = []
        for who in self._dev_most_recent_first():
            if len(found) >= too_many:
                break
            if safe_elsewhere(who) if isinstance(who, Held) else safe(who):
                found.append(who)
        return found

    def describe_dev(self) -> str:
        if not self.slug:
            return " · ".join(
                f"#{s} ({ordinal(self.rank(s) or 0)})" for s in self.in_dev
            )
        here = [
            Held(self.slug, s, Role.DEVELOPMENT, self.entered.get(s, 0))
            for s in self.in_dev
        ]
        dev = sorted([*here, *self.dev_elsewhere], key=lambda h: (h.entered, h.name))
        return " · ".join(h.name for h in dev)

    def describe(self, states: Mapping[int, str] | None = None) -> list[str]:
        """One line per chantier in flight, in its order (#1729's words)."""
        said = states or {}
        return [
            texts.ORDER_LINE.format(
                rank=ordinal(i + 1), n=s, state=said.get(s, self.roles[s].value)
            )
            for i, s in enumerate(self.ranked)
        ]


def roles(
    workers: Iterable[Worker],
    parked: Collection[int],
    aside: Collection[int],
    entered: Collection[int] = (),
) -> dict[int, Role]:
    """In dev: a window; set aside or in CI: its row, no window — set aside
    first, the newer (parking forgets a set-aside row); its session ended:
    its entry and its worktree, no window, no row (spec tracerworks-dev#24).
    Anything else is not in flight — `stop` took its entry."""
    found = {}
    for worker in workers:
        if worker.window is not None:
            found[worker.spec] = Role.DEVELOPMENT
        elif worker.spec in aside:
            found[worker.spec] = Role.SET_ASIDE
        elif worker.spec in parked:
            found[worker.spec] = Role.CI
        elif worker.spec in entered and worker.worktree is not None:
            found[worker.spec] = Role.SESSION_ENDED
    return found


def arrange(
    workers: Iterable[Worker],
    parked: Collection[int],
    aside: Mapping[int, SetAside],
    entered: Mapping[int, int],
    limit: int,
    sessions_max: int,
    now: float,
    place_waits: Mapping[int, int] | None = None,
    bound: int | None = None,
    twice: Collection[int] = (),
) -> tuple[Factory, list[int]]:
    """The factory as it is — and the chantiers in flight without an entry
    (launched before the order), entered now, for the caller to write. A
    spec waiting for a place yet in flight again is no longer waiting."""
    held = roles(workers, parked, aside, entered)
    known = dict(entered)
    added = sorted(s for s in held if s not in known)
    for spec in added:
        known[spec] = int(now)
    waits = {s: at for s, at in (place_waits or {}).items() if s not in held}
    ended = frozenset(s for s in twice if held.get(s) is Role.SESSION_ENDED)
    found = Factory(held, known, aside, limit, sessions_max, waits, bound, twice=ended)
    return found, added


def elsewhere(held: Sequence[tuple[Held, ...]]) -> list[tuple[Held, ...]]:
    """For each project of a machine, in order, the other projects'
    chantiers in flight (spec tracerworks-dev#3)."""
    return [
        tuple(h for j, theirs in enumerate(held) if j != i for h in theirs)
        for i in range(len(held))
    ]


def held_by(slug: str, factory: Factory) -> tuple[Held, ...]:
    """A project's chantiers in flight, as the machine's other projects
    count them (spec tracerworks-dev#3)."""
    return tuple(
        Held(slug, spec, factory.roles[spec], factory.entered.get(spec, 0))
        for spec in factory.ranked
    )


def view_json(
    factory: Factory | None, states: Mapping[int, str] | None = None
) -> dict[str, Any]:
    """The order as `status --json` and the dashboard give it: the
    chantiers in flight best first, how many and the limit, the sessions.
    None: the base unreadable — unknown, never room."""
    if factory is None:
        return {
            "order": None,
            "in_flight": None,
            "in_flight_limit": None,
            "place_waits": None,
        }
    return {
        "order": [
            {"spec": s, "rank": i + 1, "role": factory.roles[s].key}
            for i, s in enumerate(factory.ranked)
        ],
        # the specs waiting for a place (#2118), the next to start first
        "place_waits": [
            {"spec": s, "rank": i + 1, "since": factory.place_waits[s]}
            for i, s in enumerate(factory.waiting)
        ],
        "in_flight": factory.in_flight,
        "in_flight_limit": factory.limit,
        "order_lines": factory.describe(states),
    }


def chantier_json(factory: Factory | None, spec: int) -> dict[str, Any]:
    """One chantier's `rank`, `role`, `set_aside` and `place_wait` (a
    stopped one whose `start` was refused, #2118), in its JSON."""
    if factory is None:
        return {"rank": None, "role": None, "set_aside": None, "place_wait": None}
    role, aside = factory.roles.get(spec), factory.set_aside.get(spec)
    return {
        "rank": factory.rank(spec),
        "role": role.key if role else None,
        "set_aside": None
        if aside is None
        else {
            "session": aside.session,
            "for": aside.for_spec,
            "set_aside_at": aside.set_aside_at,
            # spec tracerworks-dev#75: the ticket that waits for `for`'s merge
            "ticket": aside.ticket,
            "blocker": aside.blocker,
        },
        "place_wait": factory.place_wait(spec),
    }


# --- the base -------------------------------------------------------------------


def entries(settings: Settings) -> dict[int, int]:
    """spec → its entry; a base that cannot be read is raised (`StoreError`,
    `sqlite3.Error`, `OSError`): the caller says it."""
    with closing(store.connect(settings.history_db)) as db:
        rows = db.execute(
            "SELECT spec, entered_at FROM entry WHERE project = ?",
            (settings.github_repo,),
        ).fetchall()
    return {int(spec): int(at) for spec, at in rows}


def enter(settings: Settings, spec: int, now: float) -> None:
    """Its entry, once: a chantier relaunched keeps its place."""
    with closing(store.connect(settings.history_db)) as db:
        db.execute(
            "INSERT OR IGNORE INTO entry (project, spec, entered_at) VALUES (?, ?, ?)",
            (settings.github_repo, spec, int(now)),
        )


def leave(settings: Settings, spec: int) -> None:
    """Out of the factory (stopped, removed): a new launch enters it again, last."""
    with closing(store.connect(settings.history_db)) as db:
        db.execute(
            "DELETE FROM entry WHERE project = ? AND spec = ?",
            (settings.github_repo, spec),
        )


def set_aside(
    settings: Settings,
    spec: int,
    session: str,
    for_spec: int | None,
    now: float,
    waits: tuple[int, int] | None = None,
    why: str | None = None,
) -> None:
    """`waits`: its ticket and that ticket's blocker, when it waits for the
    merge of `for_spec` (spec tracerworks-dev#75); `why`: its reason when
    the sessions limit was lowered (spec tracerworks-dev#154)."""
    ticket, blocker = waits if waits is not None else (None, None)
    with closing(store.connect(settings.history_db)) as db:
        db.execute(
            "INSERT INTO set_aside (project, spec, session_id, set_aside_at,"
            " for_spec, ticket, blocker, why) VALUES (?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (spec, project) DO UPDATE SET"
            " session_id = excluded.session_id,"
            " set_aside_at = excluded.set_aside_at, for_spec = excluded.for_spec,"
            " ticket = excluded.ticket, blocker = excluded.blocker,"
            " why = excluded.why",
            (
                settings.github_repo,
                spec,
                session,
                int(now),
                for_spec,
                ticket,
                blocker,
                why,
            ),
        )


def set_aside_records(settings: Settings) -> dict[int, SetAside]:
    """Raised like `entries` when the base cannot be read."""
    with closing(store.connect(settings.history_db)) as db:
        rows = db.execute(
            "SELECT spec, session_id, set_aside_at, for_spec, ticket, blocker, why"
            " FROM set_aside WHERE project = ?",
            (settings.github_repo,),
        ).fetchall()
    return {int(row[0]): SetAside(*row) for row in rows}


def forget_set_aside(settings: Settings, spec: int) -> None:
    """Resumed, relaunched, stopped or removed: nothing left set aside."""
    with closing(store.connect(settings.history_db)) as db:
        db.execute(
            "DELETE FROM set_aside WHERE project = ? AND spec = ?",
            (settings.github_repo, spec),
        )


def over_since(settings: Settings, now: float) -> int:
    """Since when the machine has had more chantiers in dev than sessions
    (spec tracerworks-dev#154): noted once, the first pass that sees it —
    a red's `red_since`. Raised like `entries`."""
    with closing(store.connect(settings.history_db)) as db:
        db.execute(
            "INSERT OR IGNORE INTO sessions_over (id, since) VALUES (1, ?)",
            (int(now),),
        )
        return int(db.execute("SELECT since FROM sessions_over").fetchone()[0])


def under_sessions(settings: Settings) -> None:
    """At or under its sessions limit again: the wait forgotten."""
    with closing(store.connect(settings.history_db)) as db:
        db.execute("DELETE FROM sessions_over")


def wait_for_place(settings: Settings, spec: int, now: float) -> None:
    """Waits for a place (#2118), once: a second request keeps the first's
    time — its rank."""
    with closing(store.connect(settings.history_db)) as db:
        db.execute(
            "INSERT OR IGNORE INTO place_wait (project, spec, asked_at)"
            " VALUES (?, ?, ?)",
            (settings.github_repo, spec, int(now)),
        )


def place_waits(settings: Settings) -> dict[int, int]:
    """spec → when its `start` was refused; raised like `entries`."""
    with closing(store.connect(settings.history_db)) as db:
        rows = db.execute(
            "SELECT spec, asked_at FROM place_wait WHERE project = ?",
            (settings.github_repo,),
        ).fetchall()
    return {int(spec): int(at) for spec, at in rows}


def forget_place_wait(settings: Settings, spec: int) -> bool:
    """Relaunched, closed, stopped or cleaned: no longer waiting. True: it was."""
    with closing(store.connect(settings.history_db)) as db:
        gone = db.execute(
            "DELETE FROM place_wait WHERE project = ? AND spec = ?",
            (settings.github_repo, spec),
        ).rowcount
    return bool(gone)


@dataclass(frozen=True)
class Recorded:
    entered: dict[int, int]
    aside: dict[int, SetAside]
    place_waits: dict[int, int]
    twice: frozenset[int] = frozenset()


def recorded(settings: Settings) -> Recorded:
    """The entries, the chantiers set aside, the specs waiting for a place
    and those whose session died twice (#26), as the base has them; raised
    like `entries`."""
    return Recorded(
        entries(settings),
        set_aside_records(settings),
        place_waits(settings),
        session_death.dead_twice(settings),
    )


def stale(aside: Mapping[int, SetAside], workers: Iterable[Worker]) -> list[int]:
    """Set aside, yet in a window again (reopened by hand): never two
    sessions on one chantier, never a session older than the one open."""
    return sorted(w.spec for w in workers if w.spec in aside and w.window is not None)


#: What reading or writing the base may raise: said by the caller.
BASE_ERRORS = (OSError, sqlite3.Error, store.StoreError)
