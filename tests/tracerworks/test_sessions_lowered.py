"""A lowered sessions limit applies itself (spec tracerworks-dev#154).

03/12, 17:12: `max_workers` went from 3 to 2 with three chantiers in dev,
and nothing happened — the limit held new chantiers back and let a red take
a session, never closed one. Now, while the machine has more chantiers in
dev than sessions, each `start-next` pass sets the most recent aside, at a
safe point, as a red preempts: it keeps its rank, its Claude session and its
worktree, and is resumed once a session frees, before any new spec.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import replace
from pathlib import Path

import pytest

from tests.tracerworks.fakes import TMUX, FakeRunner, fixture, target
from tests.tracerworks.test_machine_pass import journal
from tests.tracerworks.test_order import (
    LIST_WINDOWS,
    Shop,
    in_ci,
    in_order,
    in_state_since,
    said,
    shop,
)
from tests.tracerworks.test_set_aside import opened, window_of
from tracerworks import order, parking
from tracerworks.chantier_state import Facts, derive
from tracerworks.cli import EXIT_OK, EXIT_REFUSED, Env, run
from tracerworks.observe import WorkerState
from tracerworks.order import Factory, Held, Role
from tracerworks.settings import Settings
from tracerworks.usage import project_dir

DEV, CI = Role.DEVELOPMENT, Role.CI


def machine(
    here: Mapping[int, int], sessions: int, there: Mapping[int, int] | None = None
) -> Factory:
    """Chantiers in dev by their entry, here and on another project."""
    return Factory(
        roles=dict.fromkeys(here, DEV) | {99: CI},
        entered={**here, 99: 0},
        set_aside={},
        limit=9,
        sessions_max=sessions,
        elsewhere=tuple(Held("other", s, DEV, at) for s, at in (there or {}).items()),
        slug="owner" if there else "",
    )


ALL: Callable[[int], bool] = lambda _: True  # noqa: E731


@pytest.mark.parametrize(
    ("here", "sessions", "safe", "aside"),
    [
        ({1: 10, 2: 20, 3: 30}, 2, ALL, [3]),  # 3 for 2: the most recent
        ({1: 10, 2: 20, 3: 30, 4: 40}, 2, ALL, [4, 3]),  # 4 for 2: the two
        ({1: 10, 2: 20, 3: 30}, 2, lambda s: s != 3, [2]),  # not safe: the next
        ({1: 10, 2: 20, 3: 30}, 2, lambda _: False, []),  # none safe: no one
        ({1: 10, 2: 20}, 2, ALL, []),  # at the limit: no one
        ({1: 10}, 2, ALL, []),  # under it: no one
        ({3: 10, 1: 30, 2: 20}, 2, ALL, [1]),  # by entry, never by number
    ],
)
def test_the_most_recent_in_dev_are_set_aside_as_many_as_sessions_too_many(
    here: Mapping[int, int],
    sessions: int,
    safe: Callable[[int], bool],
    aside: list[int],
) -> None:
    assert machine(here, sessions).over_sessions(safe) == aside


def test_on_two_projects_the_machine_s_most_recent_is_set_aside() -> None:
    f = machine({1: 10, 2: 40}, 2, there={12: 30})
    assert f.sessions_busy == 3
    assert f.over_sessions(ALL, lambda h: True) == [2]
    other = Held("other", 12, DEV, 30)
    assert machine({1: 10, 2: 20}, 2, there={12: 30}).over_sessions(
        ALL, lambda h: True
    ) == [other]
    # another project's chantier not at a safe point: the next of the machine
    assert machine({1: 10, 2: 20}, 2, there={12: 30}).over_sessions(
        ALL, lambda h: False
    ) == [2]


# --- the pass: `start-next` on a fake runtime -----------------------------------------

#: #520's Claude session, the one set aside.
SESSION_520 = "55555555-6666-4777-8888-999999999999"


@pytest.fixture
def transcripts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Claude Code's log of #520's worktree: one session."""
    config = tmp_path / "claude"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    folder = project_dir(config / "projects", tmp_path / "wt" / "520")
    folder.mkdir(parents=True)
    (folder / f"{SESSION_520}.jsonl").write_text("{}\n")
    return config


