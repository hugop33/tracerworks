"""The local reading (spec tracerworks-dev#45, ticket tracerworks-dev#48):
the workers, the
merge queue and the gauges every 5 s, read on the machine alone — never on
the network —, what GitHub says of them kept from the last full snapshot.

The claims under test: what a given local state and a given full snapshot
render — the same workers as the full snapshot when nothing moved —, and
the reading's rhythm on its own locks, a stuck full build never in its way.
"""

from __future__ import annotations

import copy
import json
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

from tests.tracerworks.fakes import ROOT, FakeRunner, recorded_world
from tests.tracerworks.test_machine_pass import machine_env, world
from tests.tracerworks.test_machine_workshop import failing_github, with_billing_token
from tests.tracerworks.test_serve import GOOD, SECRET, Clock, Spawner
from tests.tracerworks.test_snapshot import (
    FIELDS,
    NOW,
    REPO,
    github_world,
    snapshot,
    workers_of,
    world_settings,
)
from tests.tracerworks.test_usage import _worktree_logs
from tracerworks.build_cache import BuildCache
from tracerworks.cli import Env, live_local
from tracerworks.process import Result
from tracerworks.serve import Dashboard, LocalReading, SnapshotCache
from tracerworks.snapshot import (
    build_local,
    build_machine_local,
    build_machine_snapshot,
    kept_of,
    quick_snapshot,
    unread_specs,
)
from tracerworks.state_file import State

STATE = State(claude_weekly_used=42)


def offline(fake: FakeRunner) -> FakeRunner:
    """No `gh`, no `git fetch`: the network refused, loudly."""

    def refuse(argv: Sequence[str], stdin: bytes | None) -> Result:
        raise AssertionError(f"the network asked: {tuple(argv)}")

    fake.on("gh", prefix=True)(refuse)
    fake.calls.clear()
    return fake


def network(fake: FakeRunner) -> list[tuple[str, ...]]:
    return [
        c.argv
        for c in fake.calls
        if c.argv[0] == "gh" or (c.argv[0] == "git" and "fetch" in c.argv)
    ]


def local(
    fake: FakeRunner, tmp_path: Path, full: dict[str, Any] | None
) -> dict[str, Any]:
    settings = world_settings(tmp_path)
    env = Env(settings, runner=fake, now=lambda: NOW)
    return build_local(
        fake, settings, env.tmux, STATE, NOW, tmp_path / "projects", kept_of(full)
    )


@pytest.fixture
def full(tmp_path: Path) -> dict[str, Any]:
    _worktree_logs(tmp_path / "projects", ROOT / "501")
    return snapshot(github_world(recorded_world()), tmp_path)


def test_the_local_reading_asks_nothing_of_the_network(
    tmp_path: Path, full: dict[str, Any]
) -> None:
    fake = offline(github_world(recorded_world()))
    reading = local(fake, tmp_path, full)
    assert network(fake) == []
    assert sorted(workers_of(reading)) == [501, 510, 520, 530]
    assert reading["vps"]["memory_available_mb"] is not None
    assert "actions_quota" not in reading["vps"]  # GitHub's: the full snapshot's


def test_nothing_moved_the_workers_are_the_full_snapshot_s_phase_included(
    tmp_path: Path, full: dict[str, Any]
) -> None:
    """The two modes, compared: the same state reads the same — the phase
    by the same rule, the PR, the CI, the tickets, the question kept."""
    reading = local(offline(github_world(recorded_world())), tmp_path, full)
    assert reading["workers"] == full["workers"]
    for key in ("merge_queue", "order", "in_flight", "in_flight_limit"):
        assert reading[key] == full[key], key
    assert reading["sessions_readable"] is True


def test_a_worker_new_since_the_full_snapshot_is_shown_with_its_spec(
    tmp_path: Path, full: dict[str, Any]
) -> None:
    """tracerworks-dev#44: #501 started after the last full snapshot — it
    was queued then."""
    before = copy.deepcopy(full)
    [was] = [w for w in before["workers"] if w["spec"] == 501]
    before["workers"].remove(was)
    before["queue"] = [
        {
            "number": 501,
            "title": "Spec — the queued one",
            "excerpt": "Its problem.",
            "tickets": [],
            "done": 0,
            "total": 0,
        }
    ]
    reading = workers_of(
        local(offline(github_world(recorded_world())), tmp_path, before)
    )
    new = reading[501]
    assert (new["title"], new["excerpt"]) == ("Spec — the queued one", "Its problem.")
    assert new["state"] == was["state"] and new["phase"] == was["phase"]
    assert new["current_ticket"] is None and new["blocked_by"] is None
    assert new["tokens"] == was["tokens"]  # its own logs, read on the machine


