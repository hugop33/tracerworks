"""Livré (#811): the merged pull requests and the deployments."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

from tests.tracerworks.fakes import FakeRunner, recorded_world
from tests.tracerworks.history_world import REPO
from tests.tracerworks.test_snapshot import github_world, snapshot
from tracerworks import store
from tracerworks.history import build_delivered


def at(stamp: str) -> int:
    return int(datetime.fromisoformat(stamp).timestamp())


def data(tmp_path: Path, **kw: Any) -> dict[str, Any]:
    return snapshot(github_world(recorded_world()), tmp_path, **kw)


def test_each_merged_pr_carries_its_own_state_in_prod(tmp_path: Path) -> None:
    """Spec tracerworks-dev#38: the history base's answer (`prod.py`), never
    its place in the list. #812 kept in prod by deploy #300; #790, not
    recorded yet, with a deployment of the base ended after its merge:
    unknown."""
    shipped = at("2026-09-26T06:10:00+00:00")
    with closing(store.connect(tmp_path / "history" / "factory.sqlite3")) as db:
        store.insert(db, "deployment", [{"project": REPO, "run_id": 300,
            "head_sha": "abc", "at": shipped, "url": "d"}])  # fmt: skip
        store.insert(db, "pull_merged", [{"project": REPO, "number": 812,
            "title": "PR 812", "branch": "b", "merged_at": shipped - 600,
            "url": "u", "prod_at": shipped, "prod_sha": "abc"}])  # fmt: skip
    delivered = data(tmp_path)["delivered"]
    assert {d["number"]: d.get("prod") for d in delivered} == {
        300: None,
        812: {"state": "prod", "at": shipped},
        790: {"state": "unknown", "at": None},
        302: None,
    }


def test_an_unreadable_base_leaves_each_merged_pr_unknown(tmp_path: Path) -> None:
    (tmp_path / "history" / "factory.sqlite3").mkdir(parents=True)
    delivered = data(tmp_path)["delivered"]
    assert {d["prod"]["state"] for d in delivered if d["kind"] == "pr"} == {"unknown"}


def test_delivered_is_merged_prs_and_deployments_most_recent_first(
    tmp_path: Path,
) -> None:
    delivered = data(tmp_path)["delivered"]
    assert [(d["kind"], d["number"]) for d in delivered] == [
        ("deploy", 300),
        ("pr", 812),
        ("pr", 790),
        ("deploy", 302),
    ]


def test_delivered_names_each_chantier_s_spec_from_its_branch(tmp_path: Path) -> None:
    """Spec tracerworks-dev#75 (ticket #79): Delivered reads in specs — the
    spec of the merged branch, its title from the base's `spec` table; a pull
    request of no chantier, none."""
    with closing(store.connect(tmp_path / "history" / "factory.sqlite3")) as db:
        store.insert(db, "spec", [{"project": REPO, "number": 620,
            "title": "Spec — Urgente", "created_at": 1}])  # fmt: skip
    pulls = {d["number"]: d for d in data(tmp_path)["delivered"] if d["kind"] == "pr"}
    assert (pulls[812]["spec"], pulls[812]["spec_title"]) == (620, "Spec — Urgente")
    assert (pulls[790]["spec"], pulls[790]["spec_title"]) == (None, None)


def test_a_spec_the_base_does_not_know_has_no_title_said(tmp_path: Path) -> None:
    """The page then falls back on the pull request's title."""
    pulls = {d["number"]: d for d in data(tmp_path)["delivered"] if d["kind"] == "pr"}
    assert (pulls[812]["spec"], pulls[812]["spec_title"]) == (620, None)


def test_a_waiting_spec_says_when_it_was_created(tmp_path: Path) -> None:
    [waiting] = data(tmp_path)["waiting"]["specs"]
    assert waiting["created_at"] == at("2026-09-26T01:00:00+00:00")


def test_merges_unreadable_leave_the_deployments_known(tmp_path: Path) -> None:
    fake = github_world(recorded_world())
    fake.answer(
        "gh", "pr", "list", "-R", REPO, "--state", "merged",
        prefix=True, returncode=1, stdout="HTTP 502",
    )  # fmt: skip
    delivered = snapshot(fake, tmp_path)["delivered"]
    assert [d["number"] for d in delivered] == [300, 302]


def test_merges_and_deployments_both_unreadable_are_unknown() -> None:
    fake = FakeRunner()
    fake.answer("gh", prefix=True, returncode=1, stdout="HTTP 502")
    assert build_delivered(fake, REPO, "deploy.yml", lambda branch: None) is None
