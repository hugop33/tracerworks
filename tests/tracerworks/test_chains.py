"""Chained specs (spec tracerworks-dev#59, tracerworks-dev#62): spec 2 starts
on spec 1's branch while spec 1's pull request waits in the merge queue.

The relation is pure, tried on `Issue` values; the frontier takes it as a
callable; the worktree is prepared from the parent's branch in real git;
`start-next` launches, writes the chain and tells the worker in its primer.
"""

from __future__ import annotations

import dataclasses
import io
import json
import shutil
from contextlib import closing
from pathlib import Path

import pytest

from tests.tracerworks.fakes import REPO, FakeRunner, recorded_settings
from tests.tracerworks.git_world import Repos, git
from tests.tracerworks.test_start_next import (
    QUEUE,
    gh_issue,
    gh_lists,
    issues,
    never_blocked,
    no_worker,
)
from tests.tracerworks.test_start_stop import (
    calm,
    git_repo_answers,
    issue_answer,
    make_env,
    world,
)
from tracerworks import chains, store
from tracerworks.chains import Chain, Link, ParentPull, Verdict
from tracerworks.cli import EXIT_OK, EXIT_REFUSED, Env, run
from tracerworks.frontier import Issue, Wait, choose
from tracerworks.primer import primer
from tracerworks.process import run_process
from tracerworks.settings import Settings
from tracerworks.worktrees import prepare

PULL = ParentPull(30, "a" * 40, "agent/10-first")
#: the same pull request, closing #11 and #12 (`Closes`, as GitHub reads it)
CLOSING = dataclasses.replace(PULL, closes=frozenset({11, 12}))
FIRST = gh_issue(10, "Spec — first", "## Le but\n…", ready=False)
FIRST_TICKET = gh_issue(11, "first 1/1", "## Parent\n\n#10\n")
SECOND = gh_issue(20, "Spec — second", "## Le but\n…")
SECOND_TICKET = gh_issue(
    21, "second 1/1", "## Parent\n\n#20\n\n## Blocked by\n\n- #11\n"
)


def issue(n: int, parent: int | None = None, *blockers: int) -> Issue:
    return Issue(n, f"#{n}", frozenset(), False, parent, blockers)


# --- the relation, pure -------------------------------------------------------- #


@pytest.mark.parametrize(
    ("blocker", "open_issues", "pull", "chained", "found"),
    [
        # spec 10's ticket #11 closed, its pull request ready: chainable
        (issue(11, 10), [issue(10)], PULL, False, Link.CHAINABLE),
        # the spec itself as the blocker, open until its merge
        (issue(10), [issue(10)], PULL, False, Link.CHAINABLE),
        # its parent still in development: a ticket of #10 open
        (issue(11, 10), [issue(10), issue(12, 10)], PULL, False, Link.NOT_YET),
        (
            issue(11, 10),
            [issue(10)],
            dataclasses.replace(PULL, draft=True),
            False,
            Link.NOT_YET,
        ),
        # one level: #10 is itself chained on a pull request not merged
        (issue(11, 10), [issue(10)], PULL, True, Link.NOT_YET),
        # its pull request merged (or none), the parent done: as today
        (issue(11, 10), [], None, False, Link.TODAY),
        # #2813 of 30/11: #2805 still in development, no pull request yet
        (issue(11, 10), [issue(10), issue(12, 10)], None, False, Link.NOT_YET),
        # its pull request merged, the spec not closed yet by `clean`
        (issue(11, 10), [issue(10)], None, False, Link.NOT_YET),
        # #3122 of 07/12: #10's last ticket open, closed by its ready PR
        (issue(11, 10), [issue(10), issue(12, 10)], CLOSING, False, Link.CHAINABLE),
        (
            issue(11, 10),
            [issue(10), issue(12, 10)],
            dataclasses.replace(CLOSING, draft=True),
            False,
            Link.NOT_YET,
        ),
        # the blocker itself open, closed by the ready PR: answered by it
        (issue(11, 10), [issue(10), issue(11, 10)], CLOSING, False, Link.CHAINABLE),
        # two tickets open, the PR closes one: work remains
        (
            issue(11, 10),
            [issue(10), issue(12, 10), issue(13, 10)],
            CLOSING,
            False,
            Link.NOT_YET,
        ),
    ],
    ids=[
        "chainable",
        "the-spec-itself",
        "parent-in-development",
        "pull-request-draft",
        "parent-itself-chained",
        "pull-request-merged",
        "parent-in-development-no-pull-request",
        "parent-open-no-pull-request",
        "last-ticket-closed-by-its-ready-pull-request",
        "last-ticket-closed-by-its-draft-pull-request",
        "open-blocker-closed-by-its-ready-pull-request",
        "one-of-two-open-tickets-closed-by-its-pull-request",
    ],
)
def test_the_chain_relation(
    blocker: Issue,
    open_issues: list[Issue],
    pull: ParentPull | None,
    chained: bool,
    found: Link,
) -> None:
    assert chains.link(blocker, open_issues, pull, chained) is found


