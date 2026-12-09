"""The machine's workshop (spec tracerworks-dev#3, ticket #7): `status`, the
snapshot, the dashboard's actions and the alerts on a machine of two projects.

The machine is said once — its VPS, memory, quota, runners, Actions minutes;
each project with its slug and its repository, and every link, star and
action aimed at its own repository.
"""

from __future__ import annotations

import base64
import io
import json
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests.tracerworks.fakes import FakeRunner, fixture, recorded_machine
from tests.tracerworks.test_machine_pass import machine_env, world
from tests.tracerworks.test_serve import GOOD, SECRET
from tests.tracerworks.test_serve_settings import ACTION
from tracerworks import cli, store
from tracerworks.alerts import Condition, conditions, send_pending, step
from tracerworks.build_cache import BuildCache
from tracerworks.cli import EXIT_OK, run
from tracerworks.machine import Machine
from tracerworks.quotas import actions_cache
from tracerworks.recorder import Recorder
from tracerworks.serve import Dashboard, Defaults, Response, SnapshotCache, Star
from tracerworks.snapshot import build_machine_snapshot
from tracerworks.state_file import State, assign, assign_project, load


def text(env_out: object) -> str:
    assert isinstance(env_out, io.StringIO)
    return env_out.getvalue()


# --- status ---------------------------------------------------------------------


def test_status_says_each_project_then_the_machine(tmp_path: Path) -> None:
    fake = world({"owner": [501], "other": [12]}, {})
    env = machine_env(tmp_path, fake, other_bound=None)
    assert run(env, ["status"]) == EXIT_OK, text(env.err)
    lines = text(env.out).splitlines()
    owner, other, machine = (
        lines.index("── owner · owner/repo ──"),
        lines.index("── other · other/repo ──"),
        lines.index("── the machine ──"),
    )
    assert owner < other < machine
    assert any(line.startswith("#501 ") for line in lines[owner:other])
    assert any(line.startswith("#12 ") for line in lines[other:machine])
    said_machine = lines[machine + 1 :]
    assert [line for line in said_machine if "provider claude" in line]
    # the runners, memory and quota once: in the machine's part only
    assert sum("provider claude" in line for line in lines) == 1
    assert len(fake.ran("gh", "api", "repos/owner/repo/actions/runners")) == 1


def test_status_json_gives_the_projects_then_the_machine(tmp_path: Path) -> None:
    fake = world({"owner": [501], "other": [12]}, {})
    env = machine_env(tmp_path, fake, other_bound=None)
    assert run(env, ["status", "--json"]) == EXIT_OK, text(env.err)
    said = json.loads(text(env.out))
    assert [(p["slug"], p["repo"]) for p in said["projects"]] == [
        ("owner", "owner/repo"),
        ("other", "other/repo"),
    ]
    assert [[w["spec"] for w in p["workers"]] for p in said["projects"]] == [
        [501],
        [12],
    ]
    assert "runner" not in said["projects"][0]
    assert said["machine"]["runner"]["name"] == "vps-1"
    assert said["machine"]["provider"] == "claude"


def test_status_of_one_project_named_is_that_project_s_as_before(
    tmp_path: Path,
) -> None:
    fake = world({"owner": [501], "other": [12]}, {})
    env = machine_env(tmp_path, fake, other_bound=None)
    assert run(env, ["status", "--project", "other"]) == EXIT_OK, text(env.err)
    lines = text(env.out).splitlines()
    assert any(line.startswith("#12 ") for line in lines)
    assert not any(line.startswith("#501 ") for line in lines)
    assert not any(line.startswith("── ") for line in lines)


# --- the snapshot: the machine once, each project its slug and repository --------


NOW = 1790413600.0


def failing_github(fake: FakeRunner) -> FakeRunner:
    """Every read the snapshot makes besides the workers: unknown, said so."""
    for program in ("gh", "git", "systemctl", "df", "du", "journalctl"):
        fake.answer(program, prefix=True, returncode=1)
    fake.answer(
        "gh", "api", "repos/owner/repo/actions/runners",
        stdout=fixture("runners-idle.json"),
    )  # fmt: skip
    return fake


