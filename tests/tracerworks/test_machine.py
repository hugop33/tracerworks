"""A machine of several projects (spec tracerworks-dev#3, ticket #4).

One file says what the projects share — the machine's paths, its workshop,
alerts, quotas, history, workers' slice and token, its limit — and lists the
projects, each by a slug and its own file. The load refuses whatever would let
two projects meet: a name shared, a prefix starting another, a machine's key
in a project file, a slug invalid or listed twice. Without a machine file, a
project file alone loads as before: a machine of one.

The command line and the door name a chantier `<slug>#<n>`; `<n>` alone
holds on one project, and is refused with the choices on several.
"""

from __future__ import annotations

import io
import json
import tomllib
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests.tracerworks.fakes import (
    FIXTURES,
    MACHINE_FILE,
    FakeRunner,
    fixture,
    recorded_machine,
    recorded_settings,
)
from tracerworks import chantier_state, store
from tracerworks.chantier_state import Phase, State
from tracerworks.cli import EXIT_OK, EXIT_REFUSED, Env, run
from tracerworks.machine import Machine, load, parse
from tracerworks.runtime.tmux import WINDOW_FORMAT
from tracerworks.settings import ConfigError
from tracerworks.settings import parse as parse_project

OWNER_FILE = MACHINE_FILE.parent / "owner.toml"
OTHER_FILE = MACHINE_FILE.parent / "other.toml"
PROJECT_FILE = FIXTURES / "project.toml"


