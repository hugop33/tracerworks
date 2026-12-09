"""Chained specs (spec tracerworks-dev#59, tracerworks-dev#62): spec 2 starts
on spec 1's branch while spec 1's pull request waits in the merge queue.

THE LOSS (30/11): the operator chains specs that build on each other; spec 2
started only once spec 1 was closed, after its whole passage in the merge
queue — an hour and more per link. And when it started earlier, it was by
accident: #2813 started because its blocker #2807, a ticket of #2805, was
closed by #2805's worker before its pull request even opened; the frontier
looks at the blocker's state, never at the merge.

THE CHAIN. The head ticket of a spec is blocked by an issue that belongs to
another spec (its `## Parent`), or by that spec itself: its PARENT
CHANTIER. A blocker whose parent chantier has an OPEN pull request is:

- **chainable** when every ticket of the parent is closed — or closed by
  its pull request, its `Closes` as GitHub reads them —, its pull request
  is ready (no draft), and the parent is not chained itself on a pull
  request not merged, nor held by the queue's lock — one level;
- **not yet resolved** otherwise: the next spec never builds on a base that
  still moves (story 17).

A blocker whose parent spec has no open pull request is read as today —
open, it holds; closed, it frees — unless that spec is still open: in
development, its pull request not opened yet (the accident of #2813), or
merged and not closed yet by `clean` — not yet resolved, for a pass or two.
A ticket whose blockers are of two chainable parents waits: one branch to
start from. Every open ticket of the spec is judged so, not its head alone
(spec tracerworks-dev#75): one chainable parent, whichever ticket names it.

A PULL REQUEST AS A BLOCKER (01/12, #2858 cited the pull request #2855
of the spec #2852) is read as its chantier when it is the open pull request
of a trusted author on a chantier's branch: chainable as a ticket of that
chantier would be, resolved at its merge. Any other pull request keeps
today's rule: open, it holds; merged or closed, it frees.

BEHIND A SWITCH: `[chains] early_start` in the project file, false by
default — today's frontier, unchanged; the merge queue's lock (`queue_lock`)
protects either way. On, `start-next` launches a chainable spec from its
parent's remote branch, writes the chain in the history base (table
`chain`: the spec and its branch, the parent, its pull request, its branch
and head at the launch), and the primer tells the worker. A resume takes its
own branch, as any.

THE LAST TICKET LEFT TO THE PULL REQUEST (07/12, tracerworks-dev#180):
#3122 waited two hours, the whole merge queue of its parent #3118:
#3118's worker closed two tickets itself and left the last, #3121, to its
pull request's `Closes`, closed at the merge only — the parent read in
development all along. 4 of the 30 last workers' pull requests did so. An
open ticket its ready pull request closes now counts as done; tracerworks
closes nothing, the merge does as ever.

What it reads once per pass (`Reader`): the open pull requests and the
issues each closes (one call), each closed blocker's body (one call each),
the chains and the holds of the base. Anything unreadable holds the
ticket: never started on a guess.
"""

from __future__ import annotations

import enum
import json
import sqlite3
from collections.abc import Collection, Iterable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from typing import Any

from tracerworks import merge_queue, queue_lock, store
from tracerworks.frontier import BodyRules, Issue, Wait, parse_issues
from tracerworks.merge_queue import BASE_ERRORS
from tracerworks.process import CommandError, Runner, checked
from tracerworks.settings import Settings


class Link(enum.Enum):
    """What a blocker of another spec is, for the head ticket."""

    TODAY = "today"  # read as today: open, it holds; closed, it frees
    CHAINABLE = "chainable"
    NOT_YET = "not yet"


@dataclass(frozen=True)
class ParentPull:
    """A parent chantier's open pull request; `closes`: the issues of the
    repository it closes, as GitHub reads its `Closes`."""

    number: int
    head: str
    branch: str
    draft: bool = False
    closes: frozenset[int] = frozenset()


@dataclass(frozen=True)
class Chain:
    """A spec started on its parent's branch: the parent spec, its open pull
    request, and the head ticket's blockers it answers."""

    parent: int
    pull: ParentPull
    blockers: frozenset[int]


@dataclass(frozen=True)
class Verdict:
    """For a ticket: held (a blocker not yet resolved, or two parents), or
    free of its other specs' blockers — on a chain, or by today's rule.
    `wait`: what holds it, as the refusal names it (spec
    tracerworks-dev#75); None when unreadable."""

    blocked: bool
    chain: Chain | None = None
    wait: Wait | None = None


def parent_of(blocker: Issue) -> int:
    """The chantier a blocker belongs to: its spec, or itself, a spec."""
    return blocker.parent if blocker.parent is not None else blocker.number


