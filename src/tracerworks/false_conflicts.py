"""A conflict GitHub sees and git merges: tracerworks merges it itself (spec
tracerworks-dev#95, tracerworks-dev#94).

On 01/12 at 20:26 UTC the queue merged #2868, the pull request of #2857.
GitHub said at once `CONFLICTING` on #2900, the pull request of #2859,
CHAINED on #2857 and which had merged the base too: its run was cancelled at
5/8 (#2013) and its parked worker resumed to merge the base. Yet git merged
it without a conflict (`git merge-tree --write-tree`): two merge bases, the
crossed history of a chained branch that merged the base — merge-ort copes,
GitHub does not.

So, before a `CONFLICTING` of GitHub is read as a conflict, git is asked, in
tracerworks's main clone (`repo_dir`) — never in a worker's worktree:

- **clean for git**: the merge commit is made from git's tree (`git
  commit-tree <tree> -p <head> -p <base>`), no code of anyone's, and pushed
  WITHOUT `--force` (`git push <remote> <commit>:refs/heads/<branch>`): a
  head that moved in between has the push refused, and the next pass reads
  again. GitHub runs the CI on the new head; the relauncher's journal and
  one comment on the pull request say it, once per head;
- **a real conflict** (the files git names): the path of before — the
  worker woken, the parked chantier resumed, the comment and the alert.

ONLY WHEN NO ONE WRITES ON THE BRANCH: a parked chantier, a pull request
without a worker of tracerworks, or a worker at rest in its window with no job
of its own in the background, nothing committed and not pushed, no file not
committed. A worker at work keeps its wake: tracerworks never pushes under it.

The worktree of the chantier, when there is one and it is clean on the head
merged, is brought to the merge (`git merge --ff-only`): its worker's next
push is never refused as behind. Otherwise nothing is touched there, and its
resume says it (`resume_note`).

Where tracerworks reads `CONFLICTING` to act, this goes first: the merge
queue, before a pull request waiting leaves for a conflict (it keeps its
place, `merge_queue.advance`'s `merged_first`); the pass of the open pull
requests, before `conflicts` (no episode told for it); and the resume of a
parked chantier for its conflict. `conflict_runs` (#2013) stays: the run of a head
in conflict is cancelled, and the merge pushed starts another one.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from tracerworks import store, texts
from tracerworks.process import CommandError, Runner, checked
from tracerworks.settings import Settings

if TYPE_CHECKING:  # ci_revival → merge_queue → recorder → … here
    from tracerworks.ci_revival import Open
    from tracerworks.merge_queue import GitHub

#: French, as every comment for the operator on GitHub (merge_queue's).
COMMENT = (
    "**`{base}` fusionnée par tracerworks, sans conflit pour git** : GitHub disait"
    " la tête `{head}` en conflit, git la fusionne ({bases} bases de fusion,"
    " l'historique croisé d'une branche chaînée). Le commit de fusion `{merge}`"
    " est poussé, sans changement de code ; la CI repart sur lui.\n"
)
#: Why a worktree did not follow the merge: what `unclean` and `advance`
#: return, recorded; the journal says it in English (`texts`), the resume in
#: French.
UNREADABLE, NOT_ON_HEAD, DIRTY, NO_FAST_FORWARD = (
    "unreadable", "not_on_head", "dirty", "no_fast_forward",
)  # fmt: skip
#: French, as every instruction to a worker (`parking.RESUME_CONFLICT`).
WHY_NOT = {
    UNREADABLE: "git ne le lisait pas",
    NOT_ON_HEAD: "un commit non poussé, ou une autre tête",
    DIRTY: "des fichiers non commités",
    NO_FAST_FORWARD: "l'avance rapide refusée",
}
RESUME_NOTE = (
    "\n\ntracerworks a fusionné {base} dans ta branche (commit {merge}, sans"
    " conflit pour git) pendant ta pause, mais ton worktree n'a pas été avancé"
    " ({why}) : intègre ce commit (git pull) avant de pousser."
)

#: How a head was dealt with, once (table `false_conflict`).
MERGED, FAILED = "merged", "failed"
#: Words of `git push` when the remote moved: refused, never forced. Not
#: « rejected » alone: a protected branch or a token without the `workflow`
#: scope says it too, and no next pass would help them.
_MOVED = ("non-fast-forward", "fetch first")


@dataclass(frozen=True)
class Who:
    """Who may write on the branch, as the pass reads it: `writing`, a worker
    at work (today's path); `worktree`, the chantier's, brought to the merge
    when clean."""

    writing: bool
    worktree: Path | None = None


Whom = Callable[[int | None, str], Who]  # (spec, head) → who may write


@dataclass(frozen=True)
class Judged:
    """What git says of the base merged into the head: `tree` when clean."""

    base: str
    tree: str | None
    files: tuple[str, ...] = ()


class Clone:
    """tracerworks's main clone (`repo_dir`): fetches, merges in memory, makes
    a commit and pushes it — nothing is checked out."""

    def __init__(
        self, runner: Runner, repo_dir: Path, remote: str, base_branch: str
    ) -> None:
        self.run = runner
        self.repo = str(repo_dir)
        self.remote = remote
        self.base_branch = base_branch

    def _git(self, *argv: str) -> str:
        return checked(
            self.run(["git", "-C", self.repo, *argv]), f"git {argv[0]} ({self.repo})"
        )

    def _ref(self, branch: str) -> str:
        return f"refs/remotes/{self.remote}/{branch}"

    def fetch(self, branch: str) -> tuple[str, str]:
        """The base and the branch as the remote has them now: their heads."""
        self._git(
            "fetch", "--quiet", self.remote,
            f"+refs/heads/{self.base_branch}:{self._ref(self.base_branch)}",
            f"+refs/heads/{branch}:{self._ref(branch)}",
        )  # fmt: skip
        listed = self._git(
            "rev-parse", self._ref(self.base_branch), self._ref(branch)
        ).split()
        if len(listed) != 2:
            raise CommandError(texts.UNREADABLE_ANSWER.format(command="git rev-parse"))
        return listed[0], listed[1]

    def contains(self, head: str, base: str) -> bool:
        """`base` is in `head` already: nothing to merge."""
        argv = ["git", "-C", self.repo, "merge-base", "--is-ancestor", base, head]
        result = self.run(argv)
        if result.returncode in (0, 1):
            return result.returncode == 0
        checked(result, "git merge-base --is-ancestor")
        return False  # pragma: no cover — `checked` raised

    def judge(self, base: str, head: str) -> Judged:
        """git's merge of `base` into `head`, in memory: its tree, or the
        files in conflict."""
        result = self.run(
            [
                "git", "-C", self.repo, "merge-tree", "--write-tree",
                "--name-only", "--no-messages", head, base,
            ]
        )  # fmt: skip
        lines = [line for line in result.stdout.splitlines() if line.strip()]
        if result.returncode == 0 and lines:
            return Judged(base, lines[0].strip())
        if result.returncode == 1 and lines:
            return Judged(base, None, tuple(dict.fromkeys(lines[1:])))
        checked(result, "git merge-tree")
        raise CommandError(texts.UNREADABLE_ANSWER.format(command="git merge-tree"))

    def bases(self, base: str, head: str) -> int:
        return len(self._git("merge-base", "--all", base, head).split())

    def commit(self, tree: str, head: str, base: str, message: str) -> str:
        return self._git(
            "commit-tree", tree, "-p", head, "-p", base, "-m", message
        ).strip()

    def push(self, sha: str, branch: str) -> bool:
        """Pushed; False when the remote refused it (the head moved). Never
        forced."""
        result = self.run(
            [
                "git", "-C", self.repo, "push", "--quiet", self.remote,
                f"{sha}:refs/heads/{branch}",
            ]
        )  # fmt: skip
        if result.ok:
            return True
        said = (result.stderr + result.stdout).lower()
        if any(word in said for word in _MOVED):
            return False
        checked(result, "git push")
        return False  # pragma: no cover — `checked` raised


def clone_of(runner: Runner, settings: Settings) -> Clone:
    return Clone(runner, settings.repo_dir, settings.remote, settings.base_branch)


# --- the worktree --------------------------------------------------------------- #


def unclean(runner: Runner, worktree: Path, head: str) -> str | None:
    """Why the worktree is not clean on `head` (`NOT_ON_HEAD`: a commit not
    pushed, `DIRTY`: a file not committed, `UNREADABLE`); None: clean."""
    at = runner(["git", "-C", str(worktree), "rev-parse", "HEAD"])
    if not at.ok:
        return UNREADABLE
    if at.stdout.strip() != head:
        return NOT_ON_HEAD
    status = runner(["git", "-C", str(worktree), "status", "--porcelain"])
    if not status.ok:
        return UNREADABLE
    if status.stdout.strip():
        return DIRTY
    return None


def advance(runner: Runner, worktree: Path, head: str, merge: str) -> str | None:
    """The worktree brought to the merge when clean on `head`; None: done,
    else why not."""
    why = unclean(runner, worktree, head)
    if why is not None:
        return why
    moved = runner(["git", "-C", str(worktree), "merge", "--ff-only", "--quiet", merge])
    return None if moved.ok else NO_FAST_FORWARD


# --- one pull request ----------------------------------------------------------- #


@dataclass(frozen=True)
class Settled:
    """What a `CONFLICTING` became. `settled`: no conflict path for it this
    pass — merged now or before, the head moved, the base in it already, the
    push refused for a head that moved. Not settled: a real conflict,
    someone writing, git failing — today's path; a read failing (a fetch) is
    tried again at the next pass, a write failing (`commit-tree`, a push
    refused for a right) is recorded, and that head keeps today's path.
    `said`: the lines for the journal."""

    settled: bool
    said: tuple[str, ...] = ()


def _known(db: sqlite3.Connection, project: str, pull: int, head: str) -> str | None:
    row = db.execute(
        "SELECT outcome FROM false_conflict"
        " WHERE project = ? AND pull = ? AND head = ?",
        (project, pull, head),
    ).fetchone()
    return None if row is None else str(row[0])


def settle(
    db: sqlite3.Connection,
    clone: Clone,
    gh: GitHub,
    settings: Settings,
    pull: int,
    branch: str,
    head: str,
    who: Who,
    now: float,
) -> Settled:
    """GitHub says `pull` (`branch` at `head`) in conflict: merged by
    tracerworks when git merges it and no one writes on the branch."""
    project = settings.github_repo
    known = _known(db, project, pull, head)
    if known == MERGED:
        return Settled(True)  # GitHub has not read the merge yet
    if known == FAILED or who.writing:
        return Settled(False)
    try:  # reading: a failure (the network) is tried again at the next pass
        base, remote_head = clone.fetch(branch)
        if remote_head != head:
            return Settled(True)  # a push since GitHub's list: read again
        if clone.contains(head, base):
            return Settled(True)  # GitHub's view is behind: nothing to merge
        judged = clone.judge(base, head)
        if judged.tree is None:
            return Settled(False)
        bases = clone.bases(base, head)
    except CommandError as exc:
        line = texts.FALSE_CONFLICT_UNASKED.format(pull=pull, head=head[:7], error=exc)
        return Settled(False, (line,))
    try:  # writing: a failure (an identity, a right) is the head's, once
        message = texts.FALSE_CONFLICT_COMMIT.format(
            base=settings.base_branch, branch=branch, bases=bases
        )
        merge = clone.commit(judged.tree, head, base, message)
        if not clone.push(merge, branch):
            line = texts.FALSE_CONFLICT_REFUSED.format(pull=pull, head=head[:7])
            return Settled(True, (line,))
    except CommandError as exc:
        _record(db, project, pull, head, now, FAILED, error=str(exc))
        line = texts.FALSE_CONFLICT_FAILED.format(pull=pull, head=head[:7], error=exc)
        return Settled(False, (line,))
    why: str | None = None
    if who.worktree is not None:
        why = advance(clone.run, who.worktree, head, merge)
    _record(
        db, project, pull, head, now, MERGED,
        merge=merge, bases=bases,
        advanced=None if who.worktree is None else why is None, error=why,
    )  # fmt: skip
    said = [
        texts.FALSE_CONFLICT_MERGED.format(
            pull=pull, head=head[:7], merge=merge[:7], bases=bases
        )
    ]
    if who.worktree is not None:
        worktree = (
            texts.FALSE_CONFLICT_ADVANCED
            if why is None
            else texts.FALSE_CONFLICT_NOT_ADVANCED
        )
        reason = texts.FALSE_CONFLICT_WHY_NOT.get(why or "", why)
        said.append(worktree.format(pull=pull, path=who.worktree, why=reason))
    try:
        gh.comment(
            pull,
            COMMENT.format(
                base=settings.base_branch, head=head[:7], merge=merge[:7], bases=bases
            ),
        )
    except CommandError as exc:  # merged and recorded: said, not again
        said.append(texts.FALSE_CONFLICT_NOT_SAID.format(pull=pull, error=exc))
    return Settled(True, tuple(said))


def _record(
    db: sqlite3.Connection,
    project: str,
    pull: int,
    head: str,
    now: float,
    outcome: str,
    *,
    merge: str | None = None,
    bases: int | None = None,
    advanced: bool | None = None,
    error: str | None = None,
) -> None:
    db.execute(
        "INSERT OR IGNORE INTO false_conflict"
        " (project, pull, head, at, outcome, merge, bases, advanced, why)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            project, pull, head, int(now), outcome, merge, bases,
            None if advanced is None else int(advanced), error,
        ),
    )  # fmt: skip


# --- the pass ------------------------------------------------------------------- #


def spec_of(settings: Settings, branch: str) -> int | None:
    """The chantier of a branch; None: no worker of tracerworks."""
    parsed = settings.conventions.parse_branch(branch)
    return parsed[0] if parsed else None


def concerned(pull: Open, settings: Settings) -> bool:
    return (
        pull.mergeable == "CONFLICTING"
        and not pull.draft
        and pull.author in settings.trusted_logins
        and not pull.in_test(settings.merge_queue.testing_label)  # the queue's
        and bool(pull.branch)
    )


def tend(
    db: sqlite3.Connection,
    clone: Clone,
    gh: GitHub,
    settings: Settings,
    pulls: Sequence[Open],
    now: float,
    who: Whom,
) -> tuple[list[str], set[int]]:
    """One pass over the open pull requests: what it did, one line each, and
    the pull requests settled — no conflict path for them this pass."""
    said: list[str] = []
    settled: set[int] = set()
    for pull in pulls:
        if not concerned(pull, settings):
            continue
        spec = spec_of(settings, pull.branch)
        done = settle(
            db, clone, gh, settings, pull.number, pull.branch, pull.head,
            who(spec, pull.head), now,
        )  # fmt: skip
        said.extend(done.said)
        if done.settled:
            settled.add(pull.number)
    return said, settled


def resume_note(settings: Settings, pull: int, head: str) -> str:
    """For a resume (French, as its reason): the merge tracerworks pushed, still
    the head, while the worktree could not follow; "" otherwise, or when the
    base cannot be read."""
    try:
        with closing(store.connect(settings.history_db)) as db:
            row = db.execute(
                "SELECT merge, why FROM false_conflict WHERE project = ?"
                " AND pull = ? AND merge = ? AND advanced = 0",
                (settings.github_repo, pull, head),
            ).fetchone()
    except (OSError, sqlite3.Error, store.StoreError):
        return ""
    if row is None:
        return ""
    why = WHY_NOT.get(str(row[1]), str(row[1]))
    return RESUME_NOTE.format(base=settings.base_ref, merge=row[0][:7], why=why)
