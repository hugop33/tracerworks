"""One relauncher for the machine (spec tracerworks-dev#3, ticket #5).

`start-next` makes one pass for every project: the machine's limits count
the workers of all — `max_workers` sessions, its `in_flight` — and a
project's own `in_flight` bounds it alone. Each project gives its own
candidate; the machine chooses: `priority` first, then the project with the
fewest chantiers in flight, then the one that launched the least recently.
The guards of the machine — memory, quota, every project's runner — are
read once; each line of the journal names its project, or the machine.

What is judged is what the operator sees: which project's worker starts,
and what the journal says. The machine is `owner/repo` (tmux `widgets`,
runner `vps-1`) and `other/repo` (tmux `gadgets`, no runner, its own
`in_flight = 1`).
"""

from __future__ import annotations

import io
import json
from dataclasses import replace
from pathlib import Path

import pytest

from tests.tracerworks.fakes import FIXTURES, FakeRunner, fixture, recorded_machine
from tests.tracerworks.test_start_next import LABELED_BY_OPERATOR, gh_issue
from tracerworks import order
from tracerworks.cli import EXIT_OK, EXIT_REFUSED, Env, run
from tracerworks.order import Factory, Held, Role
from tracerworks.runtime.tmux import WINDOW_FORMAT
from tracerworks.settings import Settings

NOW = 1790413600.0
REPOS = {"owner": "owner/repo", "other": "other/repo"}
SESSIONS = {"owner": "widgets", "other": "gadgets"}
CLONES = {"owner": "/home/dev/dev/widgets", "other": "/home/dev/dev/gadgets"}
PRIORITY = [{"name": "ready-for-agent"}, {"name": "to-launch"}, {"name": "priority"}]
#: `other#12`'s Claude session, when a test gives it one
GADGETS_SESSION = "22222222-3333-4444-8555-666666666666"


def spec_and_ticket(n: int, *, priority: bool = False) -> list[dict[str, object]]:
    spec = gh_issue(n, f"Spec — chantier {n}", "…")
    if priority:
        spec["labels"] = PRIORITY
    return [spec, gh_issue(n + 1, f"ticket {n + 1}", f"Parent : #{n}.")]


def world(
    windows: dict[str, list[int]],
    backlog: dict[str, list[dict[str, object]]],
    runners: str = "runners-idle.json",
) -> FakeRunner:
    """Each project's worker windows (at work, no worktree) and open issues;
    `owner/repo`'s runner as `runners` says."""
    fake = FakeRunner()
    fake.answer("gh", "api", prefix=True, stdout="0\n")  # native blockers: none
    fake.answer("gh", "api", "--paginate", prefix=True, stdout=LABELED_BY_OPERATOR)
    fake.answer(
        "gh", "api", "repos/owner/repo/actions/runners", stdout=fixture(runners)
    )
    for slug, repo in REPOS.items():
        session, clone = SESSIONS[slug], CLONES[slug]
        listing = "".join(
            f"worker-{n}\tclaude\t1790413000\tclaude\n" for n in windows.get(slug, [])
        )
        fake.answer(
            "tmux", "list-windows", "-t", f"={session}", "-F", WINDOW_FORMAT,
            stdout=listing,
        )  # fmt: skip
        for n in windows.get(slug, []):
            fake.answer(
                "tmux", "capture-pane", "-p", "-t", f"={session}:=worker-{n}",
                stdout=fixture("pane-claude-working.txt"),
            )  # fmt: skip
        fake.answer("git", "-C", clone, "worktree", "list", "--porcelain")
        fake.answer(
            "gh", "issue", "list", "-R", repo, prefix=True,
            stdout=json.dumps(backlog.get(slug, [])),
        )  # fmt: skip
        fake.answer("gh", "pr", "list", "--repo", repo, prefix=True, stdout="[]")
        for item in backlog.get(slug, []):
            number = item["number"]
            fake.answer(
                "gh", "issue", "view", str(number), "-R", repo, "--json",
                "number,title,state,url",
                stdout=json.dumps(
                    {
                        "number": number, "title": item["title"], "state": "OPEN",
                        "url": f"https://github.com/{repo}/issues/{number}",
                    }
                ),
            )  # fmt: skip
        fake.answer("git", "-C", clone, "fetch", "--quiet", "origin")
        fake.answer("git", "-C", clone, "ls-remote", "--heads", "origin", prefix=True)
        fake.answer("git", "-C", clone, "branch", "--list", prefix=True)
        fake.answer("git", "-C", clone, "worktree", "add", prefix=True)
    return fake


