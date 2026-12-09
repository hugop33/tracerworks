"""What a deployment is, said by the project file (spec tracerworks-dev#38,
ticket tracerworks-dev#41).

One of three: a workflow (its successful runs, `[github] deploy_workflow`),
the tool's installation (`[github] deploy_install`: each `self-update` that
changes the installed commit — only for the project whose repository is the
tool's on this machine), or nothing (the project has no prod). The
installations are read in the install folder: one copy per installation,
named by its commit, dated by the file system; `current` dates each switch.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests.tracerworks.fakes import FakeRunner, recorded_settings
from tests.tracerworks.test_machine import loaded
from tests.tracerworks.test_settings import TEST_FILE, data
from tracerworks import installs, prod, store
from tracerworks.machine import parse as parse_machine
from tracerworks.self_update import self_update
from tracerworks.settings import ConfigError, Settings
from tracerworks.settings import parse as parse_project

REPO = "owner/repo"
A, B, C = "a" * 40, "b" * 40, "c" * 40
T = 1_790_000_000


# --- the project file ---------------------------------------------------------------


def test_a_project_says_a_workflow_the_installation_or_nothing() -> None:
    d = data()
    assert parse_project(d, TEST_FILE, {}).deploys == "workflow"
    del d["github"]["deploy_workflow"]
    assert parse_project(d, TEST_FILE, {}).deploys == "none"
    d["github"]["deploy_install"] = True
    alone = parse_machine(d, TEST_FILE, {})
    assert alone.projects[0].deploys == "install", "its repository is the tool's"


def test_a_workflow_and_the_installation_together_are_refused() -> None:
    d = data()
    d["github"]["deploy_install"] = True
    with pytest.raises(ConfigError, match="deploy_workflow and deploy_install"):
        parse_machine(d, TEST_FILE, {})


def test_the_installation_is_refused_to_a_project_that_is_not_the_tool_s() -> None:
    d = data()
    del d["github"]["deploy_workflow"]
    d["github"]["deploy_install"] = True
    d["install"]["tool_repo_dir"] = "/home/dev/dev/the-tool"
    with pytest.raises(ConfigError, match="deploy_install"):
        parse_machine(d, TEST_FILE, {})


def test_on_a_machine_only_the_project_whose_repository_is_the_tool_s(
) -> None:  # fmt: skip
    def install(project: str) -> Callable[[dict[str, Any]], None]:
        def change(files: dict[str, Any]) -> None:
            del files[project]["github"]["deploy_workflow"]
            files[project]["github"]["deploy_install"] = True

        return change

    # no `tool_repo_dir`: the tool comes from the first project's repository
    assert [p.deploys for p in loaded(install("owner")).projects] == [
        "install",
        "workflow",
    ]
    with pytest.raises(ConfigError, match="deploy_install"):
        loaded(install("other"))


# --- the installations, read in the install folder ------------------------------


def copy(folder: Path, name: str, at: int, tool: str | None = None) -> None:
    path = folder / name
    path.mkdir(parents=True)
    if tool is not None:
        (path / ".machine.json").write_text(
            json.dumps({"tool": tool, "files": {}}), encoding="utf-8"
        )
    os.utime(path, (at, at))


def point(folder: Path, name: str, at: int) -> None:
    link = folder / "current"
    link.unlink(missing_ok=True)
    link.symlink_to(name)
    os.utime(link, (at, at), follow_symlinks=False)


def test_each_copy_that_changed_the_tool_s_commit_is_an_installation(
    tmp_path: Path,
) -> None:
    """A copy of one commit, of the tool's and the project file's, and of a
    machine (its tool in `.machine.json`); a copy that kept the tool's commit
    (only a project file changed) is none; the staging folders are not."""
    copy(tmp_path, A, T)
    copy(tmp_path, f"{B}-{C}", T + 100)
    copy(tmp_path, f"{B[:12]}-0123456789ab", T + 200, tool=B)
    copy(tmp_path, f"{C[:12]}-ba9876543210", T + 300, tool=C)
    copy(tmp_path, f".{A}.staging", T + 400)
    point(tmp_path, f"{C[:12]}-ba9876543210", T + 300)
    assert installs.read(tmp_path) == [(T, A), (T + 100, B), (T + 300, C)]


def test_a_switch_back_to_an_older_copy_is_an_installation_too(tmp_path: Path) -> None:
    copy(tmp_path, A, T)
    copy(tmp_path, B, T + 100)
    point(tmp_path, A, T + 500)  # `current` swapped back: its own time
    assert installs.read(tmp_path) == [(T, A), (T + 100, B), (T + 500, A)]


def test_no_install_folder_is_no_installation(tmp_path: Path) -> None:
    assert installs.read(tmp_path / "none") == []


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    with closing(store.connect(tmp_path / "f.sqlite3")) as base:
        yield base


def recorded(db: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return db.execute(
        "SELECT kind, run_id, head_sha, at, url FROM deployment ORDER BY at"
    ).fetchall()


def test_the_installations_are_recorded_once_as_the_project_s_deployments(
    db: sqlite3.Connection, tmp_path: Path
) -> None:
    folder = tmp_path / "install"
    copy(folder, A, T)
    copy(folder, B, T + 100)
    point(folder, B, T + 100)
    assert installs.record(db, REPO, folder) == 2
    assert installs.record(db, REPO, folder) == 0, "read again: nothing doubles"
    url = f"https://github.com/{REPO}/commit/"
    assert recorded(db) == [
        ("install", None, A, T, url + A),
        ("install", None, B, T + 100, url + B),
    ]


def self_updated(settings: Settings, sha: str) -> None:
    fake = FakeRunner()
    fake.answer("git", "-C", str(settings.repo_dir), "fetch", prefix=True)
    fake.answer(
        "git", "-C", str(settings.repo_dir), "rev-parse", prefix=True, stdout=sha
    )
    # a commit without a web app (spec tracerworks-dev#123): nothing to build
    fake.answer(
        "git", "-C", str(settings.repo_dir), "cat-file", "-e", prefix=True,
        returncode=1,
    )  # fmt: skip

    def archive(argv: Any, stdin: Any) -> Any:
        import tarfile

        from tracerworks.process import Result

        out = Path(next(a for a in argv if a.startswith("--output="))[9:])
        staging = out.parent / "src"
        for rel in (f"{settings.source_dir}/__main__.py", settings.config_in_repo):
            (staging / rel).parent.mkdir(parents=True, exist_ok=True)
            (staging / rel).write_text("", encoding="utf-8")
        with tarfile.open(out, "w") as tar:
            for rel in (settings.source_dir, settings.config_in_repo):
                tar.add(staging / rel, arcname=rel)
        return Result(0, "")

    fake.on("git", "-C", str(settings.repo_dir), "archive", prefix=True)(archive)
    self_update(fake, settings)


def test_a_self_update_that_changes_the_commit_is_a_deployment_one_that_does_not_none(
    db: sqlite3.Connection, tmp_path: Path
) -> None:
    settings = replace(
        recorded_settings(tmp_path),
        install_dir=tmp_path / "install",
        bin_dir=tmp_path / "bin",
    )
    self_updated(settings, A)
    assert installs.record(db, REPO, settings.install_dir) == 1
    self_updated(settings, A)  # nothing new on the base branch
    assert installs.record(db, REPO, settings.install_dir) == 0
    self_updated(settings, B)
    assert installs.record(db, REPO, settings.install_dir) == 1
    assert [row[2] for row in recorded(db)] == [A, B]


def test_a_pr_in_the_installed_tool_is_in_prod_one_merged_after_is_not(
    db: sqlite3.Connection, tmp_path: Path
) -> None:
    from tests.tracerworks.git_world import Repos

    repos = Repos(tmp_path / "git")
    shipped = repos.commit("PR 1", branch="main")
    later = repos.commit("PR 2", branch="main")
    for number, commit, at in ((1, shipped, T), (2, later, T + 600)):
        store.insert(db, "pull_merged", [{"project": REPO, "number": number,
            "title": "", "branch": "", "merged_at": at, "url": "",
            "merge_commit": commit}])  # fmt: skip
    folder = tmp_path / "install"
    copy(folder, shipped, T + 300)
    installs.record(db, REPO, folder)
    from tracerworks.process import run_process

    prod.settle(db, REPO, prod.Clone(run_process, repos.clone, "origin"))
    found = prod.answers(db, REPO, {1: T, 2: T + 600})
    assert found[1] == prod.Answer(prod.IN_PROD, T + 300, shipped)
    assert found[2].state == prod.NOT_YET


# --- the history base ----------------------------------------------------------------


def test_migration_36_keeps_the_workflow_deployments_and_takes_installations(
    tmp_path: Path,
) -> None:
    path = tmp_path / "f.sqlite3"
    with closing(sqlite3.connect(path, isolation_level=None)) as raw:
        for statements in store.MIGRATIONS[:35]:
            for statement in statements:
                raw.execute(statement)
        raw.execute("PRAGMA user_version = 35")
        raw.execute("INSERT INTO deployment VALUES (?, 300, ?, ?, 'u')", (REPO, A, T))
    with closing(store.connect(path)) as base:
        assert recorded(base) == [("workflow", 300, A, T, "u")]
        store.insert(base, "deployment", [{"project": REPO, "run_id": 300,
            "head_sha": A, "at": T, "url": "u"}])  # fmt: skip
        assert len(recorded(base)) == 1, "a run recorded twice is once"
    with closing(store.connect(path)) as base:
        assert len(recorded(base)) == 1


def test_a_project_with_no_prod_says_nothing_of_it(tmp_path: Path) -> None:
    settings = replace(recorded_settings(tmp_path), deploy_workflow=None)
    assert settings.deploys == "none"
    with closing(store.connect(settings.history_db)) as base:
        found = prod.answers(base, settings.github_repo, {1: T}, has_prod=False)
    assert found[1] == prod.Answer(prod.NONE)


# --- what the workshop is given -------------------------------------------------------


def test_the_recorder_reads_the_installations_of_the_tool_s_project(
    tmp_path: Path,
) -> None:
    from tests.tracerworks.test_recorder import world

    settings = replace(
        recorded_settings(tmp_path),
        history_db=tmp_path / "history" / "f.sqlite3",
        install_dir=tmp_path / "install",
        deploy_workflow=None,
        deploy_install=True,
    )
    copy(settings.install_dir, A, T)
    _, recorder, _ = world(settings)
    assert recorder.sample(T + 60)["installs"] == 1
    with closing(store.connect(settings.history_db)) as base:
        assert [r[0] for r in recorded(base)] == ["install"]


def test_a_project_of_a_workflow_reads_no_installation(tmp_path: Path) -> None:
    from tests.tracerworks.test_recorder import world

    settings = replace(recorded_settings(tmp_path), install_dir=tmp_path / "install")
    copy(settings.install_dir, A, T)
    _, recorder, _ = world(settings)
    assert "installs" not in recorder.sample(T + 60)


def test_the_tool_s_project_gives_its_latest_installation_and_no_workflow_read(
    tmp_path: Path,
) -> None:
    from tests.tracerworks.fakes import recorded_world
    from tests.tracerworks.test_snapshot import github_world, snapshot

    fake = github_world(recorded_world())
    with closing(store.connect(tmp_path / "history" / "factory.sqlite3")) as base:
        for sha, at in ((A, T), (B, T + 100)):
            store.insert(base, "deployment", [{"project": REPO, "kind": "install",
                "head_sha": sha, "at": at, "url": f"c/{sha}"}])  # fmt: skip
    snap = snapshot(fake, tmp_path, quotas={"deploy_workflow": None,
                                            "deploy_install": True})  # fmt: skip
    deploys = [d for d in snap["delivered"] if d["kind"] == "deploy"]
    assert deploys == [{"kind": "deploy", "install": True, "number": 0,
        "title": "installed", "workflow": "", "url": f"c/{B}",
        "at": T + 100}]  # fmt: skip
    assert not [c for c in fake.calls if "workflows/deploy.yml" in " ".join(c.argv)]


def test_a_project_without_prod_gives_its_merges_and_says_nothing_of_prod(
    tmp_path: Path,
) -> None:
    from tests.tracerworks.fakes import recorded_world
    from tests.tracerworks.test_snapshot import github_world, snapshot

    snap = snapshot(github_world(recorded_world()), tmp_path,
                    quotas={"deploy_workflow": None})  # fmt: skip
    assert {d["kind"] for d in snap["delivered"]} == {"pr"}
    assert {d["prod"]["state"] for d in snap["delivered"]} == {"none"}


def test_the_delivered_panel_and_the_cycle_say_nothing_of_prod_without_one(
    db: sqlite3.Connection, tmp_path: Path
) -> None:
    from tracerworks.delivery import pull_stats
    from tracerworks.quality import cycle_times

    store.insert(db, "spec", [{"number": 5, "project": REPO, "title": "S",
        "created_at": T - 3600}])  # fmt: skip
    store.insert(db, "pull_merged", [{"project": REPO, "number": 1, "title": "",
        "branch": "agent/5-x", "spec": 5, "merged_at": T, "url": ""}])  # fmt: skip
    stats = pull_stats(db, REPO, "ci.yml", 1, has_prod=False)
    assert stats is not None and stats["times"]["prod_state"] == "none"
    cycle = cycle_times(db, REPO, T + 60, has_prod=False)
    assert cycle["not_in_prod"] is None and cycle["median_to_prod"] is None
    assert cycle_times(db, REPO, T + 60)["not_in_prod"] == 1


def test_a_project_without_prod_says_none_even_with_its_base_unreadable(
    tmp_path: Path,
) -> None:
    from tests.tracerworks.fakes import recorded_world
    from tests.tracerworks.test_snapshot import github_world, snapshot

    (tmp_path / "history" / "factory.sqlite3").mkdir(parents=True)
    snap = snapshot(github_world(recorded_world()), tmp_path,
                    quotas={"deploy_workflow": None})  # fmt: skip
    assert {d["prod"]["state"] for d in snap["delivered"]} == {"none"}
