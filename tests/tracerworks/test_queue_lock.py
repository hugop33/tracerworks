"""The merge queue's lock (spec tracerworks-dev#59, tracerworks-dev#60),
against a fake GitHub.

A pull request whose head contains a head of another OPEN pull request does
not enter the queue: held until that one merges, then brought up to date
with the base, then the paths of every day. Seen from outside: what enters,
what is held, what GitHub is asked, what `status` and the alerts say.
"""

from __future__ import annotations

import dataclasses
from contextlib import closing
from pathlib import Path

import pytest

from tests.tracerworks.queue_world import GREEN, PR, Hub, wire
from tests.tracerworks.test_merge_queue import moves, settings_of
from tracerworks import alerts, merge_queue, queue_lock, store
from tracerworks.merge_queue import GitHub, advance, view
from tracerworks.queue_lock import Other

REPO = "owner/repo"

# --- the pure rule ------------------------------------------------------------ #


@pytest.mark.parametrize(
    ("others", "held"),
    [
        ([], []),
        ([Other(8, frozenset({"h8"}))], []),
        ([Other(8, frozenset({"h8", "a"}))], [8]),
        ([Other(9, frozenset({"b"})), Other(8, frozenset({"a"}))], [8, 9]),
        ([Other(8, frozenset({"a"}), "CLOSED")], []),
        ([Other(8, frozenset({"a"}), "MERGED")], []),
        ([Other(7, frozenset({"a"}))], []),
        ([Other(8, frozenset({"m0"}))], []),
    ],
    ids=[
        "none",
        "one-not-contained",
        "one-contained-by-an-earlier-head",
        "two",
        "closed-ignored",
        "merged-ignored",
        "itself-ignored",
        "a-head-already-in-the-base",
    ],
)
def test_a_head_holds_for_the_open_pull_requests_it_contains_a_head_of(
    others: list[Other], held: list[int]
) -> None:
    """#7's head adds `a`, `b` and `h7` to the base: an open pull request
    one of whose heads is there holds it; `m0` is in the base already."""
    assert queue_lock.held_for(7, frozenset({"a", "b", "h7"}), others) == held


# --- the world ----------------------------------------------------------------- #


@pytest.fixture
def hub() -> Hub:
    return Hub()


def chain(hub: Hub) -> tuple[PR, PR]:
    """#7, spec 5's pull request, and #8, spec 6's, branched from #7's head."""
    first = hub.open(7, GREEN)
    first.branch = "agent/5-first"
    second = hub.open(8, GREEN, on="h7")
    second.branch = "agent/6-second"
    return first, second


def step(hub: Hub, tmp_path: Path, *, reuse: bool = True) -> list[str]:
    """One pass of the relauncher; the reuse of a green (#1844, spec
    tracerworks-dev#81) reads the world's trees and diffs."""
    settings = settings_of(tmp_path)
    queue = dataclasses.replace(settings.merge_queue, reuse=reuse)
    settings = dataclasses.replace(settings, merge_queue=queue)
    hub.clock += 30
    return advance(GitHub(wire(hub), settings), settings, hub.clock, sleep=hub.sleep)


def held(tmp_path: Path) -> dict[int, tuple[int, ...]]:
    return view(settings_of(tmp_path)).held


def outcomes(tmp_path: Path, pull: int) -> list[str | None]:
    settings = settings_of(tmp_path)
    with closing(store.connect(settings.history_db)) as db:
        rows = db.execute(
            "SELECT outcome FROM merge_queue_hold WHERE project = ? AND pull = ?"
            " ORDER BY id",
            (REPO, pull),
        ).fetchall()
    return [row[0] for row in rows]


def merged_first(hub: Hub, tmp_path: Path) -> list[str]:
    """#7 enters and is tested, #8 held; #7's full suite green, merged: what
    that pass said."""
    step(hub, tmp_path)
    hub.finish("h7")
    said = step(hub, tmp_path)
    assert moves(hub, "merge") == [("merge", 7, "h7")]
    return said


