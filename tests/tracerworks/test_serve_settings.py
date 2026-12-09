"""`tracerworks serve`: the Settings tab's two routes (#2190).

`GET /settings.json` says each setting's value in force, default and bounds;
`POST /settings` writes the operator's state file, under the guards of the
star (#1877): password and its brake, action header, origin, JSON of 64 KB
at most, one write a second; each change a line of the history base (ticket
#129). Tested as plain calls to `Dashboard.handle`, the state file and the
base real ones in a temporary folder.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import urllib.request
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests.tracerworks.test_serve import BAD, GOOD, SECRET, Builds, Clock, basic
from tracerworks import store
from tracerworks.serve import Dashboard, Defaults, Response, SnapshotCache, make_server
from tracerworks.state_file import TUNABLES, load, project_value

ACTION = {"X-Agentctl-Action": "settings", "Content-Type": "application/json"}
HOST = "factory.example"
#: The projects served, each with its project file's values (spec
#: tracerworks-dev#64): shop chains early, tooling does not.
PROJECTS = {
    "shop": {
        "chains.early_start": True,
        "merge_queue.reuse": True,
        "merge_queue.flaky_max_tests": 3,
        "alerts.waiting": True,
    },
    "tooling": {
        "chains.early_start": False,
        "merge_queue.reuse": True,
        "merge_queue.flaky_max_tests": 0,
        "alerts.waiting": True,
    },
}


#: Each project's repository, kept beside its settings (spec tracerworks-dev#123).
REPOS = {"shop": "owner/shop", "tooling": "owner/tooling"}


class World:
    def __init__(self, tmp_path: Path) -> None:
        #: what the files say, read again at each request (spec
        #: tracerworks-dev#123): a test changes them as `self-update` would
        self.files = Defaults(
            {"github.actions_included_minutes": 3000}, PROJECTS, REPOS
        )
        self.clock = Clock()
        self.state = tmp_path / "config" / "state.yaml"
        self.base = tmp_path / "history" / "factory.sqlite3"
        self.journal: list[str] = []
        self.builds = Builds()
        cache = SnapshotCache(
            self.builds, self.clock, store=tmp_path / "d.json", spawn=lambda job: job()
        )
        self.dashboard = Dashboard(
            SECRET,
            cache,
            self.clock,
            log=self.journal.append,
            state=self.state,
            defaults=lambda: self.files,
            base=self.base,
        )

    def post(
        self,
        payload: object = None,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        auth: str | None = GOOD,
    ) -> Response:
        raw = body if body is not None else json.dumps(payload).encode()
        sent = ACTION if headers is None else headers
        self.clock.now += 1  # past the write floor, unless a test says otherwise
        return self.dashboard.handle("POST", "/settings", auth, sent, raw)

    def history(self) -> list[tuple[Any, ...]]:
        """The lines of the history base, in their order."""
        with closing(sqlite3.connect(self.base)) as db:
            return db.execute(
                "SELECT at, who, project, key, before, after, to_default"
                " FROM setting_change ORDER BY id"
            ).fetchall()

    def get(self) -> dict[str, Any]:
        answer = self.dashboard.handle("GET", "/settings.json", GOOD)
        assert answer.status == 200, answer.body
        data: dict[str, Any] = json.loads(answer.body)
        return data


def rows_of(data: dict[str, Any], slug: str) -> dict[str, dict[str, Any]]:
    """A project's settings by key."""
    [project] = [p for p in data["projects"] if p["slug"] == slug]
    return {s["key"]: s for s in project["settings"]}


def by_key(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["key"]: s for s in data["settings"]}


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(tmp_path)


def test_get_says_value_default_and_bounds_of_each_setting(
    world: World,
) -> None:
    data = world.get()
    assert [(b["key"], b["label"], b["locked"]) for b in data["blocks"]] == [
        ("launches", "Launches", False),
        ("memory", "Memory", False),
        ("quotas", "Quotas", False),
        ("alerts", "Alerts", False),
        ("history", "Trends", False),
    ]
    assert data["blocks"][0]["description"] == (
        "What start-next may start, every project together."
    )
    settings = by_key(data)
    assert settings["max_workers"] == {
        "key": "max_workers",
        "block": "launches",
        "label": "Sessions at most",
        "description": "Claude sessions working at once on this machine.",
        "kind": "int",
        "unit": "",
        "value": 2,
        "default": 2,
        "minimum": 1,
        "maximum": 3,
        "holds": "pass",
        "choices": [],
        "empty_ok": False,
        "patterns": False,
        "set": False,
        "set_at": None,
    }
    memory, cap = settings["min_available_memory_mb"], settings["claude.weekly_cap"]
    assert (memory["minimum"], memory["maximum"]) == (1500, None)
    assert settings["min_available_memory_mb_runner_busy"]["default"] == 3500
    assert (cap["minimum"], cap["maximum"]) == (50, 100)
    assert list(settings) == [t.key for t in TUNABLES]
    paused = settings["queue.paused"]
    assert (paused["kind"], paused["value"], paused["default"]) == (
        "bool",
        False,
        False,
    )
    minutes = settings["github.actions_included_minutes"]
    assert (minutes["block"], minutes["minimum"], minutes["maximum"]) == (
        "quotas",
        0,
        20000,
    )
    # absent from the file: the project file's value, said as the default
    assert (minutes["value"], minutes["default"], minutes["set"]) == (3000, 3000, False)


