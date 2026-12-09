"""The changes pushed by `serve` (spec tracerworks-dev#117, slice 4).

The hub, pure: what a stream receives, never how it is kept. The watch on a
temporary `hooks` folder, its clock moved by hand.
"""

from __future__ import annotations

import json
from pathlib import Path

from tracerworks.events import (
    GAUGES,
    GAUGES_EVERY,
    KEEP_ALIVE,
    LOCAL,
    MAX_STREAMS,
    SNAPSHOT,
    TMUX_EVERY,
    Hub,
    Watch,
    frame,
)


def events(raw: bytes) -> list[tuple[str, object]]:
    """The events of a chunk, by channel, their data parsed."""
    said = []
    for block in raw.decode().split("\n\n"):
        if not block:
            continue
        lines = dict(line.split(": ", 1) for line in block.split("\n"))
        said.append((lines["event"], json.loads(lines["data"])))
    return said


def test_a_stream_starts_with_the_last_state_of_each_channel() -> None:
    hub = Hub()
    hub.publish(SNAPSHOT, json.dumps({"built_at": 1}))
    hub.publish(LOCAL, json.dumps({"workers": [1]}))
    hub.publish(LOCAL, json.dumps({"workers": [1, 2]}))
    stream = hub.open()
    assert stream is not None
    assert events(stream.pending()) == [
        (LOCAL, {"workers": [1, 2]}),
        (SNAPSHOT, {"built_at": 1}),
    ]
    assert stream.pending() == b""  # seen: nothing more


def test_a_slow_client_accumulates_nothing() -> None:
    """A thousand states published while it does not read: it gets the
    last, one frame per channel."""
    hub = Hub()
    stream = hub.open()
    assert stream is not None
    for n in range(1000):
        hub.publish(LOCAL, json.dumps({"n": n}))
    assert events(stream.pending()) == [(LOCAL, {"n": 999})]


def test_the_same_state_is_not_published_again_unless_forced() -> None:
    hub = Hub()
    stream = hub.open()
    assert stream is not None
    assert hub.publish(LOCAL, '{"read_at": 1}', key="same")
    stream.pending()
    assert not hub.publish(LOCAL, '{"read_at": 2}', key="same")
    assert stream.pending() == b""
    assert hub.publish(LOCAL, '{"read_at": 3}', key="same", force=True)
    assert events(stream.pending()) == [(LOCAL, {"read_at": 3})]


def test_past_the_limit_a_stream_is_refused_until_one_closes() -> None:
    hub = Hub()
    streams = [hub.open() for _ in range(MAX_STREAMS)]
    assert all(streams) and hub.watched()
    assert hub.open() is None
    first = streams[0]
    assert first is not None
    first.close()
    first.close()  # once only
    assert hub.open() is not None
    assert hub.open() is None


def test_the_stream_sent_is_the_state_then_a_heartbeat_and_closing_frees_it() -> None:
    hub = Hub(limit=1, heartbeat=0.01)
    hub.publish(SNAPSHOT, '{"built_at": 1}')
    stream = hub.open()
    assert stream is not None
    sent = stream.frames()
    assert next(sent) == frame(SNAPSHOT, '{"built_at": 1}')
    assert next(sent) == KEEP_ALIVE
    hub.publish(SNAPSHOT, '{"built_at": 2}')
    assert next(sent) == frame(SNAPSHOT, '{"built_at": 2}')
    assert hub.watched()  # still open
    sent.close()  # the client gone
    assert not hub.watched()


# --- the watch: the local reading published when what it reads moved -------------


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Readings:
    """The local reading: its workers as the test sets them, its clock and
    gauges moving at every read."""

    def __init__(self) -> None:
        self.count = 0
        self.workers = [12]

    def __call__(self) -> bytes:
        self.count += 1
        body = {"read_at": self.count, "took_ms": 3, "workers": self.workers}
        return json.dumps({**body, "machine": {"vps": {"cpu": self.count}}}).encode()


def watch_world(tmp_path: Path) -> tuple[Hub, Watch, Readings, Clock, Path]:
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    journal = hooks / "12.jsonl"
    journal.write_text('{"event": "Stop"}\n')
    hub, readings, clock = Hub(), Readings(), Clock()
    return hub, Watch(hub, lambda: [hooks], readings, clock), readings, clock, journal


