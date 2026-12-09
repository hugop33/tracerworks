"""The state file (`[paths] state_file`) — the only file `tracerworks` writes.

It holds what the operator DECLARES (provider for the next workers, weekly
Claude usage) and the thresholds; never anything about the workers
themselves, which is rebuilt at each call. A missing file is the defaults.

The format is a two-level YAML subset (`key: value`, one level of nesting,
`#` comments), read and written here rather than through PyYAML so that the
tool keeps no dependency outside the standard library (see `__init__`). An
unknown key or a malformed value is refused loudly: a typo in `weekly_cap`
silently falling back to the default is precisely a cap that does not hold.

The dashboard's Settings tab (#2190) writes here too, through `assign`, as
the command line does: the TUNABLES, each within its bounds — checked on
writing as on reading; a value out of them read from the file is an error,
never a silent fallback. A key never written follows the code's default;
assigning `None` removes it, and the default comes back. Two writers at
once: the last wins, each starting again from the file read back (`update`).

A PROJECT'S SETTINGS LIVE HERE TOO (spec tracerworks-dev#64): a switch
of the factory is a setting, never a pull request. Each of
`PROJECT_TUNABLES` has its section, one line per project's slug:

    chains:
      my-shop: true

A slug never written follows its project file's value (`[chains]
early_start`, `[merge_queue] reuse`…), which stays the default; `tuned`
lays the file's values over a project's settings, read at each call. A
slug that is not one is refused — never a silent fallback. The repository
each project's settings were set for is kept beside them (`repos`):
`project add` refuses a slug that holds another repository's.

ONE READING FOR EVERY READER (spec tracerworks-dev#123): `in_force` reads
the file once for a pass — `start-next`, `clean`'s queue, `status`, the
snapshot, the recorder, the tab — and gives each project's settings in
force (`InForce.of`): no reader takes a project file's value where the
operator set one. A slug the machine no longer serves (a project taken off
by hand) is set aside, never applied, never a stop: `say_ignored` says it
once, and `project remove` forgets it (`forget_project`).
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from tracerworks import texts
from tracerworks.alerts import FAMILIES, Family
from tracerworks.level import EFFORTS
from tracerworks.look import PALETTE, SHORT, SHORT_RULE, color_of, short_of, taken_by
from tracerworks.providers import PROVIDERS
from tracerworks.settings import REPO, SLUG, Settings


class StateFileError(ValueError):
    """The configuration file cannot be trusted as written."""


@dataclass(frozen=True)
class State:
    provider: str = "claude"
    claude_weekly_used: int | None = None  # None: never declared
    claude_weekly_cap: int = 80
    # The Codex route opens only after its spike (#571): installed,
    # authenticated, skills visible, one real chantier measured.
    codex_available: bool = False
    max_workers: int = 2
    min_available_memory_mb: int = 2500
    # While the runner runs a CI, a worker may still start above this (26/09).
    min_available_memory_mb_runner_busy: int = 3500
    # The queue paused from the Settings tab (#2192): `start-next` starts
    # nothing; `start <n>` still does; the workers running go on.
    queue_paused: bool = False
    # The month's included GitHub Actions minutes; None: the project file's
    # `[quotas] actions_included_minutes` (#2192).
    github_actions_included_minutes: int | None = None
    # The Telegram alerts (#2193): all of them, and the families switched off
    # (keys of `alerts.FAMILIES`) — each `alerts.<family>: false` in the file.
    alerts_telegram: bool = True
    alerts_off: frozenset[str] = frozenset()
    # The machine's values over its file's (spec tracerworks-dev#123); None:
    # the machine file's `[workers] in_flight`, `[history]` slopes and
    # half-lives, each project file's memory waits.
    in_flight: int | None = None
    waits_memory_resume_mb: int | None = None
    waits_low_memory_minutes: int | None = None
    history_actions_slope_days: int | None = None
    history_actions_half_life_hours: int | None = None
    history_claude_week_slope_days: int | None = None
    history_claude_week_half_life_hours: int | None = None
    # Each project's settings (spec tracerworks-dev#64): by key of
    # `PROJECT_TUNABLES`, the value written for each project's slug; a slug
    # absent follows its project file.
    projects: Mapping[str, Mapping[str, object]] = field(default_factory=dict)
    # The repository each project's settings were set for, by slug (spec
    # tracerworks-dev#123): another one's never land on a new project.
    repos: Mapping[str, str] = field(default_factory=dict)
    # The keys the file holds (`claude.weekly_cap`…): written back even at
    # their default value. Where a value came from, not what a state IS.
    written: frozenset[str] = field(default=frozenset(), compare=False)


#: When a value set takes effect (spec tracerworks-dev#123): at the next
#: pass of the relauncher or the history's minute — « in force within a
#: minute » —; for the workers started after the change; at the
#: dashboard's next refresh.
HOLDS = ("pass", "launch", "serve")


@dataclass(frozen=True)
class Tunable:
    """A setting the dashboard's Settings tab shows and changes (#2190): its
    key in the file, its block in the tab, its label, its kind (a whole
    number or a switch), its unit and bounds (`maximum` None: no upper one).
    A whole number whose default is None is optional: absent, another
    default holds (the project file's, said by the caller). Its phrase
    (`description`) and when it takes effect (`holds`, one of `HOLDS`) are
    the web app's (spec tracerworks-dev#123)."""

    key: str
    block: str
    label: str
    unit: str = ""
    minimum: int | None = None
    maximum: int | None = None
    kind: str = "int"  # "int" | "bool" | "choice"
    description: str = ""
    holds: str = "pass"
    choices: tuple[str, ...] = ()


#: The machine's file says it, until the Settings say otherwise.
_MACHINE_FILE = "Its default is the machine file's."


# The tab's blocks, in their order: (key, label, phrase).
BLOCKS: tuple[tuple[str, str, str], ...] = (
    ("launches", "Launches", "What start-next may start, every project together."),
    (
        "memory",
        "Memory",
        "The machine's memory: below these, nothing starts and a worker waits.",
    ),
    ("quotas", "Quotas", "The account's limits, shared by every project."),
    ("alerts", "Alerts", "Where the alerts go, and the machine's own."),
    ("history", "Trends", "How the gauges project the week and the month."),
)
TUNABLES: tuple[Tunable, ...] = (
    Tunable(
        "queue.paused",
        "launches",
        "Queue paused",
        kind="bool",
        description="start-next starts nothing; the workers running go on, and"
        " tracerworks start <n> still does.",
    ),
    Tunable(
        "max_workers",
        "launches",
        "Sessions at most",
        "",
        1,
        3,
        description="Claude sessions working at once on this machine.",
    ),
    Tunable(
        "in_flight",
        "launches",
        "Specs in flight at most",
        "",
        1,
        12,
        description="Every project together; each project may hold fewer. "
        + _MACHINE_FILE,
    ),
    Tunable(
        "provider",
        "launches",
        "Provider of the new workers",
        kind="choice",
        choices=tuple(PROVIDERS),
        holds="launch",
        description="The running workers keep theirs; codex only once its route"
        " is open (codex.available).",
    ),
    Tunable(
        "min_available_memory_mb",
        "memory",
        "Memory to start, runners free",
        "MB",
        1500,
    ),
    Tunable(
        "min_available_memory_mb_runner_busy",
        "memory",
        "Memory to start, a runner busy",
        "MB",
        1500,
        description="While a runner runs a CI.",
    ),
    Tunable(
        "waits.memory_resume_mb",
        "memory",
        "A worker waiting for memory resumes at",
        "MB",
        512,
        description="Its default is each project file's; a project may hold its own.",
    ),
    Tunable(
        "waits.low_memory_minutes",
        "memory",
        "Low memory said after",
        "min",
        1,
        description="Its default is each project file's; a project may hold its own.",
    ),
    Tunable(
        "claude.weekly_cap",
        "quotas",
        "Claude weekly quota above which nothing starts",
        "%",
        50,
        100,
    ),
    Tunable(
        "github.actions_included_minutes",
        "quotas",
        "GitHub Actions minutes included in the month",
        "min",
        0,
        20000,
        description="Its default is the machine file's.",
    ),
    Tunable(
        "alerts.telegram",
        "alerts",
        "Telegram",
        kind="bool",
        description="Off: no alert is sent; all are still listed in Measures.",
    ),
    # the workers' token has none: it guards a secret (#2193); a chantier's
    # family is each project's (spec tracerworks-dev#123)
    *(
        Tunable(f"alerts.{family.key}", "alerts", family.label, kind="bool")
        for family in FAMILIES
        if not family.chantier
    ),
    # the gauges' projections, read by serve at its next refresh
    *(
        Tunable(
            f"history.{name}",
            "history",
            label,
            unit,
            1,
            most,
            description=_MACHINE_FILE,
            holds="serve",
        )
        for name, label, unit, most in (
            ("actions_slope_days", "Actions minutes: slope over", "days", 30),
            ("actions_half_life_hours", "Actions minutes: half-life", "h", None),
            ("claude_week_slope_days", "Claude week: slope over", "days", 30),
            ("claude_week_half_life_hours", "Claude week: half-life", "h", None),
        )
    ),
)
_TUNED = frozenset(t.key for t in TUNABLES)


@dataclass(frozen=True)
class ProjectTunable:
    """A setting of each project the machine serves (spec
    tracerworks-dev#64): its key — its project file's `[section] key`, the
    value in force until the state file says one —, its section in the
    state file (one line per slug), its block in the tab, its label, kind
    and bounds; and how it reads and lays its value on a project's
    settings."""

    key: str
    section: str
    block: str
    label: str
    read: Callable[[Settings], object]
    #: lays a value already checked (`out_of_bounds`) on the settings
    apply: Callable[[Settings, Any], Settings]
    kind: str = "bool"  # "int" | "bool" | "choice" | "list" | "colour" | "text"
    unit: str = ""
    minimum: int | None = None
    maximum: int | None = None
    description: str = ""
    holds: str = "pass"
    #: a choice's words, as the project's settings allow them
    choices: Callable[[Settings], tuple[str, ...]] | None = None
    #: the machine's key whose value, when the file holds it, a project
    #: without its own takes over its project file's (spec
    #: tracerworks-dev#123): the memory waits, an alert family switched for
    #: every project before it was each one's
    over: str | None = None
    #: a list (ticket #128): may it be empty, as its file allows; are its
    #: items regular expressions, compiled before they are written
    empty_ok: bool = False
    patterns: bool = False
    #: a colour's names (spec tracerworks-dev#157): the code's, every project's
    words: tuple[str, ...] = ()
    #: a text's shape, and its words when it is refused
    shape: re.Pattern[str] | None = None
    shape_said: str = ""


# A project's blocks in the tab, in their order: (key, label, phrase).
PROJECT_BLOCKS: tuple[tuple[str, str, str], ...] = (
    ("launches", "Launches", "Which of this project's specs start, and how."),
    ("workers", "Workers", "What a worker of this project may take and run."),
    ("waits", "Waits", "How long before the factory says a spec waits."),
    ("merge_queue", "Merge queue", "How this project's pull requests reach main."),
    ("alerts", "Alerts", "The alerts about this project's specs."),
    ("display", "Display", "How this project looks on every screen."),
)
#: For the workers started after the change.
_LAUNCH = "launch"
#: Claude Code's efforts a worker may start with: never `low`.
EFFORT_CHOICES = tuple(e for e in EFFORTS if e != "low")


def _with(values: tuple[str, ...], own: str) -> tuple[str, ...]:
    """`values`, and the project file's own if it is not one of them."""
    return values if own in values else (*values, own)


def _level(settings: Settings, **values: Any) -> Settings:
    return replace(settings, level=replace(settings.level, **values))


def _waits(name: str, label: str, description: str = "") -> ProjectTunable:
    """A `[waits]` delay, in minutes: one project's, its file's the default."""
    return ProjectTunable(
        f"waits.{name}",
        f"waits_{name}",
        "waits",
        label,
        read=lambda settings: getattr(settings.waits, name),
        apply=lambda settings, value: replace(
            settings, waits=replace(settings.waits, **{name: value})
        ),
        kind="int",
        unit="min",
        minimum=1,
        description=description,
    )


def _queue_int(
    name: str, label: str, unit: str, maximum: int | None, description: str = ""
) -> ProjectTunable:
    return ProjectTunable(
        f"merge_queue.{name}",
        f"merge_queue_{name}",
        "merge_queue",
        label,
        read=lambda settings: getattr(settings.merge_queue, name),
        apply=lambda settings, value: _queue(settings, **{name: value}),
        kind="int",
        unit=unit,
        minimum=1,
        maximum=maximum,
        description=description,
    )


def _patterns(name: str, label: str, description: str) -> ProjectTunable:
    """A `[waits]` list of regular expressions (ticket #128): each compiled
    before it is written; empty, as its file may leave it."""
    return ProjectTunable(
        f"waits.{name}",
        f"waits_{name}",
        "waits",
        label,
        read=lambda settings: getattr(settings.waits, name),
        apply=lambda settings, items: _waits_list(settings, name, items),
        kind="list",
        description=description,
        empty_ok=True,
        patterns=True,
    )


def _waits_list(settings: Settings, name: str, items: Any) -> Settings:
    changes: dict[str, Any] = {name: tuple(items)}
    return replace(settings, waits=replace(settings.waits, **changes))


def _family(family: Family) -> ProjectTunable:
    """A chantier's alert family, switched for one project (spec
    tracerworks-dev#123); a machine's line written before stays every
    project's default."""
    key = family.key
    return ProjectTunable(
        f"alerts.{key}",
        f"alerts_{key}",
        "alerts",
        family.label,
        read=lambda settings: key not in settings.alerts_off,
        apply=lambda settings, on: replace(
            settings,
            alerts_off=settings.alerts_off - {key}
            if on
            else settings.alerts_off | {key},
        ),
        over=f"alerts.{key}",
    )


PROJECT_TUNABLES: tuple[ProjectTunable, ...] = (
    ProjectTunable(
        "chains.early_start",
        "chains",
        "launches",
        "Early start of chained specs",
        read=lambda settings: settings.early_start,
        apply=lambda settings, on: replace(settings, early_start=bool(on)),
        description="A spec chained on another starts on its branch while that"
        " one waits in the merge queue.",
    ),
    ProjectTunable(
        "workers.in_flight",
        "workers_in_flight",
        "launches",
        "Specs in flight at most",
        read=lambda settings: settings.project_in_flight,
        apply=lambda settings, most: replace(settings, project_in_flight=most),
        kind="int",
        minimum=1,
        maximum=12,
        description="Under the machine's limit; none: the machine's alone.",
    ),
    ProjectTunable(
        "workers.model",
        "workers_model",
        "launches",
        "Model",
        read=lambda settings: settings.level.model,
        apply=lambda settings, model: _level(settings, model=str(model)),
        kind="choice",
        choices=lambda settings: _with(settings.level.models, settings.level.model),
        description="A spec's model label wins.",
        holds=_LAUNCH,
    ),
    ProjectTunable(
        "workers.effort",
        "workers_effort",
        "launches",
        "Effort",
        read=lambda settings: settings.level.effort,
        apply=lambda settings, effort: _level(settings, effort=str(effort)),
        kind="choice",
        choices=lambda settings: _with(EFFORT_CHOICES, settings.level.effort),
        description="A spec's effort label wins. Never low.",
        holds=_LAUNCH,
    ),
    ProjectTunable(
        "workers.memory_max",
        "workers_memory_max",
        "workers",
        "Memory cap of a worker",
        read=lambda settings: settings.worker_memory_max_gb,
        apply=lambda settings, gb: replace(settings, worker_memory_max_gb=gb),
        kind="int",
        unit="GB",
        minimum=1,
        description="Its scope's MemoryMax, its swap included. " + _MACHINE_FILE,
        holds=_LAUNCH,
    ),
    ProjectTunable(
        "workers.test_max_minutes",
        "workers_test_max_minutes",
        "workers",
        "A test command may run",
        read=lambda settings: settings.worker_test_max_minutes,
        apply=lambda settings, most: replace(settings, worker_test_max_minutes=most),
        kind="int",
        unit="min",
        minimum=1,
        description="Past this, the test is stopped and its worker told. "
        + _MACHINE_FILE,
    ),
    ProjectTunable(
        "workers.background_max_minutes",
        "workers_background_max_minutes",
        "workers",
        "A background job may run",
        read=lambda settings: settings.worker_background_max_minutes,
        apply=lambda settings, most: replace(
            settings, worker_background_max_minutes=most
        ),
        kind="int",
        unit="min",
        minimum=1,
        description="A worker at rest on its own job is not parked, up to this. "
        + _MACHINE_FILE,
    ),
    ProjectTunable(
        "workers.test_commands",
        "workers_test_commands",
        "workers",
        "Test commands",
        read=lambda settings: settings.worker_test_commands,
        apply=lambda settings, items: replace(
            settings, worker_test_commands=tuple(items)
        ),
        kind="list",
        description="What counts as a test run: a program and the words after it.",
    ),
    ProjectTunable(
        "workers.primer_rules",
        "workers_primer_rules",
        "workers",
        "Primer rules",
        read=lambda settings: settings.primer_rules,
        apply=lambda settings, items: replace(settings, primer_rules=tuple(items)),
        kind="list",
        description="The worker's standing orders; {branch} and {memory_marker}"
        " are replaced in each.",
        holds=_LAUNCH,
    ),
    _waits(
        "human_minutes",
        "Waits for a human after",
        "Past this, its spec takes the human label, with a comment.",
    ),
    _waits("parked_red_minutes", "A red nobody resumed after"),
    _waits("permission_ask_minutes", "A permission prompt waits"),
    _waits("no_ci_minutes", "A pull request without CI after"),
    _waits("conflict_minutes", "A conflict wakes its worker after"),
    _waits("red_unowned_minutes", "A red without a worker said after"),
    _waits(
        "death_cause_minutes",
        "An OOM kill causes a death within",
        "Before a worker's session died.",
    ),
    _waits(
        "death_again_minutes",
        "A second death is not resumed within",
        "After its resume: an alert instead.",
    ),
    ProjectTunable(
        "waits.memory_resume_mb",
        "waits_memory_resume_mb",
        "waits",
        "A worker waiting for memory resumes at",
        read=lambda settings: settings.waits.memory_resume_mb,
        apply=lambda settings, mb: replace(
            settings, waits=replace(settings.waits, memory_resume_mb=mb)
        ),
        kind="int",
        unit="MB",
        minimum=512,
        description="This project's own, over the machine's.",
        over="waits.memory_resume_mb",
    ),
    ProjectTunable(
        "waits.low_memory_minutes",
        "waits_low_memory_minutes",
        "waits",
        "Low memory said after",
        read=lambda settings: settings.waits.low_memory_minutes,
        apply=lambda settings, most: replace(
            settings, waits=replace(settings.waits, low_memory_minutes=most)
        ),
        kind="int",
        unit="min",
        minimum=1,
        description="This project's own, over the machine's.",
        over="waits.low_memory_minutes",
    ),
    _patterns(
        "decision",
        "Decisions that ask you",
        "Patterns that stop a worker on needs-human.",
    ),
    _patterns(
        "permission_ask",
        "Permission prompts that ask you",
        "Patterns of a prompt that waits for you, never answered alone.",
    ),
    ProjectTunable(
        "merge_queue.reuse",
        "merge_queue_reuse",
        "merge_queue",
        "Reuse an earlier green",
        read=lambda settings: settings.merge_queue.reuse,
        apply=lambda settings, on: _queue(settings, reuse=bool(on)),
        description="A head without its own green enters the queue on an"
        " earlier head's, for the same file tree or the same code diff.",
    ),
    ProjectTunable(
        "merge_queue.flaky_max_tests",
        "merge_queue_flaky_max_tests",
        "merge_queue",
        "Flaky tests rerun at most",
        read=lambda settings: settings.merge_queue.flaky_max_tests,
        apply=lambda settings, most: _queue(settings, flaky_max_tests=most),
        kind="int",
        unit="tests",
        minimum=0,
        maximum=10,
        description="A red on at most this many tests, none in a file the pull"
        " request changes, is rerun once. 0: a red is never rerun.",
    ),
    _queue_int(
        "merge_error_passes",
        "Merge errors before sending back",
        "",
        10,
        "A pull request GitHub cannot merge this many passes leaves the queue.",
    ),
    _queue_int("flaky_bug_times", "A flaky test opens its bug after", "reds", None),
    _queue_int("flaky_bug_days", "Those reds counted over", "days", None),
    _queue_int(
        "flaky_bug_close_days",
        "A flaky bug closes after",
        "days",
        None,
        "Without a new red.",
    ),
    ProjectTunable(
        "merge_queue.reuse_ignore",
        "merge_queue_reuse_ignore",
        "merge_queue",
        "Files a reuse ignores",
        read=lambda settings: settings.merge_queue.reuse_ignore,
        apply=lambda settings, items: _queue(settings, reuse_ignore=tuple(items)),
        kind="list",
        description="A reused green may differ by these files.",
        empty_ok=True,
    ),
    *(_family(family) for family in FAMILIES if family.chantier),
    # its look (spec tracerworks-dev#157): the rank's pastel and the slug
    # until one is chosen
    ProjectTunable(
        "display.color",
        "display_color",
        "display",
        "Colour",
        read=color_of,
        apply=lambda settings, color: replace(settings, color=str(color)),
        kind="colour",
        choices=lambda settings: PALETTE,
        words=PALETTE,
        description="Its pills and its dot in the project filter."
        " None chosen: its rank's.",
        holds="serve",
    ),
    ProjectTunable(
        "display.short",
        "display_short",
        "display",
        "Trigram",
        read=short_of,
        apply=lambda settings, short: replace(settings, short=str(short)),
        kind="text",
        shape=SHORT,
        shape_said="2 to 4 lowercase letters or digits",
        description=SHORT_RULE + " None chosen: its slug.",
        holds="serve",
    ),
)
#: The trigram's key: one project's on the machine.
_SHORT = "display.short"
_BY_PROJECT_KEY = {t.key: t for t in PROJECT_TUNABLES}
#: Each project's setting by its key.
PROJECT_BY_KEY = _BY_PROJECT_KEY


def _queue(settings: Settings, **values: object) -> Settings:
    queue = replace(settings.merge_queue, **values)  # type: ignore[arg-type]
    return replace(settings, merge_queue=queue)


_BY_SECTION = {t.section: t for t in PROJECT_TUNABLES}
#: The section of each project's repository, by slug.
_REPOS = "repos"


# a key, or under a project's section a slug (spec tracerworks-dev#64)
_LINE = re.compile(
    r"^(?P<indent> *)(?P<key>[a-z0-9_][a-z0-9_-]*):(?: +(?P<value>.*))?$"
)

# key path → (field, parser)
_INT = "int"
_BOOL = "bool"
_PROVIDER = "provider"
_OPTIONAL_INT = "optional_int"
_FAMILY = "family"  # a switch kept as membership of `alerts_off`
_SCHEMA: dict[str, tuple[str, str]] = {
    "provider": ("provider", _PROVIDER),
    "claude.weekly_used": ("claude_weekly_used", _OPTIONAL_INT),
    "claude.weekly_cap": ("claude_weekly_cap", _INT),
    "codex.available": ("codex_available", _BOOL),
    "max_workers": ("max_workers", _INT),
    "min_available_memory_mb": ("min_available_memory_mb", _INT),
    "min_available_memory_mb_runner_busy": (
        "min_available_memory_mb_runner_busy",
        _INT,
    ),
    "queue.paused": ("queue_paused", _BOOL),
    "github.actions_included_minutes": (
        "github_actions_included_minutes",
        _OPTIONAL_INT,
    ),
    "alerts.telegram": ("alerts_telegram", _BOOL),
    # a chantier's family written here before it was each project's (spec
    # tracerworks-dev#123) is still read: every project's default
    **{f"alerts.{f.key}": ("alerts_off", _FAMILY) for f in FAMILIES},
    "in_flight": ("in_flight", _OPTIONAL_INT),
    "waits.memory_resume_mb": ("waits_memory_resume_mb", _OPTIONAL_INT),
    "waits.low_memory_minutes": ("waits_low_memory_minutes", _OPTIONAL_INT),
    **{
        f"history.{name}": (f"history_{name}", _OPTIONAL_INT)
        for name in (
            "actions_slope_days",
            "actions_half_life_hours",
            "claude_week_slope_days",
            "claude_week_half_life_hours",
        )
    },
}
_SECTIONS = {"claude", "codex", "queue", "github", "alerts", "waits", "history"}
#: A choice written: a model's alias (`opus[1m]`), an effort.
_WORD = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\[\]_-]*")