def with_billing_token(served: Machine, tmp_path: Path) -> Machine:
    token = tmp_path / "billing.token"
    token.write_text("github_pat_x\n")
    token.chmod(0o600)
    return replace(
        served,
        projects=tuple(replace(p, billing_token_file=token) for p in served.projects),
    )


class Billing:
    """GitHub's billing, each account's summary asked once at most."""

    def __init__(self) -> None:
        self.asked: list[str] = []

    def __call__(self, url: str, token: str) -> tuple[int, bytes]:
        self.asked.append(url.split("/users/", 1)[1].split("/", 1)[0])
        return 200, b'{"usageItems": [{"product": "actions", "grossQuantity": 120}]}'


def machine_snapshot(
    tmp_path: Path,
    served: Machine | None = None,
    max_workers: int = 2,
    state: State | None = None,
) -> tuple[dict[str, Any], Billing]:
    fake = failing_github(world({"owner": [501], "other": [12]}, {}))
    env = machine_env(tmp_path, fake, other_bound=None)
    served = with_billing_token(served or env.served, tmp_path)
    billing = Billing()
    state = State(max_workers=max_workers) if state is None else state
    snapshot = build_machine_snapshot(
        fake, served, state, NOW, tmp_path / "projects", billing=billing,
    )  # fmt: skip
    return snapshot, billing


def test_the_snapshot_says_the_machine_once_and_each_project_with_its_repo(
    tmp_path: Path,
) -> None:
    snapshot, _ = machine_snapshot(tmp_path)
    assert set(snapshot) == {"generated_at", "machine", "projects"}
    machine = snapshot["machine"]
    assert machine["vps"]["memory_available_mb"] is not None
    assert (machine["in_flight"], machine["in_flight_limit"]) == (2, 6)
    assert (machine["max_workers"], machine["sessions"]) == (2, 2)
    owner, other = snapshot["projects"]
    assert (owner["slug"], owner["repo"]) == ("owner", "owner/repo")
    assert (other["slug"], other["repo"]) == ("other", "other/repo")
    assert [w["spec"] for w in owner["workers"]] == [501]
    assert [w["spec"] for w in other["workers"]] == [12]
    for project in (owner, other):
        assert "vps" not in project and "max_workers" not in project
        # its next pass sees the machine's sessions, both projects' workers
        assert "2/2 sessions busy" in project["relauncher"]["refusal"]


def test_each_project_s_look_is_its_rank_s_pastel_and_its_slug(
    tmp_path: Path,
) -> None:
    """Spec tracerworks-dev#157: nothing chosen, as before the setting."""
    snapshot, _ = machine_snapshot(tmp_path)
    assert [p["look"] for p in snapshot["projects"]] == [
        {"color": "blue", "short": "owner"},
        {"color": "peach", "short": "other"},
    ]


def test_a_look_set_by_the_settings_route_is_the_snapshot_s(tmp_path: Path) -> None:
    """Spec tracerworks-dev#157: the colour and the trigram written by
    `POST /settings`, read back resolved; a trigram another project's
    has, refused by the same route with its name, nothing written."""
    files = Defaults(
        projects={"owner": {}, "other": {}},
        repos={"owner": "owner/repo", "other": "other/repo"},
    )
    state = tmp_path / "config" / "state.yaml"
    clock = [NOW]
    dashboard = Dashboard(
        SECRET,
        SnapshotCache(lambda: {}, lambda: clock[0], store=tmp_path / "d.json",
                      spawn=lambda job: job()),
        lambda: clock[0],
        log=lambda _: None,
        state=state,
        defaults=lambda: files,
    )  # fmt: skip

    def post(payload: dict[str, object]) -> Response:
        clock[0] += 2  # past the write floor
        raw = json.dumps(payload).encode()
        return dashboard.handle("POST", "/settings", GOOD, ACTION, raw)

    set_: dict[str, object] = {
        "project": "other",
        "display.color": "brick",
        "display.short": "ot",
    }
    answer = post(set_)
    assert answer.status == 200, answer.body
    (tmp_path / "w").mkdir()
    snapshot, _ = machine_snapshot(tmp_path / "w", state=load(state))
    assert [p["look"] for p in snapshot["projects"]] == [
        {"color": "blue", "short": "owner"},
        {"color": "brick", "short": "ot"},
    ]

    written = state.read_text()
    refused = post({"project": "owner", "display.short": "ot"})
    assert refused.status == 400
    assert b"'ot' is taken by the project other" in refused.body
    assert state.read_text() == written