def link(
    blocker: Issue,
    open_issues: Iterable[Issue],
    pull: ParentPull | None,
    chained: bool,
) -> Link:
    """`pull`: the parent chantier's open pull request — None: merged,
    closed, or none; `chained`: the parent is chained itself, or held. A
    parent spec still open without an open pull request is in development
    (#2813 started so on 30/11), or merged and not closed yet: not yet.
    With one, it is in development while one of its tickets is open and
    its pull request does not close it (#3122, 07/12)."""
    parent = parent_of(blocker)
    if pull is None:
        still_open = parent != blocker.number and any(
            issue.number == parent for issue in open_issues
        )
        return Link.NOT_YET if still_open else Link.TODAY
    developing = any(
        issue.parent == parent and issue.number not in pull.closes
        for issue in open_issues
    )
    if developing or pull.draft or chained:
        return Link.NOT_YET
    return Link.CHAINABLE


def verdict(
    spec: int,
    ticket: Issue,
    blockers: Mapping[int, Issue],
    open_issues: Sequence[Issue],
    pulls: Mapping[int, ParentPull],
    chained: Collection[int],
) -> Verdict:
    """`ticket` of `spec`, its blockers read (`blockers`): those of its own
    spec are today's; one of another spec not yet resolved holds it; those
    of ONE chainable parent are its chain."""
    found: dict[int, set[int]] = {}
    for number in ticket.blockers:
        blocker = blockers.get(number)
        if blocker is None:
            continue  # read by nobody: today's rule holds it if it must
        parent = parent_of(blocker)
        if parent == spec:
            continue
        kind = link(blocker, open_issues, pulls.get(parent), parent in chained)
        if kind is Link.NOT_YET:
            return Verdict(True, wait=Wait(ticket.number, number, parent))
        if kind is Link.CHAINABLE:
            found.setdefault(parent, set()).add(number)
    if len(found) > 1:  # one branch to start from
        first, second = sorted(found)[:2]
        return Verdict(True, wait=Wait(ticket.number, None, first, second))
    if not found:
        return Verdict(False)
    parent, numbers = found.popitem()
    return Verdict(False, Chain(parent, pulls[parent], frozenset(numbers)))


# --- what it reads ---------------------------------------------------------------- #

PULL_FIELDS = "number,headRefName,headRefOid,isDraft,author,closingIssuesReferences"


class Reader:
    """The chain relation's world, read once per pass and only when asked:
    the open pull requests by chantier, a closed blocker's body, the
    chantiers chained themselves. Anything unreadable holds the ticket."""

    def __init__(self, run: Runner, settings: Settings, issues: Sequence[Issue]):
        self._run, self._settings = run, settings
        self._open = {issue.number: self._trusted(issue) for issue in issues}
        self._read: dict[int, Issue] = {}
        self._pulls: dict[int, ParentPull] | None = None
        self._chained: frozenset[int] | None = None

    def verdict(self, spec: Issue, ticket: Issue) -> Verdict:
        try:
            blockers = {b: self._issue(b) for b in ticket.blockers}
            pulls = self._open_pulls()
            chained = self._chained_specs(pulls)
        except (
            CommandError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            *BASE_ERRORS,
        ):
            return Verdict(True)
        listed = list(self._open.values())
        return verdict(spec.number, ticket, blockers, listed, pulls, chained)

    def _trusted(self, issue: Issue) -> Issue:
        """A stranger's issue names no parent (#1529): its body is data."""
        if issue.author in self._settings.trusted_logins:
            return issue
        return replace(issue, parent=None)

    def _issue(self, number: int) -> Issue:
        if number in self._open:
            return self._open[number]
        if number not in self._read:
            repo = self._settings.github_repo
            said = checked(
                self._run(["gh", "api", f"repos/{repo}/issues/{number}"]),
                f"gh api issues/{number}",
            )
            item: dict[str, Any] = json.loads(said)
            item["author"] = {"login": (item.get("user") or {}).get("login")}
            rules = BodyRules(
                self._settings.parent_keywords, self._settings.blocker_keywords
            )
            [issue] = parse_issues(json.dumps([item]), rules)
            issue = self._trusted(issue)
            if item.get("pull_request"):
                issue = replace(issue, parent=self._chantier_of_pull(number))
            self._read[number] = issue
        return self._read[number]

    def _chantier_of_pull(self, number: int) -> int | None:
        """The chantier whose open pull request it is (a trusted author, a
        chantier's branch); None: merged, closed, or no chantier's — today's
        rule reads it."""
        found = (s for s, p in self._open_pulls().items() if p.number == number)
        return next(found, None)

    def _open_pulls(self) -> dict[int, ParentPull]:
        """The trusted open pull requests by chantier, from their branch; of
        two for one chantier, the newest."""
        if self._pulls is None:
            settings = self._settings
            listed = merge_queue.GitHub(self._run, settings).open_pulls(PULL_FIELDS)
            found: dict[int, ParentPull] = {}
            for p in sorted(listed, key=lambda p: int(p["number"])):
                login = (p.get("author") or {}).get("login")
                parsed = settings.conventions.parse_branch(str(p["headRefName"]))
                if parsed is None or login not in settings.trusted_logins:
                    continue
                found[parsed[0]] = ParentPull(
                    int(p["number"]),
                    str(p["headRefOid"]),
                    str(p["headRefName"]),
                    bool(p.get("isDraft")),
                    self._closes(p.get("closingIssuesReferences") or []),
                )
            self._pulls = found
        return self._pulls

    def _closes(self, references: Iterable[Mapping[str, Any]]) -> frozenset[int]:
        """The issues of this repository a pull request closes: a `Closes`
        of another repository's issue names another number space."""
        repo = self._settings.github_repo.lower()
        found = set()
        for ref in references:
            where = ref.get("repository")
            if where is not None:
                owner = (where.get("owner") or {}).get("login")
                if f"{owner}/{where.get('name')}".lower() != repo:
                    continue
            found.add(int(ref["number"]))
        return frozenset(found)

    def _chained_specs(self, pulls: Mapping[int, ParentPull]) -> frozenset[int]:
        """The chantiers chained themselves: started on a pull request still
        open, or their own pull request held by the queue's lock."""
        if self._chained is None:
            project = self._settings.github_repo
            open_ = {p.number for p in pulls.values()}
            with closing(store.connect(self._settings.history_db)) as db:
                found = records(db, project)
                held = {hold.pull for hold in queue_lock.holds(db, project)}
            self._chained = frozenset(
                {spec for spec, r in found.items() if r.pull in open_}
                | {spec for spec, p in pulls.items() if p.number in held}
            )
        return self._chained


