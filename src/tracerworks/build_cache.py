"""What `serve` keeps of a project from one snapshot to the next.

The jobs of its finished runs (`control.Memo`, asked once for the life of
the process), and its closed list (spec tracerworks-dev#117, slice 2): ~15 s
of `gh` for the larger project at every build, for a list that changes only
when a ticket closes. And each chantier's title, which its spec closed by
the queue's merge no longer gives (#142). Kept per project
(tracerworks-dev#116: one memo for two projects, each build emptied the
other's).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from tracerworks.control import Memo
from tracerworks.frontier import Issue

#: A spec's closed tickets, by the spec they name.
Closed = dict[int, list[Issue]]

#: The closed list is read again after this, whatever the open list says:
#: a ticket opened and closed between two builds never left it as read.
CLOSED_KEPT_FOR = 15 * 60.0


@dataclass
class ClosedKept:
    """The last closed list read, and what it was read against: the open
    issues' numbers, its `created:>=` day, its time."""

    opened: frozenset[int] = frozenset()
    since: str | None = None
    at: float = 0.0
    closed: Closed | None = None
    #: the tickets the last full pass read open
    tickets: tuple[Issue, ...] = ()

    def now(self, opened: Sequence[Issue]) -> Closed | None:
        """The closed tickets against an open list read since, without asking
        GitHub (spec tracerworks-dev#176): a ticket gone from it is closed,
        one back in it is not. None: unknown."""
        closed, numbers = self.closed, {i.number for i in opened}
        if closed is None:
            return None
        seen = {t.number: t for ts in closed.values() for t in ts}
        seen |= {t.number: t for t in self.tickets}
        by_parent: Closed = {}
        for ticket in seen.values():
            if ticket.parent is not None and ticket.number not in numbers:
                by_parent.setdefault(ticket.parent, []).append(ticket)
        return by_parent

    def fresh(
        self, opened: frozenset[int], since: str | None, now: float
    ) -> Closed | None:
        """The list kept while nothing says it moved — no open issue gone
        (closed, most likely), none back from it (reopened), the same day,
        less than `CLOSED_KEPT_FOR` old; None: read it again."""
        if self.closed is None or since != self.since:
            return None
        if now - self.at >= CLOSED_KEPT_FOR or self.opened - opened:
            return None
        done = {i.number for tickets in self.closed.values() for i in tickets}
        return None if done & opened else self.closed

    def keep(
        self,
        opened: frozenset[int],
        since: str | None,
        now: float,
        closed: Closed | None,
    ) -> None:
        """A list read, against what it was read with. An unreadable one
        (None) is recorded as such: `fresh` never serves it, it is read
        again."""
        self.opened, self.since, self.at, self.closed = opened, since, now, closed


@dataclass
class BuildCache:
    """One project's: its finished runs' jobs, its closed list, the last
    title known of each chantier's spec (#142: the queue's merge closes it
    while its worker waits for its cleaning)."""

    memo: Memo = field(default_factory=dict)
    closed: ClosedKept = field(default_factory=ClosedKept)
    titles: dict[int, str] = field(default_factory=dict)

    @property
    def read_in_full(self) -> bool:
        """Whether a full pass was through this project since `serve` started."""
        return self.closed.at > 0