def test_the_actions_minutes_are_read_once_per_owner_account(tmp_path: Path) -> None:
    snapshot, billing = machine_snapshot(tmp_path)
    assert billing.asked == ["owner", "other"]
    vps = snapshot["machine"]["vps"]
    assert vps["actions_quota"]["error"] is None
    [others] = vps["actions_quotas_others"]
    assert others["account"] == "other"


def finished_run(fake: FakeRunner, repo: str, run_id: int) -> None:
    """`repo`'s listing: one run finished an hour before NOW, its jobs over."""
    listed = {
        "id": run_id, "name": "CI", "head_branch": "main", "status": "completed",
        "conclusion": "success", "run_attempt": 1, "pull_requests": [],
        "run_started_at": "2026-09-26T08:00:00Z", "updated_at": "2026-09-26T08:06:00Z",
    }  # fmt: skip
    fake.answer(
        "gh", "api", f"repos/{repo}/actions/runs?per_page=100",
        stdout=json.dumps({"workflow_runs": [listed]}),
    )  # fmt: skip
    done = {"id": 1, "name": "test", "status": "completed", "conclusion": "success"}
    fake.answer(
        "gh", "api", f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100",
        stdout=json.dumps({"jobs": [done]}),
    )  # fmt: skip


def test_each_project_s_finished_runs_are_asked_once_for_the_life_of_serve(
    tmp_path: Path,
) -> None:
    """tracerworks-dev#116: one project's build no longer forgets the other's
    finished runs — each asked once, however many builds and projects."""
    fake = failing_github(world({"owner": [501], "other": [12]}, {}))
    env = machine_env(tmp_path, fake, other_bound=None)
    finished_run(fake, "owner/repo", 41)
    finished_run(fake, "other/repo", 42)
    caches: dict[str, BuildCache] = {}
    for _ in range(3):
        snapshot = build_machine_snapshot(
            fake, env.served, State(), NOW, tmp_path / "projects", caches=caches,
            billing=lambda url, token: (500, b""),
        )  # fmt: skip
    for repo, run_id in (("owner/repo", 41), ("other/repo", 42)):
        asked = f"repos/{repo}/actions/runs/{run_id}/jobs?per_page=100"
        assert len(fake.ran("gh", "api", asked)) == 1, repo
    owner, other = snapshot["projects"]
    assert [r["id"] for r in owner["control"]["recent_runs"]] == [41]
    assert [r["id"] for r in other["control"]["recent_runs"]] == [42]


def test_an_account_the_token_cannot_read_is_said_not_supported(
    tmp_path: Path,
) -> None:
    """An organization's billing answers no to the user's token: said, never
    a zero."""

    class OrgRefused(Billing):
        def __call__(self, url: str, token: str) -> tuple[int, bytes]:
            super().__call__(url, token)
            if "/users/other/" in url:
                return 404, b'{"message": "Not Found"}'
            return 200, b'{"usageItems": []}'

    fake = failing_github(world({"owner": [501], "other": [12]}, {}))
    env = machine_env(tmp_path, fake, other_bound=None)
    billing = OrgRefused()
    snapshot = build_machine_snapshot(
        fake, with_billing_token(env.served, tmp_path), State(), NOW,
        tmp_path / "projects", billing=billing,
    )  # fmt: skip
    [other] = snapshot["machine"]["vps"]["actions_quotas_others"]
    assert other["used_minutes"] is None
    assert "an organization's are not supported" in other["error"]
    assert snapshot["machine"]["vps"]["actions_quota"]["error"] is None