#: The machine's values laid on every project's settings (spec
#: tracerworks-dev#123), when the file holds one.
def _setting(name: str) -> Callable[[Settings, Any], Settings]:
    return lambda settings, value: replace(settings, **{name: value})


_LAID: dict[str, Callable[[Settings, Any], Settings]] = {
    "in_flight": _setting("in_flight"),
    **{
        f"history.{name}": _setting(name)
        for name in (
            "actions_slope_days",
            "actions_half_life_hours",
            "claude_week_slope_days",
            "claude_week_half_life_hours",
        )
    },
}
_COMMENTS = {
    "provider": "claude | codex — for the NEXT workers",
    "claude.weekly_used": "declared: tracerworks quota <pct>",
    "codex.available": "opened once the Codex route is validated",
}


def _parse_value(kind: str, raw: str, where: str) -> object:
    if kind == _PROVIDER:
        if raw not in PROVIDERS:
            raise StateFileError(
                f"{where}: provider must be one of {sorted(PROVIDERS)}"
            )
        return raw
    if kind in (_BOOL, _FAMILY):
        if raw not in ("true", "false"):
            raise StateFileError(f"{where}: expected true or false, got {raw!r}")
        return raw == "true"
    if kind == _OPTIONAL_INT and raw in ("", "null", "~"):
        return None
    if not re.fullmatch(r"[0-9]+", raw):
        raise StateFileError(f"{where}: expected a non-negative integer, got {raw!r}")
    return int(raw)