def test_the_tab_s_minutes_win_over_the_project_file_s(world: World) -> None:
    assert world.post({"github.actions_included_minutes": 5000}).status == 200
    minutes = by_key(world.get())["github.actions_included_minutes"]
    assert (minutes["value"], minutes["default"], minutes["set"]) == (5000, 3000, True)
    assert world.post({"github.actions_included_minutes": None}).status == 200
    assert world.journal == [
        "setting github.actions_included_minutes: 3000 → 5000",
        "setting github.actions_included_minutes: 5000 → 3000 (default)",
    ]


def test_the_pause_is_a_switch_and_rebuilds_the_snapshot(world: World) -> None:
    builds = world.builds.count
    assert world.post({"queue.paused": True}).status == 200
    assert load(world.state).queue_paused is True
    assert world.journal == ["setting queue.paused: off → on"]
    assert world.builds.count == builds + 1, "the banner, at once"
    assert world.post({"queue.paused": 1}).status == 400
    assert world.post({"max_workers": True}).status == 400


def test_get_reads_the_file_on_each_request(world: World) -> None:
    world.state.parent.mkdir(parents=True)
    world.state.write_text("max_workers: 1\n")
    one = by_key(world.get())["max_workers"]
    assert (one["value"], one["set"]) == (1, True)


def test_a_broken_state_file_is_503_with_its_reason(world: World) -> None:
    world.state.parent.mkdir(parents=True)
    world.state.write_text("max_workers: 9\n")
    answer = world.dashboard.handle("GET", "/settings.json", GOOD)
    assert answer.status == 503
    assert b"max_workers must be a whole number from 1 to 3" in answer.body
    assert world.post({"max_workers": 2}).status == 503
    assert world.state.read_text() == "max_workers: 9\n"


def test_a_save_writes_the_file_journals_it_and_answers_the_new_values(
    world: World,
) -> None:
    answer = world.post({"max_workers": 1, "claude.weekly_cap": 90})
    assert answer.status == 200, answer.body
    shown = by_key(json.loads(answer.body))
    assert (shown["max_workers"]["value"], shown["max_workers"]["set"]) == (1, True)
    state = load(world.state)
    assert (state.max_workers, state.claude_weekly_cap) == (1, 90)
    assert world.journal == [
        "setting max_workers: 2 → 1",
        "setting claude.weekly_cap: 80 → 90",
    ]
    # the history (ticket #129): who, when, where, the key, before, after
    assert world.history() == [
        (1001, "sam", None, "max_workers", "2", "1", 0),
        (1001, "sam", None, "claude.weekly_cap", "80", "90", 0),
    ]


def test_null_is_back_to_the_default_and_removes_the_key(world: World) -> None:
    assert world.post({"min_available_memory_mb": 4000}).status == 200
    assert world.post({"min_available_memory_mb": None}).status == 200
    assert "min_available_memory_mb" not in world.state.read_text()
    assert by_key(world.get())["min_available_memory_mb"]["set"] is False
    assert world.journal[-1] == "setting min_available_memory_mb: 4000 → 2500 (default)"


def test_a_value_as_it_was_writes_no_journal_line(world: World) -> None:
    assert world.post({"max_workers": 1}).status == 200
    assert world.post({"max_workers": 1}).status == 200
    assert world.journal == ["setting max_workers: 2 → 1"]


@pytest.mark.parametrize(
    ("payload", "said"),
    [
        ({"max_workers": 4}, b"max_workers must be a whole number from 1 to 3"),
        ({"min_available_memory_mb": 1000}, b"at least 1500"),
        ({"claude.weekly_cap": 101}, b"from 50 to 100"),
        ({"max_workers": 2, "claude.weekly_cap": 10}, b"claude.weekly_cap"),
    ],
)
def test_a_value_out_of_its_bounds_is_400_and_writes_nothing(
    world: World, payload: dict[str, int], said: bytes
) -> None:
    world.state.parent.mkdir(parents=True)
    world.state.write_text("max_workers: 1\n")
    answer = world.post(payload)
    assert answer.status == 400
    assert said in answer.body
    assert world.state.read_text() == "max_workers: 1\n"
    assert world.journal == []


