"""The welcome pull request of a project put on the machine (spec
tracerworks-dev#9, ticket #11): what a worker's session needs in the
repository, brought in one pull request the operator reads before it enters.

- `tools/session_guard/`, the guard each session runs, from the tool's
  repository (its folder beside the tool's own), at its base commit;
- `.claude/session_guard.json`, the operator's rulebook: the first found in
  the tool's repository, then in each project's, at their base — else the
  kit's example; a rulebook already in the repository is kept;
- `.claude/settings.json`: the guard's hook, added to a settings file already
  there — every other key, every other hook kept;
- the skills of the tool's repository (`.claude/skills/`) the repository has
  not got;
- the project file, as the machine lists it, unless the repository has one;
- a block of `welcome_kit/CLAUDE.md` at the end of `CLAUDE.md`, never in
  place of it, once (its first line marks it);
- the kit's CI template, when no workflow of the repository runs on pull
  requests.

What the repository already has is never replaced, but the guard's code,
which follows the tool's. A PUBLIC repository gets no welcome pull request:
the operator's rulebook, skills and deny rules are not for publishing — it
is said, and left to the operator. The pull request is opened ready from the branch
`tracerworks/welcome`, by the machine's own `gh` login — the operator's, whose
pull requests the merge queue takes — with neither label nor auto-merge.
Nothing to bring: no pull request; one open already: said, not pushed again.
"""

from __future__ import annotations

import enum
import json
import shutil
import tarfile
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tracerworks import texts
from tracerworks.machine import Machine
from tracerworks.process import Runner, checked
from tracerworks.self_update import base_commit
from tracerworks.settings import Settings

KIT = Path(__file__).parent / "welcome_kit"
BRANCH = "tracerworks/welcome"
GUARD = "tools/session_guard"
GUARD_NAME = "session_guard"
RULEBOOK = ".claude/session_guard.json"
SETTINGS = ".claude/settings.json"
SKILLS = ".claude/skills"
CLAUDE_MD = "CLAUDE.md"
CI_DIR = ".github/workflows"


class State(enum.Enum):
    OPENED = "opened"
    #: one open already: said, not pushed again
    OPEN = "open"
    #: the repository has it all
    NOTHING = "nothing"
    #: a public repository: the operator's rulebook and skills never go there
    PUBLIC = "public"


@dataclass(frozen=True)
class Welcomed:
    """What became of the welcome pull request."""

    state: State
    url: str = ""
    #: each file the pull request brings, and what it does to it
    files: tuple[tuple[str, str], ...] = ()
    #: what the operator must do by hand
    left: tuple[str, ...] = ()


def _tool(machine: Machine) -> tuple[Path, str, str]:
    """The tool's repository: its own clone, else the first project's."""
    shared = machine.shared
    if shared.tool_repo is not None:
        tool = shared.tool_repo
        return tool.dir, tool.remote, tool.branch
    first = machine.projects[0]
    return first.repo_dir, first.remote, first.base_branch


def _tree(runner: Runner, repo: Path, ref: str, path: str) -> dict[str, bytes]:
    """Every file under `path` at `ref`, by its path; none when absent."""
    with tempfile.TemporaryDirectory(prefix="tracerworks-welcome-") as tmp:
        archive = Path(tmp) / "tree.tar"
        result = runner(
            ["git", "-C", str(repo), "archive", f"--output={archive}", ref, "--", path]
        )
        if not result.ok:
            return {}
        files = {}
        with tarfile.open(archive) as tar:
            for member in tar.getmembers():
                if member.isfile():
                    read = tar.extractfile(member)
                    if read is not None:
                        files[member.name] = read.read()
        return files


def _show(runner: Runner, repo: Path, ref: str, path: str) -> str | None:
    result = runner(["git", "-C", str(repo), "show", f"{ref}:{path}"])
    return result.stdout if result.ok else None


def _names(runner: Runner, repo: Path, ref: str, path: str) -> set[str]:
    result = runner(["git", "-C", str(repo), "ls-tree", "--name-only", ref, f"{path}/"])
    if not result.ok:
        return set()
    return {Path(line).name for line in result.stdout.splitlines() if line}


def _kit(name: str) -> str:
    return (KIT / name).read_text(encoding="utf-8")