def parse(text: str, source: str = "state.yaml") -> State:
    values: dict[str, object] = {}
    written: set[str] = set()
    projects: dict[str, dict[str, object]] = {}
    repos: dict[str, str] = {}
    section: str | None = None
    # a project's list being read (ticket #128): its setting, slug, items
    listed: tuple[ProjectTunable, str, list[str]] | None = None

    def closed() -> None:
        nonlocal listed
        if listed is not None:
            tunable, slug, items = listed
            checked = _project_checked(tunable, slug, tuple(items))
            projects.setdefault(tunable.key, {})[slug] = checked
            listed = None

    for number, line in enumerate(text.splitlines(), start=1):
        where = f"{source}:{number}"
        item = _ITEM.match(line.rstrip())
        if item is not None:  # read whole: a `#` in it is no comment
            if listed is None:
                raise StateFileError(f"{where}: an item outside a project's list")
            listed[2].append(_item(item["item"], where))
            continue
        stripped = re.sub(r"\s+#.*$|^\s*#.*$", "", line).rstrip()
        if not stripped:
            continue
        closed()
        match = _LINE.match(stripped)
        if not match:
            raise StateFileError(f"{where}: cannot read {line!r}")
        indent, key, value = match["indent"], match["key"], match["value"]
        if indent == "":
            if value is None:
                if key not in _SECTIONS | {_REPOS} and key not in _BY_SECTION:
                    raise StateFileError(f"{where}: unknown section {key!r}")
                section = key
                continue
            section = None
            path = key
        elif indent == "  " and section in _BY_SECTION:
            tunable = _BY_SECTION[section]
            raw = (value or "").strip()
            if tunable.kind == "list":
                if value is None:
                    _check_slug(key)
                    listed = (tunable, key, [])
                    continue
                if raw != "[]":
                    raise StateFileError(f"{where} ({section}): expected a list")
                checked = _project_checked(tunable, key, ())
                projects.setdefault(tunable.key, {})[key] = checked
                continue
            read = _project_checked(tunable, key, _parse_project(tunable, raw, where))
            projects.setdefault(tunable.key, {})[key] = read
            continue
        elif indent == "  " and section == _REPOS:
            _check_slug(key)
            repo = (value or "").strip()
            if not REPO.fullmatch(repo):
                raise StateFileError(f"{where}: {repo!r} is not a repository")
            repos[key] = repo
            continue
        elif indent == "  " and section is not None:
            path = f"{section}.{key}"
        else:
            raise StateFileError(f"{where}: unexpected indentation")
        if path not in _SCHEMA:
            raise StateFileError(f"{where}: unknown key {path!r}")
        name, kind = _SCHEMA[path]
        read = _parse_value(kind, (value or "").strip(), f"{where} ({path})")
        if kind == _FAMILY:
            family = path.split(".", 1)[1]
            off = set(values.get(name, frozenset()))  # type: ignore[call-overload]
            values[name] = frozenset(off - {family} if read else off | {family})
        else:
            values[name] = read
        if not _at_default(path, value_of(_partial(values), path)):
            written.add(path)
    closed()
    _check_shorts(projects.get(_SHORT, {}), (), source)
    # each value checked per key above
    state = replace(
        State(),
        **values,  # type: ignore[arg-type]
        projects=projects,
        repos=repos,
        written=frozenset(written),
    )
    _check(state, source)
    return state