def order(said: list[str], *pieces: str) -> list[int]:
    """Where each piece is first said in the pass."""
    return [next(i for i, line in enumerate(said) if p in line) for p in pieces]


def test_a_pull_request_containing_another_open_one_stays_out(
    hub: Hub, tmp_path: Path
) -> None:
    chain(hub)
    said = step(hub, tmp_path)
    found = view(settings_of(tmp_path))
    assert found.testing is not None and found.testing.pull == 7
    assert found.waiting == []
    assert found.held == {8: (7,)}
    assert {m[1] for m in hub.moves} == {7}, "#8 is never touched"
    assert any("#8 held" in line and "#7" in line for line in said)
    lines = merge_queue.describe(found, hub.clock)
    assert "merge queue: #8 held: waits for #7 to merge" in lines


def test_a_pull_request_waiting_is_read_again_at_its_turn(
    hub: Hub, tmp_path: Path
) -> None:
    """#8 entered while #7's branch had no pull request yet; #7 opened since:
    at its turn #8 leaves the queue, held — it never merges #7's work."""
    hub.open(4, GREEN).branch = "agent/3-other"
    hub.parents["h7"] = ["m0"]  # #7's branch, pushed, its pull request not open
    hub.open(8, GREEN, on="h7").branch = "agent/6-second"
    step(hub, tmp_path)  # #4 in test, #8 waits
    first = hub.open(7, GREEN)
    first.branch = "agent/5-first"
    step(hub, tmp_path)  # #7 enters behind #8
    assert [s.pull for s in view(settings_of(tmp_path)).waiting] == [8, 7]
    hub.finish("h4")
    said = step(hub, tmp_path)  # #4 merged; #8's turn
    found = view(settings_of(tmp_path))
    assert found.held == {8: (7,)}
    assert found.testing is not None and found.testing.pull == 7
    out = found.last_out
    assert out is not None and (out.pull, out.outcome) == (8, "sent_back")
    assert "waits for #7 to merge" in str(out.reason)
    assert ("label", 8, True) not in hub.moves, "never tested"
    assert any("#8 held" in line for line in said)


def test_the_lock_reads_the_earlier_heads_the_queue_s_update_moved(
    hub: Hub, tmp_path: Path
) -> None:
    """#7 updated with the base by the queue before #8 asks to enter: #8
    holds #7's head of before, not its head of now — held all the same."""
    chain(hub)
    hub.pulls[8].rollup = []  # #8's light lane not there yet
    hub.push_to_main("m1", merging=3)
    step(hub, tmp_path)
    assert moves(hub, "update") == [("update", 7, "m1")]
    hub.pulls[8].rollup = GREEN
    step(hub, tmp_path)
    assert held(tmp_path) == {8: (7,)}


def test_held_until_the_holder_merges_then_updated_and_entered_on_its_green(
    hub: Hub, tmp_path: Path
) -> None:
    """EVERYTHING IN THE PASS OF THE MERGE (spec tracerworks-dev#81): #7
    merged, #8 is brought up to date, released, and — the files of its head
    already green, nothing but #7 merged — enters on that green and starts
    its test, in that one pass, said in that order."""
    chain(hub)
    said = merged_first(hub, tmp_path)
    assert moves(hub, "update") == [("update", 8, "merge-7")]
    assert outcomes(tmp_path, 8) == ["updated"]
    entered = "merge queue: #8 entered on the light lane of h8 (same file tree)"
    found = order(
        said, "#7 merged", "#8 — #7 merged: branch updated", "#8 released",
        entered, "#8 in test",
    )  # fmt: skip
    assert found == sorted(found), said
    assert hub.slept == 0, "GitHub pushed at once: no wait"
    [(_, pull, body)] = moves(hub, "comment")
    assert pull == 8 and "(même arbre de fichiers)" in str(body)
    found_view = view(settings_of(tmp_path))
    assert found_view.held == {}
    assert found_view.testing is not None and found_view.testing.pull == 8
    assert found_view.reused == {8: "h8"}
    assert entered in merge_queue.describe(found_view, hub.clock)
    assert moves(hub, "cancel") == [("cancel", 8, "h8+merge-7")]


