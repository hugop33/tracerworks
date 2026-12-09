"""The history of a machine of several projects (spec tracerworks-dev#3,
ticket #8): one base for the machine, each row of a project carrying it —
its backfill and its workers' OOM kills too —, and a second base of before
merged into it, each row once.
"""

from __future__ import annotations

import io
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from tests.tracerworks.fakes import FakeRunner, recorded_machine
from tracerworks import store
from tracerworks.cli import EXIT_OK, EXIT_REFUSED, Env, run
from tracerworks.recorder import Recorder
from tracerworks.settings import Settings

NOW = 1_790_413_600.0


def rows(path: Path, sql: str) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(path)) as db:
        return db.execute(sql).fetchall()


# --- the backfill: each project's, the machine's journal once ----------------------


def failing(fake: FakeRunner) -> FakeRunner:
    for program in ("gh", "git", "journalctl"):
        fake.answer(program, prefix=True, returncode=1)
    return fake


def recorder(project: Settings, *, machine: bool, tmp_path: Path) -> Recorder:
    served = recorded_machine(tmp_path)
    return Recorder(
        project,
        failing(FakeRunner()),
        lambda: NOW,
        err=io.StringIO(),
        scopes=served.scopes,
        machine=machine,
        repos={p.slug: p.github_repo for p in served.projects},
    )


def test_each_project_backfills_its_own_and_the_machine_its_journal(
    tmp_path: Path,
) -> None:
    owner, other = recorded_machine(tmp_path).projects
    journal = tmp_path / "vps-health.log"
    journal.write_text("")
    owner, other = (replace(p, health_log=journal) for p in (owner, other))
    with closing(store.connect(owner.history_db)) as db:
        for name in ("ci", "pull_merged", "chantier", "health_log"):
            store.insert(
                db,
                "backfill",
                [{"project": "owner/repo", "name": name, "done_at": 1, "rows": 0}],
            )
    # owner's done already; other's never read as done for it
    tried = recorder(other, machine=False, tmp_path=tmp_path).backfill()
    assert set(tried) == {"ci", "pull_merged", "chantier"}
    assert recorder(owner, machine=True, tmp_path=tmp_path).backfill() == {}


def test_an_oom_kill_in_a_worker_s_scope_is_its_project_s(tmp_path: Path) -> None:
    owner, _ = recorded_machine(tmp_path).projects
    one = recorder(owner, machine=True, tmp_path=tmp_path)
    fake = FakeRunner()
    fake.answer(
        "journalctl", prefix=True,
        stdout="1790413500.1 vps systemd[1]: other-worker-12-1793300100.scope:"
        " The kernel OOM killer killed some processes in this unit.\n"
        "1790413501.1 vps systemd[1]: actions-runner-vps-1.service:"
        " Failed with result 'oom-kill'.\n",
    )  # fmt: skip
    one._runner = fake
    with closing(store.connect(owner.history_db)) as db:
        assert one._oom(db, NOW) == 2
    assert rows(owner.history_db, "SELECT unit, project FROM oom_kill ORDER BY at") == [
        ("other-worker-12-1793300100.scope", "other/repo"),
        ("actions-runner-vps-1.service", None),
    ]


# --- a second base merged into the machine's ---------------------------------------


def two_bases(tmp_path: Path) -> tuple[Path, Path]:
    """The machine's base (owner's instance of before) and other's."""
    machine, second = tmp_path / "machine.sqlite3", tmp_path / "other.sqlite3"
    for path, project, at in ((machine, "owner/repo", 10), (second, "other/repo", 20)):
        with closing(store.connect(path)) as db:
            store.insert(
                db, "entry", [{"project": project, "spec": 12, "entered_at": at}]
            )
            store.insert(
                db,
                "chantier_state",
                [{"project": project, "spec": 12, "at": at, "phase": "queued",
                  "cause": "test"}],
            )  # fmt: skip
            store.insert(
                db,
                "vps_sample",
                [{"at": at, "source": "live", "memory_available_mb": 4000}],
            )
    return machine, second


def test_a_second_base_is_merged_each_row_once(tmp_path: Path) -> None:
    machine, second = two_bases(tmp_path)
    with closing(store.connect(machine)) as db:
        added = store.merge(second, db)
        assert (added["entry"], added["chantier_state"]) == (1, 1)
        assert "vps_sample" not in added, "the machine's readings: its own"
        assert sum(store.merge(second, db).values()) == 0, (
            "merged twice: nothing doubles"
        )
    assert rows(machine, "SELECT project, spec FROM entry ORDER BY 1") == [
        ("other/repo", 12),
        ("owner/repo", 12),
    ]
    assert rows(machine, "SELECT id, project FROM chantier_state ORDER BY id") == [
        (1, "owner/repo"),
        (2, "other/repo"),
    ]  # a new number, never another's
    assert rows(second, "SELECT count(*) FROM entry") == [(1,)]  # never written


def test_db_merge_says_what_it_merged_and_refuses_the_base_itself(
    tmp_path: Path,
) -> None:
    machine, second = two_bases(tmp_path)
    served = recorded_machine(tmp_path)
    served = replace(
        served, projects=tuple(replace(p, history_db=machine) for p in served.projects)
    )
    out, err = io.StringIO(), io.StringIO()
    env = Env(served.shared, machine=served, out=out, err=err)
    assert run(env, ["db-merge", str(second)]) == EXIT_OK, err.getvalue()
    assert "2 new rows (chantier_state 1, entry 1)" in out.getvalue()
    assert run(env, ["db-merge", str(second)]) == EXIT_OK
    assert "nothing new" in out.getvalue()
    assert run(env, ["db-merge", str(machine)]) == EXIT_REFUSED
    assert "is this machine's base itself" in err.getvalue()
    assert run(env, ["db-merge", str(tmp_path / "absent.sqlite3")]) == EXIT_REFUSED
