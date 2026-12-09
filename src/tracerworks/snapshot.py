"""The factory snapshot: everything the dashboard shows, as one JSON structure (#806).

Built from the same readings as `status` and `start-next` — tmux, git, `gh` —
at each call, nothing stored. All the logic of the dashboard lives here; the
page only draws what this returns.

A value GitHub could not give is `null`, never an empty list: « no ticket »
and « could not read the tickets » must not look alike. `github.issues` says
whether the open-issue list was read at all.

The ticket a worker is on is DECLARED when one open ticket of its chantier
carries the project's progress label; otherwise it is DEDUCED — the head of
the frontier, by the rule `start-next` follows (`frontier.head_of`).
"""

from __future__ import annotations

import dataclasses
import functools
import re
import sqlite3
import time
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

from tracerworks import (
    chains,
    chantier_state,
    installs,
    level,
    low_memory,
    machine_red,
    merge_queue,
    order,
    prod,
    store,
    texts,
)
from tracerworks.build_cache import BuildCache, Closed, ClosedKept
from tracerworks.cleanup import merged_pull_request
from tracerworks.control import Memo, build_control
from tracerworks.conventions import Scopes
from tracerworks.disk import filesystem
from tracerworks.frontier import (
    BodyRules,
    Issue,
    Queue,
    Wait,
    head_of,
    in_flight_wait,
    parse_issues,
    waits_of,
)
from tracerworks.git import pushed_tickets
from tracerworks.github import (
    CLOSED_LIMIT,
    OPEN_FIELDS,
    closed_issues_payload,
    is_blocked,
    last_comment,
)
from tracerworks.github import open_issues_payload as read_open_issues
from tracerworks.guards import (
    Admission,
    Reading,
    admission,
    next_chantier,
    no_candidate,
    read_machine,
)
from tracerworks.history import build_delivered, merged_item
from tracerworks.look import color_of, short_of
from tracerworks.machine import Machine
from tracerworks.measures import red_runs
from tracerworks.natures import NATURES, Nature
from tracerworks.observe import (
    HALTED,
    Worker,
    WorkerState,
    available_memory_mb,
    observe_workers,
)
from tracerworks.parking import Parked, readable_parked, resumes_exhausted, run_attempt
from tracerworks.process import CommandError, Runner
from tracerworks.quotas import (
    Fetch,
    actions_cache,
    actions_quota,
    claude_quota,
    fetch_billing,
    included_minutes,
)
from tracerworks.reaper_log import last_pass
from tracerworks.relauncher import next_pass
from tracerworks.report import describe_saved, parked_of
from tracerworks.runtime.tmux import Tmux
from tracerworks.runtime.tmux_worktree import TmuxWorktreeRuntime
from tracerworks.settings import Settings, Waits
from tracerworks.state_file import State, machine_tuned, tuned
from tracerworks.trends import Slope, month_bounds, projection, slope_said, slopes
from tracerworks.usage import chantier_usage

#: How much of a spec or ticket the side panel shows, at most.
EXCERPT_CHARS = 1500  # a Problem statement and the start of the Solution


def excerpt(body: str) -> str:
    """The start of an issue, AS WRITTEN — no model, no rendering: free,
    instant, faithful. A long body is cut at its last paragraph break within
    `EXCERPT_CHARS` if one falls in its last two thirds, else its last line
    break, else its last space — without a heading left dangling at the end."""
    text = body.strip()
    if len(text) <= EXCERPT_CHARS:
        return text
    head = text[:EXCERPT_CHARS]
    for mark in ("\n\n", "\n", " "):
        at = head.rfind(mark)
        if at > EXCERPT_CHARS // 3:
            head = head[:at]
            break
    lines = head.rstrip().split("\n")
    while len(lines) > 1 and (
        not lines[-1].strip() or lines[-1].lstrip().startswith("#")
    ):
        lines.pop()
    return "\n".join(lines).rstrip()


#: What the dashboard calls each state (derived, never stored). A worker at
#: rest (WAITING) is told apart by `_at_rest` (#830): « blocked » only when it
#: asked the operator (needs-human), else « ci » (its CI underway), « done » (its pull
#: request merged) or « idle ».
SHOWN_STATE = {
    WorkerState.WORKING: "active",
    WorkerState.WAITING: "idle",
    WorkerState.ASKING: "asking",  # on a permission prompt (#984)
    WorkerState.STOPPED: "stopped",
    WorkerState.DEAD: "dead",
}
CI_UNDERWAY = ("running", "queued")


def build_snapshot(
    runner: Runner,
    settings: Settings,
    tmux: Tmux,
    state: State,
    now: float,
    transcripts: Path,
    memo: Memo | None = None,
    billing: Fetch | None = None,
    cpu: tuple[float, float] | None = None,
    *,
    seen: tuple[list[Worker], bool] | None = None,
    elsewhere: tuple[order.Held, ...] = (),
    reading: Reading | None = None,
    machine: bool = True,
    closed_kept: ClosedKept | None = None,
    titles_kept: dict[int, str] | None = None,
) -> dict[str, Any]:
    """Everything the dashboard shows of a project — and, `machine`, of
    its machine. On a machine of several projects (spec tracerworks-dev#3,
    `build_machine_snapshot`): its workers as read already (`seen`, and
    whether its sessions were readable), the other projects' chantiers
    counted in its order, the machine's guards as read once. `memo`,
    `closed_kept` and `titles_kept`: what serve keeps of it from one build
    to the next (`build_cache`).

    `state`: the state file as `in_force` read it; the project's settings
    in force are laid here, once, for every part of the snapshot (spec
    tracerworks-dev#123) — as `start-next` and `clean` read them."""
    settings = tuned(settings, state)
    repo = settings.github_repo
    rules = BodyRules(settings.parent_keywords, settings.blocker_keywords)
    spec_of_branch = _spec_of_branch(settings)
    # The GitHub reads are slow (the closed list alone takes seconds): issues,
    # CI and history side by side, while tmux and git are asked here.
    with ThreadPoolExecutor(max_workers=4) as pool:
        reading_issues = pool.submit(
            _issues, runner, repo, rules, closed_kept or ClosedKept(), now
        )
        reading_control = pool.submit(
            build_control,
            runner,
            repo,
            settings.conventions,
            settings.runner_name,
            memo,
            now,
        )
        reading_delivered = pool.submit(
            build_delivered,
            runner,
            repo,
            settings.deploy_workflow,
            spec_of_branch,
        )
        workers, sessions_readable = seen or observed(runner, settings, tmux)
        parked, _ = readable_parked(settings)
        recorded, room = _order_of(
            settings, state, (workers, sessions_readable), parked, now, elsewhere,
            not machine,
        )  # fmt: skip
        admitting = pool.submit(
            _admission, runner, settings, tmux, state, room, now, reading
        )
        delivered = reading_delivered.result()
        open_issues, closed = reading_issues.result()
        control = reading_control.result()
    pulls = {p["branch"]: p for p in control["pull_requests"] or []}
    conflicting = {p["number"] for p in pulls.values() if p.get("conflicting")}
    exhausted = _exhausted(pulls.values(), parked, now)
    queue = merge_queue.readable_view(settings)
    moving = chantier_state.queue_states(queue)
    shown_workers = _shown_workers(
        workers,
        sessions_readable,
        parked,
        recorded,
        moving,
        conflicting,
        exhausted,
        lambda w: _worker(
            runner, settings, open_issues, closed, pulls, w, transcripts, parked
        ),
        chantier_state.held_states(queue),
        _chained(settings),
    )
    _keep_titles(shown_workers, titles_kept)
    said = {w["spec"]: w["phase_text"] for w in shown_workers}
    listed_open = control["pull_requests"]
    control = _shown_control(settings, control, workers, parked, now, exhausted, queue)
    shown = {
        "generated_at": now,
        "repo": repo,
        "max_workers": state.max_workers,
        "sessions_readable": sessions_readable,
        "github": {
            "issues": "unknown" if open_issues is None else "ok",
            "closed": "unknown" if closed is None else "ok",
        },
        # the labels a column or a tab already says, never repeated on a row
        # (spec tracerworks-dev#130): the project file's, not the app's
        "said_labels": said_labels(settings),
        "ci_modes": list(settings.carried_labels),
        "vps": _vps(runner, settings, state, now, billing or fetch_billing, cpu)
        if machine
        else None,
        "workers": shown_workers,
        **order.view_json(recorded, said),
        # the merge queue (#1714), from the history base; None: unreadable
        "merge_queue": merge_queue.as_json(queue),
        # the machine's reds re-run of the last hours, requested or re-run as
        # GitHub shows them (#1792, #1919); None: the history base unreadable
        "machine_reruns": _machine_reruns(runner, settings, now),
        **_columns(
            runner,
            settings,
            state,
            workers,
            open_issues,
            closed,
            listed_open,
            recorded,
            admitting.result(),
        ),
        # the queue paused from the Settings tab (#2192): said at the top
        "queue_paused": state.queue_paused,
        "control": control,
        # how long a red nobody holds waits before the banner says it (#2057)
        "red_unowned_minutes": settings.waits.red_unowned_minutes,
        # the memory low for long (#2096): since when, the largest processes
        # now; None while not low, or unknown — the banner says it past this
        "low_memory": _low_memory(settings, now) if machine else None,
        "low_memory_minutes": settings.waits.low_memory_minutes,
        "delivered": _in_prod(
            settings,
            _merged_by_the_queue(delivered, queue, listed_open, spec_of_branch),
        ),
    }
    if machine:
        return shown
    return {k: v for k, v in shown.items() if k not in SAID_ONCE}