def test_a_worker_new_and_unknown_to_github_has_no_title_never_a_wrong_one(
    tmp_path: Path, full: dict[str, Any]
) -> None:
    before = {**full, "workers": [w for w in full["workers"] if w["spec"] != 520]}
    reading = workers_of(
        local(offline(github_world(recorded_world())), tmp_path, before)
    )
    assert reading[520]["title"] is None and reading[520]["tickets"] is None
    assert reading[520]["spec_read"] == "pending"  # not read yet: no failure said


# --- a spec created and launched since the last full snapshot (#165) ---------------

OPEN_LIST = (
    "gh", "issue", "list", "-R", REPO, "--state", "open", "--limit", "1000",
    "--json", FIELDS,
)  # fmt: skip


def before_501(full: dict[str, Any]) -> dict[str, Any]:
    """The full snapshot read before #501 was created."""
    workers = [w for w in full["workers"] if w["spec"] != 501]
    return {**copy.deepcopy(full), "workers": workers}


def open_reads(fake: FakeRunner) -> int:
    return sum(c.argv == OPEN_LIST for c in fake.calls)


def test_the_local_reading_signals_the_specs_not_read_yet(
    tmp_path: Path, full: dict[str, Any]
) -> None:
    fake = offline(github_world(recorded_world()))
    assert unread_specs(local(fake, tmp_path, full)) == set()
    reading = local(fake, tmp_path, before_501(full))
    assert unread_specs(reading) == {("", 501)}
    machine = {"projects": [{**reading, "slug": "owner"}]}
    assert unread_specs(machine) == {("owner", 501)}


def test_a_chantier_just_launched_has_its_title_and_tickets_without_a_full_pass(
    tmp_path: Path, full: dict[str, Any]
) -> None:
    """The whole way: the local reading signals #501, the quick pass starts at
    once — half its pace away — and the next local reading has its card."""
    fake, clock, spawner = github_world(recorded_world()), Clock(), Spawner()
    settings = world_settings(tmp_path)
    env = Env(settings, runner=fake, now=lambda: NOW)
    caches: dict[str, BuildCache] = {}
    fulls: list[float] = []

    def build() -> dict[str, Any]:
        fulls.append(clock.now)
        return before_501(full)

    cache = SnapshotCache(
        build, clock, ttl=30, idle_ttl=150, spawn=spawner,
        quick=lambda last: quick_snapshot(fake, [settings], last, caches, NOW),
    )  # fmt: skip
    cache.warm()
    spawner.run()
    clock.now += 2
    assert workers_of(live_local(env, cache))[501]["spec_read"] == "pending"
    spawner.run()
    card = workers_of(live_local(env, cache))[501]
    [was] = [w for w in full["workers"] if w["spec"] == 501]
    assert card["spec_read"] == "read"
    assert (card["title"], card["excerpt"]) == (was["title"], was["excerpt"])
    assert [t["number"] for t in card["tickets"]] == [
        t["number"] for t in was["tickets"]
    ]
    assert card["total"] == was["total"]
    assert card["current_ticket"] == was["current_ticket"] is not None
    assert len(fulls) == 1 and not spawner.pending


def test_a_spec_github_refused_says_so_and_is_read_again_a_minute_later(
    tmp_path: Path, full: dict[str, Any]
) -> None:
    fake = github_world(recorded_world())
    settings, caches = world_settings(tmp_path), {"": BuildCache()}
    fake.answer(*OPEN_LIST, stdout="HTTP 502", returncode=1)

    def quick(last: dict[str, Any], at: float) -> dict[str, Any]:
        return quick_snapshot(fake, [settings], last, caches, at)[0]

    fake.calls.clear()
    part = quick(before_501(full), NOW)
    reading = local(fake, tmp_path, part)
    assert workers_of(reading)[501]["spec_read"] == "failed"
    assert unread_specs(reading) == set()  # the quick passes try again, at their pace
    part = quick(part, NOW + 59)
    assert open_reads(fake) == 1
    github_world(fake)
    part = quick(part, NOW + 60)
    assert open_reads(fake) == 2
    assert workers_of(local(fake, tmp_path, part))[501]["spec_read"] == "read"
    quick(part, NOW + 120)
    assert open_reads(fake) == 2  # read once, kept until the full pass


