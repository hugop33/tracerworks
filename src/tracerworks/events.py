"""The changes pushed by `serve` (spec tracerworks-dev#117, slice 4): SSE.

`GET /events`, which the web app opens (spec tracerworks-dev#130: a worker
changing state shows in Factory within the second, the `Watch`'s beat).
Three channels:

- `snapshot`: a new snapshot is ready — its `built_at` and its tag (asked
  for with `If-None-Match`, a 304 if held already);
- `local`: the local reading, its gauges aside, published only when it
  changed — its `read_at` and `took_ms` not counted. A reading that failed
  is said there too: `{"failed": "<why>"}`;
- `gauges`: the machine's gauges (memory, CPU, disk, quotas), which move
  every second, at their own pace — every `GAUGES_EVERY`:
  `{"read_at": <server time>, "vps": {...}}`.

The `Hub` keeps a version and the last state per channel, no queue: a slow
client jumps to the latest, nothing grows. At most `MAX_STREAMS` streams;
past it, refused (503). Each stream starts with the current state of every
channel: a reconnection re-asks for what is on screen, no `Last-Event-ID`.

The `Watch` looks every second, while a stream is open, at what the local
reading reads — the hooks' journals, the state file, the relauncher's
journal, the history base and its `-wal` (the parked workers live there) —
by fingerprint (mtime, size), never inotify; tmux has none: read every
`TMUX_EVERY`. Nobody watching, it reads nothing.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Generator, Iterable
from pathlib import Path
from typing import Any

HEARTBEAT = 20.0  # `: keep-alive`, for the proxies and to find a dead client
MAX_STREAMS = 6
TMUX_EVERY = 5.0  # what no file says (a window opened, a pane's screen)
GAUGES_EVERY = 20.0
#: What changes at every reading without anything happening.
CLOCK_FIELDS = ("read_at", "took_ms")
GAUGE_FIELDS = ("vps",)
SNAPSHOT = "snapshot"
LOCAL = "local"
GAUGES = "gauges"

Fingerprint = tuple[tuple[str, int, int], ...]


def frame(channel: str, data: str) -> bytes:
    """One event; `data` is one line of JSON (json.dumps escapes newlines)."""
    return f"event: {channel}\ndata: {data}\n\n".encode()


KEEP_ALIVE = b": keep-alive\n\n"


class Hub:
    def __init__(self, limit: int = MAX_STREAMS, heartbeat: float = HEARTBEAT) -> None:
        self._limit = limit
        self._heartbeat = heartbeat
        self._changed = threading.Condition()
        # by channel: its version, its last state, what it is compared by
        self._last: dict[str, tuple[int, str, str]] = {}
        self._version = 0
        self._open = 0

    def publish(
        self, channel: str, data: str, key: str | None = None, force: bool = False
    ) -> bool:
        """`data` for `channel`, unless the last one had the same `key`
        (`data` itself by default) — `force`: sent all the same. True when
        published."""
        key = data if key is None else key
        with self._changed:
            last = self._last.get(channel)
            if last is not None and last[2] == key and not force:
                return False
            self._version += 1
            self._last[channel] = (self._version, data, key)
            self._changed.notify_all()
        return True

    def forget(self, *channels: str) -> None:
        """States that would be stale for the next stream: dropped, until
        published again."""
        with self._changed:
            for channel in channels:
                self._last.pop(channel, None)

    def watched(self) -> bool:
        """A stream is open: someone watches."""
        with self._changed:
            return self._open > 0

    def open(self) -> Stream | None:
        """A new stream; None past `MAX_STREAMS`."""
        with self._changed:
            if self._open >= self._limit:
                return None
            self._open += 1
        return Stream(self)

    def _close(self) -> None:
        with self._changed:
            self._open -= 1

    def _newer(self, seen: dict[str, int]) -> list[tuple[str, int, str]]:
        """Called under the condition."""
        return [
            (channel, version, data)
            for channel, (version, data, _) in sorted(self._last.items())
            if version > seen.get(channel, 0)
        ]


class Stream:
    """One page's stream: what it has seen of each channel, nothing queued.
    The hub's own part — it shares the hub's condition and state."""

    def __init__(self, hub: Hub) -> None:
        self._hub = hub
        self._seen: dict[str, int] = {}
        self._closed = False

    def pending(self) -> bytes:
        """Each channel's last state this stream has not seen — one frame a
        channel at most, however many states were published meanwhile."""
        with self._hub._changed:
            newer = self._hub._newer(self._seen)
            for channel, version, _ in newer:
                self._seen[channel] = version
        return b"".join(frame(channel, data) for channel, _, data in newer)

    def wait(self, timeout: float) -> bool:
        """Until a channel has news for this stream, `timeout` at most."""
        with self._hub._changed:
            return self._hub._changed.wait_for(
                lambda: bool(self._hub._newer(self._seen)), timeout
            )

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._hub._close()

    def frames(self) -> Generator[bytes, None, None]:
        """The stream as sent: the current state, then each change, a
        `: keep-alive` after `heartbeat` of silence. Closed (the client
        gone, its generator closed), its place is freed."""
        try:
            while True:
                ready = self.pending()
                if ready:
                    yield ready
                elif not self.wait(self._hub._heartbeat):
                    yield KEEP_ALIVE
        finally:
            self.close()


def fingerprint(paths: Iterable[Path]) -> Fingerprint:
    """Each file there is, by its mtime and size; a folder, each of its files."""
    seen = []
    for path in paths:
        try:
            files = sorted(path.iterdir()) if path.is_dir() else [path]
        except OSError:
            continue  # gone meanwhile
        for one in files:
            try:
                st = one.stat()
            except OSError:
                continue  # gone, or not there yet
            seen.append((str(one), st.st_mtime_ns, st.st_size))
    return tuple(seen)


def split_gauges(reading: dict[str, Any]) -> tuple[dict[str, Any], object]:
    """The local reading without its gauges (at its top, or in its
    `machine` on a machine of several projects), and its gauges."""
    local = {k: v for k, v in reading.items() if k not in GAUGE_FIELDS}
    gauges = reading.get("vps")
    machine = local.get("machine")
    if isinstance(machine, dict):
        gauges = machine.get("vps", gauges)
        local["machine"] = {k: v for k, v in machine.items() if k not in GAUGE_FIELDS}
    return local, gauges


def local_key(local: dict[str, Any]) -> str:
    """What a local reading is compared by: not its clock."""
    shown = {k: v for k, v in local.items() if k not in CLOCK_FIELDS}
    return json.dumps(shown, sort_keys=True, ensure_ascii=False)


class Watch:
    """One look a second (`step`) while a stream is open: the local reading
    read again when a file it reads changed, or every `TMUX_EVERY`;
    published when it differs; its gauges every `GAUGES_EVERY`.

    `read` hands back the SAME bytes while its floor holds (`LocalReading`
    serves its last answer for `LOCAL_EVERY`): a file moved but the same
    object back, nothing was read yet — tried again next second."""

    def __init__(
        self,
        hub: Hub,
        paths: Callable[[], Iterable[Path]],
        read: Callable[[], bytes],
        clock: Callable[[], float],
    ) -> None:
        self._hub = hub
        self._paths = paths
        self._read = read
        self._clock = clock
        self._seen: Fingerprint | None = None
        self._body: bytes | None = None
        self._read_at: float | None = None
        self._published_at: float | None = None

    def step(self) -> None:
        if not self._hub.watched():
            if self._seen is not None or self._published_at is not None:
                # nobody: nothing read — the next stream never starts on a
                # reading of hours ago, a fresh one follows within a second
                self._hub.forget(LOCAL, GAUGES)
            self._seen, self._published_at, self._read_at = None, None, None
            return
        now = self._clock()
        seen = fingerprint(self._paths())
        moved = seen != self._seen
        if not moved and self._read_at is not None and now - self._read_at < TMUX_EVERY:
            return
        try:
            body = self._read()
            if moved and body is self._body:
                return  # the reading's floor served the last one: tried next second
            local, gauges = split_gauges(json.loads(body))
        except Exception as exc:  # said on the stream, never hidden; tried again
            self._seen, self._body, self._read_at = seen, None, now
            failed = {"failed": str(exc) or type(exc).__name__}
            self._hub.publish(LOCAL, json.dumps(failed, ensure_ascii=False))
            return
        self._seen, self._body, self._read_at = seen, body, now
        said = json.dumps(local, ensure_ascii=False)
        self._hub.publish(LOCAL, said, local_key(local))
        if self._published_at is None or now - self._published_at >= GAUGES_EVERY:
            reading = {"read_at": local.get("read_at"), "vps": gauges}
            self._hub.publish(
                GAUGES, json.dumps(reading, ensure_ascii=False), force=True
            )
            self._published_at = now

    def keep_watching(self, stop: threading.Event, every: float = 1.0) -> None:
        while not stop.wait(every):
            self.step()