def _rulebook(runner: Runner, machine: Machine, tool: tuple[Path, str]) -> str:
    """The operator's rulebook: the tool's repository's, else a project's,
    else the kit's example."""
    places = [
        tool,
        *((p.repo_dir, f"{p.remote}/{p.base_branch}") for p in machine.projects),
    ]
    for repo, ref in places:
        text = _show(runner, repo, ref, RULEBOOK)
        if text is not None:
            return text
    return _kit("session_guard.json")


def _hooked(settings: str | None) -> tuple[str | None, str | None]:
    """`.claude/settings.json` with the guard's hook: (the new text or None
    when it has it already, why it was left alone or None)."""
    hook: dict[str, Any] = json.loads(_kit("claude-settings.json"))
    entry = hook["hooks"]["PreToolUse"][0]
    if settings is None:
        return json.dumps(hook, indent=2, ensure_ascii=False) + "\n", None
    try:
        data = json.loads(settings)
        hooks = data.setdefault("hooks", {})
        pre = hooks.setdefault("PreToolUse", [])
        if not isinstance(pre, list):
            raise TypeError
    except (ValueError, TypeError, AttributeError):
        return None, texts.WELCOME_SETTINGS_ALONE.format(path=SETTINGS)
    # a guard's hook there already, however worded: never a second one
    for present in pre:
        for inner in present.get("hooks", []) if isinstance(present, dict) else []:
            if isinstance(inner, dict) and GUARD_NAME in str(inner.get("command", "")):
                return None, None
    pre.append(entry)
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n", None


def _claude_md(existing: str | None) -> str | None:
    """CLAUDE.md with the factory's block at its end, once; None: it has it."""
    block = _kit(CLAUDE_MD)
    if existing is None:
        return block
    if block.splitlines()[0] in existing:
        return None
    return existing.rstrip("\n") + "\n\n" + block


def changes(
    runner: Runner, machine: Machine, project: Settings, needs_ci: bool
) -> tuple[dict[str, bytes], list[tuple[str, str]], list[str]]:
    """What the welcome brings: each file's new bytes, what it does to each
    (for the pull request's body), and what is left to the operator."""
    tool_dir, remote, branch = _tool(machine)
    tool_sha = base_commit(runner, tool_dir, remote, branch)
    repo, ref = project.repo_dir, f"{project.remote}/{project.base_branch}"
    new: dict[str, bytes] = {}
    said: list[tuple[str, str]] = []
    left: list[str] = []

    def bring(path: str, data: bytes, how: str) -> None:
        new[path] = data
        said.append((path, how))

    source = str(Path(machine.shared.source_dir).parent / "session_guard")
    theirs = _tree(runner, repo, ref, GUARD)
    for path, data in sorted(_tree(runner, tool_dir, tool_sha, source).items()):
        target = GUARD + path.removeprefix(source)
        if theirs.get(target) != data:
            how = texts.WELCOME_UPDATED if target in theirs else texts.WELCOME_ADDED
            bring(target, data, how)
    if _show(runner, repo, ref, RULEBOOK) is None:
        rulebook = _rulebook(runner, machine, (tool_dir, tool_sha))
        bring(RULEBOOK, rulebook.encode(), texts.WELCOME_ADDED)
    existing = _show(runner, repo, ref, SETTINGS)
    hooked, alone = _hooked(existing)
    if alone is not None:
        left.append(alone)
    elif hooked is not None:
        how = texts.WELCOME_HOOK_ADDED if existing is not None else texts.WELCOME_ADDED
        bring(SETTINGS, hooked.encode(), how)
    present = _names(runner, repo, ref, SKILLS)
    for path, data in sorted(_tree(runner, tool_dir, tool_sha, SKILLS).items()):
        top = path.removeprefix(f"{SKILLS}/").split("/", 1)[0]
        if top not in present:
            bring(path, data, texts.WELCOME_ADDED)
    if _show(runner, repo, ref, project.config_in_repo) is None:
        bring(
            project.config_in_repo,
            project.config_file.read_bytes(),
            texts.WELCOME_ADDED,
        )
    existing = _show(runner, repo, ref, CLAUDE_MD)
    claude_md = _claude_md(existing)
    if claude_md is not None:
        how = texts.WELCOME_BLOCK_ADDED if existing is not None else texts.WELCOME_ADDED
        bring(CLAUDE_MD, claude_md.encode(), how)
    ci = f"{CI_DIR}/{project.ci_workflow}"
    if needs_ci and _show(runner, repo, ref, ci) is None:
        template = _kit("ci.yml").replace("{{base_branch}}", project.base_branch)
        bring(ci, template.encode(), texts.WELCOME_CI_TEMPLATE)
    return new, said, left


