"""The welcome pull request of `project add` (spec tracerworks-dev#9, ticket
#11): the session guard, its rulebook and hook, the skills, the project
file, a CLAUDE.md block, a CI template when there is none — what the
repository had completed, never replaced. And Claude Code's trust, given to
the main clone.

Judged on GitHub's side: the branch's files, the pull request opened.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.tracerworks.project_world import TOOL_FILES, World, git, make_world
from tracerworks.cli import EXIT_OK, EXIT_REFUSED
from tracerworks.process import Result
from tracerworks.welcome import BRANCH, KIT

CI = "on:\n  pull_request:\njobs: {}\n"
GUARD = {
    name: TOOL_FILES[f"tools/session_guard/{name}"]
    for name in ("__init__.py", "__main__.py")
}


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return make_world(tmp_path, monkeypatch)


def kit(name: str) -> str:
    return (KIT / name).read_text(encoding="utf-8")


def project_file(world: World) -> str:
    path = world.machine_file.parent / "projects" / "shop" / "tracerworks.toml"
    return path.read_text(encoding="utf-8")


def test_a_blank_repository_gets_everything_in_one_ready_pull_request(
    world: World,
) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})

    code, _, err = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK, err
    [pull] = world.pulls
    assert (pull["repo"], pull["base"], pull["head"]) == ("owner/shop", "main", BRANCH)
    assert pull["draft"] == "False"
    files = world.branch_files("owner/shop", BRANCH)
    assert files == {
        "README.md": "hello\n",
        ".github/workflows/ci.yml": CI,
        "tools/session_guard/__init__.py": GUARD["__init__.py"],
        "tools/session_guard/__main__.py": GUARD["__main__.py"],
        ".claude/session_guard.json": TOOL_FILES[".claude/session_guard.json"],
        ".claude/settings.json": json.dumps(json.loads(kit("claude-settings.json")),
                                            indent=2, ensure_ascii=False) + "\n",
        ".claude/skills/GUIDE.md": "the skills' guide\n",
        ".claude/skills/tdd/SKILL.md": "tdd\n",
        ".claude/skills/implement/SKILL.md": "implement\n",
        ".claude/skills/implement/notes/more.md": "more\n",
        "tracerworks.toml": project_file(world),
        "CLAUDE.md": kit("CLAUDE.md"),
    }  # fmt: skip
    assert pull["body"].splitlines()[2:] == [
        "- `tools/session_guard/`: added",
        "- `.claude/session_guard.json`: added",
        "- `.claude/settings.json`: added",
        "- `.claude/skills/GUIDE.md`: added",
        "- `.claude/skills/implement/`: added",
        "- `.claude/skills/tdd/`: added",
        "- `tracerworks.toml`: added",
        "- `CLAUDE.md`: added",
    ]
    # neither label nor auto-merge; the main clone untouched, no worktree left
    assert world.fake.ran("gh", "pr", "merge") == []
    assert world.fake.ran("gh", "pr", "edit") == []
    clone = world.dev / "shop"
    assert git(clone, "status", "--porcelain") == ""
    assert len(git(clone, "worktree", "list").splitlines()) == 1


def test_what_the_repository_has_is_completed_never_replaced(world: World) -> None:
    claude_md = "# Shop\n\nOur own rules.\n"
    settings: dict[str, Any] = {
        "permissions": {"allow": ["Bash(npm test)"]},
        "hooks": {
            "PreToolUse": [
                {"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]}
            ],
            "Stop": [{"hooks": [{"type": "command", "command": "bell"}]}],
        },
    }
    world.github(
        "owner/shop",
        {
            ".github/workflows/ci.yml": CI,
            "CLAUDE.md": claude_md,
            ".claude/settings.json": json.dumps(settings),
            ".claude/session_guard.json": '{"theirs": true}\n',
            ".claude/skills/tdd/SKILL.md": "their tdd\n",
        },
    )

    code, _, err = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK, err
    files = world.branch_files("owner/shop", BRANCH)
    # CLAUDE.md: theirs first, word for word, the block after
    assert files["CLAUDE.md"].startswith(claude_md.rstrip("\n") + "\n\n")
    assert files["CLAUDE.md"].endswith(kit("CLAUDE.md"))
    # settings: every key and hook of theirs, the guard's hook added
    merged = json.loads(files[".claude/settings.json"])
    assert merged["permissions"] == settings["permissions"]
    assert merged["hooks"]["Stop"] == settings["hooks"]["Stop"]
    hook = json.loads(kit("claude-settings.json"))["hooks"]["PreToolUse"][0]
    assert merged["hooks"]["PreToolUse"] == [
        settings["hooks"]["PreToolUse"][0],
        hook,
    ]
    # their rulebook and skill kept; the skills they lack added
    assert files[".claude/session_guard.json"] == '{"theirs": true}\n'
    assert files[".claude/skills/tdd/SKILL.md"] == "their tdd\n"
    assert files[".claude/skills/implement/SKILL.md"] == "implement\n"
    body = world.pulls[0]["body"]
    assert (
        "- `.claude/settings.json`: the session guard's hook added, every other"
        " setting kept"
    ) in body
    assert "- `CLAUDE.md`: the factory's block added at its end, the rest kept" in body
    assert ".claude/session_guard.json" not in body
    assert ".claude/skills/tdd" not in body


def test_settings_that_are_not_json_are_left_alone_and_said(world: World) -> None:
    world.github(
        "owner/shop",
        {".github/workflows/ci.yml": CI, ".claude/settings.json": "{oops"},
    )

    code, out, _ = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK
    assert (
        world.branch_files("owner/shop", BRANCH)[".claude/settings.json"] == "{oops\n"
    )
    assert out.splitlines()[-1] == (
        "  - .claude/settings.json is not a JSON object of hooks: left as it is —"
        " add the session guard's hook to it by hand"
    )
    assert "Left to do by hand:" in world.pulls[0]["body"]


def test_without_ci_the_template_is_in_the_pull_request(world: World) -> None:
    world.github("owner/shop")

    code, _, _ = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK
    template = world.branch_files("owner/shop", BRANCH)[".github/workflows/ci.yml"]
    assert template == kit("ci.yml").replace("{{base_branch}}", "main")
    assert "  pull_request:\n" in template
    assert (
        "- `.github/workflows/ci.yml`: a CI template (no workflow ran on pull"
        " requests): complete it with the project's checks"
    ) in world.pulls[0]["body"]


def test_once_merged_a_second_pass_has_nothing_to_bring(world: World) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    world.tracerworks("project", "add", "owner/shop")
    world.merge("owner/shop", BRANCH)

    code, out, err = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK, err
    assert "  welcome: nothing to bring: the repository has it all" in out
    assert len(world.pulls) == 1


def test_a_guard_older_than_the_tool_s_is_brought_up_to_date(world: World) -> None:
    world.github(
        "owner/shop",
        {
            ".github/workflows/ci.yml": CI,
            "tools/session_guard/__init__.py": "GUARD = 'old'\n",
        },
    )

    world.tracerworks("project", "add", "owner/shop")

    files = world.branch_files("owner/shop", BRANCH)
    assert files["tools/session_guard/__init__.py"] == "GUARD = 'the guard'\n"
    body = world.pulls[0]["body"]
    assert "- `tools/session_guard/`: updated to the tool's" in body
    assert "- `tools/session_guard/`: added" in body  # its __main__.py


def test_a_failed_pull_request_is_said_and_the_rest_stands(world: World) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    world.fake.on("gh", "pr", "create", prefix=True)(
        lambda argv, stdin: Result(1, "", "HTTP 403: Resource not accessible")
    )

    code, out, _ = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_REFUSED
    assert "  welcome: failed: gh pr create failed" in out
    assert "HTTP 403" in out
    assert out.splitlines()[-1] == "  - the welcome pull request: run again"
    assert world.machine().project("shop").repo_dir == world.dev / "shop"


def test_the_main_clone_is_trusted_by_claude_code(world: World) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})

    world.tracerworks("project", "add", "owner/shop")

    projects = json.loads(world.claude_json.read_text(encoding="utf-8"))["projects"]
    assert projects[str(world.dev / "shop")] == {"hasTrustDialogAccepted": True}


def test_without_claude_s_configuration_trust_is_left_to_do(world: World) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    world.claude_json.unlink()

    code, out, _ = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK
    clone = world.dev / "shop"
    assert (
        "  trust: not given: Claude Code has no configuration yet"
        f" ({world.claude_json})"
    ) in out
    assert (
        f"  - Claude Code's trust of {clone}: open Claude Code there once, and answer"
        ' "Yes, I trust this folder"'
    ) in out


def test_once_its_file_is_installed_from_its_repository_the_entry_follows(
    world: World,
) -> None:
    """After the welcome pull request is merged, the machine's self-update
    installs the project's file from its repository: the machine file then
    names that installed copy, never the one `project add` wrote."""
    from tracerworks import projects
    from tracerworks.self_update import LISTED

    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    world.tracerworks("project", "add", "owner/shop")
    install = world.root / "install"
    text = world.machine_file.read_text(encoding="utf-8")
    world.machine_file.write_text(
        text.replace('"/nonexistent/install"', f'"{install}"'), encoding="utf-8"
    )
    machine = world.machine()
    copy = install / "current" / "projects" / "shop" / "tracerworks.toml"
    copy.parent.mkdir(parents=True)
    copy.write_text(project_file(world), encoding="utf-8")

    assert projects.follow(machine, {"owner": "a", "shop": f"{LISTED}0"}) == []
    said = projects.follow(machine, {"owner": "a", "other": "b", "shop": "c"})

    written = world.machine_file.parent / "projects" / "shop" / "tracerworks.toml"
    assert said == [
        f"shop's entry now names {copy}, its repository's file ({written} is no"
        " longer read)"
    ]
    assert world.machine().project("shop").config_file == copy
    assert world.machine().project("owner").config_file == (
        world.machine_file.parent / "owner.toml"
    )
    assert projects.follow(world.machine(), {"shop": "c"}) == []


def test_a_public_repository_gets_no_welcome_and_it_is_said(world: World) -> None:
    """The welcome brings the operator's rulebook, the private skills and the
    machine's deny rules: never published."""
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    world.public.add("owner/shop")

    code, out, err = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK, err
    assert world.pulls == []
    bare = world.root / "github" / "owner/shop.git"
    assert git(bare, "branch", "--list", BRANCH) == ""
    lines = out.splitlines()
    assert (
        "  welcome: not opened: owner/shop is public, and the welcome would publish"
        " the operator's rulebook, skills and deny rules"
    ) in lines
    assert lines[-1] == (
        "  - the session guard, its rulebook and hook, the skills and the project"
        " file of a public repository: by hand, nothing private in them"
    )
    assert world.machine().project("shop").repo_dir == world.dev / "shop"


