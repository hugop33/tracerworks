"""The settings changed in the Settings tab, in the history base (spec
tracerworks-dev#123, ticket #129): a line per change, and what the tab
reads back — when each setting was set, each scope's last change."""

from __future__ import annotations

from contextlib import closing
from pathlib import Path

from tracerworks import store
from tracerworks.setting_history import Change, read, record


def test_each_change_is_a_line_its_values_in_json(tmp_path: Path) -> None:
    with closing(store.connect(tmp_path / "factory.sqlite3")) as db:
        record(
            db,
            at=100,
            who="sam",
            project="owner/shop",
            changes=[
                Change("workers.primer_rules", ("a", "b"), ("é : « #1 »",), False),
                Change("merge_queue.reuse", True, False, False),
                Change("workers.in_flight", 2, None, True),
            ],
        )
        rows = db.execute(
            "SELECT at, who, project, key, before, after, to_default"
            " FROM setting_change ORDER BY id"
        ).fetchall()
    assert rows == [
        (
            100,
            "sam",
            "owner/shop",
            "workers.primer_rules",
            '["a", "b"]',
            '["é : « #1 »"]',
            0,
        ),
        (100, "sam", "owner/shop", "merge_queue.reuse", "true", "false", 0),
        (100, "sam", "owner/shop", "workers.in_flight", "2", "null", 1),
    ]


def test_the_tab_reads_when_each_setting_was_set_and_each_scope_s_last_change(
    tmp_path: Path,
) -> None:
    with closing(store.connect(tmp_path / "factory.sqlite3")) as db:
        record(db, 100, "sam", None, [Change("max_workers", 2, 1, False)])
        record(
            db, 200, "sam", "owner/shop", [Change("chains.early_start", 1, 0, False)]
        )
        record(db, 300, "sam", None, [Change("max_workers", 1, 3, False)])
        record(db, 400, "sam", "owner/shop", [Change("chains.early_start", 0, 1, True)])
        history = read(db)
    assert history.set_at == {
        (None, "max_workers"): 300,
        ("owner/shop", "chains.early_start"): 400,
    }
    assert history.last == {None: 300, "owner/shop": 400}


def test_nothing_recorded_is_nothing_read(tmp_path: Path) -> None:
    with closing(store.connect(tmp_path / "factory.sqlite3")) as db:
        record(db, 100, "sam", None, [])
        history = read(db)
    assert (history.set_at, history.last) == ({}, {})