def test_nobody_watching_nothing_is_read(tmp_path: Path) -> None:
    _, watch, readings, clock, _ = watch_world(tmp_path)
    for _ in range(10):
        watch.step()
        clock.now += 1
    assert readings.count == 0


def test_a_hook_line_publishes_the_local_reading_once(tmp_path: Path) -> None:
    hub, watch, readings, clock, journal = watch_world(tmp_path)
    stream = hub.open()
    assert stream is not None
    watch.step()  # the first look: read, published, the gauges with it
    assert [c for c, _ in events(stream.pending())] == [GAUGES, LOCAL]
    clock.now += 1
    watch.step()  # nothing moved, under TMUX_EVERY: not read
    assert readings.count == 1
    with journal.open("a") as out:
        out.write('{"event": "UserPromptSubmit"}\n')
    readings.workers = [12, 24]
    clock.now += 1
    watch.step()
    assert readings.count == 2
    assert events(stream.pending()) == [
        (LOCAL, {"read_at": 2, "took_ms": 3, "workers": [12, 24], "machine": {}}),
    ]  # the gauges apart: their own pace
    clock.now += 1
    watch.step()
    assert stream.pending() == b"", "published once"


def test_tmux_is_read_every_five_seconds_its_gauges_said_every_twenty(
    tmp_path: Path,
) -> None:
    """Nothing moved: read every TMUX_EVERY for what no file says; the
    gauges alone changed, published every GAUGES_EVERY only."""
    hub, watch, readings, clock, _ = watch_world(tmp_path)
    stream = hub.open()
    assert stream is not None
    watch.step()
    stream.pending()
    published = []
    for _ in range(int(GAUGES_EVERY)):
        clock.now += 1
        watch.step()
        published += events(stream.pending())
    assert readings.count == 1 + GAUGES_EVERY // TMUX_EVERY
    # at GAUGES_EVERY, the gauges alone: the local reading did not change
    assert published == [(GAUGES, {"read_at": 5, "vps": {"cpu": 5}})]


def test_a_reading_that_fails_is_said_on_the_stream(tmp_path: Path) -> None:
    hub, _, _, clock, _ = watch_world(tmp_path)

    def broken() -> bytes:
        raise RuntimeError("tmux gone")

    watch = Watch(hub, lambda: [tmp_path / "hooks"], broken, clock)
    stream = hub.open()
    assert stream is not None
    watch.step()
    assert events(stream.pending()) == [(LOCAL, {"failed": "tmux gone"})]


def test_a_reading_that_is_not_json_is_said_and_the_watch_goes_on(
    tmp_path: Path,
) -> None:
    hub, _, readings, clock, _ = watch_world(tmp_path)
    answers = iter([b"<html>proxy error</html>"])

    def read() -> bytes:
        return next(answers, None) or readings()

    watch = Watch(hub, lambda: [tmp_path / "hooks"], read, clock)
    stream = hub.open()
    assert stream is not None
    watch.step()
    [(channel, said)] = events(stream.pending())
    assert channel == LOCAL and isinstance(said, dict) and "failed" in said
    clock.now += TMUX_EVERY
    watch.step()  # read again at its pace: the failure was not a reading
    assert [c for c, _ in events(stream.pending())] == [GAUGES, LOCAL]


def test_a_stream_opened_after_nobody_watched_never_starts_on_an_old_reading(
    tmp_path: Path,
) -> None:
    hub, watch, readings, clock, _ = watch_world(tmp_path)
    hub.publish(SNAPSHOT, '{"built_at": 1}')
    first = hub.open()
    assert first is not None
    watch.step()
    first.close()
    clock.now += 3600
    watch.step()  # nobody: what was read is forgotten
    later = hub.open()
    assert later is not None
    assert [c for c, _ in events(later.pending())] == [SNAPSHOT]
    watch.step()  # read at once for the new stream
    assert [c for c, _ in events(later.pending())] == [GAUGES, LOCAL]
    assert readings.count == 2