def test_a_guard_hook_worded_otherwise_is_never_added_twice(world: World) -> None:
    theirs = {
        "hooks": {
            "PreToolUse": [
                {
                    "matcher": "Bash",
                    "hooks": [
                        {
                            "type": "command",
                            "command": "cd tools && exec python3 -m session_guard",
                        }
                    ],
                }
            ]
        }
    }
    world.github(
        "owner/shop",
        {".github/workflows/ci.yml": CI, ".claude/settings.json": json.dumps(theirs)},
    )

    world.tracerworks("project", "add", "owner/shop")

    files = world.branch_files("owner/shop", BRANCH)
    assert json.loads(files[".claude/settings.json"]) == theirs
    assert ".claude/settings.json" not in world.pulls[0]["body"]


def test_an_entry_it_cannot_find_is_said_and_the_rest_followed(world: World) -> None:
    from tracerworks import projects

    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    world.tracerworks("project", "add", "owner/shop")
    machine = world.machine()
    world.machine_file.write_text(
        world.machine_file.read_text(encoding="utf-8").replace(
            '[[project]]\nslug = "shop"', '[[project]]  # shop\nslug = "shop"'
        ),
        encoding="utf-8",
    )
    before = world.machine_file.read_text(encoding="utf-8")

    said = projects.follow(machine, {"shop": "c"})

    assert said == [
        f"shop's entry left as it was: no [[project]] table of shop in"
        f" {world.machine_file}: edit it by hand"
    ]
    assert world.machine_file.read_text(encoding="utf-8") == before