def test_a_ticket_s_verdict_reads_each_blocker_of_another_spec() -> None:
    ticket = issue(21, 20, 22, 11)
    blockers = {22: issue(22, 20), 11: issue(11, 10)}  # #22: its own spec's
    pulls = {10: PULL}
    found = chains.verdict(20, ticket, blockers, [issue(10)], pulls, frozenset())
    assert found == Verdict(False, Chain(10, PULL, frozenset({11})))
    # its parent in development: not yet
    developing = [issue(10), issue(12, 10)]
    assert chains.verdict(20, ticket, blockers, developing, pulls, frozenset()) == (
        Verdict(True, wait=Wait(21, 11, 10))
    )
    # nothing of another spec's pull request: today's rule decides
    assert chains.verdict(20, ticket, blockers, [], {}, frozenset()) == Verdict(False)


def test_two_chainable_parents_wait_one_level_one_branch() -> None:
    ticket = issue(21, 20, 11, 41)
    blockers = {11: issue(11, 10), 41: issue(41, 40)}
    pulls = {10: PULL, 40: ParentPull(50, "b" * 40, "agent/40-other")}
    found = chains.verdict(20, ticket, blockers, [], pulls, frozenset())
    assert found == Verdict(True, wait=Wait(21, None, 10, 40))


# --- the frontier ----------------------------------------------------------------- #


def test_the_frontier_frees_a_ticket_whose_open_blocker_a_chain_answers() -> None:
    """The spec #10 itself blocks #21, open until its merge: chained, free."""
    ticket = gh_issue(21, "second 1/1", "## Parent\n\n#20\n\n## Blocked by\n\n- #10\n")
    listed = issues(FIRST, SECOND, ticket)
    chain = Chain(10, PULL, frozenset({10}))
    candidate, _ = choose(
        listed, QUEUE, no_worker, never_blocked,
        chained=lambda spec, t: Verdict(False, chain),
    )  # fmt: skip
    assert candidate is not None and candidate.spec.number == 20
    assert candidate.chain == chain
    # without the chain, today's rule: the open spec holds it
    assert choose(listed, QUEUE, no_worker, never_blocked)[0] is None


def test_the_frontier_holds_a_ticket_whose_closed_blocker_is_not_yet_resolved() -> None:
    """#2813 of 30/11: its blocker closed, the parent's pull request not
    ready — today it started; chained, it waits."""
    listed = issues(SECOND, SECOND_TICKET)
    assert choose(listed, QUEUE, no_worker, never_blocked)[0] is not None
    candidate, skipped = choose(
        listed, QUEUE, no_worker, never_blocked,
        chained=lambda spec, t: Verdict(True),
    )  # fmt: skip
    assert candidate is None
    assert skipped == ["#20: no unblocked, free ticket"]


# --- every ticket of the spec (spec tracerworks-dev#75) ---------------------------- #

