"""`stop`, `clean` and the machine's scans on two projects (spec
tracerworks-dev#3, ticket #6).

Both projects have a chantier #12 in progress: `stop other#12`, `clean` and
each scan touch the right one — and, counter-proof, the other #12 lives on.
`clean` does each project's work; the machine's scans run once a pass, each
scope given to its project by its prefix (`owner`'s workers are
`tracerworks-worker-<n>`, `other`'s `other-worker-<n>`); a scope no project's
prefix names is never touched.
"""

from __future__ import annotations

import io
import os
import signal
import sqlite3
from pathlib import Path

import pytest

from tests.tracerworks.fakes import FakeRunner, recorded_machine
from tests.tracerworks.test_clean import PUSHED
from tests.tracerworks.test_machine import two_twelves
from tests.tracerworks.test_machine_pass import CLONES, world
from tests.tracerworks.test_message import Clock
from tests.tracerworks.test_overdue import PAGE_KB, TICKS, UPTIME, process
from tracerworks import cli, procfs
from tracerworks import overdue as module
from tracerworks.cli import EXIT_OK, Env, run
from tracerworks.conventions import Conventions, Scopes
from tracerworks.low_memory import largest
from tracerworks.oom import rows

AGENTS = "/user.slice/user-1001.slice/user@1001.service/agents.slice"
OWNER_12 = f"{AGENTS}/tracerworks-worker-12-1793300000.scope"
OTHER_12 = f"{AGENTS}/other-worker-12-1793300100.scope"
STRANGER_12 = f"{AGENTS}/stranger-worker-12-1793300200.scope"


def machine_env(tmp_path: Path, fake: FakeRunner, clock: Clock | None = None) -> Env:
    served = recorded_machine(tmp_path)
    clock = clock or Clock()
    return Env(
        served.projects[0],
        machine=served,
        runner=fake,
        now=lambda: clock.now,
        sleep=clock.sleep,
        stdin=io.BytesIO(),
        out=io.StringIO(),
        err=io.StringIO(),
    )


def said(env: Env) -> str:
    out, err = env.out, env.err
    assert isinstance(out, io.StringIO) and isinstance(err, io.StringIO)
    return out.getvalue() + err.getvalue()


def touched(fake: FakeRunner, window: str) -> list[tuple[str, ...]]:
    """What was done to a window, beyond looking at it."""
    return [
        c.argv
        for c in fake.calls
        if window in c.argv and c.argv[1] not in ("list-windows", "capture-pane")
    ]


# --- stop ---------------------------------------------------------------------------


def test_stop_closes_the_other_s_twelve_and_owner_s_lives_on(tmp_path: Path) -> None:
    fake = two_twelves()
    fake.answer("tmux", "kill-window", prefix=True)
    env = machine_env(tmp_path, fake)
    assert run(env, ["stop", "other#12"]) == EXIT_OK, said(env)
    assert ("tmux", "kill-window", "-t", "=gadgets:=worker-12") in [
        c.argv for c in fake.calls
    ]
    assert touched(fake, "=widgets:=worker-12") == []


# --- clean --------------------------------------------------------------------------


def two_worktrees(tmp_path: Path) -> FakeRunner:
    """`owner#12` at work in its window, not merged; `other#12` merged, its
    window closed: each with its worktree, in its own root and repository."""
    fake = world({"owner": [12]}, {})
    for slug, merged in (("owner", False), ("other", True)):
        clone, worktree = CLONES[slug], tmp_path / slug / "wt" / "12"
        name, oid = f"agent/12-{slug}", ("4" if merged else "5") * 40
        fake.answer(
            "git", "-C", clone, "worktree", "list", "--porcelain",
            stdout=f"worktree {clone}\nHEAD {'9' * 40}\nbranch refs/heads/main\n\n"
            f"worktree {worktree}\nHEAD {oid}\nbranch refs/heads/{name}\n",
        )  # fmt: skip
        fake.answer(
            "git", "-C", str(worktree), "status", "--porcelain=v2", "--branch",
            stdout=PUSHED.format(oid=oid, branch=name),
        )  # fmt: skip
        fake.answer(
            "git", "-C", str(worktree), "log", "-1", "--format=%ct", stdout="1\n"
        )
        fake.answer("git", "-C", clone, "fetch", "--quiet", "origin", "main")
        fake.answer(
            "git", "-C", str(worktree), "merge-base", "--is-ancestor", "HEAD",
            "origin/main", returncode=0 if merged else 1,
        )  # fmt: skip
        fake.answer("git", "-C", clone, "worktree", "remove", prefix=True)
        fake.answer("git", "-C", clone, "worktree", "prune")
    fake.answer("du", "-sk", prefix=True, returncode=1)
    return fake


