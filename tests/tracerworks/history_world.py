"""The merges and the deployments around the recorded world, for Livré (#811).

PR #812 merged (the chantier #620's branch; #790's is no chantier's),
deploys #300 and #302. Deploy run #301 failed: not a delivery.
"""

from __future__ import annotations

import json
from typing import Any

from tests.tracerworks.fakes import FakeRunner

REPO = "owner/repo"
MERGED_FIELDS = "number,title,mergedAt,url,headRefName"


def merged(n: int, at: str, branch: str = "") -> dict[str, Any]:
    return {
        "number": n,
        "title": f"PR {n}",
        "mergedAt": at,
        "url": f"https://github.com/{REPO}/pull/{n}",
        "headRefName": branch,
    }


def deploy(run_id: int, conclusion: str, at: str) -> dict[str, Any]:
    return {
        "id": run_id,
        "name": "Deploy",
        "display_title": "Deploy",
        "conclusion": conclusion,
        "updated_at": at,
        "html_url": f"https://github.com/{REPO}/actions/runs/{run_id}",
        "head_branch": "main",
        "pull_requests": [],
    }


def history_world(fake: FakeRunner) -> FakeRunner:
    fake.answer(
        "gh",
        "pr",
        "list",
        "-R",
        REPO,
        "--state",
        "merged",
        "--limit",
        "100",
        "--json",
        MERGED_FIELDS,
        stdout=json.dumps(
            [
                merged(812, "2026-09-26T06:00:00Z", "agent/620-urgente"),
                merged(790, "2026-09-23T10:00:00Z", "fix-typo"),
            ]
        ),
    )
    fake.answer(
        "gh",
        "api",
        f"repos/{REPO}/actions/workflows/deploy.yml/runs?per_page=100",
        stdout=json.dumps(
            {
                "workflow_runs": [
                    deploy(300, "success", "2026-09-26T06:10:00Z"),
                    deploy(301, "failure", "2026-09-26T05:00:00Z"),
                    deploy(302, "success", "2026-09-22T10:00:00Z"),
                ]
            }
        ),
    )
    return fake