#: An item of a project's list: a JSON string, its quotes, `#` and accents
#: kept (ticket #128) — a subset of YAML's double-quoted strings.
_ITEM = re.compile(r'^    - (?P<item>".*")$')


def _item(raw: str, where: str) -> str:
    try:
        item = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise StateFileError(
            f"{where}: cannot read the item {raw} ({exc.msg})"
        ) from exc
    if not isinstance(item, str):
        raise StateFileError(f"{where}: cannot read the item {raw}")
    return item


def _parse_project(tunable: ProjectTunable, raw: str, where: str) -> object:
    where = f"{where} ({tunable.section})"
    if tunable.kind == "bool":
        return _parse_value(_BOOL, raw, where)
    if tunable.kind in ("choice", "colour", "text"):
        return raw
    return _parse_value(_INT, raw, where)


def _project_checked(tunable: ProjectTunable, slug: str, value: object) -> object:
    """`value` for `slug`, or StateFileError naming why not: the machine's
    settings' bounds and words (`out_of_bounds`)."""
    _check_slug(slug)
    problem = out_of_bounds(tunable, value)
    if value is None or problem is not None:
        raise StateFileError(problem or f"{tunable.key} must have a value")
    return value


def _check_slug(slug: str) -> None:
    if not SLUG.fullmatch(slug):
        raise StateFileError(f"{slug!r} is not a project's slug")