def test_clean_removes_the_other_s_merged_twelve_and_keeps_owner_s(
    tmp_path: Path,
) -> None:
    fake = two_worktrees(tmp_path)
    env = machine_env(tmp_path, fake)
    assert run(env, ["clean"]) == EXIT_OK, said(env)
    removals = [c.argv for c in fake.ran("git", "-C") if "remove" in c.argv]
    assert removals == [
        (
            "git", "-C", CLONES["other"], "worktree", "remove",
            str(tmp_path / "other" / "wt" / "12"),
        )
    ]  # fmt: skip
    assert touched(fake, "=widgets:=worker-12") == []
    lines = said(env).splitlines()
    assert "[owner] #12 kept — window worker-12 open (worker running)" in lines
    assert any(line.startswith("[other] #12: ") and "removed" in line for line in lines)


def test_clean_with_a_project_named_does_that_project_s_work_alone(
    tmp_path: Path,
) -> None:
    fake = two_worktrees(tmp_path)
    env = machine_env(tmp_path, fake)
    assert run(env, ["clean", "--project", "owner"]) == EXIT_OK, said(env)
    assert not [c for c in fake.ran("git", "-C") if "remove" in c.argv]
    assert not fake.ran("git", "-C", CLONES["other"], "worktree", "list")


# --- the machine's scans: once, each scope its project's -----------------------------


@pytest.fixture
def machine_proc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Three #12 scopes: owner's (a young test), other's (a test of 45 min),
    and one no project's prefix names (a test of 45 min)."""
    root = tmp_path / "proc"
    root.mkdir()
    root.joinpath("uptime").write_text(f"{UPTIME} 9000000.00\n")
    root.joinpath("self").mkdir()
    for pid, scope in ((100, OWNER_12), (110, OTHER_12), (120, STRANGER_12)):
        process(root, pid, ["claude"], scope, minutes=600)
    process(root, 101, ["pytest", "-q"], OWNER_12, minutes=5)
    process(root, 111, ["pytest", "-q"], OTHER_12, minutes=45, rss_mb=900)
    process(root, 121, ["pytest", "-q"], STRANGER_12, minutes=45)
    monkeypatch.setattr(
        os, "sysconf", lambda name: {"SC_CLK_TCK": TICKS}.get(name, PAGE_KB * 1024)
    )
    return root


