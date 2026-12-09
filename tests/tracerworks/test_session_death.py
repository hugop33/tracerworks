"""A worker's session that died in development keeps its place and is
resumed once (spec tracerworks-dev#24).

23/11 (#23): a worker's Claude session killed by the kernel at its scope's
ceiling read « parked (stopped) », as after an operator's `stop`: out of the
order, never resumed, no one told — 1 h 12 with a commit never pushed.

The world of `test_order`: worktrees #501, #510, #520, #540 and #550, only
the windows a test opens. A chantier whose session died has its entry in the
order, its worktree, and neither a window, nor a `parked` row, nor a
`set_aside` one; `stop` takes its entry away.
"""

from __future__ import annotations

import dataclasses
import io
import os
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tests.tracerworks.fakes import TMUX, FakeRunner
from tests.tracerworks.test_clean import RED, answer_state
from tests.tracerworks.test_order import (
    SESSION,
    in_order,
    line_of,
    open_windows,
    shop,
    status_json,
    status_lines,
)
from tests.tracerworks.test_start_stop import issue_answer
from tracerworks import alerts, order, parking, session_death, store
from tracerworks.cli import EXIT_OK, EXIT_REFUSED, Env, run
from tracerworks.git import Worktree
from tracerworks.observe import Worker, WorkerState
from tracerworks.order import Role
from tracerworks.runtime.tmux import Window
from tracerworks.usage import project_dir

Shop = tuple[FakeRunner, Env, io.StringIO, io.StringIO]

#: Each worktree's last Claude session: the one its death leaves behind.
SESSIONS = {
    501: "11111111-2222-4333-8444-555555555555",
    510: "22222222-3333-4444-8555-666666666666",
    520: "33333333-4444-4555-8666-777777777777",
}
#: The last word of #501's session: its time of death.
LAST_WORD = 1_790_413_000