def machine_env(
    tmp_path: Path,
    fake: FakeRunner,
    *,
    memory: str = "meminfo-roomy.txt",
    max_workers: int = 3,
    in_flight: int = 6,
    other_bound: int | None = 1,
    entered: dict[str, dict[int, int]] | None = None,
) -> Env:
    served = recorded_machine(tmp_path)
    meminfo = FIXTURES / memory if (FIXTURES / memory).exists() else Path(memory)
    owner, other = (
        replace(project, meminfo=meminfo, in_flight=in_flight)
        for project in served.projects
    )
    served = replace(
        served, projects=(owner, replace(other, project_in_flight=other_bound))
    )
    (tmp_path / "state.yaml").write_text(f"max_workers: {max_workers}\n")
    for project in served.projects:
        for spec, at in (entered or {}).get(project.slug, {}).items():
            order.enter(project, spec, at)
    return Env(
        served.projects[0],
        machine=served,
        runner=fake,
        now=lambda: NOW,
        sleep=lambda _: None,
        stdin=io.BytesIO(),
        out=io.StringIO(),
        err=io.StringIO(),
    )


def journal(env: Env) -> list[str]:
    out, err = env.out, env.err
    assert isinstance(out, io.StringIO) and isinstance(err, io.StringIO)
    return (out.getvalue() + err.getvalue()).splitlines()


def launched_in(
    launched: list[tuple[int, str, str]],
) -> list[tuple[str, int]]:
    """(repository, spec) of each worker started."""
    return [
        (primer.split("\n", 1)[0].removeprefix("Repository: "), spec)
        for spec, _, primer in launched
    ]


# --- the machine's limits -------------------------------------------------------


