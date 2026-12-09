"""The operator's state file as the Settings tab writes it (#2190): bounds on
writing as on reading, a key never written follows the default, an atomic
write, and the command line that never loses what the tab set."""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest

from tests.tracerworks.fakes import recorded_settings
from tracerworks.state_file import (
    PROJECT_TUNABLES,
    TUNABLES,
    ProjectTunable,
    State,
    StateFileError,
    Tunable,
    alerts_off,
    assign,
    assign_project,
    default_of,
    forget_project,
    in_force,
    load,
    machine_over,
    parse,
    project_value,
    render,
    save,
    say_ignored,
    tuned,
    update,
    value_of,
)


def keys(text: str) -> list[str]:
    return [
        line.split(":")[0].strip()
        for line in text.splitlines()
        if line and not line.startswith("#")
    ]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("max_workers", 1),
        ("max_workers", 3),
        ("min_available_memory_mb", 1500),
        ("min_available_memory_mb_runner_busy", 6000),
        ("claude.weekly_cap", 50),
        ("claude.weekly_cap", 100),
    ],
)
def test_each_setting_round_trips_within_its_bounds(key: str, value: int) -> None:
    state = assign(State(), {key: value})
    read = parse(render(state))
    assert value_of(read, key) == value
    assert key in read.written


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("max_workers", 0),
        ("max_workers", 4),
        ("min_available_memory_mb", 1499),
        ("min_available_memory_mb_runner_busy", 0),
        ("claude.weekly_cap", 49),
        ("claude.weekly_cap", 101),
        ("max_workers", "2"),
        ("max_workers", True),
        ("max_workers", 2.0),
    ],
)
def test_a_value_out_of_its_bounds_is_refused_with_its_reason(
    key: str, value: object
) -> None:
    with pytest.raises(StateFileError, match=key.replace(".", r"\.")):
        assign(State(), {key: value})


@pytest.mark.parametrize(
    "text",
    [
        "max_workers: 4\n",
        "min_available_memory_mb: 1000\n",
        "min_available_memory_mb_runner_busy: 1499\n",
        "claude:\n  weekly_cap: 40\n",
    ],
)
def test_a_value_out_of_its_bounds_in_the_file_is_a_loud_error(text: str) -> None:
    with pytest.raises(StateFileError, match="must be a whole number"):
        parse(text)


def test_an_unknown_setting_is_refused() -> None:
    with pytest.raises(StateFileError, match="unknown setting"):
        assign(State(), {"max_worker": 2})


def test_a_key_never_written_stays_out_and_follows_the_default() -> None:
    assert keys(render(State())) == []
    state = assign(State(), {"max_workers": 1})
    assert keys(render(state)) == ["max_workers"]


def test_a_setting_at_its_default_value_is_the_default() -> None:
    """Story 22: it then follows a PR that changes the code's default."""
    state = assign(State(), {"max_workers": 1})
    back = assign(state, {"max_workers": default_of("max_workers")})
    assert keys(render(back)) == []
    assert "max_workers" not in back.written


def test_none_removes_the_key_and_the_default_comes_back() -> None:
    state = parse("max_workers: 1\nmin_available_memory_mb: 3000\n")
    back = assign(state, {"max_workers": None})
    assert back.max_workers == State().max_workers
    assert keys(render(back)) == ["min_available_memory_mb"]


def test_a_file_written_before_follows_the_defaults_again() -> None:
    """The file `tracerworks` wrote until #2190 held every key, the tab's
    settings at their defaults: those are the defaults, not set by the file
    — the provider too, a setting of the page since spec
    tracerworks-dev#123; what the command line declared stays."""
    before = (
        "provider: claude\nclaude:\n  weekly_used: null\n  weekly_cap: 80\n"
        "codex:\n  available: false\nmax_workers: 2\n"
        "min_available_memory_mb: 2500\nmin_available_memory_mb_runner_busy: 3500\n"
    )
    read = parse(before)
    assert read.written == {"claude.weekly_used", "codex.available"}
    assert keys(render(read)) == [
        "claude",
        "weekly_used",
        "codex",
        "available",
    ]
    assert parse(render(read)) == read