@pytest.mark.parametrize(
    ("headers", "body"),
    [
        ({**ACTION, "Content-Type": "text/plain"}, b'{"max_workers": 1}'),
        (ACTION, b"not json"),
        (ACTION, b"{}"),
        (ACTION, b"[1]"),
        (ACTION, b'{"max_workers": "1"}'),
        (ACTION, b'{"max_workers": 1.5}'),
        (ACTION, b'{"max_workers": true}'),
        (ACTION, b'{"provider": "codex"}'),  # its own door: `tracerworks provider`
        (ACTION, b'{"claude.weekly_used": 10}'),
        (ACTION, b'{"max_workers": 1}' + b" " * 65536),  # past the lists' 64 KB
    ],
)
def test_a_body_other_than_settings_is_400(
    world: World, headers: dict[str, str], body: bytes
) -> None:
    assert world.post(headers=headers, body=body).status == 400
    assert not world.state.exists()


def test_settings_share_the_password_and_its_brake(world: World) -> None:
    assert world.post({"max_workers": 1}, auth=None).status == 401
    assert world.post({"max_workers": 1}, auth=BAD).status == 401
    world.clock.now -= 1  # still within the brake
    assert world.post({"max_workers": 1}).status == 429
    assert world.dashboard.handle("GET", "/settings.json", GOOD).status == 429
    assert not world.state.exists()


@pytest.mark.parametrize(
    "headers",
    [
        {"Content-Type": "application/json"},
        {**ACTION, "X-Agentctl-Action": "star"},  # the star's header is not this one
        {**ACTION, "Origin": "https://evil.example", "Host": HOST},
        {**ACTION, "Origin": f"https://{HOST}"},
    ],
)
def test_a_cross_site_post_is_403(world: World, headers: dict[str, str]) -> None:
    assert world.post({"max_workers": 1}, headers=headers).status == 403
    assert not world.state.exists()


def test_the_dashboard_s_own_origin_is_accepted(world: World) -> None:
    headers = {**ACTION, "Origin": f"https://{HOST}", "Host": HOST}
    assert world.post({"max_workers": 1}, headers=headers).status == 200


def test_one_write_a_second_at_most(world: World) -> None:
    assert world.post({"max_workers": 1}).status == 200
    world.clock.now -= 0.5
    refused = world.post({"max_workers": 3})
    assert (refused.status, refused.header("Retry-After")) == (429, "1")
    assert load(world.state).max_workers == 1


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/settings"), ("PUT", "/settings"), ("DELETE", "/settings"),
     ("POST", "/settings.json"), ("POST", "/star"), ("POST", "/start-next")],
)  # fmt: skip
def test_no_other_route_or_method_writes(world: World, method: str, path: str) -> None:
    answer = world.dashboard.handle(method, path, GOOD, ACTION, b'{"max_workers": 1}')
    assert answer.status == 405
    assert not world.state.exists()


