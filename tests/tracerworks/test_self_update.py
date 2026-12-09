"""`self-update` takes the tool from its own repository, the project file from
the served one (tracerworks-dev#1, #2).

Real throwaway repositories: a tool repository (its `origin` and its clone)
and a served repository (the same). What is judged is what gets installed —
the copy, the `current` link, the launcher — never the calls to git.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from re import escape as re_escape
from typing import Any

import pytest

from tests.tracerworks.fakes import PACKAGE, FakeRunner, recorded_settings
from tests.tracerworks.test_start_stop import make_env
from tracerworks.cli import EXIT_OK, run
from tracerworks.process import CommandError, Result, run_process
from tracerworks.self_update import Installed, app_dir, self_update, short
from tracerworks.settings import Settings, ToolRepo

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

SERVED_TOOL = "raise SystemExit('the served repository copy')\n"


def git(where: Path, *argv: str) -> str:
    return subprocess.run(
        ["git", "-C", str(where), *argv], capture_output=True, text=True, check=True
    ).stdout.strip()


def clone_of_a_new_origin(root: Path, name: str) -> Path:
    origin, clone = root / f"{name}.git", root / name
    subprocess.run(
        ["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True
    )
    subprocess.run(
        ["git", "clone", "-q", str(origin), str(clone)], check=True, capture_output=True
    )
    return clone


def push(clone: Path, message: str) -> str:
    git(clone, "add", "-A")
    git(clone, "commit", "-q", "-m", message)
    git(clone, "push", "-q", "origin", "HEAD:main")
    return git(clone, "rev-parse", "HEAD")


@pytest.fixture
def repos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Settings, Path, Path]:
    """The tool's clone and the served clone, each pushed once; the settings
    of an instance that serves the second with the tool of the first."""
    for key in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{key}_NAME", "t")
        monkeypatch.setenv(f"GIT_{key}_EMAIL", "t@example.invalid")
    tool = clone_of_a_new_origin(tmp_path, "tool")
    shutil.copytree(
        PACKAGE,
        tool / "tools" / "tracerworks",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    (tool / "tracerworks.toml").write_text("# the tool repository's own project file\n")
    push(tool, "the tool")
    served = clone_of_a_new_origin(tmp_path, "served")
    # The served repository still carries an old copy of the tool: never installed.
    (served / "tools" / "tracerworks").mkdir(parents=True)
    (served / "tools" / "tracerworks" / "__init__.py").write_text(SERVED_TOOL)
    (served / "tools" / "tracerworks" / "__main__.py").write_text(SERVED_TOOL)
    (served / "tracerworks.toml").write_text("# the served project's file\n")
    push(served, "the project")
    settings = replace(
        recorded_settings(tmp_path),
        repo_dir=served,
        tool_repo=ToolRepo(dir=tool, remote="origin", branch="main"),
    )
    return settings, tool, served


def test_the_copy_joins_the_tool_s_base_commit_and_the_served_file_s(
    repos: tuple[Settings, Path, Path],
) -> None:
    settings, tool, served = repos
    tool_sha, served_sha = (
        git(tool, "rev-parse", "HEAD"),
        git(served, "rev-parse", "HEAD"),
    )
    # Changes that are on neither base branch must not be installed.
    (tool / "tools" / "tracerworks" / "__init__.py").write_text(
        "raise SystemExit('tool worktree')\n"
    )
    (served / "tracerworks.toml").write_text("# served worktree\n")

    installed = self_update(run_process, settings)

    name = f"{tool_sha}-{served_sha}"
    assert installed == Installed(None, name)
    current = settings.install_dir / "current"
    assert current.readlink() == Path(name)
    package = current / "tools" / "tracerworks"
    assert (package / "__init__.py").read_text() == (
        PACKAGE / "__init__.py"
    ).read_text()
    assert (current / "tracerworks.toml").read_text() == "# the served project's file\n"
    launcher = settings.bin_dir / "tracerworks"
    assert f"TRACERWORKS_CONFIG:={current / 'tracerworks.toml'}" in launcher.read_text()
    assert f"PYTHONPATH={current / 'tools'}" in launcher.read_text()
    result = subprocess.run(
        [str(launcher), "--help"], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert "start-next" in result.stdout


def test_an_unchanged_pair_of_commits_is_not_installed_again(
    repos: tuple[Settings, Path, Path],
) -> None:
    settings, tool, served = repos
    first = self_update(run_process, settings)
    copy = settings.install_dir / first.current
    (copy / "left-by-the-test").write_text("still here\n")
    launcher = settings.bin_dir / "tracerworks"
    written = launcher.stat().st_mtime_ns

    again = self_update(run_process, settings)

    assert again == Installed(first.current, first.current)
    assert (copy / "left-by-the-test").exists()
    assert launcher.stat().st_mtime_ns == written
    # A new commit of the served file alone makes a new copy, same tool.
    (served / "tracerworks.toml").write_text("# the served project's file, v2\n")
    served_sha = push(served, "v2")
    third = self_update(run_process, settings)
    assert third.current == f"{git(tool, 'rev-parse', 'HEAD')}-{served_sha}"
    assert (settings.install_dir / "current" / "tracerworks.toml").read_text() == (
        "# the served project's file, v2\n"
    )


@pytest.mark.parametrize(
    ("broken", "said"),
    [
        (lambda t: replace(t, dir=t.dir.parent / "nowhere"), "tool_repo_dir"),
        (lambda t: replace(t, branch="no-such-branch"), "no-such-branch"),
    ],
)
def test_a_missing_tool_repository_or_branch_leaves_the_running_copy(
    repos: tuple[Settings, Path, Path],
    broken: Callable[[ToolRepo], ToolRepo],
    said: str,
) -> None:
    settings, _, _ = repos
    first = self_update(run_process, settings)
    assert settings.tool_repo is not None
    wrong = replace(settings, tool_repo=broken(settings.tool_repo))

    with pytest.raises(CommandError, match=said):
        self_update(run_process, wrong)

    assert (settings.install_dir / "current").readlink() == Path(first.current)
    assert sorted(p.name for p in settings.install_dir.iterdir()) == sorted(
        [first.current, "current"]
    )


def test_a_tool_path_missing_from_its_commit_leaves_the_running_copy(
    repos: tuple[Settings, Path, Path],
) -> None:
    settings, _, _ = repos
    first = self_update(run_process, settings)
    (settings.repo_dir / "tracerworks.toml").write_text("# v2\n")
    push(settings.repo_dir, "v2")

    with pytest.raises(CommandError, match="git archive"):
        self_update(run_process, replace(settings, source_dir="tools/nothing"))

    assert (settings.install_dir / "current").readlink() == Path(first.current)
    assert sorted(p.name for p in settings.install_dir.iterdir()) == sorted(
        [first.current, "current"]
    )


def test_without_the_key_the_copy_is_named_by_the_one_commit(
    repos: tuple[Settings, Path, Path],
) -> None:
    """Counter-proof: no tool repository, the served one gives both, as before."""
    settings, tool, _ = repos
    alone = replace(settings, repo_dir=tool, tool_repo=None)
    installed = self_update(run_process, alone)
    assert installed.current == git(tool, "rev-parse", "HEAD")
    current = alone.install_dir / "current"
    assert (current / "tracerworks.toml").read_text() == (
        "# the tool repository's own project file\n"
    )
    assert (current / "tools" / "tracerworks" / "__main__.py").exists()


def test_the_report_says_both_commits_before_and_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tracerworks.cli as cli

    monkeypatch.setattr(
        cli,
        "self_update",
        lambda runner, settings: Installed(
            "a" * 40 + "-" + "b" * 40, "c" * 40 + "-" + "d" * 40
        ),
    )
    fake = FakeRunner()
    fake.answer("systemctl", "--user", prefix=True)
    env, out, _ = make_env(fake, tmp_path)
    env.settings = replace(
        env.settings,
        tool_repo=ToolRepo(dir=tmp_path / "tool", remote="upstream", branch="trunk"),
    )
    assert run(env, ["self-update"]) == EXIT_OK
    said = out.getvalue()
    assert "tool aaaaaaaaa → ccccccccc (upstream/trunk" in said
    assert "project file bbbbbbbbb → ddddddddd (origin/main" in said


def test_the_report_of_a_first_install_from_two_repositories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before it, the copy may be one commit (the served repository gave
    both): that commit was the tool's and the file's."""
    import tracerworks.cli as cli

    monkeypatch.setattr(
        cli,
        "self_update",
        lambda runner, settings: Installed("a" * 40, "c" * 40 + "-" + "d" * 40),
    )
    fake = FakeRunner()
    fake.answer("systemctl", "--user", prefix=True)
    env, out, _ = make_env(fake, tmp_path)
    env.settings = replace(
        env.settings,
        tool_repo=ToolRepo(dir=tmp_path / "tool", remote="origin", branch="main"),
    )
    assert run(env, ["self-update"]) == EXIT_OK
    said = out.getvalue()
    assert "tool aaaaaaaaa → ccccccccc" in said
    assert "project file aaaaaaaaa → ddddddddd" in said


