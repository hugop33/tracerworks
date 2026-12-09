"""What the Settings tab shows without a control (spec tracerworks-dev#123).

Behaviour is a setting; identity and security are not. What describes a
project — its repository, its branch, its labels, its runners — and what a
worker may never do — the tools it is denied, whose word is an order, what
the phone may run, what a worktree installs — stay in its project file,
changed by a pull request and reviewed like code. The machine's own — its
dashboard, its relauncher, its workers' slice, its state file — stay in its
machine file, changed on the machine.

The tab shows them locked: read from the files at each request, as the
settings' defaults are, each a line of text; never sent back, never written
(a `POST /settings` naming one is refused like any key it does not know).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tracerworks.settings import Settings

#: A project's locked blocks, then the machine's: (key, label, phrase).
PROJECT_FILE = (
    "project_file",
    "Project file",
    "What describes the project: in tracerworks.toml, changed by a pull request.",
)
SECURITY = (
    "security",
    "Security",
    "What a worker may never do: by a pull request only, never from here.",
)
MACHINE_FILE = (
    "machine_file",
    "Set in machine.toml",
    "The machine itself: changed on the machine, then serve restarted.",
)
NONE = "none"


@dataclass(frozen=True)
class Locked:
    """One line of a locked block: its key in the file (`[section] key`
    written `section.key`), its block, its label, its value as text."""

    key: str
    block: str
    label: str
    value: str


def project_rows(settings: Settings) -> tuple[Locked, ...]:
    """A project's identity and security, as its project file says them."""
    file, security = PROJECT_FILE[0], SECURITY[0]
    labels = (
        settings.ready_label,
        settings.launch_label,
        settings.priority_label,
        settings.star_label,
        settings.progress_label,
        settings.human_label,
    )
    installs = [install.run for install in settings.installs]
    return (
        Locked("github.repo", file, "Repository", settings.github_repo),
        Locked(
            "git.base_branch",
            file,
            "Base branch",
            f"{settings.remote}/{settings.base_branch}",
        ),
        Locked("workers.tmux_session", file, "tmux session", settings.tmux_session),
        Locked("github.labels", file, "Labels", " · ".join(labels)),
        Locked("github.runner", file, "Runners", settings.runner_name or NONE),
        Locked(
            "github.deploy_workflow",
            file,
            "Deployment",
            settings.deploy_workflow or NONE,
        ),
        Locked(
            "workers.disallowed_tools",
            security,
            "Tools a worker may not use",
            _rules(len(settings.disallowed_tools)),
        ),
        Locked(
            "github.operator_login",
            security,
            "Who gives orders",
            ", ".join(settings.trusted_logins),
        ),
        Locked(
            "mcp.workflows",
            security,
            "Workflows the phone may run",
            " · ".join(settings.mcp_workflows) or NONE,
        ),
        Locked(
            "workers.installs",
            security,
            "Installs run in a worktree",
            " · ".join(installs) or NONE,
        ),
    )


def machine_rows(settings: Settings) -> tuple[Locked, ...]:
    """The machine's own, as its machine file says them."""
    block = MACHINE_FILE[0]
    return (
        Locked(
            "serve",
            block,
            "The dashboard",
            f"{settings.serve_host}:{settings.serve_port} · {settings.serve_service}",
        ),
        Locked(
            "paths.relauncher_timer", block, "Relauncher", settings.relauncher_timer
        ),
        Locked(
            "workers.systemd_slice",
            block,
            "Workers' slice",
            settings.worker_slice or NONE,
        ),
        Locked("paths.state_file", block, "State file", _home(settings.state_file)),
    )


def file_url(settings: Settings) -> str:
    """The project file in its repository, on its base branch."""
    return (
        f"https://github.com/{settings.github_repo}/blob/"
        f"{settings.base_branch}/{settings.config_in_repo}"
    )


def _rules(count: int) -> str:
    return "1 rule" if count == 1 else f"{count} rules"


def _home(path: Path) -> str:
    """`path` with the home folder written `~`."""
    try:
        return f"~/{path.relative_to(Path.home())}"
    except ValueError:
        return str(path)