def windows(fake: FakeRunner, specs: Collection[int]) -> None:
    """These workers' windows only: #501 working, #510 and #520 at rest."""
    listing = "".join(f"worker-{n}\tclaude\t1790413000\tclaude\n" for n in specs)
    fake.answer(*LIST_WINDOWS, stdout=listing)


def three_for_two(tmp_path: Path) -> Shop:
    """03/12, 17:12: three chantiers in dev — #501, #510, then #520, the most
    recent — and `max_workers` lowered from 3 to 2; #565 waits in the queue."""
    fake, env, out, err = shop(tmp_path)
    windows(fake, (501, 510, 520))
    fake.answer(
        *TMUX, "capture-pane", "-p", "-t", target("worker-520"),
        stdout=fixture("pane-claude-idle.txt"),
    )  # fmt: skip
    env.settings.state_file.write_text("max_workers: 2\n")
    in_order(env, {501: 1, 510: 2, 520: 3})
    return fake, env, out, err


def test_a_lowered_limit_sets_the_most_recent_aside_then_resumes_it_first(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, out, err = three_for_two(tmp_path)

    assert run(env, ["start-next"]) == EXIT_OK, said(out, err)
    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-520"))
    assert not fake.ran(*TMUX, "kill-window", "-t", target("worker-510"))
    assert "#520 set aside: sessions 3/2, the limit lowered" in out.getvalue()
    [record] = order.set_aside_records(env.settings).values()
    assert (record.spec, record.session, record.for_spec) == (520, SESSION_520, None)
    assert record.why == "sessions 3/2, the limit lowered"
    assert opened(fake) == [] and launched == []

    # the next pass, under the limit again: nothing more
    windows(fake, (501, 510))
    fake.calls.clear()
    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert not fake.ran(*TMUX, "kill-window") and opened(fake) == []
    assert launched == []

    # #510 parked in CI: a session frees, #520 takes it before #565
    windows(fake, (501,))
    in_ci(fake, env, {510: 710})
    assert run(env, ["start-next"]) == EXIT_OK, said(out, err)
    [argv] = opened(fake)
    assert window_of(argv) == "worker-520" and f"--resume {SESSION_520}" in argv[-1]
    assert launched == []


def test_its_history_says_why_it_stopped(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    _, env, out, err = three_for_two(tmp_path)
    assert run(env, ["start-next"]) == EXIT_OK, said(out, err)
    [record] = order.set_aside_records(env.settings).values()
    facts = Facts(worker=WorkerState.STOPPED, set_aside_for=0, set_aside_why=record.why)
    assert derive(facts).reason == "set aside: sessions 3/2, the limit lowered"
    assert derive(replace(facts, set_aside_why=None)).reason == "set aside by hand"


def test_the_most_recent_still_working_is_set_aside_after_the_wait(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """#520 at work: the first pass notes the moment, and waits; once
    `PREEMPT_WAIT` has passed, its step is over at most — it goes."""
    fake, env, out, err = three_for_two(tmp_path)
    fake.answer(
        *TMUX, "capture-pane", "-p", "-t", target("worker-520"),
        stdout=fixture("pane-claude-working.txt"),
    )  # fmt: skip
    in_order(env, {510: 3, 520: 2})  # #510 the most recent, at rest
    in_state_since(env, 510, int(env.now()) - 60, "development")  # resumed: kept

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert not fake.ran(*TMUX, "kill-window")
    assert order.set_aside_records(env.settings) == {}

    env.sleep(order.PREEMPT_WAIT)
    assert run(env, ["start-next"]) == EXIT_OK, said(out, err)
    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-520"))
    assert not fake.ran(*TMUX, "kill-window", "-t", target("worker-510"))


@pytest.mark.parametrize("dev", [(501, 510, 520), (510, 520), (520,)])
def test_a_limit_not_lowered_never_sets_anything_aside(
    tmp_path: Path,
    transcripts: Path,
    launched: list[tuple[int, str, str]],
    dev: tuple[int, ...],
) -> None:
    """The counter-proof: at or under a limit of 3, the most recent at rest."""
    fake, env, out, err = three_for_two(tmp_path)
    env.settings.state_file.write_text("max_workers: 3\n")
    windows(fake, dev)
    for gone in {501, 510, 520} - set(dev):
        order.leave(env.settings, gone)  # not in flight

    run(env, ["start-next"])
    assert not fake.ran(*TMUX, "kill-window")
    assert order.set_aside_records(env.settings) == {}
    assert "the limit lowered" not in said(out, err)


def test_a_refusal_is_said_and_the_next_one_is_set_aside(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """#520 has no Claude session to resume: it keeps its window, #510 goes."""
    fake, env, out, err = three_for_two(tmp_path)
    (transcripts / "projects").rename(tmp_path / "elsewhere")
    folder = project_dir(transcripts / "projects", tmp_path / "wt" / "510")
    folder.mkdir(parents=True)
    (folder / f"{SESSION_520}.jsonl").write_text("{}\n")

    assert run(env, ["start-next"]) == EXIT_OK, said(out, err)
    assert "#520 NOT set aside: no Claude session found" in out.getvalue()
    assert not fake.ran(*TMUX, "kill-window", "-t", target("worker-520"))
    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-510"))
    assert "#510 set aside: sessions 3/2, the limit lowered" in out.getvalue()


def test_the_wait_is_forgotten_once_the_machine_is_back_at_its_limit(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Above, then at its limit, then above again: the wait starts again —
    #520 at work is not cut at once."""
    fake, env, out, err = three_for_two(tmp_path)
    fake.answer(
        *TMUX, "capture-pane", "-p", "-t", target("worker-520"),
        stdout=fixture("pane-claude-working.txt"),
    )  # fmt: skip
    in_state_since(env, 510, int(env.now()) - 60, "development")  # kept
    assert run(env, ["start-next"]) == EXIT_REFUSED  # above: the moment noted
    env.sleep(order.PREEMPT_WAIT)
    env.settings.state_file.write_text("max_workers: 3\n")
    run(env, ["start-next"])  # at its limit: forgotten
    env.settings.state_file.write_text("max_workers: 2\n")

    assert run(env, ["start-next"]) == EXIT_REFUSED, said(out, err)
    assert not fake.ran(*TMUX, "kill-window")


# --- the machine: two projects ------------------------------------------------------


def two_projects_one_session_too_many(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[FakeRunner, Env, Settings]:
    """`repo#510` (entered 2nd) and `other#12` (entered 5th), both at rest,
    for one session; no red."""
    from tests.tracerworks.test_machine_pass import other_at_rest_entered_5th

    fake, env, other = other_at_rest_entered_5th(tmp_path, monkeypatch)
    parking.forget(env.settings, 520)
    folder = project_dir(tmp_path / "claude" / "projects", tmp_path / "wt" / "510")
    folder.mkdir(parents=True)
    (folder / f"{SESSION_520}.jsonl").write_text("{}\n")
    env.settings.state_file.write_text("max_workers: 1\n")
    return fake, env, other


def test_on_two_projects_the_machine_s_most_recent_goes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    launched: list[tuple[int, str, str]],
) -> None:
    fake, env, other = two_projects_one_session_too_many(tmp_path, monkeypatch)

    assert run(env, ["start-next"]) == EXIT_OK, "\n".join(journal(env))
    assert fake.ran(*TMUX, "kill-window", "-t", "=gadgets:=worker-12")
    assert not fake.ran(*TMUX, "kill-window", "-t", target("worker-510"))
    assert "[other] #12 set aside: sessions 2/1, the limit lowered" in journal(env)
    assert 12 in order.set_aside_records(other)


def test_a_pass_for_one_project_sets_aside_only_its_own(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    launched: list[tuple[int, str, str]],
) -> None:
    """`start-next --project repo`: `other#12` is not its to close."""
    fake, env, other = two_projects_one_session_too_many(tmp_path, monkeypatch)

    assert run(env, ["start-next", "--project", "repo"]) == EXIT_OK, "\n".join(
        journal(env)
    )
    assert not fake.ran(*TMUX, "kill-window", "-t", "=gadgets:=worker-12")
    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-510"))
    assert order.set_aside_records(other) == {}