def project_value(state: State, slug: str, key: str) -> object | None:
    """What the file says of `key` for the project `slug`; None: nothing,
    its project file's value holds."""
    return state.projects.get(key, {}).get(slug)


def assign_project(
    state: State,
    slug: str,
    changes: Mapping[str, object | None],
    repo: str | None = None,
    *,
    served: Collection[str] = (),
) -> State:
    """`state` with the project `slug`'s `changes` (key → value; None
    removes it, and the project file's comes back) — or StateFileError
    naming the first one refused. `repo`: the repository they are set for,
    kept while the project has a value set. `served`: the machine's
    projects, whose slugs are their pills' while they have no trigram."""
    _check_slug(slug)
    projects = {key: dict(slugs) for key, slugs in state.projects.items()}
    for key, value in changes.items():
        tunable = _BY_PROJECT_KEY.get(key)
        if tunable is None:
            raise StateFileError(f"unknown setting {key!r} for a project")
        if value is None:
            projects.get(key, {}).pop(slug, None)
            continue
        if tunable.kind == "list" and isinstance(value, list):
            value = tuple(value)  # as read back
        projects.setdefault(key, {})[slug] = _project_checked(tunable, slug, value)
    kept = {k: v for k, v in projects.items() if v}
    if changes.get(_SHORT) is not None:
        _check_shorts(kept.get(_SHORT, {}), served, "", only=slug)
    repos = dict(state.repos)
    if repo is not None:
        repos[slug] = repo
    set_now = _set(kept)
    repos = {s: r for s, r in repos.items() if s in set_now}
    return replace(state, projects=kept, repos=repos)