def test_the_report_back_to_one_repository_keeps_both_commits_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tracerworks.cli as cli

    monkeypatch.setattr(
        cli,
        "self_update",
        lambda runner, settings: Installed("a" * 40 + "-" + "b" * 40, "c" * 40),
    )
    fake = FakeRunner()
    fake.answer("systemctl", "--user", prefix=True)
    env, out, _ = make_env(fake, tmp_path)
    assert run(env, ["self-update"]) == EXIT_OK
    assert "tracerworks aaaaaaaaa-bbbbbbbbb → ccccccccc (origin/main)" in out.getvalue()


# --- a machine of several projects (spec tracerworks-dev#3) --------------------------


def test_a_machine_installs_the_tool_once_and_each_file_from_its_repository(
    repos: tuple[Settings, Path, Path], tmp_path: Path
) -> None:
    from tracerworks.machine import Machine
    from tracerworks.self_update import Copy, machine_update

    settings, tool, served = repos
    other = clone_of_a_new_origin(tmp_path, "other")
    (other / "tracerworks.toml").write_text("# the other project's file\n")
    other_sha = push(other, "the other project")
    machine = Machine(
        tmp_path / "machine.toml",
        (
            replace(settings, slug="owner"),
            replace(settings, slug="other", repo_dir=other, github_repo="other/repo"),
        ),
    )
    tool_sha, served_sha = (
        git(tool, "rev-parse", "HEAD"),
        git(served, "rev-parse", "HEAD"),
    )

    installed = machine_update(run_process, machine)

    assert installed.previous is None
    assert installed.current == Copy(
        tool_sha, {"owner": served_sha, "other": other_sha}
    )
    current = settings.install_dir / "current"
    assert current.readlink() == Path(installed.name)
    assert (current / "tools" / "tracerworks" / "__init__.py").read_text() == (
        PACKAGE / "__init__.py"
    ).read_text()
    assert (current / "projects" / "owner" / "tracerworks.toml").read_text() == (
        "# the served project's file\n"
    )
    assert (current / "projects" / "other" / "tracerworks.toml").read_text() == (
        "# the other project's file\n"
    )
    assert not (current / "tracerworks.toml").exists()
    launcher = (settings.bin_dir / "tracerworks").read_text()
    assert f"TRACERWORKS_CONFIG:={tmp_path / 'machine.toml'}" in launcher
    assert f"PYTHONPATH={current / 'tools'}" in launcher

    again = machine_update(run_process, machine)
    assert (again.name, again.previous) == (installed.name, installed.current)

    (other / "tracerworks.toml").write_text("# the other project's file, changed\n")
    changed = machine_update(run_process, machine)
    assert changed.name == installed.name, "a change on no base branch: not installed"
    newer = push(other, "a setting of the other project")
    moved = machine_update(run_process, machine)
    assert moved.current.files == {"owner": served_sha, "other": newer}
    assert moved.current.tool == tool_sha and moved.previous == installed.current