def toml(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def loaded(change: Callable[[dict[str, Any]], object] = lambda files: None) -> Machine:
    """The test machine, `change` applied first to the data of its files
    (`machine`, `owner`, `other`)."""
    files = {"machine": toml(MACHINE_FILE), "owner": toml(OWNER_FILE)}
    files["other"] = toml(OTHER_FILE)
    change(files)
    read = {OWNER_FILE: files["owner"], OTHER_FILE: files["other"]}
    return parse(files["machine"], MACHINE_FILE, {}, read=read.__getitem__)


# --- the load -------------------------------------------------------------------


def test_a_machine_of_two_projects_gives_each_its_settings_and_the_machine_s() -> None:
    owner, other = loaded().projects
    assert (owner.slug, owner.github_repo, owner.config_file) == (
        "owner",
        "owner/repo",
        OWNER_FILE,
    )
    assert (other.slug, other.github_repo, other.config_file) == (
        "other",
        "other/repo",
        OTHER_FILE,
    )
    # each project its own names, its runner or none, its own bound
    assert (owner.tmux_session, other.tmux_session) == ("widgets", "gadgets")
    assert other.conventions.unit_name(12) == "other-worker-12"
    assert other.worktree_root == Path("/home/dev/.agent-worktrees-other")
    assert (owner.cache_dir, other.cache_dir) == (
        Path("/nonexistent/cache"),
        Path("/nonexistent/other-cache"),
    )
    assert (owner.runner_name, other.runner_name) == ("vps-1", "")
    assert (owner.project_in_flight, other.project_in_flight) == (None, 1)
    # the machine's, in each
    for project in (owner, other):
        assert project.state_file == Path("/nonexistent/state.yaml")
        assert project.history_db == Path("/nonexistent/history.sqlite3")
        assert project.relauncher_timer == "tracerworks-next-fixture.timer"
        assert (project.serve_port, project.alerts_chat_id) == (8787, "42")
        assert project.claude_quota_file == Path("/nonexistent/claude-quota.json")
        assert project.operator == "Sam"
        assert project.worker_token_file == Path("/nonexistent/worker-github.token")
        assert project.stripped_env == ("GUARD_ESCAPE",)
        assert project.in_flight == 6  # the machine's limit: its default
    assert other.budget_variable is None and owner.budget_variable is not None


def test_a_machine_of_one_project_loads_it_as_its_file_alone() -> None:
    """Compatibility: `project.toml` split into the machine's keys and its
    own gives the same settings — only the file it was read from differs."""
    data = toml(MACHINE_FILE)
    data["project"] = [{"slug": "repo", "file": "owner.toml"}]
    [listed] = parse(data, MACHINE_FILE, {}, read=toml).projects
    alone = parse_project(toml(PROJECT_FILE), PROJECT_FILE, {})
    assert alone.slug == "repo"  # the repository's name
    assert listed == replace(alone, config_file=OWNER_FILE)


def test_a_project_file_alone_is_a_machine_of_one() -> None:
    machine = load(str(PROJECT_FILE), {})
    assert machine.file == PROJECT_FILE
    assert machine.projects == (parse_project(toml(PROJECT_FILE), PROJECT_FILE, {}),)
    assert machine.slugs == ("repo",)


def test_the_machine_s_limit_holds_for_all_and_a_project_s_bounds_it_alone() -> None:
    def limits(files: dict[str, Any]) -> None:
        files["machine"]["workers"]["in_flight"] = 4

    owner, other = loaded(limits).projects
    assert (owner.in_flight, other.in_flight) == (4, 4)
    assert (owner.project_in_flight, other.project_in_flight) == (None, 1)


def test_a_project_file_is_found_beside_the_machine_s_or_said_missing(
    tmp_path: Path,
) -> None:
    machine = tmp_path / "machine.toml"
    text = MACHINE_FILE.read_text(encoding="utf-8")
    machine.write_text(text.replace('"other.toml"', '"absent.toml"'), encoding="utf-8")
    (tmp_path / "owner.toml").write_text(OWNER_FILE.read_text(encoding="utf-8"))
    with pytest.raises(ConfigError) as refused:
        load(str(machine), {})
    assert str(refused.value) == (
        f"{tmp_path / 'absent.toml'}: no such project file (listed in {machine})"
    )


def other(**keys: Any) -> Callable[[dict[str, Any]], None]:
    """Change `other.toml`: `section__key=value`."""

    def change(files: dict[str, Any]) -> None:
        for name, value in keys.items():
            section, key = name.split("__")
            files["other"].setdefault(section, {})[key] = value

    return change


def machine(**keys: Any) -> Callable[[dict[str, Any]], None]:
    """Change `machine.toml`: `section__key=value`."""

    def change(files: dict[str, Any]) -> None:
        for name, value in keys.items():
            section, key = name.split("__")
            files["machine"].setdefault(section, {})[key] = value

    return change


def slugs(*names: str) -> Callable[[dict[str, Any]], None]:
    def change(files: dict[str, Any]) -> None:
        for entry, name in zip(files["machine"]["project"], names, strict=True):
            entry["slug"] = name

    return change


@pytest.mark.parametrize(
    ("change", "cited", "message"),
    [
        # a name two projects share: a collision made impossible, not rare
        (
            other(workers__tmux_session="widgets"),
            MACHINE_FILE,
            "owner and other share [workers] tmux_session: 'widgets'",
        ),
        (
            other(workers__scope_prefix="tracerworks-"),
            MACHINE_FILE,
            "owner and other: their workers' scopes begin 'tracerworks-worker-' and"
            " 'tracerworks-worker-' ([workers] scope_prefix and window_prefix) —"
            " neither may begin the other",
        ),
        (
            other(workers__scope_prefix="tracerworks-worker-x-"),
            MACHINE_FILE,
            "owner and other: their workers' scopes begin 'tracerworks-worker-' and"
            " 'tracerworks-worker-x-worker-'",
        ),
        (
            other(workers__worktree_root="/home/dev/.agent-worktrees"),
            MACHINE_FILE,
            "owner and other share [workers] worktree_root:"
            " '/home/dev/.agent-worktrees' and '/home/dev/.agent-worktrees' —"
            " each its own, neither inside the other",
        ),
        (
            other(workers__worktree_root="/home/dev/.agent-worktrees/other"),
            MACHINE_FILE,
            "owner and other share [workers] worktree_root",
        ),
        (
            other(paths__cache_dir="/nonexistent/cache"),
            MACHINE_FILE,
            "owner and other share [paths] cache_dir",
        ),
        (
            other(github__repo="owner/repo"),
            MACHINE_FILE,
            "owner and other serve the same repository owner/repo",
        ),
        # a machine's section or key in a project file
        (
            other(serve__port=8788),
            OTHER_FILE,
            f"[serve] is the machine's: it is said in {MACHINE_FILE} alone",
        ),
        (
            other(workers__operator="Kim"),
            OTHER_FILE,
            f"[workers] operator is the machine's: it is said in {MACHINE_FILE} alone",
        ),
        (
            other(paths__state_file="/x/state.yaml"),
            OTHER_FILE,
            "[paths] state_file is the machine's",
        ),
        (
            other(history__db="/x/db"),
            OTHER_FILE,
            "[history] db is the machine's",
        ),
        # the slugs
        (slugs("owner", "Other"), MACHINE_FILE, "slug 'Other' must be"),
        (slugs("owner", "a_b"), MACHINE_FILE, "slug 'a_b' must be"),
        (slugs("owner", "-x"), MACHINE_FILE, "slug '-x' must be"),
        (slugs("owner", ""), MACHINE_FILE, "slug '' must be"),
        (slugs("owner", "owner"), MACHINE_FILE, "slug 'owner' is listed twice"),
        # the machine file: its own keys, all of them, rightly typed
        (
            lambda f: f["machine"].update(project=[]),
            MACHINE_FILE,
            "[[project]] lists no project",
        ),
        (
            lambda f: f["machine"]["project"][1].pop("file"),
            MACHINE_FILE,
            "[[project]] must be tables of slug and file",
        ),
        (
            machine(workers__tmux_session="x"),
            MACHINE_FILE,
            "unknown key(s) in [workers]: ['tmux_session']",
        ),
        (
            lambda f: f["machine"].update(github={"repo": "x/y"}),
            MACHINE_FILE,
            "unknown section(s) ['github']",
        ),
        (
            machine(serve__port="8787"),
            MACHINE_FILE,
            "[serve] port must be a whole number from 1 to 65535",
        ),
        (
            lambda f: f["machine"].pop("serve"),
            MACHINE_FILE,
            "missing section [serve]",
        ),
        (
            machine(workers__in_flight=0),
            MACHINE_FILE,
            "[workers] in_flight must be",
        ),
        (
            machine(workers__systemd_slice="agents"),
            MACHINE_FILE,
            "[workers] systemd_slice must be a slice name",
        ),
        # a project's own key, said in its own file
        (
            lambda f: f["other"]["git"].pop("remote"),
            OTHER_FILE,
            "[git] remote must be a non-empty string",
        ),
        (
            other(workers__in_flight=0),
            OTHER_FILE,
            "[workers] in_flight must be",
        ),
    ],
)
def test_a_machine_that_would_let_two_projects_meet_is_refused(
    change: Callable[[dict[str, Any]], object], cited: Path, message: str
) -> None:
    with pytest.raises(ConfigError) as refused:
        loaded(change)
    said = str(refused.value)
    assert said.startswith(f"{cited}: "), said
    assert message in said, said


# --- the command line: `<slug>#<n>` ----------------------------------------------


def machine_env(tmp_path: Path, fake: FakeRunner) -> Env:
    served = recorded_machine(tmp_path)
    return Env(
        served.projects[0],
        machine=served,
        runner=fake,
        now=lambda: 1790413600.0,
        sleep=lambda _: None,
        stdin=io.BytesIO(),
        out=io.StringIO(),
        err=io.StringIO(),
    )


def said(env: Env) -> str:
    out, err = env.out, env.err
    assert isinstance(out, io.StringIO) and isinstance(err, io.StringIO)
    return out.getvalue() + err.getvalue()


def two_twelves() -> FakeRunner:
    """Each project has its worker #12 at work, in its own tmux session."""
    fake = FakeRunner()
    for session, repo in (("widgets", "widgets"), ("gadgets", "gadgets")):
        fake.answer(
            "tmux", "list-windows", "-t", f"={session}", "-F", WINDOW_FORMAT,
            stdout="worker-12\tclaude\t1790413000\tclaude\n",
        )  # fmt: skip
        fake.answer(
            "tmux", "capture-pane", "-p", "-t", f"={session}:=worker-12",
            stdout=fixture("pane-claude-working.txt"),
        )  # fmt: skip
        fake.answer(
            "git", "-C", f"/home/dev/dev/{repo}", "worktree", "list", "--porcelain"
        )
        fake.answer("tmux", "send-keys", "-t", f"={session}:=worker-12", prefix=True)
    return fake


def keys_sent(fake: FakeRunner) -> list[tuple[str, ...]]:
    return [c.argv for c in fake.calls if c.argv[:2] == ("tmux", "send-keys")]


@pytest.mark.parametrize(
    "argv", [["pause", "other#12"], ["pause", "12", "--project", "other"]]
)
def test_a_command_reaches_the_chantier_of_the_project_named(
    tmp_path: Path, argv: list[str]
) -> None:
    fake = two_twelves()
    env = machine_env(tmp_path, fake)
    assert run(env, argv) == EXIT_OK, said(env)
    assert keys_sent(fake) == [
        ("tmux", "send-keys", "-t", "=gadgets:=worker-12", "Escape")
    ]  # the other #12, owner's, never touched


def test_a_bare_number_on_a_machine_of_two_is_refused_with_the_choices(
    tmp_path: Path,
) -> None:
    fake = two_twelves()
    env = machine_env(tmp_path, fake)
    assert run(env, ["pause", "12"]) == EXIT_REFUSED
    assert (
        "#12: this machine serves several projects — name one: owner#12, other#12"
        in said(env)
    )
    assert keys_sent(fake) == []


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["pause", "nobody#12"], "no project 'nobody' on this machine: owner, other"),
        (["pause", "12", "--project", "nobody"], "no project 'nobody'"),
        (
            ["pause", "owner#12", "--project", "other"],
            "owner#12 is not a spec of --project other",
        ),
        (["status", "--project", "nobody"], "no project 'nobody'"),
    ],
)
def test_a_project_unknown_or_unsaid_is_refused(
    tmp_path: Path, argv: list[str], message: str
) -> None:
    fake = two_twelves()
    env = machine_env(tmp_path, fake)
    assert run(env, argv) == EXIT_REFUSED
    assert message in said(env)
    assert keys_sent(fake) == []


