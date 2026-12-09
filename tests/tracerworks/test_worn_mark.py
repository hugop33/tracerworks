"""A « Rouge sans rapport » mark worn by its rerun parks no more.

Spec tracerworks-dev#91.

01/12: #2876's worker marked its red unrelated at 17:09; tracerworks
reran the failed jobs, red again at 17:50, and resumed it. It found the
cause, launched a 15-min proof in the background at 17:58 and went to rest.
At 18:03:55 it was parked — the mark still on the head parked a marked
worker even with a job, and without a resume's grace — then resumed once
more in the same pass (« left unanswered »), and parked again at 18:05:03,
the `/exit` stuck to its primer. A mark counts only fresh: until tracerworks's
rerun of that head came back red. Worn, the worker resumed to fix keeps its
grace and its background job, as with no mark.
"""

from __future__ import annotations

import json
from contextlib import closing
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from tests.tracerworks.control_world import PR_FIELDS, PULLS
from tests.tracerworks.fakes import (
    TMUX,
    FakeRunner,
    recorded_settings,
    recorded_world,
    target,
)
from tests.tracerworks.test_background import SCOPE_501, SNAPSHOT_SHELL, lay_out
from tests.tracerworks.test_clean import (
    GREEN,
    HEAD,
    RED,
    answer_state,
    clean_world,
    cleaned,
    waiting_501,
)
from tests.tracerworks.test_overdue import process
from tests.tracerworks.test_parking import SESSION, records, resume_world
from tests.tracerworks.test_parking import transcripts as transcripts
from tests.tracerworks.test_rerun import LATER, MARK, RUNS, answer_runs, reruns
from tests.tracerworks.test_snapshot import (
    NOW,
    REPO,
    github_world,
    snapshot,
    workers_of,
)
from tests.tracerworks.test_start_stop import make_env, world
from tracerworks import chantier_state, parking, store, waits
from tracerworks.chantier_state import Phase
from tracerworks.cleanup import Checks
from tracerworks.cli import EXIT_OK, run
from tracerworks.parking import AFTER_RERUN, AGAIN

#: what tracerworks's resume after the rerun told (17:50)
TOLD_AFTER_RERUN = f"{HEAD}:red{AFTER_RERUN}"
MINUTE = 60


def at_rest_after_its_rerun(
    tmp_path: Path,
    *,
    resumed_ago: float,
    job_minutes: float | None,
    told: str = TOLD_AFTER_RERUN,
    rerun_ago: float | None = 55 * MINUTE,
) -> FakeRunner:
    """#501 at rest, its PR #619 red on HEAD, its mark for HEAD; tracerworks
    reran HEAD's failed runs `rerun_ago` before now (None: not yet) and
    resumed it `resumed_ago` before now for `told`; a background job of
    `job_minutes` in its scope, or none."""
    fake = clean_world(tmp_path)
    waiting_501(fake, tmp_path, pull=619)
    env, _, _ = make_env(fake, tmp_path)
    now = env.now()
    marked_at = datetime.fromtimestamp(now - 56 * MINUTE, UTC)  # 17:08
    answer_state(
        fake, 619, RED, comments=[MARK],
        commented_at=marked_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    )  # fmt: skip
    answer_runs(fake, RUNS)
    parking.park(env.settings, 501, None, 619, now - 3 * 3600)
    if rerun_ago is not None:
        parking.mark_rerun(env.settings, 501, HEAD, now - rerun_ago)
    parking.mark_resumed(env.settings, 501, told, now - resumed_ago)
    root = lay_out(tmp_path / "proc")
    (root / "100" / "cgroup").write_text(f"0::{SCOPE_501}\n")
    if job_minutes is not None:
        process(root, 200, SNAPSHOT_SHELL, SCOPE_501, minutes=job_minutes, parent=100)
    return fake


def test_the_01_12_proof_in_the_background_keeps_the_worker(
    tmp_path: Path, transcripts: Path
) -> None:
    """18:03:55: resumed at 17:50 after the rerun, its proof running since
    17:58 — kept (its grace first), never parked halfway."""
    fake = at_rest_after_its_rerun(tmp_path, resumed_ago=14 * MINUTE, job_minutes=6)
    code, env, out, _ = cleaned(tmp_path, fake)

    assert code == EXIT_OK
    assert not fake.ran(*TMUX, "kill-window")
    assert "#501 kept — resumed for PR #619 14 min ago, its worker is on it" in out
    assert reruns(fake) == []
    assert records(env)[501].resumed_for == TOLD_AFTER_RERUN