def read_blocker(run: Runner, settings: Settings, number: int) -> tuple[int, bool]:
    """A blocker absent from the open list, for a chantier in flight (spec
    tracerworks-dev#75): the chantier it belongs to — its trusted parent,
    the chantier of an open pull request on a chantier's branch, else
    itself — and whether it is closed (a pull request merged or closed).
    Raises `CommandError`, `ValueError`… when GitHub cannot say."""
    repo = settings.github_repo
    said = checked(
        run(["gh", "api", f"repos/{repo}/issues/{number}"]), f"gh api issues/{number}"
    )
    item: dict[str, Any] = json.loads(said)
    closed = item["state"] == "closed"
    login = (item.get("user") or {}).get("login")
    trusted = login in settings.trusted_logins
    if item.get("pull_request"):
        if closed or not trusted:
            return number, closed
        ref = checked(
            run(["gh", "api", f"repos/{repo}/pulls/{number}", "--jq", ".head.ref"]),
            f"gh api pulls/{number}",
        ).strip()
        parsed = settings.conventions.parse_branch(ref)
        return (parsed[0] if parsed else number), False
    rules = BodyRules(settings.parent_keywords, settings.blocker_keywords)
    parent = rules.parent(str(item.get("body") or "")) if trusted else None
    return (parent if parent is not None else number), closed


def chainable(
    run: Runner, settings: Settings, issues: Sequence[Issue], spec: int, ticket: int
) -> Chain | None:
    """A chantier in flight set aside for another (spec tracerworks-dev#75):
    the chain its waiting ticket would start on now — its parent chainable
    by the rule of #59 —; None: none, held, or the ticket not open."""
    found = [i for i in issues if i.number == ticket]
    if not found:
        return None
    holder = Issue(spec, "", frozenset(), False, None, ())
    said = Reader(run, settings, issues).verdict(holder, found[0])
    return None if said.blocked else said.chain


# --- the record --------------------------------------------------------------------- #


@dataclass(frozen=True)
class Record:
    """A launch on a parent's branch (table `chain`)."""

    spec: int
    branch: str  # its own branch
    parent: int
    pull: int
    parent_branch: str
    head: str  # the parent's head at the launch
    at: int


def record(
    db: sqlite3.Connection,
    project: str,
    spec: int,
    branch: str,
    chain: Chain,
    now: float,
) -> None:
    db.execute(
        "INSERT INTO chain (project, spec, branch, parent, pull, parent_branch,"
        " head, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            project, spec, branch, chain.parent, chain.pull.number,
            chain.pull.branch, chain.pull.head, int(now),
        ),
    )  # fmt: skip


def records(db: sqlite3.Connection, project: str) -> dict[int, Record]:
    """Each chantier's last launch on a parent's branch."""
    rows = db.execute(
        "SELECT spec, branch, parent, pull, parent_branch, head, at FROM chain"
        " WHERE project = ? ORDER BY at, id",
        (project,),
    ).fetchall()
    return {int(row[0]): Record(*row) for row in rows}