def test_every_tunable_has_its_bounds_and_its_default_within_them() -> None:
    for tunable in TUNABLES:
        default = default_of(tunable.key)
        if tunable.kind == "bool":
            assert isinstance(default, bool), tunable.key
            continue
        if tunable.kind == "choice":  # spec tracerworks-dev#123
            assert default in tunable.choices, tunable.key
            continue
        assert tunable.minimum is not None, tunable.key
        if default is None:  # optional: the project file's default holds
            continue
        assert isinstance(default, int)
        assert default >= tunable.minimum
        assert tunable.maximum is None or default <= tunable.maximum


def test_the_queue_pause_round_trips_and_is_off_by_default() -> None:
    assert State().queue_paused is False
    paused = parse(render(assign(State(), {"queue.paused": True})))
    assert paused.queue_paused is True
    assert keys(render(paused)) == ["queue", "paused"]
    with pytest.raises(StateFileError, match=r"queue\.paused must be true or false"):
        assign(State(), {"queue.paused": 1})
    with pytest.raises(StateFileError, match="expected true or false"):
        parse("queue:\n  paused: yes\n")


@pytest.mark.parametrize("minutes", [0, 3000, 20000])
def test_the_included_minutes_round_trip_within_their_bounds(minutes: int) -> None:
    read = parse(render(assign(State(), {"github.actions_included_minutes": minutes})))
    assert read.github_actions_included_minutes == minutes


def test_the_included_minutes_are_optional_and_bounded() -> None:
    assert State().github_actions_included_minutes is None, "the project file's"
    with pytest.raises(StateFileError, match="from 0 to 20000"):
        assign(State(), {"github.actions_included_minutes": 20001})
    with pytest.raises(StateFileError, match="from 0 to 20000"):
        parse("github:\n  actions_included_minutes: 30000\n")
    back = assign(
        assign(State(), {"github.actions_included_minutes": 5000}),
        {"github.actions_included_minutes": None},
    )
    assert back.github_actions_included_minutes is None
    assert keys(render(back)) == []


def test_a_failed_write_leaves_the_last_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "state.yaml"
    save(path, assign(State(), {"max_workers": 1}))
    before = path.read_text()

    def broken(self: Path, target: Path) -> Path:
        raise OSError("disk full")

    monkeypatch.setattr(Path, "replace", broken)
    with pytest.raises(OSError, match="disk full"):
        save(path, assign(State(), {"max_workers": 3}))
    assert path.read_text() == before
    assert [p.name for p in tmp_path.iterdir()] == ["state.yaml"], "no stray file"


def test_update_starts_again_from_the_file_read_back(tmp_path: Path) -> None:
    path = tmp_path / "state.yaml"
    path.write_text("max_workers: 1\n")  # written by another hand meanwhile
    before, after = update(path, lambda s: assign(s, {"claude.weekly_cap": 90}))
    assert before.max_workers == 1
    assert (after.max_workers, after.claude_weekly_cap) == (1, 90)
    assert load(path) == after


def test_the_alert_switches_are_on_by_default_and_round_trip() -> None:
    assert (State().alerts_telegram, State().alerts_off) == (True, frozenset())
    state = assign(
        State(), {"alerts.telegram": False, "alerts.disk": False, "alerts.ci": False}
    )
    read = parse(render(state))
    assert (read.alerts_telegram, read.alerts_off) == (False, frozenset({"disk", "ci"}))
    assert value_of(read, "alerts.disk") is False
    assert value_of(read, "alerts.stray") is True
    back = assign(read, {"alerts.disk": None, "alerts.ci": True})
    assert back.alerts_off == frozenset()
    assert "disk" not in render(back) and "ci:" not in render(back), "on: the default"


def test_every_alert_family_has_its_switch_but_the_workers_token() -> None:
    """The machine's families on the machine's page; a chantier's on each
    project's (spec tracerworks-dev#123)."""
    from tracerworks.alerts import FAMILIES

    keys = {t.key for t in TUNABLES if t.block == "alerts"}
    machine = {f"alerts.{f.key}" for f in FAMILIES if not f.chantier}
    assert keys == {"alerts.telegram"} | machine
    assert machine == {"alerts.claude", "alerts.actions", "alerts.disk", "alerts.stray"}
    own = {t.key for t in PROJECT_TUNABLES if t.block == "alerts"}
    assert own == {f"alerts.{f.key}" for f in FAMILIES if f.chantier}
    with pytest.raises(StateFileError, match="unknown setting"):
        assign(State(), {"alerts.worker_token": False})
    with pytest.raises(StateFileError, match="unknown key"):
        parse("alerts:\n  worker_token: false\n")
    with pytest.raises(StateFileError, match="expected true or false"):
        parse("alerts:\n  disk: off\n")


