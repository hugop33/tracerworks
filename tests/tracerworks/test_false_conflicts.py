"""A conflict GitHub sees and git merges: tracerworks merges it itself (spec
tracerworks-dev#95).

Real git repositories: GitHub's side (a bare `origin`), a working copy where
the test writes commits, tracerworks's main clone, and the chantier's worktree
of that clone. The case of 01/12 is replayed: a branch CHAINED on a parent
merged the base, then the parent merged — two merge bases. GitHub (faked)
says `CONFLICTING`; git merges: tracerworks pushes a merge commit with two
parents, says it once per head, and brings the clean worktree to it.
"""

from __future__ import annotations

import sqlite3
import subprocess
from collections.abc import Iterator, Sequence
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests.tracerworks.fakes import FakeRunner, recorded_settings
from tracerworks import ci_revival, false_conflicts, store
from tracerworks.false_conflicts import Clone, Who
from tracerworks.merge_queue import GitHub
from tracerworks.process import Result, run_process
from tracerworks.settings import Settings

T0 = 1_790_000_000
PULL = 2900
CHILD = "agent/2859-child"
PARENT = "agent/2857-parent"


def git(where: Path, *argv: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(where), *argv], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


class Shop:
    """origin, the test's working copy, tracerworks's clone and #2859's worktree."""

    def __init__(self, root: Path) -> None:
        self.origin, self.work = root / "origin", root / "work"
        self.clone, self.worktree = root / "clone", root / "wt" / "2859"
        subprocess.run(
            ["git", "init", "--quiet", "--bare", "-b", "main", str(self.origin)],
            check=True,
        )
        subprocess.run(
            ["git", "init", "--quiet", "-b", "main", str(self.work)], check=True
        )
        identity(self.work)
        git(self.work, "remote", "add", "origin", str(self.origin))
        self.commit("start", "main", {"src/app.py": "a = 1\n", "README.md": "v1\n"})
        subprocess.run(
            ["git", "clone", "--quiet", str(self.origin), str(self.clone)], check=True
        )
        identity(self.clone)

    def commit(self, message: str, branch: str, files: dict[str, str]) -> str:
        if git(self.work, "symbolic-ref", "--short", "HEAD") != branch:
            git(self.work, "checkout", "--quiet", branch)
        for name, text in files.items():
            path = self.work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        git(self.work, "add", "-A")
        git(self.work, "commit", "--quiet", "-m", message)
        git(self.work, "push", "--quiet", "--force", "origin", f"HEAD:{branch}")
        return git(self.work, "rev-parse", "HEAD")

    def branch(self, name: str, at: str) -> None:
        git(self.work, "checkout", "--quiet", "-b", name, at)

    def merge(self, source: str, into: str) -> str:
        git(self.work, "checkout", "--quiet", into)
        git(self.work, "merge", "--quiet", "--no-ff", "--no-edit", source)
        git(self.work, "push", "--quiet", "origin", f"HEAD:{into}")
        return git(self.work, "rev-parse", "HEAD")

    def open_worktree(self, branch: str = CHILD) -> None:
        git(self.clone, "fetch", "--quiet", "origin")
        git(self.clone, "worktree", "add", "--quiet", "-b", branch,
            str(self.worktree), f"origin/{branch}")  # fmt: skip

    def remote(self, branch: str) -> str:
        return git(self.origin, "rev-parse", f"refs/heads/{branch}")


def identity(where: Path) -> None:
    for key, value in (("user.name", "t"), ("user.email", "t@t"),
                       ("commit.gpgsign", "false")):  # fmt: skip
        git(where, "config", key, value)


def crossed(shop: Shop) -> str:
    """01/12: #2859 chained on #2857, merged `main`; then #2857 merged.
    Returns the head GitHub calls in conflict."""
    shop.branch(PARENT, "main")
    shop.commit("parent", PARENT, {"src/parent.py": "p = 1\n"})
    shop.branch(CHILD, PARENT)
    shop.commit("child", CHILD, {"src/child.py": "c = 1\n"})
    shop.commit("other", "main", {"src/other.py": "o = 1\n"})
    head = shop.merge("main", CHILD)  # the child merged the base
    shop.merge(PARENT, "main")  # the queue merged the parent: #2868
    return head


