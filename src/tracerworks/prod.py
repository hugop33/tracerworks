"""Which deployment put a merged pull request in production (spec
tracerworks-dev#38). The rule lives here alone; the Delivered column, a
delivered pull request's panel and the Measures read its answer.

- **In prod**: the first deployment of its project — a successful run of its
  workflow, or an installation of the tool (`installs.py`) — whose commit
  contains its merge commit — its content, never its date. A pull request
  merged while a deployment ran is not in that deployment: it left from the
  commit of before.
- **Not yet**: no deployment of its project contains it.
- **None**: its project deploys nothing (`[github]` names neither a
  workflow nor the tool's installation): nothing is said of prod.
- **Unknown**: the machine cannot tell — its merge commit is not known, or a
  commit is not in the project's main clone even after one fetch, bounded in
  time. Never « in prod ».

The parentage is read in the main clone the machine keeps (`git merge-base
--is-ancestor`): no GitHub call per pull request.

The answer is kept in the history base (`pull_merged`): « in prod » never
changes again; « not yet » is judged again only when a new deployment of its
project is recorded; « unknown » is judged again at each pass. The pull
requests of before this rule (migration 35) keep the first deployment that
ended after their merge, their merge commit unknown to the base.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from tracerworks.process import Runner

IN_PROD, NOT_YET, UNKNOWN = "prod", "not_yet", "unknown"
#: A project that deploys nothing (`Settings.deploys`): nothing said of prod.
NONE = "none"
#: A fetch of the clone, at most this long (`timeout`).
FETCH_SECONDS = 30


@dataclass(frozen=True)
class Answer:
    """`state`, and for « in prod » the deployment's time and commit."""

    state: str
    at: int | None = None
    sha: str | None = None

    def as_json(self) -> dict[str, object]:
        return {"state": self.state, "at": self.at}


class Clone:
    """The parentage of commits in a project's main clone. A commit missing
    there is fetched for once — a bounded fetch per missing commit, never
    again —, then said unknown."""

    def __init__(self, runner: Runner, repo_dir: Path, remote: str) -> None:
        self.run = runner
        self.repo = str(repo_dir)
        self.remote = remote
        self.tried: set[str] = set()  # the missing commits already fetched for

    def _is_ancestor(self, commit: str, of: str) -> bool | None:
        result = self.run(
            ["git", "-C", self.repo, "merge-base", "--is-ancestor", commit, of]
        )
        return {0: True, 1: False}.get(result.returncode)

    def _has(self, sha: str) -> bool:
        probe = ["git", "-C", self.repo, "cat-file", "-e", f"{sha}^{{commit}}"]
        return self.run(probe).ok

    def contains(self, sha: str, commit: str) -> bool | None:
        """`sha` contains `commit` (itself included); None: unknown."""
        found = self._is_ancestor(commit, sha)
        if found is not None:
            return found
        missing = {s for s in (commit, sha) if not self._has(s)}
        if not missing or missing <= self.tried:
            return None
        self.tried |= missing
        self.run(
            ["timeout", str(FETCH_SECONDS), "git", "-C", self.repo, "fetch",
             "--quiet", self.remote]
        )  # fmt: skip
        return self._is_ancestor(commit, sha)


def judge(
    commit: str | None,
    merged_at: int,
    deployments: list[tuple[int, str]],
    clone: Clone,
) -> Answer:
    """`deployments` (time, commit), oldest first. One that ended before the
    merge cannot carry it; the first after that contains it puts it in prod.
    One that cannot be read is passed over: a later one that contains it
    still says « in prod » (its date then the later's); none that does, and
    one unread: unknown."""
    after = [(at, sha) for at, sha in deployments if at >= merged_at]
    if not after:
        return Answer(NOT_YET)
    if commit is None:
        return Answer(UNKNOWN)
    unread = False
    for at, sha in after:
        contained = clone.contains(sha, commit)
        if contained:
            return Answer(IN_PROD, at, sha)
        unread = unread or contained is None
    return Answer(UNKNOWN if unread else NOT_YET)


def _deployments(db: sqlite3.Connection, project: str) -> list[tuple[int, str]]:
    return [
        (int(at), str(sha))
        for at, sha in db.execute(
            "SELECT at, head_sha FROM deployment WHERE project = ? ORDER BY at",
            (project,),
        )
    ]


def settle(db: sqlite3.Connection, project: str, clone: Clone) -> int:
    """Judge the project's merged pull requests not in prod yet: those never
    judged, those « unknown », and the « not yet » judged before its newest
    deployment. The rows written."""
    deployments = _deployments(db, project)
    latest = deployments[-1][0] if deployments else 0
    rows = db.execute(
        "SELECT number, merge_commit, merged_at, prod_seen FROM pull_merged"
        " WHERE project = ? AND prod_at IS NULL"
        " AND (prod_seen IS NULL OR prod_seen < ?)",
        (project, latest),
    ).fetchall()
    written = 0
    for number, commit, merged_at, seen in rows:
        newer = [d for d in deployments if seen is None or d[0] > seen]
        found = judge(commit, int(merged_at), newer, clone)
        if found.state == UNKNOWN:
            continue
        db.execute(
            "UPDATE pull_merged SET prod_at = ?, prod_sha = ?, prod_seen = ?"
            " WHERE project = ? AND number = ?",
            (found.at, found.sha, latest, project, number),
        )
        written += 1
    return written


def answers(
    db: sqlite3.Connection,
    project: str,
    pulls: Mapping[int, int],
    has_prod: bool = True,
) -> dict[int, Answer]:
    """The answer for each pull request (number → its merge time), as the
    base keeps it. « Not yet » when no deployment ended after its merge — none
    can carry it —, or when judged against the newest; a newer deployment
    not read yet (or unreadable): unknown. A project
    without prod (`has_prod` False): none, for each."""
    if not has_prod:
        return {number: Answer(NONE) for number in pulls}
    if not pulls:
        return {}
    marks = ", ".join("?" for _ in pulls)
    kept = {
        int(number): (prod_at, sha, seen)
        for number, prod_at, sha, seen in db.execute(
            "SELECT number, prod_at, prod_sha, prod_seen FROM pull_merged"
            f" WHERE project = ? AND number IN ({marks})",
            (project, *pulls),
        )
    }
    latest = db.execute(
        "SELECT max(at) FROM deployment WHERE project = ?", (project,)
    ).fetchone()[0]
    found = {}
    for number, merged_at in pulls.items():
        prod_at, sha, seen = kept.get(number, (None, None, None))
        if prod_at is not None:
            found[number] = Answer(IN_PROD, int(prod_at), sha)
        elif latest is None or latest < merged_at:
            found[number] = Answer(NOT_YET)  # no deployment after it
        elif seen is not None and seen >= latest:
            found[number] = Answer(NOT_YET)  # judged against the newest
        else:
            found[number] = Answer(UNKNOWN)  # a newer one not read (yet)
    return found
