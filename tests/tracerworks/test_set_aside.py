"""A red CI is resumed before anything new; with every session busy it
preempts the most recent chantier in dev ranked after it (#1263, #1823).

The world of `test_order`: #520, first in the order, parked on its PR #720;
#510 then #501 in development (#501 has a Claude session of its worktree),
every session busy. When #720 goes red, #501's session is closed, its id
kept, and #520's session reopened — even with the machine short of memory,
since one session replaces another. The quota still says.
"""

from __future__ import annotations

import dataclasses
import io
import json
from contextlib import closing
from pathlib import Path

import pytest

from tests.tracerworks.fakes import FIXTURES, TMUX, FakeRunner, fixture, target
from tests.tracerworks.test_background import job_in_scope
from tests.tracerworks.test_chains import closing_refs
from tests.tracerworks.test_clean import (
    GREEN,
    RED,
    answer_state,
    clean_world,
    cleaned,
    waiting_501,
)
from tests.tracerworks.test_order import (
    SESSION,
    in_order,
    in_state_since,
    line_of,
    shop,
    status_lines,
)
from tests.tracerworks.test_parking import shells
from tests.tracerworks.test_start_next import gh_issue
from tests.tracerworks.test_start_stop import make_env
from tracerworks import chains, order, parking, store
from tracerworks.cli import EXIT_BROKEN, EXIT_OK, EXIT_REFUSED, Env, run
from tracerworks.usage import project_dir

#: The session of #501's worktree, the one set aside.
DEV_SESSION = "11111111-2222-4333-8444-555555555555"
#: What a resume says of a job in the background (spec tracerworks-dev#101).
JOB_STOPPED = (
    "Un job lancé en arrière-plan avant la fermeture s'est arrêté avec elle, et sa"
    " notification ne viendra pas : relis sa sortie, et relance-le sous un"
    " `timeout` s'il le faut."
)
#: The session of #510's worktree, when a test gives it one.
OTHER_SESSION = "33333333-4444-4555-8666-777777777777"

Shop = tuple[FakeRunner, Env, io.StringIO, io.StringIO]


@pytest.fixture
def transcripts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Claude Code's log of #501's worktree: one session."""
    config = tmp_path / "claude"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    folder = project_dir(config / "projects", tmp_path / "wt" / "501")
    folder.mkdir(parents=True)
    (folder / f"{DEV_SESSION}.jsonl").write_text("{}\n")
    return config


def tight(fake: FakeRunner, env: Env) -> Env:
    """2,2 Go free while the runner runs a CI: no new session may start."""
    fake.answer(
        "gh", "api", "repos/owner/repo/actions/runners", stdout=fixture("runners.json")
    )
    settings = dataclasses.replace(env.settings, meminfo=FIXTURES / "meminfo.txt")
    return dataclasses.replace(env, settings=settings)


def red_first(tmp_path: Path, windows: tuple[int, ...] = (501, 510)) -> Shop:
    """Every session busy, #520's PR red for long, the machine short of memory."""
    fake, env, out, err = shop(tmp_path, windows=windows)
    env = tight(fake, env)
    parking.park(env.settings, 520, SESSION, 720, 0)
    answer_state(fake, 720, RED)
    in_order(env, {520: 1, 510: 2, 501: 3})
    in_state_since(env, 520, 0)  # its red waited past a step: a safe point
    return fake, env, out, err


def opened(fake: FakeRunner) -> list[tuple[str, ...]]:
    return [c.argv for c in fake.ran(*TMUX, "new-window")]


def window_of(argv: tuple[str, ...]) -> str:
    return argv[argv.index("-n") + 1]


# --- a red with every session busy -------------------------------------------------


def test_a_red_sets_aside_the_most_recent_in_development_and_is_resumed(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """12/10: #1252 red waited an hour behind « 2 workers already running »,
    then « < 3500 MB, runner busy ». It replaces a session: neither stops it."""
    fake, env, out, err = red_first(tmp_path)

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()

    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))
    [argv] = opened(fake)
    assert window_of(argv) == "worker-520" and f"--resume {SESSION}" in argv[-1]
    said = out.getvalue()
    assert "#501 set aside (session 11111111) for #520's red, better ranked" in said
    assert "#520: PR #720 needs its worker — worker-520 resumed" in said
    assert said.index("#501 set aside") < said.index("#520: PR #720")
    assert launched == []
    [record] = order.set_aside_records(env.settings).values()
    assert (record.spec, record.session, record.for_spec) == (501, DEV_SESSION, 520)
    assert not fake.ran(*TMUX, "kill-window", "-t", target("worker-510"))


