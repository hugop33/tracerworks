"""The queue, live (spec tracerworks-dev#176): while someone watches, a spec
labelled for launch reaches QUEUE in ten seconds, for a conditional request
GitHub answers 304 while nothing changes.

`GitHub` answers as it does: the issue list as it stands, an ETag for each
state of the labelled list, exit 1 on a 304. The whole way is under test — the
watch, the cache and `serve`'s own runner — on an injected clock.
"""

from __future__ import annotations

import io
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from tests.tracerworks.fakes import FakeRunner, recorded_world
from tests.tracerworks.test_machine_pass import machine_env, world
from tests.tracerworks.test_machine_workshop import failing_github
from tests.tracerworks.test_serve import Clock, Spawner
from tests.tracerworks.test_snapshot import (
    NOW,
    github_world,
    issue,
    snapshot,
    world_settings,
)
from tracerworks.build_cache import BuildCache
from tracerworks.cli import serve_runner
from tracerworks.process import Result
from tracerworks.queue_watch import QUEUE_EVERY, QueueWatch
from tracerworks.serve import IDLE_AFTER, SnapshotCache
from tracerworks.settings import Settings
from tracerworks.snapshot import (
    build_machine_snapshot,
    part_of,
    queue_columns,
    with_columns,
)
from tracerworks.state_file import State

READY = "ready-for-agent"
LAUNCH = "to-launch"


class GitHub:
    """The open issues of each repository, as `gh` gives them."""

    def __init__(self, fake: FakeRunner, *repos: str) -> None:
        self.fake = fake
        self.labels: dict[str, dict[int, set[str]]] = {}
        self.down = False
        #: each ticket's spec
        self.parents: dict[int, int] = {}
        for repo in repos:
            self.labels[repo] = {600: {READY, "spec"}, 610: {READY, "spec", LAUNCH}}
            fake.on("gh", "issue", "list", "-R", repo, "--state", "open", prefix=True)(
                lambda argv, stdin: self._open(argv[4])
            )
            fake.on(
                "gh", "issue", "list", "-R", repo, "--state", "closed", prefix=True
            )(Result(0, "[]", ""))
        fake.on("gh", "api", "-i", prefix=True)(self._labelled)

    def _open(self, repo: str) -> Result:
        if self.down:
            return Result(1, "", "HTTP 502")
        found = self.labels[repo].items()
        listed = [
            issue(n, f"Spec {n}", self._body(n), (*labels,)) for n, labels in found
        ]
        return Result(0, json.dumps(listed), "")

    def _body(self, number: int) -> str:
        parent = self.parents.get(number)
        return f"Parent : #{parent}" if parent else ""

    def _labelled(self, argv: Sequence[str], stdin: bytes | None) -> Result:
        if self.down:
            return Result(1, "", "error connecting to api.github.com")
        repo = argv[3].removeprefix("repos/").split("/issues")[0]
        found = {n: ls for n, ls in self.labels[repo].items() if {READY, LAUNCH} <= ls}
        etag = f'W/"{json.dumps({n: sorted(ls) for n, ls in found.items()})}"'
        if f"If-None-Match: {etag}" in argv:
            head = "HTTP/2.0 304 Not Modified\r\n\r\n"
            return Result(1, head, "gh: HTTP 304")
        head = f"HTTP/2.0 200 OK\r\nEtag: {etag}\r\n\r\n"
        return Result(0, f"{head}{sorted(found)}\n", "")

    def asked(self, *argv: str) -> list[str]:
        """The repositories asked with `argv`, in order."""
        calls = self.fake.ran(*argv)
        if argv[:3] == ("gh", "api", "-i"):
            return [c.argv[3].split("/issues")[0][len("repos/") :] for c in calls]
        return [c.argv[4] for c in calls if "open" in c.argv]


