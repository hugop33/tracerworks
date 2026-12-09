"""Which deployment put a merged pull request in production (spec tracerworks-dev#38).

A pull request is in prod when a successful deployment of its project carries
a commit that contains its merge commit — its content, never its date. The
parentage is read in the project's main clone (`git_world`: GitHub's side, a
working copy, tracerworks's clone that only fetches); a commit missing there is
fetched once, then the answer is « unknown », never « in prod ».
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from tests.tracerworks.fakes import FakeRunner
from tests.tracerworks.git_world import Repos, git
from tracerworks import prod, store
from tracerworks.process import run_process

REPO = "owner/repo"
OTHER = "owner/other"
T = 1_790_000_000
MIN = 60
GONE = "0123456789abcdef0123456789abcdef01234567"


@pytest.fixture
def repos(tmp_path: Path) -> Repos:
    return Repos(tmp_path / "git")


@pytest.fixture
def db(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    with closing(store.connect(tmp_path / "f.sqlite3")) as base:
        yield base


def clone_of(repos: Repos) -> prod.Clone:
    return prod.Clone(run_process, repos.clone, "origin")


def merged(db: sqlite3.Connection, number: int, commit: str | None, at: int,
           project: str = REPO) -> None:  # fmt: skip
    store.insert(db, "pull_merged", [{"project": project, "number": number,
        "title": f"PR {number}", "branch": f"b{number}", "merged_at": at,
        "url": f"https://github.com/{project}/pull/{number}",
        "merge_commit": commit}])  # fmt: skip


def deployed(db: sqlite3.Connection, run_id: int, sha: str, at: int,
             project: str = REPO) -> None:  # fmt: skip
    store.insert(db, "deployment", [{"project": project, "run_id": run_id,
        "head_sha": sha, "at": at,
        "url": f"https://github.com/{project}/actions/runs/{run_id}"}])  # fmt: skip


def answer(db: sqlite3.Connection, number: int, at: int = T) -> prod.Answer:
    return prod.answers(db, REPO, {number: at})[number]


# --- the rule: content, never the date ------------------------------------------------


def test_a_merge_the_deployed_commit_contains_is_in_prod_at_its_deployment(
    db: sqlite3.Connection, repos: Repos
) -> None:
    one = repos.commit("PR 1", branch="main")
    head = repos.commit("PR 2", branch="main")
    merged(db, 1, one, T)
    merged(db, 2, head, T + MIN)
    deployed(db, 300, head, T + 10 * MIN)
    assert prod.settle(db, REPO, clone_of(repos)) == 2
    for number in (1, 2):
        assert answer(db, number) == prod.Answer(prod.IN_PROD, T + 10 * MIN, head)


def test_a_merge_during_a_deployment_is_not_in_it(
    db: sqlite3.Connection, repos: Repos
) -> None:
    """The deployment left from the commit of before; the merge came while it
    ran: it finished after the merge, and still does not carry it. The rule of
    before (« a deployment finished after the merge ») said in prod."""
    start = repos.commit("PR 1", branch="main")
    during = repos.commit("PR 2", branch="main")
    merged(db, 1, start, T)
    merged(db, 2, during, T + 2 * MIN)
    deployed(db, 300, start, T + 5 * MIN)  # left at T + MIN, ran 4 minutes
    prod.settle(db, REPO, clone_of(repos))
    assert answer(db, 1).state == prod.IN_PROD
    assert answer(db, 2) == prod.Answer(prod.NOT_YET)


def test_the_first_deployment_that_contains_it_wins(
    db: sqlite3.Connection, repos: Repos
) -> None:
    first = repos.commit("PR 1", branch="main")
    second = repos.commit("PR 2", branch="main")
    merged(db, 1, first, T)
    merged(db, 2, second, T + MIN)
    deployed(db, 300, first, T + 5 * MIN)
    deployed(db, 301, second, T + 20 * MIN)
    prod.settle(db, REPO, clone_of(repos))
    assert answer(db, 1) == prod.Answer(prod.IN_PROD, T + 5 * MIN, first)
    assert answer(db, 2) == prod.Answer(prod.IN_PROD, T + 20 * MIN, second)


def test_a_deployment_of_an_old_commit_marks_only_what_it_contains(
    db: sqlite3.Connection, repos: Repos
) -> None:
    old = repos.commit("PR 1", branch="main")
    new = repos.commit("PR 2", branch="main")
    merged(db, 1, old, T)
    merged(db, 2, new, T + MIN)
    deployed(db, 300, old, T + 30 * MIN)  # a rollback, or a re-run of the old one
    prod.settle(db, REPO, clone_of(repos))
    assert answer(db, 1).state == prod.IN_PROD
    assert answer(db, 2).state == prod.NOT_YET


def test_a_deployment_of_another_project_says_nothing_of_this_one(
    db: sqlite3.Connection, repos: Repos
) -> None:
    head = repos.commit("PR 1", branch="main")
    merged(db, 1, head, T)
    deployed(db, 300, head, T + 5 * MIN, project=OTHER)
    prod.settle(db, REPO, clone_of(repos))
    assert answer(db, 1).state == prod.NOT_YET


# --- what cannot be read is « unknown », never « in prod » ---------------------------


def test_a_commit_pushed_since_the_clone_was_fetched_is_fetched_once(
    db: sqlite3.Connection, repos: Repos
) -> None:
    head = repos.commit("PR 1", branch="main")  # on GitHub, not in the clone yet
    merged(db, 1, head, T)
    deployed(db, 300, head, T + 5 * MIN)
    prod.settle(db, REPO, clone_of(repos))
    assert answer(db, 1).state == prod.IN_PROD


def test_a_commit_missing_after_the_fetch_is_unknown(
    db: sqlite3.Connection, repos: Repos
) -> None:
    head = repos.commit("PR 1", branch="main")
    merged(db, 1, GONE, T)
    deployed(db, 300, head, T + 5 * MIN)
    prod.settle(db, REPO, clone_of(repos))
    assert answer(db, 1) == prod.Answer(prod.UNKNOWN)


def test_a_missing_commit_is_fetched_for_once_and_within_a_bound() -> None:
    fake = FakeRunner()
    fake.answer("git", "-C", "/clone", "merge-base", prefix=True, returncode=128)
    fake.answer("git", "-C", "/clone", "cat-file", "-e", f"{'a' * 40}^{{commit}}")
    fake.answer("git", "-C", "/clone", "cat-file", prefix=True, returncode=1)
    fake.answer("timeout", prefix=True)
    clone = prod.Clone(fake, Path("/clone"), "origin")
    assert clone.contains("a" * 40, "b" * 40) is None
    assert clone.contains("a" * 40, "b" * 40) is None, "the same one: not again"
    fetches = [c.argv for c in fake.calls if "fetch" in c.argv]
    assert fetches == [
        ("timeout", str(prod.FETCH_SECONDS), "git", "-C", "/clone", "fetch",
         "--quiet", "origin")
    ]  # fmt: skip
    assert clone.contains("a" * 40, "c" * 40) is None
    assert len([c for c in fake.calls if "fetch" in c.argv]) == 2, "a new one, once"


def test_a_merge_with_no_commit_known_is_unknown_once_a_deployment_followed(
    db: sqlite3.Connection, repos: Repos
) -> None:
    head = repos.commit("PR 1", branch="main")
    merged(db, 1, None, T)
    merged(db, 2, None, T + 10 * MIN)
    deployed(db, 300, head, T + 5 * MIN)
    prod.settle(db, REPO, clone_of(repos))
    assert answer(db, 1).state == prod.UNKNOWN
    assert answer(db, 2).state == prod.NOT_YET, "no deployment ended after it"


def test_an_unreadable_deployment_is_passed_over_for_one_that_contains_it(
    db: sqlite3.Connection, repos: Repos
) -> None:
    """A deployment whose commit is gone for good (a force-push): the next one
    that contains the merge says « in prod »; none after it: unknown."""
    head = repos.commit("PR 1", branch="main")
    merged(db, 1, head, T)
    deployed(db, 300, GONE, T + 5 * MIN)
    prod.settle(db, REPO, clone_of(repos))
    assert answer(db, 1).state == prod.UNKNOWN
    deployed(db, 301, head, T + 10 * MIN)
    prod.settle(db, REPO, clone_of(repos))
    assert answer(db, 1) == prod.Answer(prod.IN_PROD, T + 10 * MIN, head)


def test_a_pull_request_the_base_has_not_recorded_yet(
    db: sqlite3.Connection,
) -> None:
    deployed(db, 300, GONE, T + 5 * MIN)
    asked = prod.answers(db, REPO, {7: T + 10 * MIN, 8: T})
    assert asked[7].state == prod.NOT_YET, "no deployment ended after its merge"
    assert asked[8].state == prod.UNKNOWN


# --- kept: « in prod » never changes; « not yet » read again at a new deployment ------


def test_an_answer_in_prod_is_kept_and_not_computed_again(
    db: sqlite3.Connection, repos: Repos
) -> None:
    head = repos.commit("PR 1", branch="main")
    git(repos.clone, "fetch", "--quiet", "origin")
    merged(db, 1, head, T)
    deployed(db, 300, head, T + 5 * MIN)
    prod.settle(db, REPO, clone_of(repos))
    fake = FakeRunner()  # any git call would fail the test
    deployed(db, 301, head, T + 20 * MIN)
    assert prod.settle(db, REPO, prod.Clone(fake, repos.clone, "origin")) == 0
    assert fake.calls == []
    assert answer(db, 1).at == T + 5 * MIN


def test_not_yet_is_read_again_at_a_new_deployment_only(
    db: sqlite3.Connection, repos: Repos
) -> None:
    old = repos.commit("PR 0", branch="main")
    head = repos.commit("PR 1", branch="main")
    git(repos.clone, "fetch", "--quiet", "origin")
    merged(db, 1, head, T)
    deployed(db, 300, old, T + 5 * MIN)
    clone = clone_of(repos)
    prod.settle(db, REPO, clone)
    assert answer(db, 1).state == prod.NOT_YET
    fake = FakeRunner()
    assert prod.settle(db, REPO, prod.Clone(fake, repos.clone, "origin")) == 0
    assert fake.calls == [], "no new deployment: nothing read again"
    deployed(db, 301, head, T + 30 * MIN)
    assert prod.settle(db, REPO, clone) == 1
    assert answer(db, 1) == prod.Answer(prod.IN_PROD, T + 30 * MIN, head)


# --- the history of before -------------------------------------------------------


def test_migration_35_gives_the_merged_prs_of_before_their_deployment_by_date(
    tmp_path: Path,
) -> None:
    """Their merge commit is not known: the first deployment that ended after
    the merge, once: opened again, nothing changes."""
    path = tmp_path / "f.sqlite3"
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        for statements in store.MIGRATIONS[:34]:
            for statement in statements:
                db.execute(statement)
        db.execute("PRAGMA user_version = 34")
        for number, at in ((1, T), (2, T + 20 * MIN)):
            db.execute(
                "INSERT INTO pull_merged (project, number, title, branch,"
                " merged_at, url) VALUES (?, ?, '', '', ?, '')",
                (REPO, number, at),
            )
        db.execute(
            "INSERT INTO deployment VALUES (?, 300, 'abc', ?, '')", (REPO, T + 5 * MIN)
        )
    with closing(store.connect(path)) as db:
        assert store.version(db) == store.SCHEMA_VERSION
        assert answer(db, 1) == prod.Answer(prod.IN_PROD, T + 5 * MIN, "abc")
        assert answer(db, 2, T + 20 * MIN).state == prod.NOT_YET
        rows = db.execute(
            "SELECT number, merge_commit, prod_at FROM pull_merged ORDER BY number"
        ).fetchall()
        assert rows == [(1, None, T + 5 * MIN), (2, None, None)]
    with closing(store.connect(path)) as db:
        assert db.execute("SELECT count(*) FROM pull_merged").fetchone() == (2,)
        assert answer(db, 1).at == T + 5 * MIN


def test_not_yet_judged_before_a_deployment_it_could_not_read_is_unknown(
    db: sqlite3.Connection, repos: Repos
) -> None:
    """A newer deployment whose commit is not in the clone: the « not yet »
    judged before it no longer holds — unknown, until it is read."""
    old = repos.commit("PR 0", branch="main")
    head = repos.commit("PR 1", branch="main")
    git(repos.clone, "fetch", "--quiet", "origin")
    merged(db, 1, head, T)
    deployed(db, 300, old, T + 5 * MIN)
    clone = clone_of(repos)
    prod.settle(db, REPO, clone)
    assert answer(db, 1).state == prod.NOT_YET
    deployed(db, 301, GONE, T + 30 * MIN)
    prod.settle(db, REPO, clone)
    assert answer(db, 1).state == prod.UNKNOWN