def test_past_its_grace_its_background_job_still_keeps_it(
    tmp_path: Path, transcripts: Path
) -> None:
    fake = at_rest_after_its_rerun(tmp_path, resumed_ago=20 * MINUTE, job_minutes=12)
    code, _, out, _ = cleaned(tmp_path, fake)

    assert code == EXIT_OK
    assert not fake.ran(*TMUX, "kill-window")
    assert (
        "#501 kept — PR #619 open, its worker waits on its background job"
        " (12 min, parked past 60 min)" in out
    )


def test_without_a_job_it_is_parked_only_after_its_grace(
    tmp_path: Path, transcripts: Path
) -> None:
    fake = at_rest_after_its_rerun(
        tmp_path, resumed_ago=parking.RESUME_GRACE_S, job_minutes=None
    )
    code, env, out, _ = cleaned(tmp_path, fake)

    assert code == EXIT_OK
    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))
    assert "#501: PR #619 open, worker-501 closed — parked" in out
    assert reruns(fake) == []  # once per head: already rerun
    # parked on what it was resumed for: still unanswered, told once more
    record = records(env)[501]
    pull = parking.pull_state(fake, "owner/repo", 619, ("operator-login",))
    assert parking.unanswered(pull, record, env.now())


def test_just_resumed_once_more_it_reads_its_primer_first(
    tmp_path: Path, transcripts: Path
) -> None:
    """18:05:03: resumed once more at 18:04, at rest between its primer and
    its first command — no `/exit` stuck to its primer."""
    fake = at_rest_after_its_rerun(
        tmp_path, resumed_ago=MINUTE, job_minutes=None, told=TOLD_AFTER_RERUN + AGAIN
    )
    code, _, out, _ = cleaned(tmp_path, fake)

    assert code == EXIT_OK
    assert not fake.ran(*TMUX, "kill-window")
    assert "#501 kept — resumed for PR #619 1 min ago, its worker is on it" in out


def test_a_fresh_mark_parks_even_with_a_job_as_before(
    tmp_path: Path, transcripts: Path
) -> None:
    """Counter-proof (#1280): the rerun not done yet, the worker only waits
    for tracerworks's — parked with its job and its grace, rerun in the pass."""
    fake = at_rest_after_its_rerun(
        tmp_path, resumed_ago=MINUTE, job_minutes=6, told=f"{HEAD}:red", rerun_ago=None
    )
    code, env, _, _ = cleaned(tmp_path, fake)

    assert code == EXIT_OK
    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))
    assert reruns(fake) == [("gh", "run", "rerun", "77", "--failed", "--repo",
                             "owner/repo")]  # fmt: skip
    assert records(env)[501].rerun_for == HEAD


def test_a_mark_whose_rerun_is_not_settled_is_still_fresh(
    tmp_path: Path, transcripts: Path
) -> None:
    """Rerun a minute ago (`RERUN_SETTLE_S`): its red is still the old one —
    the mark has not been answered yet."""
    fake = at_rest_after_its_rerun(
        tmp_path, resumed_ago=MINUTE, job_minutes=6, told=f"{HEAD}:red",
        rerun_ago=MINUTE,
    )  # fmt: skip
    code, _, _, _ = cleaned(tmp_path, fake)

    assert code == EXIT_OK
    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))


def test_a_worn_mark_stays_worn_while_a_check_runs_again() -> None:
    """Resumed after the rerun, the worker reruns a job itself as a proof:
    a check runs again on the marked head — its mark is still worn, never
    fresh again (the 01/12 park would come back)."""
    record = parking.Parked(
        501, None, 619, 0, TOLD_AFTER_RERUN, rerun_for=HEAD, rerun_at=0,
        resumed_at=3000,
    )  # fmt: skip
    running = parking.PullState(
        619, "OPEN", HEAD, False, Checks(["browser"], ["unit"]), marked=True
    )
    assert not parking.fresh_mark(running, record, 3600)
    # counter-proof: rerun, not resumed after it yet — the rerun runs, fresh
    waits = replace(record, resumed_for=f"{HEAD}:red", resumed_at=None)
    assert parking.fresh_mark(running, waits, 3600)
    # a new head: its own mark, fresh
    pushed = replace(running, head_sha="d" * 40)
    assert parking.fresh_mark(pushed, record, 3600)


# --- the second telling waits for the grace -----------------------------------------


def test_unanswered_is_read_only_past_the_grace(tmp_path: Path) -> None:
    """18:03:55: « left unanswered » 14 min after its resume — a worker on
    it, its answer not due yet. Past `RESUME_GRACE_S`, as before."""
    resumed_at = 1_796_147_400  # 01/12 17:50 UTC
    record = parking.Parked(
        501, None, 619, resumed_at - 3600, TOLD_AFTER_RERUN,
        rerun_for=HEAD, rerun_at=resumed_at - 41 * MINUTE, resumed_at=resumed_at,
    )  # fmt: skip
    pull = parking.PullState(
        619, "OPEN", HEAD, False, Checks([], ["browser"]), marked=True
    )
    just = resumed_at + 14 * MINUTE
    assert not parking.unanswered(pull, record, just)
    assert not parking.due_on_open(pull, record, just)
    past = resumed_at + parking.RESUME_GRACE_S
    assert parking.unanswered(pull, record, past)
    assert parking.due_on_open(pull, record, past)