def test_a_spec_read_before_its_tickets_were_published_is_read_again(
    tmp_path: Path, full: dict[str, Any]
) -> None:
    """Queued without a ticket in the last full pass: its title shown at
    once, its tickets by the quick pass."""
    fake, settings = github_world(recorded_world()), world_settings(tmp_path)
    queued = {"number": 501, "title": "Spec — Queued", "tickets": [], "total": 0}
    before = {**before_501(full), "queue": [queued]}
    reading = local(fake, tmp_path, before)
    assert workers_of(reading)[501]["title"] == "Spec — Queued"
    assert unread_specs(reading) == {("", 501)}
    part, _ = quick_snapshot(fake, [settings], before, {}, NOW)
    card = workers_of(local(fake, tmp_path, part))[501]
    assert card["tickets"] and card["spec_read"] == "read"


def test_a_failed_full_pass_is_made_up_by_the_quick_one(tmp_path: Path) -> None:
    """The title known before stays; the tickets come back without waiting
    for the next full pass."""
    fake, settings = github_world(recorded_world()), world_settings(tmp_path)
    good = workers_of(snapshot(fake, tmp_path))
    fake.answer(*OPEN_LIST, stdout="HTTP 502", returncode=1)
    failed = snapshot(fake, tmp_path)
    github_world(fake)
    part, _ = quick_snapshot(fake, [settings], failed, {}, NOW)
    shown = workers_of(local(fake, tmp_path, part))
    for spec in (501, 510):
        assert shown[spec]["spec_read"] == "read"
        assert shown[spec]["title"] == good[spec]["title"] is not None
        assert shown[spec]["total"] == good[spec]["total"]


def test_a_full_snapshot_without_the_issues_says_the_reading_failed(
    tmp_path: Path,
) -> None:
    fake = github_world(recorded_world())
    fake.answer(*OPEN_LIST, stdout="HTTP 502", returncode=1)
    assert {w["spec_read"] for w in snapshot(fake, tmp_path)["workers"]} == {"failed"}


def test_a_worker_gone_since_is_gone(tmp_path: Path, full: dict[str, Any]) -> None:
    ghost = {**full["workers"][0], "spec": 777}
    before = {**full, "workers": [*full["workers"], ghost]}
    reading = workers_of(
        local(offline(github_world(recorded_world())), tmp_path, before)
    )
    assert 777 not in reading


def test_the_pr_and_the_ci_are_the_kept_readings(
    tmp_path: Path, full: dict[str, Any]
) -> None:
    """GitHub is not asked: the last full snapshot's pull request stands."""
    shown = workers_of(full)
    branch = next(
        w["branch"] for w in shown.values() if w["pull_request"] and w["branch"]
    )
    spec = next(s for s, w in shown.items() if w["branch"] == branch)
    before = copy.deepcopy(full)
    for pull in before["control"]["pull_requests"]:
        if pull["branch"] == branch:
            pull["ci"] = "failure"
    reading = workers_of(
        local(offline(github_world(recorded_world())), tmp_path, before)
    )
    assert reading[spec]["pull_request"]["ci"] == "failure"
    assert (
        reading[spec]["pull_request"]["number"] == shown[spec]["pull_request"]["number"]
    )


def test_without_any_full_snapshot_the_workers_are_read_github_unknown(
    tmp_path: Path,
) -> None:
    reading = workers_of(local(offline(github_world(recorded_world())), tmp_path, None))
    assert sorted(reading) == [501, 510, 520, 530]
    assert all(
        w["title"] is None and w["pull_request"] is None for w in reading.values()
    )


def test_the_reading_says_which_full_snapshot_it_stands_on(
    tmp_path: Path, full: dict[str, Any]
) -> None:
    """The page lays it over that one, never over a newer one: its PRs and
    CIs would come back for 5 s."""
    from tracerworks.cli import local_of

    fake = offline(github_world(recorded_world()))
    env = Env(world_settings(tmp_path), runner=fake, now=lambda: NOW)
    assert local_of(env, full)["over"] == full["generated_at"]
    assert local_of(env, None)["over"] is None


# --- a machine of two projects ---------------------------------------------------


def test_a_machine_each_project_its_workers_the_counters_right(tmp_path: Path) -> None:
    fake = failing_github(world({"owner": [501], "other": [12]}, {}))
    env = machine_env(tmp_path, fake, other_bound=None)
    served = with_billing_token(env.served, tmp_path)
    full = build_machine_snapshot(
        fake, served, State(max_workers=2), NOW, tmp_path / "projects",
        billing=lambda url, token: (500, b""),
    )  # fmt: skip
    fake.calls.clear()
    reading = build_machine_local(
        fake, served, State(max_workers=2), NOW, tmp_path / "projects",
        {p["slug"]: kept_of(p) for p in full["projects"]},
    )  # fmt: skip
    assert [c for c in fake.calls if c.argv[0] == "gh"] == []
    owner, other = reading["projects"]
    assert (owner["slug"], [w["spec"] for w in owner["workers"]]) == ("owner", [501])
    assert (other["slug"], [w["spec"] for w in other["workers"]]) == ("other", [12])
    machine = reading["machine"]
    for key in ("in_flight", "in_flight_limit", "sessions", "max_workers"):
        assert machine[key] == full["machine"][key], key
    assert (machine["in_flight"], machine["sessions"]) == (2, 2)
    for got, was in zip(reading["projects"], full["projects"], strict=True):
        assert got["workers"] == was["workers"]
        assert got["in_flight"] == was["in_flight"]