@pytest.mark.parametrize("given", ["oops", "#12", "a#b", "Owner#12", "12#"])
def test_a_chantier_is_a_number_or_a_slug_and_a_number(
    tmp_path: Path, given: str, capsys: pytest.CaptureFixture[str]
) -> None:
    env = machine_env(tmp_path, FakeRunner())
    with pytest.raises(SystemExit) as usage:
        run(env, ["pause", given])
    assert usage.value.code == 2
    assert "<n> or <project>#<n>" in capsys.readouterr().err


def test_on_one_project_a_bare_number_and_its_slug_both_hold(tmp_path: Path) -> None:
    fake = two_twelves()
    settings = replace(
        recorded_settings(tmp_path),
        tmux_session="gadgets",
        repo_dir=Path("/home/dev/dev/gadgets"),
    )
    env = Env(settings, runner=fake, out=io.StringIO(), err=io.StringIO())
    assert run(env, ["pause", "12"]) == EXIT_OK, said(env)
    assert run(env, ["pause", "repo#12"]) == EXIT_OK, said(env)
    assert run(env, ["pause", "12", "--project", "repo"]) == EXIT_OK, said(env)
    assert len(keys_sent(fake)) == 3


def test_a_chantier_s_history_is_its_own_project_s(tmp_path: Path) -> None:
    """The history base is the machine's: each row names its project."""
    env = machine_env(tmp_path, FakeRunner())
    with closing(store.connect(env.settings.history_db)) as base:
        for project, cause in (("owner/repo", "owner's"), ("other/repo", "other's")):
            chantier_state.record(
                base, project, 12, State(Phase.QUEUED, None, cause), None, 100
            )
    assert run(env, ["history", "other#12"]) == EXIT_OK, said(env)
    assert "other's" in said(env) and "owner's" not in said(env)