def test_an_update_pushed_within_the_short_wait_is_released_in_the_pass(
    hub: Hub, tmp_path: Path
) -> None:
    hub.update_after = 3  # GitHub pushes 3 s after it accepted
    chain(hub)
    merged_first(hub, tmp_path)
    assert queue_lock.UPDATE_WAIT_S >= 3
    assert 3 <= hub.slept <= queue_lock.UPDATE_WAIT_S
    assert outcomes(tmp_path, 8) == ["updated"]
    found = view(settings_of(tmp_path))
    assert found.testing is not None and found.testing.pull == 8


def test_a_slow_update_never_holds_the_pass_past_the_short_wait(
    hub: Hub, tmp_path: Path
) -> None:
    """Pushed after the wait: the next pass sees it, as before."""
    hub.update_after = queue_lock.UPDATE_WAIT_S + 15
    chain(hub)
    said = merged_first(hub, tmp_path)
    assert hub.slept == queue_lock.UPDATE_WAIT_S
    assert any("released once GitHub pushes it" in line for line in said)
    assert outcomes(tmp_path, 8) == [None]
    assert held(tmp_path) == {8: (7,)}
    found = view(settings_of(tmp_path))
    assert found.testing is None and found.waiting == [], "the queue empty"
    said = step(hub, tmp_path)
    assert outcomes(tmp_path, 8) == ["updated"]
    assert any("#8 entered on the light lane of h8" in line for line in said)


def test_github_unread_after_the_update_enters_nothing_on_an_old_listing(
    hub: Hub, tmp_path: Path
) -> None:
    """The open pull requests unreadable once the update is asked: said,
    #8 still held, the next pass reads it again — never entered on the
    listing read before the merge."""
    chain(hub)
    step(hub, tmp_path)
    hub.finish("h7")
    hub.list_fails_after = hub.lists + 1  # the pass's own listing, then none
    said = step(hub, tmp_path)
    assert any("#8 still held for #7 — not read" in line for line in said), said
    assert held(tmp_path) == {8: (7,)}
    found = view(settings_of(tmp_path))
    assert found.testing is None and found.waiting == []
    hub.list_fails_after = None
    step(hub, tmp_path)
    assert outcomes(tmp_path, 8) == ["updated"]


def test_the_next_one_waiting_starts_in_the_pass_of_the_merge(
    hub: Hub, tmp_path: Path
) -> None:
    """#9 waits behind #7; #8 held for #7, released in #7's pass, enters
    behind #9: #9 starts its test in that pass."""
    chain(hub)
    hub.open(9, GREEN).branch = "agent/4-third"
    step(hub, tmp_path)  # #7 in test, #9 waits, #8 held
    hub.finish("h7")
    said = step(hub, tmp_path)
    found = view(settings_of(tmp_path))
    assert found.testing is not None and found.testing.pull == 9, said
    assert [s.pull for s in found.waiting] == [8]