# --- a resume exhausted says so (tracerworks-dev#93) ------------------------------

#: #2876's card from 18:06: « parked (PR #2897 red, not resumed yet) » — and
#: nobody would resume it
EXHAUSTED = "PR #720 red, resumes exhausted — needs someone (tracerworks start 520)"


def told_twice(
    told: str = TOLD_AFTER_RERUN, at: int | None = None, rerun: bool = True
) -> parking.Parked:
    """#520 told twice for `told`; HEAD rerun at 0 (`rerun`), else never."""
    return parking.Parked(
        520, SESSION, 720, 0, told + AGAIN,
        rerun_for=HEAD if rerun else None, rerun_at=0 if rerun else None,
        resumed_at=at,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("record", "head", "exhausted"),
    [
        (told_twice(), HEAD, True),  # 01/12: told after the rerun, then again
        (told_twice(f"{HEAD}:red", rerun=False), HEAD, True),  # never rerun
        # told twice, then marked and rerun, red again: the rerun is news once
        (told_twice(f"{HEAD}:red"), HEAD, False),
        (told_twice(at=1), HEAD, True),  # its second session still alive
        (told_twice(), "d" * 40, False),  # pushed since: a new head, its own red
        (parking.Parked(520, SESSION, 720, 0, TOLD_AFTER_RERUN), HEAD, False),
        (parking.Parked(520, SESSION, 720, 0, None), HEAD, False),
        (told_twice(f"{HEAD}:conflict,red"), HEAD, False),  # a conflict: its own rule
        (told_twice(), None, False),  # its head unread
    ],
    ids=[
        "after the rerun", "no rerun", "rerun since", "session alive", "pushed",
        "told once",
        "never told", "conflict", "head unread",
    ],
)  # fmt: skip
def test_what_is_exhausted(
    record: parking.Parked, head: str | None, exhausted: bool
) -> None:
    assert parking.resumes_exhausted(record, head, LATER) is exhausted


def test_parked_after_its_second_telling_the_record_keeps_it(tmp_path: Path) -> None:
    """18:05:03: parked on the red it was told twice — the record still says
    twice, never once (« seen live »): nobody will resume it."""
    env, _, _ = make_env(world(tmp_path), tmp_path)
    parking.park(env.settings, 520, SESSION, 720, 0)
    parking.mark_rerun(env.settings, 520, HEAD, 0)
    parking.mark_resumed(env.settings, 520, TOLD_AFTER_RERUN + AGAIN, 100)
    parking.park(env.settings, 520, SESSION, 720, 200, seen=TOLD_AFTER_RERUN)

    record = records(env)[520]
    assert (record.resumed_for, record.resumed_at) == (TOLD_AFTER_RERUN + AGAIN, None)
    assert parking.resumes_exhausted(record, HEAD, LATER)


def test_the_state_says_it_waits_for_someone_and_the_gesture() -> None:
    facts = chantier_state.Facts(
        parked_pull=720, pull=720, ci_red=True, start_again=520
    )
    state = chantier_state.derive(facts)
    assert (state.phase, state.reason, state.cause) == (
        Phase.PARKED, EXHAUSTED, chantier_state.CAUSE_PARKED_EXHAUSTED,
    )  # fmt: skip
    # counter-proof: a resume still due
    due = chantier_state.derive(replace(facts, start_again=None))
    assert due.reason == "PR #720 red, not resumed yet"
    # green again (its rerun passed): nothing to resume, nothing exhausted
    green = chantier_state.derive(replace(facts, ci_red=False))
    assert green.cause != chantier_state.CAUSE_PARKED_EXHAUSTED


def test_clean_says_it_when_it_parks_a_worker_told_twice(
    tmp_path: Path, transcripts: Path
) -> None:
    """The relauncher's log tells the story in one place: 18:05:03."""
    fake = at_rest_after_its_rerun(
        tmp_path, resumed_ago=parking.RESUME_GRACE_S, job_minutes=None,
        told=TOLD_AFTER_RERUN + AGAIN,
    )  # fmt: skip
    code, _, out, _ = cleaned(tmp_path, fake)

    assert code == EXIT_OK
    assert fake.ran(*TMUX, "kill-window", "-t", target("worker-501"))
    assert (
        "#501: PR #619 red, told twice without an answer — resumes exhausted,"
        " needs someone (tracerworks start 501)" in out
    )