# --- the door: `<slug>#<n>` too -----------------------------------------------


def door(env: Env, *calls: tuple[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Each tool called through `tracerworks mcp`: its answers."""
    lines = [
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": n,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            }
        ).encode()
        + b"\n"
        for n, (name, arguments) in enumerate(calls, start=1)
    ]
    out = io.StringIO()
    env.stdin, env.out = io.BytesIO(b"".join(lines)), out
    assert run(env, ["mcp"]) == EXIT_OK
    return [json.loads(line) for line in out.getvalue().splitlines()]


def text(answer: dict[str, Any]) -> str:
    assert "result" in answer, answer
    [content] = answer["result"]["content"]
    return str(content["text"])


def test_the_door_reaches_a_chantier_by_its_project_and_number(
    tmp_path: Path,
) -> None:
    fake = two_twelves()
    fake.answer(
        "tmux", "capture-pane", "-p", "-S", "-5", "-t", "=gadgets:=worker-12",
        stdout="other's screen\n",
    )  # fmt: skip
    fake.answer("gh", "pr", "checks", "7", "--repo", "other/repo", stdout="ci\tpass\n")
    env = machine_env(tmp_path, fake)
    paused, bare, screen, checks = door(
        env,
        ("pause", {"spec": "other#12"}),
        ("pause", {"spec": 12}),
        ("worker_screen", {"spec": "other#12", "lines": 5}),
        ("pr_checks", {"pr": "other#7"}),
    )
    assert "worker-12 interrupted" in text(paused)
    assert keys_sent(fake) == [
        ("tmux", "send-keys", "-t", "=gadgets:=worker-12", "Escape")
    ]
    assert "name one: owner#12, other#12" in text(bare)
    assert bare["result"]["isError"] is True
    assert text(screen) == "other's screen\n[exit 0]"
    assert text(checks).startswith("ci\tpass")


def test_the_door_runs_a_workflow_of_the_project_named(tmp_path: Path) -> None:
    fake = FakeRunner()
    fake.answer("gh", "workflow", "run", prefix=True)
    env = machine_env(tmp_path, fake)
    assert env.machine is not None
    owner, other = env.machine.projects
    env.machine = replace(
        env.machine,
        projects=(owner, replace(other, mcp_workflows=("ci.yml",))),
    )
    ran, bare, refused = door(
        env,
        ("run_workflow", {"name": "other#ci.yml"}),
        ("run_workflow", {"name": "ci.yml"}),
        ("run_workflow", {"name": "owner#ci.yml"}),
    )
    assert ran["result"]["isError"] is False, ran
    [made] = [c.argv for c in fake.calls if c.argv[:3] == ("gh", "workflow", "run")]
    assert made == (
        "gh", "workflow", "run", "ci.yml", "--repo", "other/repo", "--ref", "main",
    )  # fmt: skip
    assert "name one: owner#ci.yml, other#ci.yml" in text(bare)
    assert "is not one the door runs" in text(refused)


@pytest.mark.parametrize("spec", ["other#0", "Other#12", "other#12; rm", "#12"])
def test_the_door_refuses_a_chantier_that_is_none(tmp_path: Path, spec: str) -> None:
    env = machine_env(tmp_path, FakeRunner())
    [answer] = door(env, ("pause", {"spec": spec}))
    assert answer["error"]["code"] == -32602