# --- a project's settings (spec tracerworks-dev#64) --------------------------- #


def test_a_project_s_early_start_round_trips_under_its_slug() -> None:
    state = assign_project(State(), "shop", {"chains.early_start": True})
    text = render(state)
    assert "chains:  # chains.early_start, by project\n  shop: true\n" in text
    read = parse(text)
    assert project_value(read, "shop", "chains.early_start") is True
    assert project_value(read, "other", "chains.early_start") is None, "unwritten"
    off = assign_project(read, "other", {"chains.early_start": False})
    assert project_value(parse(render(off)), "other", "chains.early_start") is False


def test_none_removes_a_project_s_key_and_its_section_once_empty() -> None:
    state = assign_project(State(), "shop", {"chains.early_start": True})
    back = assign_project(state, "shop", {"chains.early_start": None})
    assert project_value(back, "shop", "chains.early_start") is None
    assert "chains" not in render(back)


def test_a_project_s_value_that_is_not_its_kind_is_refused() -> None:
    """A switch, a number, a word or a list (ticket #128): each where its
    key expects it, never another."""
    with pytest.raises(StateFileError, match="expected true or false"):
        parse("chains:\n  shop: yes\n")
    with pytest.raises(StateFileError, match="must be true or false"):
        assign_project(State(), "shop", {"chains.early_start": 1})
    with pytest.raises(StateFileError, match="unknown setting"):
        assign_project(State(), "shop", {"max_workers": 2})
    with pytest.raises(StateFileError, match="must be a list of strings"):
        assign_project(State(), "shop", {"workers.primer_rules": "one rule"})
    with pytest.raises(StateFileError, match="must be a list of strings"):
        assign_project(State(), "shop", {"workers.test_commands": ["pytest", 1]})
    with pytest.raises(StateFileError, match="expected a list"):
        parse("workers_primer_rules:\n  shop: one rule\n")
    with pytest.raises(StateFileError, match="an item outside a project's list"):
        parse('chains:\n  shop: true\n    - "pytest"\n')
    for word, key in (("big", "workers.model"), ("high", "workers.effort")):
        state = assign_project(State(), "shop", {key: word})
        assert project_value(parse(render(state)), "shop", key) == word
    with pytest.raises(StateFileError, match=r"workers\.model"):
        assign_project(State(), "shop", {"workers.model": ["big"]})


#: Items a hand would not dare write in YAML (ticket #128): a colon, quotes,
#: a `#`, accents, a backslash, braces kept for the primer.
SPECIAL = (
    'ne traiter que le ticket de tête : « #12 », puis "le suivant"',
    "pytest -k 'not slow' # a comment? no: the item's",
    r"\b(?:puis|dois)[- ]je\b",
    "branche {branch}, puis {memory_marker}",
    "- a dash first, [brackets] and {braces}: ",
)


@pytest.mark.parametrize(
    "key",
    [
        "workers.test_commands",
        "workers.primer_rules",
        "merge_queue.reuse_ignore",
    ],
)
def test_a_project_s_list_round_trips_with_its_special_characters(key: str) -> None:
    state = assign_project(State(), "shop", {key: list(SPECIAL)})
    text = render(state)
    assert project_value(parse(text), "shop", key) == SPECIAL
    # a list, then the next section: each read whole, the other untouched
    both = assign_project(state, "other", {key: ["one"], "chains.early_start": True})
    read = parse(render(both))
    assert project_value(read, "shop", key) == SPECIAL
    assert project_value(read, "other", key) == ("one",)
    assert project_value(read, "other", "chains.early_start") is True


def test_a_list_is_written_as_one_quoted_item_per_line() -> None:
    state = assign_project(
        State(), "shop", {"workers.test_commands": ["pytest", 'node --test "a b"']}
    )
    assert (
        "workers_test_commands:  # workers.test_commands, by project\n"
        "  shop:\n"
        '    - "pytest"\n'
        '    - "node --test \\"a b\\""\n'
    ) in render(state)