@pytest.fixture
def transcripts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Claude Code's logs: one session per worktree, its last word at
    `LAST_WORD` (#501), a minute later for each next one."""
    config = tmp_path / "claude"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    for i, (spec, session) in enumerate(SESSIONS.items()):
        folder = project_dir(config / "projects", tmp_path / "wt" / str(spec))
        folder.mkdir(parents=True)
        log = folder / f"{session}.jsonl"
        log.write_text("{}\n")
        os.utime(log, (LAST_WORD + 60 * i, LAST_WORD + 60 * i))
    return config


def git_of(fake: FakeRunner, tmp_path: Path, spec: int, **said: str | None) -> None:
    """What git says of the worktree: its commits not pushed (`unpushed`;
    None: no upstream, `never` the branch's commits) and `git status --short`."""
    path = str(tmp_path / "wt" / str(spec))
    unpushed = said.get("unpushed", "")
    log = ("git", "-C", path, "log", "--oneline", "@{upstream}..")
    if unpushed is None:
        fake.answer(*log, returncode=128, stdout="fatal: no upstream configured")
    else:
        fake.answer(*log, stdout=unpushed)
    fake.answer(
        "git", "-C", path, "log", "--oneline", "origin/main..HEAD",
        stdout=said.get("never") or "",
    )  # fmt: skip
    fake.answer("git", "-C", path, "status", "--short", stdout=said.get("dirty") or "")


def died(tmp_path: Path, specs: tuple[int, ...] = (501,)) -> Shop:
    """These chantiers in the order, their sessions gone; the queue's #565
    ready to start."""
    fake, env, out, err = shop(tmp_path)
    in_order(env, {spec: 10 + i for i, spec in enumerate(specs)})
    for spec in specs:
        issue_answer(fake, spec, f"Spec {spec}")
        git_of(fake, tmp_path, spec)
    return fake, env, out, err


def opened(fake: FakeRunner) -> list[tuple[str, ...]]:
    return [c.argv for c in fake.ran(*TMUX, "new-window")]


def window_of(argv: tuple[str, ...]) -> str:
    return argv[argv.index("-n") + 1]


def reason_of(tmp_path: Path, spec: int) -> str:
    return (tmp_path / "wt" / ".primers" / f"{spec}-resume.md").read_text()


def deaths(env: Env, spec: int = 501) -> list[session_death.Death]:
    return session_death.deaths(env.settings).get(spec, [])


def at(when: int) -> str:
    return datetime.fromtimestamp(when).strftime("%d/%m à %Hh%M")


# --- the rule alone -----------------------------------------------------------------


def worker(spec: int, window: bool = False, worktree: bool = True) -> Worker:
    opened = Window(f"worker-{spec}", "claude", 0, "claude") if window else None
    state = WorkerState.WORKING if window else WorkerState.STOPPED
    tree = Worktree(spec, Path(f"/wt/{spec}"), f"agent/{spec}") if worktree else None
    return Worker(spec, state, "claude", opened, tree, None, None)


def test_a_chantier_with_its_entry_and_no_window_nor_row_lost_its_session() -> None:
    """Its entry says no one stopped it; a row says why it has no window."""
    found = order.roles(
        [worker(1, window=True), worker(2), worker(3), worker(4), worker(5),
         worker(6, worktree=False)],
        parked={3},
        aside={4},
        entered={1: 1, 2: 2, 3: 3, 4: 4, 6: 6},
    )  # fmt: skip
    assert found == {
        1: Role.DEVELOPMENT,
        2: Role.SESSION_ENDED,
        3: Role.CI,
        4: Role.SET_ASIDE,
    }, "#5 has no entry: stopped; #6 no worktree: nothing to resume"


def test_a_session_ended_counts_in_flight_and_holds_no_session() -> None:
    f = order.Factory(
        {1: Role.SESSION_ENDED, 2: Role.DEVELOPMENT}, {1: 1, 2: 2}, {}, 2, 2
    )
    assert (f.in_flight, f.sessions_free, f.ended) == (2, 1, [1])
    assert f.why_full() == "2 in flight, the limit is 2 — waits for a place"


# --- what status says ---------------------------------------------------------------


def test_status_says_session_ended_where_a_stop_says_stopped(tmp_path: Path) -> None:
    _, env, out, _ = died(tmp_path)

    lines = status_lines(env, out)
    assert line_of(lines, 501).endswith(" — 1st in the order")
    assert "parked (session ended, resumed at the next free session)" in line_of(
        lines, 501
    )
    assert "parked (stopped)" in line_of(lines, 510), "no entry: stopped"
    assert "1st #501 parked (session ended, resumed at the next free session)" in lines

    report = status_json(env, out)
    [w] = [w for w in report["workers"] if w["spec"] == 501]
    assert (w["rank"], w["role"], w["phase"]) == (1, "session_ended", "parked")
    assert report["in_flight"] == 1


# --- start-next ---------------------------------------------------------------------


def test_a_session_ended_is_resumed_once_before_anything_new(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, out, err = died(tmp_path)
    order.wait_for_place(env.settings, 600, 1)  # a spec waiting for a place
    issue_answer(fake, 600, "Console")

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    [argv] = opened(fake)
    assert window_of(argv) == "worker-501" and f"--resume {SESSIONS[501]}" in argv[-1]
    assert launched == []
    said = out.getvalue()
    assert f"#501: its session ended ({at(LAST_WORD)[:5]}" in said
    assert "#501: a session free — worker-501 resumed after its session ended" in said
    [death] = deaths(env)
    assert (death.died_at, death.resumed_at) == (LAST_WORD, int(env.now()))

    open_windows(fake, [501])
    out.truncate(0)
    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    assert [n for n, _, _ in launched] == [600], "resumed: the next goes"
    assert len(opened(fake)) == 1, "once"


def test_its_resume_says_when_why_and_what_is_not_pushed(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """23/11 (#23): three OOM kills in its scope, the last one a minute
    after its last word; a commit never pushed."""
    fake, env, _, err = died(tmp_path)
    git_of(
        fake, tmp_path, 501, unpushed=None, never="abc1234 tests: the box\n",
        dirty=" M app/box.py\n?? notes.md\n",
    )  # fmt: skip
    scope = f"{env.settings.conventions.unit_name(501)}-1790400000.scope"
    with closing(store.connect(env.settings.history_db)) as db:
        for when, unit in (
            (LAST_WORD - 3600, scope),  # too old: not this death's
            (LAST_WORD + 62, scope),
            (LAST_WORD + 30, "tracerworks-worker-510-1.scope"),  # another's
        ):
            db.execute(
                "INSERT INTO oom_kill (at, unit, project) VALUES (?, ?, ?)",
                (when, unit, env.settings.github_repo),
            )

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    reason = reason_of(tmp_path, 501)
    assert at(LAST_WORD) in reason
    assert "oom_kill" in reason and scope in reason
    assert "une seule série de tests à la fois" in reason
    assert (
        "branche jamais poussée" in reason.lower()
        and "abc1234 tests: the box" in reason
    )
    assert "M app/box.py" in reason and "?? notes.md" in reason
    assert "pousse d'abord" in reason.lower()
    [death] = deaths(env)
    assert death.cause == scope


def test_without_an_oom_kill_its_cause_is_unknown(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, _, err = died(tmp_path)
    git_of(fake, tmp_path, 501, unpushed="def5678 wip\n")

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    reason = reason_of(tmp_path, 501)
    assert "cause inconnue" in reason.lower() and "une seule série" not in reason
    assert "def5678 wip" in reason and "jamais poussée" not in reason
    assert "aucun fichier non commité" in reason.lower()


def test_its_death_and_its_resume_are_in_its_history(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    _, env, out, err = died(tmp_path)

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    out.truncate(0)
    out.seek(0)
    assert run(env, ["history", "501"]) == EXIT_OK
    lines = out.getvalue().splitlines()
    assert any("session ended — cause unknown" in line for line in lines), lines
    assert any(
        "resumed after its session ended — cause unknown" in line for line in lines
    ), lines


def test_a_red_goes_before_a_session_ended(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """#501 better ranked, #520's PR red: the red first."""
    fake, env, _, err = died(tmp_path)
    parking.park(env.settings, 520, SESSION, 720, 0)
    answer_state(fake, 720, RED)
    in_order(env, {520: 20})

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    assert [window_of(a) for a in opened(fake)] == ["worker-520"]
    [death] = deaths(env)
    assert death.resumed_at is None, "its death is recorded, its resume waits"


def test_a_session_ended_waits_for_a_free_session_and_starts_nothing(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, out, _ = died(tmp_path)
    open_windows(fake, [510])
    env.settings.state_file.write_text("max_workers: 1\n")
    in_order(env, {510: 30})

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert opened(fake) == [] and launched == []
    assert "#501 session ended — waits: 1/1 sessions busy: #510 (2nd)" in out.getvalue()


def test_a_session_ended_waits_for_the_quota_like_a_set_aside_one(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, _, err = died(tmp_path)
    env.settings.state_file.write_text("claude:\n  weekly_used: 95\n")

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert "#501 session ended, a session free — waits" in err.getvalue()
    assert opened(fake) == [] and launched == []


def test_a_stopped_chantier_is_never_resumed(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, _, err = died(tmp_path)
    open_windows(fake, [501])

    assert run(env, ["stop", "501", "--force"]) == EXIT_OK, err.getvalue()
    open_windows(fake, [])
    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    assert opened(fake) == [] and [n for n, _, _ in launched] == [565]
    assert deaths(env) == []


def test_a_closed_spec_is_not_resumed(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, out, _ = died(tmp_path)
    issue_answer(fake, 501, "Spec 501", state="CLOSED")

    run(env, ["start-next"])
    assert opened(fake) == []
    assert "#501 session ended — not resumed: its spec is closed" in out.getvalue()


def test_after_a_reboot_each_is_resumed_in_turn_never_over_the_sessions(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Every window lost: one resume per pass, the best ranked first."""
    fake, env, out, err = died(tmp_path, specs=(510, 501, 520))

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    open_windows(fake, [510])
    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    open_windows(fake, [510, 501])
    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert [window_of(a) for a in opened(fake)] == ["worker-510", "worker-501"]
    assert "#520 session ended — waits: 2/2 sessions busy" in out.getvalue()
    assert launched == []
    assert [d.resumed_at is None for d in deaths(env, 520)] == [True]


# --- dead twice (#26) ---------------------------------------------------------------

MIN = 60


def at_time(env: Env, when: float) -> Env:
    """The same world, its clock at `when`."""
    return dataclasses.replace(env, now=lambda: when)


def died_twice(tmp_path: Path, after: int) -> tuple[FakeRunner, Env, io.StringIO, int]:
    """#501 resumed once at T0, then its session dead again `after` seconds
    later — no word written since its resume."""
    fake, env, out, err = died(tmp_path)
    resumed = int(env.now())
    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    later = at_time(env, resumed + after)
    run(later, ["start-next"])
    return fake, later, out, resumed


def twice_alerts(env: Env, outbox: list[str]) -> list[str]:
    now = env.now()
    with closing(store.connect(env.settings.history_db)) as db:
        twice = session_death.twice_in(db, env.settings.github_repo, env.settings.waits)
        alarming, known = alerts.conditions(
            db, env.settings.github_repo, "main", "ci.yml", now, operator="Sam",
            human_label="needs-human", blocked={}, twice=twice,
        )  # fmt: skip
        alerts.step(db, alarming, known, now)
        return alerts.send_pending(db, now, outbox.append)


def test_a_second_death_within_2_h_of_its_resume_is_not_resumed(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, out, resumed = died_twice(tmp_path, after=30 * MIN)

    assert [window_of(a) for a in opened(fake)] == ["worker-501"], "once"
    assert (
        "#501: its session ended again (cause unknown), 30 min after its resume"
        " — not resumed: `tracerworks start 501` resumes it" in out.getvalue()
    )
    assert [n for n, _, _ in launched] == [565], "it holds no session"
    first, second = deaths(env)
    assert (first.resumed_at, second.died_at) == (resumed, resumed + 30 * MIN)
    assert second.resumed_at is None

    lines = status_lines(env, out)
    assert "parked (session ended twice, not resumed" in line_of(lines, 501)
    assert line_of(lines, 501).endswith(" — 1st in the order"), "it keeps its place"

    run(at_time(env, resumed + 40 * MIN), ["start-next"])
    assert len(opened(fake)) == 1, "never by itself"


def test_a_death_past_2_h_after_its_resume_counts_as_a_first(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, _, _ = died_twice(tmp_path, after=3 * 60 * MIN)

    assert [window_of(a) for a in opened(fake)] == ["worker-501", "worker-501"]
    assert [d.resumed_at is not None for d in deaths(env)] == [True, True]


def test_dead_twice_alerts_once_and_start_resumes_it_from_zero(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    _, env, _, resumed = died_twice(tmp_path, after=30 * MIN)
    outbox: list[str] = []

    [told] = twice_alerts(env, outbox)
    first = datetime.fromtimestamp(LAST_WORD, UTC).strftime("%d/%m %H:%M")
    again = datetime.fromtimestamp(resumed + 30 * MIN, UTC).strftime("%H:%M")
    assert told.startswith("🔴 #501: its worker's session died twice")
    assert first in told and again in told and "cause unknown" in told
    assert "tracerworks start 501" in told and env.settings.github_repo in told
    assert twice_alerts(env, outbox) == [], "once"

    assert run(env, ["start", "501"]) == EXIT_OK
    assert [n for n, _, _ in launched][-1] == 501
    assert deaths(env) == [], "its count back to zero"
    [resolved] = twice_alerts(env, outbox)
    assert resolved.startswith("✅ resolved: #501: its worker's session died twice")


def test_a_chantier_dead_twice_then_stopped_closes_its_alert(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Its end — stopped or cleaned, out of the order — ends the episode."""
    _, env, _, _ = died_twice(tmp_path, after=30 * MIN)
    outbox: list[str] = []
    assert len(twice_alerts(env, outbox)) == 1

    order.leave(env.settings, 501)
    [resolved] = twice_alerts(env, outbox)
    assert resolved.startswith("✅ resolved:")


# --- the rules of a death, alone ----------------------------------------------------


def death(died_at: int, resumed_at: int | None = None) -> session_death.Death:
    return session_death.Death(501, died_at, resumed_at, None)


@pytest.mark.parametrize(
    ("history", "twice"),
    [
        ([death(0, 100), death(100 + 120 * MIN)], True),  # 2 h after: still
        ([death(0, 100), death(101 + 120 * MIN)], False),  # past: a first
        ([death(0)], False),  # one death
        ([death(0, 100), death(200, 300)], False),  # resumed: none pending
    ],
)
def test_a_second_death_is_twice_within_the_delay_of_its_resume(
    tmp_path: Path, history: list[session_death.Death], twice: bool
) -> None:
    _, env, _, _ = shop(tmp_path)
    before = session_death.resumed_just_before(history, env.settings.waits)
    assert (before is not None) is twice


def test_its_time_is_its_last_word_never_before_its_last_resume(
    tmp_path: Path, transcripts: Path
) -> None:
    worktree = tmp_path / "wt" / "501"
    now = LAST_WORD + 3600
    assert (
        session_death.time_of_death(transcripts / "projects", worktree, [], now)
        == LAST_WORD
    )
    resumed = [death(LAST_WORD - 60, LAST_WORD + 1)]
    assert (
        session_death.time_of_death(transcripts / "projects", worktree, resumed, now)
        == now
    ), "the resumed session died before a word: when seen"
    assert (
        session_death.time_of_death(
            transcripts / "projects", tmp_path / "wt" / "999", [], now
        )
        == now
    ), "no log: when seen"


def test_its_cause_is_an_oom_kill_of_its_scope_never_one_after_its_death(
    tmp_path: Path,
) -> None:
    _, env, _, _ = shop(tmp_path)
    unit = f"{env.settings.conventions.unit_name(501)}-1.scope"
    with closing(store.connect(env.settings.history_db)) as db:
        db.execute(
            "INSERT INTO oom_kill (at, unit, project) VALUES (?, ?, 'owner/repo')",
            (LAST_WORD + 5 * MIN, unit),
        )
    cause = session_death.cause_of(env.settings, 501, LAST_WORD, LAST_WORD + 3600)
    assert cause is None, "5 min after its last word: not what killed it"
    later = LAST_WORD + 5 * MIN
    assert session_death.cause_of(env.settings, 501, later, later + 60) == unit


def test_a_worktree_git_cannot_read_says_so_in_its_resume() -> None:
    unread = session_death.Unsaved(None, False, None)
    text = session_death.resume_text(death(LAST_WORD), unread, 10, "origin/main")
    assert text.count("illisibles") == 2 and "Cause inconnue" in text


def test_a_resume_that_fails_leaves_its_death_waiting(
    tmp_path: Path,
    transcripts: Path,
    launched: list[tuple[int, str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Recorded before the session opens, undone if it does not: never two
    resumes for one death, never a death lost."""
    from tracerworks.process import CommandError
    from tracerworks.runtime.tmux_worktree import TmuxWorktreeRuntime

    def refused(*args: object) -> None:
        raise CommandError("tmux: no server")

    monkeypatch.setattr(TmuxWorktreeRuntime, "resume", refused)
    _, env, _, err = died(tmp_path)

    run(env, ["start-next"])
    assert "#501: parked worker NOT resumed: tmux: no server" in err.getvalue()
    [waiting] = deaths(env)
    assert waiting.resumed_at is None