def test_a_red_refused_by_the_quota_sets_nothing_aside(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, _, err = red_first(tmp_path)
    env.settings.state_file.write_text("claude:\n  weekly_used: 95\n")

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert "cap reached" in err.getvalue()
    assert not fake.ran(*TMUX, "kill-window") and opened(fake) == []
    assert order.set_aside_records(env.settings) == {}


def test_a_red_with_a_free_session_passes_the_memory_guard(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """It adds a session: the memory guard says — and the red still goes first."""
    fake, env, _, err = shop(tmp_path, windows=[501])
    env = tight(fake, env)
    parking.park(env.settings, 520, SESSION, 720, 0)
    answer_state(fake, 720, RED)
    in_order(env, {520: 1, 501: 2})

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert (
        "#520: PR #720 needs its worker — waits, before any new spec:"
        " available memory 2252 MB < threshold 3500 MB" in err.getvalue()
    )
    assert opened(fake) == [] and launched == []
    assert not fake.ran("gh", "issue", "list")


def test_a_red_never_preempts_a_chantier_resumed_less_than_20_min_ago(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """No back and forth (#1823): #501 and #510 just came back in dev."""
    fake, env, out, _ = red_first(tmp_path)
    in_state_since(env, 501, int(env.now()) - 60, "development")
    in_state_since(env, 510, int(env.now()) - 60, "development")

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert (
        "#520: PR #720 needs its worker — waits: #510 (2nd) · #501 (3rd), none"
        " ranked after it at a safe point yet" in out.getvalue()
    )
    assert not fake.ran(*TMUX, "kill-window") and opened(fake) == []


def test_a_red_whose_chantier_in_development_has_no_session_waits_said(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """No transcript for #501's worktree: closing it would lose it."""
    fake, env, out, _ = red_first(tmp_path)

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert (
        "#501 NOT set aside: no Claude session found for its worktree"
        " — #520's red waits" in out.getvalue()
    )
    assert not fake.ran(*TMUX, "kill-window") and opened(fake) == []
    assert order.set_aside_records(env.settings) == {}


# --- a job in the background holds its session (spec tracerworks-dev#101) ------------


def resting_on_its_job(tmp_path: Path, minutes: float | None) -> Shop:
    """01/12, 20:38: #501, the most recent in development, at rest waiting on
    its replay (`minutes`, or none), holds the one session #520's red needs."""
    fake, env, out, err = red_first(tmp_path, windows=(501,))
    env.settings.state_file.write_text("max_workers: 1\n")
    fake.answer(
        *TMUX, "capture-pane", "-p", "-t", target("worker-501"),
        stdout=fixture("pane-claude-idle.txt"),
    )  # fmt: skip
    if minutes is not None:
        job_in_scope(env.settings.proc, env.settings.conventions, 501, minutes)
    return fake, env, out, err


def test_a_red_never_closes_a_session_whose_worker_waits_on_its_job(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """01/12: #2881's red set #2903 aside, its 2nd replay of 4 killed (#97)."""
    fake, env, out, _ = resting_on_its_job(tmp_path, minutes=12)

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert not fake.ran(*TMUX, "kill-window") and opened(fake) == []
    assert order.set_aside_records(env.settings) == {}
    said = out.getvalue()
    assert "#520: PR #720 needs its worker — waits:" in said
    assert (
        "#520's red waits: #501 waits on its background job"
        " (12 min, past 60 min it goes)" in said
    )


@pytest.mark.parametrize("minutes", [61, None], ids=["past the cap", "no job"])
def test_past_the_cap_or_without_a_job_a_red_sets_aside_as_before(
    tmp_path: Path,
    transcripts: Path,
    launched: list[tuple[int, str, str]],
    minutes: float | None,
) -> None:
    fake, env, out, err = resting_on_its_job(tmp_path, minutes=minutes)

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))
    said = out.getvalue()
    assert "#501 set aside (session 11111111) for #520's red, better ranked" in said
    assert ("#501: its background job runs for 61 min, past 60 min" in said) is (
        minutes is not None
    )


def test_without_a_scope_a_shell_in_its_footer_holds_it_too(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """No scope (a Mac): the pane's « 1 shell » says the job, as for parking."""
    fake, env, out, _ = resting_on_its_job(tmp_path, minutes=None)
    fake.answer(
        *TMUX, "capture-pane", "-p", "-t", target("worker-501"),
        stdout=shells(fixture("pane-claude-idle.txt")),
    )  # fmt: skip

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert not fake.ran(*TMUX, "kill-window")
    assert "#520's red waits: #501 has a shell still running" in out.getvalue()


def test_a_red_says_no_job_of_a_chantier_resumed_less_than_20_min_ago(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Its session is held by `HOLD` whatever its job: the job is not read."""
    fake, env, out, _ = resting_on_its_job(tmp_path, minutes=12)
    in_state_since(env, 501, int(env.now()) - 60, "development")

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert not fake.ran(*TMUX, "kill-window")
    assert "background job" not in out.getvalue()


def test_a_red_takes_another_safe_victim_rather_than_a_job(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """#501, the most recent, works with a job beside its step — past
    `PREEMPT_WAIT` it stays; #510, at rest without one, is set aside."""
    fake, env, out, err = red_first(tmp_path)
    job_in_scope(env.settings.proc, env.settings.conventions, 501, 12)
    folder = project_dir(transcripts / "projects", tmp_path / "wt" / "510")
    folder.mkdir(parents=True)
    (folder / f"{OTHER_SESSION}.jsonl").write_text("{}\n")

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-510"))
    assert not fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))
    [record] = order.set_aside_records(env.settings).values()
    assert (record.spec, record.session, record.for_spec) == (510, OTHER_SESSION, 520)
    assert "#520: PR #720 needs its worker — worker-520 resumed" in out.getvalue()


# --- the chantier set aside -----------------------------------------------------------


def set_aside_for_520(tmp_path: Path, windows: tuple[int, ...] = ()) -> Shop:
    """#501 set aside for #520, which is back in CI (green)."""
    fake, env, out, err = shop(tmp_path, windows=windows)
    parking.park(env.settings, 520, SESSION, 720, 0)
    answer_state(fake, 720, GREEN)
    order.set_aside(env.settings, 501, DEV_SESSION, 520, 1790413000)
    in_order(env, {520: 1, 501: 2})
    return fake, env, out, err


def test_a_set_aside_chantier_resumes_its_session_before_anything_new(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, out, err = set_aside_for_520(tmp_path)

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    [argv] = opened(fake)
    assert window_of(argv) == "worker-501" and f"--resume {DEV_SESSION}" in argv[-1]
    reason = (tmp_path / "wt" / ".primers" / "501-resume.md").read_text()
    assert "mise de côté" in reason and "#520" in reason
    assert "git status" in reason and "avant de continuer" in reason
    assert JOB_STOPPED in reason and "Rien n'a été perdu" not in reason
    assert "#501: a session free — worker-501 resumed" in out.getvalue()
    assert launched == []
    assert order.set_aside_records(env.settings) == {}


def test_a_chantier_set_aside_by_hand_is_told_its_background_job_stopped(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Spec tracerworks-dev#101: whoever closed the session, a job launched
    in the background died with it — its notification never comes."""
    _, env, _, err = set_aside_for_520(tmp_path)
    order.forget_set_aside(env.settings, 501)
    order.set_aside(env.settings, 501, DEV_SESSION, None, 1790413000)

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    reason = (tmp_path / "wt" / ".primers" / "501-resume.md").read_text()
    assert reason.startswith("Reprise de ta session") and "à la demande de" in reason
    assert "sont gardés ton worktree, ta branche, tes fichiers non commités" in reason
    assert JOB_STOPPED in reason and "Rien n'a été perdu" not in reason


def test_a_set_aside_chantier_waits_while_every_session_is_busy(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """#510 holds the one session: #501 waits, and nothing new starts."""
    fake, env, out, err = set_aside_for_520(tmp_path, windows=(510,))
    env.settings.state_file.write_text("max_workers: 1\n")
    in_order(env, {510: 3})

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert opened(fake) == [] and launched == []
    assert "#501 set aside — waits: 1/1 sessions busy: #510 (3rd)" in out.getvalue()
    assert "1/1 sessions busy" in err.getvalue()
    assert 501 in order.set_aside_records(env.settings)


def test_a_set_aside_chantier_with_a_window_is_never_resumed_again(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Never two sessions on one chantier: #501 was reopened by hand."""
    fake, env, out, _ = set_aside_for_520(tmp_path, windows=(501,))

    run(env, ["start-next"])
    assert [a for a in opened(fake) if window_of(a) == "worker-501"] == []
    assert "#501 has its window again: no longer set aside" in out.getvalue()
    assert order.set_aside_records(env.settings) == {}


# --- by hand, and what status says ---------------------------------------------


def test_set_aside_by_hand_closes_the_window_and_keeps_the_session(
    tmp_path: Path, transcripts: Path
) -> None:
    fake, env, out, err = shop(tmp_path, windows=[501])

    assert run(env, ["set-aside", "501"]) == EXIT_OK, err.getvalue()
    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))
    assert "#501 set aside (session 11111111) by Sam" in out.getvalue()
    [record] = order.set_aside_records(env.settings).values()
    assert (record.spec, record.session, record.for_spec) == (501, DEV_SESSION, None)


@pytest.mark.parametrize(
    ("spec", "said"),
    [
        # stopped: set aside after all only with its session (#2118)
        (520, "#520 NOT set aside: no Claude session found for its worktree"),
        (501, "#501 NOT set aside: no Claude session found for its worktree"),
    ],
)
def test_set_aside_by_hand_refuses_what_it_could_not_resume(
    tmp_path: Path, spec: int, said: str
) -> None:
    fake, env, _, err = shop(tmp_path, windows=[501])

    assert run(env, ["set-aside", str(spec)]) == EXIT_REFUSED
    assert said in err.getvalue()
    assert not fake.ran(*TMUX, "kill-window")


def test_status_says_set_aside(tmp_path: Path) -> None:
    _, env, out, _ = set_aside_for_520(tmp_path)

    lines = status_lines(env, out)
    assert line_of(lines, 501).endswith(" — 2nd in the order")
    assert "1st #520 light check (PR #720, its session closed)" in lines
    assert "2nd #501 parked (set aside for #520)" in lines

    out.truncate(0)
    out.seek(0)
    assert run(env, ["status", "--json"]) == EXIT_OK
    [w] = [w for w in json.loads(out.getvalue())["workers"] if w["spec"] == 501]
    assert (w["rank"], w["role"]) == (2, "set_aside")
    assert w["set_aside"] == {
        "session": DEV_SESSION,
        "for": 520,
        "set_aside_at": 1790413000,
        "ticket": None,  # set aside for a red: no ticket waits
        "blocker": None,
    }


def test_a_red_that_fails_to_reopen_after_a_set_aside_ends_the_pass(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """A session was closed for it: nothing else happens on this pass — not
    the chantier set aside reopened at once, nor a second red."""
    fake, env, _, err = red_first(tmp_path)
    # #540 has its red too, ranked last (#510's session is known)
    folder = project_dir(transcripts / "projects", tmp_path / "wt" / "510")
    folder.mkdir(parents=True)
    (folder / f"{SESSION}.jsonl").write_text("{}\n")
    parking.park(env.settings, 540, SESSION, 740, 0)
    answer_state(fake, 740, RED)
    in_order(env, {540: 4})
    fake.answer(*TMUX, "new-window", prefix=True, returncode=1, stdout="no server")

    assert run(env, ["start-next"]) == EXIT_BROKEN  # a session closed for nothing
    assert "#520: parked worker NOT resumed" in err.getvalue()
    assert 501 in order.set_aside_records(env.settings)
    assert len(opened(fake)) == 1 and launched == []
    assert not fake.ran(*TMUX, "kill-window", "-t", target("worker-510"))


def test_a_set_aside_not_recorded_is_broken_and_gives_its_session(
    tmp_path: Path, transcripts: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its window is closed: without the record nothing resumes it — the
    exit says broken (3), and the session is given for a resume by hand."""
    import sqlite3

    _, env, _, err = shop(tmp_path, windows=[501])

    def broken(*_: object) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(order, "set_aside", broken)
    assert run(env, ["set-aside", "501"]) == EXIT_BROKEN
    assert f"claude --resume {DEV_SESSION}" in err.getvalue()


# --- rule 2 of spec tracerworks-dev#75: a chantier whose remaining work waits --------

SPEC_501 = gh_issue(501, "Spec — Console opérateur", "…")
SPEC_510 = gh_issue(510, "Spec — Classification", "…", ready=False)
TICKET_511 = gh_issue(511, "Classif 1/2", "Parent : #510")
#: #503 waits for #502 (its own, closed) and #511, a ticket of #510
WAITS_503 = gh_issue(503, "Console 2/3", "Parent : #501. Blocked by: #502, #511")
AFTER_504 = gh_issue(504, "Console 3/3", "Parent : #501. Blocked by: #503")
CLOSED_502 = {
    "number": 502, "title": "Console 1/3", "state": "closed",
    "body": "Parent : #501", "user": {"login": "operator-login"}, "labels": [],
    "assignees": [],
}  # fmt: skip


def open_list(fake: FakeRunner, *items: dict[str, object]) -> None:
    fake.answer("gh", "issue", "list", prefix=True, stdout=json.dumps(list(items)))


def resting_501(tmp_path: Path, *items: dict[str, object]) -> FakeRunner:
    """#501 at rest in its window, everything pushed, no pull request; the
    open issues `items`; #502 closed, a ticket of its own."""
    fake = clean_world(tmp_path)
    waiting_501(fake, tmp_path, pull=None)
    open_list(fake, *items)
    fake.answer(
        "gh", "api", "repos/owner/repo/issues/502", stdout=json.dumps(CLOSED_502)
    )
    return fake


def test_a_resting_worker_whose_tickets_all_wait_gives_its_session_back(
    tmp_path: Path, transcripts: Path
) -> None:
    """01/12: #2859 rested an hour holding its session, its ticket 2/6
    waiting for #2858 of #2857 — now set aside for #2857."""
    fake = resting_501(tmp_path, SPEC_501, WAITS_503, AFTER_504, SPEC_510, TICKET_511)
    code, env, out, err = cleaned(tmp_path, fake)

    assert code == EXIT_OK, err
    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))
    record = order.set_aside_records(env.settings)[501]
    assert (record.session, record.for_spec) == (DEV_SESSION, 510)
    assert (record.ticket, record.blocker) == (503, 511)
    assert (
        f"#501 set aside (session {DEV_SESSION[:8]}):"
        " #503 waits for #511 (#510) to merge" in out
    )


@pytest.mark.parametrize(("minutes", "kept"), [(12, True), (61, False)])
def test_a_resting_worker_waiting_on_its_job_keeps_its_session_until_the_cap(
    tmp_path: Path, transcripts: Path, minutes: float, kept: bool
) -> None:
    """Spec tracerworks-dev#101: its tickets all wait, but closing its
    session would kill its job — the next pass asks again."""
    fake = resting_501(tmp_path, SPEC_501, WAITS_503, AFTER_504, SPEC_510, TICKET_511)
    env, _, _ = make_env(fake, tmp_path)
    job_in_scope(env.settings.proc, env.settings.conventions, 501, minutes)
    code, env, out, err = cleaned(tmp_path, fake)

    assert code == EXIT_OK, err
    assert bool(fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))) is not kept
    assert (501 in order.set_aside_records(env.settings)) is not kept
    assert (
        "#501 kept — #503 waits for #511 (#510) to merge, but its worker waits on"
        " its background job (12 min, set aside past 60 min)" in out
    ) is kept
    assert ("#501: its background job runs for 61 min, past 60 min" in out) is not kept


def test_without_a_scope_a_shell_in_its_footer_keeps_a_waiting_worker(
    tmp_path: Path, transcripts: Path
) -> None:
    fake = resting_501(tmp_path, SPEC_501, WAITS_503, AFTER_504, SPEC_510, TICKET_511)
    fake.answer(
        *TMUX, "capture-pane", "-p", "-t", target("worker-501"),
        stdout=shells(fixture("pane-claude-idle.txt")),
    )  # fmt: skip
    code, env, out, err = cleaned(tmp_path, fake)

    assert code == EXIT_OK, err
    assert not fake.ran(*TMUX, "kill-window")
    assert order.set_aside_records(env.settings) == {}
    assert (
        "#501 kept — #503 waits for #511 (#510) to merge, but a shell is still"
        " running" in out
    )


def test_a_closed_ticket_of_a_chantier_not_merged_still_holds(
    tmp_path: Path, transcripts: Path
) -> None:
    """A ticket closed is not code merged: #511 closed, #510 still open."""
    fake = resting_501(tmp_path, SPEC_501, WAITS_503, AFTER_504, SPEC_510)
    closed = {**CLOSED_502, "number": 511, "body": "Parent : #510"}
    fake.answer("gh", "api", "repos/owner/repo/issues/511", stdout=json.dumps(closed))
    code, env, _, err = cleaned(tmp_path, fake)

    assert code == EXIT_OK, err
    assert order.set_aside_records(env.settings)[501].for_spec == 510


def test_a_resting_worker_with_a_free_ticket_keeps_its_session(
    tmp_path: Path, transcripts: Path
) -> None:
    free = gh_issue(505, "Console bis", "Parent : #501. Blocked by: #502")
    fake = resting_501(tmp_path, SPEC_501, WAITS_503, free, SPEC_510, TICKET_511)
    code, env, _, err = cleaned(tmp_path, fake)

    assert code == EXIT_OK, err
    assert not fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))
    assert order.set_aside_records(env.settings) == {}