FREE_HEAD = gh_issue(21, "second 1/2", "## Parent\n\n#20\n")
LATER = gh_issue(
    22, "second 2/2", "## Parent\n\n#20\n\n## Blocked by\n\n- #21\n- #11\n"
)
OTHER_PULL = ParentPull(50, "b" * 40, "agent/40-other")


def test_a_later_ticket_s_chainable_parent_starts_the_spec_on_its_branch() -> None:
    chain = Chain(10, PULL, frozenset({11}))
    asked: list[int] = []

    def unlisted_open(ticket: int, unlisted: list[int]) -> bool:
        asked.extend(unlisted)
        return True

    candidate, _ = choose(
        issues(FIRST, SECOND, FREE_HEAD, LATER), QUEUE, no_worker, never_blocked,
        chained=lambda spec, t: Verdict(False, chain if t.number == 22 else None),
        unlisted_open=unlisted_open,
    )  # fmt: skip
    assert candidate is not None and candidate.head.number == 21
    assert candidate.chain == chain
    assert asked == [], "the chain answers #11"


def test_a_later_ticket_s_parent_not_yet_resolved_holds_the_spec() -> None:
    def chained(spec: Issue, ticket: Issue) -> Verdict:
        if ticket.number == 22:
            return Verdict(True, wait=Wait(22, 11, 10))
        return Verdict(False)

    candidate, skipped = choose(
        issues(FIRST, SECOND, FREE_HEAD, LATER), QUEUE, no_worker, never_blocked,
        chained=chained,
    )  # fmt: skip
    assert candidate is None
    assert skipped == ["#20: its ticket #22 waits for #11 (spec #10)"]


def test_two_chainable_parents_on_two_tickets_hold_the_spec() -> None:
    head = gh_issue(21, "second 1/2", "## Parent\n\n#20\n\n## Blocked by\n\n- #41\n")
    chains_ = {
        21: Chain(40, OTHER_PULL, frozenset({41})),
        22: Chain(10, PULL, frozenset({11})),
    }
    candidate, skipped = choose(
        issues(FIRST, SECOND, head, LATER), QUEUE, no_worker, never_blocked,
        chained=lambda spec, t: Verdict(False, chains_.get(t.number)),
    )  # fmt: skip
    assert candidate is None
    assert skipped == [
        "#20: its tickets wait for two parent specs, #10 and #40:"
        " one branch to start from"
    ]


def test_one_parent_named_by_two_tickets_is_one_chain() -> None:
    head = gh_issue(21, "second 1/2", "## Parent\n\n#20\n\n## Blocked by\n\n- #10\n")
    chains_ = {
        21: Chain(10, PULL, frozenset({10})),
        22: Chain(10, PULL, frozenset({11})),
    }
    candidate, _ = choose(
        issues(FIRST, SECOND, head, LATER), QUEUE, no_worker, never_blocked,
        chained=lambda spec, t: Verdict(False, chains_.get(t.number)),
    )  # fmt: skip
    assert candidate is not None
    assert candidate.chain == Chain(10, PULL, frozenset({10, 11}))


# --- the worktree, in real git ------------------------------------------------- #


def git_runner() -> FakeRunner:
    """git for real; GitHub says no branch has a merged pull request."""
    fake = FakeRunner()
    fake.on("git", prefix=True)(lambda argv, stdin: run_process(argv, stdin=stdin))
    fake.answer("gh", "pr", "list", prefix=True, stdout="[]")
    return fake