def _check_shorts(
    shorts: Mapping[str, object],
    served: Collection[str],
    source: str,
    only: str | None = None,
) -> None:
    """No two projects' pills say one trigram (spec tracerworks-dev#157):
    StateFileError naming the project that bears it — `only`'s, or any."""
    own = {s: str(v) for s, v in shorts.items()}
    for slug in [only] if only is not None else sorted(own):
        other = taken_by(slug, own[slug], own, served)
        if other is not None:
            problem = f"{_SHORT}: {own[slug]!r} is taken by the project {other}"
            raise StateFileError(f"{source}: {problem}" if source else problem)


def forget_project(state: State, slug: str) -> State:
    """`state` without anything set for the project `slug` (spec
    tracerworks-dev#123): what `project remove` leaves."""
    projects = {
        key: {s: v for s, v in by_slug.items() if s != slug}
        for key, by_slug in state.projects.items()
    }
    return replace(
        state,
        projects={k: v for k, v in projects.items() if v},
        repos={s: r for s, r in state.repos.items() if s != slug},
    )


def set_slugs(state: State) -> frozenset[str]:
    """The projects the file sets a value for."""
    return _set(state.projects)


def _set(projects: Mapping[str, Mapping[str, object]]) -> frozenset[str]:
    return frozenset(slug for by_slug in projects.values() for slug in by_slug)


@dataclass(frozen=True)
class InForce:
    """The state file as every reader takes it (spec tracerworks-dev#123):
    read once for a pass, a project the machine does not serve set aside
    (`ignored`, its slugs) — and each project's settings in force."""

    state: State
    ignored: tuple[str, ...] = ()

    def of(self, settings: Settings) -> Settings:
        """A project's settings in force: its file's, under what the state
        file sets for it."""
        return tuned(settings, self.state)


def in_force(path: Path, slugs: Collection[str]) -> InForce:
    """The state file, the machine's projects (`slugs`) kept: a slug it does
    not serve is set aside, never applied nor a stop — StateFileError still
    for a file that cannot be trusted as written."""
    return set_aside(load(path), slugs)


def set_aside(state: State, slugs: Collection[str]) -> InForce:
    """`state` as read, a project not among `slugs` set aside."""
    ignored = tuple(sorted(set_slugs(state) - set(slugs)))
    for slug in ignored:
        state = forget_project(state, slug)
    return InForce(state, ignored)


