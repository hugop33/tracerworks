"""The GitHub frontier: which chantier `start-next` may launch (architecture §2.1).

A spec carries the project's READY label; each of its tickets names it in its
body (a `## <parent keyword>` section, or a line `<parent keyword> : #<spec>`)
and lists its blockers (`<blocker keyword> : #a, #b`, or a `- #n` list under a
`## <blocker keyword>` title) — the keywords are the project's, from its
configuration — and native dependencies are read too when they exist. A ticket
is ON THE FRONTIER when it is open, unassigned (an assignee is a claim) and
every blocker is closed. A chantier is eligible when it is ready, has a ticket
on the frontier, and has no worker — not even a stopped one: a stopped
chantier is resumed by an explicit `start <n>`, never behind the operator's
back.

ONLY A TRUSTED LOGIN'S ISSUE COUNTS (#1529). An issue written by anyone else
is neither a spec nor a ticket, and its parent and blocker lines are not
read: a third party can neither add work to a chantier nor reorder it. It
still blocks a trusted ticket that names it, and native dependencies block
whoever made them — the trust rule only holds work back, never lets it
through. The spec's launch label must have been put by the operator.

EVERY TICKET IS JUDGED (spec tracerworks-dev#75). On 01/12, #2859 started
on its free ticket 1/6; its ticket 2/6 waited for a ticket of #2857, a
spec not started — the worker finished 1/6, then rested an hour holding its
session, the one #2857 needed. A spec starts only when none of its open
tickets waits for another chantier: each blocker of another spec is read as
the head's is (today's rule, or the chain's verdict), one of its own spec is
the chantier's sequence and holds nothing. One chainable parent, whichever
ticket names it, is the spec's chain; two, it waits. The refusal names the
ticket and what it waits for (`Wait`).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING

from tracerworks import texts

if TYPE_CHECKING:  # chains reads issues as this module parses them
    from tracerworks.chains import Chain, Verdict

_REF = re.compile(r"#(\d+)")


@dataclass(frozen=True)
class BodyRules:
    """How this project's tickets name their parent and their blockers."""

    parent_keywords: Sequence[str]
    blocker_keywords: Sequence[str]

    def parent(self, body: str) -> int | None:
        """The first `#n` of a `## Parent` section (`## Parent\n\nChantier
        15 — spec #444.`), else of a line that starts `Parent :`. « Parent »
        in a sentence is no parent (11/10, #1190)."""
        words = _words(self.parent_keywords)
        for section in _sections(body, words):
            match = _REF.search(section)
            if match:
                return int(match.group(1))
        match = re.search(
            rf"^[ \t>*_]*(?:{words})[ \t*_]*:[^#\n]{{0,80}}?#(\d+)",
            body,
            re.MULTILINE,
        )
        return int(match.group(1)) if match else None

    def blockers(self, body: str) -> tuple[int, ...]:
        """Every `<keyword> : #a, #b` line, and every list item (`- #n`)
        under a `## <keyword>` title — `to-tickets` wrote that form (12/10,
        22/10). Prose under the title is not read: a reference there may be
        only context."""
        words = _words(self.blocker_keywords)
        lines = re.findall(rf"(?:{words})\s*:\s*([^\n]*)", body, re.IGNORECASE)
        lines += [
            item
            for section in _sections(body, words)
            for item in _LIST_ITEM.findall(section)
        ]
        found = (int(n) for line in lines for n in _REF.findall(line))
        return tuple(dict.fromkeys(found))