def git_settings(tmp_path: Path, repos: Repos) -> Settings:
    settings = recorded_settings(tmp_path)
    return dataclasses.replace(
        settings,
        repo_dir=repos.clone,
        conventions=dataclasses.replace(
            settings.conventions, worktree_root=tmp_path / "wt"
        ),
    )


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_a_chained_launch_prepares_its_worktree_from_the_parent_s_branch(
    tmp_path: Path,
) -> None:
    repos = Repos(tmp_path / "git")
    repos.branch("agent/10-first")
    parent_head = repos.commit(
        "first", branch="agent/10-first", files={"src/first.py": "x = 1\n"}
    )
    settings = git_settings(tmp_path, repos)
    fake = git_runner()

    prepared = prepare(fake, settings, 20, "second", None, base=parent_head)

    assert (prepared.branch, prepared.resuming) == ("agent/20-second", False)
    assert git(prepared.path, "rev-parse", "HEAD") == parent_head
    # a resume takes its own branch, never the parent's again
    git(prepared.path, "commit", "--quiet", "--allow-empty", "-m", "second")
    git(prepared.path, "push", "--quiet", "origin", "agent/20-second")
    mine = git(prepared.path, "rev-parse", "HEAD")
    git(repos.clone, "worktree", "remove", str(prepared.path))
    git(repos.clone, "branch", "--quiet", "-D", "agent/20-second")
    again = prepare(fake, settings, 20, "second", None, base=parent_head)
    assert (again.branch, again.resuming) == ("agent/20-second", True)
    assert git(again.path, "rev-parse", "HEAD") == mine


# --- the primer --------------------------------------------------------------- #


def a_primer(parent: Chain | None) -> str:
    return primer(
        "owner/repo", 20, "Spec — second", "agent/20-second", "claude", [],
        resuming=False, parent=parent, base="main",
    )  # fmt: skip


def test_the_primer_says_the_parent_s_branch_with_a_parent_only() -> None:
    said = a_primer(Chain(10, PULL, frozenset({11})))
    assert "Ta branche part de celle de la spec #10" in said
    assert "`agent/10-first`" in said and "PR #30" in said
    assert "Ne fusionne ni `main` ni la branche de la spec #10" in said
    assert "ouvre ta PR prête" in said
    assert f"git log {PULL.head[:9]}..HEAD" in said
    assert "Ta branche part" not in a_primer(None)


# --- start-next ------------------------------------------------------------------- #


def closing_refs(*numbers: int, repo: str = "owner/repo") -> list[dict[str, object]]:
    """`closingIssuesReferences` as `gh pr list` gives it."""
    owner, name = repo.split("/")
    return [
        {"number": n, "repository": {"name": name, "owner": {"login": owner}},
         "url": f"https://github.com/{repo}/issues/{n}"}
        for n in numbers
    ]  # fmt: skip


def chain_world(
    tmp_path: Path,
    *,
    early_start: bool = True,
    draft: bool = False,
    closes: list[dict[str, object]] | None = None,
) -> tuple[FakeRunner, Env, io.StringIO, io.StringIO]:
    """Spec #10's ticket #11 closed, its PR #30 ready; spec #20's ticket #21
    blocked by #11. `closes`: the PR's `closingIssuesReferences`, absent by
    default."""
    fake = world(tmp_path)
    gh_lists(fake, [FIRST, SECOND, SECOND_TICKET])
    issue_answer(fake, 20, "Spec — second")
    git_repo_answers(fake)
    closed = {
        "number": 11, "title": "first 1/1", "body": "## Parent\n\n#10\n",
        "state": "closed", "user": {"login": "operator-login"}, "labels": [],
        "assignees": [],
    }  # fmt: skip
    fake.answer("gh", "api", "repos/owner/repo/issues/11", stdout=json.dumps(closed))
    pull: dict[str, object] = {
        "number": 30, "headRefName": "agent/10-first", "headRefOid": PULL.head,
        "isDraft": draft, "author": {"login": "operator-login"},
    }  # fmt: skip
    if closes is not None:
        pull["closingIssuesReferences"] = closes
    fake.answer(
        "gh", "pr", "list", "--repo", "owner/repo", "--state", "open", "--limit",
        "100", "--json", chains.PULL_FIELDS, stdout=json.dumps([pull]),
    )  # fmt: skip
    env, out, err = make_env(fake, tmp_path)
    env = calm(fake, tmp_path, env)
    env.settings = dataclasses.replace(env.settings, early_start=early_start)
    return fake, env, out, err