def test_clean_says_nothing_more_when_a_resume_is_still_due(
    tmp_path: Path, transcripts: Path
) -> None:
    fake = at_rest_after_its_rerun(
        tmp_path, resumed_ago=parking.RESUME_GRACE_S, job_minutes=None
    )
    _, _, out, _ = cleaned(tmp_path, fake)
    assert "resumes exhausted" not in out


def test_status_says_it_exhausted_as_serve_read_it(tmp_path: Path) -> None:
    fake = world(tmp_path)
    env, out, _ = make_env(fake, tmp_path)
    parking.park(env.settings, 520, SESSION, 720, 0)
    state = chantier_state.derive(
        chantier_state.Facts(parked_pull=720, ci_red=True, pull=720, start_again=520)
    )
    with closing(store.connect(env.settings.history_db)) as db:
        chantier_state.record(db, env.settings.github_repo, 520, state, None, 1)

    assert run(env, ["status"]) == EXIT_OK
    [line] = [x for x in out.getvalue().splitlines() if x.startswith("#520")]
    assert f"parked ({EXHAUSTED})" in line


def test_its_card_enters_the_parked_red_alerts(tmp_path: Path) -> None:
    env, _, _ = make_env(world(tmp_path), tmp_path)
    state = chantier_state.derive(
        chantier_state.Facts(parked_pull=720, ci_red=True, pull=720, start_again=520)
    )
    project = env.settings.github_repo
    with closing(store.connect(env.settings.history_db)) as db:
        chantier_state.record(db, project, 520, state, None, 0)
        stale = waits.stale_parked(db, project, [520], 121 * MINUTE, 120)
    assert stale == {520: (0.0, EXHAUSTED)}


# --- in the snapshot -----------------------------------------------------------------

#: the head of PR #815, #520's (`control_world`)
HEAD_815 = "8" * 40


def snapshot_with_815(tmp_path: Path, told: str, resumed_at: int | None) -> Any:
    """#520 parked on PR #815, red on HEAD_815, resumed for `told`."""
    settings = recorded_settings(tmp_path)
    parking.park(settings, 520, SESSION, 815, int(NOW) - 3600)
    parking.mark_resumed(settings, 520, told, resumed_at or 0)
    if resumed_at is None:  # parked after its second telling: no time kept
        parking.park(
            settings, 520, SESSION, 815, int(NOW) - 600, seen=told.removesuffix(AGAIN)
        )
    fake = github_world(recorded_world())
    pulls = [{**p, "headRefOid": HEAD_815} if p["number"] == 815 else p for p in PULLS]
    fake.answer(
        "gh", "pr", "list", "-R", REPO, "--state", "open", "--limit", "100",
        "--json", PR_FIELDS, stdout=json.dumps(pulls),
    )  # fmt: skip
    return snapshot(fake, tmp_path)


def test_the_snapshot_says_it_exhausted_and_nobody_holds_its_red(
    tmp_path: Path,
) -> None:
    data = snapshot_with_815(tmp_path, f"{HEAD_815}:red{AGAIN}", None)
    worker = workers_of(data)[520]
    assert worker["phase_cause"] == chantier_state.CAUSE_PARKED_EXHAUSTED
    assert worker["phase_reason"] == (
        "PR #815 red, resumes exhausted — needs someone (tracerworks start 520)"
    )
    pull = next(p for p in data["control"]["pull_requests"] if p["number"] == 815)
    assert pull["red_exhausted"] is True
    # its parking holds nothing: nobody since it
    assert (pull["red_owner"], pull["red_unowned_since"]) == (None, NOW - 600)


def test_the_snapshot_keeps_not_resumed_yet_while_a_resume_is_due(
    tmp_path: Path,
) -> None:
    """Counter-proof: told once, unanswered — its second telling is due."""
    data = snapshot_with_815(tmp_path, f"{HEAD_815}:red", int(NOW) - 1800)
    worker = workers_of(data)[520]
    assert worker["phase_reason"] == "PR #815 red, not resumed yet"
    pull = next(p for p in data["control"]["pull_requests"] if p["number"] == 815)
    assert pull["red_exhausted"] is False
    assert pull["red_owner"] == "parked"


# --- the gesture ---------------------------------------------------------------------


def test_a_fresh_start_clears_an_exhausted_chantier(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """`tracerworks start <n>`, the gesture the card gives: a new session, the
    parking forgotten — nothing exhausted left."""
    fake, env, _, err = resume_world(tmp_path)
    parking.park(env.settings, 565, SESSION, 900, 0)
    parking.mark_resumed(env.settings, 565, f"{HEAD}:red{AGAIN}", 0)
    answer_state(fake, 720, GREEN)

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    assert [n for n, _, _ in launched] == [565]
    assert 565 not in records(env)