def test_a_machine_s_report_says_the_tool_then_each_project_s_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tracerworks.cli as cli
    from tests.tracerworks.fakes import recorded_machine
    from tracerworks.self_update import Copy, MachineInstalled

    before = Copy("a" * 40, {"owner": "b" * 40})
    now = Copy("c" * 40, {"owner": "d" * 40, "other": "e" * 40})
    monkeypatch.setattr(
        cli,
        "machine_update",
        lambda runner, machine: MachineInstalled(before, now, "x"),
    )
    fake = FakeRunner()
    fake.answer("systemctl", "--user", prefix=True)
    served = recorded_machine(tmp_path)
    env, out, err = make_env(fake, tmp_path)
    env.settings, env.machine = served.shared, served
    assert run(env, ["self-update"]) == EXIT_OK, err.getvalue()
    said = out.getvalue()
    assert "tool aaaaaaaaa → ccccccccc (origin/main of /home/dev/dev/widgets)" in said
    assert (
        "owner's file bbbbbbbbb → ddddddddd (origin/main of /home/dev/dev/widgets)"
        in said
    )
    assert (
        "other's file nothing → eeeeeeeee (origin/main of /home/dev/dev/gadgets)"
        in said
    )
    unit = (served.shared.systemd_dir / "tracerworks-serve-fixture.service").read_text()
    assert str(served.file) in unit, "the service says the machine file"