def test_a_resting_worker_on_needs_human_keeps_today_s_path(
    tmp_path: Path, transcripts: Path
) -> None:
    asked = {**WAITS_503, "labels": [{"name": "needs-human"}]}
    fake = resting_501(tmp_path, SPEC_501, asked, AFTER_504, SPEC_510, TICKET_511)
    code, env, _, err = cleaned(tmp_path, fake)

    assert code == EXIT_OK, err
    assert not fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))
    assert order.set_aside_records(env.settings) == {}


def test_a_blocker_github_cannot_say_keeps_the_worker(
    tmp_path: Path, transcripts: Path
) -> None:
    fake = resting_501(tmp_path, SPEC_501, WAITS_503, AFTER_504, SPEC_510, TICKET_511)
    fake.answer("gh", "api", "repos/owner/repo/issues/502", returncode=1, stdout="502")
    code, env, _, _ = cleaned(tmp_path, fake)

    assert code == EXIT_OK
    assert not fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))
    assert order.set_aside_records(env.settings) == {}


def test_dry_run_says_it_would_set_aside(tmp_path: Path, transcripts: Path) -> None:
    fake = resting_501(tmp_path, SPEC_501, WAITS_503, AFTER_504, SPEC_510, TICKET_511)
    code, env, out, _ = cleaned(tmp_path, fake, "--dry-run")

    assert code == EXIT_OK
    assert "#501: #503 waits for #511 (#510) to merge — would be set aside" in out
    assert not fake.ran(*TMUX, "kill-window")
    assert order.set_aside_records(env.settings) == {}