class World:
    def __init__(self, settings: Settings) -> None:
        self.comments: list[tuple[str, str]] = []
        fake = FakeRunner()
        fake.on("gh", "pr", "comment", prefix=True)(self._comment)
        self.gh = GitHub(fake, settings)

    def _comment(self, call: Sequence[str], stdin: bytes | None) -> Result:
        self.comments.append((call[3], (stdin or b"").decode()))
        return Result(0, "", "")


@pytest.fixture
def shop(tmp_path: Path) -> Shop:
    return Shop(tmp_path / "git")


@pytest.fixture
def settings(tmp_path: Path, shop: Shop) -> Settings:
    return replace(recorded_settings(tmp_path), repo_dir=shop.clone)


@pytest.fixture
def db(settings: Settings) -> Iterator[sqlite3.Connection]:
    with closing(store.connect(settings.history_db)) as base:
        yield base


def settle(
    db: sqlite3.Connection,
    settings: Settings,
    world: World,
    head: str,
    who: Who,
    *,
    runner: Any = run_process,
    at: int = 0,
) -> false_conflicts.Settled:
    clone = Clone(runner, settings.repo_dir, "origin", "main")
    return false_conflicts.settle(
        db, clone, world.gh, settings, PULL, CHILD, head, who, T0 + at
    )


def parents(where: Path, sha: str) -> list[str]:
    return git(where, "rev-list", "--parents", "-n", "1", sha).split()[1:]


def test_the_case_of_01_12_is_merged_by_tracerworks_and_its_worktree_follows(
    db: sqlite3.Connection, settings: Settings, shop: Shop
) -> None:
    head = crossed(shop)
    shop.open_worktree()
    assert len(git(shop.clone, "merge-base", "--all", "origin/main", head).split()) == 2
    world = World(settings)

    done = settle(db, settings, world, head, Who(False, shop.worktree))

    assert done.settled
    merge = shop.remote(CHILD)
    assert parents(shop.origin, merge) == [head, shop.remote("main")]
    assert git(shop.origin, "show", "-s", "--format=%s", merge) == (
        f"Merge main into {CHILD}"
    )
    assert git(shop.worktree, "rev-parse", "HEAD") == merge  # brought to it
    assert git(shop.worktree, "status", "--porcelain") == ""
    assert done.said == (
        f"PR #{PULL}: head {head[:7]} in conflict for GitHub, clean for git (2 merge"
        f" bases) — the base merged by tracerworks, {merge[:7]} pushed (spec"
        " tracerworks-dev#95)",
        f"PR #{PULL}: worktree {shop.worktree} brought to the merge",
    )
    [(number, body)] = world.comments
    assert number == str(PULL)
    assert "fusionnée par tracerworks" in body and merge[:7] in body
    assert "2 bases de fusion" in body


def test_a_merge_is_said_once_per_head(
    db: sqlite3.Connection, settings: Settings, shop: Shop
) -> None:
    """GitHub still lists the old head in conflict: nothing again."""
    head = crossed(shop)
    world = World(settings)
    settle(db, settings, world, head, Who(False))
    merge = shop.remote(CHILD)

    again = settle(db, settings, world, head, Who(False), at=60)

    assert again == false_conflicts.Settled(True)
    assert shop.remote(CHILD) == merge and len(world.comments) == 1


def test_a_real_conflict_takes_the_path_of_before(
    db: sqlite3.Connection, settings: Settings, shop: Shop
) -> None:
    shop.branch(CHILD, "main")
    head = shop.commit("child", CHILD, {"README.md": "child\n"})
    shop.commit("base", "main", {"README.md": "base\n"})
    world = World(settings)

    done = settle(db, settings, world, head, Who(False))

    assert done == false_conflicts.Settled(False)
    assert shop.remote(CHILD) == head and world.comments == []