class Workshop:
    """`serve`'s cache and its queue watch, over two projects."""

    def __init__(self, tmp_path: Path, down: bool = False) -> None:
        self.fake = failing_github(world({}, {}))
        self.github = GitHub(self.fake, "owner/repo", "other/repo")
        self.github.down = down
        self.env = machine_env(tmp_path, self.fake, other_bound=None)
        self.clock, self.spawner = Clock(), Spawner()
        self.run = serve_runner(self.fake, self.clock, io.StringIO())
        self.caches: dict[str, BuildCache] = {}
        self.published: list[str] = []
        self.said: list[str] = []
        #: what a full pass under way read before the test's change
        self.read_before: dict[str, Any] | None = None
        self.tmp_path = tmp_path
        self.cache = SnapshotCache(
            self.build, self.clock, spawn=self.spawner, ttl=300, idle_ttl=600,
            published=self.published.append,
        )  # fmt: skip
        self.watch = QueueWatch(
            self.run, self.env.served.projects, self.cache, self.columns,
            lambda p: p.slug in self.caches and self.caches[p.slug].read_in_full,
            self.clock, self.said.append,
        )  # fmt: skip
        self.cache.answer()
        self.spawner.run()
        self.step()  # the first lists, each read once
        self.fake.calls.clear()
        self.published.clear()

    def build(self) -> dict[str, Any]:
        if self.read_before is not None:
            return self.read_before
        return build_machine_snapshot(
            self.run, self.env.served, State(), self.clock(), self.tmp_path,
            self.caches,
        )  # fmt: skip

    def columns(self, p: Settings, part: Any) -> dict[str, Any] | None:
        return queue_columns(
            self.run, self.env.served.projects, p.slug, part, State(), self.clock(),
            self.caches[p.slug],
        )  # fmt: skip

    def step(self, after: float = QUEUE_EVERY) -> None:
        self.clock.now += after
        self.watch.step()

    def queue(self, slug: str = "owner") -> list[int]:
        return [s["number"] for s in self.part(slug)["queue"]]

    def waiting(self, slug: str = "owner") -> list[int]:
        return [s["number"] for s in self.part(slug)["waiting"]["specs"]]

    def part(self, slug: str) -> Any:
        return part_of(json.loads(self.cache.answer().plain()), slug)


@pytest.fixture
def shop(tmp_path: Path) -> Workshop:
    return Workshop(tmp_path)


def labels(shop: Workshop, spec: int, repo: str = "owner/repo") -> set[str]:
    return shop.github.labels[repo][spec]


def test_an_unchanged_list_reads_and_publishes_nothing(shop: Workshop) -> None:
    for _ in range(3):
        shop.step()
    assert shop.github.asked("gh", "api", "-i") == ["owner/repo", "other/repo"] * 3
    assert len([c for c in shop.fake.calls if c.argv[0] == "gh"]) == 6
    assert not shop.published and not shop.said  # exit 1, never a failure


def test_a_spec_labelled_enters_the_queue_and_leaves_waiting_at_once(
    shop: Workshop,
) -> None:
    assert (shop.queue(), shop.waiting()) == ([610], [600])
    before = json.loads(shop.cache.answer().plain())["built_at"]
    labels(shop, 600).add(LAUNCH)
    shop.step()
    assert (shop.queue(), shop.waiting()) == ([600, 610], [])
    assert [s["rank"] for s in shop.part("owner")["queue"]] == [1, 2]
    [said] = shop.published  # once; the page reads again on a new `built_at`
    assert 0 < json.loads(said)["built_at"] - before < 0.01
    labels(shop, 600).remove(LAUNCH)
    shop.step()
    assert (shop.queue(), shop.waiting()) == ([610], [600])
    assert len(shop.published) == 2


def test_a_spec_closed_leaves_and_a_priority_reorders(shop: Workshop) -> None:
    labels(shop, 600).add(LAUNCH)
    shop.step()
    labels(shop, 610).add(shop.env.settings.priority_label)
    shop.step()
    assert shop.queue() == [610, 600]
    del shop.github.labels["owner/repo"][600]
    shop.step()
    assert (shop.queue(), shop.waiting()) == ([610], [])


def test_only_the_project_whose_queue_changed_is_read_again(shop: Workshop) -> None:
    labels(shop, 600, "other/repo").add(LAUNCH)
    shop.step()
    assert shop.github.asked("gh", "issue", "list") == ["other/repo"]
    assert (shop.queue("owner"), shop.queue("other")) == ([610], [600, 610])