def waiting_for_510(tmp_path: Path) -> Shop:
    """#501 set aside until #510 merges, its ticket #503 waiting for #511;
    a session free, the factory's spec #565 in the queue."""
    fake, env, out, err = shop(tmp_path)
    order.set_aside(env.settings, 501, DEV_SESSION, 510, 1790413000, (503, 511))
    in_order(env, {501: 1})
    return fake, env, out, err


def test_set_aside_for_a_merge_it_claims_no_session_and_passes_before_nothing(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, out, err = waiting_for_510(tmp_path)

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    assert [s for s, _, _ in launched] == [565], "the new spec takes the session"
    assert [a for a in opened(fake) if window_of(a) == "worker-501"] == []
    assert "#501 set aside — #503 waits for #511 (#510) to merge" in out.getvalue()
    assert 501 in order.set_aside_records(env.settings)


def test_set_aside_for_a_merge_it_resumes_once_merged_merging_the_base_first(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, out, err = waiting_for_510(tmp_path)
    fake.answer(
        "gh", "api", "repos/owner/repo/issues/510", "--jq", ".state", stdout="closed\n"
    )

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    [argv] = opened(fake)
    assert window_of(argv) == "worker-501" and f"--resume {DEV_SESSION}" in argv[-1]
    reason = (tmp_path / "wt" / ".primers" / "501-resume.md").read_text()
    assert "Le chantier #510 est fusionné" in reason
    assert "fusionne `origin/main` dans ta branche" in reason
    assert "continue avec #503" in reason
    assert JOB_STOPPED in reason and "Rien n'a été perdu" not in reason
    assert "#501: #510 merged — resumed on origin/main" in out.getvalue()
    assert launched == []
    assert order.set_aside_records(env.settings) == {}


def test_set_aside_for_a_merge_it_resumes_on_the_branch_of_a_chainable_parent(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """The operator, 01/12: once the awaited chantier enters the merge queue,
    the waiting one resumes — #510's tickets closed, its PR #710 ready:
    chainable."""
    fake, env, out, err = waiting_for_510(tmp_path)
    env.settings = dataclasses.replace(env.settings, early_start=True)
    open_list(fake, SPEC_501, WAITS_503, AFTER_504, SPEC_510)
    closed = {**CLOSED_502, "number": 511, "body": "Parent : #510"}
    fake.answer("gh", "api", "repos/owner/repo/issues/511", stdout=json.dumps(closed))
    fake.answer(
        "gh", "api", "repos/owner/repo/issues/502", stdout=json.dumps(CLOSED_502)
    )
    head = "d" * 40
    pulls = [
        {"number": 710, "headRefName": "agent/510-classification", "headRefOid": head,
         "isDraft": False, "author": {"login": "operator-login"}},
    ]  # fmt: skip
    fake.answer(
        "gh", "pr", "list", "--repo", "owner/repo", "--state", "open", "--limit",
        "100", "--json", chains.PULL_FIELDS, stdout=json.dumps(pulls),
    )  # fmt: skip

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    [argv] = opened(fake)
    assert window_of(argv) == "worker-501"
    reason = (tmp_path / "wt" / ".primers" / "501-resume.md").read_text()
    assert "fusionne `origin/agent/510-classification` dans ta branche" in reason
    assert "PR #710" in reason and "continue avec #503" in reason
    assert JOB_STOPPED in reason and "Rien n'a été perdu" not in reason
    assert "#501: #510 chainable — resumed on its branch agent/510-classification" in (
        out.getvalue()
    )
    with closing(store.connect(env.settings.history_db)) as db:
        record = chains.records(db, env.settings.github_repo)[501]
    assert (record.parent, record.pull, record.head) == (510, 710, head)
    assert order.set_aside_records(env.settings) == {}


def test_set_aside_for_a_merge_it_resumes_once_its_parent_s_pull_closes_the_rest(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """#3122 of 07/12: #511 closed, #510's last ticket #512 still open,
    left to the `Closes` of its ready PR #710 — chainable, resumed now, not
    at the merge."""
    fake, env, out, err = waiting_for_510(tmp_path)
    env.settings = dataclasses.replace(env.settings, early_start=True)
    last = gh_issue(512, "Classif 2/2", "Parent : #510")
    open_list(fake, SPEC_501, WAITS_503, AFTER_504, SPEC_510, last)
    closed = {**CLOSED_502, "number": 511, "body": "Parent : #510"}
    fake.answer("gh", "api", "repos/owner/repo/issues/511", stdout=json.dumps(closed))
    fake.answer(
        "gh", "api", "repos/owner/repo/issues/502", stdout=json.dumps(CLOSED_502)
    )
    closes = closing_refs(511, 512)
    pulls = [
        {"number": 710, "headRefName": "agent/510-classification",
         "headRefOid": "d" * 40, "isDraft": False,
         "author": {"login": "operator-login"}, "closingIssuesReferences": closes},
    ]  # fmt: skip
    fake.answer(
        "gh", "pr", "list", "--repo", "owner/repo", "--state", "open", "--limit",
        "100", "--json", chains.PULL_FIELDS, stdout=json.dumps(pulls),
    )  # fmt: skip

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    [argv] = opened(fake)
    assert window_of(argv) == "worker-501"
    assert "#501: #510 chainable — resumed on its branch agent/510-classification" in (
        out.getvalue()
    )
    assert order.set_aside_records(env.settings) == {}


def test_set_aside_for_a_merge_a_parent_in_development_keeps_it_aside(
    tmp_path: Path, transcripts: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Chains on, #511 still open: #510 is in development, not chainable."""
    fake, env, out, _ = waiting_for_510(tmp_path)
    env.settings = dataclasses.replace(env.settings, early_start=True)
    open_list(fake, SPEC_501, WAITS_503, AFTER_504, SPEC_510, TICKET_511)
    fake.answer(
        "gh", "api", "repos/owner/repo/issues/502", stdout=json.dumps(CLOSED_502)
    )
    fake.answer("gh", "pr", "list", prefix=True, stdout="[]")

    run(env, ["start-next"])
    assert [a for a in opened(fake) if window_of(a) == "worker-501"] == []
    assert "#501 set aside — #503 waits for #511 (#510) to merge" in out.getvalue()


def test_status_says_for_whom_and_whose_merge(tmp_path: Path) -> None:
    _, env, out, _ = waiting_for_510(tmp_path)

    lines = status_lines(env, out)
    assert (
        "1st #501 parked (set aside for #510: #503 waits for #511 (#510) to merge)"
        in lines
    )