def test_two_projects_of_one_account_read_its_minutes_once(tmp_path: Path) -> None:
    served = recorded_machine_one_owner(tmp_path)
    snapshot, billing = machine_snapshot(tmp_path, served)
    assert billing.asked == ["owner"]
    assert "actions_quotas_others" not in snapshot["machine"]["vps"]


def recorded_machine_one_owner(tmp_path: Path) -> Machine:
    served = recorded_machine(tmp_path)
    owner, other = served.projects
    return replace(
        served, projects=(owner, replace(other, github_repo="owner/gadgets"))
    )


def test_the_recorders_of_one_account_read_its_minutes_once(tmp_path: Path) -> None:
    served = with_billing_token(recorded_machine_one_owner(tmp_path), tmp_path)
    billing = Billing()
    shared = served.shared
    recorders = [
        Recorder(
            project, failing_github(FakeRunner()), lambda: NOW,
            billing=billing, err=io.StringIO(), scopes=served.scopes,
            machine=i == 0, actions_cache=actions_cache(shared, project.owner),
        )
        for i, project in enumerate(served.projects)
    ]  # fmt: skip
    for recorder in recorders:
        recorder.sample(NOW)
    assert billing.asked == ["owner"]


def test_snapshot_on_a_machine_prints_the_machine_and_one_project_named(
    tmp_path: Path,
) -> None:
    fake = failing_github(world({"owner": [501], "other": [12]}, {}))
    env = machine_env(tmp_path, fake, other_bound=None)
    assert run(env, ["snapshot"]) == EXIT_OK, text(env.err)
    whole = json.loads(text(env.out))
    assert [p["slug"] for p in whole["projects"]] == ["owner", "other"]
    env = machine_env(tmp_path, fake, other_bound=None)
    assert run(env, ["snapshot", "--project", "other"]) == EXIT_OK, text(env.err)
    one = json.loads(text(env.out))
    assert one["repo"] == "other/repo" and "vps" in one


# --- the workshop's actions: each aimed at its project's repository ---------------


def test_a_star_goes_to_the_repository_of_its_project(tmp_path: Path) -> None:
    fake = FakeRunner()
    fake.answer(
        "gh", "issue", "view", "42", "-R", "other/repo", "--json", "state,labels",
        stdout=json.dumps({"state": "OPEN", "labels": []}),
    )  # fmt: skip
    fake.answer("gh", "issue", "edit", "42", "-R", "other/repo", prefix=True)
    cache = SnapshotCache(lambda: {}, lambda: 1000.0, store=tmp_path / "s.json")
    journal: list[str] = []
    dashboard = Dashboard(
        "secret", cache, lambda: 1000.0,
        star=Star(fake, "owner/repo", "starred"),
        stars={
            "owner": Star(fake, "owner/repo", "starred"),
            "other": Star(fake, "other/repo", "starred"),
        },
        log=journal.append,
    )  # fmt: skip
    auth = "Basic " + base64.b64encode(b"sam:secret").decode()
    headers = {"X-Agentctl-Action": "star", "Content-Type": "application/json"}

    def post(payload: object) -> Any:
        return dashboard.handle(
            "POST", "/star", auth, headers, json.dumps(payload).encode()
        )

    answer = post({"number": 42, "is_starred": True, "project": "other"})
    assert answer.status == 200, answer.body
    assert json.loads(answer.body)["project"] == "other"
    [edit] = [c.argv for c in fake.ran("gh", "issue", "edit")]
    assert edit[:6] == ("gh", "issue", "edit", "42", "-R", "other/repo")
    assert journal == ["star other#42 on: put"]
    assert post({"number": 42, "is_starred": True, "project": "nobody"}).status == 400
    assert post({"number": 42, "is_starred": True, "project": "Bad!"}).status == 400


