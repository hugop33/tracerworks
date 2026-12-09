"""Command-line entry point: one `tracerworks` command = one reading of the world.

Split like the other tools: `run` takes an `Env` (the process runner, the
clock, the streams), so every command is reachable in a unit test with recorded
outputs and no tmux; `main` hands over the real ones.

Exit codes: 0 done; 1 refused (a guard said no, a message was not received —
the reason is on stderr); 2 argparse's usage error; 3 the world could not be
read or written (a command that had to succeed failed).
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import functools
import io
import json
import os
import sqlite3
import sys
import threading
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, Any, cast

from tracerworks import (
    background,
    chains,
    chantier_state,
    ci_revival,
    conflict_runs,
    conflicts,
    false_conflicts,
    flaky_bugs,
    level,
    locked,
    low_memory,
    machine_red,
    merge_queue,
    nudges,
    order,
    overdue,
    projects,
    session_death,
    store,
    texts,
    waits,
    worktree_watch,
)
from tracerworks.alerts import AlertError, telegram
from tracerworks.backup import KEEP_DAYS, BackupError, take
from tracerworks.build_cache import BuildCache
from tracerworks.carry import carried_of, carry, issue_labels
from tracerworks.chains import Chain
from tracerworks.cleanup import (
    RED_MARKER,
    RED_MESSAGE,
    BaseBranch,
    Checks,
    OpenTickets,
    close_spec,
    commented,
    keep_spec_open,
    may_park,
    merged_pull_request,
    open_pull_request,
    post_usage,
    pull_checks,
    red_comment,
    remove_worktree,
    shells_running,
    spec_pulls,
    ticket_refs,
    usage_comment,
    usage_posted,
    why_kept,
)
from tracerworks.conventions import Scopes, slugify
from tracerworks.delivery import build_delivery
from tracerworks.disk import describe_size, size_kb
from tracerworks.errors import Refused
from tracerworks.events import SNAPSHOT, Hub, Watch
from tracerworks.frontier import (
    BodyRules,
    Candidate,
    Wait,
    in_flight_wait,
    parse_issues,
)
from tracerworks.git import dirty_paths
from tracerworks.github import (
    SpecIssue,
    is_closed,
    last_reopened_at,
    open_issues_payload,
    runner_status,
    view_issue,
)
from tracerworks.guards import (
    Reading,
    admission,
    next_chantier,
    no_candidate,
    read_machine,
)
from tracerworks.machine import CHANTIER, Machine
from tracerworks.machine import load as load_machine
from tracerworks.machine_red import FailedRun
from tracerworks.mcp import Door, Outcome, Server
from tracerworks.measures import build_measures, span_of
from tracerworks.memory import release_memory
from tracerworks.messaging import WAIT_IDLE_SECONDS, NotIdleError
from tracerworks.observe import (
    Worker,
    WorkerState,
    asking_specs,
    available_memory_mb,
    observe_workers,
    pending_field,
    read_worktrees,
    resting_specs,
)
from tracerworks.parking import (
    AGAIN,
    Parked,
    PullState,
    after_rerun,
    again_text,
    due_on_open,
    failed_runs,
    forget,
    fresh_mark,
    in_resume_grace,
    latest_session,
    machine_due,
    mark_refused,
    mark_rerun,
    mark_resumed,
    park,
    pull_state,
    readable_parked,
    rerun_due,
    rerun_failed,
    resume_text,
    run_attempt,
    told_of,
    unanswered,
)
from tracerworks.primer import primer
from tracerworks.process import (
    CommandError,
    Runner,
    checked,
    one_at_a_time,
    read_once,
    run_process,
    with_deadlines,
)
from tracerworks.providers import CLAUDE, PROVIDERS, Provider
from tracerworks.quality import build_quality
from tracerworks.query import (
    QueryError,
    as_json,
    as_table,
    describe_schema,
    query,
    schema,
)
from tracerworks.queue_watch import QueueWatch
from tracerworks.quotas import actions_cache, record_statusline, state_defaults
from tracerworks.recorder import CpuReading, Recorder, record_chantier
from tracerworks.relauncher import RELAUNCHER_LOG_LINES, cap_log
from tracerworks.report import (
    describe_quota,
    describe_saved,
    machine_json,
    machine_line,
    render_json,
    render_text,
)
from tracerworks.routing import CODEX_CLOSED
from tracerworks.runtime.tmux import Tmux
from tracerworks.runtime.tmux_worktree import NoWorkerError, TmuxWorktreeRuntime
from tracerworks.self_update import (
    LISTED,
    Installed,
    MachineInstalled,
    app_dir,
    commits,
    machine_update,
    self_update,
    short,
)
from tracerworks.serve import (
    QUICK_IDLE_TTL,
    QUICK_TTL,
    Dashboard,
    Defaults,
    LocalReading,
    SecretError,
    SnapshotCache,
    Star,
    make_server,
    read_secret,
    watch_base,
)
from tracerworks.service import install_service
from tracerworks.settings import ConfigError, Settings
from tracerworks.snapshot import (
    build_local,
    build_machine_local,
    build_machine_snapshot,
    build_snapshot,
    kept_of,
    queue_columns,
    quick_snapshot,
    unread_specs,
)
from tracerworks.state_file import (
    InForce,
    State,
    StateFileError,
    assign,
    load,
    machine_defaults,
    project_choices,
    project_defaults,
    say_ignored,
    update,
)
from tracerworks.state_file import in_force as read_in_force
from tracerworks.store import SCHEMA_VERSION, StoreError
from tracerworks.strays import strays as find_strays
from tracerworks.trends import Pace, build_trends
from tracerworks.usage import ChantierUsage, Tokens, chantier_usage
from tracerworks.worktrees import prepare

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_BROKEN = 3
#: `serve` before a history base newer than itself (#2156): its unit restarts
#: it, on the version installed
EXIT_NEWER_BASE = 2
#: How often `serve` reads the history base's schema version.
BASE_WATCH_S = 60.0


@dataclass
class Env:
    """`settings`: the project a command works on — the machine's values in
    it; `machine`: every project it serves (None: that one alone)."""

    settings: Settings
    runner: Runner = run_process
    now: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep
    stdin: IO[bytes] = field(default_factory=lambda: sys.stdin.buffer)
    out: IO[str] = field(default_factory=lambda: sys.stdout)
    err: IO[str] = field(default_factory=lambda: sys.stderr)
    machine: Machine | None = None
    #: the machine's guards as this pass read them (spec tracerworks-dev#3);
    #: None: each admission reads its project's
    reading: Reading | None = None

    @property
    def served(self) -> Machine:
        return self.machine or Machine.alone(self.settings)

    @property
    def tmux(self) -> Tmux:
        return Tmux(self.runner, self.settings.tmux_session, self.settings.tmux_socket)

    def window(self, spec: int) -> str:
        return self.settings.conventions.window_name(spec)

    def say(self, text: str) -> None:
        print(text, file=self.out, flush=True)

    def refuse(self, text: str) -> int:
        """Print a refusal; commands raise `Refused` and `run` calls this."""
        print(texts.REFUSED.format(text=text), file=self.err, flush=True)
        return EXIT_REFUSED


def in_force(env: Env) -> InForce:
    """The state file read once for a pass (spec tracerworks-dev#123): every
    reader — `start-next`, `start`, `clean`'s queue, `status`, the snapshot
    and the local reading — takes each project's settings in force from it
    (`InForce.of`), never its project file's alone. A project the machine
    does not serve is set aside, said once; a file that cannot be trusted
    stops the reader (StateFileError)."""
    path = env.settings.state_file
    reading = read_in_force(path, env.served.slugs)
    say_ignored(reading, path, lambda line: print(line, file=env.err, flush=True))
    return reading


def cmd_status(env: Env, args: argparse.Namespace) -> int:
    """The workers, the order, the merge queue, then the machine. On a
    machine of several projects without `--project` (spec tracerworks-dev#3):
    each project, its chantiers counted against the others', then the
    machine once — its runners, memory, provider and quota."""
    served = env.served
    several = served.several and args.project is None
    force = in_force(env)
    state = force.state
    envs = [
        replace(env, settings=force.of(p))
        for p in (served.projects if several else (env.settings,))
    ]
    seen = [observe_workers(e.runner, e.settings, e.tmux) for e in envs]
    if several:
        reading = read_machine(env.runner, served.projects)
        runner, memory = reading.runner, reading.memory_mb
    else:
        settings = env.settings
        runner = runner_status(env.runner, settings.runner_name, settings.github_repo)
        memory = available_memory_mb(settings.meminfo)
    parked = [parked_records(e) for e in envs]
    shops = [
        order_view(e, state, workers, records)
        for e, workers, records in zip(envs, seen, parked, strict=True)
    ]
    if several:
        shops = _counted_together(envs, shops)
    parts = [
        _status_part(e, workers, records, shop)
        for e, workers, records, shop in zip(envs, seen, parked, shops, strict=True)
    ]
    if args.json:
        rendered = [
            json.loads(
                render_json(
                    part.workers, runner, memory, state, part.sizes, part.parked,
                    part.shop, part.queue, part.states, part.entered, part.nudged,
                    part.levels, machine=not several,
                )
            )
            for part in parts
        ]  # fmt: skip
        if not several:
            env.say(json.dumps(rendered[0], ensure_ascii=False, indent=2))
            return EXIT_OK
        machine = machine_json(runner, memory, state)
        projects = [
            {"slug": e.settings.slug, "repo": e.settings.github_repo, **one}
            for e, one in zip(envs, rendered, strict=True)
        ]
        env.say(
            json.dumps(
                {"projects": projects, "machine": machine},
                ensure_ascii=False,
                indent=2,
            )
        )
        return EXIT_OK
    for e, part in zip(envs, parts, strict=True):
        if several:
            env.say(
                texts.STATUS_PROJECT.format(
                    slug=e.settings.slug, repo=e.settings.github_repo
                )
            )
        env.say(
            render_text(
                part.workers, runner, memory, state, env.now(), part.sizes,
                part.parked, part.shop, part.queue, part.states, part.entered,
                part.nudged, part.levels, machine=not several,
            )
        )  # fmt: skip
        for line in conflict_lines(e, memory_line=not several):
            env.say(line)
    if several:
        env.say(texts.STATUS_MACHINE)
        if state.queue_paused:
            env.say(texts.QUEUE_PAUSED_LINE)
        env.say(machine_line(runner, memory, state))
        for line in conflict_lines(env, memory_line=True, history=False):
            env.say(line)
    return EXIT_OK


@dataclass(frozen=True)
class _StatusPart:
    """What `status` says of one project."""

    workers: list[Worker]
    sizes: dict[int, int | None]
    parked: Mapping[int, Parked]
    shop: order.Factory | None
    queue: Any
    states: dict[int, chantier_state.State]
    entered: dict[int, int]
    nudged: dict[int, str]
    levels: dict[int, dict[str, Any]]


def _status_part(
    env: Env,
    workers: list[Worker],
    parked: Mapping[int, Parked],
    shop: order.Factory | None,
) -> _StatusPart:
    sizes = {
        w.spec: size_kb(env.runner, w.worktree.path) for w in workers if w.worktree
    }
    queue = merge_queue.readable_view(env.settings)
    moving = chantier_state.queue_states(queue)
    held = chantier_state.held_states(queue)
    in_conflict = conflicted_pulls(env)
    red = parked_red(env, [w.spec for w in workers if w.spec in parked])
    states = {
        w.spec: chantier_state.derive(
            chantier_state.worker_facts(
                w, parked, shop, moving, None,
                ci_red=w.spec in red,
                conflicting=w.spec in parked and parked[w.spec].pull in in_conflict,
                held=held,
                exhausted=red.get(w.spec) == chantier_state.CAUSE_PARKED_EXHAUSTED,
            )
        )
        for w in workers
    }  # fmt: skip
    specs = [w.spec for w in workers]
    return _StatusPart(
        workers, sizes, parked, shop, queue, states, entered_states(env, specs),
        last_nudges(env, specs), levels_of(env, workers),
    )  # fmt: skip


def _counted_together(
    envs: Sequence[Env], shops: Sequence[order.Factory | None]
) -> list[order.Factory | None]:
    """Each project's order with the others' chantiers counted (spec
    tracerworks-dev#3); an order unreadable stays unknown."""
    others = order.elsewhere(
        [
            order.held_by(e.settings.slug, shop) if shop is not None else ()
            for e, shop in zip(envs, shops, strict=True)
        ]
    )
    return [
        None
        if shop is None
        else dataclasses.replace(shop, elsewhere=theirs, slug=e.settings.slug)
        for e, shop, theirs in zip(envs, shops, others, strict=True)
    ]


def conflicted_pulls(env: Env) -> set[int]:
    """The pull requests in conflict as `serve`'s last pass read them (its
    open episodes, #1791) — `status` calls no GitHub (30/10, #2137); none,
    said, when the base cannot be read."""
    try:
        with closing(store.connect(env.settings.history_db)) as db:
            return set(conflicts.open_episodes(db, env.settings.github_repo))
    except order.BASE_ERRORS as exc:
        print(texts.HISTORY_UNREADABLE.format(error=exc), file=env.err, flush=True)
        return set()


def parked_red(env: Env, specs: list[int]) -> dict[int, str]:
    """The parked chantiers `serve`'s last pass read red (#2175), by its
    rule: « red », never « light check »; none, said, when the base cannot
    be read."""
    try:
        with closing(store.connect(env.settings.history_db)) as db:
            return chantier_state.parked_red(db, env.settings.github_repo, specs)
    except order.BASE_ERRORS as exc:
        print(texts.HISTORY_UNREADABLE.format(error=exc), file=env.err, flush=True)
        return {}


def conflict_lines(
    env: Env, memory_line: bool = True, history: bool = True
) -> list[str]:
    """The conflicts no worker carries (#1791), as the alert says them, and
    the machine's reds re-run of the last hours (#1792), and their re-run
    held while the memory is low (#2096); nothing from the history, said, when
    its base cannot be read. On a machine of several projects (spec
    tracerworks-dev#3) the memory is said once (`memory_line`), the history
    of each project with it (`history`)."""
    short = low_memory.short(env.settings.meminfo) if memory_line else None
    held = [] if short is None else [texts.STATUS_RERUN_WAITS_MEMORY.format(mb=short)]
    if not history:
        return held
    now = env.now()
    project = env.settings.github_repo
    try:
        with closing(store.connect(env.settings.history_db)) as db:
            found = conflicts.silent(db, project)
            reruns = machine_red.recent(
                db, project, now, functools.partial(run_attempt, env.runner, project)
            )  # #1792, #1919
    except order.BASE_ERRORS as exc:
        print(texts.HISTORY_UNREADABLE.format(error=exc), file=env.err, flush=True)
        return held
    return [
        *held,
        *(
            texts.CONFLICT_STATUS.format(pull=pull, minutes=int(now - since) // 60)
            for pull, since in found
        ),
        *(shown.text for shown in reruns),
    ]


def nudge_words(
    db: sqlite3.Connection, project: str, specs: list[int]
) -> dict[int, str]:
    """Each worker's last nudge (#1789), in the words `status` and the
    workshop share."""
    said = {}
    for spec in specs:
        before = nudges.history(db, project, spec)
        words = nudges.describe(nudges.last(db, project, spec), len(before))
        if words is not None:
            said[spec] = words
    return said


def last_nudges(env: Env, specs: list[int]) -> dict[int, str]:
    """Nothing, said, when the history base cannot be read."""
    try:
        with closing(store.connect(env.settings.history_db)) as db:
            return nudge_words(db, env.settings.github_repo, specs)
    except order.BASE_ERRORS as exc:
        print(texts.HISTORY_UNREADABLE.format(error=exc), file=env.err, flush=True)
        return {}


def entered_states(env: Env, specs: list[int]) -> dict[int, int]:
    """When each chantier entered its state, as `serve` recorded it (#1729);
    nothing, said, when the history base cannot be read."""
    try:
        with closing(store.connect(env.settings.history_db)) as db:
            return chantier_state.since(db, env.settings.github_repo, specs)
    except order.BASE_ERRORS as exc:
        print(texts.HISTORY_UNREADABLE.format(error=exc), file=env.err, flush=True)
        return {}


def cmd_history(env: Env, args: argparse.Namespace) -> int:
    """A chantier's history (#1729): each change of its state, its cause."""
    try:
        with closing(store.connect(env.settings.history_db)) as db:
            history = chantier_state.steps(db, env.settings.github_repo, args.spec)
        deaths = session_death.deaths(env.settings).get(args.spec, [])
    except order.BASE_ERRORS as exc:
        raise Refused(texts.HISTORY_UNREADABLE.format(error=exc)) from exc
    if not history and not deaths:
        env.say(texts.HISTORY_NONE.format(spec=args.spec))
        return EXIT_OK
    said = chantier_state.describe_history(history, args.spec) if history else []
    lines = [(step.at, line) for step, line in zip(history, said, strict=True)]
    # each death of its session, and its resume (spec tracerworks-dev#24)
    for death in deaths:
        lines.append(
            (
                death.died_at,
                texts.HISTORY_DEATH.format(
                    when=order.describe_when(death.died_at), cause=death.said_cause
                ),
            )
        )
        if death.resumed_at is not None:
            when = order.describe_when(death.resumed_at)
            back = texts.HISTORY_DEATH_RESUMED.format(when=when, cause=death.said_cause)
            lines.append((death.resumed_at, back))
    for _, line in sorted(lines, key=lambda pair: pair[0]):
        env.say(line)
    return EXIT_OK


def order_view(
    env: Env, state: State, workers: list[Worker], parked: Mapping[int, Parked]
) -> order.Factory | None:
    """The factory's order as recorded (#1823) — nothing written; None,
    said, when the base cannot be read."""
    try:
        found = order.recorded(env.settings)
    except order.BASE_ERRORS as exc:
        print(texts.ORDER_UNREADABLE.format(error=exc), file=env.err, flush=True)
        return None
    for spec in order.stale(found.aside, workers):
        del found.aside[spec]  # `start-next` forgets it first
    factory, _ = order.arrange(
        workers, parked, found.aside, found.entered, env.settings.in_flight,
        state.max_workers, env.now(), found.place_waits, twice=found.twice,
    )  # fmt: skip
    return factory


def leave(env: Env, spec: int) -> None:
    """A stopped or cleaned chantier leaves the order (#1823), said."""
    try:
        if spec not in order.entries(env.settings):
            return
        order.leave(env.settings, spec)
    except order.BASE_ERRORS as exc:
        print(texts.ENTRY_NOT_FORGOTTEN.format(n=spec, error=exc), file=env.err)
        return
    env.say(texts.LEFT.format(n=spec))


RESUME_TEXT = (
    "Reprise après une pause demandée par {operator} : reprends le chantier là où tu"
    " l'as laissé. Relis d'abord l'état réel (git status, git log, le ticket de"
    " tête et ses commentaires sur GitHub) avant d'agir."
)

WIP_REQUEST = (
    "{operator} demande l'arrêt du chantier #{n}. Avant tout : fais un commit"
    " `wip: <ce qui est en cours, ce qui reste>` de tout le travail non commité"
    " (fichiers non suivis compris), pousse la branche (git push -u {remote} HEAD),"
    " puis attends sans rien commencer d'autre."
)


def runtime(env: Env) -> TmuxWorktreeRuntime:
    return TmuxWorktreeRuntime(
        env.runner, env.settings, env.tmux, env.sleep, env.now, err=env.err
    )


def live_worker(env: Env, spec: int) -> Worker:
    """The worker whose provider is alive in its window — or a refusal."""
    worker = runtime(env).status(spec)
    if worker is None or worker.window is None:
        raise Refused(texts.NO_WINDOW.format(window=env.window(spec)))
    if worker.state is WorkerState.DEAD:
        raise Refused(texts.DEAD_WINDOW.format(window=env.window(spec)))
    return worker


def stamp(env: Env) -> str:
    return datetime.fromtimestamp(env.now()).strftime("%d/%m %Hh%M")


def deliver(env: Env, spec: int, text: str, wait_idle: bool = False) -> None:
    """Send and verify, or refuse saying what was seen."""
    live_worker(env, spec)
    try:
        delivery = runtime(env).send(spec, text, stamp(env), wait_idle)
    except (NotIdleError, NoWorkerError) as exc:
        raise Refused(str(exc)) from exc
    said = {
        "window": env.window(spec),
        "marker": delivery.marker,
        "trace": "; ".join(delivery.attempts),
    }
    if not delivery.received:
        raise Refused(texts.NOT_RECEIVED.format(**said))
    env.say(texts.RECEIVED.format(**said))


def read_text(env: Env, file: Path | None) -> str:
    data = file.read_bytes() if file is not None else env.stdin.read()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = ""
    if not text.strip():
        source = str(file) if file is not None else "stdin"
        raise Refused(texts.EMPTY_MESSAGE.format(source=source))
    return text


def cmd_message(env: Env, args: argparse.Namespace) -> int:
    deliver(env, args.spec, read_text(env, args.file), args.wait_idle)
    return EXIT_OK


def cmd_pause(env: Env, args: argparse.Namespace) -> int:
    live_worker(env, args.spec)
    env.tmux.send_keys(env.window(args.spec), "Escape")
    env.say(texts.PAUSED.format(window=env.window(args.spec)))
    return EXIT_OK


def cmd_resume(env: Env, args: argparse.Namespace) -> int:
    text = RESUME_TEXT.format(operator=env.settings.operator)
    if args.file is not None:
        text = f"{text}\n\n{read_text(env, args.file).strip()}"
    deliver(env, args.spec, text)
    return EXIT_OK


def admit(
    env: Env, state: State, *, over_cap: bool, room: str | None = None
) -> Provider:
    """The provider a new worker gets, or a refusal saying why none may start.

    The guards hold for `start` as for `start-next`: architecture §10 says
    « no new worker », whoever asks.
    """
    chosen = admission(
        env.runner,
        env.settings,
        state,
        env.now(),
        runtime(env).launch_blocker,
        over_cap=over_cap,
        room=room,
        reading=env.reading,
    )
    if chosen.provider is None:
        raise Refused(chosen.reason)
    env.say(chosen.reason)
    return chosen.provider


def factory(
    env: Env,
    state: State,
    observed: list[Worker],
    parked: Mapping[int, Parked],
    elsewhere: tuple[order.Held, ...] = (),
) -> order.Factory:
    """The factory's order (#1823), the chantiers in flight without an entry
    entered and said. A base that cannot be read refuses: an unknown order
    is never room. `elsewhere`: the machine's other projects' chantiers."""
    try:
        base = order.recorded(env.settings)
    except order.BASE_ERRORS as exc:
        raise Refused(texts.ORDER_UNREADABLE.format(error=exc)) from exc
    for spec in order.stale(base.aside, observed):
        forget_aside(env, spec, texts.ASIDE_STALE.format(n=spec))
        del base.aside[spec]
    found, added = order.arrange(
        observed, parked, base.aside, base.entered, env.settings.in_flight,
        state.max_workers, env.now(), base.place_waits,
        env.settings.project_in_flight, base.twice,
    )  # fmt: skip
    several = env.served.several
    found = dataclasses.replace(
        found, elsewhere=elsewhere, slug=env.settings.slug if several else ""
    )
    for spec in added:
        enter(env, spec, texts.ENTERED_AUTO)
    for spec in base.place_waits.keys() - found.place_waits.keys():
        forget_wait(env, spec)  # in flight again: it has its place
    return found


def held_elsewhere(env: Env, state: State) -> tuple[order.Held, ...]:
    """The machine's other projects' chantiers in flight (spec
    tracerworks-dev#3), read without writing anything; a base that cannot
    be read refuses, as the project's own order does."""
    held: list[order.Held] = []
    for project in env.served.projects:
        if project.slug == env.settings.slug:
            continue
        project = InForce(state).of(project)  # its limit in force (spec #123)
        other = replace(env, settings=project)
        observed = observe_workers(other.runner, project, other.tmux)
        try:
            base = order.recorded(project)
        except order.BASE_ERRORS as exc:
            raise Refused(texts.ORDER_UNREADABLE.format(error=exc)) from exc
        found, _ = order.arrange(
            observed, parked_records(other), base.aside, base.entered,
            project.in_flight, state.max_workers, env.now(),
        )  # fmt: skip
        held += order.held_by(project.slug, found)
    return tuple(held)


def enter(env: Env, spec: int, how: str = "") -> None:
    """Written and said; a base that fails is said, never a reason to stop:
    the next pass enters a chantier found without an entry."""
    try:
        order.enter(env.settings, spec, env.now())
    except order.BASE_ERRORS as exc:
        print(
            texts.ENTRY_NOT_WRITTEN.format(n=spec, error=exc), file=env.err, flush=True
        )
        return
    env.say(texts.ENTERED.format(n=spec, how=how))


def open_spec(env: Env, spec: int) -> SpecIssue:
    found = view_issue(env.runner, spec, env.settings.github_repo)
    if found is None:
        raise Refused(texts.NO_SUCH_ISSUE.format(n=spec))
    if not found.open:
        raise Refused(texts.ISSUE_CLOSED.format(n=spec))
    return found


def cmd_start(env: Env, args: argparse.Namespace) -> int:
    spec: int = args.spec
    workers = observe_workers(env.runner, env.settings, env.tmux)
    worker = next((w for w in workers if w.spec == spec), None)
    if worker is not None and worker.window is not None:
        raise Refused(
            texts.WINDOW_EXISTS.format(
                window=env.window(spec), state=worker.state.value
            )
        )
    found = open_spec(env, spec)
    force = in_force(env)
    state = force.state
    env = replace(env, settings=force.of(env.settings))
    if env.served.several:  # the machine's limits and guards
        env = replace(env, reading=read_machine(env.runner, env.served.projects))
    elsewhere = held_elsewhere(env, state)
    found_order = factory(env, state, workers, parked_records(env), elsewhere)
    room = found_order.why_full(spec, over_limit=args.over_limit)
    try:
        provider = admit(env, state, over_cap=args.over_cap, room=room)
    except Refused as exc:
        if room is None or spec in found_order.roles:
            raise
        raise Refused(wait_for_place(env, spec, str(exc))) from exc
    return launch(env, found, worker, provider, head=None)


def wait_for_place(env: Env, spec: int, refusal: str) -> str:
    """The order refused `spec`: it waits for a place (#2118), and the
    refusal says so; a base that fails says it will not come back."""
    try:
        order.wait_for_place(env.settings, spec, env.now())
    except order.BASE_ERRORS as exc:
        print(texts.PLACE_WAIT_NOT_WRITTEN.format(n=spec, error=exc), file=env.err)
        return refusal
    reason = refusal.replace(texts.WAITS_FOR_A_PLACE, "", 1)
    return texts.PLACE_WAITS.format(reason=reason, n=spec)


def forget_deaths(env: Env, spec: int) -> None:
    """A new session by `start` (spec tracerworks-dev#24): its deaths count
    no more. A base that fails is said."""
    try:
        session_death.forget(env.settings, spec)
    except order.BASE_ERRORS as exc:
        print(texts.ENDED_NOT_FORGOTTEN.format(n=spec, error=exc), file=env.err)


def forget_wait(env: Env, spec: int, said: str | None = None) -> None:
    """No longer waiting for a place: relaunched, closed, stopped or
    removed. A base that fails is said."""
    try:
        order.forget_place_wait(env.settings, spec)
    except order.BASE_ERRORS as exc:
        print(texts.PLACE_WAIT_NOT_FORGOTTEN.format(n=spec, error=exc), file=env.err)
        return
    if said is not None:
        env.say(said)


def launch(
    env: Env,
    spec: SpecIssue,
    worker: Worker | None,
    provider: Provider,
    head: str | None,
    chain: Chain | None = None,
) -> int:
    """Worktree, branch, primer, then the runtime's spawn; it enters the order.
    `chain`: a new branch starts from its parent's head as read — the one
    written and told, even if the parent moved since (spec
    tracerworks-dev#59); a branch that exists is resumed as it is, without
    the chain."""
    parent_ref = chain.pull.head if chain else None
    prepared = prepare(
        env.runner,
        env.settings,
        spec.number,
        slugify(spec.title),
        worker.worktree if worker else None,
        base=parent_ref,
    )
    if prepared.resuming:
        chain = None
    blocker = runtime(env).guard_blocker(spec.number)
    if blocker is not None:
        raise Refused(blocker)
    labels = issue_labels(env.runner, env.settings.github_repo, spec.number)
    carried = carried_of(labels, env.settings.carried_labels)
    chosen = level.choose(labels, env.settings.level)
    text = primer(
        env.settings.github_repo,
        spec.number,
        spec.title,
        prepared.branch,
        provider.name,
        env.settings.primer_rules,
        resuming=prepared.resuming,
        head=head,
        carried=carried,
        scratch=env.settings.conventions.scratch_path(spec.number),
        trusted=env.settings.trusted_logins,
        parent=chain,
        base=env.settings.base_branch,
    )
    env.settings.cache_dir.mkdir(parents=True, exist_ok=True)
    primer_file = env.settings.cache_dir / f"primer-{spec.number}.md"
    primer_file.write_text(text, encoding="utf-8")
    base = env.settings.base_ref
    if chain is not None:
        where = f"{env.settings.remote}/{chain.pull.branch}"
        base = texts.CHAIN_BASE.format(branch=where, sha=chain.pull.head[:9])
    how = texts.RESUMED if prepared.resuming else texts.CREATED_FROM.format(base=base)
    env.say(
        texts.PREPARED.format(
            n=spec.number,
            path=prepared.path,
            branch=prepared.branch,
            how=how,
            primer=primer_file,
        )
    )
    runtime(env).spawn(spec.number, provider, text, chosen)
    _record_level(env, spec.number, chosen)
    if chain is not None:
        _record_chain(env, spec.number, prepared.branch, chain)
    env.say(runtime(env).github_auth(spec.number))
    try:
        forget(env.settings, spec.number)  # a new session: nothing to resume
    except (OSError, sqlite3.Error, StoreError) as exc:
        print(texts.FORGET_FAILED.format(n=spec.number, error=exc), file=env.err)
    forget_aside(env, spec.number)
    forget_wait(env, spec.number)
    forget_deaths(env, spec.number)
    env.say(
        texts.LAUNCHED.format(
            window=env.window(spec.number),
            provider=provider.name,
            level=chosen.describe(),
        )
    )
    enter(env, spec.number)
    return EXIT_OK


def cmd_start_next(env: Env, args: argparse.Namespace) -> int:
    """One action per pass, the most urgent first (#1823): a parked red
    resumed (a free session, or one it preempts), else a chantier set aside
    resumed, else a spec waiting for a place (#2118), else a new chantier
    under the limit. Never over the quota cap, never a stopped chantier
    unless `start` asked for it: those are explicit.

    One pass for the whole machine (spec tracerworks-dev#3): each step tries
    every project before the next step, under the machine's limits; a new
    chantier is each project's own candidate, the machine choosing between
    them — `priority` first, then the project with the fewest chantiers in
    flight, then the one that launched the least recently. `--project`: that
    project alone acts, the others still count. On several projects every
    line names its project, or the machine."""
    cap_log(env.settings.relauncher_log, keep=RELAUNCHER_LOG_LINES)  # #2288
    served = env.served
    several = served.several
    machine_env = _tagged(env, MACHINE_TAG) if several else env
    try:
        return _machine_pass(env, machine_env, served, args.project)
    except _RefusedIn as exc:
        return exc.env.refuse(str(exc.refusal))
    except Refused as exc:
        if not several:
            raise
        return machine_env.refuse(str(exc))


#: The name of a line of the machine, not of one project (spec tracerworks-dev#3).
MACHINE_TAG = "machine"


@dataclass
class Shop:
    """One project of the machine, as a pass reads it (spec tracerworks-dev#3):
    its env (its lines named after it), its workers, its parked chantiers and
    its order."""

    env: Env
    observed: list[Worker]
    parked: dict[int, Parked] = field(default_factory=dict)
    found: order.Factory | None = None
    #: its chantiers whose session ended, their deaths waiting for a resume
    deaths: dict[int, session_death.Death] = field(default_factory=dict)

    @property
    def slug(self) -> str:
        return self.env.settings.slug

    @property
    def factory(self) -> order.Factory:
        assert self.found is not None, "the order is read after the pause"
        return self.found


class _RefusedIn(Exception):
    """A project's refusal in the machine's pass: said in its name."""

    def __init__(self, env: Env, refusal: Refused) -> None:
        super().__init__(str(refusal))
        self.env, self.refusal = env, refusal


class _Named(io.TextIOBase):
    """Every line begins with its project's name (spec tracerworks-dev#3):
    the relauncher's journal says whose each line is."""

    def __init__(self, inner: IO[str], name: str) -> None:
        self._inner, self._tag, self._fresh = inner, f"[{name}] ", True

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        for piece in text.splitlines(keepends=True):
            if self._fresh:
                self._inner.write(self._tag)
            self._inner.write(piece)
            self._fresh = piece.endswith("\n")
        return len(text)

    def flush(self) -> None:
        self._inner.flush()


def _tagged(env: Env, name: str) -> Env:
    return replace(
        env,
        out=cast(IO[str], _Named(env.out, name)),
        err=cast(IO[str], _Named(env.err, name)),
    )


def _machine_pass(env: Env, machine_env: Env, served: Machine, only: str | None) -> int:
    # each project's settings in force: its file's, under what the Settings
    # tab set for it on the machine (spec tracerworks-dev#64), read each pass
    force = in_force(env)
    state = force.state
    several = served.several
    reading = read_machine(env.runner, served.projects) if several else None
    shops = [
        Shop(project_env, observe_workers(env.runner, project, project_env.tmux))
        for project in served.projects
        for project_env in [
            replace(
                _tagged(env, project.slug) if several else env,
                settings=force.of(project),
                reading=reading,
            )
        ]
    ]
    acting = [shop for shop in shops if only is None or shop.slug == only]
    over = _over_since(env, shops, state.max_workers)
    for shop in acting:
        if _memory_back(shop.env, shop.observed) is not None:
            return EXIT_OK
    for shop in acting:
        _nudge_askers(shop.env, shop.observed)  # takes no session, holds back nothing
    if state.queue_paused:  # the Settings tab's (#2192): `start <n>` still starts
        raise Refused(texts.QUEUE_PAUSED)
    for shop in shops:
        shop.parked = parked_records(shop.env)
        shop.found = factory(shop.env, state, shop.observed, shop.parked)
    others = order.elsewhere([order.held_by(s.slug, s.factory) for s in shops])
    for shop, theirs in zip(shops, others, strict=True):
        shop.found = dataclasses.replace(shop.factory, elsewhere=theirs)
    for shop in acting:  # recorded before a red takes the pass
        try:
            shop.deaths = _deaths_seen(shop.env, shop.observed, shop.factory)
        except Refused as exc:
            raise _RefusedIn(shop.env, exc) from exc
    # a red preempting already: one action a pass
    if _each_red(state, shops, acting) is not None:
        return EXIT_OK
    if _lowered(env, shops, acting, over):
        return EXIT_OK
    for shop in sorted(
        acting, key=lambda s: _turn(s.factory, [*s.factory.set_aside, *s.deaths])
    ):
        if _step_of(
            shop, _resume_held, state, shop.observed, shop.factory, shop.deaths
        ):
            return EXIT_OK
    for shop in sorted(
        acting, key=lambda s: min(s.factory.place_waits.values(), default=sys.maxsize)
    ):
        if _step_of(shop, _start_waiting, state, shop.observed, shop.factory):
            return EXIT_OK
    return _start_new(machine_env, state, acting, several)


def _over_since(env: Env, shops: Sequence[Shop], sessions_max: int) -> int | None:
    """Since when the machine has had more chantiers in dev — windows, of
    every project — than sessions (spec tracerworks-dev#154): noted the
    first pass that sees it, forgotten the first that does not, read before
    anything may end the pass — a pause, the memory, a red — so that it is
    never left from an older time. None: at or under its limit, or the base
    unreadable (said): only a worker at rest is set aside then."""
    busy = sum(w.window is not None for shop in shops for w in shop.observed)
    try:
        if busy <= sessions_max:
            order.under_sessions(env.settings)
            return None
        return order.over_since(env.settings, env.now())
    except order.BASE_ERRORS as exc:
        print(texts.ORDER_UNREADABLE.format(error=exc), file=env.err, flush=True)
        return None


def _lowered(
    env: Env, shops: Sequence[Shop], acting: Sequence[Shop], since: int | None
) -> bool:
    """A lowered sessions limit applies itself (spec tracerworks-dev#154):
    while the machine has more chantiers in dev than sessions, the most
    recent of the whole machine is set aside, at a safe point — as a red
    preempts: never one resumed less than `order.HOLD` ago nor one waiting
    on its own job; its worker at rest, or the machine above its limit
    (`since`) for `order.PREEMPT_WAIT` already. Only an acting project's
    (`--project`). One a pass; a refusal said, the next one tried. True:
    one set aside."""
    found = shops[0].factory  # each project's sees the machine's sessions
    if found.sessions_busy <= found.sessions_max:
        return False
    mine = {shop.slug for shop in acting}
    jobs: Jobs = {}
    refused: set[int | order.Held] = set()
    here = shops[0]
    in_dev = entered_states(here.env, found.in_dev)
    by_spec = {w.spec: w for w in here.observed}
    others = {shop.slug: shop for shop in shops if shop is not here}

    def safe(spec: int) -> bool:
        return (
            here.slug in mine
            and spec not in refused
            and _safe_now(here.env, by_spec, in_dev, since, env.now(), jobs, spec)
        )

    def there(held: order.Held) -> bool:
        return (
            held.slug in mine
            and held not in refused
            and _safe_elsewhere(others, since, env.now(), jobs, held)
        )

    why = texts.SESSIONS_LOWERED.format(
        busy=found.sessions_busy, max=found.sessions_max
    )
    while chosen := found.over_sessions(safe, there):
        who = chosen[0]
        shop_env, worker = (
            _worker_elsewhere(others, who)
            if isinstance(who, order.Held)
            else (here.env, by_spec[who])
        )
        why_not = _set_aside(shop_env, worker, None, why=why)
        if why_not is None:
            return True
        shop_env.say(why_not)
        refused.add(who)
    return False


def _turn(found: order.Factory, specs: Collection[int]) -> int:
    """A project's turn at a step: its best ranked chantier there first —
    entries are times, the machine's ranks (a tie: the machine file's
    order). A spec waiting for a place goes by its request's time."""
    return min((found.entered.get(s, 0) for s in specs), default=sys.maxsize)


def _step_of(shop: Shop, step: Callable[..., int | None], *args: Any) -> bool:
    """A project's step: a refusal said in its name."""
    try:
        return step(shop.env, *args) is not None
    except Refused as exc:
        raise _RefusedIn(shop.env, exc) from exc


def _each_red(
    state: State, shops: Sequence[Shop], acting: Sequence[Shop]
) -> int | None:
    """Each project's best red, the machine's best ranked first; a red the
    machine refused keeps its place — nothing new passes before it — while
    another project's red may still take a session."""
    held: _RefusedIn | None = None
    for shop in sorted(acting, key=lambda s: _turn(s.factory, s.parked)):
        others = {o.slug: o for o in shops if o is not shop}
        try:
            done = _resume_red(
                shop.env, state, shop.observed, shop.factory, shop.parked, others
            )
        except Refused as exc:
            held = held or _RefusedIn(shop.env, exc)
            continue
        if done is not None:
            return done
    if held is not None:
        if len(shops) == 1:
            raise held.refusal
        raise held
    return None


def _start_new(
    machine_env: Env, state: State, acting: Sequence[Shop], several: bool
) -> int:
    """A new chantier: the machine's guards once, then each project with room
    gives its own candidate, and the machine chooses."""
    room = {shop.slug: shop.factory.why_full() for shop in acting}
    open_ = [shop for shop in acting if room[shop.slug] is None]
    first = (open_ or acting)[0]
    full = None if open_ else _why_full_everywhere(acting, several)
    provider = admit(
        replace(machine_env, settings=first.env.settings, reading=first.env.reading),
        state,
        over_cap=False,
        room=full,
    )
    found: list[tuple[Shop, Candidate]] = []
    for shop in open_:
        settings = shop.env.settings
        rules = BodyRules(settings.parent_keywords, settings.blocker_keywords)
        payload = open_issues_payload(shop.env.runner, settings.github_repo)
        candidate, skipped = next_chantier(
            shop.env.runner, settings, parse_issues(payload, rules), shop.observed
        )
        for reason in skipped:
            shop.env.say(texts.SKIPPED.format(reason=reason))
        if candidate is not None:
            found.append((shop, candidate))
    if not found:
        if not several:
            raise Refused(no_candidate(first.env.settings))
        raise Refused(
            texts.NO_CANDIDATE_ANYWHERE.format(
                each="; ".join(
                    f"{shop.slug}: {no_candidate(shop.env.settings)}" for shop in open_
                )
            )
        )
    shop, candidate = min(found, key=lambda f: _fair(f[0], f[1], acting))
    env = shop.env
    spec = open_spec(env, candidate.spec.number)
    if shop is not first:
        # its own repository's guards too: the workers' token, read against it
        blocker = runtime(env).launch_blocker(provider)
        if blocker is not None:
            raise _RefusedIn(env, Refused(blocker))
    head = f"#{candidate.head.number} — {candidate.head.title}"
    env.say(texts.HEAD_TICKET.format(n=spec.number, title=spec.title, head=head))
    workers = {w.spec: w for w in shop.observed}
    return launch(
        env, spec, workers.get(spec.number), provider, head=head, chain=candidate.chain
    )


def _record_chain(env: Env, n: int, branch: str, chain: Chain) -> None:
    """The chain in the base and the journal (spec tracerworks-dev#59); a
    base that fails is said, the launch done — the lock still protects."""
    pull = chain.pull
    env.say(
        texts.CHAINED.format(
            n=n, parent=chain.parent, branch=pull.branch, pull=pull.number,
            sha=pull.head[:9],
        )
    )  # fmt: skip
    try:
        with closing(store.connect(env.settings.history_db)) as db:
            chains.record(db, env.settings.github_repo, n, branch, chain, env.now())
    except (OSError, sqlite3.Error, StoreError) as exc:
        print(texts.CHAIN_NOT_WRITTEN.format(n=n, error=exc), file=env.err)


def _why_full_everywhere(acting: Sequence[Shop], several: bool) -> str:
    """Why no project may start a new chantier: the machine's reason once —
    every project reads the same —, or each project's when one is at its
    own limit."""
    reasons = [(shop.slug, shop.factory.why_full()) for shop in acting]
    if not several or not any(shop.factory.at_its_bound for shop in acting):
        return str(reasons[0][1])
    return "; ".join(f"{slug}: {why}" for slug, why in reasons)


def _fair(shop: Shop, candidate: Candidate, acting: Sequence[Shop]) -> tuple[Any, ...]:
    """Between projects: `priority` first, then the fewest chantiers in
    flight, then the least recent launch, then the machine file's order —
    no project waits for ever."""
    return (
        shop.env.settings.priority_label not in candidate.spec.labels,
        shop.factory.in_flight,
        _launched_last(shop),
        acting.index(shop),
    )


def _launched_last(shop: Shop) -> int:
    """When a project last launched: its latest entry in flight, or the last
    time `serve` saw one of its chantiers enter development — remembered
    once none is in flight any more; 0: never, or unknown."""
    found = shop.factory
    latest = max((found.entered.get(s, 0) for s in found.roles), default=0)
    settings = shop.env.settings
    try:
        with closing(store.connect(settings.history_db)) as db:
            (seen,) = db.execute(
                "SELECT coalesce(max(at), 0) FROM chantier_state"
                " WHERE project = ? AND phase = ?",
                (settings.github_repo, chantier_state.Phase.DEVELOPMENT.value),
            ).fetchone()
    except order.BASE_ERRORS:
        seen = 0
    return max(latest, int(seen))


def _start_waiting(
    env: Env, state: State, observed: list[Worker], found_order: order.Factory
) -> int | None:
    """Start the spec that waits for a place the longest (#2118), once the
    order has room for it; None: none. A closed spec stops waiting; a
    refusal of the guards keeps its place."""
    by_spec = {w.spec: w for w in observed}
    for i, spec in enumerate(found_order.waiting):
        why = found_order.why_full(spec)
        if why is not None:
            rank = order.ordinal(i + 1)
            env.say(texts.PLACE_WAIT_HELD.format(n=spec, rank=rank, reason=why))
            return None
        try:
            found = open_spec(env, spec)
        except Refused as exc:
            forget_wait(env, spec, texts.PLACE_WAIT_CLOSED.format(n=spec, why=exc))
            continue
        provider = admit(env, state, over_cap=False, room=None)
        since = order.describe_when(found_order.place_waits[spec])
        env.say(texts.PLACE_WAIT_DUE.format(n=spec, since=since))
        return launch(env, found, by_spec.get(spec), provider, head=None)
    return None


def _memory_back(env: Env, observed: Sequence[Worker]) -> int | None:
    """A worker that ended its turn waiting for memory (#1730) is told to go
    on once `[waits] memory_resume_mb` is available — the first, one per
    pass; nothing while the memory is short or unreadable."""
    waiting = [w for w in observed if w.waits_for_memory]
    memory = available_memory_mb(env.settings.meminfo) if waiting else None
    if not waiting or memory is None or memory < env.settings.waits.memory_resume_mb:
        return None
    spec = waiting[0].spec
    deliver(env, spec, waits.MEMORY_RESUME.format(mb=memory))
    env.say(texts.MEMORY_BACK.format(n=spec, mb=memory))
    return spec


def worktree_progress(env: Env, worker: Worker) -> str:
    """Its commit and its upstream's: a commit or a push changes it."""
    if worker.worktree is None:
        return "-"
    path = str(worker.worktree.path)
    shas = []
    for rev in ("HEAD", "@{upstream}"):
        result = env.runner(["git", "-C", path, "rev-parse", "--verify", "-q", rev])
        shas.append(result.stdout.strip() if result.ok else "-")
    return ":".join(shas)


def _nudge_askers(env: Env, observed: Sequence[Worker]) -> list[int]:
    """A worker at rest in development whose turn ended on a permission it
    need not ask is nudged (#1789): once an hour at most; the third without
    progress puts the human label on its spec instead. A base or GitHub that
    cannot be reached, a nudge not received: said, tried at the next pass."""
    settings, project = env.settings, env.settings.github_repo
    resting = [w for w in observed if w.rest is not None and w.window is not None]
    if not resting:
        return []
    acted = []
    try:
        with closing(store.connect(settings.history_db)) as db:
            for worker in resting:
                assert worker.rest is not None
                step = chantier_state.current(db, project, worker.spec)
                seen = nudges.Seen(
                    spec=worker.spec,
                    cause=step.cause if step is not None else None,
                    rested_at=worker.rest.at,
                    last_words=worker.rest.text,
                    progress=worktree_progress(env, worker),
                )
                if seen.cause != nudges.AT_REST or not nudges.asks_permission(
                    seen.last_words,
                    settings.waits.permission_ask,
                    settings.waits.decision,
                ):
                    seen = replace(seen, unsaved=_unfinished_at_rest(env, worker, step))
                before = nudges.history(db, project, worker.spec)
                gesture = nudges.decide(
                    seen,
                    before,
                    int(env.now()),
                    after_minutes=settings.waits.permission_ask_minutes,
                    asks=settings.waits.permission_ask,
                    decisions=settings.waits.decision,
                )
                if gesture is nudges.Gesture.NONE:
                    continue
                if _nudge(env, db, seen, before, gesture):
                    acted.append(worker.spec)
    except order.BASE_ERRORS as exc:
        print(texts.HISTORY_UNREADABLE.format(error=exc), file=env.err, flush=True)
    return acted


def _unfinished_at_rest(
    env: Env, worker: Worker, step: chantier_state.Step | None
) -> bool:
    """Known unsaved work behind an open PR, with no human hold (#2148).

    Never infer a free field or a safe Git state from an unreadable one.
    The worker finishes its own work; this pass never modifies its files.
    """
    settings = env.settings
    if (
        step is None
        or step.cause not in nudges.UNSAVED_CAUSES
        or worker.state is not WorkerState.WAITING
        or worker.window is None
        or worker.pending
        or worker.provider != CLAUDE.name
        or worker.waits_for_memory
        or worker.rest is None
        or env.now() - worker.rest.at < settings.waits.permission_ask_minutes * 60
        or worker.saved is None
        or worker.saved.everything_pushed
        or worker.worktree is None
        or not worker.worktree.branch
    ):
        return False
    pane = env.tmux.try_capture(env.window(worker.spec), escapes=True)
    if pane is None or pending_field(pane, CLAUDE) != "":
        return False
    try:
        if (
            open_pull_request(env.runner, settings.github_repo, worker.worktree.branch)
            is None
        ):
            return False
        issues = parse_issues(
            open_issues_payload(env.runner, settings.github_repo),
            BodyRules(settings.parent_keywords, settings.blocker_keywords),
        )
    except (CommandError, ValueError, TypeError, KeyError) as exc:
        env.say(texts.NUDGE_FAILED.format(n=worker.spec, error=exc))
        return False
    return not any(
        settings.human_label in issue.labels
        and (issue.number == worker.spec or issue.parent == worker.spec)
        for issue in issues
    )


def _nudge(
    env: Env,
    db: sqlite3.Connection,
    seen: nudges.Seen,
    before: Sequence[nudges.Sent],
    gesture: nudges.Gesture,
) -> bool:
    settings, project, n = env.settings, env.settings.github_repo, seen.spec
    now = int(env.now())
    vain = [s for s in before if s.progress == seen.progress]  # no progress since
    try:
        if gesture is nudges.Gesture.LABEL:
            argv = ["issue", "edit", str(n), "-R", project]
            label = [*argv, "--add-label", settings.human_label]
            checked(env.runner(["gh", *label]), "gh issue edit")
        else:
            message = nudges.UNSAVED_NUDGE if seen.unsaved else nudges.NUDGE
            deliver(env, n, message.format(label=settings.human_label))
    except (Refused, CommandError) as exc:
        env.say(texts.NUDGE_FAILED.format(n=n, error=exc))
        return False
    # the label is on: recorded at once, so that its removal by the operator
    # is an answer — a comment that then fails is said, never a second label
    outcome = "needs_human" if gesture is nudges.Gesture.LABEL else "sent"
    nudges.record(db, project, n, now, seen.progress, outcome)
    if gesture is nudges.Gesture.LABEL:
        body = nudges.give_up_comment(
            n,
            vain,
            seen.last_words or "",
            label=settings.human_label,
            window=env.window(n),
            session=settings.tmux_session,
            unsaved=seen.unsaved,
        )
        comment = ["gh", "issue", "comment", str(n), "-R", project, "--body-file", "-"]
        try:
            checked(env.runner(comment, stdin=body.encode("utf-8")), "gh issue comment")
        except CommandError as exc:
            env.say(texts.NUDGE_FAILED.format(n=n, error=exc))
        env.say(
            texts.NUDGE_LABELED.format(n=n, count=len(vain), label=settings.human_label)
        )
    else:
        count = len(vain) + 1
        message = texts.NUDGED_UNSAVED if seen.unsaved else texts.NUDGED
        env.say(message.format(n=n, count=count, most=nudges.GIVE_UP_AT - 1))
    return True


def parked_records(env: Env) -> dict[int, Parked]:
    """The parked chantiers (#1025); a base that cannot be read is said, and
    reads as « none parked »: a resume waits, nothing is invented."""
    records, error = readable_parked(env.settings)
    if error is not None:
        print(texts.PARKED_UNREADABLE.format(error=error), file=env.err, flush=True)
    return records


def _admit_resume(
    env: Env, state: State, refused: str, spec: int, *, machine: bool = True
) -> Provider:
    """A resume's guards — never the limit in flight, it is in flight — and its
    worktree's session guard (#1529), or a refusal that keeps its place:
    nothing new passes before it."""
    chosen = admission(
        env.runner,
        env.settings,
        state,
        env.now(),
        runtime(env).launch_blocker,
        over_cap=False,
        machine=machine,
        reading=env.reading,
    )
    if chosen.provider is None:
        reason = "; ".join(chosen.blocked) or chosen.reason
        raise Refused(texts.RESUME_REFUSED.format(what=refused, reason=reason))
    env.say(chosen.reason)
    if chosen.provider is not CLAUDE:
        raise Refused(texts.RESUME_WAITS_CLAUDE.format(what=refused))
    guard = runtime(env).guard_blocker(spec)
    if guard is not None:
        raise Refused(texts.RESUME_REFUSED.format(what=refused, reason=guard))
    return chosen.provider


def _resume_red(
    env: Env,
    state: State,
    observed: list[Worker],
    found_order: order.Factory,
    records: Mapping[int, Parked],
    elsewhere: Mapping[str, Shop] | None = None,
) -> int | None:
    """Reopen the best ranked parked session whose pull request needs its
    worker (#1025) — before anything else; None: none (#1263, #1823).

    A free session takes it: it adds one, so the memory guard says too, and
    a refusal keeps its place. With none free, it PREEMPTS the most recent
    chantier in dev ranked after it, at a safe point (`_preemptible`): that
    one is SET ASIDE first, the red replaces its session, so the memory
    guard does not say — only the quota. A chantier set aside is resumed as
    such, with its newer session (`_resume_set_aside`)."""
    by_spec = {w.spec: w for w in observed}
    settings, repo = env.settings, env.settings.github_repo
    held: Refused | None = None  # a red the machine refused: it keeps its place
    since = entered_states(env, [*records, *found_order.in_dev])
    ranked = sorted(records.items(), key=lambda r: (found_order.rank(r[0]) or 0, r[0]))
    for spec, record in ranked:
        worker = by_spec.get(spec)
        if worker is None or worker.worktree is None or worker.window is not None:
            continue  # never two sessions on one chantier
        if spec in found_order.set_aside:
            continue
        try:
            pull = pull_state(
                env.runner, repo, record.pull, env.settings.trusted_logins,
                merge_queue.queue_cancelled(settings, record.pull),
            )  # fmt: skip
            if rerun_due(pull, record):
                # the worker judged its red unrelated (#1280): rerun, the pass's action
                if _rerun(env, spec, pull):
                    return spec
                continue
            machine = (
                machine_due(pull, record)
                and not merge_queue.holds(settings, pull.number)
                and _machine_red(env, pull)
            )
            if machine is None:
                # a failed job's log not given yet (#1919): neither rerun nor resume
                env.say(
                    texts.MACHINE_LOG_WAITS.format(
                        n=spec,
                        pull=pull.number,
                        minutes=machine_red.LOG_WAIT_S // 60,
                    )
                )
                continue
            if machine:
                # no failed job names a test (#1792): rerun, its worker asleep
                if _rerun(env, spec, pull, machine=True):
                    return spec
                continue
            if record.session is None:
                continue
            merged_red = (
                pull.state == "MERGED"
                and bool(pull.checks.failed)
                and not commented(
                    env.runner,
                    repo,
                    spec,
                    RED_MARKER.format(pull=pull.number),
                    env.settings.trusted_logins,
                )
            )
        except CommandError as exc:
            print(
                texts.RESUME_FAILED.format(n=spec, error=exc), file=env.err, flush=True
            )
            continue
        if not (merged_red or due_on_open(pull, record, env.now())):
            continue
        if not merged_red and merge_queue.holds(settings, pull.number):
            # the queue decides first (#1715): a machine's red is rerun
            # without the worker, a test's red leaves the queue, then resumes
            env.say(texts.RED_WAITS_QUEUE.format(n=spec, pull=pull.number))
            continue
        branch = worker.worktree.branch
        # parked, its session closed: no one writes on its branch (#95)
        alone = false_conflicts.Who(writing=False, worktree=worker.worktree.path)
        if (
            not merged_red
            and pull.conflicting
            and branch
            and _merged_by_git(env, pull.number, branch, pull.head_sha, alone)
        ):
            continue  # GitHub's conflict alone (spec tracerworks-dev#95)
        red_after_rerun = after_rerun(pull, record, env.now())
        # resumed once for this red, no push nor comment since (#2175)
        again = not merged_red and unanswered(pull, record, env.now())
        displaced: tuple[Env, Worker] | None = None
        past = background.FREE  # the victim's job, past its cap
        if not found_order.sessions_free:
            jobs: Jobs = {}
            safe = functools.partial(
                _safe_now, env, by_spec, since, since.get(spec), env.now(), jobs
            )
            there = functools.partial(
                _safe_elsewhere, elsewhere or {}, since.get(spec), env.now(), jobs
            )
            victim = found_order.machine_victim(spec, safe, there)
            if victim is None:
                said = found_order.describe_dev()
                env.say(
                    texts.RED_WAITS_SESSION.format(
                        n=spec, pull=pull.number, sessions=said
                    )
                )
                for who, job in jobs.items():
                    if job.held:
                        env.say(_red_waits_job(spec, who, job))
                continue
            displaced = (
                (env, by_spec[victim])
                if isinstance(victim, int)
                else _worker_elsewhere(elsewhere or {}, victim)
            )
            past = jobs.get(victim, background.FREE)
        red = texts.RED_DUE.format(n=spec, pull=pull.number)
        try:
            _admit_resume(env, state, red, spec, machine=displaced is None)
        except Refused as exc:
            if displaced is not None:
                raise  # the quota: it says no to every red
            # a red that adds a session waits for the machine; one that
            # replaces a session does not wait with it
            env.say(str(exc))
            held = held or exc
            continue
        if displaced is not None:
            _say_past_cap(displaced[0], displaced[1].spec, past)
            why_not = _set_aside(*displaced, spec)
            if why_not is not None:
                env.say(texts.RED_WAITS_ASIDE.format(why=why_not, red=spec))
                continue
        try:
            if merged_red:
                text = RED_MESSAGE.format(
                    n=spec,
                    pull=pull.number,
                    names=", ".join(pull.checks.failed),
                    base=settings.base_ref,
                )
            else:
                text = resume_text(
                    env.runner, repo, settings.base_ref, pull, red_after_rerun,
                    machine=_machine_reran(env, pull.number, pull.head_sha),
                ) + merge_queue.resume_note(settings, pull.number) + (
                    false_conflicts.resume_note(settings, pull.number, pull.head_sha)
                )  # fmt: skip
                if again:
                    assert worker.worktree is not None
                    dirty = dirty_paths(env.runner, worker.worktree.path)
                    text = again_text(pull.number, record, dirty) + text
            chosen = spec_level(env, spec)
            runtime(env).resume(spec, record.session, text, chosen)
            _record_level(env, spec, chosen)
            env.say(runtime(env).github_auth(spec))
            env.say(texts.RESUMED_AT_LEVEL.format(n=spec, level=chosen.describe()))
        except (CommandError, OSError) as exc:
            failed = texts.RESUME_FAILED.format(n=spec, error=exc)
            if displaced is not None:  # a session closed for it: the pass ends
                raise CommandError(failed) from exc
            print(failed, file=env.err, flush=True)
            continue
        # The session is open: whatever fails now is said, and the pass ends —
        # one resume per pass.
        try:
            told = told_of(pull, record, env.now()) + (AGAIN if again else "")
            mark_resumed(settings, spec, told, env.now())
        except (OSError, sqlite3.Error, StoreError) as exc:
            print(texts.RESUME_NOT_MARKED.format(n=spec, error=exc), file=env.err)
        if merged_red:
            try:
                post_usage(
                    env.runner,
                    repo,
                    spec,
                    red_comment(pull.number, pull.checks.failed, True),
                )
            except CommandError as exc:
                print(texts.RESUME_NOT_MARKED.format(n=spec, error=exc), file=env.err)
        said = texts.RESUMED_AFTER_RERUN if red_after_rerun else texts.RESUMED_PARKED
        env.say(
            (texts.RESUMED_AGAIN if again else said).format(
                n=spec,
                pull=pull.number,
                window=env.window(spec),
                session=record.short_session,
            )
        )
        return spec
    if held is not None:
        raise held  # nothing new passes before it
    return None


def _preemptible(
    worker: Worker | None,
    in_dev_since: int | None,
    red_since: int | None,
    now: float,
    job: background.Verdict,
) -> bool:
    """A chantier in dev whose session a better ranked red may close now
    (#1823): alive, in dev for `order.HOLD` at least (no back and forth),
    never while its worker waits on its own background `job` (spec
    tracerworks-dev#101: closing the session kills it), and at a safe point
    — its worker at rest, or the red waiting for `order.PREEMPT_WAIT`
    already (the end of its step, at most)."""
    if worker is None or worker.window is None or worker.state is WorkerState.DEAD:
        return False
    if in_dev_since is not None and now - in_dev_since < order.HOLD:
        return False
    if job.held:
        return False
    if worker.state is not WorkerState.WORKING:
        return True
    return red_since is not None and now - red_since >= order.PREEMPT_WAIT


def _worker_elsewhere(
    elsewhere: Mapping[str, Shop], held: order.Held
) -> tuple[Env, Worker]:
    shop = elsewhere[held.slug]
    return shop.env, next(w for w in shop.observed if w.spec == held.spec)


#: each candidate's background job, read when only it could hold the session
Jobs = dict[int | order.Held, background.Verdict]


def _safe_elsewhere(
    elsewhere: Mapping[str, Shop],
    red_since: int | None,
    now: float,
    jobs: Jobs,
    held: order.Held,
) -> bool:
    """Another project's chantier in dev: preempted by the same rules, its
    job read with its project's settings."""
    shop = elsewhere.get(held.slug)
    if shop is None:
        return False
    worker = next((w for w in shop.observed if w.spec == held.spec), None)
    since = entered_states(shop.env, [held.spec])
    return _safe_but_its_job(
        shop.env, worker, since.get(held.spec), red_since, now, jobs, held
    )


def _safe_now(
    env: Env,
    by_spec: Mapping[int, Worker],
    since: Mapping[int, int],
    red_since: int | None,
    now: float,
    jobs: Jobs,
    spec: int,
) -> bool:
    worker = by_spec.get(spec)
    return _safe_but_its_job(env, worker, since.get(spec), red_since, now, jobs, spec)


def _safe_but_its_job(
    env: Env,
    worker: Worker | None,
    in_dev_since: int | None,
    red_since: int | None,
    now: float,
    jobs: Jobs,
    who: int | order.Held,
) -> bool:
    """`_preemptible`, its job read only when every other rule lets the
    session close — kept in `jobs` under `who`: the red says the job only
    when it alone holds the session (spec tracerworks-dev#101)."""
    if not _preemptible(worker, in_dev_since, red_since, now, background.FREE):
        return False
    assert worker is not None
    job = jobs[who] = _background_verdict(env, worker.spec)
    return _preemptible(worker, in_dev_since, red_since, now, job)


def _named(who: int | order.Held) -> str:
    return who.name if isinstance(who, order.Held) else f"#{who}"


def _red_waits_job(red: int, who: int | order.Held, job: background.Verdict) -> str:
    if job.minutes is None:
        return texts.RED_WAITS_SHELL.format(n=red, held=_named(who))
    return texts.RED_WAITS_JOB.format(
        n=red, held=_named(who), minutes=job.minutes, cap=job.cap
    )


def _say_past_cap(env: Env, n: int, job: background.Verdict) -> None:
    """A job past `[workers] background_max_minutes` holds nothing: today's
    rule, said (#2175)."""
    if job.past_cap:
        env.say(
            texts.PARKED_PAST_BACKGROUND.format(n=n, minutes=job.minutes, cap=job.cap)
        )


def _machine_red(env: Env, pull: PullState) -> machine_red.Verdict:
    """No failed job's log names a failed test (#1792); a log GitHub does
    not give yet is waited for, then reads as none (#1919): None meanwhile.
    A test's red is recorded for its head: its logs are read once."""
    settings = env.settings
    gh = merge_queue.GitHub(env.runner, settings)
    try:
        with closing(store.connect(settings.history_db)) as db:
            project, number, head = settings.github_repo, pull.number, pull.head_sha
            if machine_red.decided(db, project, number, head) is not None:
                return False
            code = machine_red.code_red_of(
                pull.checks, gh.step, settings.merge_queue.code_steps, gh.log
            )
            if code is not None:  # a code red, never re-run (#2080)
                machine_red.record_code(db, project, number, head, env.now(), code)
                env.say(texts.CODE_RED.format(pull=number, step=code))
                return False
            if machine_red.queue_reran(db, project, number, head):
                machine: machine_red.Verdict = False  # the queue's was the one
            else:
                machine = machine_red.is_machine_red(pull.checks, gh.log, env.now())
            if machine is None or machine:
                return machine
            machine_red.record(
                db, project, number, head, env.now(), machine_red.TEST_RED
            )
            return False
    except (CommandError, *order.BASE_ERRORS):
        return False


def _machine_reran(env: Env, pull: int, head: str) -> bool:
    try:
        with closing(store.connect(env.settings.history_db)) as db:
            return machine_red.rerun_for(db, env.settings.github_repo, pull, head)
    except order.BASE_ERRORS:
        return False


def _refuse_queue_runs(
    env: Env, spec: int, pull: PullState, runs: list[FailedRun], machine: bool
) -> None:
    """Every failed run of the head is the merge queue's (#2110): none is
    rerun outside it. Decided for the head — a machine's red read as a
    test's, a mark as refused — and its worker resumed at the next pass,
    told the red as it is."""
    repo, sha = env.settings.github_repo, pull.head_sha
    try:
        if machine:
            with closing(store.connect(env.settings.history_db)) as db:
                machine_red.record(
                    db, repo, pull.number, sha, env.now(), machine_red.TEST_RED
                )
        else:
            mark_refused(env.settings, spec, sha)
    except (OSError, sqlite3.Error, StoreError) as exc:
        print(texts.QUEUE_RUN_NOT_RECORDED.format(n=spec, error=exc), file=env.err)
    ids = ", ".join(str(r.id) for r in runs)
    env.say(texts.RERUN_QUEUE_RUN.format(n=spec, pull=pull.number, runs=ids))


def _rerun(env: Env, spec: int, pull: PullState, machine: bool = False) -> bool:
    """Rerun once the failed runs of a head its worker marked « red
    unrelated » (#1280) — or whose red names no test (`machine`, #1792) —
    recorded and said; False: not now (a run not over, or unreadable). A
    rerun GitHub refuses is recorded all the same: tried once, the worker is
    resumed if still red — never stuck on a refusal.

    The queue's full suite red, judged unrelated (#2078): no rerun, the pull
    request goes back to the head of the queue — marked as rerun for its
    head all the same, so a red again there resumes the worker."""
    repo, sha = env.settings.github_repo, pull.head_sha
    if not machine:
        try:
            gh = merge_queue.GitHub(env.runner, env.settings)
            back = merge_queue.readmit(gh, env.settings, pull.number, sha, env.now())
            if back is not None:
                env.say(back)
            # sent back to the head for this head: never a rerun outside the
            # queue, even when its mark was not written then
            if back is not None or merge_queue.readmitted_for(
                env.settings, pull.number, sha
            ):
                mark_rerun(env.settings, spec, sha, env.now())
                return True
        except CommandError as exc:
            print(
                texts.RERUN_FAILED.format(n=spec, pull=pull.number, error=exc),
                file=env.err,
                flush=True,
            )
            return False
        except (OSError, sqlite3.Error, StoreError) as exc:
            print(texts.RERUN_NOT_RECORDED.format(n=spec, error=exc), file=env.err)
            return False
    short = low_memory.short(env.settings.meminfo)
    if short is not None:
        # #2096: each re-run under the threshold was killed again on 29/10
        env.say(texts.RERUN_WAITS_MEMORY.format(n=spec, pull=pull.number, mb=short))
        return False
    try:
        runs = failed_runs(env.runner, repo, sha)
        if runs is None:
            env.say(texts.RERUN_WAITS.format(n=spec, pull=pull.number))
            return False
        with closing(store.connect(env.settings.history_db)) as db:
            queue = [
                r for r in runs if machine_red.in_queue_test(db, repo, pull.number, r)
            ]
    except CommandError as exc:
        print(
            texts.RERUN_FAILED.format(n=spec, pull=pull.number, error=exc),
            file=env.err,
            flush=True,
        )
        return False
    except (OSError, sqlite3.Error, StoreError) as exc:
        # the queue's runs unread: never a rerun blind
        error = texts.RERUN_FAILED.format(n=spec, pull=pull.number, error=exc)
        print(error, file=env.err, flush=True)
        return False
    if runs and len(queue) == len(runs):
        _refuse_queue_runs(env, spec, pull, runs, machine)
        return False
    ids = [r.id for r in runs if r not in queue]
    if machine and not ids:
        # nothing to rerun (#1919): never said re-run — a test's red, resumed
        try:
            with closing(store.connect(env.settings.history_db)) as db:
                machine_red.record(
                    db, repo, pull.number, sha, env.now(), machine_red.TEST_RED
                )
        except (OSError, sqlite3.Error, StoreError) as exc:
            print(texts.RERUN_NOT_RECORDED.format(n=spec, error=exc), file=env.err)
        env.say(
            texts.MACHINE_NOTHING_TO_RERUN.format(n=spec, pull=pull.number, sha=sha[:9])
        )
        return False
    refused: CommandError | None = None
    try:
        rerun_failed(env.runner, repo, ids)
    except CommandError as exc:
        refused = exc
    try:
        mark_rerun(env.settings, spec, sha, env.now())
        if machine:
            with closing(store.connect(env.settings.history_db)) as db:
                machine_red.record(
                    db, repo, pull.number, sha, env.now(), machine_red.PARKED
                )
    except (OSError, sqlite3.Error, StoreError) as exc:
        print(texts.RERUN_NOT_RECORDED.format(n=spec, error=exc), file=env.err)
    if refused is not None:
        print(
            texts.RERUN_REFUSED.format(n=spec, pull=pull.number, error=refused),
            file=env.err,
            flush=True,
        )
        return True
    env.say(
        (texts.MACHINE_RERUN_DONE if machine else texts.RERUN_DONE).format(
            n=spec,
            pull=pull.number,
            sha=sha[:9],
            runs=", ".join(map(str, ids)) or texts.RERUN_NONE,
        )
    )
    return True


def _set_aside(
    env: Env,
    worker: Worker,
    for_spec: int | None,
    waits: Wait | None = None,
    why: str | None = None,
) -> str | None:
    """Close a chantier's session, keep its id (#1263): resumed by
    start-next once a session is free — or, `waits` (spec
    tracerworks-dev#75), once `for_spec` is chainable or merged. `why`: a
    lowered sessions limit's words (spec tracerworks-dev#154), said and kept
    for its history. None: done;
    else why not — a session that could not be resumed is never closed. A
    record that cannot be written is broken (exit 3), its session said for a
    resume by hand."""
    n = worker.spec
    if worker.window is None:
        if for_spec is not None or worker.worktree is None:
            return texts.NO_WINDOW.format(window=env.window(n))
        return _set_aside_stopped(env, worker)
    if worker.state is WorkerState.DEAD:
        return texts.NOT_SET_ASIDE.format(n=n, why=texts.ASIDE_DEAD)
    if worker.provider != CLAUDE.name or worker.worktree is None:
        why = texts.ASIDE_NOT_CLAUDE.format(provider=worker.provider or "?")
        return texts.NOT_SET_ASIDE.format(n=n, why=why)
    session = latest_session(transcripts_root(), worker.worktree.path)
    if session is None:
        return texts.NOT_SET_ASIDE.format(n=n, why=texts.ASIDE_NO_SESSION)
    runtime(env).stop(n)
    pair = (waits.ticket, waits.blocker) if waits and waits.blocker else None
    try:
        order.set_aside(env.settings, n, session, for_spec, env.now(), pair, why)
    except order.BASE_ERRORS as exc:
        raise CommandError(
            texts.ASIDE_NOT_WRITTEN.format(n=n, session=session, error=exc)
        ) from exc
    if waits is not None:
        said = order.waits_words(waits.ticket, waits.blocker, for_spec)
        env.say(texts.SET_ASIDE_WAITS.format(n=n, session=session[:8], waits=said))
    elif why is not None:
        env.say(texts.SET_ASIDE_LOWERED.format(n=n, why=why))
    elif for_spec is None:
        env.say(
            texts.SET_ASIDE_BY.format(
                n=n, session=session[:8], who=env.settings.operator
            )
        )
    else:
        env.say(texts.SET_ASIDE_FOR.format(n=n, session=session[:8], red=for_spec))
    return None


def _set_aside_stopped(env: Env, worker: Worker) -> str | None:
    """A chantier stopped by hand, set aside after all (#2118): no window to
    close, its last Claude session kept; it enters the order again, and
    start-next resumes it before any new spec."""
    n = worker.spec
    assert worker.worktree is not None
    session = latest_session(transcripts_root(), worker.worktree.path)
    if session is None:
        return texts.NOT_SET_ASIDE.format(n=n, why=texts.ASIDE_NO_SESSION)
    try:
        order.set_aside(env.settings, n, session, None, env.now())
    except order.BASE_ERRORS as exc:
        raise CommandError(
            texts.ASIDE_NOT_WRITTEN.format(n=n, session=session, error=exc)
        ) from exc
    env.say(
        texts.SET_ASIDE_BY.format(n=n, session=session[:8], who=env.settings.operator)
    )
    enter(env, n)
    return None


def _resume_held(
    env: Env,
    state: State,
    observed: list[Worker],
    found_order: order.Factory,
    deaths: Mapping[int, session_death.Death],
) -> int | None:
    """Reopen the best ranked chantier set aside (#1263, #1823) or whose
    session ended (spec tracerworks-dev#24) once a session is free — its own
    session, told why; None: none. The machine's guards and the quota say,
    and a refusal keeps its place: nothing new passes before it."""
    by_spec = {w.spec: w for w in observed}
    held = sorted(
        {*found_order.set_aside, *deaths},
        key=lambda s: (found_order.rank(s) or 0, s),
    )
    for spec in held:
        worker = by_spec.get(spec)
        if worker is None or worker.worktree is None or worker.window is not None:
            continue  # never two sessions on one chantier
        aside = found_order.set_aside.get(spec)
        awaited: Chain | bool | None = None
        if aside is not None and aside.waits_merge:
            # spec tracerworks-dev#75: no session, nor its turn before a new
            # spec, until the chantier it waits for is chainable or merged
            awaited = _awaited(env, aside)
            if awaited is None:
                env.say(texts.ASIDE_WAITS_MERGE.format(n=spec, waits=aside.waits()))
                continue
        if not found_order.sessions_free:
            said = found_order.why_no_session()
            waits = texts.ASIDE_WAITS if aside is not None else texts.ENDED_WAITS
            env.say(waits.format(n=spec, sessions=said))
            return None
        if aside is not None:
            chain = awaited if isinstance(awaited, Chain) else None
            done = _resume_set_aside(env, state, worker, aside, chain)
        else:
            done = _resume_ended(env, state, worker, deaths[spec])
        if done:
            return spec
    return None


def _awaited(env: Env, record: order.SetAside) -> Chain | bool | None:
    """The chantier a set-aside one waits for (spec tracerworks-dev#75):
    True, merged — its issue closed; its chain, chainable by the rule of #59
    (behind `[chains] early_start`); None: not yet, or unreadable."""
    settings = env.settings
    assert record.for_spec is not None and record.ticket is not None
    if is_closed(env.runner, settings.github_repo, record.for_spec):
        return True
    if not settings.early_start:
        return None
    rules = BodyRules(settings.parent_keywords, settings.blocker_keywords)
    try:
        issues = parse_issues(
            open_issues_payload(env.runner, settings.github_repo), rules
        )
    except (CommandError, ValueError, KeyError, TypeError):
        return None
    chain = chains.chainable(env.runner, settings, issues, record.spec, record.ticket)
    return chain if chain is not None and chain.parent == record.for_spec else None


def _resume_set_aside(
    env: Env,
    state: State,
    worker: Worker,
    record: order.SetAside,
    chain: Chain | None = None,
) -> bool:
    """Its own session, told why it was set aside — and, waiting for a
    chantier now merged or chainable (spec tracerworks-dev#75), where that
    one's code is to merge first; chained, the chain written. False: not
    resumed, said."""
    spec, settings = worker.spec, env.settings
    _admit_resume(env, state, texts.ASIDE_DUE.format(n=spec), spec)
    if chain is not None:
        base = f"{settings.remote}/{chain.pull.branch}"
        text = order.resume_text(record, settings.operator, base, chain.pull.number)
    else:
        text = order.resume_text(record, settings.operator, settings.base_ref)
    if not _reopen(env, spec, record.session, text):
        return False
    if record.waits_merge and chain is not None:
        env.say(
            texts.ASIDE_CHAINED.format(
                n=spec, parent=chain.parent, branch=chain.pull.branch,
                pull=chain.pull.number, sha=chain.pull.head[:9],
            )
        )  # fmt: skip
        branch = worker.worktree.branch if worker.worktree else None
        try:
            with closing(store.connect(settings.history_db)) as db:
                chains.record(
                    db, settings.github_repo, spec, branch or "", chain, env.now()
                )
        except (OSError, sqlite3.Error, StoreError) as exc:
            print(texts.CHAIN_NOT_WRITTEN.format(n=spec, error=exc), file=env.err)
    elif record.waits_merge:
        env.say(
            texts.ASIDE_MERGED.format(
                n=spec, parent=record.for_spec, base=settings.base_ref
            )
        )
    forget_aside(env, spec)
    env.say(
        texts.ASIDE_RESUMED.format(
            n=spec, window=env.window(spec), session=record.short_session
        )
    )
    return True


def _reopen(env: Env, spec: int, session: str, text: str) -> bool:
    """A Claude session reopened at the level its spec asks now; False: it
    failed, said."""
    try:
        chosen = spec_level(env, spec)
        runtime(env).resume(spec, session, text, chosen)
    except (CommandError, OSError) as exc:
        print(texts.RESUME_FAILED.format(n=spec, error=exc), file=env.err, flush=True)
        return False
    _record_level(env, spec, chosen)
    env.say(runtime(env).github_auth(spec))
    env.say(texts.RESUMED_AT_LEVEL.format(n=spec, level=chosen.describe()))
    return True


def _deaths_seen(
    env: Env, observed: Sequence[Worker], found_order: order.Factory
) -> dict[int, session_death.Death]:
    """Each chantier whose session ended, its death waiting for its resume
    (spec tracerworks-dev#24): recorded and said the first pass that sees
    it; one dead twice (#26) is said, never resumed by itself. A base that
    fails refuses the pass: nothing new passes before a death unread."""
    if not found_order.ended:
        return {}
    settings = env.settings
    trees = {w.spec: w.worktree.path for w in observed if w.worktree is not None}
    found: dict[int, session_death.Death] = {}
    try:
        history = session_death.deaths(settings)
        for spec in found_order.ended:
            if spec not in trees:
                continue
            seen = session_death.see(
                settings, spec, trees[spec], history.get(spec, []),
                transcripts_root(), env.now(),
            )  # fmt: skip
            death = seen.death
            if seen.new and seen.twice is not None:
                minutes = seen.twice.after_resume // 60
                said = texts.ENDED_AGAIN.format(
                    n=spec, cause=death.said_cause, minutes=minutes
                )
                env.say(said)
            elif seen.new:
                when = order.describe_when(death.died_at)
                env.say(
                    texts.ENDED_SEEN.format(n=spec, when=when, cause=death.said_cause)
                )
            if seen.twice is None:
                found[spec] = death
    except order.BASE_ERRORS as exc:
        raise Refused(texts.ENDED_UNREADABLE.format(error=exc)) from exc
    return found


def _resume_ended(
    env: Env, state: State, worker: Worker, death: session_death.Death
) -> bool:
    """Its own Claude session reopened once, told when and why it died and
    what it has not pushed (spec tracerworks-dev#24); False: not resumed,
    said — a closed spec, no session to reopen. Its resume is recorded
    before the session opens: never twice for one death."""
    spec, settings = worker.spec, env.settings
    assert worker.worktree is not None
    try:
        issue = view_issue(env.runner, spec, settings.github_repo)
    except CommandError as exc:
        print(texts.RESUME_FAILED.format(n=spec, error=exc), file=env.err, flush=True)
        return False
    if issue is None or not issue.open:
        env.say(texts.ENDED_CLOSED.format(n=spec))
        return False
    session = latest_session(transcripts_root(), worker.worktree.path)
    if session is None:
        env.say(texts.ENDED_NO_SESSION.format(n=spec))
        return False
    _admit_resume(env, state, texts.ENDED_DUE.format(n=spec), spec)
    try:
        if death.cause is None:  # the journal read since, maybe
            cause = session_death.cause_of(settings, spec, death.died_at, env.now())
            death = dataclasses.replace(death, cause=cause)
        session_death.mark_resumed(settings, death, env.now())
    except order.BASE_ERRORS as exc:
        print(texts.ENDED_NOT_MARKED.format(n=spec, error=exc), file=env.err)
        return False
    found = session_death.unsaved(env.runner, worker.worktree.path, settings.base_ref)
    minutes = settings.waits.death_cause_minutes
    text = session_death.resume_text(death, found, minutes, settings.base_ref)
    if not _reopen(env, spec, session, text):
        try:
            session_death.unmark(settings, death)
        except order.BASE_ERRORS as exc:
            print(texts.ENDED_NOT_MARKED.format(n=spec, error=exc), file=env.err)
        return False
    env.say(
        texts.ENDED_RESUMED.format(n=spec, window=env.window(spec), session=session[:8])
    )
    return True


def spec_level(env: Env, spec: int) -> level.Level:
    """The level the spec's labels ask for NOW (#2251): read at each
    resume, so that a label changed during the pause is obeyed."""
    try:
        labels = issue_labels(env.runner, env.settings.github_repo, spec)
    except CommandError as exc:  # a resume never waits on GitHub for a label
        return level.unreadable(env.settings.level, str(exc))
    return level.choose(labels, env.settings.level)


def _record_level(env: Env, spec: int, chosen: level.Level) -> None:
    """What the worker was started with, for `status` and the dashboard
    (#2252); a file that cannot be written is said, the worker runs."""
    try:
        level.record(env.settings.cache_dir, spec, chosen)
    except OSError as exc:
        print(texts.LEVEL_NOT_RECORDED.format(n=spec, error=exc), file=env.err)


def levels_of(env: Env, workers: Sequence[Worker]) -> dict[int, dict[str, Any]]:
    """Each worker's model and effort, asked and seen (#2252)."""
    root = transcripts_root()
    shown = {}
    for worker in workers:
        worktree = env.settings.conventions.worktree_path(worker.spec)
        usage = chantier_usage(root, worktree)
        seen = usage.seen() if usage else (None, None)
        asked = level.recorded(env.settings.cache_dir, worker.spec)
        shown[worker.spec] = level.view(asked, seen)
    return shown


def forget_aside(env: Env, spec: int, said: str | None = None) -> None:
    """Nothing left set aside for `spec`: resumed, relaunched, parked,
    stopped or removed. A base that fails is said."""
    try:
        order.forget_set_aside(env.settings, spec)
    except order.BASE_ERRORS as exc:
        print(texts.ASIDE_NOT_FORGOTTEN.format(n=spec, error=exc), file=env.err)
        return
    if said is not None:
        env.say(said)


def _k(n: int) -> str:
    return f"{n / 1000:,.0f} k"


def _line(label: str, t: Tokens) -> str:
    return texts.USAGE_LINE.format(
        label=label,
        total=_k(t.total),
        input=_k(t.input),
        cache_write=_k(t.cache_write),
        cache_read=_k(t.cache_read),
        output=_k(t.output),
        messages=t.messages,
    )


def transcripts_root() -> Path:
    """Where Claude Code keeps its session logs — read, never written."""
    root = Path(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude")).expanduser()
    return root / "projects"


def cmd_usage(env: Env, args: argparse.Namespace) -> int:
    """What a chantier cost, from Claude Code's session logs of its worktree."""
    worktree = env.settings.conventions.worktree_path(args.spec)
    usage = chantier_usage(transcripts_root(), worktree)
    if usage is None:
        raise Refused(texts.NO_CLAUDE_SESSION.format(worktree=worktree))
    env.say(f"#{args.spec} — {worktree}")
    env.say(_line(texts.USAGE_OWNER, usage.owner_tokens()))
    for part in usage.subagents:
        env.say(_line(texts.USAGE_SUBAGENT.format(name=part.name), part.tokens))
    env.say(_line(texts.USAGE_SUBAGENTS, usage.subagent_tokens()))
    env.say(_line(texts.USAGE_TOTAL, usage.total()))
    span = usage.span()
    if span is not None:
        minutes = int((span[1] - span[0]).total_seconds() // 60)
        hours, rest = divmod(minutes, 60)
        env.say(texts.USAGE_DURATION.format(hours=hours, minutes=rest))
    return EXIT_OK


def _give_slot_back(
    env: Env, worker: Worker, dry_run: bool, record: Parked | None
) -> str | None:
    """Park a worker waiting on its open PR (#1025); None: keep it.

    At rest with no job of its own in the background, it goes whatever its
    CI says (27/09; #2175: a job younger than `[workers]
    background_max_minutes` keeps it, `_waits_in_background`). Otherwise
    — a `gh run watch` in a shell, or in the foreground — only while its
    CI runs and nothing has failed: then it only waits. At rest with its
    « red unrelated » mark on the head (#1280), it goes even with a shell
    or a run going: it only waits for the rerun, which is tracerworks's — done
    here if the run is over, else by `start-next`. A mark worn by its rerun
    come back red (`fresh_mark`, spec tracerworks-dev#91) parks no more:
    the worker resumed to fix keeps its grace and its background job.
    """
    assert worker.worktree is not None and worker.worktree.branch
    n = worker.spec
    try:
        pull = open_pull_request(
            env.runner, env.settings.github_repo, worker.worktree.branch
        )
        if pull is None:
            return None
        state = pull_state(
            env.runner, env.settings.github_repo, pull, env.settings.trusted_logins,
            merge_queue.queue_cancelled(env.settings, pull),
        )  # fmt: skip
    except CommandError as exc:
        print(texts.FAILED.format(text=f"#{n}: {exc}"), file=env.err, flush=True)
        return None
    # A busy worker is parked only if it can be resumed: Claude's (#1025, the
    # Codex route is out of scope).
    underway = state.ci_underway and worker.provider == CLAUDE.name
    at_rest = worker.state is WorkerState.WAITING
    if not underway and not at_rest:
        return None  # working: `why_kept` says so
    now = env.now()
    fresh = fresh_mark(state, record, now)
    marked = at_rest and fresh and worker.provider == CLAUDE.name
    if not underway and not marked and in_resume_grace(state, record, now):
        assert record is not None and record.resumed_at is not None
        ago = int(now - record.resumed_at) // 60
        return texts.KEPT_RESUMED.format(n=n, pull=pull, minutes=ago)
    waits = None if underway or marked else _waits_in_background(env, n, pull)
    if waits is not None:
        return waits
    seen = told_of(state, record, now) if not underway and state.needs_worker else None
    said = _park(env, worker, pull, dry_run, texts.PARKED_OPEN, seen)
    # told twice, never a third (spec tracerworks-dev#91): someone must
    told = record.resumed_for if record is not None else None
    if seen is not None and told == seen + AGAIN and not dry_run:
        env.say(texts.PARKED_EXHAUSTED.format(n=n, pull=pull))
    record = record or Parked(n, None, pull, int(now), seen)
    if marked and not dry_run and rerun_due(state, record):
        _rerun(env, n, state)
    return said


def _waits_elsewhere(
    env: Env, worker: Worker, tickets: OpenTickets, dry_run: bool
) -> str | None:
    """Rule 2 of spec tracerworks-dev#75: a Claude worker at rest, without a
    pull request, no question nor `needs-human`, whose every open ticket
    waits — one for another chantier not merged — gives its session back,
    set aside for that chantier; None: keep it (a ticket free, nothing read,
    or a blocker GitHub cannot say)."""
    n, settings = worker.spec, env.settings
    if worker.state is not WorkerState.WAITING or worker.provider != CLAUDE.name:
        return None
    trusted = settings.trusted_logins
    try:
        listed = {i.number: i for i in tickets.every_open()}
        mine = tickets.of(n)
        asking = [listed[n]] if n in listed else []
        if not mine or any(settings.human_label in i.labels for i in mine + asking):
            return None
        wait = in_flight_wait(
            n, mine, listed, lambda issue: issue.author in trusted,
            functools.partial(chains.read_blocker, env.runner, settings),
        )  # fmt: skip
    except (CommandError, ValueError, TypeError, KeyError) as exc:
        print(texts.FAILED.format(text=f"#{n}: {exc}"), file=env.err, flush=True)
        return None
    if wait is None or wait.blocker is None or wait.spec is None:
        return None
    said = order.waits_words(wait.ticket, wait.blocker, wait.spec)
    # its job dies with its session (spec tracerworks-dev#101): the next
    # pass asks again, and past the cap it goes
    job = _background_verdict(env, n)
    _say_past_cap(env, n, job)
    if job.held and job.minutes is None:
        return texts.KEPT_WAITS_SHELL.format(n=n, waits=said)
    if job.held:
        return texts.KEPT_WAITS_BACKGROUND.format(
            n=n, waits=said, minutes=job.minutes, cap=job.cap
        )
    if dry_run:
        return texts.WOULD_SET_ASIDE_WAITS.format(n=n, waits=said)
    why_not = _set_aside(env, worker, wait.spec, wait)
    return why_not if why_not is not None else ""


def _waits_in_background(env: Env, n: int, pull: int) -> str | None:
    """Why a worker at rest is kept for a job of its own in the background
    (#2175); None: park it — no job, or one past `[workers]
    background_max_minutes`, said."""
    job = _background_verdict(env, n)
    _say_past_cap(env, n, job)
    if not job.held:
        return None
    if job.minutes is None:
        return texts.KEPT_SHELL.format(n=n, pull=pull)
    return texts.KEPT_BACKGROUND.format(
        n=n, pull=pull, minutes=job.minutes, cap=job.cap
    )


def _background_verdict(env: Env, n: int) -> background.Verdict:
    """The one reading of « #n's worker waits on a job of its own » — to
    park, to preempt, to set aside for a merge (spec tracerworks-dev#101):
    its scope, and only if unknown its pane's footer (#2175)."""
    settings = env.settings
    return background.verdict(
        settings.proc, settings.conventions, n,
        settings.worker_background_max_minutes,
        lambda: shells_running(env.tmux.try_capture(env.window(n))),
    )  # fmt: skip


def _park(
    env: Env,
    worker: Worker,
    pull: int,
    dry_run: bool,
    said: str,
    seen: str | None = None,
) -> str:
    """Close the session, keep its id: `start-next` resumes it if needed."""
    assert worker.worktree is not None
    n = worker.spec
    if dry_run:
        return texts.WOULD_PARK.format(n=n, pull=pull, window=env.window(n))
    session = (
        latest_session(transcripts_root(), worker.worktree.path)
        if worker.provider == CLAUDE.name
        else None
    )
    try:
        runtime(env).stop(n)
    except CommandError as exc:
        # the park is written anyway (23/10, #1682): without it, a red on
        # this PR never resumes its worker
        print(
            texts.PARK_NOT_CLOSED.format(n=n, window=env.window(n), error=exc),
            file=env.err,
            flush=True,
        )
    try:
        park(env.settings, n, session, pull, env.now(), seen)
    except (OSError, sqlite3.Error, StoreError) as exc:
        print(texts.PARK_NOT_WRITTEN.format(n=n, error=exc), file=env.err, flush=True)
    forget_aside(env, n)  # parked now: the newer state
    return said.format(
        n=n,
        pull=pull,
        window=env.window(n),
        session=session[:8] if session else texts.NO_SESSION,
    )


def _watched_after_merge(env: Env, worker: Worker) -> int | None:
    """The merged PR a working Claude worker watches in the foreground while
    its checks still run (08/10, #1021) — parkable; None: not that case."""
    if not (
        may_park(worker)
        and worker.state is WorkerState.WORKING
        and worker.provider == CLAUDE.name
    ):
        return None
    assert worker.worktree is not None and worker.worktree.branch
    repo = env.settings.github_repo
    try:
        pull = merged_pull_request(env.runner, repo, worker.worktree.branch)
        if pull is not None and pull_checks(env.runner, repo, pull).running:
            return pull
    except CommandError as exc:
        print(texts.FAILED.format(text=f"#{worker.spec}: {exc}"), file=env.err)
    return None


def _carried(env: Env, worker: Worker, dry_run: bool) -> bool:
    """The spec's carried labels put back on its open PR (#1297); False when
    GitHub could not be read — said, and the rest of `clean` goes on."""
    assert worker.worktree is not None and worker.worktree.branch
    settings = env.settings
    if dry_run or not settings.carried_labels:
        return True
    try:
        said = carry(
            env.runner,
            settings.github_repo,
            worker.spec,
            worker.worktree.branch,
            settings.carried_labels,
        )
    except CommandError as exc:
        print(texts.FAILED.format(text=f"#{worker.spec}: {exc}"), file=env.err)
        return False
    if said is not None:
        env.say(said)
    return True


def cmd_clean(env: Env, args: argparse.Namespace) -> int:
    """Remove the worktrees of merged chantiers, after posting their usage.

    Keeping a worktree is normal (exit 0); only a real failure — a fetch, a
    comment, a removal — makes the exit code 3, after every worktree was seen.

    On a machine (spec tracerworks-dev#3): each project's work — its
    worktrees, its merge queue, its resumes —, then the machine's scans once,
    each scope given to its project; `--project`: that project alone. On
    several projects every line names its own, and one project's failure
    never stops the next.
    """
    served = env.served
    several = served.several
    # each project's settings in force (spec tracerworks-dev#123): its waits,
    # its flaky bugs, its tests' limit; a file that cannot be trusted leaves
    # the files' values here — the queue says it, and does not move
    try:
        force: InForce | None = in_force(env)
    except (StateFileError, OSError):
        force = None
    acting = [
        replace(
            _tagged(env, project.slug) if several else env,
            settings=project if force is None else force.of(project),
        )
        for project in served.projects
        if args.project is None or project.slug == args.project
    ]
    broken = False
    for project_env in acting:
        try:
            broken = _clean_project(project_env, args) or broken
        except (CommandError, StateFileError, OSError) as exc:
            if not several:
                raise
            print(texts.FAILED.format(text=exc), file=project_env.err, flush=True)
            broken = True
    if not args.dry_run:
        _stop_overdue(acting[0], acting)
    return EXIT_BROKEN if broken else EXIT_OK


def _clean_project(env: Env, args: argparse.Namespace) -> bool:
    """One project's clean; True when something failed (said)."""
    settings = env.settings
    repo = settings.github_repo
    base = BaseBranch(env.runner, settings)
    rules = BodyRules(settings.parent_keywords, settings.blocker_keywords)
    tickets = OpenTickets(env.runner, repo, rules, env.settings.trusted_logins)
    broken = False
    freed: list[int | None] = []
    removed: list[int] = []
    listed = read_worktrees(env.runner, settings)
    observed = observe_workers(env.runner, settings, env.tmux, listed or {})
    workers = [w for w in observed if w.worktree]
    records = parked_records(env)
    if not workers:
        env.say(texts.NO_WORKTREE)
    for worker in workers:
        assert worker.worktree is not None
        n, path = worker.spec, worker.worktree.path
        if worker.worktree.branch and not _carried(env, worker, args.dry_run):
            broken = True
        kept = why_kept(worker, env.window(n))
        merged: bool | None = None
        if kept is None or may_park(worker):
            merged = base.contains(worker)
            if kept is None and merged is None:
                kept = texts.MERGE_UNREADABLE.format(base=settings.base_ref)
            elif kept is None and not merged:
                kept = texts.NOT_MERGED.format(base=settings.base_ref)
        pull: int | None = None
        if kept is None and worker.worktree.branch:
            try:
                pull = merged_pull_request(env.runner, repo, worker.worktree.branch)
            except CommandError as exc:
                print(
                    texts.FAILED_KEPT.format(n=n, error=exc), file=env.err, flush=True
                )
                broken = True
                continue
        if kept is None and worker.window is not None and pull is None:
            kept = texts.WINDOW_OPEN_NO_PR.format(window=env.window(n))
        red: list[str] = []
        if kept is None and pull is not None:
            try:
                checks = pull_checks(env.runner, repo, pull)
                if checks.running and worker.window is not None:
                    # merged, its checks still run: the slot is given back
                    # now (08/10), the session kept for a red after the merge
                    env.say(_park(env, worker, pull, args.dry_run, texts.PARKED_MERGED))
                    continue
                if checks.running:
                    kept = texts.CHECKS_RUNNING.format(
                        pull=pull, names=", ".join(checks.running)
                    )
                elif checks.failed and not commented(
                    env.runner,
                    repo,
                    n,
                    RED_MARKER.format(pull=pull),
                    env.settings.trusted_logins,
                ):
                    red = checks.failed
            except CommandError as exc:
                print(
                    texts.FAILED_KEPT.format(n=n, error=exc), file=env.err, flush=True
                )
                broken = True
                continue
        if red and worker.window is not None:
            assert pull is not None
            try:
                env.say(_tell_red(env, n, pull, red, args.dry_run))
            except CommandError as exc:
                print(
                    texts.FAILED_KEPT.format(n=n, error=exc), file=env.err, flush=True
                )
                broken = True
            continue
        if red and worker.window is None and n in records and records[n].session:
            env.say(texts.RESUME_PENDING.format(n=n, pull=pull))
            continue
        watched = _watched_after_merge(env, worker) if merged and kept else None
        if watched is not None:
            env.say(_park(env, worker, watched, args.dry_run, texts.PARKED_MERGED))
            continue
        if merged is False and may_park(worker):
            gave = _give_slot_back(env, worker, args.dry_run, records.get(n))
            if gave is None:
                gave = _waits_elsewhere(env, worker, tickets, args.dry_run)
            if gave is not None:
                if gave:  # set aside: said already
                    env.say(gave)
                continue
        if kept is not None:
            env.say(texts.KEPT.format(n=n, why=kept))
            continue
        if worker.window is not None:
            if args.dry_run:
                env.say(texts.WOULD_CLOSE.format(n=n, pull=pull, window=env.window(n)))
            else:
                runtime(env).stop(n)
                env.say(texts.CLOSED.format(n=n, pull=pull, window=env.window(n)))
        size = size_kb(env.runner, path)
        usage = chantier_usage(transcripts_root(), path)
        try:
            if usage is None:
                measure = texts.NOTHING_TO_POST
            elif usage_posted(env.runner, repo, n, env.settings.trusted_logins):
                measure = texts.USAGE_ALREADY_POSTED
            elif args.dry_run:
                measure = texts.WOULD_POST.format(n=n)
            else:
                post_usage(env.runner, repo, n, usage_comment(n, usage, size))
                measure = texts.POSTED.format(n=n)
            if usage is not None and not args.dry_run:
                _record_chantier(env, n, usage)
        except CommandError as exc:
            print(
                texts.USAGE_NOT_POSTED.format(n=n, error=exc), file=env.err, flush=True
            )
            broken = True
            continue
        if args.dry_run:
            freed.append(size)
            env.say(
                texts.WOULD_REMOVE.format(
                    n=n, measure=measure, path=path, size=describe_size(size)
                )
            )
            if pull is not None and not red:
                try:
                    still = tickets.of(n)
                except CommandError as exc:
                    print(texts.FAILED.format(text=f"#{n}: {exc}"), file=env.err)
                    broken = True
                    continue
                if still:
                    env.say(
                        texts.WOULD_KEEP_SPEC.format(n=n, tickets=ticket_refs(still))
                    )
            continue
        # the spec's fate never hangs on the removal (#1907): a worktree git
        # refuses to remove stays, said, and the spec is closed all the same
        try:
            gone = remove_worktree(env.runner, settings, worker)
        except CommandError as exc:
            failed = texts.REMOVE_FAILED.format(n=n, measure=measure, error=exc)
            print(failed, file=env.err, flush=True)
            broken = True
        else:
            if n in records:
                try:
                    forget(settings, n)
                except (OSError, sqlite3.Error, StoreError) as exc:
                    print(texts.FORGET_FAILED.format(n=n, error=exc), file=env.err)
            forget_aside(env, n)
            forget_wait(env, n)
            removed.append(n)
            if gone or not path.exists():
                freed.append(size)  # a folder left frees nothing
            if gone:
                said = texts.REMOVED.format(
                    n=n, measure=measure, path=path, size=describe_size(size)
                )
            else:
                left = texts.FOLDER_LEFT if path.exists() else ""
                said = texts.NO_LONGER_A_WORKTREE.format(
                    n=n, measure=measure, path=path, left=left
                )
            env.say(said)
            leave(env, n)
        if pull is not None and red:
            names = ", ".join(red)
            try:
                if not args.dry_run:
                    post_usage(env.runner, repo, n, red_comment(pull, red, False))
                env.say(texts.SPEC_KEPT_RED.format(n=n, pull=pull, names=names))
            except CommandError as exc:
                print(texts.FAILED_KEPT.format(n=n, error=exc), file=env.err)
                broken = True
        elif pull is not None:
            try:
                still = tickets.of(n)
                if still:
                    keep_spec_open(
                        env.runner,
                        repo,
                        n,
                        pull,
                        still,
                        settings.progress_label,
                        settings.trusted_logins,
                        settings.launch_label,
                    )
                    env.say(
                        texts.SPEC_KEPT_TICKETS.format(
                            n=n,
                            pull=pull,
                            tickets=ticket_refs(still),
                            launch=settings.launch_label,
                        )
                    )
                elif close_spec(env.runner, repo, n, pull):
                    env.say(texts.SPEC_CLOSED.format(n=n, pull=pull))
            except CommandError as exc:
                print(texts.SPEC_NOT_CLOSED.format(n=n, error=exc), file=env.err)
                broken = True
    # a list git could not give is never « no worktree » (#2077)
    if listed is not None:
        observed_specs = {w.spec for w in observed}
        if not _close_delivered(env, tickets, observed_specs, args.dry_run):
            broken = True
        if not args.dry_run:
            _watch_worktrees(env, listed.keys(), removed)
    if freed:
        known = sum(kb for kb in freed if kb is not None)
        unknown = texts.UNKNOWN_SIZES if None in freed else ""
        verb = texts.WOULD_FREE if args.dry_run else texts.FREED_VERB
        total = describe_size(known)
        env.say(
            texts.FREED.format(verb=verb, size=total, unknown=unknown, count=len(freed))
        )
    if not args.dry_run:
        _advance_queue(env)
    return broken


def _stop_overdue(env: Env, acting: Sequence[Env] = ()) -> None:
    """A worker's test past `[workers] test_max_minutes` (#2096), last in
    `clean`: its group ended, a line in the history and here, its worker told.
    No /proc (a Mac): nothing. A worker that cannot be told: said here.

    /proc read once for the machine (spec tracerworks-dev#3): `acting`, the
    projects whose scopes are watched, each test said and told in its own."""
    settings = env.settings
    envs = {e.settings.slug: e for e in (acting or [env])}
    scopes = Scopes(tuple((slug, e.settings.conventions) for slug, e in envs.items()))
    commands = {slug: e.settings.worker_test_commands for slug, e in envs.items()}
    # each project's own limit (spec tracerworks-dev#123)
    limits = {slug: e.settings.worker_test_max_minutes for slug, e in envs.items()}

    def now_overdue() -> list[overdue.Overdue] | None:
        return overdue.on_the_machine(settings.proc, scopes, commands, limits)

    found = now_overdue()
    if not found:
        return
    overdue.stop(found, now_overdue, sleep=env.sleep)
    rows = [
        {
            "project": envs[one.slug].settings.github_repo,
            "spec": one.spec,
            "at": int(env.now()),
            "pid": min(one.pids),
            "command": one.command,
            "minutes": one.minutes,
            "memory_mb": one.memory_mb,
        }
        for one in found
    ]
    try:
        with closing(store.connect(settings.history_db)) as db:
            store.insert(db, "test_kill", rows)
    except order.BASE_ERRORS as exc:
        print(texts.HISTORY_UNREADABLE.format(error=exc), file=env.err, flush=True)
    for one in found:
        pids = ", ".join(map(str, one.pids))
        said = texts.TEST_STOPPED.format(
            n=one.spec,
            command=one.command,
            pids=pids,
            minutes=one.minutes,
            mb=one.memory_mb,
        )
        told = envs[one.slug]
        try:
            deliver(
                told,
                one.spec,
                overdue.TOLD.format(
                    command=one.command,
                    pids=pids,
                    minutes=one.minutes,
                    mb=one.memory_mb,
                    limit=limits[one.slug],
                ),
            )
        except (Refused, CommandError) as exc:
            said += texts.TEST_STOPPED_UNTOLD.format(error=exc)
        told.say(said)


def _close_delivered(
    env: Env, tickets: OpenTickets, observed: set[int], dry_run: bool
) -> bool:
    """The open specs with the launch label and no worktree (#2077): one
    delivered — no ticket left open, a merged pull request on its branch,
    none open, its checks done and green, not reopened since — closes, its
    usage posted once.
    False when something failed (said)."""
    settings = env.settings
    repo, trusted = settings.github_repo, settings.trusted_logins
    try:
        specs = [
            i
            for i in tickets.every_open()
            if settings.launch_label in i.labels
            and i.parent is None
            and i.author in trusted
            and i.number not in observed
            and not tickets.of(i.number)
        ]
        if not specs:
            return True
        conventions = settings.conventions

        def spec_of(branch: str) -> int | None:
            parsed = conventions.parse_branch(branch)
            return parsed[0] if parsed else None

        pulls = spec_pulls(env.runner, repo, spec_of)
    except CommandError as exc:
        print(texts.FAILED.format(text=str(exc)), file=env.err, flush=True)
        return False
    fine = True
    for spec in specs:
        n = spec.number
        mine = pulls.get(n)
        if mine is None or not mine.merged or mine.opened:
            continue
        pull, merged_at = mine.merged[0]
        try:
            reopened = last_reopened_at(env.runner, repo, n)
            if reopened is not None and reopened > merged_at:
                continue  # reopened after its merge: the operator's (#2077)
            checks = pull_checks(env.runner, repo, pull)
            if checks.running:
                continue
            if checks.failed:
                _red_without_worktree(env, n, pull, checks, dry_run)
                continue
            measure = _usage_without_worktree(env, n, dry_run)
        except CommandError as exc:
            print(texts.SPEC_NOT_CLOSED.format(n=n, error=exc), file=env.err)
            fine = False
            continue
        if dry_run:
            env.say(texts.WOULD_CLOSE_GONE.format(n=n, pull=pull, measure=measure))
            continue
        try:
            if close_spec(env.runner, repo, n, pull):
                env.say(texts.SPEC_CLOSED_GONE.format(n=n, pull=pull, measure=measure))
        except CommandError as exc:
            print(texts.SPEC_NOT_CLOSED.format(n=n, error=exc), file=env.err)
            fine = False
    return fine


def _red_without_worktree(
    env: Env, n: int, pull: int, checks: Checks, dry_run: bool
) -> None:
    """Red after the merge, no worker left: said once on the spec, which
    stays open — as with a worktree."""
    repo, trusted = env.settings.github_repo, env.settings.trusted_logins
    if commented(env.runner, repo, n, RED_MARKER.format(pull=pull), trusted):
        return
    if not dry_run:
        post_usage(env.runner, repo, n, red_comment(pull, checks.failed, False))
    names = ", ".join(checks.failed)
    env.say(texts.SPEC_KEPT_RED.format(n=n, pull=pull, names=names))


def _usage_without_worktree(env: Env, n: int, dry_run: bool) -> str:
    """The usage of a chantier whose worktree is gone, read from Claude's
    logs filed under its path, posted once; what was done, said."""
    path = env.settings.conventions.worktree_path(n)
    usage = chantier_usage(transcripts_root(), path)
    repo = env.settings.github_repo
    if usage is None:
        return texts.NOTHING_TO_POST
    if usage_posted(env.runner, repo, n, env.settings.trusted_logins):
        return texts.USAGE_ALREADY_POSTED
    if dry_run:
        return texts.WOULD_POST.format(n=n)
    post_usage(env.runner, repo, n, usage_comment(n, usage, None, absent=True))
    _record_chantier(env, n, usage)
    return texts.POSTED.format(n=n)


def _watch_worktrees(env: Env, listed: Collection[int], removed: list[int]) -> None:
    """The worktrees gone since the last pass without `clean` (#2077): said
    once each; a base that fails is said, never a reason to fail `clean`."""
    project = env.settings.github_repo
    try:
        with closing(store.connect(env.settings.history_db)) as db:
            gone = worktree_watch.watch(db, project, listed, removed, env.now())
    except (OSError, sqlite3.Error, StoreError) as exc:
        print(texts.VANISHED_NOT_WRITTEN.format(error=exc), file=env.err)
        return
    for spec, last in gone:
        seen = datetime.fromtimestamp(last, UTC).strftime("%H:%M:%S")
        env.say(texts.WORKTREE_VANISHED.format(n=spec, seen=seen))


def _advance_queue(env: Env) -> None:
    """The merge queue's pass (#1714), last in `clean`: the relauncher runs
    `clean` then `start-next` every minute. GitHub or the base unreadable is
    said, like the history's other writes, and the queue stays as recorded:
    the next pass reads the world again.

    Its switches (`reuse`, `flaky_max_tests`) are the project's in force:
    the Settings tab's over the project file's (spec tracerworks-dev#64),
    read at each pass. The state file unreadable: said, and the queue does
    not move — never a guess at what the operator set."""
    said: list[str] = []
    who = _who_writes(env)

    def merged_first(pull: merge_queue.Pull) -> bool:
        # A CONFLICT GIT MERGES (spec tracerworks-dev#95): it keeps its place
        spec = false_conflicts.spec_of(env.settings, pull.branch)
        return _merged_by_git(
            env, pull.number, pull.branch, pull.head, who(spec, pull.head)
        )

    try:
        settings = in_force(env).of(env.settings)
        said = merge_queue.advance(
            merge_queue.GitHub(env.runner, settings), settings, env.now(),
            sleep=env.sleep, merged_first=merged_first,
        )  # fmt: skip
    except (StateFileError, OSError, CommandError, *merge_queue.BASE_ERRORS) as exc:
        print(texts.QUEUE_UNREADABLE.format(error=exc), file=env.err, flush=True)
        said = []
    for line in said:
        env.say(line)
    _tend_open_pulls(env, who)
    _tend_flaky_bugs(env)


def _merged_by_git(
    env: Env, pull: int, branch: str, head: str, who: false_conflicts.Who
) -> bool:
    """GitHub says `pull` in conflict: merged by tracerworks when git merges it
    and no one writes on `branch` (spec tracerworks-dev#95) — True: no
    conflict path for it this pass. The base unreadable: said, the path of
    before."""
    settings = env.settings
    try:
        with closing(store.connect(settings.history_db)) as db:
            done = false_conflicts.settle(
                db, false_conflicts.clone_of(env.runner, settings),
                merge_queue.GitHub(env.runner, settings), settings,
                pull, branch, head, who, env.now(),
            )  # fmt: skip
    except merge_queue.BASE_ERRORS as exc:
        print(texts.FALSE_CONFLICT_UNREAD.format(pull=pull, error=exc), file=env.err)
        return False
    for line in done.said:
        env.say(line)
    return done.settled


def _who_writes(env: Env) -> false_conflicts.Whom:
    """Who may write on a chantier's branch (spec tracerworks-dev#95), its
    workers read once, at the first question: no window — parked, set
    aside, or no worker of tracerworks — no one; a window, its worker unless
    at rest with no job of its own in the background and its worktree
    clean on the head. Anything unread: someone, never a push on a guess."""
    settings = env.settings
    read: list[dict[int, Worker] | None] = []

    def workers() -> dict[int, Worker] | None:
        if not read:
            try:
                worktrees = read_worktrees(env.runner, settings)
                observed = (
                    None
                    if worktrees is None
                    else observe_workers(env.runner, settings, env.tmux, worktrees)
                )
            except (CommandError, OSError):
                observed = None
            read.append(None if observed is None else {w.spec: w for w in observed})
        return read[0]

    def who(spec: int | None, head: str) -> false_conflicts.Who:
        if spec is None:
            return false_conflicts.Who(writing=False)
        found = workers()
        if found is None:
            return false_conflicts.Who(writing=True)
        worker = found.get(spec)
        path = worker.worktree.path if worker and worker.worktree else None
        if worker is None or worker.window is None:
            return false_conflicts.Who(writing=False, worktree=path)
        if path is None or worker.state is not WorkerState.WAITING:
            return false_conflicts.Who(writing=True)
        jobs = background.jobs(settings.proc, settings.conventions, spec)
        if jobs or (
            jobs is None and shells_running(env.tmux.try_capture(env.window(spec)))
        ):
            return false_conflicts.Who(writing=True)
        if false_conflicts.unclean(env.runner, path, head) is not None:
            return false_conflicts.Who(writing=True)
        return false_conflicts.Who(writing=False, worktree=path)

    return who


def _tend_flaky_bugs(env: Env) -> None:
    """A test recognised flaky opens, comments and closes its bug (#2224).
    The base unreadable is said; GitHub's refusals are said per test."""
    try:
        said = flaky_bugs.tend(
            merge_queue.GitHub(env.runner, env.settings), env.settings, env.now()
        )
    except (OSError, sqlite3.Error, StoreError) as exc:
        print(texts.FLAKY_SELF_UNREADABLE.format(error=exc), file=env.err, flush=True)
        said = []
    for line in said:
        env.say(line)


def _tend_open_pulls(env: Env, who: false_conflicts.Whom | None = None) -> None:
    """The open pull requests, read once (#1790, #1791, #2013, spec
    tracerworks-dev#95): a conflict git merges is merged by tracerworks when
    no one writes on its branch (`who`); the run of a worker's head in
    conflict is cancelled, once per head; a head left without CI sees its
    last run re-run, once per head; a conflict with the base — not one git
    merged — wakes its worker, or is commented and alerted. GitHub or the
    base unreadable: said, the next pass again."""
    settings = env.settings
    gh = merge_queue.GitHub(env.runner, settings)

    def tell(spec: int, text: str) -> None:
        try:
            deliver(env, spec, text)
        except Refused as exc:
            raise CommandError(str(exc)) from exc

    conventions = settings.conventions
    windows = {
        spec
        for window in env.tmux.list_windows()
        if (spec := conventions.spec_of_window(window.name)) is not None
    }
    now, repo = int(env.now()), settings.github_repo
    try:
        pulls = ci_revival.open_pulls(gh, settings)
        with closing(store.connect(settings.history_db)) as db:
            said, settled = false_conflicts.tend(
                db, false_conflicts.clone_of(env.runner, settings), gh, settings,
                pulls, now, who or _who_writes(env),
            )  # fmt: skip
            said += conflict_runs.tend(db, gh, settings, pulls, now)
            said += ci_revival.revive(db, gh, settings, now, pulls)
            parked = parked_records(env)
            said += conflicts.tend(
                db, gh, settings, pulls, now,
                windows=windows, parked=parked, tell=tell, spared=settled,
            )  # fmt: skip
            said += machine_red.tend_unworked(
                db, settings, pulls, now,
                windows=windows, parked=parked, log=gh.log,
                failed_runs=lambda sha: failed_runs(env.runner, repo, sha),
                rerun=lambda runs: rerun_failed(env.runner, repo, list(runs)),
                memory_short=low_memory.short(settings.meminfo),
                step=gh.step,
            )  # fmt: skip
    except (CommandError, *merge_queue.BASE_ERRORS) as exc:
        print(texts.CI_REVIVAL_UNREADABLE.format(error=exc), file=env.err, flush=True)
        return
    for line in said:
        env.say(line)


def _tell_red(env: Env, n: int, pull: int, red: list[str], dry_run: bool) -> str:
    """Tell the worker its merged PR went red, then mark the spec: once.

    The message goes first: if the comment then fails, the next pass tells
    red_after_rerun rather than closing a worker that never heard of it.
    """
    said = {"n": n, "pull": pull, "names": ", ".join(red), "window": env.window(n)}
    if dry_run:
        return texts.WOULD_TELL_RED.format(**said)
    base = env.settings.base_ref
    text = RED_MESSAGE.format(n=n, pull=pull, names=said["names"], base=base)
    try:
        delivery = runtime(env).send(n, text, stamp(env))
    except (NotIdleError, NoWorkerError) as exc:
        return texts.RED_NOT_TOLD.format(**said, error=exc)
    if not delivery.received:
        return texts.RED_NOT_TOLD.format(**said, error="; ".join(delivery.attempts))
    post_usage(env.runner, env.settings.github_repo, n, red_comment(pull, red, True))
    return texts.RED_TOLD.format(**said)


def _record_chantier(env: Env, spec: int, usage: ChantierUsage) -> None:
    """Into the history base (#836); a base that fails is said, never a
    reason to keep a worktree: the comment on the spec is the record."""
    try:
        record_chantier(env.settings, spec, usage, env.now())
    except (OSError, sqlite3.Error, StoreError) as exc:
        print(texts.HISTORY_NOT_WRITTEN.format(n=spec, error=exc), file=env.err)


def cmd_db(env: Env, args: argparse.Namespace) -> int:
    """The history base, read only (#838): one SQL statement, or its tables."""
    path = env.settings.history_db
    try:
        if args.schema:
            env.say(describe_schema(schema(path)))
            return EXIT_OK
        if not args.sql:
            raise Refused(texts.SQL_OR_SCHEMA)
        columns, rows = query(path, args.sql)
    except QueryError as exc:
        raise Refused(str(exc)) from exc
    env.say(as_json(columns, rows) if args.json else as_table(columns, rows))
    return EXIT_OK


def cmd_alert_test(env: Env, args: argparse.Namespace) -> int:
    """A test alert, then its resolution (#841): proves the bot, the token and
    the chat, without waiting for a real episode."""
    settings = env.settings
    try:
        send = telegram(settings.alerts_token_file, settings.alerts_chat_id)
        send(texts.TEST_ALERT)
        env.say(texts.TEST_ALERT_SENT)
        send(texts.TEST_RESOLVED)
    except AlertError as exc:
        raise Refused(str(exc)) from exc
    env.say(texts.RESOLVED_SENT)
    return EXIT_OK


def cmd_db_merge(env: Env, args: argparse.Namespace) -> int:
    """Merge a second history base into the machine's (spec
    tracerworks-dev#3): two instances of before become one machine. Each row
    once, merged twice or not; the second base is never written."""
    source = Path(args.base).expanduser()
    base = env.settings.history_db
    try:
        with closing(store.connect(base)) as db:
            added = store.merge(source, db)
    except (StoreError, sqlite3.Error) as exc:
        raise Refused(str(exc)) from exc
    total = sum(added.values())
    if not total:
        env.say(texts.BASE_MERGED_NOTHING.format(path=source, base=base))
        return EXIT_OK
    tables = ", ".join(f"{name} {n}" for name, n in added.items() if n)
    env.say(texts.BASE_MERGED.format(path=source, base=base, rows=total, tables=tables))
    return EXIT_OK


def cmd_db_backup(env: Env, args: argparse.Namespace) -> int:
    """Today's copy of the history base, now (#842); serve takes it nightly."""
    try:
        copy = take(env.settings.history_db, env.settings.backup_dir, env.now())
    except BackupError as exc:
        raise Refused(str(exc)) from exc
    env.say(texts.BACKUP_TAKEN.format(copy=copy, days=KEEP_DAYS, folder=copy.parent))
    return EXIT_OK


def cmd_provider(env: Env, args: argparse.Namespace) -> int:
    state = load(env.settings.state_file)
    if args.name == "codex" and not state.codex_available:
        raise Refused(CODEX_CLOSED)
    update(env.settings.state_file, lambda now: assign(now, {"provider": args.name}))
    env.say(texts.PROVIDER_SET.format(name=args.name))
    return EXIT_OK


def cmd_quota(env: Env, args: argparse.Namespace) -> int:
    if not 0 <= args.percent <= 100:
        raise Refused(texts.QUOTA_RANGE)
    _, state = update(
        env.settings.state_file,
        lambda now: assign(now, {"claude.weekly_used": args.percent}),
    )
    env.say(describe_quota(state))
    if args.percent >= state.claude_weekly_cap:
        env.say(texts.CAP_REACHED)
    return EXIT_OK


def cmd_stop(env: Env, args: argparse.Namespace) -> int:
    """Refused while anything is unsaved; `--force` is the cockpit's to pass,
    and only after the operator confirmed it in the conversation."""
    spec: int = args.spec
    worker = runtime(env).status(spec)
    if worker is None:
        if _cancel_wait(env, spec):
            return EXIT_OK
        raise Refused(texts.NO_WORKER_FOR.format(n=spec))
    if worker.window is None:
        env.say(texts.ALREADY_STOPPED.format(n=spec, saved=describe_saved(worker)))
        release(env, spec)
        _propose_set_aside(env, worker)
        return EXIT_OK
    unsaved = worker.worktree is not None and (
        worker.saved is None or not worker.saved.everything_pushed
    )
    if unsaved and not args.force:
        reason = texts.UNSAVED.format(n=spec, saved=describe_saved(worker))
        if worker.state is WorkerState.DEAD:
            raise Refused(texts.DEAD_UNSAVED.format(reason=reason))
        try:
            deliver(
                env,
                spec,
                WIP_REQUEST.format(
                    n=spec, operator=env.settings.operator, remote=env.settings.remote
                ),
            )
            asked = texts.WIP_ASKED
        except Refused as exc:
            asked = texts.WIP_NOT_RECEIVED.format(error=exc)
        raise Refused(texts.STOP_AGAIN.format(reason=reason, asked=asked))
    runtime(env).stop(spec)
    kept = (
        texts.WORKTREE_KEPT.format(path=worker.worktree.path) if worker.worktree else ""
    )
    if unsaved:
        kept += texts.NOT_SAVED.format(saved=describe_saved(worker))
    env.say(texts.STOPPED.format(window=env.window(spec), kept=kept))
    release(env, spec)
    _propose_set_aside(env, worker)
    return EXIT_OK


def _cancel_wait(env: Env, spec: int) -> bool:
    """A spec that never started, only waiting for a place (#2118): `stop`
    takes it out. False: it did not wait."""
    try:
        waited = order.forget_place_wait(env.settings, spec)
    except order.BASE_ERRORS as exc:
        raise Refused(texts.PLACE_WAIT_NOT_FORGOTTEN.format(n=spec, error=exc)) from exc
    if waited:
        why = texts.STOPPED_BY.format(who=env.settings.operator)
        env.say(texts.PLACE_WAIT_CLOSED.format(n=spec, why=why))
    return waited


def _propose_set_aside(env: Env, worker: Worker) -> None:
    """A chantier stopped with work left — its worktree, no merged pull
    request — loses its rank (#2118): `set-aside` brings it back before any
    new spec, even now. Said last; nothing when GitHub cannot tell."""
    if worker.worktree is None or worker.worktree.branch is None:
        return
    try:
        merged = merged_pull_request(
            env.runner, env.settings.github_repo, worker.worktree.branch
        )
    except CommandError:
        return
    if merged is None:
        env.say(texts.STOP_SET_ASIDE.format(n=worker.spec))


def release(env: Env, spec: int) -> None:
    """An explicit stop: nothing resumes the chantier — parked or set aside —
    and it leaves the order (#1823); `start` takes it again."""
    try:
        forget(env.settings, spec)
    except (OSError, sqlite3.Error, StoreError) as exc:
        print(texts.FORGET_FAILED.format(n=spec, error=exc), file=env.err)
    forget_aside(env, spec)
    forget_wait(env, spec)
    leave(env, spec)


def cmd_set_aside(env: Env, args: argparse.Namespace) -> int:
    """Set a chantier aside by hand (#1263): its session closed, its id kept;
    start-next resumes it once a session is free. Refused when its session
    could not be resumed."""
    worker = runtime(env).status(args.spec)
    if worker is None:
        raise Refused(texts.NO_WORKER_FOR.format(n=args.spec))
    why_not = _set_aside(env, worker, None)
    if why_not is not None:
        raise Refused(why_not)
    return EXIT_OK


def snapshot_of(
    env: Env,
    caches: dict[str, BuildCache] | None = None,
    cpu: CpuReading | None = None,
    whole: bool = False,
) -> dict[str, Any]:
    """`whole`: the machine of several projects' (spec tracerworks-dev#3) —
    `{machine, projects}`; else the project's, as it always was. `caches`:
    what serve keeps of each project, by slug (tracerworks-dev#116)."""
    caches = {} if caches is None else caches
    if whole:
        return build_machine_snapshot(
            env.runner,
            env.served,
            in_force(env).state,
            env.now(),
            transcripts_root(),
            caches,
            cpu=cpu,
        )
    mine = caches.setdefault(env.settings.slug, BuildCache())
    return build_snapshot(
        env.runner,
        env.settings,
        env.tmux,
        in_force(env).state,
        env.now(),
        transcripts_root(),
        mine.memo,
        cpu=cpu,
        closed_kept=mine.closed,
        titles_kept=mine.titles,
    )


def cmd_statusline(env: Env, args: argparse.Namespace) -> int:
    """The Claude workers' status line (#822): records the account's usage
    Claude Code hands it on stdin, prints it. Never fails: a status line that
    errs would only blank the worker's footer."""
    payload = env.stdin.read().decode("utf-8", errors="replace")
    line = record_statusline(payload, env.settings.claude_quota_file, env.now())
    if line:
        env.say(line)
    return EXIT_OK


def cmd_snapshot(env: Env, args: argparse.Namespace) -> int:
    """Everything the dashboard shows, as JSON — read only; the machine's on
    a machine of several projects, unless `--project` names one."""
    whole = env.served.several and args.project is None
    env.say(json.dumps(snapshot_of(env, whole=whole), ensure_ascii=False, indent=2))
    return EXIT_OK


def tend_waits(
    env: Env, db: sqlite3.Connection, snapshot: dict[str, Any], now: int
) -> list[str]:
    """A worker waiting for a human past `[waits] human_minutes` (#1730):
    the human label on its spec with a comment, taken off when it works
    again. GitHub unreachable: said, tried again at the next snapshot."""
    settings = env.settings

    def gh(argv: list[str], body: str | None) -> None:
        stdin = body.encode("utf-8") if body is not None else None
        checked(env.runner(["gh", *argv], stdin=stdin), f"gh {' '.join(argv[:2])}")

    specs = [w["spec"] for w in snapshot.get("workers") or [] if "spec" in w]
    return waits.tend(
        db,
        gh,
        project=settings.github_repo,
        label=settings.human_label,
        specs=specs,
        now=now,
        after_minutes=settings.waits.human_minutes,
        window=env.window,
        session=settings.tmux_session,
    )


#: How many of its last changes a worker's card carries (#1729).
CARD_HISTORY = 8


def with_history(
    env: Env, db: sqlite3.Connection, snapshot: dict[str, Any], now: int
) -> None:
    """What the workshop shows of the history, on each worker (#1729, #1730):
    since when it is in its state, its last changes with their causes (its
    story in one click), and its alert when parked red past its deadline."""
    project = env.settings.github_repo
    workers = [w for w in snapshot.get("workers") or [] if "spec" in w]
    specs = [w["spec"] for w in workers]
    entered = chantier_state.since(db, project, specs)
    nudged = nudge_words(db, project, specs)
    stale = waits.stale_parked(
        db, project, specs, now, env.settings.waits.parked_red_minutes
    )
    for worker in workers:
        spec = worker["spec"]
        steps = chantier_state.steps(db, project, spec)[-CARD_HISTORY:]
        worker["phase_since"] = entered.get(spec)
        worker["history"] = chantier_state.describe_history(steps, spec)
        worker["nudge"] = nudged.get(spec)
        worker["alert"] = (
            texts.CARD_PARKED_RED.format(
                minutes=(now - int(stale[spec][0])) // 60, why=stale[spec][1]
            )
            if spec in stale
            else None
        )


def recorded_states(env: Env, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Each snapshot of `serve` writes the chantiers' changes of state to the
    history base (#1729), tells the waits past their deadline (#1730), and
    carries back what the workshop shows of that history; a refused change
    is journaled. An unreadable base is said, the snapshot shown all the same."""
    settings = env.settings
    now = int(env.now())
    try:
        with closing(store.connect(settings.history_db)) as db:
            written = chantier_state.record_snapshot(
                db, settings.github_repo, snapshot, now
            )
            told = tend_waits(env, db, snapshot, now)
            with_history(env, db, snapshot, now)
    except order.BASE_ERRORS as exc:
        print(texts.HISTORY_UNREADABLE.format(error=exc), file=env.err, flush=True)
        return snapshot
    for line in told:
        print(line, file=env.err, flush=True)
    for spec, step in written:
        if step.refused:
            said = chantier_state.State(step.phase, step.reason, step.cause)
            print(
                texts.TRANSITION_REFUSED.format(spec=spec, state=said.describe()),
                file=env.err,
                flush=True,
            )
    return snapshot


def local_of(
    env: Env,
    full: Mapping[str, Any] | None,
    cpu: CpuReading | None = None,
    whole: bool = False,
) -> dict[str, Any]:
    """The local reading (spec tracerworks-dev#45) over `full`, the last
    full snapshot — `snapshot_of`'s shape, `whole` alike —, with the start
    of that snapshot (`over`): the page lays it over that one or an older
    one, never over a newer one it would take back."""
    over = (full or {}).get("generated_at")
    return {**_local_of(env, full, cpu, whole), "over": over}


def live_local(
    env: Env,
    cache: SnapshotCache,
    cpu: CpuReading | None = None,
    whole: bool = False,
) -> dict[str, Any]:
    """`serve`'s local reading, over its last snapshot: a chantier whose spec
    is not in it brings the quick pass at once (spec tracerworks-dev#165)."""
    reading = local_of(env, cache.last(), cpu, whole)
    cache.hurry(unread_specs(reading))
    return reading


def _local_of(
    env: Env,
    full: Mapping[str, Any] | None,
    cpu: CpuReading | None,
    whole: bool,
) -> dict[str, Any]:
    if whole:
        parts = (full or {}).get("projects") or []
        return build_machine_local(
            env.runner,
            env.served,
            in_force(env).state,
            env.now(),
            transcripts_root(),
            {p["slug"]: kept_of(p) for p in parts},
            cpu,
        )
    return build_local(
        env.runner,
        env.settings,
        env.tmux,
        in_force(env).state,
        env.now(),
        transcripts_root(),
        kept_of(None if full is None or "projects" in full else full),
        cpu,
    )


def recorded_machine(env: Env, snapshot: dict[str, Any]) -> dict[str, Any]:
    """`recorded_states` for each project of the machine's snapshot, in its
    name (spec tracerworks-dev#3)."""
    for part in snapshot["projects"]:
        project = env.served.project(part["slug"])
        recorded_states(replace(_tagged(env, project.slug), settings=project), part)
    return snapshot


#: How long a `gh api` read serves `serve`'s threads (#2196): within one
#: cycle of the snapshot and the history's minute, never across two.
READ_ONCE_S = 30.0


#: How long one of `serve`'s commands may run (tracerworks-dev#44): a `gh`
#: that no longer
#: answers froze every GitHub read of the dashboard, its gate held (#2195).
#: 60 s for `gh`, 40 times the slowest measured on 25/11; 30 s for the rest.
GH_DEADLINE_S = 60.0
OTHER_DEADLINE_S = 30.0


def serve_runner(
    runner: Runner,
    clock: Callable[[], float],
    err: IO[str],
    gh_s: float = GH_DEADLINE_S,
    other_s: float = OTHER_DEADLINE_S,
) -> Runner:
    """`serve`'s runner. Each command has its deadline, counted from its
    real start — inside the gate: waiting its turn is not running late —,
    one `gh` at a time (#2195), a `gh api` read kept for READ_ONCE_S
    (#2196), outside the gate: a read already made never queues. A command
    abandoned is journaled."""

    def deadline(argv: Sequence[str]) -> float:
        return gh_s if argv and argv[0] == "gh" else other_s

    def said(reason: str) -> None:
        print(texts.COMMAND_ABANDONED.format(reason=reason), file=err, flush=True)

    bounded = with_deadlines(runner, deadline, said)
    return read_once(one_at_a_time(bounded, "gh"), clock, READ_ONCE_S)


def cmd_serve(env: Env, args: argparse.Namespace) -> int:
    """The dashboard, until stopped (a `systemd --user` service). One `gh` at
    a time across its threads, and the heap handed back after each snapshot:
    its memory, bounded (#2195). Its CPU at rest (#2196): one reading of a
    `gh api` source per cycle, whichever thread asks, and a full snapshot
    every few minutes when nobody watches. No command of its own runs
    longer than its deadline (tracerworks-dev#44)."""
    env = replace(env, runner=serve_runner(env.runner, env.now, env.err))
    settings = env.settings  # the machine's values, every project carries them
    served = env.served
    several = served.several and args.project is None
    projects = served.projects if several else (settings,)
    try:
        secret = read_secret(settings.serve_secret_file)
    except SecretError as exc:
        raise Refused(str(exc)) from exc
    # each project's finished runs' jobs, asked once for the life of serve,
    # and its closed list, read again when a ticket closed (spec #117)
    caches: dict[str, BuildCache] = {}
    # The history (#836): recorded by the same service, visitor or not; its
    # CPU reading (a difference between two minutes) is the dashboard's too.
    # One recorder a project, the first one the machine's too (spec
    # tracerworks-dev#3).
    recorders = [
        Recorder(
            project,
            env.runner,
            env.now,
            err=_tagged(env, project.slug).err if several else env.err,
            resting=functools.partial(resting_specs, project, tmux),
            asking=functools.partial(asking_specs, project, tmux),
            strays=find_strays,
            scopes=served.scopes,
            machine=i == 0,
            actions_cache=actions_cache(settings, project.owner),
            repos={p.slug: p.github_repo for p in served.projects},
        )
        for i, project in enumerate(projects)
        for tmux in [Tmux(env.runner, project.tmux_session, project.tmux_socket)]
    ]
    recorder = recorders[0]
    recorded = recorded_machine if several else recorded_states
    # the changes pushed to the page (spec tracerworks-dev#117): each new
    # snapshot said, the local reading when what it reads moved
    hub = Hub()
    cache = SnapshotCache(
        lambda: recorded(env, snapshot_of(env, caches, recorder.cpu, whole=several)),
        env.now,
        store=settings.cache_dir / "snapshot.json",
        release=release_memory,
        published=lambda said: hub.publish(SNAPSHOT, said),
        watching=hub.watched,
        # two GitHub paces (spec tracerworks-dev#117): the pull requests,
        # their CI and the runners laid on the last full snapshot every
        # half-minute while watched; the full one every five minutes
        ttl=QUICK_TTL,
        idle_ttl=QUICK_IDLE_TTL,
        quick=lambda last: quick_snapshot(
            env.runner, projects, last, caches, env.now()
        ),
    )
    cache.warm()
    # the workers and the gauges every 5 s (spec tracerworks-dev#45): its
    # own locks, over the last snapshot's GitHub, never waiting for it
    local = LocalReading(
        lambda: live_local(env, cache, recorder.cpu, whole=several), env.now
    )
    watch = Watch(hub, lambda: watched_paths(projects), local.get, env.now)
    # each project's queue every 10 s while watched (spec tracerworks-dev#176)
    queue_watch = QueueWatch(
        env.runner,
        projects,
        cache,
        lambda project, part: queue_columns(
            env.runner, projects, project.slug, part, in_force(env).state,
            env.now(), caches[project.slug],
        ),
        lambda project: project.slug in caches and caches[project.slug].read_in_full,
        env.now,
        lambda reason: print(
            texts.QUEUE_UNWATCHED.format(reason=reason), file=env.err, flush=True
        ),
    )  # fmt: skip
    stop = threading.Event()
    threading.Thread(
        target=queue_watch.keep_watching, args=(stop,), name="queue-watch", daemon=True
    ).start()
    threading.Thread(
        target=cache.keep_fresh, args=(stop,), name="snapshot-cycle", daemon=True
    ).start()
    threading.Thread(
        target=watch.keep_watching, args=(stop,), name="events-watch", daemon=True
    ).start()
    for one in recorders:
        threading.Thread(
            target=one.keep_recording, args=(stop,), name="history", daemon=True
        ).start()
    history = served_history(env, projects)
    # its writes: the operator's star, through gh (#1877) — each project's,
    # on a machine of several —, and the Settings tab, in the state file the
    # command line writes too (#2190)
    star = Star(env.runner, settings.github_repo, settings.star_label)
    stars = {p.slug: Star(env.runner, p.github_repo, p.star_label) for p in projects}
    dashboard = Dashboard(
        secret,
        cache,
        env.now,
        history,
        star=star,
        state=settings.state_file,
        # every project of the machine, each its own settings (spec
        # tracerworks-dev#64), whichever `--project` the page shows: its
        # files read again at each request (spec tracerworks-dev#123)
        defaults=functools.partial(defaults_now, served.file),
        stars=stars if several else None,
        local=local,
        # the web app (spec tracerworks-dev#123), built beside this very copy
        app=app_dir(settings.source_dir),
        # each setting changed, a line of the history (ticket #129)
        base=settings.history_db,
        events=hub,
    )
    server = make_server(dashboard, settings.serve_host, settings.serve_port)
    newer: list[int] = []

    def restart(version: int) -> None:
        newer.append(version)
        server.shutdown()

    threading.Thread(
        target=watch_base,
        args=(settings.history_db, stop, restart, BASE_WATCH_S),
        name="base-watch",
        daemon=True,
    ).start()
    env.say(
        texts.DASHBOARD_ON.format(host=settings.serve_host, port=settings.serve_port)
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
    if newer:
        line = texts.SERVE_BASE_NEWER.format(
            current=newer[0], known=SCHEMA_VERSION, code=EXIT_NEWER_BASE
        )
        print(line, file=env.err, flush=True)
        return EXIT_NEWER_BASE
    return EXIT_OK


def watched_paths(projects: Sequence[Settings]) -> list[Path]:
    """What the local reading reads, each project's (spec
    tracerworks-dev#117): its hooks' journals, its state file, its
    relauncher's journal, its history base and the base's `-wal` (the
    parked workers live there)."""
    paths: list[Path] = []
    for project in projects:
        db = project.history_db
        paths += [
            project.cache_dir / "hooks",
            project.state_file,
            project.relauncher_log,
            db,
            db.with_name(db.name + "-wal"),
        ]
    return list(dict.fromkeys(paths))


Route = Callable[[dict[str, str]], dict[str, Any]]


def served_history(env: Env, projects: Sequence[Settings]) -> dict[str, Route]:
    """The workshop's history tabs, each of the project its query names
    (`?project=<slug>`, spec tracerworks-dev#3) — the first one by default."""

    owners = {p.owner for p in projects}

    def account(settings: Settings) -> str | None:
        """Its owner's Actions minutes, when the machine has several."""
        return settings.owner if len(owners) > 1 else None

    def now_in_force(settings: Settings) -> Settings:
        """The settings in force at this request (spec tracerworks-dev#123):
        the Trends' slopes and half-lives as set, without a restart; a state
        file that cannot be read leaves the files' — the queue says it."""
        try:
            return in_force(env).of(settings)
        except (StateFileError, OSError):
            return settings

    def of(build: Callable[[Settings, dict[str, str]], dict[str, Any]]) -> Route:
        def route(query: dict[str, str]) -> dict[str, Any]:
            slug = query.get("project")
            found = next((p for p in projects if p.slug == slug), None)
            if slug is not None and found is None:
                slugs = ", ".join(p.slug for p in projects)
                return {"error": texts.NO_SUCH_PROJECT.format(slug=slug, slugs=slugs)}
            return build(now_in_force(found or projects[0]), query)

        return route

    return {
        "trends": of(
            lambda settings, _: build_trends(
                settings.history_db,
                settings.github_repo,
                env.now(),
                settings.actions_slope_days,
                settings.claude_week_slope_days,
                settings.claude_week_half_life_hours,
                settings.actions_half_life_hours,
                account(settings),
            )
        ),
        "quality": of(
            lambda settings, _: build_quality(
                settings.history_db,
                settings.github_repo,
                settings.ci_workflow,
                settings.base_branch,
                env.now(),
                settings.operator,
                settings.human_label,
                has_prod=settings.has_prod,
            )
        ),
        "measures": of(
            lambda settings, query: (
                build_measures(
                    settings.history_db,
                    settings.github_repo,
                    settings.ci_workflow,
                    settings.base_branch,
                    settings.merge_queue.night_event,
                    env.now(),
                    span,
                    pace=Pace(
                        settings.actions_slope_days,
                        settings.claude_week_slope_days,
                        settings.actions_half_life_hours,
                        settings.claude_week_half_life_hours,
                    ),
                    account=account(settings),
                )
                if (span := span_of(query)) is not None
                else {"error": texts.SPAN_EXPECTED}
            )
        ),
        "delivered": of(
            lambda settings, query: (
                build_delivery(
                    settings.history_db,
                    settings.github_repo,
                    settings.ci_workflow,
                    int(query["pr"]),
                    has_prod=settings.has_prod,
                )
                if query.get("pr", "").isdigit()
                else {"error": texts.PR_EXPECTED}
            )
        ),
    }


def cmd_serve_guarded(env: Env, args: argparse.Namespace) -> int:
    """Exit 1 is a refusal, which the unit does NOT restart: any crash must
    exit 3, which it does."""
    try:
        return cmd_serve(env, args)
    except (Refused, CommandError, StateFileError, OSError):
        raise
    except Exception as exc:
        print(f"tracerworks: serve: {exc!r}", file=env.err, flush=True)
        return EXIT_BROKEN


def updated(settings: Settings, installed: Installed) -> str:
    """What self-update installed: one commit, or the tool's and the project
    file's when the tool has its own repository — each before and after."""
    launcher = settings.bin_dir / "tracerworks"
    tool = settings.tool_repo
    if tool is None:
        before = short(installed.previous) if installed.previous else texts.NOTHING
        return texts.UPDATED.format(
            before=before,
            current=short(installed.current),
            base=settings.base_ref,
            launcher=launcher,
        )
    tool_now, file_now = commits(installed.current)
    tool_before, file_before = (
        commits(installed.previous)
        if installed.previous
        else (texts.NOTHING, texts.NOTHING)
    )
    return texts.UPDATED_TOOL_AND_FILE.format(
        tool_before=short(tool_before),
        tool=short(tool_now),
        tool_base=tool.base_ref,
        tool_repo=tool.dir,
        file_before=short(file_before),
        file=short(file_now),
        base=settings.base_ref,
        repo=settings.repo_dir,
        launcher=launcher,
    )


def machine_updated(served: Machine, installed: MachineInstalled) -> str:
    """What a machine's self-update installed (spec tracerworks-dev#3): the
    tool's commit, each project's file's — each before and after."""
    shared, first = served.shared, served.projects[0]
    tool = shared.tool_repo
    before = installed.previous

    def said(file: str) -> str:
        return texts.LISTED_FILE if file.startswith(LISTED) else short(file)

    files = "; ".join(
        (
            texts.UPDATED_LISTED_FILE
            if installed.current.files[p.slug].startswith(LISTED)
            else texts.UPDATED_FILE
        ).format(
            slug=p.slug,
            before=said(before.files.get(p.slug, texts.NOTHING))
            if before
            else texts.NOTHING,
            now=said(installed.current.files[p.slug]),
            base=p.base_ref,
            repo=p.repo_dir,
            path=p.config_file,
        )
        for p in served.projects
    )
    return texts.UPDATED_MACHINE.format(
        tool_before=short(before.tool) if before else texts.NOTHING,
        tool=short(installed.current.tool),
        tool_base=tool.base_ref if tool else first.base_ref,
        tool_repo=tool.dir if tool else first.repo_dir,
        files=files,
        launcher=shared.bin_dir / "tracerworks",
    )


def cmd_self_update(env: Env, args: argparse.Namespace) -> int:
    """The tool from its base branch, the project's file with it — on a
    machine of several projects, the tool once and each project's file from
    its own repository, the service unit of the machine."""
    served = env.served
    followed: list[str] = []
    if served.listed:
        machine = machine_update(env.runner, served)
        settings = replace(served.shared, config_file=served.file)
        current, said = machine.name, machine_updated(served, machine)
        # a project's file now its repository's: its entry names the copy
        followed = projects.follow(served, machine.current.files)
        app = machine.app
    else:
        installed = self_update(env.runner, env.settings)
        settings, current = env.settings, installed.current
        said = updated(env.settings, installed)
        app = installed.app
    unit = settings.systemd_dir / f"{settings.serve_service}.service"
    try:
        changed = install_service(env.runner, settings)
    except CommandError as exc:
        # The tool IS installed: say so, and that only the service failed.
        raise CommandError(
            texts.SERVICE_FAILED.format(
                current=short(current), unit=unit.name, error=exc
            )
        ) from exc
    env.say(said)
    if app is not None:  # the tool's web app (spec tracerworks-dev#123)
        env.say(texts.APP_SAID[app])
    for line in followed:
        env.say(line)
    how = texts.UNIT_WRITTEN if changed else texts.UNIT_UNCHANGED
    env.say(texts.SERVICE_UNIT.format(unit=unit.name, how=how, path=unit))
    return EXIT_OK


def cmd_project_add(env: Env, args: argparse.Namespace) -> int:
    """Put a repository on the machine (spec tracerworks-dev#9): each step
    said, what is left to do last."""
    report = projects.add(env.runner, env.served, args.repo, args.slug)
    env.say(report.text())
    return EXIT_REFUSED if report.failed else EXIT_OK


def cmd_project_remove(env: Env, args: argparse.Namespace) -> int:
    """Take a project off the machine: its repository and clone untouched,
    what the Settings tab set for it forgotten (spec tracerworks-dev#123)."""
    env.say(projects.remove(env.runner, env.served, args.slug))
    return EXIT_OK


def defaults_now(file: Path) -> Defaults:
    """What the machine's files say now (spec tracerworks-dev#123): its
    file, or its project file alone, read again — each project's values of
    the settings the tab shows and its repository, the machine's optional
    settings' defaults. ConfigError: the tab says it, as `start-next` would."""
    machine = load_machine(str(file))
    return Defaults(
        {**state_defaults(machine.shared), **machine_defaults(machine.shared)},
        {p.slug: project_defaults(p) for p in machine.projects},
        {p.slug: p.github_repo for p in machine.projects},
        # what the tab shows locked: identity and security (spec
        # tracerworks-dev#123), the machine's own
        locked={p.slug: locked.project_rows(p) for p in machine.projects},
        machine_locked=locked.machine_rows(machine.shared),
        files={p.slug: locked.file_url(p) for p in machine.projects},
        choices={p.slug: project_choices(p) for p in machine.projects},
    )


def in_process(env: Env, argv: Sequence[str], stdin: bytes | None) -> Outcome:
    """One tracerworks command run here, its output captured: what the MCP door
    hands back. Whatever it prints to the real stdout lands in its output,
    never in the protocol's stream; its stdin is `stdin`, never the door's."""
    out, err = io.StringIO(), io.StringIO()
    inner = replace(env, stdin=io.BytesIO(stdin or b""), out=out, err=err)
    with contextlib.redirect_stdout(out):
        code = run(inner, argv)
    text = "\n".join(p.rstrip("\n") for p in (out.getvalue(), err.getvalue()) if p)
    return Outcome(code, text)


def cmd_mcp(env: Env, args: argparse.Namespace) -> int:
    """The door of a remote session (#2185): MCP on stdio, a closed list of
    tools (`tracerworks.mcp`) — for the whole machine."""
    door = Door(
        machine=env.served,
        runner=env.runner,
        tracerworks=functools.partial(in_process, env),
        uid=os.getuid(),
    )
    return Server(door).serve(env.stdin, env.out)


class _Chantier(argparse.Action):
    """`12` or `shop#12` (spec tracerworks-dev#3): the number in `spec`,
    the project named, if any, in `spec_project`."""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: Any,
        option_string: str | None = None,
    ) -> None:
        match = CHANTIER.fullmatch(str(values))
        if match is None:
            raise argparse.ArgumentError(self, texts.NO_CHANTIER.format(given=values))
        namespace.spec_project = match["slug"]
        setattr(namespace, self.dest, int(match["n"]))


def on_project(command: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """A command of every project of the machine, or of the one `--project`
    names (spec tracerworks-dev#3)."""
    command.add_argument(
        "--project", metavar="SLUG", help="the project, on a machine of several"
    )
    return command


def on_chantier(command: argparse.ArgumentParser) -> argparse.ArgumentParser:
    """A command on one chantier: `<n>`, or `<slug>#<n>`."""
    command.add_argument(
        "spec",
        action=_Chantier,
        metavar="[PROJECT#]N",
        help="number of the spec; PROJECT#N on a machine of several projects",
    )
    return on_project(command)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tracerworks",
        description="Drive the development workers of a project, stateless.",
    )
    parser.add_argument(
        "--config",
        help="the machine file, or a project file alone (default:"
        " $TRACERWORKS_CONFIG, else ~/.config/tracerworks/project.toml)",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    status = on_project(
        commands.add_parser("status", help="workers, runner, memory, provider, quota")
    )
    status.add_argument("--json", action="store_true", help="machine-readable output")
    status.set_defaults(handler=cmd_status)

    history = on_chantier(
        commands.add_parser(
            "history", help="a spec's history: each change of its state, its cause"
        )
    )
    history.set_defaults(handler=cmd_history)

    message = on_chantier(
        commands.add_parser(
            "message",
            help="send a message now (stdin or --file), verify it was received",
        )
    )
    message.add_argument("--file", type=Path, help="read the message from this file")
    message.add_argument(
        "--wait-idle",
        action="store_true",
        help=f"wait for rest (up to {WAIT_IDLE_SECONDS:.0f} s) before sending",
    )
    message.set_defaults(handler=cmd_message)

    pause = on_chantier(
        commands.add_parser("pause", help="interrupt the worker (Escape)")
    )
    pause.set_defaults(handler=cmd_pause)

    resume = on_chantier(
        commands.add_parser("resume", help="relaunch it with a resume instruction")
    )
    resume.add_argument("--file", type=Path, help="extra instruction appended")
    resume.set_defaults(handler=cmd_resume)

    start = on_chantier(
        commands.add_parser("start", help="worktree + branch + window for a spec")
    )
    start.add_argument(
        "--over-cap",
        action="store_true",
        help="admit Claude above the weekly cap: the operator's explicit decision only",
    )
    start.add_argument(
        "--over-limit",
        action="store_true",
        help="start above the in-flight limit (the sessions and the cap still hold):"
        " the operator's explicit decision only",
    )
    start.set_defaults(handler=cmd_start)

    provider = commands.add_parser("provider", help="provider of the NEXT workers")
    provider.add_argument("name", choices=sorted(PROVIDERS))
    provider.set_defaults(handler=cmd_provider)

    quota = commands.add_parser("quota", help="declare the weekly Claude usage (%%)")
    quota.add_argument("percent", type=int)
    quota.set_defaults(handler=cmd_quota)

    start_next = on_project(
        commands.add_parser(
            "start-next", help="launch the oldest ready spec whose head ticket is free"
        )
    )
    start_next.set_defaults(handler=cmd_start_next)

    snapshot = on_project(
        commands.add_parser(
            "snapshot", help="everything the dashboard shows, as JSON (read only)"
        )
    )
    snapshot.set_defaults(handler=cmd_snapshot)

    statusline = commands.add_parser(
        "statusline",
        help="Claude Code's status line for the workers: records the quota (stdin)",
    )
    statusline.set_defaults(handler=cmd_statusline)

    serve = on_project(
        commands.add_parser(
            "serve", help="the dashboard, read only, behind a password (until stopped)"
        )
    )
    serve.set_defaults(handler=cmd_serve_guarded)

    update = commands.add_parser(
        "self-update",
        help="reinstall tracerworks from the remote base branch (each project's file"
        " from its own)",
    )
    update.set_defaults(handler=cmd_self_update)

    usage = on_chantier(
        commands.add_parser(
            "usage", help="tokens a spec cost, owner and subagents apart"
        )
    )
    usage.set_defaults(handler=cmd_usage)

    db = commands.add_parser(
        "db", help="query the history base, read only (tables: db --schema)"
    )
    db.add_argument("sql", nargs="?", help="one SELECT statement")
    db.add_argument("--json", action="store_true", help="rows as JSON objects")
    db.add_argument("--schema", action="store_true", help="the tables and columns")
    db.set_defaults(handler=cmd_db)

    alert_test = commands.add_parser(
        "alert-test", help="send a test alert to Telegram, then its resolution"
    )
    alert_test.set_defaults(handler=cmd_alert_test)

    db_merge = commands.add_parser(
        "db-merge",
        help="merge a second history base into this machine's (each row once)",
    )
    db_merge.add_argument("base", help="the other base's file (read, never written)")
    db_merge.set_defaults(handler=cmd_db_merge)

    db_backup = commands.add_parser(
        "db-backup", help="copy the history base now (serve does it nightly)"
    )
    db_backup.set_defaults(handler=cmd_db_backup)

    clean = on_project(
        commands.add_parser(
            "clean",
            help="remove the worktrees of merged, fully pushed, closed specs;"
            " post their usage first",
        )
    )
    clean.add_argument(
        "--dry-run", action="store_true", help="say what would be done, do nothing"
    )
    clean.set_defaults(handler=cmd_clean)

    stop = on_chantier(
        commands.add_parser(
            "stop",
            help="close the worker once everything is pushed; keeps the worktree",
        )
    )
    stop.add_argument(
        "--force",
        action="store_true",
        help="close it even with unpushed work — only after the operator confirmed",
    )
    stop.set_defaults(handler=cmd_stop)

    set_aside = on_chantier(
        commands.add_parser(
            "set-aside",
            help="close a worker's session, keep it: resumed once a session is free",
        )
    )
    set_aside.set_defaults(handler=cmd_set_aside)

    project = commands.add_parser(
        "project", help="put a repository on the machine, or take one off"
    )
    actions = project.add_subparsers(dest="project_action", required=True)
    project_add = actions.add_parser(
        "add",
        help="clone it, write its project file, create its labels, list it in"
        " the machine file — each step said; run again: nothing doubled",
    )
    project_add.add_argument("repo", metavar="OWNER/NAME")
    project_add.add_argument(
        "--slug", help="its name on the machine (default: from the repository's)"
    )
    project_add.set_defaults(handler=cmd_project_add)
    project_remove = actions.add_parser(
        "remove",
        help="take it off the machine file (its repository and clone stay);"
        " refused while one of its workers runs",
    )
    project_remove.add_argument("slug")
    project_remove.set_defaults(handler=cmd_project_remove)

    mcp = commands.add_parser(
        "mcp", help="serve a closed list of tools over MCP on stdio (remote session)"
    )
    mcp.set_defaults(handler=cmd_mcp)

    return parser


def aimed(env: Env, args: argparse.Namespace) -> Env:
    """The env of the project a command works on (spec tracerworks-dev#3):
    its chantier's, or the one `--project` names. A command of the machine
    — every project's, the state, the quota, the history base, the door —
    works on its values, which every project carries."""
    if not hasattr(args, "project"):
        return env
    machine = env.served
    if hasattr(args, "spec"):
        settings = machine.chantier(args.spec, args.spec_project, args.project)
    elif args.project is None:
        return env  # every project: the command reads the machine
    else:
        settings = machine.project(args.project)
    return env if settings is env.settings else replace(env, settings=settings)


def dispatch(env: Env, args: argparse.Namespace) -> int:
    handler: Callable[[Env, argparse.Namespace], int] = args.handler
    try:
        return handler(aimed(env, args), args)
    except Refused as exc:
        return env.refuse(str(exc))
    except (CommandError, StateFileError, OSError) as exc:
        print(f"tracerworks: {exc}", file=env.err, flush=True)
        return EXIT_BROKEN


def run(env: Env, argv: Sequence[str]) -> int:
    """With the settings already loaded (the tests)."""
    return dispatch(env, build_parser().parse_args(argv))


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(sys.argv[1:] if argv is None else argv)
    try:
        machine = load_machine(args.config)
    except ConfigError as exc:
        print(f"tracerworks: {exc}", file=sys.stderr, flush=True)
        return EXIT_BROKEN
    return dispatch(Env(machine.shared, machine=machine), args)