def ci_mode_of(
    labels: Iterable[str] | None, carried: Sequence[str]
) -> dict[str, str] | None:
    """A chantier's CI mode, as its card says it (spec tracerworks-dev#147): the
    first of the project's carried labels on its spec (`source` « label »), or
    without one the first carried label, the project's default (`source`
    « default » — say `ci-hybrid` for a project whose CI runs hybrid unlabelled).
    None for a project that carries no label, or a spec not read."""
    if not carried or labels is None:
        return None
    on_spec = [label for label in carried if label in set(labels)]
    if on_spec:
        return {"label": on_spec[0], "source": "label"}
    return {"label": carried[0], "source": "default"}


def said_labels(settings: Settings) -> list[str]:
    """The labels an issue's place already says: its nature (its tab, its
    column) and the ready label (the queue) — from the project file."""
    natures = (getattr(settings.natures, n) for n in NATURES)
    return sorted({*natures, settings.ready_label})


def _keep_titles(
    shown_workers: list[dict[str, Any]], kept: dict[int, str] | None
) -> None:
    """A card whose spec is no longer open keeps the title it had a build
    ago (#142: the queue's merge closes the spec while the worker waits for
    its cleaning); « (title unknown) » only for a chantier never seen with
    one. `kept`, serve's, learns each title read."""
    if kept is None:
        return
    for w in shown_workers:
        if w.get("title"):
            kept[w["spec"]] = w["title"]
        elif w["spec"] in kept:
            w["title"] = kept[w["spec"]]


#: What a machine of several projects says once, not in each project's part.
SAID_ONCE = frozenset(
    {"generated_at", "max_workers", "vps", "queue_paused", "low_memory"}
)


def observed(
    runner: Runner, settings: Settings, tmux: Tmux
) -> tuple[list[Worker], bool]:
    """A project's workers, and whether its sessions were readable."""
    try:
        return observe_workers(runner, settings, tmux), True
    except CommandError:
        return observe_workers(runner, settings, tmux, known_windows=[]), False


def _in_force(served: Machine, state: State) -> Machine:
    """Each project's settings in force (spec tracerworks-dev#123): the
    machine's limit and memory waits as the state file sets them too."""
    return replace(served, projects=tuple(tuned(p, state) for p in served.projects))