@pytest.mark.parametrize("key", ["waits.decision", "waits.permission_ask"])
def test_a_pattern_that_does_not_compile_is_refused_by_name(key: str) -> None:
    state = assign_project(State(), "shop", {key: ["needs-human", r"\bsecrets?\b"]})
    assert project_value(parse(render(state)), "shop", key) == (
        "needs-human",
        r"\bsecrets?\b",
    )
    with pytest.raises(StateFileError, match=r"'\(\?:argent' is no regular expression"):
        assign_project(state, "shop", {key: ["needs-human", "(?:argent"]})
    with pytest.raises(StateFileError, match="no regular expression"):
        parse(f'{key.replace(".", "_")}:\n  shop:\n    - "["\n')


def test_a_list_is_empty_only_where_its_file_allows_it() -> None:
    for key in ("waits.decision", "waits.permission_ask", "merge_queue.reuse_ignore"):
        state = assign_project(State(), "shop", {key: []})
        assert project_value(parse(render(state)), "shop", key) == ()
    for key in ("workers.test_commands", "workers.primer_rules"):
        with pytest.raises(StateFileError, match="at least one item"):
            assign_project(State(), "shop", {key: []})
        with pytest.raises(StateFileError, match="at least one item"):
            parse(f"{key.replace('.', '_')}:\n  shop: []\n")


def test_an_item_empty_or_on_two_lines_is_refused() -> None:
    with pytest.raises(StateFileError, match="an item is empty"):
        assign_project(State(), "shop", {"workers.primer_rules": ["a rule", "  "]})
    with pytest.raises(StateFileError, match="holds a line break"):
        assign_project(State(), "shop", {"workers.primer_rules": ["one\ntwo"]})


def test_a_list_set_is_laid_on_its_project_s_settings(tmp_path: Path) -> None:
    file = recorded_settings(tmp_path)
    state = assign_project(
        State(),
        file.slug,
        {
            "workers.primer_rules": ["only this rule, on {branch}"],
            "workers.test_commands": ["pytest"],
            "waits.decision": ["needs-human"],
            "waits.permission_ask": [],
            "merge_queue.reuse_ignore": ["docs/"],
        },
    )
    settings = tuned(file, state)
    assert settings.primer_rules == ("only this rule, on {branch}",)
    assert settings.worker_test_commands == ("pytest",)
    assert settings.waits.decision == ("needs-human",)
    assert settings.waits.permission_ask == ()
    assert settings.merge_queue.reuse_ignore == ("docs/",)
    assert tuned(file, State()) == file, "unset: the file's own"


def test_a_slug_that_is_not_one_is_refused() -> None:
    with pytest.raises(StateFileError, match="not a project's slug"):
        assign_project(State(), "My Shop", {"chains.early_start": True})
    with pytest.raises(StateFileError, match="cannot read"):
        parse("chains:\n  Shop: true\n")


def test_a_slug_the_machine_does_not_serve_is_set_aside(tmp_path: Path) -> None:
    """Spec tracerworks-dev#123 (P3): a project taken off the machine by hand
    leaves its lines; the reading sets them aside instead of stopping the
    relauncher, the queue and the tab."""
    path = tmp_path / "state.yaml"
    path.write_text("max_workers: 1\nchains:\n  gone: true\n  shop: true\n")
    reading = in_force(path, ("shop",))
    assert reading.ignored == ("gone",)
    assert reading.state.max_workers == 1
    assert project_value(reading.state, "shop", "chains.early_start") is True
    assert project_value(reading.state, "gone", "chains.early_start") is None
    assert load(path).projects == {"chains.early_start": {"gone": True, "shop": True}}
    assert in_force(path, ("gone", "shop")).ignored == ()


def test_a_broken_file_is_still_refused_by_the_reading(tmp_path: Path) -> None:
    path = tmp_path / "state.yaml"
    path.write_text("chains:\n  shop: maybe\n")
    with pytest.raises(StateFileError, match="expected true or false"):
        in_force(path, ("shop",))


def test_the_reading_lays_the_file_over_each_project_s_settings(
    tmp_path: Path,
) -> None:
    settings = recorded_settings(tmp_path)
    assert settings.early_start is False
    path = tmp_path / "state.yaml"
    save(path, assign_project(State(), settings.slug, {"chains.early_start": True}))
    assert in_force(path, (settings.slug,)).of(settings).early_start is True
    assert in_force(tmp_path / "none.yaml", (settings.slug,)).of(settings) == settings


