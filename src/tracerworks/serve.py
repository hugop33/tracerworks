"""`tracerworks serve`: the factory dashboard, for the operator alone (#806).

Two layers. `Dashboard.handle` is the whole behaviour — a request in, an
answer out, clock and secret injected, no socket — so every rule below is
tested as a plain call. `make_server` wraps it in the standard library's HTTP
server, and does nothing else.

- GET, plus TWO actions: the operator's star (#1877) and the Settings tab
  (#2190). Any other method, and any other route for POST, is 405: no click
  can launch, stop or close anything in the factory.
  `POST /star` (`{"number": n, "is_starred": bool}`) puts or removes the
  star label on an OPEN issue, through `gh`, under the same password and the
  same brake as the GETs, and:
  - a CSRF guard: the `X-Agentctl-Action: star` header — a third-party page
    cannot send it without a CORS preflight, which is never granted — and an
    `Origin`, when sent, of the host served; JSON only, 1 KB at most;
  - one write per second at most (429), one journal line per write, and
    the snapshot rebuilt after it.
  `POST /settings` (#2190: `{"<key>": <int> | null, …}`, the keys changed
  only; null is back to the default) writes the operator's state file under
  the same guards — its own action header, 2 KB at most — through the state
  module the command line uses: a value out of its bounds is 400 with the
  reason and nothing written; one journal line per setting changed (old →
  new). `GET /settings.json` says each setting's value in force, default and
  bounds, read from the file on each request.
  Each project served has its own settings (spec tracerworks-dev#64):
  `{"project": "<slug>", "<key>": <value> | null, …}` writes the project's
  section of the same file — null, back to its project file's value —, and
  `GET /settings.json` says, under `projects`, each one's value in force,
  its project file's, and where the value in force comes from.
  What the files say (`Defaults`: each project file's values, the
  machine's) is read again at each request (spec tracerworks-dev#123): a
  file `self-update` replaced shows its new default, serve not restarted.
  A project the state file sets that the machine no longer serves is set
  aside — `ignored`, said once in the journal —, never a 503; a write keeps
  its lines for `project remove` to forget.
- The web app (spec tracerworks-dev#123), built by `self-update` into the
  copy's `web/dist`: `GET /app/` its page, `/app/<file>` the files of that
  folder and nothing else, under the same password and brake, with its own
  content policy (its scripts are files, never inline); `/app` leads to
  `/app/`. Not built, it says so (503) instead of an empty page. Since spec
  tracerworks-dev#130 it is the dashboard: `/` leads to it (302), and an
  address of the page of before (`/#measures`) keeps its fragment there,
  where the app opens its screen. The page of before is gone.
- HTTP Basic, over HTTPS terminated by the proxy in front; the password is
  compared in constant time, the user name is ignored. The secret lives
  outside the repository, in a file only its owner may read.
- A GLOBAL brake: after one failed attempt, every attempt — the right password
  included, whatever the address — is refused (429) for `BRAKE_SECONDS`.
  Guessing is then one try per ten seconds. A request that sends no
  credentials is not an attempt: it only gets the browser's challenge.
- The snapshot is served at once, and rebuilt in the background every
  `SNAPSHOT_TTL` while someone watches — every `IDLE_TTL` when nobody asked
  the page for `IDLE_AFTER` (#2196), never stopped; however many requests
  arrive, GitHub is not asked more often, and nobody waits for it (#820).
  `serve` has two paces (spec tracerworks-dev#117): a quick pass — pull
  requests, CI, runners — every `QUICK_TTL` (`QUICK_IDLE_TTL`), the full
  snapshot every `FULL_TTL` (`FULL_IDLE_TTL`) or once a pull request left.
  Beside them, the queue of each project while someone watches
  (`queue_watch`, spec tracerworks-dev#176).
  The history's minute (alerts, samples) is the recorder's, not this.
  Nothing asks for a rebuild on demand any more (spec
  tracerworks-dev#45: no Refresh button); `?fresh=1` is an ordinary request.
- Only what changed travels (spec tracerworks-dev#117, the server's side):
  a request taking gzip gets the snapshot and the local reading
  compressed — the snapshot's head once per build, its tail (`building`,
  `served_at`) per request —, the snapshot its tag (`built_at`) and, in
  headers, the server's clock and the build under way; a request holding
  that tag (`If-None-Match`) gets a 304, no body. A request saying neither
  gets the answer of before, byte for byte.
- The tabs' data (`/measures.json`, #1821) is read from the history base, a
  local file: one computation at a time per route and query string, whose
  outcome the requests arriving meanwhile get, and which is served again for
  `HISTORY_TTL` — a failure never is (#19: a page left on Measures piled up
  one computation per cycle, 102 threads).
- A BASE NEWER THAN ITSELF STOPS IT (#2156, 30/10: tracerworks installed by
  hand, `serve` kept the old code at schema 21 before a base at 25 and read
  nothing). `watch_base` reads the base's schema version — never creating,
  never migrating it — every `BASE_WATCH_S`; newer than this code's, `serve`
  exits 2 and its unit restarts it on the version installed, however it was
  installed.
"""

from __future__ import annotations

import base64
import binascii
import functools
import gzip
import hashlib
import hmac
import json
import os
import sqlite3
import stat
import sys
import threading
import time
import zlib
from collections.abc import Callable, Collection, Generator, Hashable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from tracerworks import locked, setting_history, state_file, store, texts
from tracerworks.events import Hub
from tracerworks.github import StarOutcome, star_issue
from tracerworks.locked import Locked
from tracerworks.process import CommandError, Runner
from tracerworks.setting_history import Change
from tracerworks.settings import SLUG, ConfigError

BRAKE_SECONDS = 10.0
SNAPSHOT_TTL = 60.0
#: Nobody has asked the page for `IDLE_AFTER`: a snapshot every `IDLE_TTL`
#: only (#2196) — the first request brings the minute back. Measured on
#: 01/11 (one project): a snapshot cost 3.15 s of CPU, the history's minute
#: 0.70 s. On 02/12 (two projects, spec tracerworks-dev#117): a build took
#: 94 to 113 s, the `gh` door busy 105 s of them — 56 s re-asking finished
#: runs each project's build made the other forget (tracerworks-dev#116) —,
#: and serve, rebuilding back to back, 18 % of a core.
IDLE_AFTER = 300
IDLE_TTL = 600
#: Two GitHub paces (spec tracerworks-dev#117, slice 5), when `serve` has a
#: quick pass: the pull requests, their CI and the runners every
#: `QUICK_TTL` while someone watches (`QUICK_IDLE_TTL` otherwise); the full
#: snapshot every `FULL_TTL` (`FULL_IDLE_TTL`), or at once when the quick one
#: saw a pull request leave (merged, closed).
QUICK_TTL = 30.0
QUICK_IDLE_TTL = 150.0
FULL_TTL = 300.0
FULL_IDLE_TTL = 600.0
FULL, QUICK = "full", "quick"
#: A chantier whose spec is not read yet brings the quick pass at once, once
#: per spec in that time (spec tracerworks-dev#165).
HURRY_EVERY = 60.0
#: A history tab's answer is served again for a minute (#19): however many pages
#: are open, one computation per minute and per query at most.
HISTORY_TTL = 60.0
#: The local reading (spec tracerworks-dev#45): the page asks for it every
#: 5 s; built at most once per `LOCAL_EVERY`, however many pages ask.
LOCAL_ROUTE = "/local.json"
LOCAL_EVERY = 2.0
EVENTS_ROUTE = "/events"  # the changes pushed (spec tracerworks-dev#117)
STAR_ROUTE = "/star"
ACTION_HEADER = "X-Agentctl-Action"  # the CSRF guard's header (#1877)
STAR_ACTION = (ACTION_HEADER, "star")
STAR_BODY_MAX = 1024
SETTINGS_ROUTE = "/settings"
SETTINGS_ACTION = (ACTION_HEADER, "settings")
SETTINGS_BODY_MAX = 64 * 1024  # a project's list, whole (ticket #128)
BODY_MAX = max(STAR_BODY_MAX, SETTINGS_BODY_MAX)
WRITE_FLOOR = 1.0  # one write (a star, settings) per second at most
#: The web app (spec tracerworks-dev#123): `self-update` builds it into
#: `<the copy>/web/dist`, served under this route.
APP_ROUTE = "/app/"
#: An asset `vite build` names by its content: a new build, a new name.
APP_ASSETS = "assets/"
_APP_KINDS = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}