_HEADING = re.compile(r"^#{1,6}[ \t]", re.MULTILINE)
#: A list item's leading references (`- #1651, #1652 (la langue…)`): a `#n`
#: further in its text is context (#1655 cited « le module de #1650 »).
_LIST_ITEM = re.compile(
    r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+(?:\[[ xX]\][ \t]+)?((?:#\d+[ \t,;&]*)+)",
    re.MULTILINE,
)


def _words(keywords: Sequence[str]) -> str:
    return "|".join(re.escape(k) for k in keywords)


def _sections(body: str, words: str) -> list[str]:
    """The text under each `#…# <keyword>` title, up to the next title."""
    title = re.compile(
        rf"^#{{1,6}}[ \t]+(?:{words})[ \t]*:?[ \t]*$", re.MULTILINE | re.IGNORECASE
    )
    sections = []
    for match in title.finditer(body):
        rest = body[match.end() :]
        end = _HEADING.search(rest)
        sections.append(rest[: end.start()] if end else rest)
    return sections


@dataclass(frozen=True)
class Issue:
    number: int
    title: str
    labels: frozenset[str]
    assigned: bool
    parent: int | None
    blockers: tuple[int, ...]
    body: str = ""
    created_at: int | None = None  # epoch seconds, when the list asked for it
    author: str | None = None  # its author's login, when the list asked for it


def parse_issues(payload: str, rules: BodyRules) -> list[Issue]:
    """`gh issue list --json number,title,body,labels,assignees` → issues."""
    issues = []
    for item in json.loads(payload):
        body = str(item.get("body") or "")
        issues.append(
            Issue(
                number=int(item["number"]),
                title=str(item["title"]),
                labels=frozenset(label["name"] for label in item.get("labels", [])),
                assigned=bool(item.get("assignees")),
                parent=rules.parent(body),
                blockers=rules.blockers(body),
                body=body,
                created_at=_epoch(item.get("createdAt")),
                author=_login(item.get("author")),
            )
        )
    return issues


def _login(author: object) -> str | None:
    login = author.get("login") if isinstance(author, dict) else None
    return login if isinstance(login, str) and login else None


def _epoch(value: object) -> int | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


@dataclass(frozen=True)
class Wait:
    """A ticket of a spec held by another chantier (spec tracerworks-dev#75):
    the ticket, its blocker (None: one GitHub cannot say), the chantier that
    blocker belongs to (None: unknown) — and, held by two chainable parents,
    the second one."""

    ticket: int
    blocker: int | None
    spec: int | None
    other: int | None = None

    def says(self, n: int) -> str:
        if self.other is not None:
            return texts.TWO_PARENTS.format(n=n, spec=self.spec, other=self.other)
        if self.blocker is None:
            return texts.TICKET_UNREADABLE.format(n=n, ticket=self.ticket)
        if self.spec is None or self.spec == self.blocker:
            return texts.TICKET_WAITS_FOR.format(
                n=n, ticket=self.ticket, blocker=self.blocker
            )
        return texts.TICKET_WAITS.format(
            n=n, ticket=self.ticket, blocker=self.blocker, spec=self.spec
        )


def chantier_of(issue: Issue, trusted: Callable[[Issue], bool]) -> int | None:
    """The chantier an issue belongs to: its spec, or itself — a stranger's
    names none (#1529)."""
    if not trusted(issue):
        return None
    return issue.parent if issue.parent is not None else issue.number


def waits_of(
    spec: int,
    tickets: Iterable[Issue],
    listed: Mapping[int, Issue],
    trusted: Callable[[Issue], bool],
    elsewhere: Mapping[int, int] | None = None,
) -> Wait | None:
    """The first ticket of `spec` that waits for another chantier, as the
    open list says — no call to GitHub: a blocker open in it (`listed`) that
    is not of this spec, or one `elsewhere` gives a chantier to (an open pull
    request of a chantier, a closed ticket of a spec still open)."""
    for ticket in sorted(tickets, key=lambda i: i.number):
        for number in ticket.blockers:
            issue = listed.get(number)
            if issue is not None:
                owner = chantier_of(issue, trusted)
                if owner != spec:
                    return Wait(ticket.number, number, owner)
            elif elsewhere and elsewhere.get(number, spec) != spec:
                return Wait(ticket.number, number, elsewhere[number])
    return None


def in_flight_wait(
    spec: int,
    tickets: Iterable[Issue],
    listed: Mapping[int, Issue],
    trusted: Callable[[Issue], bool],
    unlisted: Callable[[int], tuple[int, bool]],
) -> Wait | None:
    """A chantier in flight whose remaining work all waits (spec
    tracerworks-dev#75, rule 2): None as soon as one open ticket is free;
    else the first that waits for another chantier NOT MERGED — a blocker of
    it open, or closed while its chantier is still open (a closed ticket is
    not merged code). A blocker of `spec` is its own sequence: it holds the
    ticket, waits for nobody. `unlisted(b)`: a blocker absent from the list,
    its chantier and whether it is closed — raising when GitHub cannot say."""
    found: Wait | None = None
    for ticket in sorted(tickets, key=lambda i: i.number):
        held = False
        for number in ticket.blockers:
            issue = listed.get(number)
            if issue is not None:
                owner = chantier_of(issue, trusted)
                closed = False
            else:
                owner, closed = unlisted(number)
            if closed and (owner == spec or owner not in listed):
                continue  # done: its own sequence, or its chantier closed
            held = True
            if owner != spec and found is None:
                found = Wait(ticket.number, number, owner or number)
        if not held:
            return None
    return found


@dataclass(frozen=True)
class Candidate:
    spec: Issue
    head: Issue  # the ticket the worker will take first
    #: started on its parent's branch (spec tracerworks-dev#59); None: the base
    chain: Chain | None = None


@dataclass(frozen=True)
class Queue:
    """Which specs `start-next` may take, and in which order.

    A spec written in advance is not a request to build it: it enters the
    queue only when it carries EVERY required label (the project's « ready »
    and « to launch »). Among those, the ones carrying the priority label go
    first, then the oldest (lowest number).
    """

    required: frozenset[str]
    priority: str

    def admits(self, issue: Issue) -> bool:
        return self.required <= issue.labels

    def rank(self, issue: Issue) -> tuple[bool, int]:
        return (self.priority not in issue.labels, issue.number)


def head_of(
    tickets: Iterable[Issue],
    open_numbers: set[int],
    blocked_elsewhere: Callable[[int, list[int]], bool],
) -> Issue | None:
    """The first open ticket on the frontier: unassigned, every blocker closed."""
    found = free_ticket(tickets, open_numbers, blocked_elsewhere)
    return found[0] if found is not None else None


def free_ticket(
    tickets: Iterable[Issue],
    open_numbers: set[int],
    blocked_elsewhere: Callable[[int, list[int]], bool],
    chained: Callable[[Issue], Verdict] | None = None,
) -> tuple[Issue, Chain | None] | None:
    """The first open ticket on the frontier, and its chain. `chained`
    (spec tracerworks-dev#59): the verdict on its blockers of other specs —
    held, or the blockers its chain answers; the others as today."""
    for ticket in sorted(tickets, key=lambda i: i.number):
        if ticket.assigned:
            continue
        verdict = chained(ticket) if chained is not None else None
        if verdict is not None and verdict.blocked:
            continue
        chain = verdict.chain if verdict is not None else None
        answered = chain.blockers if chain is not None else frozenset()
        rest = [b for b in ticket.blockers if b not in answered]
        if any(b in open_numbers for b in rest):
            continue
        unlisted = [b for b in rest if b not in open_numbers]
        if blocked_elsewhere(ticket.number, unlisted):
            continue
        return ticket, chain
    return None


def _rest_waits(
    spec: int,
    tickets: Iterable[Issue],
    listed: Mapping[int, Issue],
    trusted: Callable[[Issue], bool],
    unlisted_open: Callable[[int, list[int]], bool],
    chained: Callable[[Issue], Verdict] | None,
) -> tuple[Wait | None, list[Chain]]:
    """The spec's other open tickets (spec tracerworks-dev#75): the first
    that waits for another chantier, else the chains their verdicts give. A
    blocker of this spec is the chantier's sequence: the head chose it."""
    found: list[Chain] = []
    for ticket in sorted(tickets, key=lambda i: i.number):
        verdict = chained(ticket) if chained is not None else None
        if verdict is not None and verdict.blocked:
            return verdict.wait or Wait(ticket.number, None, None), []
        chain = verdict.chain if verdict is not None else None
        if chain is not None:
            found.append(chain)
        answered = chain.blockers if chain is not None else frozenset()
        unlisted = []
        for number in ticket.blockers:
            if number in answered:
                continue
            issue = listed.get(number)
            if issue is None:
                unlisted.append(number)
            elif (owner := chantier_of(issue, trusted)) != spec:
                return Wait(ticket.number, number, owner), []
        for number in unlisted:
            if unlisted_open(ticket.number, [number]):
                return Wait(ticket.number, number, None), []
    return None, found


def _one_chain(
    chains: Iterable[Chain | None], ticket: int
) -> tuple[Chain | None, Wait | None]:
    """The spec's chain: its tickets' chainable parents, ONE — two, it waits."""
    by_parent: dict[int, list[Chain]] = {}
    for chain in chains:
        if chain is not None:
            by_parent.setdefault(chain.parent, []).append(chain)
    if not by_parent:
        return None, None
    if len(by_parent) > 1:
        first, second = sorted(by_parent)[:2]
        return None, Wait(ticket, None, first, second)
    [same] = by_parent.values()
    answered = frozenset(b for chain in same for b in chain.blockers)
    return replace(same[0], blockers=answered), None


def choose(
    open_issues: Iterable[Issue],
    queue: Queue,
    has_worker: Callable[[int], str | None],
    blocked_elsewhere: Callable[[int, list[int]], bool],
    trusted: Callable[[Issue], bool] = lambda issue: True,
    launched: Callable[[Issue], str | None] = lambda spec: None,
    chained: Callable[[Issue, Issue], Verdict] | None = None,
    unlisted_open: Callable[[int, list[int]], bool] | None = None,
) -> tuple[Candidate | None, list[str]]:
    """The first eligible chantier of the queue, its head ticket, and why
    others were skipped.

    `has_worker(n)` names the worker a chantier already has (None if none);
    `blocked_elsewhere(t, unlisted)` asks GitHub what the open list cannot say
    — native dependencies, and the state of blockers absent from the list —
    only for a ticket the text says is free: a few calls per candidate, not
    per issue.

    `trusted(issue)`: whether its author is a trusted login (#1529);
    `launched(spec)`: why its launch label does not count (None: put by the
    operator) — asked for the first spec otherwise eligible only;
    `chained(spec, ticket)`: the chain relation (spec tracerworks-dev#59),
    None: today's frontier;
    `unlisted_open(t, [b])`: whether a blocker absent from the list is not
    closed, for the spec's other tickets (spec tracerworks-dev#75) — their
    native dependencies are the chantier's own sequence, not asked; None:
    `blocked_elsewhere` answers.
    """
    issues = list(open_issues)
    listed = {i.number: i for i in issues}  # any author's: it holds back
    open_numbers = set(listed)
    still_open = unlisted_open or blocked_elsewhere
    children: dict[int, list[Issue]] = {}
    for issue in issues:
        if issue.parent is not None and trusted(issue):
            children.setdefault(issue.parent, []).append(issue)
    skipped: list[str] = []
    for spec in sorted(issues, key=queue.rank):
        if not queue.admits(spec):
            continue
        if not trusted(spec):
            why = texts.FOREIGN_AUTHOR.format(login=spec.author or "?")
            skipped.append(texts.SKIPPED_SPEC.format(n=spec.number, why=why))
            continue
        if spec.number not in children:
            continue
        worker = has_worker(spec.number)
        if worker is not None:
            skipped.append(texts.SKIPPED_SPEC.format(n=spec.number, why=worker))
            continue
        tickets = children[spec.number]
        verdict_of = partial(chained, spec) if chained is not None else None
        found = free_ticket(tickets, open_numbers, blocked_elsewhere, verdict_of)
        if found is None:
            wait = waits_of(spec.number, tickets, listed, trusted)
            if wait is None and verdict_of is not None:
                # the verdicts `free_ticket` asked already: read once (`Reader`)
                judged = (t for t in tickets if not t.assigned)
                wait = next((v.wait for t in judged if (v := verdict_of(t)).wait), None)
            skipped.append(
                wait.says(spec.number)
                if wait is not None
                else texts.NO_FREE_TICKET.format(n=spec.number)
            )
            continue
        head, chain = found
        rest = [t for t in tickets if t.number != head.number]
        wait, more = _rest_waits(
            spec.number, rest, listed, trusted, still_open, verdict_of
        )
        if wait is None:
            chain, wait = _one_chain([chain, *more], head.number)
        if wait is not None:
            skipped.append(wait.says(spec.number))
            continue
        refused = launched(spec)
        if refused is not None:
            skipped.append(texts.SKIPPED_SPEC.format(n=spec.number, why=refused))
            continue
        return Candidate(spec, head, chain), skipped
    return None, skipped