def test_nobody_watching_asks_nothing_the_first_visit_asks_at_once(
    shop: Workshop,
) -> None:
    shop.clock.now += IDLE_AFTER
    for _ in range(30):
        shop.step()
    assert not shop.fake.calls
    labels(shop, 600).add(LAUNCH)
    shop.cache.answer()
    shop.step(after=1)
    assert shop.queue() == [600, 610]


def test_a_full_pass_begun_before_the_change_does_not_bring_the_old_queue_back(
    shop: Workshop,
) -> None:
    shop.read_before = shop.build()
    shop.cache.renew()
    labels(shop, 600).add(LAUNCH)
    shop.step()
    shop.spawner.run()
    assert (shop.queue(), shop.waiting()) == ([600, 610], [])


def test_a_label_put_then_taken_off_within_the_kept_reads_ends_right(
    shop: Workshop,
) -> None:
    """`read_once` keeps a read 30 s by its command line: the third request
    here is the first one's, word for word — its answer kept would say the
    list changed."""
    labels(shop, 600).add(LAUNCH)
    shop.step()
    assert shop.queue() == [600, 610]
    labels(shop, 600).remove(LAUNCH)
    shop.step()
    assert shop.queue() == [610]
    shop.step()
    assert shop.queue() == [610]
    assert shop.github.asked("gh", "issue", "list") == ["owner/repo"] * 2


def test_a_label_only_the_full_pass_saw_leaves_the_queue_too(shop: Workshop) -> None:
    """Put and taken off between two requests: each one a 304."""
    labels(shop, 600).add(LAUNCH)
    shop.cache.renew()
    shop.spawner.run()
    assert shop.queue() == [600, 610]
    labels(shop, 600).remove(LAUNCH)
    shop.step()
    assert shop.queue() == [610]


def test_a_failing_github_keeps_the_queue_and_is_asked_again(shop: Workshop) -> None:
    labels(shop, 600).add(LAUNCH)
    shop.github.down = True
    shop.step()
    shop.step()
    assert shop.queue() == [610] and not shop.published
    assert len(shop.said) == 2, "each project's failure said once"
    shop.github.down = False
    shop.step()
    assert shop.queue() == [600, 610]


def test_a_ticket_closed_since_the_full_pass_counts_as_done(shop: Workshop) -> None:
    """A tranche merged: its ticket closed, the launch label off — the spec
    waits for the operator's word, and says so at once."""
    shop.github.parents = {611: 610, 612: 610}
    shop.github.labels["owner/repo"] |= {611: set(), 612: set()}
    shop.cache.renew()
    shop.spawner.run()
    del shop.github.labels["owner/repo"][611]
    labels(shop, 610).remove(LAUNCH)
    shop.step()
    [spec] = [s for s in shop.part("owner")["waiting"]["specs"] if s["number"] == 610]
    assert (spec["done"], spec["total"], spec["waits_launch"]) == (1, 2, True)


def test_issues_unread_by_the_first_full_pass_are_read_by_the_watch(
    tmp_path: Path,
) -> None:
    shop = Workshop(tmp_path, down=True)
    assert shop.part("owner")["queue"] is None
    assert shop.part("owner")["github"]["issues"] == "unknown"
    shop.github.down = False
    shop.step()
    assert shop.queue() == [610]
    assert shop.part("owner")["github"]["issues"] == "ok"


def test_one_project_s_columns_are_the_full_pass_s_own(tmp_path: Path) -> None:
    """A machine of one project: its snapshot has no `projects`."""
    fake, settings, kept = (
        github_world(recorded_world()), world_settings(tmp_path), BuildCache(),
    )  # fmt: skip
    full = snapshot(fake, tmp_path, closed=kept.closed)
    state = State(claude_weekly_used=42)
    read = queue_columns(fake, [settings], settings.slug, full, state, NOW, kept)
    assert read == {k: full[k] for k in ("queue", "waiting", "labelled", "relauncher")}
    assert with_columns(full, settings.slug, read) is full
    old = {**full, "queue": [], "labelled": []}
    assert with_columns(old, settings.slug, read) == full