def test_a_machine_file_of_one_project_is_installed_as_a_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A project taken out leaves one: the launcher must still point at the
    machine file, whose project file has none of the machine's sections."""
    import tracerworks.cli as cli
    from tests.tracerworks.fakes import recorded_machine
    from tracerworks.self_update import Copy, MachineInstalled

    asked: list[object] = []

    def update(runner: object, machine: object) -> MachineInstalled:
        asked.append(machine)
        return MachineInstalled(None, Copy("c" * 40, {"owner": "d" * 40}), "x")

    monkeypatch.setattr(cli, "machine_update", update)
    fake = FakeRunner()
    fake.answer("systemctl", "--user", prefix=True)
    served = recorded_machine(tmp_path)
    served = replace(served, projects=served.projects[:1])
    env, out, err = make_env(fake, tmp_path)
    env.settings, env.machine = served.shared, served
    assert run(env, ["self-update"]) == EXIT_OK, err.getvalue()
    assert asked == [served]
    assert "owner's file nothing → ddddddddd" in out.getvalue()


def test_a_project_whose_file_is_not_in_its_repository_yet_gets_its_listed_one(
    repos: tuple[Settings, Path, Path], tmp_path: Path
) -> None:
    """`project add` lists a project before its welcome pull request brings
    its file into its repository (spec tracerworks-dev#9): until then, the
    machine's self-update installs the file it lists — never a failed
    `git archive` for the whole machine."""
    from tracerworks.machine import Machine
    from tracerworks.self_update import LISTED, machine_update

    settings, _, served = repos
    other = clone_of_a_new_origin(tmp_path, "other")
    (other / "README.md").write_text("no project file yet\n")
    first = push(other, "a repository just put on the machine")
    listed = tmp_path / "config" / "projects" / "other" / "tracerworks.toml"
    listed.parent.mkdir(parents=True)
    listed.write_text("# written by project add\n")
    machine = Machine(
        tmp_path / "machine.toml",
        (
            replace(settings, slug="owner"),
            replace(
                settings,
                slug="other",
                repo_dir=other,
                github_repo="other/repo",
                config_file=listed,
            ),
        ),
    )

    installed = machine_update(run_process, machine)

    current = settings.install_dir / "current"
    assert (current / "projects" / "other" / "tracerworks.toml").read_text() == (
        "# written by project add\n"
    )
    assert installed.current.files["other"].startswith(LISTED)
    assert installed.current.files["owner"] == git(served, "rev-parse", "HEAD")
    assert first

    listed.write_text("# written by project add, edited\n")
    edited = machine_update(run_process, machine)
    assert edited.name != installed.name
    assert (current / "projects" / "other" / "tracerworks.toml").read_text() == (
        "# written by project add, edited\n"
    )

    (other / "tracerworks.toml").write_text("# merged by its welcome pull request\n")
    merged = push(other, "the welcome pull request")
    moved = machine_update(run_process, machine)
    assert moved.current.files["other"] == merged
    assert (current / "projects" / "other" / "tracerworks.toml").read_text() == (
        "# merged by its welcome pull request\n"
    )


