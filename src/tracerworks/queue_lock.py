"""The merge queue's lock (spec tracerworks-dev#59, tracerworks-dev#60): a
pull request that contains another open pull request's work waits for that
one to merge.

THE RISK (30/11): #2813's worker merged #2805's branch into its own;
its pull request #2839, ready on the base, carried #2805's commits while
#2828 — #2805's own — was still open. Nothing kept the queue from testing
and merging #2839 first, were #2828 sent back: #2805's code would have
entered the base by the wrong door.

- **The lock**: before a ready, green pull request enters the queue, tracerworks
  reads the commits its head adds to the base (GitHub's comparison) and looks
  there for a head of every other OPEN pull request of the repository — its
  head now, and each earlier head its branch's runs name: the queue's own
  « update branch » moves the other's head out of this one's history, and a
  pull request branched from it an hour before still holds its work. Found:
  it does not enter, held for that one (table `merge_queue_hold`, `status`:
  « held: waits for #N to merge »), whatever brought it there — a chain
  started early (spec tracerworks-dev#59), or a worker that merged another branch by
  itself. The check is made before the entry, never in `queueable()`: a stay
  already open never goes `gone` for it; and again at a waiting stay's turn,
  before its test — one that entered before the other pull request opened
  leaves, sent back with « held », never tested. Its lock unread (GitHub
  refused): it does not enter, nor start, this pass; read again at the next.
  Two pull requests containing each other are both held, and the alert
  goes.
- **Released**, at each pass: the pull request it was held for merged, it is
  brought up to date with the base by GitHub's « update branch », as the
  queue does; once GitHub pushed it, the paths of every day — green, it
  enters as any; red, or a conflict refusing the update, its worker is
  resumed as for any red or conflict. Already up to date: released at once.
  The one it was held for, sent back by the queue, still holds it: open.
- **Its holder closed without merge**: `needs-human` on the spec of its
  chantier (its branch names it), with a comment naming the closed pull
  request, and the alert — said once. It stays held until a head of its
  no longer carries the closed one's head found in it (its worker rewrote
  it, on the operator's word), the holder reopens, or it closes; a new head
  that still carries it changes nothing. Taking it out by hand: `off_label`.
- **In the pass of the merge** (spec tracerworks-dev#81): the queue that
  just merged a pull request tends the holds for it at once — never a pass
  later — and reads GitHub's push of each update for a short while
  (`merge_queue.UPDATE_WAIT_S`); pushed by then, released in that pass, its
  entry judged in it too. Later, the next pass sees it, as any.
- Each hold and each release is written (`merge_queue_hold`) and said in the
  relauncher's journal.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Collection, Iterable, Sequence
from contextlib import closing
from dataclasses import dataclass
from typing import TYPE_CHECKING

from tracerworks import store, texts
from tracerworks.process import CommandError
from tracerworks.settings import Settings

if TYPE_CHECKING:  # merge_queue imports this module
    from tracerworks.merge_queue import GitHub, Pull


@dataclass(frozen=True)
class Other:
    """Another pull request of the repository: its heads, now and before."""

    number: int
    heads: frozenset[str]
    state: str = "OPEN"  # OPEN, CLOSED, MERGED


def held_for(pull: int, adds: Collection[str], others: Iterable[Other]) -> list[int]:
    """The other OPEN pull requests one of whose heads `adds` — the commits
    `pull`'s head adds to the base — contains, by number. A head already in
    the base is in no `adds`: containing it brings nothing in."""
    return sorted(
        other.number
        for other in others
        if other.number != pull and other.state == "OPEN" and other.heads & set(adds)
    )


# --- the record --------------------------------------------------------------- #

_COLUMNS = (
    "id, pull, held_for, head, found_head, at, updated_from, updated_at,"
    " closed_at, closed_head"
)


@dataclass(frozen=True)
class Hold:
    """An open hold: `pull` waits for `held_for` to merge."""

    id: int
    pull: int
    held_for: int
    head: str  # its head when held
    found_head: str  # the head of `held_for` found in it
    at: int
    #: `held_for` merged: its head before GitHub's « update branch »
    updated_from: str | None = None
    updated_at: int | None = None
    #: `held_for` closed without merge, said then; its head then
    closed_at: int | None = None
    closed_head: str | None = None


def holds(db: sqlite3.Connection, project: str) -> list[Hold]:
    """The open holds, by pull request then holder."""
    rows = db.execute(
        f"SELECT {_COLUMNS} FROM merge_queue_hold WHERE project = ?"
        " AND released_at IS NULL ORDER BY pull, held_for",
        (project,),
    ).fetchall()
    return [Hold(*row) for row in rows]


def holders(settings: Settings, pull: int) -> list[int]:
    """The pull requests `pull` is held for, by number."""
    with closing(store.connect(settings.history_db)) as db:
        found = holds(db, settings.github_repo)
    return [hold.held_for for hold in found if hold.pull == pull]


def alerts(db: sqlite3.Connection, project: str) -> list[tuple[int, int, str]]:
    """The holds only a human undoes — (pull, holder, why): `closed`, its
    holder closed without merge; `both`, two pull requests holding each
    other."""
    found = holds(db, project)
    pairs = {(h.pull, h.held_for) for h in found}
    said = []
    for hold in found:
        if hold.closed_at is not None:
            said.append((hold.pull, hold.held_for, "closed"))
        elif (hold.held_for, hold.pull) in pairs:
            said.append((hold.pull, hold.held_for, "both"))
    return said


def _hold(settings: Settings, pull: Pull, holder: int, found: str, now: float) -> None:
    with closing(store.connect(settings.history_db)) as db:
        db.execute(
            "INSERT OR IGNORE INTO merge_queue_hold"
            " (project, pull, held_for, head, found_head, at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (settings.github_repo, pull.number, holder, pull.head, found, int(now)),
        )


def _set(settings: Settings, hold: Hold, **values: object) -> None:
    columns = ", ".join(f"{name} = ?" for name in values)  # the code's names
    with closing(store.connect(settings.history_db)) as db:
        db.execute(
            f"UPDATE merge_queue_hold SET {columns} WHERE id = ?",
            (*values.values(), hold.id),
        )


def _release(
    settings: Settings, hold: Hold, outcome: str, now: float, said: list[str]
) -> None:
    _set(settings, hold, released_at=int(now), outcome=outcome)
    why = texts.QUEUE_RELEASED_WHY[outcome].format(holder=hold.held_for)
    said.append(texts.QUEUE_RELEASED.format(pull=hold.pull, why=why))


#: French: a worker's instruction, its resume after its lock released
#: (tracerworks-dev#61).
RESUME_NOTE = (
    "\n\n## Le verrou de la file de fusion\n\n"
    "Ta PR était retenue hors de la file de fusion : elle contient le travail de"
    " la PR #{holder}, qui a fusionné dans `{base}` depuis. {how} Ne pose pas"
    " `{testing}` et ne fusionne pas : une fois ta voie légère verte, ta PR entre"
    " seule dans la file.\n"
)
RESUME_UPDATED = (
    "tracerworks a mis ta branche à jour sur GitHub (un commit de fusion de"
    " `{base}`, sur `{remote}`) : fais `git pull` avant de corriger, puis adapte"
    " ton code à ce qui a vraiment fusionné."
)
RESUME_CONFLICT = (
    "GitHub a refusé de mettre ta branche à jour : elle est en conflit avec"
    " `{base}`. Fais `git fetch {remote}`, fusionne `{remote}/{base}` dans ta"
    " branche en gardant ce qui a fusionné, puis pousse."
)


def resume_note(
    db: sqlite3.Connection, settings: Settings, pull: int
) -> tuple[int, str] | None:
    """What the worker resumed after its lock released is told: its holder
    merged, its branch updated by GitHub or refused on a conflict — (when it
    was released, the note); None: no such release."""
    row = db.execute(
        "SELECT held_for, released_at, outcome FROM merge_queue_hold"
        " WHERE project = ? AND pull = ? AND outcome IN ('updated', 'conflict')"
        " ORDER BY released_at DESC, id DESC LIMIT 1",
        (settings.github_repo, pull),
    ).fetchone()
    if row is None:
        return None
    holder, at, outcome = int(row[0]), int(row[1]), str(row[2])
    named = {"base": settings.base_branch, "remote": settings.remote}
    how = (RESUME_UPDATED if outcome == "updated" else RESUME_CONFLICT).format(**named)
    testing = settings.merge_queue.testing_label
    note = RESUME_NOTE.format(holder=holder, how=how, testing=testing, **named)
    return at, note


# --- at the entry --------------------------------------------------------------- #


def lock(
    gh: GitHub,
    settings: Settings,
    entering: Sequence[Pull],
    listed: Sequence[Pull],
    now: float,
    said: list[str],
) -> set[int]:
    """The pull requests about to enter that do not: held for another open
    one a head of which theirs contains (written, said), or their lock
    unread this pass (said) — never entered unchecked."""
    out: set[int] = set()
    heads: dict[int, frozenset[str]] = {}
    for pull in entering:
        others = [p for p in listed if p.number != pull.number]
        if not others:
            continue
        try:
            adds = gh.adds(pull.head)
            for other in others:
                if other.number not in heads:
                    earlier = (
                        gh.earlier(other.branch, other.head) if other.branch else []
                    )
                    heads[other.number] = frozenset(
                        {other.head, *(e.sha for e in earlier)}
                    )
        except CommandError as exc:
            said.append(texts.QUEUE_LOCK_UNREAD.format(pull=pull.number, error=exc))
            out.add(pull.number)
            continue
        found = [Other(o.number, heads[o.number]) for o in others]
        for holder in held_for(pull.number, adds, found):
            sha = min(heads[holder] & adds)
            _hold(settings, pull, holder, sha, now)
            said.append(
                texts.QUEUE_HELD.format(pull=pull.number, holder=holder, sha=sha[:8])
            )
            out.add(pull.number)
    return out


# --- at each pass ----------------------------------------------------------------- #

#: French: written on the held pull request's spec, for the operator.
CLOSED_COMMENT = (
    "tracerworks : la PR #{pull} de ce chantier contient le travail de la PR"
    " #{holder}, fermée sans être fusionnée. Le verrou de la file de fusion la"
    " garde dehors : la fusionner ferait entrer ce travail dans `{base}` par"
    " elle. À décider : rouvrir #{holder} (le verrou attend alors sa fusion),"
    " retravailler #{pull} sans ses commits (une tête qui ne les contient plus"
    " la libère), la fermer, ou la sortir de la file (`{off}`) pour la fusionner"
    " à la main. `{label}` est posé en attendant.\n"
)


def tend(
    gh: GitHub,
    settings: Settings,
    listed: Sequence[Pull],
    now: float,
    said: list[str],
    *,
    holder: int | None = None,
) -> set[int]:
    """Each open hold, at each pass — those for `holder` only, when given:
    released when its pull request closed, or once its holder merged and it
    is up to date with the base — by GitHub's « update branch », refused on
    a conflict; a holder closed without merge asks a human, once. The pull
    requests still held. A GitHub call that fails keeps its hold, said; the
    others go on."""
    from tracerworks.merge_queue import UPDATE_TIMEOUT_S  # imports this module

    open_ = {p.number: p for p in listed}
    if holder is not None:
        found = holds_for(settings, holder)
    else:
        with closing(store.connect(settings.history_db)) as db:
            found = holds(db, settings.github_repo)
    updated: dict[int, str] = {}  # updated this pass: its head before
    still: set[int] = set()
    for hold in found:
        pull = open_.get(hold.pull)
        if pull is None:
            _release(settings, hold, "gone", now, said)
            continue
        if hold.updated_from is not None:
            if pull.head != hold.updated_from:
                _release(settings, hold, "updated", now, said)
                continue
            if now - (hold.updated_at or now) > UPDATE_TIMEOUT_S:
                _release(settings, hold, "update_lost", now, said)
                continue
            waiting = texts.QUEUE_HELD_UPDATING
            said.append(waiting.format(pull=pull.number, holder=hold.held_for))
            still.add(pull.number)
            continue
        if hold.held_for in open_:
            if hold.closed_at is not None:  # reopened: it holds as before
                _set(settings, hold, closed_at=None, closed_head=None)
            still.add(pull.number)
            continue
        try:
            held = _holder_gone(gh, settings, hold, pull, updated, now, said)
        except CommandError as exc:
            unread = texts.QUEUE_HOLD_UNREAD
            said.append(
                unread.format(pull=pull.number, holder=hold.held_for, error=exc)
            )
            held = True
        if held:
            still.add(pull.number)
    return still


#: In the pass of a merge, how long the push of an update GitHub accepted
#: is waited for, read again every `UPDATE_POLL_S` (spec tracerworks-dev#81):
#: a few seconds, never a frozen pass — past it, the next pass sees it.
UPDATE_WAIT_S = 10
UPDATE_POLL_S = 2


def release(
    gh: GitHub,
    settings: Settings,
    merged: int,
    listed: Sequence[Pull],
    now: float,
    said: list[str],
    sleep: Callable[[float], None],
) -> dict[int, Pull]:
    """In the pass that merged `merged` (spec tracerworks-dev#81): the pull
    requests it held, brought up to date with the base (`tend`), then read
    again on GitHub — each update's push until GitHub made it or
    `UPDATE_WAIT_S` went by, never longer. Those released up to date and
    held for nothing else, as GitHub lists them after the merge; never one
    whose update a conflict refused, nor any when GitHub cannot be read.
    `listed`: the open pull requests, `merged` left out."""
    concerned = {h.pull for h in holds_for(settings, merged)}
    concerned &= {p.number for p in listed}
    if not concerned:
        return {}
    tend(gh, settings, listed, now, said, holder=merged)
    waited = 0.0
    while True:
        pushes = [h for h in holds_for(settings, merged) if h.updated_from]
        try:
            fresh = {p.number: p for p in gh.pulls()}
        except CommandError as exc:  # the next pass reads them again
            unread = texts.QUEUE_HOLD_UNREAD
            for number in sorted(concerned):
                said.append(unread.format(pull=number, holder=merged, error=exc))
            return {}
        for hold in list(pushes):
            pull = fresh.get(hold.pull)
            if pull is not None and pull.head != hold.updated_from:
                _release(settings, hold, "updated", now, said)
                pushes.remove(hold)
        if not pushes or waited >= UPDATE_WAIT_S:
            break
        sleep(UPDATE_POLL_S)
        waited += UPDATE_POLL_S
    with closing(store.connect(settings.history_db)) as db:
        still = {h.pull for h in holds(db, settings.github_repo)}
        refused = {
            int(row[0])
            for row in db.execute(
                "SELECT pull FROM merge_queue_hold WHERE project = ? AND held_for = ?"
                " AND outcome = 'conflict'",
                (settings.github_repo, merged),
            )
        }
    entering = concerned - still - refused
    return {n: fresh[n] for n in sorted(entering) if n in fresh}


def holds_for(settings: Settings, holder: int) -> list[Hold]:
    """The open holds for `holder`."""
    with closing(store.connect(settings.history_db)) as db:
        found = holds(db, settings.github_repo)
    return [hold for hold in found if hold.held_for == holder]


def _holder_gone(
    gh: GitHub,
    settings: Settings,
    hold: Hold,
    pull: Pull,
    updated: dict[int, str],
    now: float,
    said: list[str],
) -> bool:
    """Its holder is no longer listed: merged, `pull` brought up to date and
    released once GitHub pushed it — or at once, up to date already, or
    refused on a conflict; closed without merge, a human asked; open after
    all (listed before it reopened), nothing. Whether `pull` is still held."""
    state = gh.pull_state(hold.held_for)
    if state == "OPEN":
        return True
    if state != "MERGED":
        if hold.closed_at is None:
            _ask(gh, settings, hold, pull, now, said)
            return True
        if pull.head == hold.closed_head:
            return True
        if hold.found_head not in gh.adds(pull.head):
            _release(settings, hold, "reworked", now, said)
            return False
        # a new head still carrying its work: read again at its next one
        _set(settings, hold, closed_head=pull.head)
        return True
    if pull.number in updated:  # another holder merged: updated already
        _set(settings, hold, updated_from=updated[pull.number], updated_at=int(now))
        return True
    main = gh.main()
    if gh.behind(main, pull.head) == 0:
        _release(settings, hold, "merged", now, said)
        return False
    if not gh.update(pull.number, pull.head):
        _release(settings, hold, "conflict", now, said)
        return False
    _set(settings, hold, updated_from=pull.head, updated_at=int(now))
    updated[pull.number] = pull.head
    done = texts.QUEUE_HELD_UPDATED
    said.append(done.format(pull=pull.number, holder=hold.held_for, sha=main[:8]))
    return True


def _ask(
    gh: GitHub, settings: Settings, hold: Hold, pull: Pull, now: float, said: list[str]
) -> None:
    """The holder closed without merge: the human label on the spec of
    `pull`'s chantier with a comment — on `pull` itself, no chantier's
    branch — then written: a refusal is said and tried at the next pass."""
    parsed = settings.conventions.parse_branch(pull.branch)
    label = settings.human_label
    body = CLOSED_COMMENT.format(
        pull=pull.number,
        holder=hold.held_for,
        base=settings.base_branch,
        label=label,
        off=settings.merge_queue.off_label,
    )
    try:
        if parsed is None:
            gh.comment(pull.number, body)
        else:
            gh.label_issue(parsed[0], label)
            gh.comment_issue(parsed[0], body)
    except CommandError as exc:
        failed = texts.QUEUE_HELD_CLOSED_NOT_SAID
        said.append(failed.format(pull=pull.number, holder=hold.held_for, error=exc))
        return
    _set(settings, hold, closed_at=int(now), closed_head=pull.head)
    issue = pull.number if parsed is None else parsed[0]
    said.append(
        texts.QUEUE_HELD_CLOSED.format(
            pull=pull.number, holder=hold.held_for, label=label, issue=issue
        )
    )