def test_the_wrapper_reads_a_settings_body_up_to_its_limit(world: World) -> None:
    server = make_server(world.dashboard, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/settings"
        # a list (ticket #128): over the star's 1 KB and the old 2 KB, under 64 KB
        rules = [f"rule {n}: " + "x" * 400 for n in range(100)]
        body = json.dumps({"project": "shop", "workers.primer_rules": rules}).encode()
        assert 40_000 < len(body) < 64 * 1024
        request = urllib.request.Request(
            url, data=body, method="POST", headers={"Authorization": GOOD, **ACTION}
        )
        with urllib.request.urlopen(request, timeout=5) as answer:
            shop = rows_of(json.loads(answer.read()), "shop")
            assert shop["workers.primer_rules"]["value"] == rules
    finally:
        server.shutdown()
        server.server_close()


def test_an_alert_family_is_switched_off_and_the_workers_token_is_not_one(
    world: World,
) -> None:
    alerts = [s for s in world.get()["settings"] if s["block"] == "alerts"]
    assert alerts[0]["key"] == "alerts.telegram"
    assert all(s["kind"] == "bool" and s["default"] is True for s in alerts)
    assert world.post({"alerts.disk": False}).status == 200
    assert load(world.state).alerts_off == {"disk"}
    assert world.journal == ["setting alerts.disk: on → off"]
    refused = world.post({"alerts.worker_token": False})
    assert refused.status == 400
    assert b"not a setting" in refused.body
    # a chantier's family is each project's (spec tracerworks-dev#123)
    assert "alerts.waiting" not in by_key(world.get())
    assert world.post({"alerts.waiting": False}).status == 400
    assert world.post({"project": "shop", "alerts.waiting": False}).status == 200
    shop, tooling = (rows_of(world.get(), slug) for slug in ("shop", "tooling"))
    assert (shop["alerts.waiting"]["value"], shop["alerts.waiting"]["set"]) == (
        False,
        True,
    )
    assert (tooling["alerts.waiting"]["value"], tooling["alerts.waiting"]["set"]) == (
        True,
        False,
    )


def test_a_refused_value_takes_no_write_of_the_second(world: World) -> None:
    assert world.post({"max_workers": 9}).status == 400
    world.clock.now -= 0.5  # within the second of the refusal
    assert world.post({"max_workers": 1}).status == 200


def test_a_star_does_not_hold_a_setting_back(tmp_path: Path) -> None:
    from tests.tracerworks.fakes import FakeRunner
    from tracerworks.serve import Star

    world = World(tmp_path)
    fake = FakeRunner()
    fake.answer(
        "gh", "issue", "view", "42", "-R", "owner/repo", "--json", "state,labels",
        stdout=json.dumps({"state": "OPEN", "labels": [{"name": "starred"}]}),
    )  # fmt: skip
    world.dashboard._star = Star(fake, "owner/repo", "starred")
    star = {"X-Agentctl-Action": "star", "Content-Type": "application/json"}
    raw = b'{"number": 42, "is_starred": true}'
    assert world.dashboard.handle("POST", "/star", GOOD, star, raw).status == 200
    paused = b'{"queue.paused": true}'
    answer = world.dashboard.handle("POST", "/settings", GOOD, ACTION, paused)
    assert answer.status == 200


# --- what the tab shows locked (spec tracerworks-dev#123) -------------------- #


def test_the_files_lines_are_shown_locked_and_never_written(world: World) -> None:
    """Identity and security stay in the files: shown, each in its locked
    block, never a control — a write naming one is refused."""
    from tracerworks.locked import Locked

    world.files = Defaults(
        {},
        {"shop": PROJECTS["shop"]},
        REPOS,
        locked={
            "shop": (
                Locked("github.repo", "project_file", "Repository", "owner/shop"),
                Locked(
                    "mcp.workflows", "security", "Workflows the phone may run", "none"
                ),
            )
        },
        machine_locked=(
            Locked("paths.state_file", "machine_file", "State file", "~/s"),
        ),
        files={"shop": "https://github.com/owner/shop/blob/main/tracerworks.toml"},
    )
    data = world.get()
    assert [(b["key"], b["locked"]) for b in data["blocks"]][-1] == (
        "machine_file",
        True,
    )
    state = by_key(data)["paths.state_file"]
    assert (state["kind"], state["value"], state["set"]) == ("fixed", "~/s", False)
    [shop] = data["projects"]
    assert [(b["key"], b["label"], b["locked"]) for b in shop["blocks"]][-2:] == [
        ("project_file", "Project file", True),
        ("security", "Security", True),
    ]
    assert shop["file"] == "https://github.com/owner/shop/blob/main/tracerworks.toml"
    repo = by_key(shop)["github.repo"]
    assert (repo["kind"], repo["block"], repo["value"]) == (
        "fixed",
        "project_file",
        "owner/shop",
    )
    for body in (
        {"project": "shop", "github.repo": "owner/other"},
        {"paths.state_file": "/tmp/x"},
    ):
        answer = world.post(body)
        assert answer.status == 400, body
    assert not world.state.exists(), "nothing written"


def test_serve_reads_the_locked_lines_from_the_project_file(tmp_path: Path) -> None:
    """`cli.defaults_now`: the machine's files, read again — each project's
    identity and security, the machine's own."""
    from tests.tracerworks.fakes import FIXTURES
    from tracerworks.cli import defaults_now

    files = defaults_now(FIXTURES / "project.toml")
    [(slug, rows)] = files.locked.items()
    shown = {row.key: row.value for row in rows}
    assert shown["github.repo"] == files.repos[slug]
    assert shown["workers.disallowed_tools"].endswith(" rules")
    assert {row.block for row in rows} == {"project_file", "security"}
    assert [row.label for row in files.machine_locked] == [
        "The dashboard",
        "Relauncher",
        "Workers' slice",
        "State file",
    ]
    assert files.files[slug].startswith(f"https://github.com/{files.repos[slug]}/blob/")


# --- a project's settings (spec tracerworks-dev#64) --------------------------- #


def project_of(data: dict[str, Any], slug: str) -> dict[str, dict[str, Any]]:
    [project] = [p for p in data["projects"] if p["slug"] == slug]
    assert [(b["key"], b["label"]) for b in project["blocks"]] == [
        ("launches", "Launches"),
        ("workers", "Workers"),
        ("waits", "Waits"),
        ("merge_queue", "Merge queue"),
        ("alerts", "Alerts"),
        ("display", "Display"),
    ]
    assert project["repo"] == REPOS[slug]
    return by_key(project)


def test_get_says_each_project_s_switch_its_value_and_where_it_comes_from(
    world: World,
) -> None:
    data = world.get()
    assert [p["slug"] for p in data["projects"]] == ["shop", "tooling"]
    early = project_of(data, "shop")["chains.early_start"]
    assert early["label"] == "Early start of chained specs"
    assert early["description"].startswith("A spec chained on another starts")
    assert (early["kind"], early["block"], early["holds"]) == (
        "bool",
        "launches",
        "pass",
    )
    assert (early["value"], early["default"], early["set"]) == (True, True, False)
    assert early["source"] == "project file"
    assert project_of(data, "tooling")["chains.early_start"]["value"] is False
    assert list(by_key(data)) == [t.key for t in TUNABLES], "the machine's, unchanged"


def test_a_project_s_switch_is_written_journaled_and_back_to_its_file_s(
    world: World,
) -> None:
    builds = world.builds.count
    answer = world.post({"project": "tooling", "chains.early_start": True})
    assert answer.status == 200, answer.body
    early = project_of(json.loads(answer.body), "tooling")["chains.early_start"]
    assert (early["value"], early["default"], early["set"]) == (True, False, True)
    assert early["source"] == "state file"
    assert world.state.read_text().endswith(
        "chains:  # chains.early_start, by project\n  tooling: true\n"
        "repos:  # each project's repository, by slug\n  tooling: owner/tooling\n"
    )
    assert project_value(load(world.state), "tooling", "chains.early_start")
    assert world.builds.count == builds + 1
    other = project_of(world.get(), "shop")["chains.early_start"]
    assert (other["value"], other["set"]) == (True, False), "each its own"

    assert world.post({"project": "tooling", "chains.early_start": None}).status == 200
    assert "chains" not in world.state.read_text()
    assert world.journal == [
        "setting tooling chains.early_start: off → on",
        "setting tooling chains.early_start: on → off (default)",
    ]


def test_a_project_s_switch_at_its_file_s_value_is_still_set(world: World) -> None:
    """Said on the machine, it holds even if the project file changes."""
    assert world.post({"project": "shop", "chains.early_start": True}).status == 200
    early = project_of(world.get(), "shop")["chains.early_start"]
    assert (early["value"], early["set"], early["source"]) == (True, True, "state file")
    assert world.journal == ["setting shop chains.early_start: on → on"]


@pytest.mark.parametrize(
    ("payload", "said"),
    [
        ({"project": "gone", "chains.early_start": True}, b"no project 'gone'"),
        ({"project": "shop", "chains.early_start": 1}, b"true, false or null"),
        (
            {"project": "shop", "workers.primer_rules": "one"},
            b"list of strings or null",
        ),
        ({"project": "shop", "waits.decision": ["a", 2]}, b"list of strings or null"),
        ({"project": "shop", "max_workers": 1}, b"not a setting of a project"),
        ({"project": "shop"}, b"expected"),
        ({"project": 3, "chains.early_start": True}, b"project's slug"),
        ({"chains.early_start": True}, b"not a setting of the dashboard"),
    ],
)
def test_a_project_s_body_other_than_its_settings_is_400(
    world: World, payload: dict[str, object], said: bytes
) -> None:
    answer = world.post(payload)
    assert answer.status == 400
    assert said in answer.body
    assert not world.state.exists()
    assert world.journal == []


def test_a_project_the_machine_does_not_serve_is_set_aside_and_said_once(
    world: World,
) -> None:
    """Spec tracerworks-dev#123 (P3): a project taken off the machine by hand
    leaves its lines in the file — the tab still answers, says which, and
    a write keeps them for `project remove` to forget."""
    world.state.parent.mkdir(parents=True)
    world.state.write_text("chains:\n  gone: true\n")
    data = world.get()
    assert data["ignored"] == ["gone"]
    assert [p["slug"] for p in data["projects"]] == ["shop", "tooling"]
    world.get()
    assert world.journal == [
        f"{world.state}: settings of 'gone', a project this machine does not"
        " serve, ignored — tracerworks project remove gone forgets them"
    ]
    assert world.post({"max_workers": 2}).status == 200
    assert project_value(load(world.state), "gone", "chains.early_start") is True
    assert world.get()["ignored"] == ["gone"]


def test_an_unreadable_state_file_is_still_503(world: World) -> None:
    world.state.parent.mkdir(parents=True)
    world.state.write_text("chains:\n  shop: maybe\n")
    answer = world.dashboard.handle("GET", "/settings.json", GOOD)
    assert answer.status == 503
    assert b"expected true or false" in answer.body
    assert world.post({"max_workers": 2}).status == 503


def test_the_defaults_are_read_again_at_each_request(world: World) -> None:
    """Spec tracerworks-dev#123 (P1): a project file `self-update` changed
    shows its new value, serve not restarted — and a project added since."""
    assert (
        project_of(world.get(), "shop")["merge_queue.flaky_max_tests"]["default"] == 3
    )
    world.files = Defaults(
        {"github.actions_included_minutes": 5000},
        {**PROJECTS, "shop": {**PROJECTS["shop"], "merge_queue.flaky_max_tests": 5}},
        REPOS,
    )
    data = world.get()
    assert project_of(data, "shop")["merge_queue.flaky_max_tests"]["default"] == 5
    assert by_key(data)["github.actions_included_minutes"]["default"] == 5000
    world.files = Defaults({}, {**PROJECTS, "new": PROJECTS["tooling"]}, REPOS)
    assert world.post({"project": "new", "chains.early_start": True}).status == 200


def test_files_unreadable_are_503_with_their_error(world: World) -> None:
    from tracerworks.settings import ConfigError

    def broken() -> Defaults:
        raise ConfigError("projects/shop/tracerworks.toml: cannot read")

    cache = SnapshotCache(Builds(), world.clock, store=world.state.parent / "d.json")
    world.dashboard = Dashboard(
        SECRET, cache, world.clock, state=world.state, defaults=broken
    )
    answer = world.dashboard.handle("GET", "/settings.json", GOOD)
    assert (answer.status, answer.body) == (
        503,
        b"settings unreadable: projects/shop/tracerworks.toml: cannot read\n",
    )
    assert world.post({"max_workers": 2}).status == 503
    assert not world.state.exists()


def test_a_project_s_settings_are_written_with_their_repository(world: World) -> None:
    """`project add` refuses a slug whose settings were another repository's."""
    assert world.post({"project": "shop", "chains.early_start": False}).status == 200
    assert load(world.state).repos == {"shop": "owner/shop"}


def test_serve_shows_each_project_with_its_file_s_value_read_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`tracerworks serve` hands the tab every project of the machine, each
    with its project file's value (spec tracerworks-dev#64) — read again at
    each request: a file `self-update` replaced shows its new value, serve
    not restarted (spec tracerworks-dev#123)."""
    import io
    from dataclasses import replace

    import tracerworks.cli as cli
    from tests.tracerworks.fakes import FIXTURES, FakeRunner
    from tests.tracerworks.test_serve import _Server
    from tracerworks.cli import Env, run
    from tracerworks.machine import load as load_machine

    secret = tmp_path / "s"
    secret.write_text(SECRET, encoding="utf-8")
    secret.chmod(0o600)
    file = tmp_path / "tracerworks.toml"
    text = (FIXTURES / "project.toml").read_text(encoding="utf-8")
    file.write_text(text + "\n[chains]\nearly_start = true\n", encoding="utf-8")
    loaded = load_machine(str(file), {}).shared
    settings = replace(
        loaded,
        serve_secret_file=secret,
        state_file=tmp_path / "state.yaml",
        cache_dir=tmp_path / "cache",
        history_db=tmp_path / "history" / "factory.sqlite3",
        proc=tmp_path / "proc",
    )
    served: list[Dashboard] = []
    server = _Server()

    def made(dashboard: Dashboard, *_: object) -> _Server:
        served.append(dashboard)
        return server

    monkeypatch.setattr(cli, "make_server", made)
    threading.Timer(0.3, server.shutdown).start()
    env = Env(settings, runner=FakeRunner(), out=io.StringIO(), err=io.StringIO())
    run(env, ["serve"])

    def early() -> dict[str, Any]:
        answer = served[0].handle("GET", "/settings.json", GOOD)
        [project] = json.loads(answer.body)["projects"]
        assert project["slug"] == settings.slug
        return by_key(project)["chains.early_start"]

    assert (early()["value"], early()["source"]) == (True, "project file")
    file.write_text(text + "\n[chains]\nearly_start = false\n", encoding="utf-8")
    assert (early()["value"], early()["default"]) == (False, False)


def test_each_project_s_queue_switches_with_their_file_s_values(world: World) -> None:
    shop = project_of(world.get(), "shop")
    reuse, flaky = shop["merge_queue.reuse"], shop["merge_queue.flaky_max_tests"]
    assert (reuse["kind"], reuse["block"], reuse["value"]) == (
        "bool",
        "merge_queue",
        True,
    )
    assert (flaky["kind"], flaky["minimum"], flaky["maximum"]) == ("int", 0, 10)
    assert (flaky["value"], flaky["default"], flaky["source"]) == (3, 3, "project file")
    assert (
        world.post({"project": "shop", "merge_queue.flaky_max_tests": 0}).status == 200
    )
    assert world.post({"project": "shop", "merge_queue.reuse": False}).status == 200
    shop = project_of(world.get(), "shop")
    flaky = shop["merge_queue.flaky_max_tests"]
    assert (flaky["value"], flaky["default"], flaky["source"]) == (0, 3, "state file")
    assert shop["merge_queue.reuse"]["value"] is False
    assert project_of(world.get(), "tooling")["merge_queue.reuse"]["set"] is False
    assert world.journal == [
        "setting shop merge_queue.flaky_max_tests: 3 → 0",
        "setting shop merge_queue.reuse: on → off",
    ]


@pytest.mark.parametrize(
    ("value", "said"),
    [
        (
            11,
            b"merge_queue.flaky_max_tests must be a whole number from 0 to 10, not 11",
        ),
        (-1, b"from 0 to 10, not -1"),
        (True, b"whole number or null"),
        (2.5, b"whole number or null"),
    ],
)
def test_a_flaky_rerun_out_of_0_to_10_is_400_with_its_reason(
    world: World, value: object, said: bytes
) -> None:
    answer = world.post({"project": "shop", "merge_queue.flaky_max_tests": value})
    assert answer.status == 400
    assert said in answer.body
    assert not world.state.exists()


# --- every behaviour settable (spec tracerworks-dev#123, ticket #127) --------- #


def test_a_project_s_choices_are_its_own_and_another_word_is_refused(
    world: World,
) -> None:
    shop = {**PROJECTS["shop"], "workers.model": "opus", "workers.effort": "high"}
    world.files = replace(
        world.files,
        projects={**PROJECTS, "shop": shop},
        choices={
            "shop": {
                "workers.model": ("opus", "sonnet"),
                "workers.effort": ("medium", "high", "xhigh"),
            }
        },
    )
    model = rows_of(world.get(), "shop")["workers.model"]
    assert (model["kind"], model["choices"], model["value"], model["holds"]) == (
        "choice",
        ["opus", "sonnet"],
        "opus",
        "launch",
    )
    refused = world.post({"project": "shop", "workers.model": "haiku"})
    assert (refused.status, refused.body) == (
        400,
        b"workers.model must be one of ['opus', 'sonnet'], not 'haiku'\n",
    )
    assert world.post({"project": "shop", "workers.effort": "low"}).status == 400
    assert world.post({"project": "shop", "workers.model": 3}).status == 400
    assert world.post({"project": "shop", "workers.model": "sonnet"}).status == 200
    assert project_value(load(world.state), "shop", "workers.model") == "sonnet"
    assert world.journal == ["setting shop workers.model: opus → sonnet"]


def test_the_provider_is_a_choice_and_codex_stays_closed(world: World) -> None:
    provider = by_key(world.get())["provider"]
    assert (provider["kind"], provider["choices"], provider["value"]) == (
        "choice",
        ["claude", "codex"],
        "claude",
    )
    assert provider["holds"] == "launch"
    refused = world.post({"provider": "codex"})
    assert refused.status == 400
    assert b"codex.available: false" in refused.body
    assert not world.state.exists()


def test_the_machine_s_new_values_default_to_its_file_s(world: World) -> None:
    world.files = replace(
        world.files,
        machine={
            **world.files.machine,
            "in_flight": 6,
            "history.actions_slope_days": 7,
        },
    )
    in_flight = by_key(world.get())["in_flight"]
    assert (in_flight["value"], in_flight["default"], in_flight["set"]) == (6, 6, False)
    assert by_key(world.get())["history.actions_slope_days"]["holds"] == "serve"
    assert world.post({"in_flight": 4}).status == 200
    assert world.post({"in_flight": 13}).status == 400
    assert world.journal == ["setting in_flight: 6 → 4"]


def test_a_value_the_machine_sets_is_a_project_s_default(world: World) -> None:
    """A family switched off for every project before it was each one's,
    and the machine's memory wait: each project's default, said as the
    machine's (`source`), under its own value."""
    world.state.parent.mkdir(parents=True)
    world.state.write_text(
        "alerts:\n  waiting: false\nwaits:\n  memory_resume_mb: 3000\n"
    )
    tooling = rows_of(world.get(), "tooling")
    waiting, memory = tooling["alerts.waiting"], tooling["waits.memory_resume_mb"]
    assert (waiting["value"], waiting["default"], waiting["source"]) == (
        False,
        False,
        "machine",
    )
    assert (memory["value"], memory["default"], memory["set"]) == (3000, 3000, False)
    assert world.post({"project": "tooling", "alerts.waiting": True}).status == 200
    assert world.journal == ["setting tooling alerts.waiting: off → on"]


#: Rules a hand would not dare write in YAML (ticket #128).
RULES = ['ne traiter que le ticket de tête : « #12 », puis "le suivant"', "{branch}"]


def test_a_project_s_list_is_set_whole_and_said_by_its_count(world: World) -> None:
    shop = {**PROJECTS["shop"], "workers.primer_rules": ("one", "two", "three")}
    world.files = replace(world.files, projects={**PROJECTS, "shop": shop})
    row = rows_of(world.get(), "shop")["workers.primer_rules"]
    assert (row["kind"], row["value"], row["set"], row["holds"]) == (
        "list",
        ["one", "two", "three"],
        False,
        "launch",
    )
    assert (row["empty_ok"], row["patterns"]) == (False, False)
    assert world.post({"project": "shop", "workers.primer_rules": RULES}).status == 200
    assert project_value(load(world.state), "shop", "workers.primer_rules") == tuple(
        RULES
    )
    row = rows_of(world.get(), "shop")["workers.primer_rules"]
    assert (row["value"], row["default"], row["set"]) == (
        RULES,
        ["one", "two", "three"],
        True,
    )
    assert world.journal == ["setting shop workers.primer_rules: 3 items → 2 items"]
    assert world.post({"project": "shop", "workers.primer_rules": None}).status == 200
    assert world.journal[-1] == (
        "setting shop workers.primer_rules: 2 items → 3 items (default)"
    )


def test_a_pattern_that_does_not_compile_is_400_and_writes_nothing(
    world: World,
) -> None:
    decision = rows_of(world.get(), "shop")["waits.decision"]
    assert (decision["kind"], decision["empty_ok"], decision["patterns"]) == (
        "list",
        True,
        True,
    )
    world.state.parent.mkdir(parents=True)
    world.state.write_text("max_workers: 1\n")
    answer = world.post(
        {"project": "shop", "waits.decision": ["needs-human", "(?:argent"]}
    )
    assert answer.status == 400
    assert b"waits.decision: '(?:argent' is no regular expression" in answer.body
    assert world.state.read_text() == "max_workers: 1\n"
    assert world.journal == []
    empty = world.post({"project": "shop", "workers.test_commands": []})
    assert (empty.status, empty.body) == (
        400,
        b"workers.test_commands must hold at least one item\n",
    )
    assert world.post({"project": "shop", "waits.decision": []}).status == 200
    assert world.journal == ["setting shop waits.decision: none → 0 items"]


def project_row(data: dict[str, Any], slug: str) -> dict[str, Any]:
    project: dict[str, Any]
    [project] = [p for p in data["projects"] if p["slug"] == slug]
    return project


def test_a_history_line_per_setting_changed_none_for_a_value_as_it_was(
    world: World,
) -> None:
    assert world.post({"max_workers": 1}).status == 200
    assert world.post({"max_workers": 1, "claude.weekly_cap": 90}).status == 200
    assert [row[3:6] for row in world.history()] == [
        ("max_workers", "2", "1"),
        ("claude.weekly_cap", "80", "90"),
    ]


def test_set_at_and_last_change_come_from_the_history(world: World) -> None:
    """A badge's « Changed here 3 h ago », a row's « Last change »: the
    history's; a setting taken back to its file is a change too."""
    assert world.get()["last_change"] is None
    shop = {"project": "shop", "merge_queue.flaky_max_tests": 5}
    assert world.post(shop).status == 200  # at 1001
    assert world.post({"max_workers": 1}).status == 200  # at 1002
    data = world.get()
    assert by_key(data)["max_workers"]["set_at"] == 1002
    assert by_key(data)["claude.weekly_cap"]["set_at"] is None
    assert data["last_change"] == 1002
    assert rows_of(data, "shop")["merge_queue.flaky_max_tests"]["set_at"] == 1001
    assert project_row(data, "shop")["last_change"] == 1001
    assert project_row(data, "tooling")["last_change"] is None

    back = {"project": "shop", "merge_queue.flaky_max_tests": None}
    answer = world.post(back)  # at 1003: « Use the project file »
    assert answer.status == 200
    data = json.loads(answer.body)
    flaky = rows_of(data, "shop")["merge_queue.flaky_max_tests"]
    assert (flaky["set"], flaky["set_at"]) == (False, None)
    assert project_row(data, "shop")["last_change"] == 1003
    assert world.history()[-1] == (
        1003,
        "sam",
        "owner/shop",
        "merge_queue.flaky_max_tests",
        "5",
        "3",
        1,
    )


def test_who_is_the_basic_login_or_the_operator(world: World) -> None:
    assert world.post({"max_workers": 1}, auth=basic(SECRET, user="")).status == 200
    assert world.post({"max_workers": 3}, auth=basic(SECRET, user="alex")).status == 200
    assert [row[1] for row in world.history()] == ["operator", "alex"]


def test_a_history_not_written_keeps_the_save_and_says_it(world: World) -> None:
    world.base.parent.mkdir(parents=True)
    world.base.write_bytes(b"not a base, " * 100)
    answer = world.post({"max_workers": 1})
    assert answer.status == 200, answer.body
    assert load(world.state).max_workers == 1
    assert world.journal[0] == "setting max_workers: 2 → 1"
    assert world.journal[1].startswith("settings: history not written — ")
    assert by_key(json.loads(answer.body))["max_workers"]["set_at"] is None


def test_a_base_newer_than_serve_leaves_the_tab_readable(world: World) -> None:
    """`serve` leaves in code 2 when it sees it (`watch_base`); until then
    the tab answers, without the history."""
    world.base.parent.mkdir(parents=True)
    with closing(sqlite3.connect(world.base)) as db:
        db.execute(f"PRAGMA user_version = {store.SCHEMA_VERSION + 1}")
    data = world.get()
    assert data["last_change"] is None
    assert world.post({"max_workers": 1}).status == 200
    assert world.journal[-1].startswith("settings: history not written — ")


def test_no_base_yet_is_none_created_by_reading(world: World) -> None:
    assert world.get()["last_change"] is None
    assert not world.base.exists()