def _open(runner: Runner, project: Settings) -> str:
    listed = runner(
        ["gh", "pr", "list", "--repo", project.github_repo, "--head", BRANCH,
         "--state", "open", "--json", "url", "--jq", ".[].url"]
    )  # fmt: skip
    urls = checked(listed, f"gh pr list --head {BRANCH}").split()
    return urls[0] if urls else ""


def _commit(runner: Runner, project: Settings, files: Mapping[str, bytes]) -> None:
    """The files in one commit on the base, pushed to the welcome branch —
    from a worktree of its own, the main clone never touched."""
    clone = str(project.repo_dir)
    work = Path(tempfile.mkdtemp(prefix="tracerworks-welcome-"))
    tree = work / "tree"
    base = f"{project.remote}/{project.base_branch}"
    try:
        checked(
            runner(
                ["git", "-C", clone, "worktree", "add", "--detach", str(tree), base]
            ),
            f"git worktree add {base}",
        )
        for path, data in files.items():
            target = tree / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        where = str(tree)
        checked(runner(["git", "-C", where, "add", "--", *files]), "git add")
        checked(
            runner(
                ["git", "-C", where, "commit", "--quiet", "-m", texts.WELCOME_TITLE]
            ),
            "git commit",
        )
        checked(
            runner(
                ["git", "-C", where, "push", "--quiet", "--force", project.remote,
                 f"HEAD:refs/heads/{BRANCH}"]
            ),
            f"git push {project.remote} {BRANCH}",
        )  # fmt: skip
    finally:
        runner(["git", "-C", clone, "worktree", "remove", "--force", str(tree)])
        shutil.rmtree(work, ignore_errors=True)


def _body(said: list[tuple[str, str]], left: list[str]) -> str:
    lines = [texts.WELCOME_BODY_HEAD, ""]
    lines += [texts.WELCOME_BODY_FILE.format(path=p, how=h) for p, h in _grouped(said)]
    if left:
        lines += ["", texts.WELCOME_BODY_LEFT]
        lines += [f"- {text}" for text in left]
    return "\n".join(lines) + "\n"


def _grouped(said: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """A folder brought whole is one line: the skills, the guard."""
    out: list[tuple[str, str]] = []
    for path, how in said:
        parts = path.split("/")
        group = (
            "/".join(parts[:3]) + "/"
            if path.startswith(f"{SKILLS}/") and len(parts) > 3
            else f"{GUARD}/"
            if path.startswith(f"{GUARD}/")
            else path
        )
        if out and out[-1] == (group, how):
            continue
        out.append((group, how))
    return out


def welcome(
    runner: Runner, machine: Machine, project: Settings, needs_ci: bool
) -> Welcomed:
    url = _open(runner, project)
    if url:
        return Welcomed(State.OPEN, url)
    if _public(runner, project):
        return Welcomed(State.PUBLIC)
    files, said, left = changes(runner, machine, project, needs_ci)
    if not files:
        return Welcomed(State.NOTHING, left=tuple(left))
    _commit(runner, project, files)
    created = runner(
        ["gh", "pr", "create", "--repo", project.github_repo,
         "--base", project.base_branch, "--head", BRANCH,
         "--title", texts.WELCOME_TITLE, "--body-file", "-"],
        stdin=_body(said, left).encode("utf-8"),
    )  # fmt: skip
    url = checked(created, "gh pr create").strip().splitlines()[-1]
    return Welcomed(State.OPENED, url, tuple(_grouped(said)), tuple(left))


def _public(runner: Runner, project: Settings) -> bool:
    """The repository is public: what the welcome brings — the operator's
    rulebook, the private skills, the machine's deny rules — would be
    published. Never sent there; said, left to the operator."""
    viewed = runner(
        ["gh", "repo", "view", project.github_repo, "--json", "visibility",
         "--jq", ".visibility"]
    )  # fmt: skip
    return checked(viewed, "gh repo view").strip().upper() == "PUBLIC"