def test_each_history_tab_reads_the_project_it_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[str, int]] = []

    def delivery(
        db: Path, repo: str, workflow: str, pr: int, has_prod: bool = True
    ) -> dict[str, Any]:
        asked.append((repo, pr))
        return {"error": None}

    monkeypatch.setattr(cli, "build_delivery", delivery)
    env = machine_env(tmp_path, FakeRunner())
    routes = cli.served_history(env, env.served.projects)
    routes["delivered"]({"pr": "7", "project": "other"})
    routes["delivered"]({"pr": "8"})
    assert asked == [("other/repo", 7), ("owner/repo", 8)]
    refused = routes["delivered"]({"pr": "9", "project": "nobody"})
    assert "no project 'nobody'" in refused["error"]


def test_the_trends_read_the_slopes_and_half_lives_set_at_each_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spec tracerworks-dev#123, ticket #127: the Trends' slopes and
    half-lives set in the Settings hold at the next request of the trends and
    the measures, without a restart; a state file that cannot be read leaves
    the files' values."""
    asked: list[tuple[int, int, int, int]] = []

    def trends(
        db: Path,
        repo: str,
        now: float,
        actions: int,
        week: int,
        week_half: int,
        actions_half: int,
        account: str | None,
    ) -> dict[str, Any]:
        asked.append((actions, week, week_half, actions_half))
        return {}  # fmt: skip

    monkeypatch.setattr(cli, "build_trends", trends)
    env = machine_env(tmp_path, FakeRunner())
    routes = cli.served_history(env, env.served.projects)
    routes["trends"]({})
    files = asked[-1]
    env.settings.state_file.parent.mkdir(parents=True, exist_ok=True)
    env.settings.state_file.write_text(
        "history:\n  actions_slope_days: 3\n  claude_week_half_life_hours: 9\n"
    )
    routes["trends"]({"project": "other"})
    assert asked[-1] == (3, files[1], 9, files[3])
    env.settings.state_file.write_text("max_workers: nine\n")
    routes["trends"]({})
    assert asked[-1] == files


# --- the alerts: each names its project, or the machine ----------------------------


def alerts_of(tmp_path: Path, *, machine: bool, named: bool) -> list[str]:
    with closing(store.connect(tmp_path / "a.sqlite3")) as db:
        store.insert(
            db,
            "vps_sample",
            [{"at": int(NOW), "source": "live", "disk_used_percent": 95}],
        )
        alarming, known = conditions(
            db, "other/repo", "main", "ci.yml", NOW, operator="Sam",
            human_label="needs-human", blocked={}, machine=machine, named=named,
        )  # fmt: skip
        step(db, alarming, known, NOW)
        sent: list[str] = []
        send_pending(db, NOW, sent.append)
        return sent


def test_the_machine_s_alerts_say_they_are_the_machine_s(tmp_path: Path) -> None:
    assert alerts_of(tmp_path, machine=True, named=True) == [
        "🔴 VPS disk at 95% (threshold 90%) — the machine"
    ]


def test_a_project_s_recorder_leaves_the_machine_s_alerts_to_the_machine(
    tmp_path: Path,
) -> None:
    assert alerts_of(tmp_path, machine=False, named=True) == []


def test_one_project_alone_says_its_alerts_as_before(tmp_path: Path) -> None:
    assert alerts_of(tmp_path, machine=True, named=False) == [
        "🔴 VPS disk at 95% (threshold 90%)"
    ]


# --- each project's settings (spec tracerworks-dev#123, ticket #127) ---------------


