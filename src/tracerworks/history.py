"""Livré: the merged pull requests and the deployments (#811)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from tracerworks.control import epoch, guarded, read_json, workflow_runs
from tracerworks.process import Runner

DELIVERED_LIMIT = 100  # deployment runs listed (skipped ones included: one per push)
MERGED_LIMIT = 100  # merged pull requests listed


def _merged(
    runner: Runner, repo: str, spec_of_branch: Callable[[str], int | None]
) -> list[dict[str, Any]] | None:
    """The merged pull requests, each with the chantier its branch names
    (spec tracerworks-dev#75, ticket #79: Delivered reads in specs); None:
    a pull request of no chantier."""
    payload = read_json(
        runner,
        [
            "gh", "pr", "list", "-R", repo, "--state", "merged",
            "--limit", str(MERGED_LIMIT), "--json",
            "number,title,mergedAt,url,headRefName",
        ],
    )  # fmt: skip
    if not isinstance(payload, list):
        return None
    return [
        merged_item(
            p, epoch(p.get("mergedAt")), str(p.get("headRefName") or ""), spec_of_branch
        )
        for p in payload
    ]


def merged_item(
    pull: Mapping[str, Any],
    at: int | None,
    branch: str,
    spec_of_branch: Callable[[str], int | None],
) -> dict[str, Any]:
    """A merged pull request as Delivered shows it — GitHub's list of merges,
    or the merge queue's exit before it (spec tracerworks-dev#88)."""
    return {
        "kind": "pr",
        "number": int(pull["number"]),
        "title": str(pull.get("title") or ""),
        "url": str(pull.get("url") or ""),
        "at": at,
        "spec": spec_of_branch(branch),
    }


def _deploy_item(run: dict[str, Any]) -> dict[str, Any]:
    return {
        "kind": "deploy",
        "number": int(run["id"]),
        "title": str(run.get("display_title") or run.get("name") or ""),
        "workflow": str(run.get("name") or ""),
        "url": str(run.get("html_url") or ""),
        "at": epoch(run.get("updated_at")),
    }


def build_delivered(
    runner: Runner,
    repo: str,
    deploy_workflow: str | None,
    spec_of_branch: Callable[[str], int | None],
) -> list[dict[str, Any]] | None:
    """Livré, most recent first; None when neither the merges nor the
    deployments could be read. `spec_of_branch`: the chantier a merged branch
    names."""
    merged = guarded(lambda: _merged(runner, repo, spec_of_branch))
    # no workflow (spec tracerworks-dev#38): the tool's installation, or no
    # prod — none listed here
    deploys = (
        workflow_runs(
            runner,
            f"repos/{repo}/actions/workflows/{deploy_workflow}/runs"
            f"?per_page={DELIVERED_LIMIT}",
        )
        if deploy_workflow
        else []
    )
    deployed = (
        None
        if deploys is None
        else guarded(
            lambda: [
                _deploy_item(r) for r in deploys if r.get("conclusion") == "success"
            ]
        )
    )
    if merged is None and deployed is None:
        return None
    return sorted([*(merged or []), *(deployed or [])], key=lambda d: -(d["at"] or 0))