def test_the_slugs_set_aside_are_said_once_and_again_when_they_change(
    tmp_path: Path,
) -> None:
    """Every minute the relauncher reads the file: one line in the journal,
    not one a minute — again for a new one, and after they were gone."""
    path = tmp_path / "state.yaml"
    said: list[str] = []
    path.write_text("chains:\n  gone: true\n")
    for _ in range(3):
        say_ignored(in_force(path, ("shop",)), path, said.append)
    assert said == [
        f"{path}: settings of 'gone', a project this machine does not serve,"
        " ignored — tracerworks project remove gone forgets them"
    ]
    path.write_text("chains:\n  gone: true\n  old: false\n")
    say_ignored(in_force(path, ("shop",)), path, said.append)
    assert len(said) == 2 and "'gone', 'old'" in said[1]
    path.write_text("")
    say_ignored(in_force(path, ("shop",)), path, said.append)
    path.write_text("chains:\n  gone: true\n")
    say_ignored(in_force(path, ("shop",)), path, said.append)
    assert len(said) == 3, "gone, then back: said again"


def test_a_project_s_settings_keep_the_repository_they_were_set_for() -> None:
    """`project add` refuses a slug whose settings were another repository's:
    the file says whose they are."""
    state = assign_project(
        State(), "shop", {"chains.early_start": True}, repo="owner/shop"
    )
    text = render(state)
    assert text.endswith(
        "repos:  # each project's repository, by slug\n  shop: owner/shop\n"
    )
    assert parse(text).repos == {"shop": "owner/shop"}
    assert assign_project(state, "shop", {"chains.early_start": None}).repos == {}
    with pytest.raises(StateFileError, match="not a repository"):
        parse("repos:\n  shop: not a repo\n")


def test_forgetting_a_project_takes_its_settings_and_repository() -> None:
    state = assign_project(State(), "shop", {"chains.early_start": True}, repo="o/s")
    state = assign_project(state, "tools", {"merge_queue.reuse": False})
    forgotten = forget_project(state, "shop")
    assert forgotten.projects == {"merge_queue.reuse": {"tools": False}}
    assert forgotten.repos == {}
    assert forget_project(forgotten, "shop") == forgotten


def test_the_command_line_keeps_a_project_s_settings(tmp_path: Path) -> None:
    path = tmp_path / "state.yaml"
    save(path, assign_project(State(), "shop", {"chains.early_start": True}))
    update(path, lambda now: assign(now, {"provider": "claude", "max_workers": 1}))
    assert project_value(load(path), "shop", "chains.early_start") is True


@pytest.mark.parametrize("most", [0, 3, 10])
def test_a_project_s_flaky_rerun_round_trips_within_0_to_10(most: int) -> None:
    state = assign_project(State(), "shop", {"merge_queue.flaky_max_tests": most})
    text = render(state)
    head = "merge_queue_flaky_max_tests:  # merge_queue.flaky_max_tests, by project"
    assert f"{head}\n  shop: {most}\n" in text
    assert project_value(parse(text), "shop", "merge_queue.flaky_max_tests") == most


def test_a_project_s_queue_switches_are_refused_out_of_their_kind_or_bounds() -> None:
    with pytest.raises(StateFileError, match="from 0 to 10, not 11"):
        assign_project(State(), "shop", {"merge_queue.flaky_max_tests": 11})
    with pytest.raises(StateFileError, match="from 0 to 10, not 11"):
        parse("merge_queue_flaky_max_tests:\n  shop: 11\n")
    with pytest.raises(StateFileError, match="non-negative integer"):
        parse("merge_queue_flaky_max_tests:\n  shop: -1\n")
    with pytest.raises(StateFileError, match="must be a whole number"):
        assign_project(State(), "shop", {"merge_queue.flaky_max_tests": True})
    with pytest.raises(StateFileError, match="expected true or false"):
        parse("merge_queue_reuse:\n  shop: 1\n")
    with pytest.raises(StateFileError, match="unknown section 'merge_queue'"):
        parse("merge_queue:\n  shop: true\n")


# --- every behaviour settable (spec tracerworks-dev#123, ticket #127) -------- #