def test_a_machine_s_report_says_a_listed_file_as_such(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tracerworks.cli as cli
    from tests.tracerworks.fakes import recorded_machine
    from tracerworks.self_update import LISTED, Copy, MachineInstalled

    now = Copy("c" * 40, {"owner": "d" * 40, "other": f"{LISTED}0123456789ab"})
    monkeypatch.setattr(
        cli, "machine_update", lambda runner, machine: MachineInstalled(None, now, "x")
    )
    fake = FakeRunner()
    fake.answer("systemctl", "--user", prefix=True)
    served = recorded_machine(tmp_path)
    env, out, err = make_env(fake, tmp_path)
    env.settings, env.machine = served.shared, served
    assert run(env, ["self-update"]) == EXIT_OK, err.getvalue()
    other = served.project("other")
    assert (
        f"other's file nothing → the one listed, {other.config_file} (not in"
        f" origin/main of {other.repo_dir} yet)"
    ) in out.getvalue()


# --- the web app, built in the copy (spec tracerworks-dev#123) ------------------------


class Npm:
    """The machine's Node, faked: `npm ci` fills `node_modules`, `npm run
    build` leaves `dist/` — or fails, as told. git runs for real."""

    def __init__(self) -> None:
        self.calls: list[tuple[tuple[str, ...], Path | None]] = []
        self.fails: str | None = None

    def __call__(
        self,
        argv: Sequence[str],
        cwd: Path | None = None,
        stdin: bytes | None = None,
        timeout: float | None = None,
    ) -> Result:
        # `env PATH=<its folder>:… <its folder>/npm …`: a Node off the PATH
        step = argv[2:] if argv[0] == "env" else argv
        if not step or Path(step[0]).name != "npm":
            return run_process(argv, cwd=cwd, stdin=stdin, timeout=timeout)
        assert cwd is not None and timeout is not None
        self.calls.append((tuple(argv), cwd))
        if tuple(step[1:2]) == ("ci",):
            (cwd / "node_modules" / "vite").mkdir(parents=True)
            return Result(0, "added 256 packages\n", "")
        if self.fails is not None:
            return Result(1, "", f"vite build\n{self.fails}\n")
        (cwd / "dist" / "assets").mkdir(parents=True)
        (cwd / "dist" / "index.html").write_text(
            (cwd / "index.html").read_text(), encoding="utf-8"
        )
        return Result(0, "built in 2.3s\n", "")


@pytest.fixture(autouse=True)
def npm_on_the_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The machine's PATH has an `npm`, as the operator's shell gives it —
    the fakes run it; a test of a Node off the PATH gives its own."""
    folder = tmp_path / "path-bin"
    executable(folder / "npm")
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ.get('PATH', '')}")


def executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 99\n")
    path.chmod(0o755)
    return path


def with_web(tool: Path, page: str = "<!doctype html><title>v1</title>") -> str:
    web = tool / "web"
    web.mkdir(exist_ok=True)
    (web / "package.json").write_text('{"scripts": {"build": "vite build"}}\n')
    (web / "index.html").write_text(page)
    return push(tool, f"the web app: {page}")


def test_the_tool_s_web_app_is_built_in_the_copy_before_it_is_installed(
    repos: tuple[Settings, Path, Path],
) -> None:
    settings, tool, _ = repos
    with_web(tool)
    npm = Npm()

    installed = self_update(npm, settings)

    staging = settings.install_dir / f".{installed.current}.staging" / "web"
    assert npm.calls == [
        (("npm", "ci", "--no-audit", "--no-fund"), staging),
        (("npm", "run", "build"), staging),
    ]
    app = settings.install_dir / "current" / "web" / "dist"
    assert (app / "index.html").read_text() == "<!doctype html><title>v1</title>"
    assert app == app_dir(
        "tools/tracerworks", settings.install_dir / "current" / "tools" / "tracerworks"
    )
    assert installed.app == "built"
    # what the build needed is not kept: the copy holds the app it serves
    assert not (settings.install_dir / "current" / "web" / "node_modules").exists()
    assert not staging.parent.exists()


def test_a_failed_build_keeps_the_previous_installation_and_says_why(
    repos: tuple[Settings, Path, Path],
) -> None:
    settings, tool, _ = repos
    with_web(tool)
    first = self_update(Npm(), settings)
    with_web(tool, "<!doctype html><title>v2</title>")
    npm = Npm()
    npm.fails = "src/App.tsx(3,1): error TS2304: Cannot find name 'Brokn'."

    with pytest.raises(CommandError) as refused:
        self_update(npm, settings)

    said = str(refused.value)
    assert "the web app could not be built" in said
    assert "error TS2304: Cannot find name 'Brokn'" in said
    assert f"{short(first.current)} stays installed" in said
    assert (settings.install_dir / "current").readlink() == Path(first.current)
    assert sorted(p.name for p in settings.install_dir.iterdir()) == sorted(
        [first.current, "current"]
    )
    app = settings.install_dir / "current" / "web" / "dist"
    assert (app / "index.html").read_text() == "<!doctype html><title>v1</title>"


def test_a_machine_without_node_keeps_its_installation_and_says_so(
    repos: tuple[Settings, Path, Path],
) -> None:
    settings, tool, _ = repos
    with_web(tool)

    def no_node(argv: Sequence[str], **kw: Any) -> Result:
        if argv[0] == "npm":
            return Result(127, "", "[Errno 2] No such file or directory: 'npm'")
        return run_process(argv, **kw)

    with pytest.raises(CommandError, match="No such file or directory: 'npm'"):
        self_update(no_node, settings)
    assert not (settings.install_dir / "current").exists()


def test_an_app_whose_tree_did_not_change_is_not_built_again(
    repos: tuple[Settings, Path, Path],
) -> None:
    settings, tool, _ = repos
    with_web(tool)
    first = self_update(Npm(), settings)
    (tool / "tools" / "tracerworks" / "__init__.py").write_text('"""v2"""\n')
    push(tool, "the tool alone")
    npm = Npm()

    second = self_update(npm, settings)

    assert second.current != first.current
    assert npm.calls == []
    assert second.app == "reused"
    app = settings.install_dir / "current" / "web" / "dist"
    assert (app / "index.html").read_text() == "<!doctype html><title>v1</title>"
    # the next change of the app is built again
    with_web(tool, "<!doctype html><title>v3</title>")
    third = self_update(Npm(), settings)
    assert third.app == "built"
    assert (app / "index.html").read_text() == "<!doctype html><title>v3</title>"


def test_a_copy_installed_before_the_app_existed_gets_it(
    repos: tuple[Settings, Path, Path],
) -> None:
    """A copy left whole by an older self-update, without the app its
    commit now holds, is not taken as whole."""
    settings, tool, _ = repos
    with_web(tool)
    first = self_update(Npm(), settings)
    shutil.rmtree(settings.install_dir / first.current / "web")

    again = self_update(Npm(), settings)

    assert again.current == first.current
    assert (settings.install_dir / "current" / "web" / "dist" / "index.html").exists()


def test_a_tool_without_a_web_app_installs_as_before(
    repos: tuple[Settings, Path, Path],
) -> None:
    settings, _, _ = repos
    npm = Npm()
    installed = self_update(npm, settings)
    assert npm.calls == []
    assert installed.app is None
    assert not (settings.install_dir / "current" / "web").exists()


def test_a_machine_builds_the_tool_s_app_once(
    repos: tuple[Settings, Path, Path], tmp_path: Path
) -> None:
    from tracerworks.machine import Machine
    from tracerworks.self_update import machine_update

    settings, tool, _ = repos
    with_web(tool)
    other = clone_of_a_new_origin(tmp_path, "other")
    (other / "tracerworks.toml").write_text("# the other project's file\n")
    push(other, "the other project")
    machine = Machine(
        tmp_path / "machine.toml",
        (
            replace(settings, slug="owner"),
            replace(settings, slug="other", repo_dir=other, github_repo="other/repo"),
        ),
    )
    npm = Npm()

    installed = machine_update(npm, machine)

    assert [argv[1] for argv, _ in npm.calls] == ["ci", "run"]
    assert installed.app == "built"
    app = settings.install_dir / "current" / "web" / "dist"
    assert (app / "index.html").read_text() == "<!doctype html><title>v1</title>"
    npm.fails = "boom"
    (other / "tracerworks.toml").write_text("# the other project's file, v2\n")
    push(other, "v2")
    again = machine_update(npm, machine)
    assert again.app == "reused", "the tool's app did not change: never built again"


def test_the_report_says_the_web_app_built(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tracerworks.cli as cli

    monkeypatch.setattr(
        cli,
        "self_update",
        lambda runner, settings: Installed("a" * 40, "c" * 40, app="built"),
    )
    fake = FakeRunner()
    fake.answer("systemctl", "--user", prefix=True)
    env, out, _ = make_env(fake, tmp_path)
    assert run(env, ["self-update"]) == EXIT_OK
    assert "web app built, served under /app/" in out.getvalue()


# --- the machine's Node, off the shell's PATH (spec tracerworks-dev#137) ---------


FNM = Path(".local/share/fnm/aliases/default/bin")


def bare(tmp_path: Path) -> dict[str, str]:
    """The environment of a plain `ssh` command: no Node on its PATH."""
    (tmp_path / "home").mkdir(exist_ok=True)
    (tmp_path / "bare-bin").mkdir(exist_ok=True)
    return {"PATH": str(tmp_path / "bare-bin"), "HOME": str(tmp_path / "home")}


def built_with(folder: Path, environ: dict[str, str]) -> list[tuple[str, ...]]:
    path = f"PATH={folder}{os.pathsep}{environ['PATH']}"
    return [
        ("env", path, str(folder / "npm"), "ci", "--no-audit", "--no-fund"),
        ("env", path, str(folder / "npm"), "run", "build"),
    ]


def test_npm_off_the_path_is_found_in_the_machine_s_node_bin(
    repos: tuple[Settings, Path, Path], tmp_path: Path
) -> None:
    settings, tool, _ = repos
    with_web(tool)
    node_bin = tmp_path / "node" / "bin"
    executable(node_bin / "npm")
    environ = bare(tmp_path)
    # fnm's folder there too: the file's key comes first
    executable(Path(environ["HOME"]) / FNM / "npm")
    npm = Npm()

    installed = self_update(npm, replace(settings, node_bin=node_bin), environ)

    assert [argv for argv, _ in npm.calls] == built_with(node_bin, environ)
    assert installed.app == "built"


def test_npm_off_the_path_is_found_in_fnm_s_stable_folder(
    repos: tuple[Settings, Path, Path], tmp_path: Path
) -> None:
    settings, tool, _ = repos
    with_web(tool)
    environ = bare(tmp_path)
    fnm = Path(environ["HOME"]) / FNM
    executable(fnm / "npm")
    npm = Npm()

    installed = self_update(npm, settings, environ)

    assert [argv for argv, _ in npm.calls] == built_with(fnm, environ)
    assert installed.app == "built"
    assert (settings.install_dir / "current" / "web" / "dist" / "index.html").exists()


def test_npm_on_the_path_comes_before_the_machine_s_node_bin(
    repos: tuple[Settings, Path, Path], tmp_path: Path
) -> None:
    settings, tool, _ = repos
    with_web(tool)
    node_bin = tmp_path / "node" / "bin"
    executable(node_bin / "npm")
    npm = Npm()

    self_update(npm, replace(settings, node_bin=node_bin))

    assert [argv[0] for argv, _ in npm.calls] == ["npm", "npm"]


def test_no_npm_for_a_changed_app_is_refused_before_anything_is_archived(
    repos: tuple[Settings, Path, Path], tmp_path: Path
) -> None:
    settings, tool, _ = repos
    with_web(tool)
    first = self_update(Npm(), settings)
    with_web(tool, "<!doctype html><title>v2</title>")
    environ = bare(tmp_path)
    archived: list[Sequence[str]] = []

    def watched(argv: Sequence[str], **kw: Any) -> Result:
        archived.extend([argv] if "archive" in argv else [])
        return Npm()(argv, **kw)

    with pytest.raises(CommandError) as refused:
        self_update(watched, replace(settings, node_bin=tmp_path / "no-node"), environ)

    said = str(refused.value)
    assert "[install] node_bin" in said
    assert environ["PATH"] in said
    assert str(tmp_path / "no-node") in said
    assert str(Path(environ["HOME"]) / FNM) in said
    assert f"{short(first.current)} stays installed" in said
    assert archived == []
    assert (settings.install_dir / "current").readlink() == Path(first.current)
    assert sorted(p.name for p in settings.install_dir.iterdir()) == sorted(
        [first.current, "current"]
    )


def test_no_npm_for_an_unchanged_app_takes_over_the_installed_build(
    repos: tuple[Settings, Path, Path], tmp_path: Path
) -> None:
    settings, tool, _ = repos
    with_web(tool)
    first = self_update(Npm(), settings)
    (tool / "tools" / "tracerworks" / "__init__.py").write_text('"""v2"""\n')
    push(tool, "the tool alone")
    npm = Npm()

    second = self_update(npm, settings, bare(tmp_path))

    assert second.current != first.current
    assert npm.calls == []
    assert second.app == "reused"


def test_a_machine_without_npm_refuses_before_anything_is_archived(
    repos: tuple[Settings, Path, Path], tmp_path: Path
) -> None:
    from tracerworks.machine import Machine
    from tracerworks.self_update import machine_update

    settings, tool, _ = repos
    with_web(tool)
    machine = Machine(tmp_path / "machine.toml", (replace(settings, slug="owner"),))

    with pytest.raises(CommandError, match=re_escape("[install] node_bin")):
        machine_update(Npm(), machine, bare(tmp_path))

    assert not settings.install_dir.exists() or not any(settings.install_dir.iterdir())
