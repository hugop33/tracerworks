"""A command of `serve` that no longer answers is abandoned
(tracerworks-dev#44, ticket tracerworks-dev#46).

The real runner kills a command past its deadline, with its children, and
answers a named failure; `serve`'s runner gives each of its commands one,
counted from its real start — after the gate of #2195 —; outside `serve`,
nothing is cut. The snapshot reads that failure as any other: unknown.
"""

from __future__ import annotations

import io
import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from tests.tracerworks.fakes import FakeRunner, recorded_settings, recorded_world
from tests.tracerworks.test_snapshot import github_world, snapshot
from tracerworks.cli import Env, run, serve_runner
from tracerworks.process import Result, run_process
from tracerworks.serve import SnapshotCache


def gone(pid: int) -> bool:
    """No such process, or a zombie its new parent has not reaped yet."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return True
    return stat.rsplit(")", 1)[1].split()[0] == "Z"


def test_the_real_runner_kills_a_command_past_its_deadline_with_its_children(
    tmp_path: Path,
) -> None:
    pidfile = tmp_path / "child"
    script = f"sleep 5 & echo $! > {pidfile}; wait"
    started = time.monotonic()
    result = run_process(["sh", "-c", script], timeout=0.5)
    took = time.monotonic() - started
    assert took < 2
    assert not result.ok and result.timed_out
    assert result.stderr == "timed out after 0.5 s: sh"
    child = int(pidfile.read_text(encoding="utf-8"))
    deadline = time.monotonic() + 2
    while not gone(child) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert gone(child)  # no `sleep` left holding the machine's memory


def test_the_real_runner_answers_as_before_within_its_deadline() -> None:
    assert run_process(["sh", "-c", "echo hi; exit 3"], timeout=5) == Result(
        3, "hi\n", ""
    )
    assert run_process(["no-such-program-anywhere"], timeout=5).returncode == 127


def test_without_a_deadline_a_slow_command_is_never_cut() -> None:
    result = run_process(["sh", "-c", "sleep 0.6; echo done"])
    assert result.ok and result.stdout == "done\n" and not result.timed_out


def test_the_failure_names_the_command_without_its_arguments() -> None:
    """The journal and the snapshot name it; a body, a query or a token
    passed as an argument never shows."""
    from tracerworks.process import timed_out

    assert timed_out(["gh", "issue", "list", "-R", "o/r"], 60).stderr == (
        "timed out after 60 s: gh issue list"
    )
    assert timed_out(["gh", "api", "graphql", "-f", "query=secret"], 60).stderr == (
        "timed out after 60 s: gh api graphql"
    )
    assert timed_out(["gh", "issue", "comment", "5", "--body", "x"], 60).stderr == (
        "timed out after 60 s: gh issue comment"
    )
    assert timed_out(["git", "-C", "/w", "fetch"], 30).stderr == (
        "timed out after 30 s: git"
    )
    assert timed_out(["gh", "api", "repos/o/r/issues/7/comments"], 60).stderr == (
        "timed out after 60 s: gh api"
    )


def fake_gh(bin_dir: Path, body: str, monkeypatch: pytest.MonkeyPatch) -> None:
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    gh.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")


def test_serve_s_runner_cuts_a_gh_past_its_deadline_and_journals_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_gh(tmp_path / "bin", "sleep 5", monkeypatch)
    journal = io.StringIO()
    runner = serve_runner(run_process, time.time, journal, gh_s=0.3, other_s=5)
    started = time.monotonic()
    result = runner(["gh", "issue", "list", "-R", "o/r"])
    assert time.monotonic() - started < 2
    assert result.timed_out
    assert journal.getvalue() == (
        "tracerworks: abandoned — timed out after 0.3 s: gh issue list\n"
    )


def test_a_gh_waiting_its_turn_behind_another_is_not_past_its_deadline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each takes 0.4 s, one at a time (#2195): the second answers 0.8 s
    after it was asked, within its 0.6 s since it started."""
    fake_gh(tmp_path / "bin", "sleep 0.4; echo ok", monkeypatch)
    journal = io.StringIO()
    runner = serve_runner(run_process, time.time, journal, gh_s=0.6, other_s=5)
    answers: list[Result] = []
    threads = [
        threading.Thread(target=lambda: answers.append(runner(["gh", "pr", "list"])))
        for _ in range(2)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert [a.stdout for a in answers] == ["ok\n", "ok\n"]
    assert journal.getvalue() == ""


def test_serve_s_runner_gives_gh_and_the_rest_their_own_deadline() -> None:
    fake = FakeRunner()
    fake.answer("git", "status")
    runner = serve_runner(fake, time.time, io.StringIO(), gh_s=60, other_s=30)
    runner(["gh", "issue", "view", "1", "--json", "labels"])
    runner(["git", "status"])
    assert [c.timeout for c in fake.calls] == [60, 30]


def test_a_stuck_gh_ends_the_snapshot_unknown_and_the_next_one_leaves_on_time(
    tmp_path: Path,
) -> None:
    """tracerworks-dev#44: one `gh` that never answers froze `serve`'s
    snapshot for good —
    and every one after it."""
    fake = github_world(recorded_world())
    fake.hang("gh", "issue", "list", prefix=True)
    journal = io.StringIO()
    runner = serve_runner(fake, time.time, journal)
    now = [1000.0]
    built: list[dict[str, Any]] = []

    def build() -> dict[str, Any]:
        built.append(snapshot(fake, tmp_path, runner=runner))
        return built[-1]

    cache = SnapshotCache(build, lambda: now[0], ttl=60)
    try:
        cache.warm()
        deadline = time.monotonic() + 10
        while not built and time.monotonic() < deadline:
            time.sleep(0.01)
        assert built, "the snapshot never ended"
        assert built[0]["github"] == {"issues": "unknown", "closed": "unknown"}
        assert "timed out after 60 s: gh issue list" in journal.getvalue()
        while cache.answer().building and time.monotonic() < deadline:
            time.sleep(0.01)
        now[0] += 60
        cache.tick()
        while len(built) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(built) == 2  # the next cycle left on time
    finally:
        fake.unstick()


def test_outside_serve_no_command_has_a_deadline(tmp_path: Path) -> None:
    fake = github_world(recorded_world())
    env = Env(recorded_settings(tmp_path), runner=fake, out=io.StringIO())
    run(env, ["snapshot"])
    assert fake.calls and {c.timeout for c in fake.calls} == {None}