def say_ignored(reading: InForce, path: Path, say: Callable[[str], None]) -> None:
    """The slugs set aside, said once (spec tracerworks-dev#123): a mark
    beside the file keeps what was said, for every reader of the machine —
    said again when they change, and after they were gone. A mark that
    cannot be written: said at each reading, never silent."""
    mark = path.with_name(f".{path.name}.ignored")
    now = " ".join(reading.ignored)
    try:
        before = mark.read_text(encoding="utf-8")
    except OSError:
        before = ""
    if now == before:
        return
    try:
        if now:
            mark.write_text(now, encoding="utf-8")
        else:
            mark.unlink(missing_ok=True)
    except OSError:
        pass
    if not reading.ignored:
        return
    quoted = ", ".join(repr(slug) for slug in reading.ignored)
    text = texts.STATE_IGNORED_ONE if len(reading.ignored) == 1 else texts.STATE_IGNORED
    slug = reading.ignored[0] if len(reading.ignored) == 1 else "<slug>"
    say(text.format(path=path, slugs=quoted, slug=slug))


def project_defaults(settings: Settings) -> dict[str, object]:
    """A project file's values of `PROJECT_TUNABLES`: each one's default."""
    return {t.key: t.read(settings) for t in PROJECT_TUNABLES}


def machine_tuned(settings: Settings, state: State) -> Settings:
    """The machine's values in force (spec tracerworks-dev#123) laid over a
    project's files': its own keys, and those it sets for every project
    (`over`) — never a project's own. What the machine's block says."""
    for key, lay in _LAID.items():
        value = value_of(state, key)
        if value is not None:
            settings = lay(settings, value)
    for tunable in PROJECT_TUNABLES:
        value = machine_over(state, tunable)
        if value is not None:
            settings = tunable.apply(settings, value)
    return settings


def tuned(settings: Settings, state: State) -> Settings:
    """A project's settings with what the state file sets laid over its
    files' (spec tracerworks-dev#64): the machine's values, then the
    project's own, over what the machine sets for every project (`over`,
    spec tracerworks-dev#123). The values in force."""
    settings = machine_tuned(settings, state)
    for tunable in PROJECT_TUNABLES:
        value = project_value(state, settings.slug, tunable.key)
        if value is not None:
            settings = tunable.apply(settings, value)
    return settings


def machine_over(state: State, tunable: ProjectTunable) -> object | None:
    """What the machine sets under a project's own value (spec
    tracerworks-dev#123): its memory waits; an alert family a line switched
    for every project before. None: the project file's holds."""
    if tunable.over is None or tunable.over not in state.written:
        return None
    return value_of(state, tunable.over)


def alerts_off(state: State, slug: str) -> frozenset[str]:
    """The families of alerts not sent for the project `slug` (#2193, spec
    tracerworks-dev#123): the machine's switched off, and its chantiers' as
    its page sets them — else as a line set them for every project."""
    off = set(state.alerts_off)
    for family in FAMILIES:
        if family.chantier:
            on = project_value(state, slug, f"alerts.{family.key}")
            if on is not None:
                (off.discard if on else off.add)(family.key)
    return frozenset(off)


def machine_defaults(settings: Settings) -> dict[str, object]:
    """The defaults of the machine's optional values (spec
    tracerworks-dev#123): what its files say — its `[workers] in_flight`,
    its `[history]`, its first project's memory waits."""
    return {
        "in_flight": settings.in_flight,
        "waits.memory_resume_mb": settings.waits.memory_resume_mb,
        "waits.low_memory_minutes": settings.waits.low_memory_minutes,
        "history.actions_slope_days": settings.actions_slope_days,
        "history.actions_half_life_hours": settings.actions_half_life_hours,
        "history.claude_week_slope_days": settings.claude_week_slope_days,
        "history.claude_week_half_life_hours": settings.claude_week_half_life_hours,
    }


def project_choices(settings: Settings) -> dict[str, tuple[str, ...]]:
    """A project's words for each of its choices: its models, the efforts."""
    return {
        t.key: t.choices(settings) for t in PROJECT_TUNABLES if t.choices is not None
    }


def value_of(state: State, key: str) -> object:
    name, kind = _SCHEMA[key]
    if kind == _FAMILY:
        return key.split(".", 1)[1] not in state.alerts_off
    return getattr(state, name)


def default_of(key: str) -> object:
    return value_of(State(), key)


def _at_default(key: str, value: object) -> bool:
    """A setting of the tab at its code default IS the default: not kept as
    set, so a PR that changes the default still applies (#2190, story 22) —
    the file written before #2190 held every key at its value."""
    return key in _TUNED and value == default_of(key)


def _partial(values: Mapping[str, object]) -> State:
    return replace(State(), **values)  # type: ignore[arg-type]  # checked per key


def bounds_of(tunable: Tunable | ProjectTunable) -> str:
    if tunable.maximum is None:
        return f"at least {tunable.minimum}"
    return f"from {tunable.minimum} to {tunable.maximum}"


def out_of_bounds(tunable: Tunable | ProjectTunable, value: object) -> str | None:
    """Why `value` cannot be this setting, or None. None is the value of an
    optional setting of the machine left to its other default."""
    if tunable.kind == "bool":
        if isinstance(value, bool):
            return None
        return f"{tunable.key} must be true or false, not {value!r}"
    if tunable.kind == "list":
        return _list_problem(tunable, value)
    if isinstance(tunable, ProjectTunable) and tunable.kind == "colour":
        if isinstance(value, str) and value in tunable.words:
            return None
        return f"{tunable.key} must be one of {list(tunable.words)}, not {value!r}"
    if isinstance(tunable, ProjectTunable) and tunable.kind == "text":
        if isinstance(value, str) and tunable.shape and tunable.shape.fullmatch(value):
            return None
        return f"{tunable.key} must be {tunable.shape_said}, not {value!r}"
    if tunable.kind == "choice":
        allowed = tunable.choices if isinstance(tunable, Tunable) else ()
        if isinstance(value, str) and (
            value in allowed if allowed else _WORD.fullmatch(value) is not None
        ):
            return None
        if allowed:
            return f"{tunable.key} must be one of {list(allowed)}, not {value!r}"
        return f"{tunable.key} must be a name, not {value!r}"
    if value is None and tunable.key in _SCHEMA and default_of(tunable.key) is None:
        return None
    if (
        type(value) is int
        and (tunable.minimum is None or value >= tunable.minimum)
        and (tunable.maximum is None or value <= tunable.maximum)
    ):
        return None
    return f"{tunable.key} must be a whole number {bounds_of(tunable)}, not {value!r}"