def test_max_workers_reached_by_both_projects_starts_nothing(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake = world(
        {"owner": [501], "other": [12]},
        {"owner": spec_and_ticket(600), "other": spec_and_ticket(30)},
    )
    env = machine_env(
        tmp_path,
        fake,
        max_workers=2,
        other_bound=None,
        entered={"owner": {501: int(NOW) - 200}, "other": {12: int(NOW) - 100}},
    )
    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert (
        "[machine] tracerworks: refused — no new worker: 2/2 sessions busy:"
        " owner#501 · other#12" in journal(env)
    ), journal(env)
    assert launched == []
    assert not fake.ran("gh", "issue", "list")  # the guards before the backlog


def test_the_machine_s_in_flight_counts_every_project(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake = world(
        {"owner": [501], "other": [12]},
        {"owner": spec_and_ticket(600), "other": spec_and_ticket(30)},
    )
    env = machine_env(tmp_path, fake, in_flight=2, other_bound=None)
    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert any(
        "no new worker: 2 in flight, the limit is 2" in line for line in journal(env)
    ), journal(env)
    assert launched == []


def test_a_project_s_own_limit_holds_it_alone(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """`other` has its one chantier in flight, its own limit: `owner` starts."""
    fake = world(
        {"other": [12]},
        {"owner": spec_and_ticket(600), "other": spec_and_ticket(30)},
    )
    env = machine_env(tmp_path, fake)
    assert run(env, ["start-next"]) == EXIT_OK, journal(env)
    assert launched_in(launched) == [("owner/repo", 600)]
    assert not fake.ran("gh", "issue", "list", "-R", "other/repo")


def test_with_each_project_at_its_own_limit_each_says_why(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake = world(
        {"owner": [501], "other": [12]},
        {"owner": spec_and_ticket(600), "other": spec_and_ticket(30)},
    )
    env = machine_env(tmp_path, fake)
    owner, other = env.served.projects
    env.machine = replace(
        env.served, projects=(replace(owner, project_in_flight=1), other)
    )
    env.settings = env.machine.projects[0]
    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert (
        "[machine] tracerworks: refused — no new worker:"
        " owner: 1 in flight in this project, its own limit is 1 — waits for a"
        " place; other: 1 in flight in this project, its own limit is 1 — waits"
        " for a place" in journal(env)
    ), journal(env)
    assert launched == []


# --- fairness between projects -----------------------------------------------------


def test_priority_goes_first_whatever_the_project(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake = world(
        {"owner": [501]},
        {
            "owner": spec_and_ticket(600, priority=True),
            "other": spec_and_ticket(30),
        },
    )
    env = machine_env(tmp_path, fake)
    assert run(env, ["start-next"]) == EXIT_OK, journal(env)
    assert launched_in(launched) == [("owner/repo", 600)]


def test_then_the_project_with_the_fewest_chantiers_in_flight(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake = world(
        {"owner": [501]},
        {"owner": spec_and_ticket(600), "other": spec_and_ticket(30)},
    )
    env = machine_env(tmp_path, fake)
    assert run(env, ["start-next"]) == EXIT_OK, journal(env)
    assert launched_in(launched) == [("other/repo", 30)]


@pytest.mark.parametrize(
    ("owner_at", "other_at", "first"),
    [(NOW - 100, NOW - 1000, "other/repo"), (NOW - 1000, NOW - 100, "owner/repo")],
)
def test_then_the_project_that_launched_the_least_recently(
    tmp_path: Path,
    launched: list[tuple[int, str, str]],
    owner_at: float,
    other_at: float,
    first: str,
) -> None:
    fake = world(
        {"owner": [501], "other": [12]},
        {"owner": spec_and_ticket(600), "other": spec_and_ticket(30)},
    )
    env = machine_env(
        tmp_path,
        fake,
        other_bound=None,
        entered={"owner": {501: int(owner_at)}, "other": {12: int(other_at)}},
    )
    assert run(env, ["start-next"]) == EXIT_OK, journal(env)
    assert [repo for repo, _ in launched_in(launched)] == [first]


# --- the machine's guards, read once ------------------------------------------------


def test_a_project_without_a_runner_never_holds_the_other(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake = world({}, {"other": spec_and_ticket(30)})
    env = machine_env(tmp_path, fake)
    assert run(env, ["start-next"]) == EXIT_OK, journal(env)
    assert launched_in(launched) == [("other/repo", 30)]
    assert not fake.ran("gh", "api", "repos/other/repo/actions/runners")
    assert len(fake.ran("gh", "api", "repos/owner/repo/actions/runners")) == 1


@pytest.mark.parametrize(
    ("runners", "starts"), [("runners.json", False), ("runners-idle.json", True)]
)
def test_a_busy_runner_of_one_project_raises_the_machine_s_floor(
    tmp_path: Path,
    launched: list[tuple[int, str, str]],
    runners: str,
    starts: bool,
) -> None:
    """3000 MB: above the floor (2500), under the floor with a CI running
    (3500) — `owner`'s runner holds `other`'s launch."""
    meminfo = tmp_path / "meminfo.txt"
    meminfo.write_text("MemTotal: 16000000 kB\nMemAvailable: 3072000 kB\n")
    fake = world({}, {"other": spec_and_ticket(30)}, runners=runners)
    env = machine_env(tmp_path, fake, memory=str(meminfo))
    code = run(env, ["start-next"])
    if starts:
        assert code == EXIT_OK, journal(env)
        assert launched_in(launched) == [("other/repo", 30)]
    else:
        assert code == EXIT_REFUSED
        assert launched == []
        assert any(
            "available memory 3000 MB < threshold 3500 MB (runner vps-1 busy" in line
            for line in journal(env)
        ), journal(env)


# --- the journal ----------------------------------------------------------------


def test_each_line_of_the_journal_names_its_project_or_the_machine(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake = world(
        {"owner": [501]},
        {"owner": spec_and_ticket(600), "other": spec_and_ticket(30)},
    )
    env = machine_env(tmp_path, fake)
    assert run(env, ["start-next"]) == EXIT_OK, journal(env)
    lines = journal(env)
    assert lines
    assert all(
        line.startswith(("[owner] ", "[other] ", "[machine] ")) for line in lines
    ), lines
    assert any(line.startswith("[other] worker-30 launched") for line in lines), lines
    assert any(line.startswith("[owner] #501 entered the factory") for line in lines)


def test_one_project_named_alone_acts_and_the_others_still_count(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    fake = world(
        {"owner": [501]},
        {"owner": spec_and_ticket(600, priority=True), "other": spec_and_ticket(30)},
    )
    env = machine_env(tmp_path, fake, max_workers=2)
    assert run(env, ["start-next", "--project", "owner"]) == EXIT_OK, journal(env)
    assert launched_in(launched) == [("owner/repo", 600)]
    assert not fake.ran("gh", "issue", "list", "-R", "other/repo")


# --- preemption: its victim on the whole machine ------------------------------------


def test_a_red_preempts_the_most_recent_chantier_in_dev_of_any_project() -> None:
    """Entries are times: the red (entered at 100) preempts the most recent
    chantier in dev entered after it, here another project's."""
    here = Factory(
        roles={7: Role.CI, 8: Role.DEVELOPMENT},
        entered={7: 100, 8: 200},
        set_aside={},
        limit=6,
        sessions_max=2,
        elsewhere=(
            Held("other", 12, Role.DEVELOPMENT, 300),
            Held("other", 13, Role.CI, 400),
        ),
        slug="owner",
    )
    assert here.sessions_free == 0
    assert here.describe_dev() == "owner#8 · other#12"
    assert here.machine_victim(7, lambda s: True, lambda h: True) == Held(
        "other", 12, Role.DEVELOPMENT, 300
    )
    # not at a safe point there: the most recent safe one, here
    assert here.machine_victim(7, lambda s: True, lambda h: False) == 8
    # a red entered after both: none ranked after it, it waits
    later = replace(here, entered={7: 500, 8: 200})
    assert later.machine_victim(7, lambda s: True, lambda h: True) is None


def test_start_counts_the_other_projects_workers_too(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """`start other#30` on a machine whose one session `owner`'s worker holds:
    it waits for a place, said with the machine's sessions."""
    fake = world({"owner": [501]}, {"other": spec_and_ticket(30)})
    env = machine_env(tmp_path, fake, max_workers=1)
    assert run(env, ["start", "other#30"]) == EXIT_REFUSED
    said = "\n".join(journal(env))
    assert "1/1 sessions busy: owner#501" in said and "#30 waits for a place" in said
    assert launched == []


def other_at_rest_entered_5th(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[FakeRunner, Env, Settings]:
    """`repo#520`'s pull request is red, every session of the machine busy —
    `repo#510` (entered 2nd) and `other#12` (entered 5th, at rest)."""
    from tests.tracerworks.test_set_aside import red_first
    from tracerworks.usage import project_dir

    fake, env, _, _ = red_first(tmp_path, windows=(510,))
    other = recorded_machine(tmp_path).projects[1]
    worktree = other.worktree_root / "12"
    fake.answer(
        "tmux", "list-windows", "-t", "=gadgets", "-F", WINDOW_FORMAT,
        stdout="worker-12\tclaude\t1790413000\tclaude\n",
    )  # fmt: skip
    fake.answer(
        "tmux", "capture-pane", "-p", "-t", "=gadgets:=worker-12",
        stdout=fixture("pane-claude-idle.txt"),
    )  # fmt: skip
    fake.answer(
        "git", "-C", "/home/dev/dev/gadgets", "worktree", "list", "--porcelain",
        stdout=f"worktree {worktree}\nHEAD {'4' * 40}\nbranch refs/heads/agent/12-x\n",
    )  # fmt: skip
    fake.answer(
        "git", "-C", str(worktree), "status", "--porcelain=v2", "--branch",
        stdout=fixture("status-501.txt"),
    )  # fmt: skip
    config = tmp_path / "claude"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    folder = project_dir(config / "projects", worktree)
    folder.mkdir(parents=True)
    (folder / f"{GADGETS_SESSION}.jsonl").write_text("{}\n")
    order.enter(other, 12, 5)
    machine = replace(recorded_machine(tmp_path), projects=(env.settings, other))
    return fake, replace(env, machine=machine), other


def test_a_red_preempts_another_project_s_chantier_entered_after_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    launched: list[tuple[int, str, str]],
) -> None:
    """`other#12` is set aside for it, `repo#510` never touched."""
    from tests.tracerworks.fakes import target
    from tests.tracerworks.test_order import SESSION

    fake, env, other = other_at_rest_entered_5th(tmp_path, monkeypatch)

    assert run(env, ["start-next"]) == EXIT_OK, "\n".join(journal(env))

    assert fake.ran("tmux", "kill-window", "-t", "=gadgets:=worker-12")
    assert not fake.ran("tmux", "kill-window", "-t", target("worker-510"))
    [record] = order.set_aside_records(other).values()
    assert (record.spec, record.session, record.for_spec) == (12, GADGETS_SESSION, 520)
    said = "\n".join(journal(env))
    assert "[other] #12 set aside" in said
    assert "[repo] #520: PR #720 needs its worker — worker-520 resumed" in said
    assert f"--resume {SESSION}" in " ".join(
        " ".join(c.argv) for c in fake.ran("tmux", "new-window")
    )


def test_another_project_s_chantier_waiting_on_its_job_is_not_preempted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    launched: list[tuple[int, str, str]],
) -> None:
    """Spec tracerworks-dev#101: `other#12` at rest waits on its replay;
    `repo#510`, resumed a minute ago, keeps its session too — the red
    waits, and says for whom."""
    from tests.tracerworks.test_background import job_in_scope
    from tests.tracerworks.test_order import in_state_since

    fake, env, other = other_at_rest_entered_5th(tmp_path, monkeypatch)
    job_in_scope(other.proc, other.conventions, 12, 12)
    in_state_since(env, 510, int(NOW) - 60, "development")

    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert not fake.ran("tmux", "kill-window")
    assert order.set_aside_records(other) == {}
    assert (
        "#520's red waits: other#12 waits on its background job"
        " (12 min, past 60 min it goes)" in "\n".join(journal(env))
    )


def test_the_machine_s_runners_are_read_as_one() -> None:
    """One unreadable holds every launch — « unknown » is never « free »;
    one busy raises the machine's floor; a project without one counts none."""
    from tracerworks.github import RunnerStatus
    from tracerworks.guards import on_the_machine

    idle, busy = (
        RunnerStatus("vps-1", "online", False),
        RunnerStatus("vps-2", "online", True),
    )
    unknown, none = (
        RunnerStatus("gone-1", "unknown", None),
        RunnerStatus("", "none", None),
    )
    assert on_the_machine([idle]) is idle
    assert on_the_machine([busy, unknown, idle]) == unknown
    assert on_the_machine([idle, none, busy]) == busy
    assert on_the_machine([none, idle]) == idle
    assert on_the_machine([none, none]).status == "none"


def test_with_nothing_in_flight_the_project_that_launched_last_waits(
    tmp_path: Path, launched: list[tuple[int, str, str]]
) -> None:
    """Both projects empty: `owner`, first in the file, launched a moment
    ago (its chantier seen in development, then gone) — `other` goes first;
    the file's order never makes a project wait for ever."""
    from contextlib import closing

    from tracerworks import chantier_state, store
    from tracerworks.chantier_state import Phase, State

    fake = world({}, {"owner": spec_and_ticket(600), "other": spec_and_ticket(30)})
    env = machine_env(tmp_path, fake)
    with closing(store.connect(env.settings.history_db)) as db:
        chantier_state.record(
            db, "owner/repo", 590, State(Phase.DEVELOPMENT, None, "test"), None,
            int(NOW) - 600,
        )  # fmt: skip
    assert run(env, ["start-next"]) == EXIT_OK, journal(env)
    assert launched_in(launched) == [("other/repo", 30)]


def test_the_workers_token_is_tried_against_the_project_chosen(
    tmp_path: Path,
    launched: list[tuple[int, str, str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The guards are read with the first project that has room (`owner`);
    the fair choice gives `other` (nothing in flight): its own repository's
    token says no — nothing starts, said in its name."""
    from tracerworks.runtime.tmux_worktree import TmuxWorktreeRuntime

    monkeypatch.setattr(
        TmuxWorktreeRuntime,
        "launch_blocker",
        lambda self, provider: (
            "the workers' token cannot write other/repo"
            if self.settings.slug == "other"
            else None
        ),
    )
    fake = world(
        {"owner": [501]},
        {"owner": spec_and_ticket(600), "other": spec_and_ticket(30)},
    )
    env = machine_env(tmp_path, fake)
    assert run(env, ["start-next"]) == EXIT_REFUSED
    assert launched == []
    assert (
        "[other] tracerworks: refused — the workers' token cannot write other/repo"
        in journal(env)
    ), journal(env)