def build_machine_snapshot(
    runner: Runner,
    served: Machine,
    state: State,
    now: float,
    transcripts: Path,
    caches: dict[str, BuildCache] | None = None,
    billing: Fetch | None = None,
    cpu: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """A machine of several projects (spec tracerworks-dev#3): `machine`,
    said once — its VPS, memory, Claude quota, each owner account's Actions
    minutes read once, its limits —, and `projects`, each with its slug and
    its repository, its chantiers counted against the others', what serve
    keeps of it its own (`caches`, by slug: tracerworks-dev#116)."""
    # the machine's block: the machine's values, never its first project's own
    shared = machine_tuned(served.shared, state)
    served = _in_force(served, state)
    caches = {} if caches is None else caches
    tmuxes, seen, others, in_flight, sessions = _machine_order(
        runner, served.projects, state, now
    )
    reading = read_machine(runner, served.projects)
    projects = [
        {
            "slug": project.slug,
            # its colour and trigram, resolved (spec tracerworks-dev#157)
            "look": {"color": color_of(project), "short": short_of(project)},
            **build_snapshot(
                runner, project, tmuxes[project.slug], state, now, transcripts,
                mine.memo, billing, cpu,
                seen=seen[project.slug],
                elsewhere=others[project.slug],
                reading=reading,
                machine=False,
                closed_kept=mine.closed,
                titles_kept=mine.titles,
            ),
        }
        for project in served.projects
        for mine in [caches.setdefault(project.slug, BuildCache())]
    ]  # fmt: skip
    return {
        "generated_at": now,
        "machine": {
            "max_workers": state.max_workers,
            # the sessions held, every project's (its order's « in dev »)
            "sessions": sessions,
            "in_flight": in_flight,
            "in_flight_limit": shared.in_flight,
            "queue_paused": state.queue_paused,
            "vps": _vps(
                runner, shared, state, now, billing or fetch_billing, cpu,
                owners=_owners(served),
            ),
            "low_memory": _low_memory(shared, now, served.scopes),
            "low_memory_minutes": shared.waits.low_memory_minutes,
            "next_at": next_pass(runner, shared.relauncher_timer),
        },
        "projects": projects,
    }  # fmt: skip


def _shown_control(
    settings: Settings,
    control: dict[str, Any],
    workers: Sequence[Worker],
    parked: Mapping[int, Parked],
    now: float,
    exhausted: Any,
    queue: Any,
) -> dict[str, Any]:
    """The Contrôle post as shown: each open pull request with its red's
    holder and its reds; none the queue merged."""
    listed_open = control["pull_requests"]
    if not listed_open:
        return control
    reruns, reds = _red_history(settings)
    return {
        **control,
        "pull_requests": [
            {
                **p,
                **_red_hold(p, workers, parked, reruns, now, settings.waits, exhausted),
                # its CI runs ended red, every commit, every attempt (#2058)
                "reds": reds.get(p["branch"], 0),
            }
            for p in listed_open
            # merged by the queue: no longer open, worker or not (spec
            # tracerworks-dev#88)
            if queue is None or p["number"] not in queue.merged
        ],
    }


def quick_part(
    runner: Runner,
    settings: Settings,
    tmux: Tmux,
    part: Mapping[str, Any],
    cache: BuildCache,
    now: float,
) -> tuple[dict[str, Any], bool]:
    """The quick pass of a project (spec tracerworks-dev#117, slice 5): its
    open pull requests and their checks, its active runs and their jobs, its
    runners — `build_control`, a few `gh` — laid on its part of the last
    full snapshot, the rest kept. True: a pull request shown open before is
    no longer (merged, closed) — the full pass is wanted."""
    control = build_control(
        runner,
        settings.github_repo,
        settings.conventions,
        settings.runner_name,
        cache.memo,
        now,
    )
    workers, _ = observed(runner, settings, tmux)
    parked, _ = readable_parked(settings)
    exhausted = _exhausted(control["pull_requests"] or [], parked, now)
    queue = merge_queue.readable_view(settings)
    shown = _shown_control(settings, control, workers, parked, now, exhausted, queue)
    before = {
        p["number"] for p in (part.get("control") or {}).get("pull_requests") or []
    }
    listed = shown["pull_requests"]
    gone = listed is not None and bool(before - {p["number"] for p in listed})
    new = _new_specs(runner, settings, part, workers, cache, now)
    return {**part, "control": shown, **({"new_specs": new} if new else {})}, gone


#: A chantier's spec, as its card says it (spec tracerworks-dev#165): read, not
#: read yet, or GitHub did not answer — that one tried again after `RETRY_SPEC`.
READ, PENDING, FAILED = "read", "pending", "failed"
RETRY_SPEC = 60.0


def _new_specs(
    runner: Runner,
    settings: Settings,
    part: Mapping[str, Any],
    workers: Sequence[Worker],
    cache: BuildCache,
    now: float,
) -> list[dict[str, Any]]:
    """The specs of the workers the last full snapshot does not show, or whose
    issues it could not read, with
    their tickets: the open issues read once for all of them, only when one is
    missing — those read before are kept until the next full pass."""
    known = {w["spec"]: w for w in part.get("workers") or []}
    specs = {s["number"]: s for s in part.get("new_specs") or []}

    def missing(spec: int) -> bool:
        if spec in specs:
            last = specs[spec]
            failed: bool = last["spec_read"] == FAILED
            return failed and now - float(last["at"]) >= RETRY_SPEC
        return spec not in known or known[spec].get("spec_read") == FAILED

    wanted = [w.spec for w in workers if missing(w.spec)]
    if wanted:
        rules = BodyRules(settings.parent_keywords, settings.blocker_keywords)
        opened, closed = _issues(runner, settings.github_repo, rules, cache.closed, now)
        for spec in wanted:
            specs[spec] = _new_spec(
                runner, settings, spec, opened, closed, cache.titles, now
            )
    return list(specs.values())


def _new_spec(
    runner: Runner,
    settings: Settings,
    number: int,
    opened: list[Issue] | None,
    closed: Closed | None,
    titles: dict[int, str],
    now: float,
) -> dict[str, Any]:
    if opened is None:
        return {"number": number, "spec_read": FAILED, "at": now}
    spec = next((i for i in opened if i.number == number), None)
    if spec:
        titles[number] = spec.title  # kept once its merge closes it (#142)
    tickets = [i for i in opened if i.parent == number]
    current, declared = _current(
        runner, settings.github_repo, settings, opened, tickets
    )
    return {
        "number": number,
        "spec_read": READ,
        "at": now,
        "title": titles.get(number),
        "excerpt": excerpt(spec.body) if spec else None,
        "labels": sorted(spec.labels) if spec else None,
        "current_ticket": _current_json(current, declared),
        **_tickets(tickets, closed, number, current),
    }


def queue_columns(
    runner: Runner,
    projects: Sequence[Settings],
    slug: str,
    part: Mapping[str, Any],
    state: State,
    now: float,
    cache: BuildCache,
) -> dict[str, Any] | None:
    """QUEUE and Waiting on GitHub of a project, its open issues read now
    (spec tracerworks-dev#176), built as the full pass builds them: the
    machine's order (`projects`, all it shows), the last pull requests
    read, the closed tickets as the open list tells them. None: GitHub did
    not give the issues."""
    projects = [tuned(p, state) for p in projects]
    settings = next(p for p in projects if p.slug == slug)
    rules = BodyRules(settings.parent_keywords, settings.blocker_keywords)
    opened = _open_issues(runner, settings.github_repo, rules)
    if opened is None:
        return None
    several = len(projects) > 1
    tmuxes, seen, others, _, _ = _machine_order(runner, projects, state, now)
    parked, _ = readable_parked(settings)
    recorded, room = _order_of(
        settings, state, seen[slug], parked, now, others[slug], several
    )
    reading = read_machine(runner, projects) if several else None
    admitted = _admission(runner, settings, tmuxes[slug], state, room, now, reading)
    pulls = (part.get("control") or {}).get("pull_requests")
    workers, _ = seen[slug]
    return _columns(
        runner, settings, state, workers, opened, cache.closed.now(opened), pulls,
        recorded, admitted,
    )  # fmt: skip


def part_of(snapshot: Mapping[str, Any], slug: str) -> Mapping[str, Any]:
    """A project's part of a snapshot, a project's or a machine's."""
    parts = snapshot.get("projects")
    if not isinstance(parts, list):
        return snapshot
    return next((p for p in parts if p.get("slug") == slug), {})


def with_columns(
    snapshot: dict[str, Any], slug: str, columns: Mapping[str, Any]
) -> dict[str, Any]:
    """`snapshot` with `queue_columns` laid on its project; itself when it
    shows the same queue already."""
    part = part_of(snapshot, slug)
    if _queue_shown(part) == _queue_shown(columns):
        return snapshot
    github = {**(part.get("github") or {}), "issues": "ok"}
    fresh = {**part, **columns, "github": github}
    if part is snapshot:
        return fresh
    parts = [fresh if p is part else p for p in snapshot["projects"]]
    return {**snapshot, "projects": parts}


def _queue_shown(part: Mapping[str, Any]) -> tuple[Any, Any]:
    queue = part.get("queue")
    rows = None if queue is None else [(s["number"], s.get("labels")) for s in queue]
    return part.get("labelled"), rows


def unread_specs(reading: Mapping[str, Any]) -> set[tuple[str, int]]:
    """The chantiers (project, spec) a local reading shows without their spec
    read yet, a project's or a machine's: `serve` starts the quick pass for
    them."""
    return {
        (part.get("slug", ""), w["spec"])
        for part in reading.get("projects") or [reading]
        for w in part["workers"]
        if w.get("spec_read") == PENDING
    }


def quick_snapshot(
    runner: Runner,
    projects: Sequence[Settings],
    last: Mapping[str, Any],
    caches: dict[str, BuildCache],
    now: float,
) -> tuple[dict[str, Any], bool]:
    """The quick pass over the last full snapshot, a project's or a
    machine's (`projects`): each project's Contrôle read again, the rest
    kept — `generated_at` the full pass's, so the local reading still lays
    over it. True: a full pass is wanted."""

    def quick(
        settings: Settings, part: Mapping[str, Any]
    ) -> tuple[dict[str, Any], bool]:
        cache = caches.setdefault(settings.slug, BuildCache())
        tmux = Tmux(runner, settings.tmux_session, settings.tmux_socket)
        return quick_part(runner, settings, tmux, part, cache, now)

    parts = last.get("projects")
    if not isinstance(parts, list):
        return quick(projects[0], last)
    by_slug = {p.slug: p for p in projects}
    fresh = [
        quick(by_slug[part["slug"]], part)
        if part.get("slug") in by_slug
        else (part, False)
        for part in parts
    ]
    return {**last, "projects": [f for f, _ in fresh]}, any(w for _, w in fresh)


#: A project's workers as read, and whether its sessions were readable.
Seen = tuple[list[Worker], bool]


class MachineOrder(NamedTuple):
    """Each project's tmux and workers, by slug, the chantiers of the others
    each counts in its order, and the machine's in flight and sessions held."""

    tmuxes: dict[str, Tmux]
    seen: dict[str, Seen]
    others: dict[str, tuple[order.Held, ...]]
    in_flight: int
    sessions: int


def _machine_order(
    runner: Runner, projects: Sequence[Settings], state: State, now: float
) -> MachineOrder:
    """The machine's order, read once for every project."""
    tmuxes = {p.slug: Tmux(runner, p.tmux_session, p.tmux_socket) for p in projects}
    seen = {p.slug: observed(runner, p, tmuxes[p.slug]) for p in projects}
    held = {p.slug: _held(p, state, seen[p.slug], now) for p in projects}
    others = dict(zip(held, order.elsewhere(list(held.values())), strict=True))
    in_flight = sum(len(hs) for hs in held.values())
    sessions = sum(h.role is order.Role.DEVELOPMENT for hs in held.values() for h in hs)
    return MachineOrder(tmuxes, seen, others, in_flight, sessions)


# --- the local reading (spec tracerworks-dev#45) ---


@dataclass(frozen=True)
class Kept:
    """What a project's last full snapshot read on GitHub, as a local
    reading takes it: its workers as shown, by spec; the specs of its queue,
    of Waiting on GitHub and those the quick pass read since, by number; its
    open pull requests, by branch — and those its chantiers' cards still name
    once the queue merged them (spec tracerworks-dev#88)."""

    workers: Mapping[int, Mapping[str, Any]]
    specs: Mapping[int, Mapping[str, Any]]
    pulls: Mapping[str, Mapping[str, Any]]


def kept_of(part: Mapping[str, Any] | None) -> Kept:
    """A project's part of the last full snapshot (None: none yet)."""
    if not part:
        return Kept({}, {}, {})
    waiting = part.get("waiting") or {}
    specs = [
        *(part.get("queue") or []),
        *(waiting.get("specs") or []),
        *(part.get("new_specs") or []),  # the quick pass's, read since
    ]
    control = part.get("control") or {}
    workers = part.get("workers") or []
    # a pull request the queue merged is no longer shown open (spec
    # tracerworks-dev#88): its chantier's card still names it, as read then
    cards = {
        w["branch"]: w["pull_request"]
        for w in workers
        if w.get("branch")
        and w.get("pull_request")
        and w["pull_request"].get("ci") != "merged"
    }
    return Kept(
        {w["spec"]: w for w in workers},
        {s["number"]: s for s in specs},
        cards
        | {
            p["branch"]: p
            for p in control.get("pull_requests") or []
            if p.get("branch")
        },
    )


#: A spec's fields a worker new since the last full snapshot takes from it.
_FROM_SPEC = ("title", "excerpt", "tickets", "done", "total", "current_ticket")


def _kept_worker(
    settings: Settings,
    kept: Kept,
    worker: Worker,
    transcripts: Path,
    parked: Mapping[int, Parked],
) -> dict[str, Any]:
    """A worker read on the machine, its GitHub fields the last full
    snapshot's: its own card's, or — new since, or its issues unreadable then —
    its spec's, as the quick pass read it, else (until it does) the queue's."""
    branch = _branch(worker)
    pull = kept.pulls.get(branch) if branch else None
    known = kept.workers.get(worker.spec)
    merged: int | None = None
    spec = kept.specs.get(worker.spec) or {}
    from_spec = {
        **{field: spec.get(field) for field in _FROM_SPEC},
        "ci_mode": ci_mode_of(
            spec.get("labels") if spec else None, settings.carried_labels
        ),
        "spec_read": spec.get("spec_read", PENDING),
    }
    if known is not None:
        shown = {**known, **_on_the_machine(worker)}
        if known.get("spec_read") == FAILED and from_spec["spec_read"] == READ:
            shown |= from_spec
        last = known.get("pull_request")
        if last and last.get("ci") == "merged":
            merged = last["number"]
    else:
        shown = {
            **_on_the_machine(worker),
            **from_spec,
            "blocked_by": None,
            **_usage(settings, worker, transcripts),
        }
    return _settled(shown, worker, dict(pull) if pull else None, parked, lambda: merged)


def build_local(
    runner: Runner,
    settings: Settings,
    tmux: Tmux,
    state: State,
    now: float,
    transcripts: Path,
    kept: Kept,
    cpu: tuple[float, float] | None = None,
    *,
    seen: Seen | None = None,
    elsewhere: tuple[order.Held, ...] = (),
    machine: bool = True,
) -> dict[str, Any]:
    """A project's local reading (spec tracerworks-dev#45): its workers and
    its merge queue as the full snapshot gives them, read on the machine
    alone — tmux, git, the state file, the parked workers, the history base
    —, never on the network; what GitHub says of them, `kept` from the last
    full snapshot. `machine`: its gauges and counters too. Its settings in
    force laid once, as `build_snapshot`."""
    settings = tuned(settings, state)
    workers, sessions_readable = seen or observed(runner, settings, tmux)
    parked, _ = readable_parked(settings)
    recorded = (
        _order(settings, state, workers, parked, now, elsewhere, not machine)[0]
        if sessions_readable
        else None
    )
    queue = merge_queue.readable_view(settings)
    conflicting = {p["number"] for p in kept.pulls.values() if p.get("conflicting")}
    shown_workers = _shown_workers(
        workers,
        sessions_readable,
        parked,
        recorded,
        chantier_state.queue_states(queue),
        conflicting,
        _exhausted(kept.pulls.values(), parked, now),
        lambda w: _kept_worker(settings, kept, w, transcripts, parked),
        chantier_state.held_states(queue),
        _chained(settings),
    )
    said = {w["spec"]: w["phase_text"] for w in shown_workers}
    shown: dict[str, Any] = {
        "sessions_readable": sessions_readable,
        "workers": shown_workers,
        **order.view_json(recorded, said),
        "merge_queue": merge_queue.as_json(queue),
    }
    if machine:
        shown["max_workers"] = state.max_workers
        shown["vps"] = _local_vps(
            runner, settings, state, now, cpu, _slopes(settings, now)[1]
        )
        shown["low_memory"] = _low_memory(settings, now)
    return shown


def build_machine_local(
    runner: Runner,
    served: Machine,
    state: State,
    now: float,
    transcripts: Path,
    kept: Mapping[str, Kept],
    cpu: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """A machine of several projects' local reading: each project's, the
    machine's counters and gauges once — as `build_machine_snapshot`."""
    shared = machine_tuned(served.shared, state)
    served = _in_force(served, state)
    tmuxes, seen, others, in_flight, sessions = _machine_order(
        runner, served.projects, state, now
    )
    projects = [
        {
            "slug": project.slug,
            **build_local(
                runner, project, tmuxes[project.slug], state, now, transcripts,
                kept.get(project.slug) or kept_of(None), cpu,
                seen=seen[project.slug],
                elsewhere=others[project.slug],
                machine=False,
            ),
        }
        for project in served.projects
    ]  # fmt: skip
    return {
        "machine": {
            "max_workers": state.max_workers,
            "sessions": sessions,
            "in_flight": in_flight,
            "in_flight_limit": shared.in_flight,
            "vps": _local_vps(runner, shared, state, now, cpu, _slopes(shared, now)[1]),
            "low_memory": _low_memory(shared, now, served.scopes),
        },
        "projects": projects,
    }


def _owners(served: Machine) -> list[str]:
    """Each owner account of the machine's repositories, once, in order."""
    found: list[str] = []
    for project in served.projects:
        owner = project.owner
        if owner not in found:
            found.append(owner)
    return found


def _held(
    settings: Settings, state: State, seen: tuple[list[Worker], bool], now: float
) -> tuple[order.Held, ...]:
    """A project's chantiers in flight, as the others count them; none when
    its sessions or its base cannot be read."""
    workers, readable = seen
    if not readable:
        return ()
    parked, _ = readable_parked(settings)
    found, _ = _order(settings, state, workers, parked, now)
    return () if found is None else order.held_by(settings.slug, found)


def _low_memory(
    settings: Settings, now: float, scopes: Scopes | None = None
) -> dict[str, Any] | None:
    since = low_memory.streak(settings.history_db, now)
    if since is None:
        return None
    top = low_memory.largest(settings.proc, scopes or settings.conventions)
    return {"since": since, "top": top}


def _spec_of_branch(settings: Settings) -> Callable[[str], int | None]:
    def spec(branch: str) -> int | None:
        parsed = settings.conventions.parse_branch(branch)
        return parsed[0] if parsed else None

    return spec


def _spec_titles(
    db: sqlite3.Connection, project: str, specs: Collection[int]
) -> dict[int, str]:
    """The titles the history base keeps of these specs (table `spec`)."""
    if not specs:
        return {}
    marks = ", ".join("?" for _ in specs)
    rows = db.execute(
        f"SELECT number, title FROM spec WHERE project = ? AND number IN ({marks})",
        (project, *specs),
    ).fetchall()
    return {int(n): str(t) for n, t in rows}


def _merged_by_the_queue(
    delivered: list[dict[str, Any]] | None,
    queue: merge_queue.View | None,
    listed_open: Sequence[Mapping[str, Any]] | None,
    spec_of_branch: Callable[[str], int | None],
) -> list[dict[str, Any]] | None:
    """Delivered with the pull requests the queue merged that GitHub's list
    of merges has not yet (spec tracerworks-dev#88): as `history._merged`
    gives them, at their exit from the queue — their title read from the
    open list still read, never invented when it no longer has them."""
    if delivered is None or queue is None:
        return delivered
    known = {d["number"] for d in delivered if d["kind"] == "pr"}
    added = [
        merged_item(
            p, queue.merged_at[p["number"]], str(p.get("branch") or ""), spec_of_branch
        )
        for p in listed_open or []
        if p["number"] in queue.merged_at and p["number"] not in known
    ]
    if not added:
        return delivered
    return sorted([*delivered, *added], key=lambda d: -(d["at"] or 0))


def _in_prod(
    settings: Settings, delivered: list[dict[str, Any]] | None
) -> list[dict[str, Any]] | None:
    """Each merged pull request with its own state in prod (spec
    tracerworks-dev#38): the history base's answer (`prod.py`), never its
    place in the list; the base unreadable, unknown. The tool's project: its
    latest installation, the head line's deployment. A project without
    prod: « none » for each, base or not."""
    if delivered is None:
        return None
    pulls = {
        int(d["number"]): int(d["at"])
        for d in delivered
        if d["kind"] == "pr" and d["at"] is not None
    }
    installed: list[dict[str, Any]] = []
    specs = {int(d["spec"]) for d in delivered if d.get("spec") is not None}
    titles: dict[int, str] = {}
    try:
        with closing(store.connect(settings.history_db)) as db:
            found = prod.answers(db, settings.github_repo, pulls, settings.has_prod)
            if settings.deploys == "install":
                installed = _installed(installs.latest(db, settings.github_repo))
            titles = _spec_titles(db, settings.github_repo, specs)
    except merge_queue.BASE_ERRORS:
        found = {}
    unread = prod.Answer(prod.UNKNOWN if settings.has_prod else prod.NONE)
    return installed + [
        {
            **d,
            "prod": found.get(d["number"], unread).as_json(),
            # spec tracerworks-dev#75 (ticket #79): the line names its spec
            "spec_title": titles.get(d["spec"]) if d.get("spec") is not None else None,
        }
        if d["kind"] == "pr"
        else d
        for d in delivered
    ]


def _installed(last: tuple[int, str] | None) -> list[dict[str, Any]]:
    """The tool's latest installation, shaped as a deployment of the list."""
    if last is None:
        return []
    at, url = last
    return [{"kind": "deploy", "install": True, "number": 0,
             "title": texts.INSTALLED, "workflow": "", "url": url,
             "at": at}]  # fmt: skip


def _machine_reruns(
    runner: Runner, settings: Settings, now: float
) -> list[dict[str, Any]] | None:
    repo = settings.github_repo
    try:
        with closing(store.connect(settings.history_db)) as db:
            shown = machine_red.recent(
                db, repo, now, functools.partial(run_attempt, runner, repo)
            )
    except merge_queue.BASE_ERRORS:
        return None
    return [{"pull": s.pull, "text": s.text} for s in shown]


def _red_history(settings: Settings) -> tuple[dict[int, int], dict[str, int]]:
    """The machine's re-runs by pull request, the red runs by branch."""
    try:
        with closing(store.connect(settings.history_db)) as db:
            return (
                machine_red.rerun_times(db, settings.github_repo),
                red_runs(db, settings.github_repo, settings.ci_workflow),
            )
    except merge_queue.BASE_ERRORS:
        return {}, {}  # unreadable: no re-run holds a red, no red counted


@dataclass(frozen=True)
class Red:
    """What a pull request's red CI is held by (#2057); None: not so."""

    at: float | None  # its CI ended red then
    rerun_at: float | None = None  # a machine's re-run asked then (#1792)
    worker: WorkerState | None = None  # None: no worker
    parked_at: float | None = None  # parked then, with a session to resume
    rested_at: float | None = None  # its worker's last turn ended then
    #: its parked worker told twice, never again (spec tracerworks-dev#91)
    exhausted: bool = False


def red_holder(
    ci: str, red: Red, now: float, waits: Waits
) -> tuple[str | None, float | None]:
    """Who holds a pull request's red CI (#2057), and since when nobody does.
    A machine's re-run asked after the red (#1792), until GitHub had time to
    run it (`red_unowned_minutes`); its parked worker, until its resume
    deadline (#1730, `parked_red_minutes`) — never once its resumes are
    exhausted (spec tracerworks-dev#91); its worker at work. Else nobody:
    since the red, or since what came after (its worker's rest, its parking,
    the re-run asked). Not red: nothing to hold."""
    if ci != "failure":
        return None, None
    after = [red.at] if red.at is not None else []
    if red.rerun_at is not None and red.at is not None and red.at <= red.rerun_at:
        if now - red.rerun_at < waits.red_unowned_minutes * 60:
            return "machine", None
        after.append(red.rerun_at)  # asked, never run: nobody's since
    if red.parked_at is not None:
        parked = max([red.parked_at, *after])
        if not red.exhausted and now - parked < waits.parked_red_minutes * 60:
            return "parked", None
        after.append(parked)
    if red.worker is WorkerState.WORKING:
        return "worker", None
    if red.rested_at is not None:
        after.append(red.rested_at)
    return None, max(after, default=None)


def _red_hold(
    pull: dict[str, Any],
    workers: Sequence[Worker],
    parked: Mapping[int, Parked],
    reruns: Mapping[int, int],
    now: float,
    waits: Waits,
    told_twice: Collection[int] = (),
) -> dict[str, Any]:
    """The facts of a pull request's red: its worker is the one on its
    branch, else the one parked on it; a worker's rest is its last turn's
    end, never its window's activity (any output refreshes it). `told_twice`:
    the pull requests whose parked resumes are exhausted (`_exhausted`)."""
    number = pull["number"]
    worker, record = None, None
    for w in workers:
        record = parked_of(w, parked)
        on_branch = w.worktree is not None and w.worktree.branch == pull["branch"]
        if on_branch or (record is not None and record.pull == number):
            worker = w
            break
    resumable = worker is not None and record is not None and record.session
    exhausted = worker is not None and number in told_twice
    owner, since = red_holder(
        pull["ci"],
        Red(
            at=pull.get("ci_red_at"),
            rerun_at=reruns.get(number),
            worker=worker.state if worker else None,
            parked_at=record.parked_at if resumable and record else None,
            rested_at=worker.rest.at if worker and worker.rest else None,
            exhausted=exhausted,
        ),
        now,
        waits,
    )
    return {
        "red_owner": owner,
        "red_unowned_since": since,
        "red_exhausted": exhausted,
    }


def _exhausted(
    pulls: Iterable[Mapping[str, Any]], parked: Mapping[int, Parked], now: float
) -> set[int]:
    """The red pull requests whose parked chantier was told twice for their
    head, never again (spec tracerworks-dev#91)."""
    on = {record.pull: record for record in parked.values()}
    return {
        p["number"]
        for p in pulls
        if p.get("ci") == "failure"
        and (record := on.get(p["number"])) is not None
        and resumes_exhausted(record, p.get("head"), now)
    }


def _open_issues(runner: Runner, repo: str, rules: BodyRules) -> list[Issue] | None:
    try:
        return parse_issues(read_open_issues(runner, repo, OPEN_FIELDS), rules)
    except (CommandError, ValueError, KeyError, TypeError):
        return None


def _order(
    settings: Settings,
    state: State,
    workers: list[Worker],
    parked: Mapping[int, Parked],
    now: float,
    elsewhere: tuple[order.Held, ...] = (),
    several: bool = False,
) -> tuple[order.Factory | None, str | None]:
    """The factory's order as recorded (#1823) — what the page shows, as
    `status` reads it — and `start-next`'s rule, its entries made in memory
    only: the page reads, the pass writes. An unreadable base: the order
    unknown (None), never room."""
    try:
        base = order.recorded(settings)
    except order.BASE_ERRORS as exc:
        return None, texts.ORDER_UNREADABLE.format(error=exc)
    for spec in order.stale(base.aside, workers):
        del base.aside[spec]  # `start-next` forgets it first
    found, _ = order.arrange(
        workers, parked, base.aside, base.entered, settings.in_flight,
        state.max_workers, now, base.place_waits, settings.project_in_flight,
        base.twice,
    )  # fmt: skip
    if several:  # the machine's other projects count (spec tracerworks-dev#3)
        found = dataclasses.replace(found, elsewhere=elsewhere, slug=settings.slug)
    return found, found.why_full()


def _order_of(
    settings: Settings,
    state: State,
    seen: Seen,
    parked: Mapping[int, Parked],
    now: float,
    elsewhere: tuple[order.Held, ...],
    several: bool,
) -> tuple[order.Factory | None, str | None]:
    """`_order`, unknown when the project's sessions could not be read."""
    workers, readable = seen
    if not readable:
        return None, texts.SESSIONS_UNREADABLE
    return _order(settings, state, workers, parked, now, elsewhere, several)


def _columns(
    runner: Runner,
    settings: Settings,
    state: State,
    workers: list[Worker],
    open_issues: list[Issue] | None,
    closed: Closed | None,
    pull_requests: Sequence[Mapping[str, Any]] | None,
    recorded: order.Factory | None,
    admitted: Admission,
) -> dict[str, Any]:
    """QUEUE — ranked, its next pass said — and Waiting on GitHub."""
    blockers_of = _elsewhere(settings, open_issues, closed, pull_requests)
    in_workshop = {w.spec for w in workers}
    posts = _posts(settings, open_issues, closed, in_workshop, blockers_of)
    return {
        **_ranked(_queued_phase(posts, admitted), recorded),
        "relauncher": _relauncher(
            runner, settings, admitted, open_issues, workers, state
        ),
    }


def _ranked(posts: dict[str, Any], found: order.Factory | None) -> dict[str, Any]:
    """The queue's specs ranked after the chantiers in flight, in the order
    `start-next` takes them (#1823); no rank while the order is unknown. A
    spec waiting for a place (#2118) heads it, taken from wherever it was."""
    if posts.get("queue") is not None:
        posts = _waits_first(posts, found)
    for i, spec in enumerate(posts.get("queue") or []):
        spec["rank"] = None if found is None else found.in_flight + i + 1
    return posts


def _waits_first(posts: dict[str, Any], found: order.Factory | None) -> dict[str, Any]:
    """The specs waiting for a place, the next to start first, before the
    queue — out of Waiting on GitHub. One with a worktree has its worker
    card (`chantier_json`); one not open any more is not shown."""
    if found is None:
        return posts
    groups = posts.get("waiting") or {}
    by_number = {
        i["number"]: i
        for i in [*posts["queue"], *(i for g in groups.values() for i in g)]
    }
    head = [
        {**by_number[s], "place_wait": found.place_wait(s)}
        for s in found.waiting
        if s in by_number
    ]
    shown = {i["number"] for i in head}
    rest = [
        {**i, "place_wait": None} for i in posts["queue"] if i["number"] not in shown
    ]
    if posts.get("waiting") is not None:
        posts = {
            **posts,
            "waiting": {
                group: [i for i in issues if i["number"] not in shown]
                for group, issues in groups.items()
            },
        }
    return {**posts, "queue": [*head, *rest]}


def _admission(
    runner: Runner,
    settings: Settings,
    tmux: Tmux,
    state: State,
    room: str | None,
    now: float,
    reading: Reading | None = None,
) -> Admission:
    launcher = TmuxWorktreeRuntime(runner, settings, tmux, time.sleep, lambda: now)
    return admission(
        runner,
        settings,
        state,
        now,
        launcher.launch_blocker,
        over_cap=False,
        room=room,
        reading=reading,
    )


def _relauncher(
    runner: Runner,
    settings: Settings,
    admitted: Admission,
    open_issues: list[Issue] | None,
    workers: list[Worker],
    state: State,
) -> dict[str, Any]:
    """The queue's next pass (#869): when the timer runs `start-next`, and
    why it would launch nothing — `start-next`'s own decision, in its order
    (room first, then a chantier), never a copy. Issues unread: the Queue
    column says « unknown » already."""
    refusal = None if admitted.provider else admitted.reason
    if state.queue_paused:  # start-next's first refusal (#2192)
        refusal = texts.QUEUE_PAUSED
    if refusal is None and open_issues is not None:
        # `settings` in force (spec tracerworks-dev#123), as start-next's
        candidate, _ = next_chantier(runner, settings, open_issues, workers)
        refusal = None if candidate else no_candidate(settings)
    return {
        "next_at": next_pass(runner, settings.relauncher_timer),
        "refusal": refusal,
    }


def _issues(
    runner: Runner, repo: str, rules: BodyRules, kept: ClosedKept, now: float
) -> tuple[list[Issue] | None, Closed | None]:
    """The open issues, then the closed tickets created since the oldest open
    spec (unbounded when a spec's date is unknown) — those `kept` while no
    ticket left the open list (spec tracerworks-dev#117, slice 2)."""
    opened = _open_issues(runner, repo, rules)
    specs = [i for i in opened or [] if i.parent is None]
    dates = [i.created_at for i in specs]
    since = None
    if specs and all(d is not None for d in dates):
        oldest = min(d for d in dates if d is not None)
        since = datetime.fromtimestamp(oldest, UTC).strftime("%Y-%m-%d")
    if opened is None:  # nothing to compare with: read, as it always was
        closed = _closed_by_parent(runner, repo, rules, since)
        if not kept.at:  # the first pass: the queue's watch takes over from it
            kept.keep(frozenset(), since, now, closed)
        return opened, closed
    kept.tickets = tuple(replace(i, body="") for i in opened if i.parent is not None)
    numbers = frozenset(i.number for i in opened)
    closed = kept.fresh(numbers, since, now)
    if closed is None:
        closed = _closed_by_parent(runner, repo, rules, since)
        kept.keep(numbers, since, now, closed)
    return opened, closed


def _closed_by_parent(
    runner: Runner, repo: str, rules: BodyRules, since: str | None
) -> Closed | None:
    """Closed tickets by the spec they name; None when unreadable, or when the
    list reached its limit (some may be missing: unknown, not wrong)."""
    payload = closed_issues_payload(runner, repo, since)
    if payload is None:
        return None
    try:
        issues = parse_issues(payload, rules)
    except (ValueError, KeyError, TypeError):
        return None
    if len(issues) >= CLOSED_LIMIT:
        return None
    by_parent: Closed = {}
    for issue in issues:
        if issue.parent is not None:
            by_parent.setdefault(issue.parent, []).append(issue)
    return by_parent


def _elsewhere(
    settings: Settings,
    open_issues: Sequence[Issue] | None,
    closed: Closed | None,
    pull_requests: Sequence[Mapping[str, Any]] | None,
) -> dict[int, int]:
    """The chantier of a blocker absent from the open list, as the snapshot
    knows it without a call (spec tracerworks-dev#75): an open pull request
    on a chantier's branch is that chantier; with `early_start`, a closed
    ticket of a spec still open is that spec — the chain's « not yet »."""
    found = {
        int(p["number"]): int(p["spec"])
        for p in pull_requests or []
        if p.get("spec") is not None
    }
    if settings.early_start and closed is not None and open_issues is not None:
        open_numbers = {i.number for i in open_issues}
        for parent, tickets in closed.items():
            if parent in open_numbers:
                found.update(
                    (t.number, parent)
                    for t in tickets
                    if t.author in settings.trusted_logins
                )
    return found


def _wait_json(wait: Wait | None) -> dict[str, int | None] | None:
    if wait is None:
        return None
    return {"ticket": wait.ticket, "blocker": wait.blocker, "spec": wait.spec}


def _posts(
    settings: Settings,
    open_issues: list[Issue] | None,
    closed: Closed | None,
    in_workshop: set[int],
    elsewhere: Mapping[int, int] | None = None,
) -> dict[str, Any]:
    """File, then En attente GitHub. The queue: the ready specs without a worker
    carrying the launch label, in `start-next`'s order (`frontier.Queue`).
    Waiting: every other open issue outside the workshop, grouped by nature
    (#857) — an issue naming an open parent counted under it, never listed
    apart: the worker cards and the queue's fractions count it alike. The
    operator's starred issues first in their group (#1875) — never in the
    queue: the star is his pick, not an order. A queued spec one of whose
    tickets waits for another chantier says which (`waits`, spec
    tracerworks-dev#75), as the open list and `elsewhere` tell."""
    if open_issues is None:
        return {"waiting": None, "queue": None, "labelled": None}
    launching = frozenset({settings.ready_label, settings.launch_label})
    queue = Queue(launching, settings.priority_label)
    queued = sorted(
        (
            i
            for i in open_issues
            if settings.ready_label in i.labels
            and i.parent is None
            and i.number not in in_workshop
            and queue.admits(i)
        ),
        key=queue.rank,
    )
    listed = {i.number: i for i in open_issues}
    open_numbers = set(listed)

    def trusted(issue: Issue) -> bool:
        return issue.author in settings.trusted_logins

    def open_tickets(issue: Issue) -> list[Issue]:
        return [i for i in open_issues if i.parent == issue.number]

    def starred(issue: Issue) -> bool:
        return settings.star_label in issue.labels

    def labels(issue: Issue) -> list[str]:
        """Its labels but the star, which `is_starred` says (#1875)."""
        return sorted(issue.labels - {settings.star_label})

    def entry(spec: Issue) -> dict[str, Any]:
        return {
            "number": spec.number,
            "title": spec.title,
            "excerpt": excerpt(spec.body),
            "labels": labels(spec),
            "prioritized": settings.priority_label in spec.labels,
            "is_starred": starred(spec),
            "created_at": spec.created_at,
            **_tickets(open_tickets(spec), closed, spec.number, None),
            "waits": _wait_json(
                waits_of(spec.number, open_tickets(spec), listed, trusted, elsewhere)
            ),
        }

    def row(issue: Issue) -> dict[str, Any]:
        return {
            "number": issue.number,
            "title": issue.title,
            "labels": labels(issue),
            "is_starred": starred(issue),
            "created_at": issue.created_at,
            "open_tickets": len(open_tickets(issue)),
        }

    gone = in_workshop | {i.number for i in queued}
    groups: dict[str, list[Issue]] = {group: [] for group in _GROUPS.values()}
    for issue in sorted(open_issues, key=lambda i: (not starred(i), -i.number)):
        if issue.number in gone or issue.parent in open_numbers:
            continue
        groups[_GROUPS[settings.natures.of(issue)]].append(issue)

    def spec_row(spec: Issue) -> dict[str, Any]:
        """A spec ready, without the launch label, with tickets done and
        tickets open: a tranche merged, the next one waits for the operator's
        word (#1926 — `clean` took the label off when it kept it open)."""
        shown = {**entry(spec), "open_tickets": len(open_tickets(spec))}
        shown["waits_launch"] = (
            settings.ready_label in spec.labels
            and settings.launch_label not in spec.labels
            and shown["open_tickets"] > 0
            and (shown.get("done") or 0) > 0
        )
        return shown

    waiting = {
        group: [spec_row(i) if group == "specs" else row(i) for i in issues]
        for group, issues in groups.items()
    }
    return {
        "waiting": waiting,
        "queue": [entry(s) for s in queued],
        # what the queue's watch compares GitHub's list to (`queue_watch`)
        "labelled": sorted(i.number for i in open_issues if launching <= i.labels),
    }


#: Waiting on GitHub's groups, in their order. A ticket whose parent is not
#: open has nothing to sit under: to sort, never lost.
_GROUPS: dict[Nature | None, str] = {
    "spec": "specs",
    "bug": "bugs",
    "task": "tasks",
    "idea": "ideas",
    "ticket": "to_sort",
    None: "to_sort",
}


def _tickets(
    opened: Sequence[Issue],
    closed: Closed | None,
    spec: int,
    current: Issue | None,
    pushed: Collection[int] = (),
) -> dict[str, Any]:
    """The ticket line and the fraction done; null when closed tickets are
    unknown — never a fraction that forgets some. A ticket is done once
    closed, or once its commit `(#n)` is pushed (#1729): the « 0/5 » of 09/10
    was five tickets coded, open until their pull request merges."""
    if closed is None:
        return {"tickets": None, "done": None, "total": None}
    done = [*closed.get(spec, []), *(i for i in opened if i.number in pushed)]
    todo = [i for i in opened if i.number not in pushed]
    return {
        "tickets": _ticket_line(todo, done, current),
        "done": len(done),
        "total": len(todo) + len(done),
    }


def _waiting_on(
    settings: Settings,
    spec: int,
    opened: Sequence[Issue],
    open_issues: Sequence[Issue],
    closed: Closed | None,
) -> dict[str, int | None] | None:
    """A worker at rest whose every open ticket waits, one for another
    chantier not merged (spec tracerworks-dev#75, rule 2) — before `clean`
    sets it aside: what it waits for, from the open and closed lists, no
    call; None: a ticket free, or a blocker neither list knows."""
    trusted = settings.trusted_logins
    known = {
        t.number: (
            t.parent if t.parent is not None and t.author in trusted else t.number
        )
        for tickets in (closed or {}).values()
        for t in tickets
    }

    def unlisted(number: int) -> tuple[int, bool]:
        return known[number], True  # absent: a KeyError, unknown

    try:
        wait = in_flight_wait(
            spec, opened, {i.number: i for i in open_issues},
            lambda issue: issue.author in trusted, unlisted,
        )  # fmt: skip
    except KeyError:
        return None
    return _wait_json(wait)


def _worker(
    runner: Runner,
    settings: Settings,
    open_issues: list[Issue] | None,
    closed: Closed | None,
    pulls: dict[str, dict[str, Any]],
    worker: Worker,
    transcripts: Path,
    parked: Mapping[int, Parked],
) -> dict[str, Any]:
    repo = settings.github_repo
    branch = _branch(worker)
    pull = pulls.get(branch) if branch else None
    shown: dict[str, Any] = {
        **_on_the_machine(worker),
        "title": None,
        "excerpt": None,
        "current_ticket": None,
        "blocked_by": None,
        "tickets": None,
        "done": None,
        "total": None,
        "ci_mode": None,
        "spec_read": FAILED if open_issues is None else READ,
        **_usage(settings, worker, transcripts),
    }

    def merged() -> int | None:
        try:
            return merged_pull_request(runner, repo, branch) if branch else None
        except CommandError:
            return None

    if open_issues is None:
        return _settled(shown, worker, pull, parked, merged)
    spec = next((i for i in open_issues if i.number == worker.spec), None)
    shown["title"] = spec.title if spec else None
    shown["excerpt"] = excerpt(spec.body) if spec else None
    shown["ci_mode"] = ci_mode_of(
        spec.labels if spec else None, settings.carried_labels
    )
    opened = [i for i in open_issues if i.parent == worker.spec]
    current, declared = _current(runner, repo, settings, open_issues, opened)
    shown["current_ticket"] = _current_json(current, declared)
    if worker.state in HALTED:  # a question stays shown under a prompt (#984)
        shown["blocked_by"] = _blocked_by(runner, repo, settings, spec, opened)
    resting = worker.state is WorkerState.WAITING and worker.window is not None
    if resting and pull is None and shown["blocked_by"] is None:
        shown["waits"] = _waiting_on(settings, worker.spec, opened, open_issues, closed)
    pushed = (
        pushed_tickets(runner, worker.worktree.path, settings.base_ref)
        if worker.worktree is not None
        else set()
    )
    shown.update(_tickets(opened, closed, worker.spec, current, pushed))
    return _settled(shown, worker, pull, parked, merged)


_LOW_MEMORY = texts.LOW_MEMORY.split("{")[0]


def _queued_phase(posts: dict[str, Any], admitted: Admission) -> dict[str, Any]:
    """The queued specs in the chantier's words (#1729): « queued », and why
    when the machine holds them — the memory of 18/10."""
    if posts["queue"] is None:
        return posts
    memory = any(b.startswith(_LOW_MEMORY) for b in admitted.blocked)
    state = chantier_state.derive(chantier_state.Facts(waits_for_memory=memory))
    phase = {
        "phase": state.phase.key,
        "phase_text": state.describe(),
        "phase_reason": state.reason,
        "phase_cause": state.cause,
    }
    return {**posts, "queue": [{**entry, **phase} for entry in posts["queue"]]}


def _with_phase(
    shown: dict[str, Any],
    worker: Worker,
    parked: Mapping[int, Parked],
    shop: order.Factory | None,
    moving: Mapping[int, str],
    conflicting: Collection[int] = (),
    held: Mapping[int, int] | None = None,
    exhausted: Collection[int] = (),
) -> dict[str, Any]:
    """The chantier's state (#1729), from the facts `status` reads and those
    only the snapshot has: its CI, `needs-human`, its merge, its conflict,
    its resumes exhausted (spec tracerworks-dev#91)."""
    pull = shown["pull_request"]
    facts = chantier_state.worker_facts(
        worker,
        parked,
        shop,
        moving,
        pull["number"] if pull else None,
        ci_underway=bool(pull) and pull["ci"] in CI_UNDERWAY,
        ci_red=bool(pull) and pull["ci"] == "failure",
        needs_human=(shown["blocked_by"] or {}).get("number"),
        merged=pull["number"] if pull and pull["ci"] == "merged" else None,
        conflicting=bool(pull) and pull["number"] in conflicting,
        held=held,
        exhausted=bool(pull) and pull["number"] in exhausted,
    )
    state = chantier_state.derive(facts)
    return {
        **shown,
        "phase": state.phase.key,
        "phase_text": state.describe(),
        "phase_reason": state.reason,
        "phase_cause": state.cause,
    }


def _branch(worker: Worker) -> str | None:
    return worker.worktree.branch if worker.worktree else None


def _on_the_machine(worker: Worker) -> dict[str, Any]:
    """A worker's fields read on the machine alone — tmux, git, its state
    file: what a local reading (spec tracerworks-dev#45) reads again."""
    return {
        "spec": worker.spec,
        "session_occupied": worker.running,
        "session_hold_reason": (
            describe_saved(worker)
            if worker.running
            and (worker.saved is None or not worker.saved.everything_pushed)
            else None
        ),
        "state": SHOWN_STATE[worker.state],
        "asking": worker.asking,
        "pending_field": worker.pending,  # at rest, never submitted (#2003)
        "provider": worker.provider,
        "branch": _branch(worker),
        "last_activity": worker.last_activity,
    }


def _settled(
    shown: dict[str, Any],
    worker: Worker,
    pull: dict[str, Any] | None,
    parked: Mapping[int, Parked],
    merged: Callable[[], int | None],
) -> dict[str, Any]:
    """Its state and its pull request, from its open pull request (`pull`),
    its parking and its question. A worker at rest (#830): « blocked » only
    when it asked the operator; then « ci » while its CI runs; « done » once
    its pull request is `merged` (asked only then); else « idle ». A merge
    that cannot be read is « idle », never « done »."""
    shown["pull_request"] = (
        {"number": pull["number"], "ci": pull["ci"]} if pull else None
    )
    shown.pop("parked", None)
    if worker.state is WorkerState.WAITING:
        shown["state"] = "ci" if pull and pull["ci"] in CI_UNDERWAY else "idle"
    record = parked_of(worker, parked)
    if record is not None:
        # its session closed while its CI runs (#1025): holds no slot
        shown["state"] = "parked"
        shown["parked"] = {"pull": record.pull, "session": record.session}
    if worker.state is not WorkerState.WAITING:
        return shown
    if shown["blocked_by"] is not None:
        shown["state"] = "blocked"
    elif shown["state"] != "ci" and pull is None and _branch(worker):
        number = merged()
        if number is not None:
            shown["state"] = "done"
            shown["pull_request"] = {"number": number, "ci": "merged"}
    return shown


def _shown_workers(
    workers: Sequence[Worker],
    sessions_readable: bool,
    parked: Mapping[int, Parked],
    recorded: order.Factory | None,
    moving: Mapping[int, str],
    conflicting: Collection[int],
    exhausted: Collection[int],
    one: Callable[[Worker], dict[str, Any]],
    held: Mapping[int, int],
    chained: Mapping[int, chains.Record],
) -> list[dict[str, Any]]:
    """The workers as the page shows them, `one` giving each its fields —
    a full snapshot's or a local reading's (spec tracerworks-dev#45) —, its
    phase by the same rule, its place in the order, its chain."""
    shown = []
    for w in workers:
        item = {
            **_with_phase(
                one(w), w, parked, recorded, moving, conflicting, held, exhausted
            ),
            **order.chantier_json(recorded, w.spec),
        }
        pull = (item.get("pull_request") or {}).get("number")
        item["chain"] = _chain_of(w, chained, held, pull)
        aside = recorded.set_aside.get(w.spec) if recorded is not None else None
        if aside is not None and aside.waits_merge:  # spec tracerworks-dev#75
            assert aside.ticket is not None
            item["waits"] = _wait_json(
                Wait(aside.ticket, aside.blocker, aside.for_spec)
            )
        item.setdefault("waits", None)
        shown.append(item)
    if not sessions_readable:
        for worker in shown:
            worker.update(
                state="unknown",
                phase=None,
                phase_text=texts.SESSIONS_UNREADABLE,
                session_occupied=None,
                session_hold_reason=None,
            )
    return shown


def _chain_of(
    worker: Worker,
    chained: Mapping[int, chains.Record],
    held: Mapping[int, int],
    pull: int | None,
) -> dict[str, int | None] | None:
    """Its parent spec and that spec's pull request (spec tracerworks-dev#59),
    when its branch is the one launched on the parent's — and the pull
    request its own waits for, held by the merge queue's lock; None: not
    chained."""
    found = chained.get(worker.spec)
    branch = worker.worktree.branch if worker.worktree else None
    if found is None or branch != found.branch:
        return None
    waits = held.get(pull) if pull is not None else None
    return {"parent": found.parent, "pull": found.pull, "held_for": waits}


def _chained(settings: Settings) -> dict[int, chains.Record]:
    """The chains written in the base; unreadable: none shown."""
    try:
        with closing(store.connect(settings.history_db)) as db:
            return chains.records(db, settings.github_repo)
    except merge_queue.BASE_ERRORS:
        return {}


def _current(
    runner: Runner,
    repo: str,
    settings: Settings,
    open_issues: Sequence[Issue],
    opened: Sequence[Issue],
) -> tuple[Issue | None, bool]:
    ordered = sorted(opened, key=lambda i: i.number)
    declared = next((i for i in ordered if settings.progress_label in i.labels), None)
    if declared is not None:
        return declared, True
    open_numbers = {i.number for i in open_issues}

    def blocked(ticket: int, unlisted: list[int]) -> bool:
        return is_blocked(runner, repo, ticket, unlisted)

    return head_of(ordered, open_numbers, blocked), False


def _current_json(current: Issue | None, declared: bool) -> dict[str, Any] | None:
    if current is None:
        return None
    return {"number": current.number, "title": current.title, "declared": declared}


def _blocked_by(
    runner: Runner,
    repo: str,
    settings: Settings,
    spec: Issue | None,
    opened: Sequence[Issue],
) -> dict[str, Any] | None:
    """The first issue of the chantier — spec or open ticket — whose worker
    asked the operator, and the first line of its last comment."""
    asking = sorted(
        (
            i
            for i in (*([spec] if spec else []), *opened)
            if settings.human_label in i.labels
        ),
        key=lambda i: i.number,
    )
    if not asking:
        return None
    return {
        "number": asking[0].number,
        "reason": last_comment(runner, repo, asking[0].number, settings.trusted_logins),
    }


def _ticket_line(
    opened: Sequence[Issue], closed: Sequence[Issue], current: Issue | None
) -> list[dict[str, Any]]:
    line = [(i, "done") for i in closed]
    line += [
        (i, "current" if current is not None and i.number == current.number else "todo")
        for i in opened
    ]
    return [
        {
            "number": i.number,
            "title": i.title,
            "status": status,
            "excerpt": excerpt(i.body),
        }
        for i, status in sorted(line, key=lambda pair: pair[0].number)
    ]


def _usage(settings: Settings, worker: Worker, transcripts: Path) -> dict[str, Any]:
    """Since when the chantier runs and what it cost — from the provider's own
    session logs of its worktree (`usage.py`); null when there are none."""
    worktree = settings.conventions.worktree_path(worker.spec)
    usage = chantier_usage(transcripts, worktree)
    span = usage.span() if usage else None
    # its model and effort, asked at its last start and seen in its log (#2252)
    asked = level.recorded(settings.cache_dir, worker.spec)
    return {
        "started_at": int(span[0].timestamp()) if span else None,
        "tokens": usage.total().total if usage else None,
        **level.view(asked, usage.seen() if usage else (None, None)),
    }


_MEM_TOTAL = re.compile(r"^MemTotal:\s+(\d+) kB", re.MULTILINE)


def _vps(
    runner: Runner,
    settings: Settings,
    state: State,
    now: float,
    billing: Fetch,
    cpu: tuple[float, float] | None,
    owners: Sequence[str] = (),
) -> dict[str, Any]:
    """The machine's bar. `owners`: on a machine of several projects, each
    owner account of its repositories, its Actions minutes read once — the
    first's is the gauge (spec tracerworks-dev#3)."""
    actions_slope, claude_slope = _slopes(settings, now)
    first, *others = owners or [settings.owner]
    shown: dict[str, Any] = {
        **_local_vps(runner, settings, state, now, cpu, claude_slope),
        "actions_quota": _actions_quota(
            settings, state, now, billing, actions_slope, first
        ),
    }
    if others:
        shown["actions_quotas_others"] = [
            _other_account(settings, state, now, billing, account) for account in others
        ]
    return shown


def _slopes(settings: Settings, now: float) -> tuple[Slope | None, Slope | None]:
    """The Actions month's slope and the Claude week's, from the history."""
    return slopes(
        settings.history_db,
        now,
        settings.actions_slope_days,
        settings.claude_week_slope_days,
        settings.claude_week_half_life_hours,
        settings.actions_half_life_hours,
    )


def _local_vps(
    runner: Runner,
    settings: Settings,
    state: State,
    now: float,
    cpu: tuple[float, float] | None,
    claude_slope: Slope | None,
) -> dict[str, Any]:
    """The machine's gauges read on the machine (spec tracerworks-dev#45):
    memory, disk, the cleanup's last pass, the Claude quota's file, the last
    CPU measure — all but GitHub's Actions minutes, on the network."""
    available_kb, total_kb = _disk(runner, settings.worktree_root)
    return {
        "memory_available_mb": available_memory_mb(settings.meminfo),
        "memory_total_mb": memory_total_mb(settings.meminfo),
        "disk_available_kb": available_kb,
        "disk_total_kb": total_kb,
        "cleanup": last_pass(settings.reaper_log),
        "quota": {
            "provider": state.provider,
            "used_percent": state.claude_weekly_used,
            "cap_percent": state.claude_weekly_cap,
        },
        "claude_quota": _claude_quota(settings, now, claude_slope),
        # measured by serve's history cycle (#836); unknown elsewhere
        "cpu_percent": cpu[1] if cpu else None,
        "cpu_at": cpu[0] if cpu else None,
    }


def _other_account(
    settings: Settings, state: State, now: float, billing: Fetch, account: str
) -> dict[str, Any]:
    """Another owner account's minutes, read once (spec tracerworks-dev#3);
    one the billing token cannot read — an organization's — is said not
    supported, never counted wrong."""
    read = _actions_quota(settings, state, now, billing, None, account)
    if read.get("error") is not None:
        why = texts.ACTIONS_ACCOUNT_UNSUPPORTED.format(
            account=account, error=read["error"]
        )
        read = {**read, "error": why, "used_minutes": None, "used_percent": None}
    return {"account": account, **read}


def _actions_quota(
    settings: Settings,
    state: State,
    now: float,
    billing: Fetch,
    slope: Slope | None,
    account: str | None = None,
) -> dict[str, Any]:
    """The month's minutes, and where they are heading (#848, #864): the
    Tendances rule, from the reading's own time. `account`: an owner account
    other than the project's (spec tracerworks-dev#3), its own cache."""
    account = account or settings.owner
    read = actions_quota(
        settings.billing_token_file,
        account,
        included_minutes(settings, state),  # the Settings tab's, read each build
        actions_cache(settings, account),
        now,
        billing,
    )
    used, at = read.get("used_minutes"), read.get("read_at")
    end = month_bounds(at if at is not None else now)[1]
    projected = None if used is None or at is None else projection(used, at, end, slope)
    return {
        **read,
        "projected_minutes": projected,
        "slope": slope_said(slope),
    }


def _claude_quota(
    settings: Settings, now: float, slope: Slope | None
) -> dict[str, Any]:
    """What the workers' status line last saw (#822); when nothing was, say
    whether the status line is even given to them."""
    read = claude_quota(settings.claude_quota_file, now)
    if week := read["seven_day"]:  # where the week is heading (#848, #864)
        week["projected_percent"] = projection(
            week["used_percent"], week["seen_at"], week["resets_at"], slope
        )
        week["slope"] = slope_said(slope)
    if read["error"] and not settings.claude_statusline:
        read["error"] += texts.STATUSLINE_OFF
    return read


def memory_total_mb(meminfo: Path) -> int | None:
    try:
        match = _MEM_TOTAL.search(meminfo.read_text())
    except OSError:
        return None
    return int(match.group(1)) // 1024 if match else None


def _disk(runner: Runner, path: Path) -> tuple[int | None, int | None]:
    """The filesystem the worktrees live on; unknown on any failure."""
    found = filesystem(runner, path)
    return (found.available_kb, found.total_kb) if found else (None, None)