#: The settings of before #127, proved above.
BEFORE_127 = {
    "queue.paused",
    "max_workers",
    "min_available_memory_mb",
    "min_available_memory_mb_runner_busy",
    "claude.weekly_cap",
    "github.actions_included_minutes",
    "alerts.telegram",
    "chains.early_start",
    "merge_queue.reuse",
    "merge_queue.flaky_max_tests",
}
NEW_MACHINE = [t for t in TUNABLES if t.key not in BEFORE_127 and t.block != "alerts"]
#: the lists are ticket #128's, tested by their own below
NEW_PROJECT = [
    t for t in PROJECT_TUNABLES if t.key not in BEFORE_127 and t.kind != "list"
]


def _inside(tunable: Tunable | ProjectTunable) -> list[object]:
    """Values within bounds: each bound, and one more within them."""
    if tunable.kind == "bool":
        return [True, False]
    if isinstance(tunable, ProjectTunable) and tunable.kind == "colour":
        return list(tunable.words)
    if tunable.kind == "text":
        return ["ab", "a1b2"]
    if tunable.kind == "choice":
        return (
            list(tunable.choices)
            if isinstance(tunable, Tunable)
            else ["sonnet", "opus[1m]"]
        )
    assert tunable.minimum is not None
    if tunable.maximum is None:
        return [tunable.minimum, tunable.minimum + 1000]
    return [tunable.minimum, tunable.maximum]


def _outside(tunable: Tunable | ProjectTunable) -> list[object]:
    if tunable.kind == "bool":
        return ["on", 1]
    if tunable.kind == "colour":
        return ["red", "#9fc8f2", 3]
    if tunable.kind == "text":
        return ["", "abcde", "AB", "a-b", 3]
    if tunable.kind == "choice":
        return ["gpt", 3] if isinstance(tunable, Tunable) else ["two words", 3]
    assert tunable.minimum is not None
    below = [tunable.minimum - 1]
    return (
        below + ([] if tunable.maximum is None else [tunable.maximum + 1]) + ["5", 2.0]
    )


def test_the_new_settings_are_those_of_the_inventory() -> None:
    """The machine's and each project's, as the spec's inventory lists them."""
    assert {t.key for t in NEW_MACHINE} == {
        "in_flight",
        "provider",
        "waits.memory_resume_mb",
        "waits.low_memory_minutes",
        "history.actions_slope_days",
        "history.actions_half_life_hours",
        "history.claude_week_slope_days",
        "history.claude_week_half_life_hours",
    }
    project = {t.key for t in NEW_PROJECT}
    assert {
        "workers.in_flight",
        "workers.model",
        "workers.effort",
        "workers.memory_max",
        "workers.test_max_minutes",
        "workers.background_max_minutes",
        "merge_queue.merge_error_passes",
        "merge_queue.flaky_bug_times",
        "merge_queue.flaky_bug_days",
        "merge_queue.flaky_bug_close_days",
        "waits.memory_resume_mb",
        "waits.low_memory_minutes",
    } <= project
    assert {f"waits.{name}" for name in WAIT_MINUTES} <= project
    for tunable in NEW_MACHINE + NEW_PROJECT:
        assert tunable.label and tunable.holds in ("pass", "launch", "serve"), (
            tunable.key
        )
        assert (
            tunable.kind in ("bool", "choice", "colour", "text")
            or tunable.unit
            or (tunable.key.endswith(("in_flight", "merge_error_passes")))
        ), f"{tunable.key}: its unit"


WAIT_MINUTES = (
    "human_minutes",
    "parked_red_minutes",
    "permission_ask_minutes",
    "no_ci_minutes",
    "conflict_minutes",
    "red_unowned_minutes",
    "death_cause_minutes",
    "death_again_minutes",
)


@pytest.mark.parametrize(
    ("key", "value"),
    [(t.key, v) for t in NEW_MACHINE for v in _inside(t)],
)
def test_each_new_machine_setting_round_trips_within_its_bounds(
    key: str, value: object
) -> None:
    opened = State(codex_available=True)  # codex: once its route is open
    read = parse(render(assign(opened, {key: value})))
    assert value_of(read, key) == value
    assert key in read.written or value == default_of(key)  # the default: unset


@pytest.mark.parametrize(
    ("key", "value"),
    [(t.key, v) for t in NEW_MACHINE for v in _outside(t)],
)
def test_each_new_machine_setting_out_of_its_bounds_is_refused(
    key: str, value: object
) -> None:
    with pytest.raises(StateFileError, match=key.replace(".", r"\.")):
        assign(State(codex_available=True), {key: value})