_PRIVATE = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
)
#: Every answer but the app's files: data and words, nothing that runs (the
#: page of before, inline, is gone with spec tracerworks-dev#130).
_COMMON = (
    ("Cache-Control", "no-store"),
    *_PRIVATE,
    (
        "Content-Security-Policy",
        "default-src 'none'; frame-ancestors 'none'; base-uri 'none';"
        " form-action 'none'",
    ),
)
#: The app's own policy: its scripts and sheets are files of its own, never
#: inline; its components set inline styles (positions, sizes).
_APP_POLICY = (
    "Content-Security-Policy",
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline';"
    " connect-src 'self'; img-src 'self' data:; font-src 'self' data:;"
    " frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
)


class SecretError(ValueError):
    """The password file is absent, empty, or readable by others."""


def read_secret(path: Path) -> str:
    try:
        mode = path.stat().st_mode
        text = path.read_text(encoding="utf-8").strip()
    except FileNotFoundError as exc:
        raise SecretError(f"{path}: no secret (write it, then chmod 600)") from exc
    if stat.S_IMODE(mode) & 0o077:
        raise SecretError(f"{path}: must be readable by its owner only (chmod 0600)")
    if not text:
        raise SecretError(f"{path}: the secret is empty")
    return text


@dataclass(frozen=True)
class Encoded:
    """A body encoded once (spec tracerworks-dev#117): as is, and gzipped for
    a browser that takes it."""

    plain: bytes
    gzipped: bytes


def encoded(body: bytes) -> Encoded:
    """`mtime=0`: the same body, the same bytes."""
    return Encoded(body, gzip.compress(body, compresslevel=6, mtime=0))


class SnapshotBody:
    """The snapshot's answer, its body byte for byte the one of before spec
    tracerworks-dev#117 — what the app reads, `served_at` and
    `building` included, though they change at every request.

    Its head (the snapshot, `built_at`) is compressed ONCE per build; a
    request gzips only its tail — `building`, `build_error`, `served_at`, a
    few bytes — on a copy of the compressor that stopped after the head (one
    gzip stream, its CRC right). Its tag (`etag`): its `built_at`, and its
    failure if any, which a 304 must not hide."""

    def __init__(
        self, data: dict[str, Any] | None, built_at: float | None, error: str | None
    ) -> None:
        whole = json.dumps({**(data or {}), "built_at": built_at}, ensure_ascii=False)
        self._head = (whole[:-1] + ', "building": ').encode()
        self._error = error
        packer = zlib.compressobj(6, zlib.DEFLATED, 16 + zlib.MAX_WBITS)  # gzip
        self._packed = packer.compress(self._head) + packer.flush(zlib.Z_SYNC_FLUSH)
        self._packer = packer
        self._lock = threading.Lock()  # a copy at a time
        failed = ""
        if error is not None:
            failed = "-" + hashlib.blake2s(error.encode(), digest_size=4).hexdigest()
        self.etag = f'"{built_at!r}{failed}"'

    def _tail(self, building: bool, served_at: float) -> bytes:
        error = json.dumps(self._error, ensure_ascii=False)
        said = f'{json.dumps(building)}, "build_error": {error}, "served_at": '
        return f"{said}{json.dumps(served_at)}}}".encode()

    def plain(self, building: bool, served_at: float) -> bytes:
        return self._head + self._tail(building, served_at)

    def gzipped(self, building: bool, served_at: float) -> bytes:
        with self._lock:
            packer = self._packer.copy()
        return (
            self._packed
            + packer.compress(self._tail(building, served_at))
            + packer.flush()
        )


@dataclass(frozen=True)
class Served:
    """The snapshot as a request finds it: its body, and what changes at
    every request — the server's clock, whether a build is under way."""

    body: SnapshotBody
    served_at: float
    building: bool

    def plain(self) -> bytes:
        return self.body.plain(self.building, self.served_at)

    def gzipped(self) -> bytes:
        return self.body.gzipped(self.building, self.served_at)


class LocalReading:
    """The workers, the merge queue and the gauges read on the machine
    alone (spec tracerworks-dev#45), for the page's 5-second step.

    Built on demand, in the asking request's thread, under its own locks —
    never the snapshot's: a full build under way, or stuck on GitHub
    (tracerworks-dev#44),
    never delays it. At most one build per `every` seconds: the requests
    arriving meanwhile, or while one builds, get the last. Nobody asks,
    nothing is built. Its answer carries its time on the server's clock
    (`read_at`) and how long it took (`took_ms`): it must stay light."""

    def __init__(
        self,
        build: Callable[[], dict[str, Any]],
        clock: Callable[[], float],
        every: float = LOCAL_EVERY,
        timer: Callable[[], float] = time.monotonic,
    ) -> None:
        self._build = build
        self._clock = clock
        self._every = every
        self._timer = timer
        self._lock = threading.Lock()  # the two fields below
        self._building = threading.Lock()  # one build at a time
        self._body: bytes | None = None
        self._started_at: float | None = None

    def _recent(self) -> bytes | None:
        """The last answer, if its build started less than `every` ago.
        Called under the lock."""
        if self._body is None or self._started_at is None:
            return None
        return self._body if self._clock() - self._started_at < self._every else None

    def get(self) -> bytes:
        """The last reading as JSON, built anew if due. A failed build
        raises; the last reading is served until the next one is due."""
        with self._lock:
            recent, last = self._recent(), self._body
        if recent is not None:
            return recent
        if last is not None and not self._building.acquire(blocking=False):
            return last  # another one builds: the last
        if last is None:
            self._building.acquire()  # none yet: its build is waited for
        try:
            with self._lock:
                recent = self._recent()  # built while this one waited its turn
                if recent is not None:
                    return recent
                self._started_at = self._clock()
            started = self._timer()
            data = self._build()
            took = round((self._timer() - started) * 1000)
            body = json.dumps(
                {**data, "read_at": self._clock(), "took_ms": took}, ensure_ascii=False
            ).encode()
            with self._lock:
                self._body = body
            return body
        finally:
            self._building.release()


@dataclass(frozen=True)
class Response:
    status: int
    headers: tuple[tuple[str, str], ...]
    body: bytes
    #: a stream's chunks, sent as they come, no length (`/events`): closed
    #: once the client is gone
    stream: Generator[bytes, None, None] | None = None

    def header(self, name: str) -> str:
        return next((v for k, v in self.headers if k.lower() == name.lower()), "")


