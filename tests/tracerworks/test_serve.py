"""`tracerworks serve`: the dashboard, read only, behind a password (#808).

The request function is tested without a socket — clock and secret injected:
the claim is the HTTP answer to a given request, at a given moment. One test
goes through a real socket, to prove the standard-library wrapper hands the
function what the browser sent.
"""

from __future__ import annotations

import base64
import gzip
import http.client
import json
import stat
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from tests.tracerworks.fakes import FakeRunner
from tracerworks import store
from tracerworks.events import KEEP_ALIVE, LOCAL, SNAPSHOT, Hub, frame
from tracerworks.process import Result
from tracerworks.serve import (
    BRAKE_SECONDS,
    EVENTS_ROUTE,
    FULL_IDLE_TTL,
    FULL_TTL,
    HISTORY_TTL,
    IDLE_AFTER,
    IDLE_TTL,
    LOCAL_ROUTE,
    QUICK_IDLE_TTL,
    QUICK_TTL,
    SNAPSHOT_TTL,
    Dashboard,
    LocalReading,
    Response,
    SecretError,
    SnapshotCache,
    Star,
    make_server,
    read_secret,
)

SECRET = "correct horse battery staple"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Builds:
    """A snapshot builder that counts how often it is asked."""

    def __init__(self) -> None:
        self.count = 0
        self.fail = False

    def __call__(self) -> dict[str, Any]:
        self.count += 1
        if self.fail:
            raise RuntimeError("tmux is gone")
        return {"workers": [], "build": self.count}


def basic(password: str, user: str = "sam") -> str:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return f"Basic {token}"


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def builds() -> Builds:
    return Builds()


@pytest.fixture
def dashboard(clock: Clock, builds: Builds, tmp_path: Path) -> Dashboard:
    cache = SnapshotCache(
        builds, clock, store=tmp_path / "d.json", spawn=lambda job: job()
    )
    return Dashboard(SECRET, cache, clock)


GOOD = basic(SECRET)
BAD = basic("guess")


# --- authentication -------------------------------------------------------------------


def test_without_a_password_the_browser_is_asked_for_one(dashboard: Dashboard) -> None:
    response = dashboard.handle("GET", "/", None)
    assert response.status == 401
    assert response.header("WWW-Authenticate").startswith("Basic ")
    assert response.header("Location") == ""


def test_the_right_password_is_led_to_the_app_and_gets_the_json(
    dashboard: Dashboard,
) -> None:
    """The dashboard is the app (spec tracerworks-dev#130): `/` leads to it."""
    page = dashboard.handle("GET", "/", GOOD)
    assert (page.status, page.header("Location")) == (302, "/app/")
    data = dashboard.handle("GET", "/snapshot.json?t=1", GOOD)
    assert data.status == 200
    assert data.header("Content-Type").startswith("application/json")
    assert json.loads(data.body)["build"] == 1


def test_a_wrong_password_brakes_every_attempt_for_ten_seconds(
    dashboard: Dashboard, clock: Clock
) -> None:
    assert dashboard.handle("GET", "/", BAD).status == 401
    clock.now += 1
    refused = dashboard.handle("GET", "/", GOOD)  # even the right one
    assert refused.status == 429
    assert refused.header("Retry-After") == "9"
    assert dashboard.handle("GET", "/snapshot.json", BAD).status == 429
    clock.now += BRAKE_SECONDS - 1  # 10 s after the failure
    assert dashboard.handle("GET", "/", GOOD).status == 302


def test_a_braked_attempt_does_not_extend_the_brake(
    dashboard: Dashboard, clock: Clock
) -> None:
    dashboard.handle("GET", "/", BAD)
    clock.now += 5
    assert dashboard.handle("GET", "/", BAD).status == 429
    clock.now += 5
    assert dashboard.handle("GET", "/", GOOD).status == 302


def test_the_right_password_is_never_braked_on_its_own(
    dashboard: Dashboard, clock: Clock
) -> None:
    for _ in range(20):
        assert dashboard.handle("GET", "/snapshot.json", GOOD).status == 200
        clock.now += 0.1


def test_the_user_name_does_not_matter_and_garbage_is_a_failure(
    dashboard: Dashboard, clock: Clock
) -> None:
    assert dashboard.handle("GET", "/", basic(SECRET, user="")).status == 302
    assert dashboard.handle("GET", "/", "Basic !!!not-base64").status == 401
    clock.now += BRAKE_SECONDS
    assert dashboard.handle("GET", "/", "Bearer x").status == 401


# --- the surface ----------------------------------------------------------------------


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH", "HEAD"])
def test_nothing_but_get(dashboard: Dashboard, method: str) -> None:
    response = dashboard.handle(method, "/", GOOD)
    assert response.status == 405
    assert response.header("Allow") == "GET"


def test_an_unknown_path_is_not_found(dashboard: Dashboard) -> None:
    assert dashboard.handle("GET", "/start-next", GOOD).status == 404


def test_every_answer_forbids_caching_and_framing(dashboard: Dashboard) -> None:
    for response in (
        dashboard.handle("GET", "/", None),
        dashboard.handle("GET", "/", GOOD),
    ):
        assert response.header("Cache-Control") == "no-store"
        assert "frame-ancestors 'none'" in response.header("Content-Security-Policy")


# --- the web app, under /app/ (spec tracerworks-dev#123) ------------------------------

INDEX = b'<!doctype html><script type="module" src="/app/assets/index-a1.js"></script>'


@pytest.fixture
def built(tmp_path: Path) -> Path:
    """The app as `vite build` leaves it (`web/dist`): its page, its assets,
    and what self-update records beside them."""
    app = tmp_path / "dist"
    (app / "assets").mkdir(parents=True)
    (app / "index.html").write_bytes(INDEX)
    (app / "assets" / "index-a1.js").write_text("export {};\n")
    (app / "assets" / "index-b2.css").write_text("body{}\n")
    (app / "assets" / "logo-c3.svg").write_text("<svg/>")
    (app / ".tree").write_text("0123abcd\n")
    (tmp_path / "secret.txt").write_text("outside the app\n")
    return app


@pytest.fixture
def with_app(clock: Clock, builds: Builds, tmp_path: Path, built: Path) -> Dashboard:
    cache = SnapshotCache(
        builds, clock, store=tmp_path / "d.json", spawn=lambda job: job()
    )
    return Dashboard(SECRET, cache, clock, app=built)


def test_the_app_asks_for_the_password_like_the_page(with_app: Dashboard) -> None:
    for path in ("/app/", "/app/assets/index-a1.js", "/app"):
        refused = with_app.handle("GET", path, None)
        assert refused.status == 401
        assert refused.header("WWW-Authenticate").startswith("Basic ")
        assert refused.body != INDEX


def test_the_app_shares_the_page_s_brake(with_app: Dashboard, clock: Clock) -> None:
    assert with_app.handle("GET", "/app/", BAD).status == 401
    clock.now += 1
    assert with_app.handle("GET", "/app/", GOOD).status == 429
    clock.now += BRAKE_SECONDS
    assert with_app.handle("GET", "/app/", GOOD).status == 200


def test_the_app_s_page_is_its_built_index_and_may_load_its_own_scripts(
    with_app: Dashboard,
) -> None:
    page = with_app.handle("GET", "/app/", GOOD)
    assert (page.status, page.body) == (200, INDEX)
    assert page.header("Content-Type") == "text/html; charset=utf-8"
    assert page.header("Cache-Control") == "no-store"
    policy = page.header("Content-Security-Policy")
    assert "script-src 'self'" in policy
    assert "'unsafe-inline'" not in policy.split("script-src")[1].split(";")[0]
    assert "frame-ancestors 'none'" in policy
    assert "connect-src 'self'" in policy
    # every other answer is data or words: nothing in it may run
    for path in ("/", "/snapshot.json", "/start-next"):
        other = with_app.handle("GET", path, GOOD).header("Content-Security-Policy")
        assert "script-src" not in other and "default-src 'none'" in other, path
        assert "frame-ancestors 'none'" in other, path