# --- its rhythm: on demand, its own locks ------------------------------------------


class Builds:
    def __init__(self) -> None:
        self.count = 0

    def __call__(self) -> dict[str, Any]:
        self.count += 1
        return {"workers": [], "build": self.count}


def test_two_requests_within_two_seconds_build_once() -> None:
    clock, builds = Clock(), Builds()
    reading = LocalReading(builds, clock, timer=lambda: 0.0)
    first = json.loads(reading.get())
    clock.now += 1.9
    assert json.loads(reading.get()) == first
    assert builds.count == 1
    assert (first["read_at"], first["took_ms"]) == (1000.0, 0)
    clock.now += 0.1
    assert json.loads(reading.get())["build"] == 2


def test_nobody_asks_nothing_is_built() -> None:
    builds = Builds()
    LocalReading(builds, Clock())
    assert builds.count == 0


def test_its_duration_is_said_in_milliseconds() -> None:
    ticks = iter([10.0, 10.0042])
    reading = LocalReading(Builds(), Clock(), timer=lambda: next(ticks))
    assert json.loads(reading.get())["took_ms"] == 4


def test_a_request_during_a_build_gets_the_last_reading() -> None:
    clock = Clock()
    entered, release = threading.Event(), threading.Event()
    count = [0]

    def build() -> dict[str, Any]:
        count[0] += 1
        if count[0] == 2:
            entered.set()
            assert release.wait(5)
        return {"build": count[0]}

    reading = LocalReading(build, clock)
    reading.get()
    clock.now += 2
    slow = threading.Thread(target=reading.get)
    slow.start()
    assert entered.wait(5)
    assert json.loads(reading.get())["build"] == 1  # not waiting for the second
    release.set()
    slow.join(5)
    assert json.loads(reading.get())["build"] == 2


def test_a_stuck_full_build_never_holds_the_local_reading(tmp_path: Path) -> None:
    """tracerworks-dev#44: the snapshot stuck on GitHub; the workers still move."""
    clock, stuck = Clock(), threading.Event()

    def never_hands_back(job: Callable[[], None]) -> None:
        stuck.wait()

    cache = SnapshotCache(
        Builds(), clock, store=tmp_path / "s.json", spawn=never_hands_back
    )
    warming = threading.Thread(target=cache.warm, daemon=True)
    warming.start()  # its spawn never hands back
    reading = LocalReading(lambda: {"over": cache.last()}, clock)
    dashboard = Dashboard(SECRET, cache, clock, local=reading)
    started = time.monotonic()
    answer = dashboard.handle("GET", "/local.json", GOOD)
    assert time.monotonic() - started < 1
    assert answer.status == 200 and json.loads(answer.body)["over"] is None
    stuck.set()


def test_the_route_is_behind_the_password_and_says_a_failure() -> None:
    clock = Clock()

    def broken() -> dict[str, Any]:
        raise RuntimeError("tmux gone")

    cache = SnapshotCache(Builds(), clock)
    dashboard = Dashboard(SECRET, cache, clock, local=LocalReading(broken, clock))
    assert dashboard.handle("GET", "/local.json", None).status == 401
    failed = dashboard.handle("GET", "/local.json", GOOD)
    assert failed.status == 503 and b"tmux gone" in failed.body


def test_a_chantier_the_queue_merged_stays_done_in_the_local_reading(
    tmp_path: Path,
) -> None:
    """Spec tracerworks-dev#88: the full snapshot no longer shows #815 open
    once the queue merged it — the local reading keeps #520's card done with
    its pull request (#84), its session closed and never parked: only its
    card names #815 still."""
    from tests.tracerworks.fakes import recorded_settings
    from tests.tracerworks.queue_world import left
    from tests.tracerworks.test_snapshot import green_815

    left(recorded_settings(tmp_path), 815)
    full = snapshot(green_815(), tmp_path)
    assert 815 not in [p["number"] for p in full["control"]["pull_requests"]]
    card = workers_of(full)[520]
    assert (card["phase"], card["pull_request"]["number"]) == ("done", 815)
    reading = workers_of(local(offline(green_815()), tmp_path, full))[520]
    assert reading["phase"] == "done"
    assert reading["pull_request"] == card["pull_request"]