def test_nothing_is_pushed_under_a_worker_who_writes(
    db: sqlite3.Connection, settings: Settings, shop: Shop
) -> None:
    head = crossed(shop)
    runner = FakeRunner()  # not one git call: an unexpected one fails
    world = World(settings)

    done = settle(db, settings, world, head, Who(True), runner=runner)

    assert done == false_conflicts.Settled(False)
    assert runner.calls == [] and shop.remote(CHILD) == head


def test_a_head_github_has_not_read_yet_is_left_to_the_next_pass(
    db: sqlite3.Connection, settings: Settings, shop: Shop
) -> None:
    """GitHub lists `head`, the branch is past it: no conflict path, nothing
    pushed — the next pass reads the new head."""
    head = crossed(shop)
    newer = shop.commit("more", CHILD, {"src/child.py": "c = 2\n"})
    world = World(settings)

    done = settle(db, settings, world, head, Who(False))

    assert done == false_conflicts.Settled(True)
    assert shop.remote(CHILD) == newer and world.comments == []


def test_a_head_that_moves_before_the_push_has_it_refused_without_force(
    db: sqlite3.Connection, settings: Settings, shop: Shop
) -> None:
    head = crossed(shop)
    world = World(settings)
    moved: list[str] = []

    def racing(argv: Sequence[str], **kw: Any) -> Result:
        if "push" in argv and not moved:  # the worker pushes first
            moved.append(shop.commit("more", CHILD, {"src/child.py": "c = 2\n"}))
        return run_process(argv, **kw)

    done = settle(db, settings, world, head, Who(False), runner=racing)

    assert done == false_conflicts.Settled(
        True,
        (
            f"PR #{PULL}: the merge of the base on head {head[:7]} refused by the"
            " remote (the branch moved) — next pass",
        ),
    )
    assert shop.remote(CHILD) == moved[0] and world.comments == []
    # the next pass, on the head GitHub now lists: merged
    again = settle(db, settings, world, moved[0], Who(False), at=60)
    assert again.settled and parents(shop.origin, shop.remote(CHILD))[0] == moved[0]


@pytest.mark.parametrize(
    ("change", "why", "french"),
    [
        ("dirty", "files not committed", "des fichiers non commités"),
        ("commit", "a commit not pushed, or another head",
         "un commit non poussé, ou une autre tête"),
    ],
)  # fmt: skip
def test_a_worktree_not_clean_is_left_alone_and_its_resume_says_it(
    db: sqlite3.Connection,
    settings: Settings,
    shop: Shop,
    change: str,
    why: str,
    french: str,
) -> None:
    head = crossed(shop)
    shop.open_worktree()
    (shop.worktree / "src" / "child.py").write_text("c = 3\n", encoding="utf-8")
    if change == "commit":
        identity(shop.worktree)
        git(shop.worktree, "commit", "--quiet", "-am", "local")
    before = git(shop.worktree, "rev-parse", "HEAD")
    world = World(settings)

    done = settle(db, settings, world, head, Who(False, shop.worktree))

    merge = shop.remote(CHILD)
    assert done.settled and parents(shop.origin, merge)[0] == head
    assert git(shop.worktree, "rev-parse", "HEAD") == before
    assert done.said[1] == (
        f"PR #{PULL}: worktree {shop.worktree} NOT brought to the merge ({why})"
        " — its resume says it"
    )
    note = false_conflicts.resume_note(settings, PULL, merge)
    assert merge[:7] in note and "git pull" in note
    assert f"({french}) : intègre ce commit" in note
    assert false_conflicts.resume_note(settings, PULL, "f" * 40) == ""