def _list_problem(tunable: Tunable | ProjectTunable, value: object) -> str | None:
    """Why `value` cannot be this list (ticket #128): its items strings on
    one line each, not empty; the list empty only where its file allows it;
    a pattern that does not compile, named with its error."""
    key = tunable.key
    if not isinstance(value, tuple | list) or not all(
        isinstance(v, str) for v in value
    ):
        return f"{key} must be a list of strings, not {value!r}"
    if not value and not getattr(tunable, "empty_ok", False):
        return f"{key} must hold at least one item"
    for item in value:
        if not item.strip():
            return f"{key}: an item is empty"
        if "\n" in item or "\r" in item:
            return f"{key}: {item!r} holds a line break"
        if getattr(tunable, "patterns", False):
            try:
                re.compile(item)
            except re.error as exc:
                return f"{key}: {item!r} is no regular expression ({exc})"
    return None


def _check(state: State, source: str) -> None:
    for tunable in TUNABLES:
        problem = out_of_bounds(tunable, value_of(state, tunable.key))
        if problem is not None:
            raise StateFileError(f"{source}: {problem}" if source else problem)
    if state.claude_weekly_used is not None and state.claude_weekly_used > 100:
        raise StateFileError(f"{source}: claude.weekly_used must be within 0..100")


def _checked_value(key: str, kind: str, value: object) -> object:
    if kind == _PROVIDER and value not in PROVIDERS:
        raise StateFileError(f"provider must be one of {sorted(PROVIDERS)}")
    if kind in (_BOOL, _FAMILY) and not isinstance(value, bool):
        raise StateFileError(f"{key} must be true or false, not {value!r}")
    if kind in (_INT, _OPTIONAL_INT) and (type(value) is not int or value < 0):
        raise StateFileError(
            f"{key} must be a non-negative whole number, not {value!r}"
        )
    return value


def assign(state: State, changes: Mapping[str, object]) -> State:
    """`state` with `changes` (key → value; None removes the key, and its
    default comes back) — or StateFileError naming the first value refused."""
    values: dict[str, object] = {}
    written = set(state.written)
    off = set(state.alerts_off)
    for key, value in changes.items():
        if key not in _SCHEMA:
            raise StateFileError(f"unknown setting {key!r}")
        name, kind = _SCHEMA[key]
        if kind == _FAMILY:
            on = True if value is None else _checked_value(key, kind, value)
            family = key.split(".", 1)[1]
            off = off - {family} if on else off | {family}
            values[name] = frozenset(off)
            (written.discard if on else written.add)(key)
            continue
        if value is None:
            values[name] = default_of(key)
            written.discard(key)
            continue
        values[name] = _checked_value(key, kind, value)
        (written.discard if _at_default(key, value) else written.add)(key)
    # each value checked per key above
    changed = replace(state, **values, written=frozenset(written))  # type: ignore[arg-type]
    _check(changed, "")
    if changes.get("provider") == "codex" and not changed.codex_available:
        # the command line's refusal, the Settings' too (#571)
        raise StateFileError(texts.CODEX_CLOSED)
    return changed


def _raw(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def render(state: State) -> str:
    """The keys the file held, and any other away from its default: a key
    never touched stays out, and follows the code's default."""
    kept = [
        key
        for key in _SCHEMA
        if key in state.written or value_of(state, key) != default_of(key)
    ]
    lines = ["# Written by tracerworks"]
    section = ""
    for key in sorted(kept, key=lambda k: ("." in k, k)):
        head, _, tail = key.rpartition(".")
        if head and head != section:
            lines.append(f"{head}:")
            section = head
        line = f"{'  ' if head else ''}{tail}: {_raw(value_of(state, key))}"
        comment = _COMMENTS.get(key)
        lines.append(f"{line}  # {comment}" if comment else line)
    for tunable in PROJECT_TUNABLES:  # spec tracerworks-dev#64
        by_slug = state.projects.get(tunable.key) or {}
        if by_slug:
            lines.append(f"{tunable.section}:  # {tunable.key}, by project")
            for slug in sorted(by_slug):
                lines += _project_lines(tunable, slug, by_slug[slug])
    repos = {s: r for s, r in state.repos.items() if s in set_slugs(state)}
    if repos:  # spec tracerworks-dev#123
        lines.append(f"{_REPOS}:  # each project's repository, by slug")
        lines += [f"  {slug}: {repos[slug]}" for slug in sorted(repos)]
    return "\n".join(lines) + "\n"


def _project_lines(tunable: ProjectTunable, slug: str, value: object) -> list[str]:
    if tunable.kind != "list":
        return [f"  {slug}: {_raw(value)}"]
    items: tuple[str, ...] = tuple(value) if isinstance(value, tuple | list) else ()
    if not items:
        return [f"  {slug}: []"]
    return [f"  {slug}:"] + [
        f"    - {json.dumps(item, ensure_ascii=False)}" for item in items
    ]


def load(path: Path) -> State:
    """The file as written, or the defaults when it is missing — every
    project it sets kept: what a writer starts again from. A reader takes
    `in_force`."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return State()
    return parse(text, str(path))


def save(path: Path, state: State) -> None:
    """Write atomically — a file beside it, then renamed over it — and only
    what `parse` would accept back: a failed write leaves the last one."""
    text = render(state)
    parse(text, str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(text)
        Path(tmp).replace(path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def update(path: Path, change: Callable[[State], State]) -> tuple[State, State]:
    """Read the file again, change it, write it: (before, after). What the
    command line and the dashboard write, so that neither loses the other's
    keys."""
    before = load(path)
    after = change(before)
    save(path, after)
    return before, after