def test_the_page_of_before_is_gone_and_its_addresses_lead_to_the_app(
    with_app: Dashboard,
) -> None:
    """Spec tracerworks-dev#130: `/` serves the app — a redirect without a
    fragment of its own, so the browser keeps the one asked (`/#measures`
    opens `/app/#measures`, whose screen the app opens) — and the page of
    before is served nowhere."""
    led = with_app.handle("GET", "/", GOOD)
    assert (led.status, led.header("Location")) == (302, "/app/")
    assert b"<html" not in led.body.lower()
    assert with_app.handle("GET", led.header("Location"), GOOD).body == INDEX
    assert with_app.handle("GET", "/dashboard.html", GOOD).status == 404


def test_the_app_without_its_slash_is_sent_to_it(with_app: Dashboard) -> None:
    moved = with_app.handle("GET", "/app?x=1", GOOD)
    assert (moved.status, moved.header("Location")) == (308, "/app/")


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        ("/app/assets/index-a1.js", "text/javascript; charset=utf-8"),
        ("/app/assets/index-b2.css", "text/css; charset=utf-8"),
        ("/app/assets/logo-c3.svg", "image/svg+xml"),
    ],
)
def test_each_file_of_the_app_is_served_with_its_type(
    with_app: Dashboard, built: Path, path: str, kind: str
) -> None:
    served = with_app.handle("GET", path, GOOD)
    assert served.status == 200
    assert served.body == (built / path.removeprefix("/app/")).read_bytes()
    assert served.header("Content-Type") == kind
    assert served.header("X-Content-Type-Options") == "nosniff"


def test_an_asset_named_by_its_content_is_kept_by_the_browser(
    with_app: Dashboard,
) -> None:
    """`vite build` names each asset by its content: a new build is a new
    name, so the browser keeps it rather than asking again on each visit —
    privately, behind the password."""
    asset = with_app.handle("GET", "/app/assets/index-a1.js?v=2", GOOD)
    assert asset.header("Cache-Control") == "private, max-age=31536000, immutable"


@pytest.mark.parametrize(
    "path",
    [
        "/app/nothing.js",
        "/app/assets/",
        "/app/assets",
        "/app/../secret.txt",
        "/app/assets/../../secret.txt",
        "/app/%2e%2e/secret.txt",
        "/app/.tree",
        "/app//etc/passwd",
    ],
)
def test_nothing_outside_the_app_s_files_is_served(
    with_app: Dashboard, path: str
) -> None:
    refused = with_app.handle("GET", path, GOOD)
    assert refused.status == 404
    assert b"outside the app" not in refused.body


def test_an_app_not_built_is_said(clock: Clock, builds: Builds, tmp_path: Path) -> None:
    cache = SnapshotCache(builds, clock, store=tmp_path / "d.json")
    missing = tmp_path / "web" / "dist"
    dashboard = Dashboard(SECRET, cache, clock, app=missing)
    said = dashboard.handle("GET", "/app/", GOOD)
    assert said.status == 503
    assert f"the web app is not built: {missing / 'index.html'}".encode() in said.body
    # without any, as before: no such route
    without = Dashboard(SECRET, cache, clock)
    assert without.handle("GET", "/app/", GOOD).status == 404


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_the_app_is_read_only(with_app: Dashboard, method: str) -> None:
    assert with_app.handle(method, "/app/", GOOD).status == 405


# --- the snapshot: served at once, rebuilt behind (#820) ------------------------------


class Spawner:
    """The background thread, held: a build runs only when the test says so."""

    def __init__(self) -> None:
        self.pending: list[Callable[[], None]] = []

    def __call__(self, job: Callable[[], None]) -> None:
        self.pending.append(job)

    def run(self) -> None:
        jobs, self.pending = self.pending, []
        for job in jobs:
            job()


@pytest.fixture
def spawner() -> Spawner:
    return Spawner()


@pytest.fixture
def cache(
    builds: Builds, clock: Clock, spawner: Spawner, tmp_path: Path
) -> SnapshotCache:
    return SnapshotCache(builds, clock, store=tmp_path / "snapshot.json", spawn=spawner)


def served(cache: SnapshotCache, clock: Clock) -> Any:
    return json.loads(
        Dashboard(SECRET, cache, clock).handle("GET", "/snapshot.json", GOOD).body
    )


def clock_of(answer: Response) -> dict[str, Any]:
    """The server's clock and its build, said in headers (spec
    tracerworks-dev#117)."""
    return {
        "served_at": float(answer.header("X-Served-At")),
        "building": {"true": True, "false": False}[answer.header("X-Building")],
    }