def recorded_chains(settings: Settings) -> dict[int, chains.Record]:
    with closing(store.connect(settings.history_db)) as db:
        return chains.records(db, settings.github_repo)


def test_early_start_launches_on_the_parent_s_branch_and_writes_the_chain(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, out, err = chain_world(tmp_path)

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()

    [add] = fake.ran("git", "-C", str(REPO), "worktree", "add")
    assert add.argv[-1] == PULL.head, "the head read, written and told"
    assert "agent/20-second" in add.argv
    assert f"created from origin/agent/10-first at {PULL.head[:9]}" in out.getvalue()
    [(spec, _, said)] = launched
    assert spec == 20 and "Ta branche part de celle de la spec #10" in said
    assert "chained on #10" in out.getvalue()
    record = recorded_chains(env.settings)[20]
    assert (record.parent, record.pull, record.parent_branch, record.head) == (
        10,
        30,
        "agent/10-first",
        PULL.head,
    )
    assert record.branch == "agent/20-second"


def test_early_start_off_keeps_today_s_frontier(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Its blocker closed: launched as today, from the base, no chain."""
    fake, env, _, err = chain_world(tmp_path, early_start=False)
    state = ("gh", "api", "repos/owner/repo/issues/11", "--jq", ".state")
    fake.answer(*state, stdout="closed\n")

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()

    [add] = fake.ran("git", "-C", str(REPO), "worktree", "add")
    assert add.argv[-1] == "origin/main"
    assert "Ta branche part" not in launched[0][2]
    assert recorded_chains(env.settings) == {}
    body = ("gh", "api", "repos/owner/repo/issues/11")
    assert [c for c in fake.calls if c.argv == body] == [], "no chain read"


def test_a_parent_whose_pull_request_is_a_draft_holds_the_next_spec(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    _, env, out, _ = chain_world(tmp_path, draft=True)

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert launched == []
    assert "#20: its ticket #21 waits for #11 (spec #10)" in out.getvalue()


def test_a_third_spec_never_starts_on_a_second_one_held(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """One level: #10's PR #30 is held by the lock, for #5's PR."""
    from tests.tracerworks.queue_world import hold

    _, env, out, _ = chain_world(tmp_path)
    hold(env.settings, 30, 5)

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert launched == []
    assert "#20: its ticket #21 waits for #11 (spec #10)" in out.getvalue()


def test_a_blocker_unreadable_holds_the_ticket(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Never started on what could not be read."""
    fake, env, _, _ = chain_world(tmp_path)
    fake.answer("gh", "api", "repos/owner/repo/issues/11", returncode=1)

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert launched == []


def listing(fake: FakeRunner, *items: dict[str, object]) -> None:
    """The open issues `gh issue list` gives, over the world's."""
    fake.answer("gh", "issue", "list", prefix=True, stdout=json.dumps(list(items)))


def test_a_later_ticket_s_chainable_parent_launches_on_its_branch(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Spec tracerworks-dev#75: #22 names #11, a ticket of #10 whose pull
    request is ready; its head #21 is free — the spec starts on #10's branch."""
    fake, env, out, err = chain_world(tmp_path)
    listing(fake, FIRST, SECOND, FREE_HEAD, LATER)

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()

    [add] = fake.ran("git", "-C", str(REPO), "worktree", "add")
    assert add.argv[-1] == PULL.head
    assert "head ticket #21" in out.getvalue()
    assert recorded_chains(env.settings)[20].parent == 10


def test_a_later_ticket_s_parent_in_development_holds_the_spec(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """#10 still has an open ticket: #22 waits, and so does the spec."""
    fake, env, out, _ = chain_world(tmp_path)
    developing = gh_issue(12, "first 2/2", "## Parent\n\n#10\n")
    listing(fake, FIRST, developing, SECOND, FREE_HEAD, LATER)

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert launched == []
    assert "#20: its ticket #22 waits for #11 (spec #10)" in out.getvalue()


LAST = gh_issue(12, "first 2/2", "## Parent\n\n#10\n")


def test_a_parent_s_last_ticket_its_ready_pull_request_closes_frees_the_spec(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """#3122 of 07/12: #3124 waited for #3119, closed, a ticket of
    #3118 whose last ticket #3121 was left to its PR's `Closes` — held for
    the whole merge queue. #12 is open, the ready PR #30 closes it: chained."""
    fake, env, out, err = chain_world(tmp_path, closes=closing_refs(11, 12))
    listing(fake, FIRST, LAST, SECOND, FREE_HEAD, LATER)

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()

    [add] = fake.ran("git", "-C", str(REPO), "worktree", "add")
    assert add.argv[-1] == PULL.head
    assert "chained on #10" in out.getvalue()
    [(spec, _, said)] = launched
    assert spec == 20 and "Ta branche part de celle de la spec #10" in said
    record = recorded_chains(env.settings)[20]
    assert (record.parent, record.pull, record.head) == (10, 30, PULL.head)


@pytest.mark.parametrize(
    "closes",
    [
        closing_refs(11),  # #12 left open, the PR does not close it
        closing_refs(11, 12, repo="other/elsewhere"),  # another repo's #12
    ],
    ids=["not-closed-by-its-pull-request", "another-repository-s-number"],
)
def test_a_parent_s_open_ticket_its_pull_request_does_not_close_holds_the_spec(
    tmp_path: Path,
    launched: list[tuple[int, str, str]],
    closes: list[dict[str, object]],
) -> None:
    fake, env, out, _ = chain_world(tmp_path, closes=closes)
    listing(fake, FIRST, LAST, SECOND, FREE_HEAD, LATER)

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert launched == []
    assert "#20: its ticket #22 waits for #11 (spec #10)" in out.getvalue()


def test_the_open_pull_requests_unreadable_hold_the_ticket(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Never started on a guess: what the PR closes cannot be read."""
    fake, env, _, _ = chain_world(tmp_path, closes=closing_refs(11, 12))
    listing(fake, FIRST, LAST, SECOND, FREE_HEAD, LATER)
    fake.answer("gh", "pr", "list", prefix=True, returncode=1)

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert launched == []


def pull_blocker(fake: FakeRunner, *, branch: str = "agent/10-first") -> None:
    """#21 is blocked by #30, a pull request; GitHub's issue of it."""
    cites = gh_issue(21, "second 1/1", "## Parent\n\n#20\n\n## Blocked by\n\n- #30\n")
    listing(fake, FIRST, SECOND, cites)
    pull = {
        "number": 30, "title": "Spec — first", "body": "Closes #11",
        "state": "open", "user": {"login": "operator-login"}, "labels": [],
        "assignees": [], "pull_request": {"url": "…"},
    }  # fmt: skip
    fake.answer("gh", "api", "repos/owner/repo/issues/30", stdout=json.dumps(pull))
    pulls = [
        {"number": 30, "headRefName": branch, "headRefOid": PULL.head,
         "isDraft": False, "author": {"login": "operator-login"}},
    ]  # fmt: skip
    fake.answer(
        "gh", "pr", "list", "--repo", "owner/repo", "--state", "open", "--limit",
        "100", "--json", chains.PULL_FIELDS, stdout=json.dumps(pulls),
    )  # fmt: skip


def test_a_chantier_s_open_pull_request_cited_as_a_blocker_is_that_chantier(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """01/12, #2858 cited the pull request #2855 of the spec #2852: read
    as #2852, chainable as its tickets would be."""
    fake, env, _, err = chain_world(tmp_path)
    pull_blocker(fake)

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()

    [add] = fake.ran("git", "-C", str(REPO), "worktree", "add")
    assert add.argv[-1] == PULL.head
    assert recorded_chains(env.settings)[20].parent == 10


def test_a_pull_request_of_no_chantier_keeps_today_s_rule(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Not a chantier's branch: open, it holds; merged, it frees."""
    fake, env, _, err = chain_world(tmp_path)
    pull_blocker(fake, branch="fix-typo")

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert launched == []

    state = ("gh", "api", "repos/owner/repo/issues/30", "--jq", ".state")
    fake.answer(*state, stdout="closed\n")
    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    [add] = fake.ran("git", "-C", str(REPO), "worktree", "add")
    assert add.argv[-1] == "origin/main"


def test_the_snapshot_carries_a_chained_chantier_s_parent(tmp_path: Path) -> None:
    from tests.tracerworks.fakes import recorded_world
    from tests.tracerworks.queue_world import hold
    from tests.tracerworks.test_snapshot import github_world, snapshot, workers_of

    settings = recorded_settings(tmp_path)
    chain = Chain(10, PULL, frozenset())
    with closing(store.connect(settings.history_db)) as db:
        repo = settings.github_repo
        chains.record(db, repo, 501, "agent/501-console-operateur", chain, 0)
        # an earlier launch of #510, on another branch: not its chain now
        chains.record(db, repo, 510, "agent/510-earlier", chain, 0)
    workers = workers_of(snapshot(github_world(recorded_world()), tmp_path))
    assert workers[501]["chain"] == {"parent": 10, "pull": 30, "held_for": None}
    assert workers[510]["chain"] is None
    # its own pull request #619 held by the lock: the card shows the lock
    hold(settings, workers[501]["pull_request"]["number"], 30)
    workers = workers_of(snapshot(github_world(recorded_world()), tmp_path))
    assert workers[501]["chain"] == {"parent": 10, "pull": 30, "held_for": 30}


# --- the switch on the machine (spec tracerworks-dev#64) ----------------------- #


def switched(env: Env, on: bool) -> None:
    """The Settings tab's switch for this project, in the state file."""
    from tracerworks.state_file import State, assign_project, save

    save(
        env.settings.state_file,
        assign_project(State(), env.settings.slug, {"chains.early_start": on}),
    )


def test_the_machine_s_switch_on_starts_early_over_a_project_file_off(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake, env, out, err = chain_world(tmp_path, early_start=False)
    switched(env, True)

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()

    [add] = fake.ran("git", "-C", str(REPO), "worktree", "add")
    assert add.argv[-1] == PULL.head
    assert "chained on #10" in out.getvalue()
    assert recorded_chains(env.settings)[20].parent == 10


def test_the_machine_s_switch_off_keeps_the_frontier_over_a_project_file_on(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """#11 still open here: #20 waits for its merge, as without chains."""
    fake, env, _, _ = chain_world(tmp_path, early_start=True)
    switched(env, False)
    state = ("gh", "api", "repos/owner/repo/issues/11", "--jq", ".state")
    fake.answer(*state, stdout="open\n")

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert launched == []
    assert recorded_chains(env.settings) == {}
    body = ("gh", "api", "repos/owner/repo/issues/11")
    assert [c for c in fake.calls if c.argv == body] == [], "no chain read"


def test_a_project_the_machine_does_not_serve_in_the_state_file_is_set_aside(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Spec tracerworks-dev#123 (P3): a project taken off by hand leaves its
    lines — the relauncher passes, and says it once, not every minute."""
    _, env, out, err = chain_world(tmp_path)
    env.settings.state_file.parent.mkdir(parents=True, exist_ok=True)
    env.settings.state_file.write_text("chains:\n  gone: false\n")

    assert run(env, ["start-next"]) == EXIT_OK, err.getvalue()
    assert [spec for spec, _, _ in launched] == [20]
    assert "chained on #10" in out.getvalue(), "its own file's switch holds"
    said = f"{env.settings.state_file}: settings of 'gone', a project this machine"
    assert err.getvalue().count(said) == 1
    run(env, ["start-next"])
    assert err.getvalue().count(said) == 1, "said once"