def test_git_failing_is_said_once_and_the_conflict_takes_the_path_of_before(
    db: sqlite3.Connection, settings: Settings, shop: Shop
) -> None:
    head = crossed(shop)
    world = World(settings)

    def broken(argv: Sequence[str], **kw: Any) -> Result:
        if "commit-tree" in argv:
            return Result(128, "", "fatal: unable to auto-detect email address")
        return run_process(argv, **kw)

    done = settle(db, settings, world, head, Who(False), runner=broken)

    assert not done.settled
    [line] = done.said
    assert line.startswith(f"PR #{PULL}: head {head[:7]} NOT merged by tracerworks")
    assert "auto-detect email" in line
    assert settle(db, settings, world, head, Who(False), at=60) == (
        false_conflicts.Settled(False)
    )
    assert shop.remote(CHILD) == head


def test_the_base_already_in_the_head_is_github_s_view_behind(
    db: sqlite3.Connection, settings: Settings, shop: Shop
) -> None:
    shop.branch(CHILD, "main")
    shop.commit("child", CHILD, {"src/child.py": "c = 1\n"})
    head = shop.merge("main", CHILD)
    world = World(settings)

    done = settle(db, settings, world, head, Who(False))

    assert done == false_conflicts.Settled(True)
    assert shop.remote(CHILD) == head


# --- the pass over the open pull requests ---------------------------------------- #


def opened(head: str, **over: Any) -> ci_revival.Open:
    found = ci_revival.Open(
        number=PULL,
        head=head,
        branch=CHILD,
        draft=False,
        author="operator-login",
        mergeable="CONFLICTING",
        labels=frozenset(),
        nothing=False,
    )
    return replace(found, **over)


@pytest.mark.parametrize(
    "over",
    [
        {"mergeable": "MERGEABLE"},
        {"mergeable": "UNKNOWN"},
        {"draft": True},
        {"author": "stranger"},
        {"labels": frozenset({"merge-queue-testing"})},  # the queue's own path
    ],
)
def test_the_pass_leaves_alone_what_is_not_a_trusted_conflict(
    db: sqlite3.Connection, settings: Settings, shop: Shop, over: dict[str, Any]
) -> None:
    head = crossed(shop)
    asked: list[int | None] = []

    def who(spec: int | None, at: str) -> Who:
        asked.append(spec)
        return Who(False)

    clone = false_conflicts.clone_of(run_process, settings)
    said, settled = false_conflicts.tend(
        db, clone, World(settings).gh, settings, [opened(head, **over)], T0, who
    )

    assert (said, settled, asked) == ([], set(), [])
    assert shop.remote(CHILD) == head


def test_the_pass_asks_who_writes_by_the_branch_s_spec(
    db: sqlite3.Connection, settings: Settings, shop: Shop
) -> None:
    head = crossed(shop)
    asked: list[tuple[int | None, str]] = []

    def who(spec: int | None, at: str) -> Who:
        asked.append((spec, at))
        return Who(spec == 2859)  # #2859's worker at work

    clone = false_conflicts.clone_of(run_process, settings)
    said, settled = false_conflicts.tend(
        db, clone, World(settings).gh, settings, [opened(head)], T0, who
    )

    assert (said, settled, asked) == ([], set(), [(2859, head)])
    assert shop.remote(CHILD) == head


# --- who writes on the branch: the workshop as `clean` reads it ------------------ #


def test_who_writes_on_the_branch(tmp_path: Path) -> None:
    """At rest in its window, clean on the head: no one — its worktree is
    brought along. No window: no one. Not on the head: someone."""
    from tests.tracerworks.test_clean import HEAD, clean_world, waiting_501
    from tests.tracerworks.test_start_stop import make_env
    from tracerworks import cli

    fake = clean_world(tmp_path)
    waiting_501(fake, tmp_path, pull=None)
    wt = tmp_path / "wt" / "501"
    fake.answer("git", "-C", str(wt), "rev-parse", "HEAD", stdout=f"{HEAD}\n")
    fake.answer("git", "-C", str(wt), "status", "--porcelain")
    env, _, _ = make_env(fake, tmp_path)
    who = cli._who_writes(env)

    assert who(501, HEAD) == Who(False, wt)
    assert who(501, "d" * 40) == Who(True)  # a commit not pushed, another head
    assert who(540, HEAD) == Who(False, tmp_path / "wt" / "540")  # no window
    assert who(999, HEAD) == Who(False)  # neither window nor worktree
    assert who(None, HEAD) == Who(False)  # no worker of tracerworks
    listed = fake.ran("git", "-C", str(env.settings.repo_dir), "worktree", "list")
    assert len(listed) == 1  # the workers read once