def test_the_first_request_starts_a_build_and_does_not_wait_for_it(
    cache: SnapshotCache, clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    first = served(cache, clock)
    assert first == {
        "built_at": None,
        "building": True,
        "build_error": None,
        "served_at": clock.now,
    }
    assert builds.count == 0 and len(spawner.pending) == 1
    spawner.run()
    assert served(cache, clock) == {
        "workers": [],
        "build": 1,
        "built_at": clock.now,
        "building": False,
        "build_error": None,
        "served_at": clock.now,
    }


def test_a_stale_snapshot_is_served_at_once_while_the_next_one_builds(
    cache: SnapshotCache, clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    served(cache, clock)
    spawner.run()
    built = clock.now
    clock.now += 59
    assert served(cache, clock)["building"] is False
    assert not spawner.pending  # fresh enough: no build
    clock.now += 1
    stale = served(cache, clock)
    assert (stale["build"], stale["built_at"], stale["building"]) == (1, built, True)
    assert served(cache, clock)["building"] is True
    assert len(spawner.pending) == 1  # one build at a time, however many requests
    spawner.run()
    fresh = served(cache, clock)
    assert (fresh["build"], fresh["built_at"], fresh["building"]) == (
        2,
        clock.now,
        False,
    )
    assert builds.count == 2


def test_a_failed_rebuild_keeps_the_last_snapshot_and_says_the_failure(
    cache: SnapshotCache, clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    """Never the old snapshot passed off as fresh: its age and the failure
    are said. And never a rebuild per refresh while GitHub or tmux fails."""
    served(cache, clock)
    spawner.run()
    built = clock.now
    builds.fail = True
    clock.now += 60
    served(cache, clock)
    spawner.run()
    after = served(cache, clock)
    assert (after["build"], after["built_at"]) == (1, built)
    assert after["build_error"] == "tmux is gone"
    clock.now += 59
    served(cache, clock)
    assert not spawner.pending
    builds.fail = False
    clock.now += 1
    served(cache, clock)
    spawner.run()
    assert served(cache, clock)["build_error"] is None


def test_without_any_snapshot_a_failure_is_an_error(
    dashboard: Dashboard,
    cache: SnapshotCache,
    clock: Clock,
    spawner: Spawner,
    builds: Builds,
) -> None:
    builds.fail = True
    served(cache, clock)
    spawner.run()
    failed = Dashboard(SECRET, cache, clock).handle("GET", "/snapshot.json", GOOD)
    assert failed.status == 503
    assert b"tmux is gone" in failed.body


def test_the_last_snapshot_survives_a_restart_of_the_service(
    cache: SnapshotCache,
    clock: Clock,
    spawner: Spawner,
    builds: Builds,
    tmp_path: Path,
) -> None:
    served(cache, clock)
    spawner.run()
    built = clock.now
    store = tmp_path / "snapshot.json"
    assert stat.S_IMODE(store.stat().st_mode) == 0o600
    clock.now += 3600
    restarted = SnapshotCache(builds, clock, store=store, spawn=spawner)
    at_once = served(restarted, clock)
    assert (at_once["build"], at_once["built_at"], at_once["building"]) == (
        1,
        built,
        True,
    )


def test_a_restart_within_the_minute_does_not_rebuild(
    cache: SnapshotCache,
    clock: Clock,
    spawner: Spawner,
    builds: Builds,
    tmp_path: Path,
) -> None:
    served(cache, clock)
    spawner.run()
    clock.now += 30
    restarted = SnapshotCache(
        builds, clock, store=tmp_path / "snapshot.json", spawn=spawner
    )
    assert served(restarted, clock)["building"] is False
    assert not spawner.pending


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", '{"built_at": "x"}'])
def test_an_unreadable_store_is_ignored(
    clock: Clock, spawner: Spawner, builds: Builds, tmp_path: Path, content: str
) -> None:
    store = tmp_path / "snapshot.json"
    store.write_text(content, encoding="utf-8")
    cache = SnapshotCache(builds, clock, store=store, spawn=spawner)
    assert served(cache, clock)["built_at"] is None


def test_fresh_is_heard_no_more_a_request_is_a_request(
    cache: SnapshotCache, clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    """Spec tracerworks-dev#45: no Refresh button, no rebuild on demand —
    `?fresh=1`, from
    a page of before, is an ordinary request; the cycle alone rebuilds."""
    handle = Dashboard(SECRET, cache, clock).handle
    handle("GET", "/snapshot.json", GOOD)
    spawner.run()
    clock.now += 30
    for _ in range(5):
        asked = json.loads(handle("GET", "/snapshot.json?fresh=1", GOOD).body)
        clock.now += 1
    assert asked["building"] is False and not spawner.pending
    assert builds.count == 1
    clock.now += SNAPSHOT_TTL
    handle("GET", "/snapshot.json?fresh=1", GOOD)
    assert len(spawner.pending) == 1  # the cycle's own, on time


def test_the_server_rebuilds_every_minute_while_someone_watches(
    cache: SnapshotCache, clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    """The operator, 30/09: arriving on the page shows a state less than a minute
    old — every 60 s while the page was asked in the last `IDLE_AFTER`."""
    served(cache, clock)
    spawner.run()
    clock.now += 59
    cache.tick()
    assert not spawner.pending
    clock.now += 1
    cache.tick()
    spawner.run()
    assert builds.count == 2
    assert served(cache, clock)["built_at"] == clock.now


def test_with_nobody_watching_the_snapshot_slows_to_idle_ttl(
    cache: SnapshotCache, clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    """#2196: nobody on the page, a full snapshot every `IDLE_TTL` — still
    collected, never stopped (#30/09), at a fraction of the cost."""
    assert IDLE_TTL == 10 * 60
    cache.warm()
    spawner.run()
    for _ in range(9):  # nine minutes: nothing asked of GitHub
        clock.now += 60
        cache.tick()
        assert not spawner.pending
    clock.now += 60
    cache.tick()
    spawner.run()
    assert builds.count == 2


def test_the_first_request_after_idle_rebuilds_at_once_then_every_minute(
    cache: SnapshotCache, clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    """The page arrives on a snapshot up to `IDLE_TTL` old: it is served at
    once, a build starts with it, and the minute is back while it watches —
    until `IDLE_AFTER` without a request."""
    cache.warm()
    spawner.run()
    clock.now += 61
    assert served(cache, clock)["building"] is True  # the old one, at once
    spawner.run()
    assert builds.count == 2
    clock.now += 60
    cache.tick()  # its page polls; the minute holds without it
    spawner.run()
    assert builds.count == 3
    clock.now += IDLE_AFTER - 61  # its last request, a second short of it
    cache.tick()
    spawner.run()
    assert builds.count == 4  # still watched: the minute's build
    clock.now += 60
    cache.tick()
    assert not spawner.pending  # nobody since: the idle pace again


def test_keep_fresh_ticks_until_stopped(clock: Clock, tmp_path: Path) -> None:
    ticks = threading.Event()
    stop = threading.Event()
    cache = SnapshotCache(lambda: {"workers": []}, clock, store=tmp_path / "s.json")
    cache.tick = ticks.set  # type: ignore[method-assign]
    thread = threading.Thread(target=cache.keep_fresh, args=(stop, 0.01))
    thread.start()
    try:
        assert ticks.wait(5)
    finally:
        stop.set()
        thread.join(5)
    assert not thread.is_alive()


def test_warm_starts_the_first_build_before_any_visitor(
    cache: SnapshotCache, clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    cache.warm()
    spawner.run()
    assert served(cache, clock)["build"] == 1
    assert builds.count == 1


def test_the_real_thread_answers_while_a_build_is_stuck(
    clock: Clock, tmp_path: Path
) -> None:
    """The default spawn is a real thread: a request does not wait for it."""
    release = threading.Event()

    def slow() -> dict[str, Any]:
        release.wait(5)
        return {"workers": []}

    cache = SnapshotCache(slow, clock, store=tmp_path / "s.json")
    try:
        assert served(cache, clock)["building"] is True
    finally:
        release.set()


# --- the secret -----------------------------------------------------------------------


def test_the_secret_is_read_from_a_private_file(tmp_path: Path) -> None:
    secret = tmp_path / "dashboard.secret"
    secret.write_text(f"{SECRET}\n", encoding="utf-8")
    secret.chmod(0o600)
    assert read_secret(secret) == SECRET


@pytest.mark.parametrize(
    ("content", "mode", "message"),
    [
        (SECRET, 0o644, "0600"),
        ("   \n", 0o600, "empty"),
        (None, 0o600, "no secret"),
    ],
)
def test_a_missing_empty_or_readable_secret_refuses_to_serve(
    tmp_path: Path, content: str | None, mode: int, message: str
) -> None:
    secret = tmp_path / "dashboard.secret"
    if content is not None:
        secret.write_text(content, encoding="utf-8")
        secret.chmod(mode)
    with pytest.raises(SecretError, match=message):
        read_secret(secret)


# --- through a real socket ------------------------------------------------------------


def test_the_wrapper_serves_the_function_on_a_local_socket(
    dashboard: Dashboard,
) -> None:
    server = make_server(dashboard, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(url, timeout=5)
        assert denied.value.code == 401
        request = urllib.request.Request(
            f"{url}snapshot.json", headers={"Authorization": GOOD}
        )
        with urllib.request.urlopen(request, timeout=5) as answer:
            assert answer.status == 200
            assert json.loads(answer.read())["build"] == 1
        post = urllib.request.Request(url, data=b"x", method="POST")
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(post, timeout=5)
        assert refused.value.code == 405
    finally:
        server.shutdown()
        server.server_close()


def test_serve_refuses_to_start_without_its_secret(tmp_path: Path) -> None:
    import io
    from dataclasses import replace

    from tests.tracerworks.fakes import FakeRunner, recorded_settings
    from tracerworks.cli import EXIT_REFUSED, Env, run

    settings = replace(
        recorded_settings(tmp_path), serve_secret_file=tmp_path / "absent.secret"
    )
    err = io.StringIO()
    env = Env(settings, runner=FakeRunner(), out=io.StringIO(), err=err)
    assert run(env, ["serve"]) == EXIT_REFUSED
    assert "no secret" in err.getvalue()


def test_serve_crashing_is_not_a_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unit restarts on any exit but 1 (a refusal): a crash must not be 1."""
    import io
    from dataclasses import replace

    import tracerworks.cli as cli
    from tests.tracerworks.fakes import FakeRunner, recorded_settings
    from tracerworks.cli import EXIT_BROKEN, Env, run

    secret = tmp_path / "s"
    secret.write_text(SECRET, encoding="utf-8")
    secret.chmod(0o600)

    def boom(*_: object) -> None:
        raise RuntimeError("socket gone")

    monkeypatch.setattr(cli, "make_server", boom)
    settings = replace(recorded_settings(tmp_path), serve_secret_file=secret)
    err = io.StringIO()
    env = Env(settings, runner=FakeRunner(), out=io.StringIO(), err=err)
    assert run(env, ["serve"]) == EXIT_BROKEN
    assert "socket gone" in err.getvalue()


def test_a_tab_reads_its_data_behind_the_password(
    clock: Clock, builds: Builds, tmp_path: Path
) -> None:
    """#839: `/trends.json` is the history base shaped for the Tendances tab."""

    def broken() -> dict[str, Any]:
        raise RuntimeError("disk I/O error")

    cache = SnapshotCache(builds, clock, store=tmp_path / "d.json", spawn=lambda j: j())
    history = {
        "trends": lambda _: {"error": None, "vps": []},
        "quality": lambda _: broken(),
        "delivered": lambda query: {"error": None, "asked": query},
    }
    handle = Dashboard(SECRET, cache, clock, history).handle
    assert handle("GET", "/trends.json", None).status == 401
    answer = handle("GET", "/trends.json", GOOD)
    assert answer.status == 200
    assert json.loads(answer.body) == {"error": None, "vps": []}
    assert answer.header("Cache-Control") == "no-store"
    failed = handle("GET", "/quality.json", GOOD)
    assert failed.status == 503 and b"disk I/O error" in failed.body
    # a panel's data carries its query (#860)
    asked = handle("GET", "/delivered.json?pr=832", GOOD)
    assert json.loads(asked.body) == {"error": None, "asked": {"pr": "832"}}
    assert handle("GET", "/delivered.json?pr=832", None).status == 401
    assert handle("GET", "/nothing.json", GOOD).status == 404
    assert handle("GET", "/trends", GOOD).status == 404


# --- one history computation at a time per request (#19) ---------------------------


class CountingRoute:
    """A history route that counts its computations; `hold` keeps the first
    one running until the test lets it go."""

    def __init__(self, answer: Callable[[dict[str, str]], dict[str, Any]]) -> None:
        self.asked: list[dict[str, str]] = []
        self.answer = answer
        self.started = threading.Event()
        self.hold = threading.Event()
        self.hold.set()

    def __call__(self, query: dict[str, str]) -> dict[str, Any]:
        self.asked.append(query)
        self.started.set()
        assert self.hold.wait(timeout=5)
        return self.answer(query)


def measures_handle(
    clock: Clock, builds: Builds, tmp_path: Path, route: CountingRoute
) -> Callable[..., Response]:
    cache = SnapshotCache(builds, clock, store=tmp_path / "d.json", spawn=lambda j: j())
    return Dashboard(SECRET, cache, clock, {"measures": route}).handle


def test_requests_arriving_during_a_computation_wait_for_its_result(
    clock: Clock, builds: Builds, tmp_path: Path
) -> None:
    """#19: a page left on Measures piled one 60 s computation per cycle."""
    route = CountingRoute(lambda q: {"error": None, "days": q["days"]})
    handle = measures_handle(clock, builds, tmp_path, route)
    route.hold.clear()
    answers: list[Response] = []
    first = threading.Thread(
        target=lambda: answers.append(handle("GET", "/measures.json?days=30", GOOD))
    )
    first.start()
    assert route.started.wait(timeout=5)
    second = threading.Thread(
        target=lambda: answers.append(handle("GET", "/measures.json?days=30", GOOD))
    )
    second.start()
    second.join(timeout=0.2)
    assert second.is_alive()  # waiting for the first computation, not its own
    route.hold.set()
    first.join(timeout=5)
    second.join(timeout=5)
    assert len(route.asked) == 1
    assert [a.status for a in answers] == [200, 200]
    assert answers[0].body == answers[1].body
    assert json.loads(answers[0].body) == {"error": None, "days": "30"}


def test_another_query_is_another_computation(
    clock: Clock, builds: Builds, tmp_path: Path
) -> None:
    route = CountingRoute(lambda q: {"error": None, **q})
    handle = measures_handle(clock, builds, tmp_path, route)
    for path in (
        "/measures.json?days=7",
        "/measures.json?days=30",
        "/measures.json?days=30&project=a",
        "/measures.json?project=b&days=30",
        "/measures.json?project=a&days=30",  # the same query, in another order
        "/measures.json?days=7",
    ):
        assert handle("GET", path, GOOD).status == 200
    assert route.asked == [
        {"days": "7"},
        {"days": "30"},
        {"days": "30", "project": "a"},
        {"project": "b", "days": "30"},
    ]


def test_a_result_is_served_again_for_a_minute_then_recomputed(
    clock: Clock, builds: Builds, tmp_path: Path
) -> None:
    route = CountingRoute(lambda q: {"error": None, "n": len(route.asked)})
    handle = measures_handle(clock, builds, tmp_path, route)
    first = handle("GET", "/measures.json?days=30", GOOD).body
    clock.now += HISTORY_TTL - 1
    assert handle("GET", "/measures.json?days=30", GOOD).body == first
    assert len(route.asked) == 1
    clock.now += 1
    again = handle("GET", "/measures.json?days=30", GOOD)
    assert len(route.asked) == 2
    assert json.loads(again.body) == {"error": None, "n": 2}


@pytest.mark.parametrize("failure", ["raises", "says"])
def test_the_requests_waiting_on_a_failed_computation_share_its_failure(
    clock: Clock, builds: Builds, tmp_path: Path, failure: str
) -> None:
    """A failing base is not asked again by each request that waited on it."""

    def answer(_: dict[str, str]) -> dict[str, Any]:
        if failure == "raises":
            raise RuntimeError("database is locked")
        return {"error": "the base is unreadable"}

    route = CountingRoute(answer)
    handle = measures_handle(clock, builds, tmp_path, route)
    route.hold.clear()
    answers: list[Response] = []

    def ask() -> None:
        answers.append(handle("GET", "/measures.json?days=30", GOOD))

    first = threading.Thread(target=ask)
    first.start()
    assert route.started.wait(timeout=5)
    waiting = [threading.Thread(target=ask) for _ in range(3)]
    for thread in waiting:
        thread.start()
    waiting[0].join(timeout=0.2)
    route.hold.set()
    for thread in (first, *waiting):
        thread.join(timeout=5)
    assert len(route.asked) == 1
    assert len({(a.status, a.body) for a in answers}) == 1 and len(answers) == 4
    handle("GET", "/measures.json?days=30", GOOD)
    assert len(route.asked) == 2  # arrived after it: computes again


@pytest.mark.parametrize("failure", ["raises", "says"])
def test_a_failure_is_never_served_again(
    clock: Clock, builds: Builds, tmp_path: Path, failure: str
) -> None:
    def answer(_: dict[str, str]) -> dict[str, Any]:
        if len(route.asked) == 1:
            if failure == "raises":
                raise RuntimeError("database is locked")
            return {"error": "the base is unreadable"}
        return {"error": None, "ok": True}

    route = CountingRoute(answer)
    handle = measures_handle(clock, builds, tmp_path, route)
    failed = handle("GET", "/measures.json?days=30", GOOD)
    assert failed.status == (503 if failure == "raises" else 200)
    ok = handle("GET", "/measures.json?days=30", GOOD)
    assert len(route.asked) == 2
    assert json.loads(ok.body) == {"error": None, "ok": True}


# --- the star, the dashboard's only write (#1877) -------------------------------------

STAR_REPO = "owner/repo"
ACTION = {"X-Agentctl-Action": "star", "Content-Type": "application/json"}
HOST = "factory.example"


def gh_issue_state(fake: FakeRunner, number: int, state: str, *labels: str) -> None:
    fake.answer(
        "gh", "issue", "view", str(number), "-R", STAR_REPO, "--json", "state,labels",
        stdout=json.dumps({"state": state, "labels": [{"name": n} for n in labels]}),
    )  # fmt: skip


def gh_edit(number: int, flag: str) -> tuple[str, ...]:
    return ("gh", "issue", "edit", str(number), "-R", STAR_REPO, flag, "starred")


class StarWorld:
    def __init__(self, cache: SnapshotCache, clock: Clock) -> None:
        self.fake = FakeRunner()
        self.journal: list[str] = []
        self.dashboard = Dashboard(
            SECRET,
            cache,
            clock,
            star=Star(self.fake, STAR_REPO, "starred"),
            log=self.journal.append,
        )

    def post(
        self,
        payload: object = None,
        *,
        headers: dict[str, str] | None = None,
        body: bytes | None = None,
        auth: str | None = GOOD,
        path: str = "/star",
    ) -> Response:
        raw = body if body is not None else json.dumps(payload).encode()
        sent = ACTION if headers is None else headers
        return self.dashboard.handle("POST", path, auth, sent, raw)

    def edits(self) -> list[tuple[str, ...]]:
        return [c.argv for c in self.fake.ran("gh", "issue", "edit")]


@pytest.fixture
def star(cache: SnapshotCache, clock: Clock) -> StarWorld:
    return StarWorld(cache, clock)


def test_a_click_puts_the_star_through_gh_and_says_it(
    star: StarWorld, spawner: Spawner
) -> None:
    gh_issue_state(star.fake, 42, "OPEN", "bug")
    star.fake.answer(*gh_edit(42, "--add-label"))
    answer = star.post({"number": 42, "is_starred": True})
    assert answer.status == 200
    assert json.loads(answer.body) == {
        "number": 42,
        "is_starred": True,
        "outcome": "put",
    }
    assert star.edits() == [gh_edit(42, "--add-label")]
    assert star.journal == ["star #42 on: put"]
    assert len(spawner.pending) == 1, "the snapshot is rebuilt after the write"


def test_a_click_removes_it_too(star: StarWorld, clock: Clock) -> None:
    gh_issue_state(star.fake, 42, "OPEN", "bug", "starred")
    star.fake.answer(*gh_edit(42, "--remove-label"))
    assert star.post({"number": 42, "is_starred": False}).status == 200
    assert star.edits() == [gh_edit(42, "--remove-label")]
    assert star.journal == ["star #42 off: removed"]


@pytest.mark.parametrize(("labels", "starred"), [(("starred",), True), ((), False)])
def test_a_star_already_as_asked_is_200_and_writes_nothing(
    star: StarWorld, spawner: Spawner, labels: tuple[str, ...], starred: bool
) -> None:
    gh_issue_state(star.fake, 42, "OPEN", *labels)
    answer = star.post({"number": 42, "is_starred": starred})
    assert answer.status == 200
    assert json.loads(answer.body)["outcome"] == "unchanged"
    assert star.edits() == []
    assert not spawner.pending


def test_a_closed_issue_is_409_and_an_absent_one_404(
    star: StarWorld, clock: Clock
) -> None:
    gh_issue_state(star.fake, 42, "CLOSED", "bug")
    assert star.post({"number": 42, "is_starred": True}).status == 409
    clock.now += 1
    star.fake.on("gh", "issue", "view", "43", prefix=True)(
        Result(1, "", "GraphQL: Could not resolve to an issue with the number of 43.")
    )
    assert star.post({"number": 43, "is_starred": True}).status == 404
    assert star.edits() == []
    assert star.journal == ["star #42 on: closed", "star #43 on: absent"]


def test_a_failing_gh_is_502_with_its_reason_and_journaled(
    star: StarWorld, spawner: Spawner
) -> None:
    gh_issue_state(star.fake, 42, "OPEN")
    star.fake.on(*gh_edit(42, "--add-label"))(Result(1, "", "HTTP 503: unavailable"))
    answer = star.post({"number": 42, "is_starred": True})
    assert answer.status == 502
    assert b"HTTP 503: unavailable" in answer.body
    assert star.journal[0].startswith("star #42 on: failed")
    assert not spawner.pending


def test_the_star_shares_the_password_and_its_brake(
    star: StarWorld, clock: Clock
) -> None:
    assert star.post({"number": 42, "is_starred": True}, auth=None).status == 401
    assert star.post({"number": 42, "is_starred": True}, auth=BAD).status == 401
    clock.now += 1
    assert star.post({"number": 42, "is_starred": True}).status == 429, "braked"
    assert star.dashboard.handle("GET", "/", GOOD).status == 429, "the same brake"
    assert star.fake.calls == []


@pytest.mark.parametrize(
    "headers",
    [
        {"Content-Type": "application/json"},  # no action header: a plain form
        {**ACTION, "X-Agentctl-Action": "launch"},
        {**ACTION, "Origin": "https://evil.example", "Host": HOST},
        {**ACTION, "Origin": f"https://{HOST}"},  # no Host to compare with
    ],
)
def test_a_cross_site_post_is_403(star: StarWorld, headers: dict[str, str]) -> None:
    assert star.post({"number": 42, "is_starred": True}, headers=headers).status == 403
    assert star.fake.calls == []


def test_the_dashboard_s_own_origin_is_accepted(star: StarWorld) -> None:
    gh_issue_state(star.fake, 42, "OPEN", "starred")
    headers = {**ACTION, "origin": f"https://{HOST}", "host": HOST}
    assert star.post({"number": 42, "is_starred": True}, headers=headers).status == 200


@pytest.mark.parametrize(
    ("headers", "body"),
    [
        (
            {**ACTION, "Content-Type": "text/plain"},
            b'{"number": 42, "is_starred": true}',
        ),
        (ACTION, b"not json"),
        (ACTION, b'{"number": "42", "is_starred": true}'),
        (ACTION, b'{"number": true, "is_starred": true}'),
        (ACTION, b'{"number": 0, "is_starred": true}'),
        (ACTION, b'{"number": 42, "is_starred": "yes"}'),
        (ACTION, b'{"number": 42}'),
        (ACTION, b'{"number": 42, "is_starred": true, "label": "to-launch"}'),
        (ACTION, b"[42, true]"),
        (ACTION, b'{"number": 42, "is_starred": true}' + b" " * 1024),
    ],
)
def test_a_body_other_than_the_star_is_400(
    star: StarWorld, headers: dict[str, str], body: bytes
) -> None:
    assert star.post(headers=headers, body=body).status == 400
    assert star.fake.calls == []


def test_one_write_a_second_at_most(star: StarWorld, clock: Clock) -> None:
    gh_issue_state(star.fake, 42, "OPEN", "starred")
    assert star.post({"number": 42, "is_starred": True}).status == 200
    clock.now += 0.5
    refused = star.post({"number": 42, "is_starred": True})
    assert (refused.status, refused.header("Retry-After")) == (429, "1")
    clock.now += 0.5
    assert star.post({"number": 42, "is_starred": True}).status == 200
    assert len(star.fake.ran("gh", "issue", "view")) == 2


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/star"), ("PUT", "/star"), ("POST", "/"), ("POST", "/snapshot.json"),
     ("POST", "/start-next"), ("DELETE", "/star"), ("OPTIONS", "/star")],
)  # fmt: skip
def test_no_other_route_or_method_writes(
    star: StarWorld, method: str, path: str
) -> None:
    raw = b'{"number": 42, "is_starred": true}'
    answer = star.dashboard.handle(method, path, GOOD, ACTION, raw)
    assert answer.status == 405
    assert star.fake.calls == []


def test_no_get_ever_runs_gh_issue_edit(star: StarWorld) -> None:
    """Counter-proof: reading the dashboard writes nothing."""
    for path in ("/", "/snapshot.json", "/snapshot.json?fresh=1", "/star?number=42"):
        star.dashboard.handle("GET", path, GOOD, ACTION)
    assert star.edits() == []


def test_a_rebuild_asked_during_a_build_follows_it(
    cache: SnapshotCache, clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    """A build under way read GitHub before the star: another one follows,
    at once."""
    cache.answer()
    assert len(spawner.pending) == 1
    cache.renew()
    assert len(spawner.pending) == 1, "one build at a time"
    spawner.run()
    assert len(spawner.pending) == 1, "the build asked during the first one"
    spawner.run()
    assert builds.count == 2
    cache.renew()  # 0 s after: a write is followed at once
    assert len(spawner.pending) == 1


def test_a_rebuild_asked_during_a_failing_build_still_follows_it(
    cache: SnapshotCache, spawner: Spawner, builds: Builds
) -> None:
    cache.answer()
    cache.renew()
    builds.fail = True
    spawner.run()
    assert len(spawner.pending) == 1, "the star's rebuild is not lost"
    builds.fail = False
    spawner.run()
    assert json.loads(cache.answer().plain())["build_error"] is None


def test_the_wrapper_hands_the_star_its_headers_and_body(
    star: StarWorld,
) -> None:
    gh_issue_state(star.fake, 42, "OPEN", "starred")
    server = make_server(star.dashboard, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/star"
        request = urllib.request.Request(
            url,
            data=b'{"number": 42, "is_starred": true}',
            method="POST",
            headers={"Authorization": GOOD, **ACTION},
        )
        with urllib.request.urlopen(request, timeout=5) as answer:
            assert json.loads(answer.read())["outcome"] == "unchanged"
        big = urllib.request.Request(
            url,
            data=b" " * 5000,
            method="POST",
            headers={"Authorization": GOOD, **ACTION},
        )
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(big, timeout=5)
        assert refused.value.code == 400
    finally:
        server.shutdown()
        server.server_close()


class _Server:
    """`make_server`'s stand-in: serves until `shutdown`, as the real one."""

    def __init__(self) -> None:
        self.down = threading.Event()

    def serve_forever(self) -> None:
        assert self.down.wait(5), "never shut down"

    def shutdown(self) -> None:
        self.down.set()

    def server_close(self) -> None:
        pass


def _serving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: int
) -> tuple[int, str]:
    """`serve` on a history base at schema `version` (#2156): its exit, its
    journal."""
    import io
    import sqlite3
    from contextlib import closing
    from dataclasses import replace

    import tracerworks.cli as cli
    from tests.tracerworks.fakes import FakeRunner, recorded_settings
    from tracerworks.cli import Env, run

    secret = tmp_path / "s"
    secret.write_text(SECRET, encoding="utf-8")
    secret.chmod(0o600)
    settings = replace(recorded_settings(tmp_path), serve_secret_file=secret)
    settings.history_db.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(settings.history_db)) as db:
        db.execute(f"PRAGMA user_version = {version}")
    server = _Server()
    monkeypatch.setattr(cli, "make_server", lambda *_: server)
    monkeypatch.setattr(cli, "BASE_WATCH_S", 0.01)
    if version <= store.SCHEMA_VERSION:
        threading.Timer(0.3, server.shutdown).start()  # stopped by hand
    err = io.StringIO()
    env = Env(settings, runner=FakeRunner(), out=io.StringIO(), err=err)
    return run(env, ["serve"]), err.getvalue()


def test_serve_on_a_newer_base_exits_2_for_systemd_to_restart_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The 30/10 (#2154): tracerworks installed by hand, `serve` kept the old
    code and read nothing. Exit 2 — not 1, a refusal — restarts it."""
    from tracerworks.cli import EXIT_NEWER_BASE

    code, journal = _serving(tmp_path, monkeypatch, store.SCHEMA_VERSION + 1)
    assert code == EXIT_NEWER_BASE == 2
    assert f"schema {store.SCHEMA_VERSION + 1}" in journal
    assert "restart" in journal


def test_a_serve_of_before_the_settings_history_leaves_a_base_that_has_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ticket #129: the base migrated to 42 (`setting_change`) by a newer
    tracerworks; a `serve` of 41 still running sees it and exits 2, as today."""
    import tracerworks.cli as cli
    from tracerworks.cli import EXIT_NEWER_BASE

    assert store.SCHEMA_VERSION >= 42
    monkeypatch.setattr(store, "MIGRATIONS", store.MIGRATIONS[:41])
    monkeypatch.setattr(store, "SCHEMA_VERSION", 41)
    monkeypatch.setattr(cli, "SCHEMA_VERSION", 41)
    code, journal = _serving(tmp_path, monkeypatch, 42)
    assert code == EXIT_NEWER_BASE == 2
    assert "schema 42" in journal


def test_serve_on_the_same_base_keeps_serving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tracerworks.cli import EXIT_OK

    code, journal = _serving(tmp_path, monkeypatch, store.SCHEMA_VERSION)
    assert code == EXIT_OK
    assert "restart" not in journal


def test_a_base_made_newer_while_serving_stops_it(tmp_path: Path) -> None:
    """The watch reads the version only: it never migrates, never creates."""
    import sqlite3
    from contextlib import closing

    from tracerworks.serve import watch_base

    path = tmp_path / "factory.sqlite3"
    stop = threading.Event()
    seen: list[int] = []
    watcher = threading.Thread(
        target=watch_base, args=(path, stop, seen.append, 0.01), daemon=True
    )
    watcher.start()
    stop.wait(0.05)
    assert not path.exists() and seen == [], "an absent base is not created"
    with closing(sqlite3.connect(path)) as db:
        db.execute(f"PRAGMA user_version = {store.SCHEMA_VERSION}")
    stop.wait(0.05)
    assert seen == []
    with closing(sqlite3.connect(path)) as db:
        db.execute(f"PRAGMA user_version = {store.SCHEMA_VERSION + 2}")
    watcher.join(2)
    assert seen == [store.SCHEMA_VERSION + 2]
    assert not watcher.is_alive(), "it stops once it said it"


def test_serve_serves_the_app_built_beside_its_own_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`serve` reads the app where self-update builds it: `<the copy>/web/
    dist`, the copy being the folder that holds the running tool (spec
    tracerworks-dev#123) — here, this repository."""
    import io
    from dataclasses import replace

    import tracerworks.cli as cli
    from tests.tracerworks.fakes import recorded_settings
    from tracerworks.cli import Env, run

    secret = tmp_path / "s"
    secret.write_text(SECRET, encoding="utf-8")
    secret.chmod(0o600)
    settings = replace(recorded_settings(tmp_path), serve_secret_file=secret)
    server = _Server()
    served: list[Dashboard] = []

    def made(dashboard: Dashboard, *_: object) -> _Server:
        served.append(dashboard)
        threading.Timer(0.3, server.shutdown).start()
        return server

    monkeypatch.setattr(cli, "make_server", made)
    env = Env(settings, runner=FakeRunner(), out=io.StringIO(), err=io.StringIO())
    assert run(env, ["serve"]) == 0
    app = Path(cli.__file__).resolve().parents[2] / "web" / "dist"
    answer = served[0].handle("GET", "/app/", GOOD)
    if (app / "index.html").is_file():  # built here by hand
        assert (answer.status, answer.body) == (200, (app / "index.html").read_bytes())
    else:
        assert answer.status == 503
        assert str(app / "index.html").encode() in answer.body


# --- gzip, ETag, 304: only what changed, compressed (spec tracerworks-dev#117) ------

GZIP = {"Accept-Encoding": "gzip, deflate, br"}


def test_a_request_saying_nothing_gets_the_answer_of_before_byte_for_byte(
    cache: SnapshotCache, clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    """A client asking as before gets the snapshot as before: its body,
    `served_at` and `building` in it, and its headers."""
    board = Dashboard(SECRET, cache, clock)
    board.handle("GET", "/snapshot.json", GOOD)
    spawner.run()
    clock.now += 61  # a build under way: `building` true
    answer = board.handle("GET", "/snapshot.json", GOOD)
    before = {
        "workers": [], "build": 1, "built_at": clock.now - 61, "building": True,
        "build_error": None, "served_at": clock.now,
    }  # fmt: skip
    assert answer.body == json.dumps(before, ensure_ascii=False).encode()
    assert [k for k, _ in answer.headers] == [
        "Content-Type",
        *(k for k, _ in board.handle("GET", "/start-next", GOOD).headers[1:]),
    ]
    for header in ("ETag", "Vary", "Content-Encoding", "X-Served-At", "X-Building"):
        assert answer.header(header) == "", header


def test_a_browser_taking_gzip_gets_the_same_answers_compressed(
    dashboard: Dashboard, clock: Clock
) -> None:
    plain = dashboard.handle("GET", "/snapshot.json", GOOD)
    packed = dashboard.handle("GET", "/snapshot.json", GOOD, GZIP)
    assert packed.header("Content-Encoding") == "gzip"
    assert gzip.decompress(packed.body) == plain.body
    assert packed.header("Vary") == "Accept-Encoding"
    assert packed.header("Cache-Control") == "no-store"


def test_the_snapshot_s_head_is_compressed_once_its_clock_at_each_request(
    cache: SnapshotCache, clock: Clock, spawner: Spawner
) -> None:
    """Each request's gzip carries its own `served_at` and `building`."""
    board = Dashboard(SECRET, cache, clock)
    board.handle("GET", "/snapshot.json", GOOD)
    spawner.run()
    for step in (1, 30, 61):
        clock.now += step
        packed = board.handle("GET", "/snapshot.json", GOOD, GZIP)
        body = json.loads(gzip.decompress(packed.body))
        assert {k: body[k] for k in ("served_at", "building")} == clock_of(packed)
        assert body["served_at"] == clock.now


def test_gzip_refused_by_the_browser_is_never_sent(dashboard: Dashboard) -> None:
    plain = dashboard.handle("GET", "/snapshot.json", GOOD).body
    for said in ("identity", "gzip;q=0", "gzip; q=0.0", "br"):
        asked = {"Accept-Encoding": said}
        answer = dashboard.handle("GET", "/snapshot.json", GOOD, asked)
        assert (answer.header("Content-Encoding"), answer.body) == ("", plain), said
    star = dashboard.handle("GET", "/snapshot.json", GOOD, {"accept-encoding": "*"})
    assert star.header("Content-Encoding") == "gzip"


def test_the_local_reading_is_compressed_too(clock: Clock) -> None:
    cache = SnapshotCache(lambda: {}, clock, spawn=lambda job: job())
    local = LocalReading(lambda: {"workers": ["x" * 100]}, clock)
    board = Dashboard(SECRET, cache, clock, local=local)
    plain = board.handle("GET", LOCAL_ROUTE, GOOD)
    packed = board.handle("GET", LOCAL_ROUTE, GOOD, GZIP)
    assert packed.header("Content-Encoding") == "gzip"
    assert gzip.decompress(packed.body) == plain.body
    assert plain.header("Vary") == ""  # said nothing: as before


def test_the_tag_still_in_force_is_a_304_with_the_server_s_clock(
    cache: SnapshotCache, clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    """The tag is the snapshot's `built_at`: the client holds it still — no
    body; the server's clock and `building` in headers."""
    board = Dashboard(SECRET, cache, clock)
    board.handle("GET", "/snapshot.json", GOOD)
    spawner.run()
    first = board.handle("GET", "/snapshot.json", GOOD, GZIP)
    tag = first.header("ETag")
    assert first.status == 200 and tag == f'"{clock.now!r}"'
    clock.now += 30
    same = board.handle("GET", "/snapshot.json", GOOD, {"If-None-Match": tag})
    assert (same.status, same.body, same.header("ETag")) == (304, b"", tag)
    assert clock_of(same) == {"served_at": clock.now, "building": False}
    clock.now += 30  # stale: a build starts, the tag holds while it runs
    building = board.handle("GET", "/snapshot.json", GOOD, {"If-None-Match": tag})
    assert (building.status, clock_of(building)["building"]) == (304, True)
    spawner.run()
    fresh = board.handle("GET", "/snapshot.json", GOOD, {"If-None-Match": tag})
    assert fresh.status == 200 and fresh.header("ETag") != tag
    assert json.loads(fresh.body)["build"] == 2
    assert clock_of(fresh)["served_at"] == clock.now


def test_a_failed_build_changes_the_tag_its_failure_is_said(
    cache: SnapshotCache, clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    """`built_at` unchanged, the failure would hide behind a 304."""
    board = Dashboard(SECRET, cache, clock)
    board.handle("GET", "/snapshot.json", GOOD)
    spawner.run()
    tag = board.handle("GET", "/snapshot.json", GOOD, GZIP).header("ETag")
    builds.fail, clock.now = True, clock.now + 60
    cache.answer()
    spawner.run()
    failed = board.handle("GET", "/snapshot.json", GOOD, {"If-None-Match": tag})
    assert failed.status == 200 and failed.header("ETag").startswith(tag[:-1] + "-")
    assert json.loads(failed.body)["build_error"] == "tmux is gone"


def test_gzip_and_a_304_go_through_a_real_socket(dashboard: Dashboard) -> None:
    server = make_server(dashboard, "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def get(path: str, **headers: str) -> Any:
        url = f"http://127.0.0.1:{server.server_address[1]}{path}"
        asked = urllib.request.Request(url, headers={"Authorization": GOOD, **headers})
        return urllib.request.urlopen(asked, timeout=5)

    try:
        with get("/snapshot.json", **{"Accept-Encoding": "gzip"}) as answer:
            tag, body = answer.headers["ETag"], gzip.decompress(answer.read())
            assert json.loads(body)["build"] == 1
        with get("/snapshot.json") as answer:  # urllib: `identity`
            assert answer.headers["Content-Encoding"] is None
        with pytest.raises(urllib.error.HTTPError) as same:
            get("/snapshot.json", **{"If-None-Match": tag})
        assert same.value.code == 304
        assert same.value.headers["X-Building"] == "false"
        assert same.value.read() == b""
    finally:
        server.shutdown()
        server.server_close()


# --- the changes pushed: /events (spec tracerworks-dev#117, slice 4) ----------------


def test_a_stream_opens_on_the_current_state_behind_the_password(
    clock: Clock, builds: Builds
) -> None:
    hub = Hub(limit=1)
    hub.publish(LOCAL, '{"workers": []}')
    cache = SnapshotCache(builds, clock, spawn=lambda job: None)
    board = Dashboard(SECRET, cache, clock, events=hub)
    assert board.handle("GET", EVENTS_ROUTE, None).status == 401
    assert not hub.watched(), "a refusal opens nothing"
    opened = board.handle("GET", EVENTS_ROUTE, GOOD)
    assert opened.status == 200 and opened.stream is not None
    assert opened.header("Content-Type").startswith("text/event-stream")
    assert opened.header("Cache-Control") == "no-store"
    assert opened.header("X-Accel-Buffering") == "no"
    assert next(opened.stream) == frame(LOCAL, '{"workers": []}')
    refused = board.handle("GET", EVENTS_ROUTE, GOOD)
    assert (refused.status, refused.header("Retry-After")) == (503, "60")
    opened.stream.close()
    assert not hub.watched()


def test_each_build_is_said_to_the_streams_with_its_tag(
    clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    said: list[str] = []
    cache = SnapshotCache(builds, clock, spawn=spawner, published=said.append)
    assert [json.loads(s) for s in said] == [
        {"built_at": None, "etag": cache.answer().body.etag}
    ]
    spawner.run()
    tag = cache.answer().body.etag
    assert json.loads(said[-1]) == {"built_at": clock.now, "etag": tag}
    builds.fail, clock.now = True, clock.now + 60
    cache.answer()
    spawner.run()
    assert json.loads(said[-1])["etag"] == cache.answer().body.etag != tag


def test_an_open_stream_keeps_the_minute_without_a_request(
    clock: Clock, spawner: Spawner, builds: Builds
) -> None:
    """The page no longer polls while its stream is open: the stream is
    someone watching (#2196's minute, not its ten)."""
    watching = [True]
    cache = SnapshotCache(builds, clock, spawn=spawner, watching=lambda: watching[0])
    cache.warm()
    spawner.run()
    clock.now += IDLE_AFTER + SNAPSHOT_TTL
    cache.tick()
    assert len(spawner.pending) == 1, "watched: rebuilt every minute"
    spawner.run()
    watching[0] = False
    clock.now += SNAPSHOT_TTL
    cache.tick()
    assert not spawner.pending, "nobody: the idle pace"


def test_a_stream_goes_through_a_real_socket_then_its_heartbeat(
    clock: Clock, builds: Builds
) -> None:
    hub = Hub(heartbeat=0.05)
    cache = SnapshotCache(
        builds, clock, spawn=lambda job: None,
        published=lambda said: hub.publish(SNAPSHOT, said),
    )  # fmt: skip
    server = make_server(Dashboard(SECRET, cache, clock, events=hub), "127.0.0.1", 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        connection = http.client.HTTPConnection(
            "127.0.0.1", server.server_address[1], timeout=5
        )
        connection.request("GET", EVENTS_ROUTE, headers={"Authorization": GOOD})
        answer = connection.getresponse()
        assert answer.status == 200
        assert answer.getheader("Content-Length") is None
        first = answer.read1(65536)
        assert first.startswith(b"event: snapshot\ndata: ")
        assert answer.read1(65536) == KEEP_ALIVE
        hub.publish(LOCAL, '{"workers": [12]}')
        chunks = [answer.read1(65536) for _ in range(2)]  # a heartbeat may come first
        assert frame(LOCAL, '{"workers": [12]}') in chunks
        connection.close()
    finally:
        server.shutdown()
        server.server_close()


# --- two GitHub paces: quick while watched, the full one rarer (spec #117) ---------


class Passes:
    """Which pass ran, in order; the quick one lays `quick` on the last
    snapshot and may ask for the full one."""

    def __init__(self, clock: Clock) -> None:
        self.clock, self.wants_full, self.fails = clock, False, False
        self.ran: list[tuple[str, float]] = []
        self.builds = Builds()

    def full(self) -> dict[str, Any]:
        self.ran.append(("full", self.clock.now))
        return self.builds()

    def quick(self, last: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        self.ran.append(("quick", self.clock.now))
        if self.fails:
            raise RuntimeError("gh pr list timed out")
        wanted, self.wants_full = self.wants_full, False
        return {**last, "quick": self.clock.now}, wanted


def two_paces(clock: Clock, spawner: Spawner, passes: Passes) -> SnapshotCache:
    return SnapshotCache(
        passes.full, clock, ttl=QUICK_TTL, idle_ttl=QUICK_IDLE_TTL, spawn=spawner,
        quick=passes.quick,
    )  # fmt: skip


def test_a_visit_after_a_rest_starts_the_quick_pass_then_the_full_one(
    clock: Clock, spawner: Spawner
) -> None:
    """The CI of an open pull request fresh in seconds: the quick pass
    first, the full one, due too, right behind it."""
    passes = Passes(clock)
    cache = two_paces(clock, spawner, passes)
    cache.warm()
    spawner.run()  # the first one: full, nothing to lay a quick one on
    clock.now += 2 * FULL_IDLE_TTL  # a rest: nobody asked
    cache.answer()
    spawner.run()
    assert [kind for kind, _ in passes.ran] == ["full", "quick"]
    assert json.loads(cache.answer().plain())["quick"] == clock.now
    assert len(spawner.pending) == 1, "the full one follows at once"
    spawner.run()
    assert [kind for kind, _ in passes.ran] == ["full", "quick", "full"]
    assert not spawner.pending


def test_while_watched_quick_every_half_minute_full_every_five(
    clock: Clock, spawner: Spawner
) -> None:
    passes = Passes(clock)
    cache = two_paces(clock, spawner, passes)
    for _ in range(int(FULL_TTL) + 1):
        cache.answer()  # the page asks every second
        spawner.run()
        spawner.run()  # a pass chained to the one before
        clock.now += 1
    fulls = [at for kind, at in passes.ran if kind == "full"]
    quicks = [at for kind, at in passes.ran if kind == "quick"]
    assert len(fulls) == 2 and fulls[1] - fulls[0] == FULL_TTL
    assert len(quicks) == FULL_TTL // QUICK_TTL
    assert all(b - a == QUICK_TTL for a, b in pairwise(quicks))


def test_a_pull_request_gone_brings_the_full_pass_at_once(
    clock: Clock, spawner: Spawner
) -> None:
    passes = Passes(clock)
    cache = two_paces(clock, spawner, passes)
    cache.warm()
    spawner.run()
    clock.now += QUICK_TTL
    cache.answer()
    spawner.run()
    assert [kind for kind, _ in passes.ran] == ["full", "quick"]
    assert not spawner.pending, "nothing asked it: the full pass keeps its pace"
    passes.wants_full = True  # the quick pass saw a pull request leave
    clock.now += QUICK_TTL
    cache.answer()
    spawner.run()
    spawner.run()
    assert [kind for kind, _ in passes.ran] == ["full", "quick", "quick", "full"]


def test_nobody_watching_a_quick_pass_every_few_minutes_a_full_one_every_ten(
    clock: Clock, spawner: Spawner
) -> None:
    passes = Passes(clock)
    cache = two_paces(clock, spawner, passes)
    cache.warm()
    for _ in range(3600):
        cache.tick()
        spawner.run()
        clock.now += 1
    fulls = [at for kind, at in passes.ran if kind == "full"]
    quicks = [at for kind, at in passes.ran if kind == "quick"]
    assert len(fulls) <= 3600 // FULL_IDLE_TTL + 1
    assert len(quicks) <= 3600 // QUICK_IDLE_TTL
    assert min(b - a for a, b in pairwise(fulls)) >= FULL_IDLE_TTL
    assert min(b - a for a, b in pairwise(quicks)) >= QUICK_IDLE_TTL


def test_a_spec_unread_brings_the_quick_pass_at_once_once_a_minute(
    clock: Clock, spawner: Spawner
) -> None:
    """tracerworks-dev#165: even when the quick pass fails, never in a loop."""
    passes = Passes(clock)
    cache = two_paces(clock, spawner, passes)
    cache.hurry({("owner", 12)})  # no snapshot yet: the full one, as ever
    assert not spawner.pending
    cache.warm()
    spawner.run()
    clock.now += 60
    passes.fails = True
    passes.ran.clear()
    for _ in range(25):  # under the quick pass's own pace
        cache.hurry({("owner", 12)})
        spawner.run()
        clock.now += 1
    assert [kind for kind, _ in passes.ran] == ["quick"]
    cache.hurry({("owner", 12), ("owner", 13)})
    spawner.run()
    assert [kind for kind, _ in passes.ran] == ["quick", "quick"]


def test_a_spec_unread_during_a_build_is_read_right_after_it(
    clock: Clock, spawner: Spawner
) -> None:
    passes = Passes(clock)
    cache = two_paces(clock, spawner, passes)
    cache.warm()
    spawner.run()
    cache.renew()  # a full build under way
    cache.hurry({("owner", 12)})
    spawner.run()
    cache.tick()
    spawner.run()
    assert [kind for kind, _ in passes.ran] == ["full", "full", "quick"]


def test_a_failed_quick_pass_is_said_and_the_next_one_clears_it(
    clock: Clock, spawner: Spawner
) -> None:
    passes = Passes(clock)
    cache = two_paces(clock, spawner, passes)
    cache.warm()
    spawner.run()

    passes.fails = True
    clock.now += QUICK_TTL
    cache.answer()
    spawner.run()
    said = json.loads(cache.answer().plain())
    assert (said["build"], said["build_error"]) == (1, "gh pr list timed out")
    passes.fails = False
    clock.now += QUICK_TTL
    cache.answer()
    spawner.run()
    assert json.loads(cache.answer().plain())["build_error"] is None


def test_after_a_restart_the_full_pass_comes_at_once(
    clock: Clock, spawner: Spawner, tmp_path: Path
) -> None:
    """The copy kept on disk may be a quick pass's: its `built_at` says
    nothing of the last full one."""
    passes = Passes(clock)
    store_path = tmp_path / "snapshot.json"
    first = SnapshotCache(
        passes.full, clock, ttl=QUICK_TTL, store=store_path, spawn=spawner,
        quick=passes.quick,
    )  # fmt: skip
    first.warm()
    spawner.run()
    clock.now += FULL_TTL - 10
    first.answer()
    spawner.run()  # a quick pass, written to disk
    passes.ran.clear()
    restarted = SnapshotCache(
        passes.full, clock, ttl=QUICK_TTL, store=store_path, spawn=spawner,
        quick=passes.quick,
    )  # fmt: skip
    restarted.warm()
    spawner.run()
    assert [kind for kind, _ in passes.ran] == ["full"]