@pytest.mark.parametrize(
    ("touches", "entered"),
    [(True, None), (False, "same code diff")],
    ids=["its-code-touched-its-light-lane", "elsewhere-the-same-code-diff"],
)
def test_another_merge_before_the_update_takes_the_rules_of_before(
    hub: Hub, tmp_path: Path, touches: bool, entered: str | None
) -> None:
    """The base brought more than #7 (`m2`, pushed while #7 was in test):
    another tree. The rule of #1844 decides — the same code diff, unless
    the base changed #8's code: its light lane."""
    chain(hub)
    step(hub, tmp_path)  # #7 in test, #8 held
    hub.push_to_main("m2")
    if touches:
        hub.files["m2"] = {"src/h8.py"}
    hub.finish("h7")
    step(hub, tmp_path)  # #7 brought up to date, its full suite again
    hub.finish("h7+m2")
    said = step(hub, tmp_path)  # #7 merged, #8 updated and released
    assert moves(hub, "update") == [("update", 7, "m2"), ("update", 8, "merge-7")]
    assert outcomes(tmp_path, 8) == ["updated"]
    found = view(settings_of(tmp_path))
    if entered is None:
        assert found.testing is None and found.waiting == [], "not green yet"
        hub.finish(hub.pulls[8].head)
        step(hub, tmp_path)
        found = view(settings_of(tmp_path))
        assert found.testing is not None and found.testing.pull == 8
        assert moves(hub, "rerun")[-1] == ("rerun", 8, "h8+merge-7")
    else:
        line = f"merge queue: #8 entered on the light lane of h8 ({entered})"
        assert line in said
        assert found.testing is not None and found.testing.pull == 8


def test_a_chain_whose_holder_the_queue_updated_enters_on_its_tree(
    hub: Hub, tmp_path: Path
) -> None:
    """#2868 on 01/12: the base changed its code (a conflict), its holder
    #2867 updated with that base by the queue, its own worker merged it too;
    #2867 merged, #2868 updated — the files of its green head, but no longer
    its code diff (#2867's code left it), and its head of before shares a
    file with the base. Only the same tree lets it in: the rule removed, it
    waits for a light lane again."""
    chain(hub)
    hub.push_to_main("m1")
    hub.files["m1"] = {"src/h8.py"}
    step(hub, tmp_path)  # #7 in test, brought up to date; #8 held
    assert moves(hub, "update") == [("update", 7, "m1")]
    second = hub.pulls[8]  # #8's worker merges the base
    hub.parents["h8b"] = ["h8", "m1"]
    second.head = "h8b"
    second.shas.append("h8b")
    hub.runs["h8b"] = [hub._run("h8b", "completed", "success")]
    hub.finish("h7+m1")
    said = step(hub, tmp_path)  # #7 merged, #8 updated, released, judged
    assert moves(hub, "merge") == [("merge", 7, "h7+m1")]
    assert "merge queue: #8 entered on the light lane of h8b (same file tree)" in said
    found = view(settings_of(tmp_path))
    assert found.testing is not None and found.testing.pull == 8


def test_a_holder_merged_onto_a_branch_already_up_to_date_enters_at_once(
    hub: Hub, tmp_path: Path
) -> None:
    """#7 merged outside the queue's pass (by hand); #8's worker merged the
    base by then: released at the next pass, nothing to update."""
    chain(hub)
    step(hub, tmp_path)  # #7 in test, #8 held
    first = hub.pulls[7]
    first.open, first.merged = False, True
    hub.push_to_main("merge-7")
    hub.parents["merge-7"] = ["m0", "h7"]
    second = hub.pulls[8]
    hub.parents["h8b"] = [second.head, hub.main]  # its worker merged the base
    second.head = "h8b"
    hub.runs["h8b"] = [hub._run("h8b", "completed", "success")]
    step(hub, tmp_path)
    assert moves(hub, "update") == []
    assert outcomes(tmp_path, 8) == ["merged"]
    found = view(settings_of(tmp_path))
    assert found.testing is not None and found.testing.pull == 8


def test_held_for_two_released_by_each_in_turn(hub: Hub, tmp_path: Path) -> None:
    """#8 merged #7's branch and #9's: #7 merging updates it, #9 still holds."""
    chain(hub)
    hub.open(9, GREEN).branch = "agent/4-third"
    hub.parents["h8"] = ["h7", "h9"]
    step(hub, tmp_path)
    found = view(settings_of(tmp_path))
    assert found.held == {8: (7, 9)}
    lines = merge_queue.describe(found, hub.clock)
    assert "merge queue: #8 held: waits for #7, #9 to merge" in lines
    hub.finish("h7")
    step(hub, tmp_path)  # #7 merged: #8 updated with the base in that pass
    assert ("update", 8, "merge-7") in hub.moves
    assert outcomes(tmp_path, 8) == ["updated", None]
    assert held(tmp_path) == {8: (9,)}, "#9 still open: still held"
    found = view(settings_of(tmp_path))
    assert 8 not in [s.pull for s in found.waiting]
    assert found.testing is None or found.testing.pull != 8