def test_the_overdue_scan_runs_once_and_stops_the_right_twelve_alone(
    tmp_path: Path, machine_proc: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[tuple[int, int]] = []
    monkeypatch.setattr(module, "SIGNAL_GROUP", lambda g, s: sent.append((g, s)))
    monkeypatch.setattr(module, "SIGNAL_PID", lambda p, s: sent.append((p, s)))
    told: list[tuple[str, int]] = []
    monkeypatch.setattr(
        cli, "deliver", lambda env, n, text: told.append((env.settings.slug, n))
    )
    reads: list[Path] = []
    real = procfs.processes

    def counted(proc: Path, **kwargs: object) -> object:
        reads.append(proc)
        return real(proc, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(procfs, "processes", counted)
    clock = Clock()
    env = machine_env(tmp_path, world({}, {}), clock)

    assert run(env, ["clean"]) == EXIT_OK, said(env)

    assert sent == [(111, signal.SIGTERM), (111, signal.SIGKILL)]
    assert told == [("other", 12)]
    assert len(reads) == 2  # once, then again before the SIGKILL — not per project
    assert clock.sleeps == [module.GRACE_S]
    assert any(
        line.startswith("[other] #12") and "pytest" in line
        for line in said(env).splitlines()
    )
    db = recorded_machine(tmp_path).shared.history_db
    with sqlite3.connect(db) as base:
        assert base.execute("SELECT project, spec, pid FROM test_kill").fetchall() == [
            ("other/repo", 12, 111)
        ]


def test_the_largest_processes_are_each_given_to_its_project(
    machine_proc: Path, tmp_path: Path
) -> None:
    scopes = recorded_machine(tmp_path).scopes
    top = largest(machine_proc, scopes, page_kb=PAGE_KB)
    assert [(p["pid"], p["project"], p["spec"]) for p in top] == [
        (111, "other", 12),
        (100, "owner", 12),
        (101, "owner", 12),
    ]


def test_a_scope_no_project_names_is_no_one_s() -> None:
    scopes = Scopes(
        (
            ("owner", Conventions("worker-", "agent/", Path("/w"))),
            (
                "other",
                Conventions("worker-", "agent/", Path("/o"), scope_prefix="other-"),
            ),
        )
    )
    found = [scopes.of(cgroup) for cgroup in (OWNER_12, OTHER_12, STRANGER_12)]
    assert [(s.slug, s.spec) if s else None for s in found] == [
        ("owner", 12),
        ("other", 12),
        None,
    ]


def test_the_oom_killer_s_kills_in_any_project_s_worker_are_workers_kills() -> None:
    journal = (
        "1792915189.1 vps systemd[71060]: other-worker-12-1793300100.scope:"
        " The kernel OOM killer killed some processes in this unit.\n"
        "1792915190.1 vps systemd[71060]: other-worker-12-1793300100.scope:"
        " Failed with result 'oom-kill'.\n"
        "1792915191.1 vps systemd[71060]: tracerworks-worker-12-1793300000.scope:"
        " The kernel OOM killer killed some processes in this unit.\n"
        "1792915192.1 vps systemd[71060]: stranger-worker-12-1793300200.scope:"
        " The kernel OOM killer killed some processes in this unit.\n"
    )
    assert rows(journal, "tracerworks-worker-", "other-worker-") == [
        {"at": 1792915189, "unit": "other-worker-12-1793300100.scope"},
        {"at": 1792915191, "unit": "tracerworks-worker-12-1793300000.scope"},
    ]


def test_each_project_s_tests_stop_at_its_own_limit(
    tmp_path: Path, machine_proc: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spec tracerworks-dev#123, ticket #127: `workers.test_max_minutes` is
    each project's now, the machine file's its default. Set from the
    Settings — owner's to 3 min, other's to 60 —, owner's young test is
    stopped and other's 45-min one lives on: one project's value changes
    that project alone."""
    sent: list[tuple[int, int]] = []
    monkeypatch.setattr(module, "SIGNAL_GROUP", lambda g, s: sent.append((g, s)))
    monkeypatch.setattr(module, "SIGNAL_PID", lambda p, s: sent.append((p, s)))
    told: list[tuple[str, int, str]] = []
    monkeypatch.setattr(
        cli,
        "deliver",
        lambda env, n, text: told.append((env.settings.slug, n, text)),
    )
    env = machine_env(tmp_path, world({}, {}))
    env.settings.state_file.parent.mkdir(parents=True, exist_ok=True)
    env.settings.state_file.write_text(
        "workers_test_max_minutes:\n  owner: 3\n  other: 60\n"
    )

    assert run(env, ["clean"]) == EXIT_OK, said(env)

    assert sent, "owner's test stopped"
    assert all(group != 111 for group, _ in sent), "other's test lives on"
    assert [(slug, n) for slug, n, _ in told] == [("owner", 12)]
    assert "3 min" in told[0][2]
