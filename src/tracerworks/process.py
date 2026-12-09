"""The one door to the outside world: running a program with an argument list.

Every call to `gh`, `git` and `tmux` goes through a `Runner`, as an argument
LIST — never a shell line. That is the whole defence of spec #565 against the
incident of #514 (V33): no text handed to `tracerworks` is ever parsed by a shell,
so `$(…)`, backticks, apostrophes and `$HOME` are just bytes.

Tests pass a fake runner that answers from recorded outputs, so every state is
reachable without tmux, git or the network.
"""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from tracerworks import texts


@dataclass(frozen=True)
class Result:
    returncode: int
    stdout: str
    stderr: str = ""
    #: killed past its deadline (tracerworks-dev#44): a failure like any other
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class CommandError(RuntimeError):
    """A command that had to succeed did not; the message carries its stderr."""


class Runner(Protocol):
    def __call__(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        stdin: bytes | None = None,
        timeout: float | None = None,
    ) -> Result: ...


#: The exit code of a command killed past its deadline, as `timeout(1)`'s.
TIMED_OUT = 124


def named(argv: Sequence[str]) -> str:
    """The program and its sub-commands (`gh issue list`, `gh api graphql`),
    never what follows them: a body, a query or a path may be private."""
    words: list[str] = []
    for arg in argv[:3]:
        if arg.startswith("-") or "=" in arg or "/" in arg:
            break
        words.append(arg)
    return " ".join(words)


def timed_out(argv: Sequence[str], seconds: float) -> Result:
    """The answer of a command killed past `seconds` (tracerworks-dev#44)."""
    said = texts.COMMAND_TIMED_OUT.format(seconds=seconds, command=named(argv))
    return Result(TIMED_OUT, "", said, timed_out=True)


def run_process(
    argv: Sequence[str],
    *,
    cwd: Path | None = None,
    stdin: bytes | None = None,
    timeout: float | None = None,
) -> Result:
    """The real runner. A missing program is an answer (127), not a crash.
    Past `timeout` seconds, the command and its children are killed and the
    answer is a named failure (tracerworks-dev#44); without one, it runs as long as it
    takes, as it always did."""
    if timeout is not None:
        return _run_bounded(argv, cwd, stdin, timeout)
    try:
        completed = subprocess.run(
            list(argv),
            cwd=cwd,
            input=stdin if stdin is not None else b"",
            capture_output=True,
            check=False,
        )
    except FileNotFoundError as exc:
        return Result(127, "", str(exc))
    return Result(
        completed.returncode,
        completed.stdout.decode("utf-8", "replace"),
        completed.stderr.decode("utf-8", "replace"),
    )


def _run_bounded(
    argv: Sequence[str], cwd: Path | None, stdin: bytes | None, timeout: float
) -> Result:
    """In a session of its own: its whole group is killed at once, so no
    child outlives it holding memory or its pipes."""
    try:
        proc = subprocess.Popen(
            list(argv),
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except FileNotFoundError as exc:
        return Result(127, "", str(exc))
    try:
        out, err = proc.communicate(stdin if stdin is not None else b"", timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError):  # gone on its own, just now
            os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return timed_out(argv, timeout)
    return Result(
        proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    )


def with_deadlines(
    runner: Runner,
    deadline: Callable[[Sequence[str]], float],
    said: Callable[[str], None],
) -> Runner:
    """`runner`, each command given `deadline(argv)` seconds
    (tracerworks-dev#44); a command
    abandoned is `said` — its name and its deadline."""

    def run(
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        stdin: bytes | None = None,
        timeout: float | None = None,
    ) -> Result:
        result = runner(argv, cwd=cwd, stdin=stdin, timeout=deadline(argv))
        if result.timed_out:
            said(result.stderr)
        return result

    return run


def one_at_a_time(runner: Runner, program: str) -> Runner:
    """`runner`, with `program`'s calls one after the other (#2195): one
    `gh` costs 45 to 55 MB, and `serve`'s threads ran up to five at once
    against its 200 MB ceiling. The other programs run freely."""
    gate = threading.Lock()

    def run(
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        stdin: bytes | None = None,
        timeout: float | None = None,
    ) -> Result:
        if argv and argv[0] == program:
            with gate:
                return runner(argv, cwd=cwd, stdin=stdin, timeout=timeout)
        return runner(argv, cwd=cwd, stdin=stdin, timeout=timeout)

    return run


#: What makes a `gh api` call something other than a read.
_WRITING = frozenset(
    {"-X", "--method", "-f", "--raw-field", "-F", "--field", "--input"}
)


def _gh_api_read(argv: Sequence[str]) -> bool:
    return (
        len(argv) > 2
        and argv[0] == "gh"
        and argv[1] == "api"
        and not any(a in _WRITING or a.startswith(("-X", "--method=")) for a in argv)
    )


#: `gh <noun> <verb>` that only read (`gh issue list`, `gh pr view`…).
_READING_VERBS = frozenset({"list", "view", "status", "checks", "diff"})


def _gh_read(argv: Sequence[str]) -> bool:
    return _gh_api_read(argv) or (
        len(argv) > 2 and argv[1] != "api" and argv[2] in _READING_VERBS
    )


def read_once(runner: Runner, clock: Callable[[], float], window: float) -> Runner:
    """`runner`, with each `gh api` read answered once per `window` seconds,
    whichever thread asks (#2196): `serve`'s snapshot read the latest runs
    twice and the runners twice, its history the runs again, every minute.
    A failed read is not kept; the same read under way in another thread is
    waited for, not asked again. Other `gh` reads (`gh issue list`…) go
    through, and a `gh api -i` — a conditional one: an answer kept would
    bring back an old ETag (spec tracerworks-dev#176); any other `gh` call —
    a write, or one this cannot tell from a write — goes through and forgets
    every read kept."""
    kept: dict[tuple[str, ...], tuple[float, Result]] = {}
    asking: dict[tuple[str, ...], threading.Event] = {}  # a read under way
    lock = threading.Lock()

    def run(
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        stdin: bytes | None = None,
        timeout: float | None = None,
    ) -> Result:
        if not argv or argv[0] != "gh":
            return runner(argv, cwd=cwd, stdin=stdin, timeout=timeout)
        if not _gh_api_read(argv) or "-i" in argv or stdin:
            if not _gh_read(argv) or stdin:
                with lock:
                    kept.clear()
            return runner(argv, cwd=cwd, stdin=stdin, timeout=timeout)
        key = tuple(argv)
        while True:
            with lock:
                now = clock()
                for old in [k for k, (at, _) in kept.items() if now - at >= window]:
                    del kept[old]  # bounded by the reads of one window
                if key in kept:
                    return kept[key][1]
                under_way = asking.get(key)
                if under_way is None:
                    done = asking[key] = threading.Event()
                    break
            under_way.wait()  # the same read, asked by another thread
            with lock:
                if key not in kept:  # it failed: this one asks for itself
                    if key in asking:
                        continue
                    done = asking[key] = threading.Event()
                    break
        try:
            result = runner(argv, cwd=cwd, stdin=stdin, timeout=timeout)
            if result.ok:
                with lock:
                    kept[key] = (now, result)
            return result
        finally:
            with lock:
                del asking[key]
            done.set()

    return run


def checked(result: Result, what: str) -> str:
    """The stdout of a command that must succeed, or a loud `CommandError`."""
    if not result.ok:
        detail = (result.stderr or result.stdout).strip()
        raise CommandError(f"{what} failed (exit {result.returncode}): {detail}")
    return result.stdout