@pytest.mark.parametrize("pane", ["working", "shell"])
def test_a_worker_at_work_or_with_a_job_in_the_background_writes(
    tmp_path: Path, pane: str
) -> None:
    from tests.tracerworks.fakes import fixture
    from tests.tracerworks.test_clean import HEAD, clean_world, waiting_501
    from tests.tracerworks.test_start_stop import make_env
    from tracerworks import cli

    shown = (
        fixture("pane-claude-working.txt")
        if pane == "working"
        else fixture("pane-claude-idle.txt").replace(
            "· ← for agents", "· 1 shell · ← for agents"
        )
    )
    assert "shell" in shown or "esc to interrupt" in shown.lower()
    fake = clean_world(tmp_path)
    waiting_501(fake, tmp_path, pull=None, pane=shown)
    env, _, _ = make_env(fake, tmp_path)

    assert cli._who_writes(env)(501, HEAD) == Who(True)
    wt = str(tmp_path / "wt" / "501")
    assert fake.ran("git", "-C", wt, "rev-parse", "HEAD") == []


def test_workers_unread_write(tmp_path: Path) -> None:
    """git's list of the worktrees unreadable: someone may write — never a
    push on a guess; a pull request without a worker of tracerworks stays no
    one's."""
    from tests.tracerworks.test_clean import HEAD, clean_world
    from tests.tracerworks.test_start_stop import make_env
    from tracerworks import cli

    fake = clean_world(tmp_path)
    env, _, _ = make_env(fake, tmp_path)
    fake.answer(
        "git", "-C", str(env.settings.repo_dir), "worktree", "list", "--porcelain",
        returncode=128, stdout="fatal: not a git repository",
    )  # fmt: skip
    who = cli._who_writes(env)

    assert who(540, HEAD) == Who(True)
    assert who(None, HEAD) == Who(False)


def test_a_push_refused_for_a_right_is_said_once_and_keeps_the_path_of_before(
    db: sqlite3.Connection, settings: Settings, shop: Shop
) -> None:
    """« remote rejected » (a protected branch, a token without `workflow`)
    is no head that moved: no next pass would help — recorded, then today's
    path, never a conflict silenced for good."""
    head = crossed(shop)
    hook = shop.origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'protected branch'\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)
    world = World(settings)

    done = settle(db, settings, world, head, Who(False))

    assert not done.settled
    [line] = done.said
    assert line.startswith(f"PR #{PULL}: head {head[:7]} NOT merged by tracerworks")
    assert settle(db, settings, world, head, Who(False), at=60) == (
        false_conflicts.Settled(False)
    )
    assert shop.remote(CHILD) == head and world.comments == []


def test_a_fetch_failing_is_asked_again_at_the_next_pass(
    db: sqlite3.Connection, settings: Settings, shop: Shop
) -> None:
    """The network down: today's path this pass, git asked again the next."""
    head = crossed(shop)
    world = World(settings)
    down = [True]

    def network(argv: Sequence[str], **kw: Any) -> Result:
        if "fetch" in argv and down[0]:
            return Result(128, "", "fatal: unable to access: Could not resolve host")
        return run_process(argv, **kw)

    done = settle(db, settings, world, head, Who(False), runner=network)

    assert not done.settled
    [line] = done.said
    assert line.startswith(f"PR #{PULL}: head {head[:7]} not asked to git")
    assert "Could not resolve host" in line and "next pass" in line
    down[0] = False
    again = settle(db, settings, world, head, Who(False), runner=network, at=60)
    assert again.settled and parents(shop.origin, shop.remote(CHILD))[0] == head