@pytest.mark.parametrize("stale", [False, True], ids=["seen", "github-stale"])
def test_an_update_in_conflict_takes_the_conflict_path(
    hub: Hub, tmp_path: Path, stale: bool
) -> None:
    """Released on a conflict in the pass of the merge: never entered in it —
    even while GitHub still says MERGEABLE (`stale`)."""
    chain(hub)
    step(hub, tmp_path)  # #7 in test, #8 held
    hub.pulls[8].conflict_on_update = True  # #7's work conflicts with #8
    hub.pulls[8].stale_mergeable = stale
    hub.finish("h7")
    said = step(hub, tmp_path)  # #7 merged: #8's update refused, in that pass
    assert not any("#8 entered" in line for line in said), said
    assert moves(hub, "update-refused") == [("update-refused", 8)]
    assert outcomes(tmp_path, 8) == ["conflict"]
    assert any("#8" in line and "conflict" in line for line in said)
    found = view(settings_of(tmp_path))
    assert found.held == {} and found.testing is None and found.waiting == []


def test_the_holder_sent_back_by_the_queue_keeps_it_held(
    hub: Hub, tmp_path: Path
) -> None:
    chain(hub)
    step(hub, tmp_path)
    hub.finish("h7", "failure")
    step(hub, tmp_path)
    last = view(settings_of(tmp_path)).last_out
    assert last is not None and (last.pull, last.outcome) == (7, "sent_back")
    assert held(tmp_path) == {8: (7,)}
    hub.push(7, "h7b", "success")  # its worker's fix: #7 enters again
    step(hub, tmp_path)
    found = view(settings_of(tmp_path))
    assert found.testing is not None and found.testing.pull == 7
    assert found.held == {8: (7,)}
    assert moves(hub, "update") == []


def test_the_holder_closed_without_merge_asks_a_human_once(
    hub: Hub, tmp_path: Path
) -> None:
    chain(hub)
    step(hub, tmp_path)
    hub.pulls[7].open = False  # closed, never merged
    said = step(hub, tmp_path)
    assert moves(hub, "issue-label") == [("issue-label", 6, "needs-human")]
    [(_, spec, body)] = moves(hub, "bug-comment")
    assert spec == 6 and "#7" in str(body) and "#8" in str(body)
    assert any("#8" in line and "#7 closed" in line for line in said)
    found = view(settings_of(tmp_path))
    assert (found.held, found.held_closed) == ({}, {8: (7,)}), "a human decides"
    line = "merge queue: #8 held: #7 closed without merge — a human decides"
    assert line in merge_queue.describe(found, hub.clock)
    step(hub, tmp_path)
    assert len(moves(hub, "issue-label")) == 1, "said once"
    settings = settings_of(tmp_path)
    with closing(store.connect(settings.history_db)) as db:
        alarming, known = alerts.conditions(
            db, REPO, "main", "ci.yml", hub.clock, operator="Sam",
            human_label="needs-human", blocked={},
            held=queue_lock.alerts(db, REPO),
        )  # fmt: skip
    assert [c.key for c in alarming] == [f"held {REPO} #8 for #7"]
    assert "#7" in alarming[0].text and "closed" in alarming[0].text
    assert f"held {REPO}" in known