def test_a_wait_set_for_one_project_changes_that_project_alone(tmp_path: Path) -> None:
    """A `[waits]` delay set for owner in the Settings: owner's snapshot
    says it, other's keeps its file's; the machine's limit set holds for
    the machine."""
    fake = failing_github(world({"owner": [501], "other": [12]}, {}))
    env = machine_env(tmp_path, fake, other_bound=None)
    served = with_billing_token(env.served, tmp_path)
    state = assign(
        assign_project(
            State(max_workers=2),
            "owner",
            {"waits.red_unowned_minutes": 40, "waits.low_memory_minutes": 30},
        ),
        {"in_flight": 4},
    )
    snapshot = build_machine_snapshot(
        fake, served, state, NOW, tmp_path / "projects", billing=Billing()
    )
    owner, other = snapshot["projects"]
    assert (owner["red_unowned_minutes"], other["red_unowned_minutes"]) == (40, 15)
    assert (owner["low_memory_minutes"], other["low_memory_minutes"]) == (30, 15)
    assert snapshot["machine"]["in_flight_limit"] == 4
    # the machine's block says the machine's, never its first project's own
    assert snapshot["machine"]["low_memory_minutes"] == 15
    for_all = assign(state, {"waits.low_memory_minutes": 20})
    snapshot = build_machine_snapshot(
        fake, served, for_all, NOW, tmp_path / "projects", billing=Billing()
    )
    owner, other = snapshot["projects"]
    assert (owner["low_memory_minutes"], other["low_memory_minutes"]) == (30, 20)
    assert snapshot["machine"]["low_memory_minutes"] == 20


def test_a_chantier_s_alert_off_for_one_project_is_still_sent_for_the_other(
    tmp_path: Path,
) -> None:
    """`waiting` switched off on owner's page: owner's episode opens
    silenced, other's is sent; the machine's own families stay the
    machine's switch."""
    served = recorded_machine(tmp_path)
    recorder = Recorder(
        served.shared, FakeRunner(), lambda: NOW, err=io.StringIO(),
        scopes=served.scopes, repos={p.slug: p.github_repo for p in served.projects},
    )  # fmt: skip
    state = assign(
        assign_project(State(), "owner", {"alerts.waiting": False}),
        {"alerts.disk": False},
    )
    silence = recorder.silence(state)
    alarming = [
        Condition("waiting owner/repo #12", "owner/repo", "owner's #12 waits"),
        Condition("waiting other/repo #12", "other/repo", "other's #12 waits"),
        Condition("disk", None, "disk at 95%"),
    ]
    with closing(store.connect(tmp_path / "a.sqlite3")) as db:
        step(db, alarming, set(), NOW, silence)
        sent: list[str] = []
        send_pending(db, NOW, sent.append, silence)
    assert sent == ["🔴 other's #12 waits"]
    everything = recorder.silence(assign(state, {"alerts.telegram": False}))
    assert everything.mutes("waiting other/repo #12", "other/repo")


def test_the_stream_watches_what_each_project_s_local_reading_reads(
    tmp_path: Path,
) -> None:
    """Spec tracerworks-dev#117: a hook line of either project moves the
    fingerprint — its hooks, state, relauncher's journal, base and `-wal`."""
    served = recorded_machine(tmp_path)
    watched = cli.watched_paths(served.projects)
    for project in served.projects:
        db = project.history_db
        for path in (
            project.cache_dir / "hooks",
            project.state_file,
            project.relauncher_log,
            db,
            db.with_name(db.name + "-wal"),
        ):
            assert path in watched, path
    assert len(watched) == len(set(watched))


def test_each_project_keeps_its_chantiers_titles_from_one_build_to_the_next(
    tmp_path: Path,
) -> None:
    """#142: what serve keeps of a title is the project's own — a spec no
    longer read open names its card from it, never from the other's."""
    fake = failing_github(world({"owner": [501], "other": [12]}, {}))
    env = machine_env(tmp_path, fake, other_bound=None)
    caches = {
        "owner": BuildCache(titles={501: "Owner's", 12: "Wrong"}),
        "other": BuildCache(titles={12: "Other's", 501: "Wrong"}),
    }
    snapshot = build_machine_snapshot(
        fake, env.served, State(), NOW, tmp_path / "projects", caches=caches,
        billing=lambda url, token: (500, b""),
    )  # fmt: skip
    shown = {
        p["slug"]: {w["spec"]: w["title"] for w in p["workers"]}
        for p in snapshot["projects"]
    }
    assert shown == {"owner": {501: "Owner's"}, "other": {12: "Other's"}}
