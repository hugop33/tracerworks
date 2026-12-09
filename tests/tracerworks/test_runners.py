"""The runners that share the VPS, read as one (#641).

Two runners now take CI jobs on the machine. The memory floor that applies
while a CI runs must apply when EITHER is busy; and a runner named in the
project file but not registered yet (or retired) must not freeze every worker
as « unknown » while the other one answers.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from tracerworks.github import RunnerStatus, parse_runners, runner_status
from tracerworks.guards import refusals
from tracerworks.process import Result
from tracerworks.state_file import State

NAMES = "vps-1, vps-2"


def payload(*runners: tuple[str, str, bool]) -> str:
    return json.dumps(
        {
            "runners": [
                {"name": name, "status": status, "busy": busy}
                for name, status, busy in runners
            ]
        }
    )


def test_one_busy_runner_makes_the_machine_busy() -> None:
    status = parse_runners(
        payload(("vps-1", "online", False), ("vps-2", "online", True)), NAMES
    )
    assert (status.status, status.busy) == ("online", True)


def test_both_idle_is_idle() -> None:
    status = parse_runners(
        payload(("vps-1", "online", False), ("vps-2", "online", False)), NAMES
    )
    assert (status.status, status.busy) == ("online", False)


def test_a_runner_not_registered_yet_does_not_count() -> None:
    status = parse_runners(payload(("vps-1", "online", True)), NAMES)
    assert (status.status, status.busy) == ("online", True)


def test_no_named_runner_at_all_is_unknown() -> None:
    assert parse_runners(payload(("other", "online", False)), NAMES).status == "unknown"
    assert parse_runners("not json", NAMES).status == "unknown"


def test_an_offline_runner_does_not_hide_a_busy_one() -> None:
    status = parse_runners(
        payload(("vps-1", "offline", False), ("vps-2", "online", True)), NAMES
    )
    assert (status.status, status.busy) == ("online", True)


def test_a_single_name_reads_as_before() -> None:
    status = parse_runners(payload(("vps-1", "online", True)), "vps-1")
    assert (status.name, status.status, status.busy) == ("vps-1", "online", True)


def test_no_runner_named_is_none_never_unknown() -> None:
    """A project whose CI runs on GitHub's machines names no runner: « none »,
    which no guard refuses — « unknown » would freeze every launch."""
    for names in ("", " , "):
        status = parse_runners(payload(("vps-1", "online", True)), names)
        assert (status.status, status.busy) == ("none", None)


def test_no_runner_named_asks_github_nothing() -> None:
    calls: list[list[str]] = []

    def run(
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        stdin: bytes | None = None,
        timeout: float | None = None,
    ) -> Result:
        calls.append(list(argv))
        return Result(1, "", "should not be called")

    status = runner_status(run, "", "owner/repo")
    assert status.status == "none" and calls == []


def test_no_runner_lets_the_memory_guard_alone_decide() -> None:
    none = RunnerStatus("", "none", None)
    assert refusals(none, 8000, State()) == []
    assert refusals(none, 10, State()) != []
    assert none.describe() == "no self-hosted runner"