def test_held_for_a_closed_holder_until_its_head_no_longer_holds_its_work(
    hub: Hub, tmp_path: Path
) -> None:
    """A new head that still carries #7's work stays out: only one without
    it — its worker rewrote it, on the human's word — is released."""
    chain(hub)
    step(hub, tmp_path)
    hub.pulls[7].open = False
    step(hub, tmp_path)
    hub.push(8, "h8b", "success")  # on top of #7's work: still in it
    step(hub, tmp_path)
    assert outcomes(tmp_path, 8) == [None]
    assert view(settings_of(tmp_path)).held_closed == {8: (7,)}
    second = hub.pulls[8]  # rewritten on the base, without #7's commits
    hub.parents["h8c"] = [hub.main]
    second.head = "h8c"
    second.shas.append("h8c")
    hub.runs["h8c"] = [hub._run("h8c", "completed", "success")]
    said = step(hub, tmp_path)
    assert outcomes(tmp_path, 8) == ["reworked"]
    assert any("#8 released" in line for line in said)
    assert view(settings_of(tmp_path)).testing is not None
    assert len(moves(hub, "issue-label")) == 1, "the human asked once"


def test_two_pull_requests_holding_each_other_are_both_held_with_an_alert(
    hub: Hub, tmp_path: Path
) -> None:
    """Each worker merged the other's branch by itself."""
    for number in (7, 8):
        hub.open(number, GREEN).branch = f"agent/{number}-both"
    for number, other in ((7, 8), (8, 7)):
        pr, sha = hub.pulls[number], f"x{number}"
        hub.parents[sha] = [f"h{number}", f"h{other}"]
        pr.head = sha
        pr.shas.append(sha)
        hub.runs[sha] = [hub._run(sha, "completed", "success")]
    step(hub, tmp_path)
    assert held(tmp_path) == {7: (8,), 8: (7,)}
    assert moves(hub, "label") == [], "neither enters"
    settings = settings_of(tmp_path)
    with closing(store.connect(settings.history_db)) as db:
        found = queue_lock.alerts(db, REPO)
    assert [(pull, holder) for pull, holder, _ in found] == [(7, 8), (8, 7)]


def test_a_held_pull_request_closed_releases_its_hold(hub: Hub, tmp_path: Path) -> None:
    chain(hub)
    step(hub, tmp_path)
    hub.pulls[8].open = False
    step(hub, tmp_path)
    assert outcomes(tmp_path, 8) == ["gone"]
    assert held(tmp_path) == {}


def test_the_lock_unread_keeps_it_out_this_pass(hub: Hub, tmp_path: Path) -> None:
    """GitHub's comparison refused: never entered unchecked, the others move."""
    chain(hub)
    hub.compare_fails = True
    said = step(hub, tmp_path)
    found = view(settings_of(tmp_path))
    assert found.testing is None and found.waiting == [] and found.held == {}
    assert sum("not read" in line for line in said) == 2
    hub.compare_fails = False
    step(hub, tmp_path)
    assert held(tmp_path) == {8: (7,)}


def test_status_json_carries_the_holds(hub: Hub, tmp_path: Path) -> None:
    chain(hub)
    step(hub, tmp_path)
    shown = merge_queue.as_json(view(settings_of(tmp_path)))
    assert shown is not None
    assert shown["held"] == [{"pull": 8, "for": [7], "closed": []}]


def test_the_lock_holds_with_early_start_switched_off(hub: Hub, tmp_path: Path) -> None:
    """Spec tracerworks-dev#64: the Settings tab's switch says how a chantier
    starts, never what enters the base — off on the machine as in the project
    file, a pull request carrying another's work still waits for it."""
    from tracerworks.state_file import State, assign_project, load, save, tuned

    chain(hub)
    settings = settings_of(tmp_path)
    off = {"chains.early_start": False}
    save(settings.state_file, assign_project(State(), settings.slug, off))
    settings = tuned(
        dataclasses.replace(settings, early_start=True), load(settings.state_file)
    )
    assert settings.early_start is False
    queue = dataclasses.replace(settings.merge_queue, reuse=False)
    settings = dataclasses.replace(settings, merge_queue=queue)
    hub.clock += 30
    advance(GitHub(wire(hub), settings), settings, hub.clock)
    assert held(tmp_path) == {8: (7,)}