def _response(
    status: int, body: bytes, content_type: str, *extra: tuple[str, str]
) -> Response:
    return Response(status, (("Content-Type", content_type), *_COMMON, *extra), body)


def _text(status: int, text: str, *extra: tuple[str, str]) -> Response:
    return _response(status, text.encode(), "text/plain; charset=utf-8", *extra)


def app_file(app: Path, route: str) -> Response:
    """A file of the built app (spec tracerworks-dev#123), `route` under
    `/app/`: its page for the route itself, else a file of its folder, by
    name — never a folder, a hidden file (what `self-update` records beside
    the build) or anything outside it."""
    index = app / "index.html"
    if not index.is_file():
        return _text(503, f"the web app is not built: {index}\n")
    name = route.removeprefix(APP_ROUTE) or "index.html"
    parts = name.split("/")
    if any(part in ("", ".", "..") or part.startswith(".") for part in parts):
        return _text(404, "not found\n")
    path = app.joinpath(*parts)
    try:
        inside = path.resolve().is_relative_to(app.resolve())
        body = path.read_bytes() if inside and path.is_file() else None
    except OSError:
        body = None
    if body is None:
        return _text(404, "not found\n")
    kind = _APP_KINDS.get(path.suffix, "application/octet-stream")
    kept = name.startswith(APP_ASSETS)
    cache = "private, max-age=31536000, immutable" if kept else "no-store"
    return Response(
        200,
        (("Content-Type", kind), ("Cache-Control", cache), *_PRIVATE, _APP_POLICY),
        body,
    )


def _in_a_thread(job: Callable[[], None]) -> None:
    threading.Thread(target=job, name="snapshot-build", daemon=True).start()