@pytest.mark.parametrize(
    ("key", "value"),
    [(t.key, v) for t in NEW_PROJECT for v in _inside(t)],
)
def test_each_new_project_setting_round_trips_within_its_bounds(
    key: str, value: object
) -> None:
    read = parse(render(assign_project(State(), "shop", {key: value})))
    assert project_value(read, "shop", key) == value


@pytest.mark.parametrize(
    ("key", "value"),
    [(t.key, v) for t in NEW_PROJECT for v in _outside(t)],
)
def test_each_new_project_setting_out_of_its_bounds_is_refused(
    key: str, value: object
) -> None:
    with pytest.raises(StateFileError, match=key.replace(".", r"\.")):
        assign_project(State(), "shop", {key: value})


def test_a_flaky_rerun_may_be_zero_where_the_toml_says_at_least_one() -> None:
    """P6: the Settings' bound may admit 0 where the project file cannot."""
    read = parse(
        render(assign_project(State(), "shop", {"merge_queue.flaky_max_tests": 0}))
    )
    assert project_value(read, "shop", "merge_queue.flaky_max_tests") == 0


def test_each_project_setting_is_laid_on_its_project_s_settings(tmp_path: Path) -> None:
    """`tuned`: each value written for a project reads back from its
    settings in force; another project's settings keep their files'."""
    settings = recorded_settings(tmp_path)
    for tunable in NEW_PROJECT:
        value = _inside(tunable)[-1]
        state = assign_project(State(), settings.slug, {tunable.key: value})
        assert tunable.read(tuned(settings, state)) == value, tunable.key
        other = dataclasses.replace(settings, slug="other")
        assert tunable.read(tuned(other, state)) == tunable.read(other), tunable.key


def test_the_machine_s_values_are_laid_on_every_project(tmp_path: Path) -> None:
    settings = recorded_settings(tmp_path)
    state = assign(
        State(),
        {
            "in_flight": 4,
            "history.actions_slope_days": 3,
            "history.claude_week_half_life_hours": 12,
        },
    )
    laid = tuned(settings, state)
    assert (laid.in_flight, laid.actions_slope_days) == (4, 3)
    assert laid.claude_week_half_life_hours == 12
    assert tuned(settings, State()) == settings, "nothing set: the files' values"


def test_the_memory_waits_are_the_machine_s_a_project_s_own_over_them(
    tmp_path: Path,
) -> None:
    """Spec tracerworks-dev#123: `memory_resume_mb` and `low_memory_minutes`
    become the machine's; a project may keep its own over them."""
    settings = recorded_settings(tmp_path)
    file_s = settings.waits.memory_resume_mb
    assert tuned(settings, State()).waits.memory_resume_mb == file_s
    machine = assign(State(), {"waits.memory_resume_mb": 3000})
    assert tuned(settings, machine).waits.memory_resume_mb == 3000
    own = assign_project(machine, settings.slug, {"waits.memory_resume_mb": 4000})
    assert tuned(settings, own).waits.memory_resume_mb == 4000
    [tunable] = [t for t in PROJECT_TUNABLES if t.key == "waits.memory_resume_mb"]
    assert machine_over(machine, tunable) == 3000
    assert machine_over(State(), tunable) is None


def test_a_chantier_s_alert_family_is_each_project_s(tmp_path: Path) -> None:
    """Spec tracerworks-dev#123: `waiting` off for one project leaves the
    other's on; a line written for every project before stays their
    default, under each one's own; the machine's families stay its own."""
    state = assign_project(State(), "shop", {"alerts.waiting": False})
    assert alerts_off(state, "shop") == {"waiting"}
    assert alerts_off(state, "tooling") == frozenset()
    before = parse("alerts:\n  waiting: false\n  disk: false\n")
    assert alerts_off(before, "tooling") == {"waiting", "disk"}
    back = assign_project(before, "shop", {"alerts.waiting": True})
    assert alerts_off(back, "shop") == {"disk"}
    settings = recorded_settings(tmp_path)
    assert "waiting" in tuned(settings, before).alerts_off
    with pytest.raises(StateFileError, match=r"alerts\.disk"):
        assign_project(State(), "shop", {"alerts.disk": False})


def test_codex_stays_closed_from_the_settings_too() -> None:
    with pytest.raises(StateFileError, match=r"codex\.available: false"):
        assign(State(), {"provider": "codex"})
    assert (
        assign(State(codex_available=True), {"provider": "codex"}).provider == "codex"
    )
