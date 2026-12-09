"""A launch creates its project's tmux session when it is missing (spec
tracerworks-dev#9, ticket #10): on 18/11 the first worker of a project newly
put on the factory failed on « can't find session: twd ».

A REAL tmux, on a server of the test's own (`-L`), never the operator's.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.tracerworks.fakes import private_tmux_socket
from tracerworks.process import run_process
from tracerworks.runtime.tmux import Tmux

pytestmark = pytest.mark.skipif(shutil.which("tmux") is None, reason="needs tmux")


@pytest.fixture
def socket(tmp_path: Path) -> Iterator[str]:
    name = private_tmux_socket(tmp_path)
    try:
        yield name
    finally:
        subprocess.run(
            ["tmux", "-L", name, "kill-server"], check=False, capture_output=True
        )


def names(tmux: Tmux) -> list[str]:
    return [w.name for w in tmux.list_windows()]


def test_a_launch_without_its_session_creates_it_then_opens_its_window(
    socket: str, tmp_path: Path
) -> None:
    tmux = Tmux(run_process, "fresh", socket)
    assert tmux.list_windows() == []  # no server at all

    tmux.new_window("worker-1", tmp_path, ["sleep", "30"])

    assert "worker-1" in names(tmux)


def test_a_launch_into_its_existing_session_creates_nothing_more(
    socket: str, tmp_path: Path
) -> None:
    subprocess.run(
        ["tmux", "-L", socket, "new-session", "-d", "-s", "fresh", "-n", "mine"],
        check=True,
    )
    tmux = Tmux(run_process, "fresh", socket)

    tmux.new_window("worker-1", tmp_path, ["sleep", "30"])
    tmux.new_window("worker-2", tmp_path, ["sleep", "30"])

    assert names(tmux) == ["mine", "worker-1", "worker-2"]
    sessions = subprocess.run(
        ["tmux", "-L", socket, "list-sessions", "-F", "#{session_name}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    assert sessions == ["fresh"]


def test_a_session_of_a_name_beginning_another_s_is_not_taken_for_it(
    socket: str, tmp_path: Path
) -> None:
    """`has-session -t twd` would match `twd-old` by prefix: `=twd` only."""
    subprocess.run(
        ["tmux", "-L", socket, "new-session", "-d", "-s", "fresh-old"], check=True
    )
    tmux = Tmux(run_process, "fresh", socket)

    tmux.new_window("worker-1", tmp_path, ["sleep", "30"])

    time.sleep(0.1)
    assert "worker-1" in names(tmux)
    assert "worker-1" not in names(Tmux(run_process, "fresh-old", socket))