class SnapshotCache:
    """The last snapshot, served AT ONCE; rebuilt behind the request (#820).

    A request never waits for GitHub, git or tmux: it gets the last snapshot
    there is, with its age (`built_at`) and whether a newer one is on its way
    (`building`). A request that finds it `ttl` seconds old starts ONE build in
    the background — one at a time, however many requests arrive.

    Each new body is `published` (its `built_at` and tag), for the page's
    stream; an open stream is `watching`, as a request is (spec
    tracerworks-dev#117).

    Nobody asked for `idle_after` seconds, the snapshot is rebuilt every
    `idle_ttl` only (#2196): a full snapshot costs seconds of CPU, mostly in
    `gh`. The first request finds it older than `ttl` and starts a build.

    A failed build keeps the last snapshot, said as such (`build_error`), and
    is not retried before `ttl`: a failing GitHub is not asked on every
    refresh. With no snapshot at all, the failure is the answer.

    The last good snapshot is also written to `store` (outside the
    repository, owner only), so a restarted service serves it at once.

    After each build, ok or not, `release` hands the heap's free pages back
    (#2195): a build parses megabytes of `gh` answers, and the allocator
    would otherwise keep their high-water mark for good.

    With a `quick` pass (spec tracerworks-dev#117, slice 5), two paces: the
    quick one — the last snapshot handed over, its pull requests, CI and
    runners read again — every `ttl` (`idle_ttl` with nobody watching); the
    full `build` every `full_ttl` (`full_idle_ttl`), or as soon as the quick
    one says it is wanted. Both due, the quick one first: a visit after a
    rest sees its CI fresh in seconds, the full pass follows it.

    Between passes, a change may be laid on the last snapshot (`lay`, spec
    tracerworks-dev#176); a pass under way read GitHub before it, so the
    change is laid on its result too.
    """

    def __init__(
        self,
        build: Callable[[], dict[str, Any]],
        clock: Callable[[], float],
        ttl: float = SNAPSHOT_TTL,
        store: Path | None = None,
        spawn: Callable[[Callable[[], None]], None] = _in_a_thread,
        release: Callable[[], None] = lambda: None,
        idle_ttl: float = IDLE_TTL,
        idle_after: float = IDLE_AFTER,
        published: Callable[[str], object] = lambda said: None,
        watching: Callable[[], bool] = lambda: False,
        quick: Callable[[dict[str, Any]], tuple[dict[str, Any], bool]] | None = None,
        full_ttl: float = FULL_TTL,
        full_idle_ttl: float = FULL_IDLE_TTL,
    ) -> None:
        self._build = build
        self._quick = quick
        self._full_ttl = full_ttl
        self._full_idle_ttl = full_idle_ttl
        self._full_tried_at: float | None = None
        self._full_wanted = False  # the quick pass saw a pull request leave
        self._quick_wanted = False  # a spec not read yet (`hurry`)
        self._hurried: dict[tuple[str, int], float] = {}
        # laid since the last pass started, by project
        self._laid: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {}
        self._quick_error: str | None = None
        self._published = published
        self._watching = watching
        self._release = release
        self._idle_ttl = idle_ttl
        self._idle_after = idle_after
        self._asked_at: float | None = None  # the last request; None: none yet
        self._clock = clock
        self._ttl = ttl
        self._store = store
        self._spawn = spawn
        self._lock = threading.Lock()
        self._data: dict[str, Any] | None = None
        self._built_at: float | None = None
        self._tried_at: float | None = None
        self._building = False
        self._again = False  # a rebuild asked while one was under way
        self._error: str | None = None
        self._load()
        self._body = self._encode()
        self._publish()

    def answer(self) -> Served:
        """The last snapshot, its body encoded once per build; `RuntimeError`
        when there is none and the last build failed. The server's clock
        (`served_at`): the page counts the age from it, not from the
        phone's."""
        with self._lock:
            self._asked_at = self._clock()
        self._start_if()
        with self._lock:
            if self._data is None and self._error is not None and not self._building:
                raise RuntimeError(self._error)
            return Served(self._body, self._clock(), self._building)

    def _publish(self) -> None:
        """A new body, said to the streams: its build and its tag."""
        with self._lock:
            said = {"built_at": self._built_at, "etag": self._body.etag}
        self._published(json.dumps(said))

    def _encode(self) -> SnapshotBody:
        """The body of what the cache holds. Called under the lock, or
        before any thread sees the cache."""
        return SnapshotBody(
            self._data, self._built_at, self._error or self._quick_error
        )

    def last(self) -> dict[str, Any] | None:
        """The last snapshot built (or loaded from `store`); None: none yet."""
        with self._lock:
            return self._data

    def warm(self) -> None:
        """Start the first build now, before any visitor asks."""
        self._start_if()

    def tick(self) -> None:
        """A build if the last one started `ttl` ago (`idle_ttl` with nobody
        watching) — asked every second by `keep_fresh`."""
        self._start_if()

    def keep_fresh(self, stop: threading.Event, every: float = 1.0) -> None:
        """Collect the state permanently (the operator, 30/09): every `ttl` while
        someone watches, every `idle_ttl` otherwise (#2196)."""
        while not stop.wait(every):
            self.tick()

    def renew(self) -> None:
        """A full rebuild now, whatever the floor — after a star is written
        (#1877): a build under way read GitHub before it, so another one
        follows it."""
        with self._lock:
            if self._building:
                self._again = True
                return
            self._building = True
            self._started(FULL)
        self._spawn(functools.partial(self._rebuild, FULL))

    def hurry(self, specs: Collection[tuple[str, int]]) -> None:
        """Chantiers (project, spec) the last snapshot does not know: the quick
        pass now, or right after the build under way — at most once per
        `HURRY_EVERY` for each (spec tracerworks-dev#165)."""
        now = self._clock()
        with self._lock:
            if self._data is None:
                return  # the first full build reads them
            self._hurried = {
                s: at for s, at in self._hurried.items() if now - at < HURRY_EVERY
            }
            new = [s for s in specs if s not in self._hurried]
            if not new:
                return
            self._hurried.update(dict.fromkeys(new, now))
            self._quick_wanted = True
        self._start_if()

    def lay(
        self, slug: str, change: Callable[[dict[str, Any]], dict[str, Any]]
    ) -> None:
        """`change`, a project's, laid on the last snapshot, published if it
        differs — and on the result of the pass under way, if any."""
        with self._lock:
            self._laid[slug] = change
            if self._data is None or self._built_at is None:
                return
            laid = change(self._data)
            if laid is self._data:
                return
            self._data = laid
            # the page reads again on another `built_at` only; a millisecond,
            # so that the age of the pull requests stays true
            self._built_at += 0.001
            self._body = self._encode()
        self._publish()
        self._release()

    def watched(self) -> bool:
        """Whether someone watches: an open stream, or a request lately."""
        with self._lock:
            return self._is_watched(self._clock())

    def _is_watched(self, now: float) -> bool:
        """Called under the lock."""
        return self._watching() or (
            self._asked_at is not None and now - self._asked_at < self._idle_after
        )

    def _due(self, now: float) -> str | None:
        """The pass due now, if any. Called under the lock."""
        watched = self._is_watched(now)
        ttl = self._ttl if watched else self._idle_ttl
        quick_due = self._tried_at is None or now - self._tried_at >= ttl
        if self._quick is None or self._data is None:  # nothing to lay it on
            return FULL if quick_due else None
        full_ttl = self._full_ttl if watched else self._full_idle_ttl
        full_due = self._full_wanted or (
            self._full_tried_at is None or now - self._full_tried_at >= full_ttl
        )
        if quick_due or self._quick_wanted:
            return QUICK  # the full one, due too, follows it at once
        return FULL if full_due else None

    def _started(self, kind: str) -> None:
        """Called under the lock."""
        self._tried_at = self._clock()
        self._laid.clear()  # this pass reads GitHub after them
        if kind == FULL:
            self._full_tried_at = self._tried_at
        else:
            self._quick_wanted = False

    def _start_if(self) -> None:
        with self._lock:
            kind = None if self._building else self._due(self._clock())
            if kind is None:
                return
            self._building = True
            self._started(kind)
        self._spawn(functools.partial(self._rebuild, kind))

    def _rebuild(self, kind: str = FULL) -> None:
        try:
            if kind == QUICK and self._quick is not None:
                with self._lock:
                    last = self._data or {}
                data, wanted = self._quick(last)
            else:
                data, wanted = self._build(), False
        except Exception as exc:  # said in the answer, never hidden
            with self._lock:
                if kind == QUICK:
                    self._quick_error = str(exc) or type(exc).__name__
                else:
                    self._error = str(exc) or type(exc).__name__
                self._body = self._encode()
            self._publish()
            self._release()
            self._next()
            return
        built_at = self._clock()
        with self._lock:
            for change in self._laid.values():
                data = change(data)
            self._data, self._built_at, self._quick_error = data, built_at, None
            if kind == FULL:
                self._error, self._full_wanted = None, False
            self._full_wanted = self._full_wanted or wanted
            self._body = self._encode()
        self._save(data, built_at)  # before `building` drops: one writer at a time
        self._publish()
        del data
        self._release()  # the build's high-water mark, given back (#2195)
        self._next()

    def _next(self) -> None:
        """The build done, ok or not: the one asked meanwhile (`renew`), if
        any, or the full pass now due, starts — `building` never drops in
        between."""
        with self._lock:
            again, self._again = self._again, False
            kind = FULL if again else self._due(self._clock())
            kind = kind if kind == FULL else None
            self._building = kind is not None
            if kind is not None:
                self._started(kind)
        if kind is not None:
            self._spawn(functools.partial(self._rebuild, kind))

    def _load(self) -> None:
        if self._store is None:
            return
        try:
            saved = json.loads(self._store.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(saved, dict):
            return
        built_at, data = saved.get("built_at"), saved.get("snapshot")
        if not isinstance(built_at, int | float) or not isinstance(data, dict):
            return
        self._data = data
        # the copy may be a quick pass's: the full one is due at once
        self._built_at = self._tried_at = float(built_at)

    def _save(self, data: dict[str, Any], built_at: float) -> None:
        if self._store is None:
            return
        body = json.dumps({"built_at": built_at, "snapshot": data}, ensure_ascii=False)
        partial = self._store.with_name(self._store.name + ".partial")
        try:
            self._store.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                out.write(body)
            partial.replace(self._store)
        except OSError:
            pass  # the copy on disk is a comfort; the snapshot in memory is served


@dataclass(frozen=True)
class Star:
    """Where the dashboard's only write goes (#1877): `gh`, the repository,
    the star label of the project file."""

    run: Runner
    repo: str
    label: str

    def put(self, number: int, on: bool) -> StarOutcome:
        return star_issue(self.run, self.repo, number, self.label, on)


def schema_of(path: Path) -> int | None:
    """The history base's schema version, read only — never created, never
    migrated; None when it is absent or unreadable."""
    if not path.exists():
        return None
    try:
        uri = f"{path.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            return store.version(db)
    except sqlite3.Error:
        return None


def watch_base(
    path: Path, stop: threading.Event, newer: Callable[[int], None], every: float
) -> None:
    """Until `stop`: a base at a schema newer than this code's is handed to
    `newer`, once, and the watch ends."""
    while True:
        version = schema_of(path)
        if version is not None and version > store.SCHEMA_VERSION:
            newer(version)
            return
        if stop.wait(every):
            return


def _to_journal(line: str) -> None:
    print(line, file=sys.stderr, flush=True)  # the service's journal


@dataclass
class _Flight:
    """One key's computations: one at a time, and the outcome of the last."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    users: int = 0  # the requests holding or waiting for `lock`
    done: int = 0  # computations finished
    last: bytes | Exception = b""


class OneFlight:
    """A history route's answer, computed once at a time per key (#19).

    23/11 on the VPS: a page left on Measures asked for it on each cycle,
    without waiting for the previous answer; each request ran a full
    computation in its own thread — 102 threads, the machine at a load of 49.

    Per key (route, query), one computation at a time, in the thread of the
    request that started it; the requests arriving meanwhile wait for it and
    get its outcome, a failure included. A good answer is served again for
    `ttl`; a failure — an exception, or an answer that says an `error` — never
    is: the next request to arrive computes. No queue, no thread of its own.
    """

    def __init__(self, clock: Callable[[], float], ttl: float = HISTORY_TTL) -> None:
        self._clock = clock
        self._ttl = ttl
        self._guard = threading.Lock()  # the two tables below
        self._flights: dict[Hashable, _Flight] = {}  # while someone asks for the key
        self._kept: dict[Hashable, tuple[float, bytes]] = {}

    def get(self, key: Hashable, compute: Callable[[], dict[str, Any]]) -> bytes:
        """The answer of `compute` as JSON: kept, computed while this request
        waited, or computed now."""
        with self._guard:
            flight = self._flights.get(key) or self._flights.setdefault(key, _Flight())
            flight.users += 1
            seen = flight.done
        try:
            with flight.lock:
                if flight.done > seen:  # computed while this request waited
                    if isinstance(flight.last, Exception):
                        raise flight.last
                    return flight.last
                kept = self._fresh(key)
                if kept is not None:
                    return kept
                try:
                    data = compute()
                    body = json.dumps(data, ensure_ascii=False).encode()
                except Exception as exc:
                    flight.done, flight.last = flight.done + 1, exc
                    raise
                flight.done, flight.last = flight.done + 1, body
                if not data.get("error"):
                    with self._guard:
                        self._kept[key] = (self._clock(), body)
                return body
        finally:
            with self._guard:
                flight.users -= 1
                if not flight.users:
                    del self._flights[key]

    def _fresh(self, key: Hashable) -> bytes | None:
        """The answer kept for `key` if still fresh; the stale ones dropped."""
        now = self._clock()
        with self._guard:
            stale = [k for k, (at, _) in self._kept.items() if now - at >= self._ttl]
            for old in stale:
                del self._kept[old]
            kept = self._kept.get(key)
        return None if kept is None else kept[1]


@dataclass(frozen=True)
class Defaults:
    """What the files say of the settings the tab shows (spec
    tracerworks-dev#123): the machine's optional settings' defaults
    (`state_defaults`), and each project the machine serves, by its slug,
    its project file's values of `PROJECT_TUNABLES` and its repository."""

    machine: Mapping[str, object] = field(default_factory=dict)
    projects: Mapping[str, Mapping[str, object]] = field(default_factory=dict)
    repos: Mapping[str, str] = field(default_factory=dict)
    #: what the tab shows locked (`locked`): each project's, by its slug,
    #: and the machine's; each project file's address in its repository
    locked: Mapping[str, tuple[Locked, ...]] = field(default_factory=dict)
    machine_locked: tuple[Locked, ...] = ()
    files: Mapping[str, str] = field(default_factory=dict)
    #: each project's words for its choices (`state_file.project_choices`)
    choices: Mapping[str, Mapping[str, tuple[str, ...]]] = field(default_factory=dict)


class Dashboard:
    def __init__(
        self,
        secret: str,
        snapshot: SnapshotCache,
        clock: Callable[[], float],
        history: dict[str, Callable[[dict[str, str]], dict[str, Any]]] | None = None,
        star: Star | None = None,
        log: Callable[[str], None] = _to_journal,
        state: Path | None = None,
        defaults: Callable[[], Defaults] | None = None,
        stars: Mapping[str, Star] | None = None,
        local: LocalReading | None = None,
        app: Path | None = None,
        base: Path | None = None,
        events: Hub | None = None,
    ) -> None:
        """`base`: the history base (ticket #129), where each setting changed
        is a line. `stars`: on a machine of several projects (spec
        tracerworks-dev#3), each project's star by its slug — a star asked
        with `"project"` goes to its repository, else to `star`'s. `local`:
        the local reading (spec tracerworks-dev#45), on its own route.
        `defaults`: what the files say now (spec tracerworks-dev#64 and
        #123), called at each request of the Settings tab — ConfigError or
        OSError: said, 503. `app`: the web app's built folder (spec
        tracerworks-dev#123), served under `/app/` — read at each request,
        said when it is not built. `events`: the changes pushed, on
        `/events` (spec tracerworks-dev#117)."""
        self._app = app
        self._base = base
        self._local = local
        self._events = events
        self._secret = secret.encode()
        self._history = history or {}
        self._computed = OneFlight(clock)
        self._local_body: Encoded | None = None  # the last local reading's
        self._snapshot = snapshot
        self._clock = clock
        self._star = star
        self._stars = dict(stars or {})
        self._log = log
        self._state = state
        self._defaults = defaults or Defaults
        self._lock = threading.Lock()
        self._writing = threading.Lock()  # one state file write at a time
        self._braked_until = 0.0
        self._written_at: dict[str, float] = {}  # per action

    def handle(
        self,
        method: str,
        path: str,
        authorization: str | None,
        headers: Mapping[str, str] | None = None,
        body: bytes = b"",
    ) -> Response:
        route, _, query = path.partition("?")
        if route == STAR_ROUTE and self._star is not None:
            if method != "POST":
                return _text(405, "POST only\n", ("Allow", "POST"))
            return self._post_star(self._star, authorization, headers or {}, body)
        if route == SETTINGS_ROUTE and self._state is not None:
            if method != "POST":
                return _text(405, "POST only\n", ("Allow", "POST"))
            return self._post_settings(self._state, authorization, headers or {}, body)
        if method != "GET":
            return _text(405, "GET only\n", ("Allow", "GET"))
        denied = self._authenticate(authorization)
        if denied is not None:
            return denied
        asked = headers or {}
        if route == "/":  # the dashboard is the app (spec tracerworks-dev#130)
            return _text(302, "moved\n", ("Location", APP_ROUTE))
        if self._app is not None and route == APP_ROUTE.rstrip("/"):
            return _text(308, "moved\n", ("Location", APP_ROUTE))
        if self._app is not None and route.startswith(APP_ROUTE):
            return app_file(self._app, route)
        if route == "/snapshot.json":
            try:
                served = self._snapshot.answer()
            except Exception as exc:  # said, never hidden
                return _text(503, f"snapshot unavailable: {exc}\n")
            return _snapshot_answer(served, asked)
        if route == EVENTS_ROUTE and self._events is not None:
            stream = self._events.open()
            if stream is None:  # the page polls meanwhile
                return _text(503, "too many streams\n", ("Retry-After", "60"))
            return Response(
                200,
                (
                    ("Content-Type", "text/event-stream; charset=utf-8"),
                    *_COMMON,
                    ("X-Accel-Buffering", "no"),
                ),
                b"",
                stream.frames(),
            )
        if route == LOCAL_ROUTE and self._local is not None:
            try:
                body = self._local.get()
            except Exception as exc:  # said, never hidden
                return _text(503, f"local reading unavailable: {exc}\n")
            last = self._local_body
            if last is None or last.plain is not body:  # a new reading: once
                last = self._local_body = encoded(body)
            return _encoded(last, "application/json; charset=utf-8", asked)
        if route == SETTINGS_ROUTE + ".json" and self._state is not None:
            try:
                files = self._defaults()
                reading = state_file.in_force(self._state, files.projects)
            except (OSError, ConfigError, state_file.StateFileError) as exc:
                return _text(503, f"settings unreadable: {exc}\n")  # said, never hidden
            state_file.say_ignored(reading, self._state, self._log)
            return _json(200, settings_view(reading, files, self._read_history()))
        name = route.removeprefix("/").removesuffix(".json")
        if route.endswith(".json") and name in self._history:
            # the history base, shaped for a tab (#839) or a panel (#860, with
            # its query): one computation at a time per query, kept a minute (#19)
            asked = dict(parse_qsl(query))
            route_of = self._history[name]
            try:
                body = self._computed.get(
                    (name, tuple(sorted(asked.items()))), lambda: route_of(asked)
                )
            except Exception as exc:  # said, never hidden
                return _text(503, f"{name} unavailable: {exc}\n")
            return _response(200, body, "application/json; charset=utf-8")
        return _text(404, "not found\n")

    def _post_star(
        self,
        star: Star,
        authorization: str | None,
        headers: Mapping[str, str],
        body: bytes,
    ) -> Response:
        """`POST /star`: the password and its brake, the CSRF guard, the body,
        the write floor — then the star, on an open issue only."""
        denied = self._authenticate(authorization)
        if denied is not None:
            return denied
        if not _same_site(headers, STAR_ACTION):
            return _text(403, "not from the dashboard\n")
        asked = _star_body(headers, body)
        if isinstance(asked, str):
            return _text(400, f"{asked}\n")
        number, starred, project = asked
        if project is not None:
            if project not in self._stars:
                slugs = ", ".join(self._stars)
                said = texts.NO_SUCH_PROJECT.format(slug=project, slugs=slugs)
                return _text(400, f"{said}\n")
            star = self._stars[project]
        braked = self._write_floor("star", "one star a second")
        if braked is not None:
            return braked
        name = f"{project or ''}#{number}"
        try:
            outcome = star.put(number, starred)
        except (CommandError, ValueError, KeyError, TypeError) as exc:
            reason = str(exc).strip() or type(exc).__name__
            self._log(f"star {name} {_side(starred)}: failed — {reason}")
            return _text(502, f"GitHub refused: {reason}\n")
        self._log(f"star {name} {_side(starred)}: {outcome}")
        if outcome == "absent":
            return _text(404, f"no issue #{number}\n")
        if outcome == "closed":
            return _text(409, f"#{number} is closed\n")
        if outcome != "unchanged":
            self._snapshot.renew()
        answer: dict[str, object] = {
            "number": number,
            "is_starred": starred,
            "outcome": outcome,
        }
        if project is not None:
            answer["project"] = project
        return _response(
            200, json.dumps(answer).encode(), "application/json; charset=utf-8"
        )

    def _write_floor(self, action: str, said: str) -> Response | None:
        """429 within `WRITE_FLOOR` of the last write of the same action (a
        star, settings): a star never holds a switch back."""
        with self._lock:
            now = self._clock()
            last = self._written_at.get(action)
            if last is not None and now - last < WRITE_FLOOR:
                return _text(429, f"{said}\n", ("Retry-After", "1"))
            self._written_at[action] = now
        return None

    def _post_settings(
        self,
        path: Path,
        authorization: str | None,
        headers: Mapping[str, str],
        body: bytes,
    ) -> Response:
        """`POST /settings`: the star's guards, then the keys changed —
        written through the state module, or 400 and nothing written."""
        denied = self._authenticate(authorization)
        if denied is not None:
            return denied
        if not _same_site(headers, SETTINGS_ACTION):
            return _text(403, "not from the dashboard\n")
        try:
            files = self._defaults()
        except (OSError, ConfigError) as exc:
            return _text(503, f"settings unreadable: {exc}\n")
        asked = _settings_body(headers, body, files)
        if isinstance(asked, str):
            return _text(400, f"{asked}\n")
        project, changes = asked
        with self._writing:
            try:  # as written: a project set aside keeps its lines
                current = state_file.load(path)
            except (OSError, state_file.StateFileError) as exc:
                return _text(503, f"settings unreadable: {exc}\n")
            try:
                changed = (
                    state_file.assign(current, changes)
                    if project is None
                    else state_file.assign_project(
                        current,
                        project,
                        changes,
                        files.repos.get(project),
                        # a trigram is one project's (spec tracerworks-dev#157)
                        served=files.projects,
                    )
                )
            except state_file.StateFileError as exc:
                return _text(400, f"{exc}\n")
            # a refused value takes no write: the floor counts writes only
            braked = self._write_floor("settings", "one write a second")
            if braked is not None:
                return braked
            try:
                state_file.save(path, changed)
            except OSError as exc:
                self._log(f"settings: write failed — {exc}")
                return _text(503, f"settings not written: {exc}\n")
        made = (
            machine_changes(current, changed, changes, files.machine)
            if project is None
            else project_changes(
                current, changed, project, changes, files.projects[project]
            )
        )
        for change in made:
            self._log(
                _line(
                    change.key if project is None else f"{project} {change.key}", change
                )
            )
        if made:  # the pause, the minutes: shown by the next snapshot, now
            self._snapshot.renew()
            self._record(_login(authorization), project, files, made)
        return _json(
            200,
            settings_view(
                state_file.set_aside(changed, files.projects),
                files,
                self._read_history(),
            ),
        )

    def _record(
        self, who: str, project: str | None, files: Defaults, made: Sequence[Change]
    ) -> None:
        """Each change a line of the history base (ticket #129); a base that
        cannot take it keeps the save — in force, journaled — and is said."""
        if self._base is None:
            return
        where = None if project is None else files.repos.get(project)
        if project is not None and where is None:
            self._log(f"settings: history not written — no repository for {project}")
            return
        try:
            with closing(store.connect(self._base)) as db:
                setting_history.record(db, int(self._clock()), who, where, made)
        except (OSError, sqlite3.Error, store.StoreError) as exc:
            self._log(f"settings: history not written — {exc}")

    def _read_history(self) -> setting_history.History:
        """What the tab reads back; none from a base absent — never created
        by reading —, newer, or unreadable (`serve` leaves before a newer)."""
        if self._base is None or not self._base.exists():
            return setting_history.History()
        try:
            with closing(store.connect(self._base)) as db:
                return setting_history.read(db)
        except (OSError, sqlite3.Error, store.StoreError):
            return setting_history.History()

    def _authenticate(self, authorization: str | None) -> Response | None:
        challenge = ("WWW-Authenticate", 'Basic realm="tracerworks", charset="UTF-8"')
        if authorization is None:
            return _text(401, "password required\n", challenge)
        with self._lock:
            now = self._clock()
            if now < self._braked_until:
                wait = max(1, int(self._braked_until - now))
                return _text(429, "too many attempts\n", ("Retry-After", str(wait)))
            if hmac.compare_digest(_password(authorization), self._secret):
                return None
            self._braked_until = now + BRAKE_SECONDS
        return _text(401, "wrong password\n", challenge)


def _header(headers: Mapping[str, str], name: str) -> str | None:
    return next((v for k, v in headers.items() if k.lower() == name.lower()), None)


def _takes_gzip(headers: Mapping[str, str]) -> bool:
    """`Accept-Encoding` names gzip (or `*`) without refusing it (`q=0`)."""
    for part in (_header(headers, "Accept-Encoding") or "").split(","):
        name, *params = (p.strip().lower() for p in part.split(";"))
        refused = any(
            p.replace(" ", "") in ("q=0", "q=0.0", "q=0.00", "q=0.000") for p in params
        )
        if name in ("gzip", "*") and not refused:
            return True
    return False


def _encoded(body: Encoded, content_type: str, asked: Mapping[str, str]) -> Response:
    """Gzipped for a browser that takes it, with `Vary`; a request that says
    nothing of encodings gets the answer of before, byte for byte."""
    if _header(asked, "Accept-Encoding") is None:
        return _response(200, body.plain, content_type)
    vary = ("Vary", "Accept-Encoding")
    if _takes_gzip(asked):
        packed = ("Content-Encoding", "gzip")
        return _response(200, body.gzipped, content_type, vary, packed)
    return _response(200, body.plain, content_type, vary)


def _snapshot_answer(served: Served, asked: Mapping[str, str]) -> Response:
    """Spec tracerworks-dev#117: the tag asked still the snapshot's, a 304
    without a body; gzipped for a browser that takes it. Either way the tag,
    the server's clock and `building` in headers too. A request with neither
    `Accept-Encoding` nor `If-None-Match`: the answer of before, byte for
    byte."""
    kind = "application/json; charset=utf-8"
    tags = _header(asked, "If-None-Match")
    encodings = _header(asked, "Accept-Encoding")
    if tags is None and encodings is None:
        return _response(200, served.plain(), kind)
    said = (
        ("ETag", served.body.etag),
        ("X-Served-At", repr(served.served_at)),
        ("X-Building", "true" if served.building else "false"),
    )
    if served.body.etag in {t.strip() for t in (tags or "").split(",")}:
        return Response(304, (*_COMMON, *said), b"")
    if encodings is None:
        return _response(200, served.plain(), kind, *said)
    vary = ("Vary", "Accept-Encoding")
    if _takes_gzip(asked):
        packed = ("Content-Encoding", "gzip")
        return _response(200, served.gzipped(), kind, vary, packed, *said)
    return _response(200, served.plain(), kind, vary, *said)


def _json(status: int, data: object) -> Response:
    body = json.dumps(data, ensure_ascii=False).encode()
    return _response(status, body, "application/json; charset=utf-8")


def _same_site(headers: Mapping[str, str], action: tuple[str, str]) -> bool:
    """The CSRF guard: the action's own header — a custom header a cross-site
    page cannot send without a preflight, never granted — and an `Origin`,
    when the browser sends one, of the host served."""
    name, value = action
    if _header(headers, name) != value:
        return False
    origin = _header(headers, "Origin")
    if origin is None:
        return True
    host = _header(headers, "Host")
    return host is not None and urlsplit(origin).netloc.lower() == host.lower()


def _json_body(headers: Mapping[str, str], body: bytes, limit: int) -> object:
    """The JSON sent, or why it is refused — a `_Refused`."""
    kind = (_header(headers, "Content-Type") or "").split(";")[0].strip().lower()
    if kind != "application/json":
        return _Refused("JSON only")
    if len(body) > limit:
        return _Refused(f"body over {limit} bytes")
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return _Refused("body is not JSON")


@dataclass(frozen=True)
class _Refused:
    reason: str


def _star_body(
    headers: Mapping[str, str], body: bytes
) -> tuple[int, bool, str | None] | str:
    """The issue's number, the star asked and its project (spec
    tracerworks-dev#3; None: unsaid), or why the body is refused."""
    data = _json_body(headers, body, STAR_BODY_MAX)
    if isinstance(data, _Refused):
        return data.reason
    if not isinstance(data, dict) or set(data) - {"project"} != {
        "number",
        "is_starred",
    }:
        return 'expected {"number": <int>, "is_starred": <bool>}'
    number, starred = data["number"], data["is_starred"]
    if type(number) is not int or not 0 < number < 10**9:
        return "number must be an issue number"
    if not isinstance(starred, bool):
        return "is_starred must be true or false"
    project = data.get("project")
    if project is not None and (
        not isinstance(project, str) or not SLUG.fullmatch(project)
    ):
        return "project must be a project's slug"
    return number, starred, project


def _settings_body(
    headers: Mapping[str, str],
    body: bytes,
    files: Defaults | None = None,
) -> tuple[str | None, dict[str, object]] | str:
    """The project asked (None: the machine's settings) and its settings
    (key → value, or null for the default), or why the body is refused: a
    choice not among its project's words (spec tracerworks-dev#123). Bounds
    are the state module's to check."""
    files = files or Defaults()
    projects = files.projects
    data = _json_body(headers, body, SETTINGS_BODY_MAX)
    if isinstance(data, _Refused):
        return data.reason
    if not isinstance(data, dict):
        return 'expected {"<setting>": <value> | null, ...}'
    project = data.pop("project", None)
    if not data:
        return 'expected {"<setting>": <value> | null, ...}'
    if project is not None:
        if not isinstance(project, str) or not SLUG.fullmatch(project):
            return "project must be a project's slug"
        if project not in projects:
            return texts.NO_SUCH_PROJECT.format(slug=project, slugs=", ".join(projects))
    tunables = state_file.TUNABLES if project is None else state_file.PROJECT_TUNABLES
    kinds = {t.key: t.kind for t in tunables}
    words = {} if project is None else files.choices.get(project, {})
    for key, value in data.items():
        if key not in kinds:
            if project is not None:
                return f"{key!r} is not a setting of a project"
            return f"{key!r} is not a setting of the dashboard"
        if value is None:
            continue
        if kinds[key] == "bool" and not isinstance(value, bool):
            return f"{key} must be true, false or null"
        if kinds[key] == "int" and type(value) is not int:
            return f"{key} must be a whole number or null"
        if kinds[key] in ("choice", "colour") and not isinstance(value, str):
            return f"{key} must be a name or null"
        if kinds[key] == "text" and not isinstance(value, str):
            return f"{key} must be a text or null"
        if kinds[key] == "list" and not (
            isinstance(value, list) and all(isinstance(v, str) for v in value)
        ):
            return f"{key} must be a list of strings or null"
        allowed = words.get(key)
        if allowed is not None and value not in allowed:
            return f"{key} must be one of {list(allowed)}, not {value!r}"
    return project, data


def _default(key: str, defaults: Mapping[str, object]) -> object:
    """A setting's default: the code's, or for an optional one the
    project file's (`defaults`)."""
    return defaults.get(key, state_file.default_of(key))


def _in_force(
    state: state_file.State, key: str, defaults: Mapping[str, object]
) -> object:
    value = state_file.value_of(state, key)
    return _default(key, defaults) if value is None else value


def settings_view(
    reading: state_file.InForce,
    files: Defaults | None = None,
    history: setting_history.History | None = None,
) -> dict[str, Any]:
    """What the Settings tab shows: per block — its label and phrase —, each
    setting's value in force, its default, its bounds, its phrase, when it
    takes effect, and whether the file sets it — the machine's, then each
    project's (spec tracerworks-dev#64); the lines the files hold that no
    control changes (`fixed`, in locked blocks); and the projects the file
    sets that the machine does not serve, set aside (spec
    tracerworks-dev#123). From the history (ticket #129): when each
    setting set here was last changed, and each scope's last change."""
    files = files or Defaults()
    history = history or setting_history.History()
    state, defaults = reading.state, files.machine
    return {
        "last_change": history.last.get(None),
        "projects": [
            _project_view(state, slug, own, files, history)
            for slug, own in files.projects.items()
        ],
        "ignored": list(reading.ignored),
        "blocks": _blocks(
            state_file.BLOCKS, files.machine_locked, (locked.MACHINE_FILE,)
        ),
        "settings": [
            {
                **_described(t),
                "value": _in_force(state, t.key, defaults),
                "default": _default(t.key, defaults),
                "set": t.key in state.written,
                "set_at": (
                    history.set_at.get((None, t.key))
                    if t.key in state.written
                    else None
                ),
            }
            for t in state_file.TUNABLES
        ]
        + [_fixed(row) for row in files.machine_locked],
    }


def _blocks(
    blocks: Sequence[tuple[str, str, str]],
    rows: Sequence[Locked],
    locked_blocks: Sequence[tuple[str, str, str]],
) -> list[dict[str, Any]]:
    """The blocks, in their order, then the locked ones that hold a line."""
    held = {row.block for row in rows}
    return [
        {"key": key, "label": label, "description": phrase, "locked": False}
        for key, label, phrase in blocks
    ] + [
        {"key": key, "label": label, "description": phrase, "locked": True}
        for key, label, phrase in locked_blocks
        if key in held
    ]


def _described(t: state_file.Tunable | state_file.ProjectTunable) -> dict[str, Any]:
    return {
        "key": t.key,
        "block": t.block,
        "label": t.label,
        "description": t.description,
        "kind": t.kind,
        "unit": t.unit,
        "minimum": t.minimum,
        "maximum": t.maximum,
        "holds": t.holds,
        "choices": list(t.choices) if isinstance(t, state_file.Tunable) else None,
        # a list (ticket #128): may it be empty; are its items patterns
        "empty_ok": getattr(t, "empty_ok", False),
        "patterns": getattr(t, "patterns", False),
    }


def _fixed(row: Locked) -> dict[str, Any]:
    """A locked line: its text, no default, no bounds, never set here."""
    return {
        "key": row.key,
        "block": row.block,
        "label": row.label,
        "description": "",
        "kind": "fixed",
        "unit": "",
        "minimum": None,
        "maximum": None,
        "holds": None,
        "choices": None,
        "empty_ok": False,
        "patterns": False,
        "value": row.value,
        "default": None,
        "set": False,
        "set_at": None,
    }


def _source(written: object, machine: object) -> str:
    if written is not None:
        return "state file"
    return "project file" if machine is None else "machine"


def _project_view(
    state: state_file.State,
    slug: str,
    own: Mapping[str, object],
    files: Defaults,
    history: setting_history.History,
) -> dict[str, Any]:
    """A project's settings: each one's value in force, its project file's
    (the default), and where the value in force comes from; then its
    identity and security, locked; its repository and its file's address."""
    rows = []
    words = files.choices.get(slug, {})
    repo = files.repos.get(slug)
    for t in state_file.PROJECT_TUNABLES:
        written = state_file.project_value(state, slug, t.key)
        # the machine's value a project without its own takes (spec
        # tracerworks-dev#123): its default here
        machine = state_file.machine_over(state, t)
        default = own.get(t.key) if machine is None else machine
        rows.append(
            {
                **_described(t),
                "choices": list(words[t.key]) if t.key in words else None,
                "value": default if written is None else written,
                "default": default,
                "set": written is not None,
                "set_at": (
                    history.set_at.get((repo, t.key))
                    if written is not None and repo is not None
                    else None
                ),
                "source": _source(written, machine),
                # what « Use the project file » gives back
                "default_source": "project file" if machine is None else "machine",
            }
        )
    fixed = files.locked.get(slug, ())
    return {
        "slug": slug,
        "repo": repo,
        "file": files.files.get(slug),
        "last_change": None if repo is None else history.last.get(repo),
        "blocks": _blocks(
            state_file.PROJECT_BLOCKS, fixed, (locked.PROJECT_FILE, locked.SECURITY)
        ),
        "settings": rows + [_fixed(row) for row in fixed],
    }


def project_changes(
    before: state_file.State,
    after: state_file.State,
    slug: str,
    asked: Mapping[str, object],
    own: Mapping[str, object],
) -> list[Change]:
    """Each project's setting changed (spec tracerworks-dev#64): its key, its
    old → new value in force; a value as it was is none."""
    changes = []
    for key in asked:
        was = state_file.project_value(before, slug, key)
        now = state_file.project_value(after, slug, key)
        if was == now:
            continue
        tunable = state_file.PROJECT_BY_KEY[key]
        under = state_file.machine_over(before, tunable)  # spec tracerworks-dev#123
        default_value = own.get(key) if under is None else under
        old = default_value if was is None else was
        new = default_value if now is None else now
        changes.append(Change(key, old, new, now is None))
    return changes


def machine_changes(
    before: state_file.State,
    after: state_file.State,
    asked: Mapping[str, object],
    defaults: Mapping[str, object] | None = None,
) -> list[Change]:
    """Each machine's setting changed: key, old → new value in force."""
    defaults = defaults or {}
    changes = []
    for key in asked:
        old, new = _in_force(before, key, defaults), _in_force(after, key, defaults)
        if old == new and (key in before.written) == (key in after.written):
            continue
        changes.append(Change(key, old, new, key not in after.written))
    return changes


def _line(what: str, change: Change) -> str:
    default = " (default)" if change.to_default else ""
    return f"setting {what}: {_said(change.before)} → {_said(change.after)}{default}"


def _said(value: object) -> str:
    """A value in the journal; a list by its count (ticket #128): a whole
    list of rules is no line of a journal."""
    if isinstance(value, bool):
        return "on" if value else "off"
    if value is None:
        return "none"
    if isinstance(value, tuple | list):
        return f"{len(value)} item" + ("" if len(value) == 1 else "s")
    return str(value)


def _side(starred: bool) -> str:
    """What was asked, in the journal: on or off (the outcome says the rest)."""
    return "on" if starred else "off"


def _login(authorization: str | None) -> str:
    """Who saved (ticket #129): the Basic header's login — the password was
    checked —, or « operator » when it names none."""
    scheme, _, token = (authorization or "").partition(" ")
    try:
        decoded = base64.b64decode(token.strip(), validate=True)
    except (binascii.Error, ValueError):
        return "operator"
    login = decoded.partition(b":")[0].decode("utf-8", "replace").strip()
    return login[:64] if scheme.lower() == "basic" and login else "operator"


def _password(authorization: str) -> bytes:
    """The password of a Basic header; b"" for anything else (never equal to
    a non-empty secret)."""
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "basic":
        return b""
    try:
        decoded = base64.b64decode(token.strip(), validate=True)
    except (binascii.Error, ValueError):
        return b""
    return decoded.partition(b":")[2]


def make_server(dashboard: Dashboard, host: str, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        server_version = "tracerworks"
        sys_version = ""

        def _answer(self) -> None:
            body = b""
            if self.command == "POST":
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = 0
                # never more than the limit and a byte: past it, refused
                body = self.rfile.read(max(0, min(length, BODY_MAX + 1)))
                if length > len(body):
                    self.close_connection = True  # the rest is left unread
            response = dashboard.handle(
                self.command,
                self.path,
                self.headers.get("Authorization"),
                dict(self.headers.items()),
                body,
            )
            self.send_response(response.status)
            for name, value in response.headers:
                self.send_header(name, value)
            if response.status != 304 and response.stream is None:
                self.send_header("Content-Length", str(len(response.body)))
            self.end_headers()
            if response.stream is not None:
                self._stream(response.stream)
            elif self.command != "HEAD":
                self.wfile.write(response.body)

        def _stream(self, chunks: Generator[bytes, None, None]) -> None:
            """Each chunk as it comes, until the client is gone; its place
            freed then (the generator closed)."""
            self.close_connection = True  # no length: the end is the close
            try:
                if self.command == "HEAD":
                    return
                for chunk in chunks:
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except OSError:
                pass  # the client gone: a page closed, a network lost
            finally:
                chunks.close()

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _answer
        do_OPTIONS = _answer

        def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
            # Refusals only: the journal would otherwise fill with refreshes.
            if str(code).isdigit() and int(code) >= 400:
                super().log_request(code, size)

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server
