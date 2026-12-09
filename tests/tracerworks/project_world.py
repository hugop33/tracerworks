"""A machine to put a project on (spec tracerworks-dev#9): its files in a
folder of the test's, GitHub's side as bare repositories reached through the
real `https://github.com/<owner>/<name>.git` (git's `insteadOf`, in a global
configuration of the test's own), and `gh` answered from a record of each
repository's labels.

`git` is the real one; `gh` is the fake's, which fails loudly on any call
it was not told of.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from tests.tracerworks.fakes import MACHINE_FILE, FakeRunner
from tracerworks import worker_token
from tracerworks.cli import Env, run
from tracerworks.machine import Machine
from tracerworks.machine import load as load_machine
from tracerworks.process import Result, run_process

#: The tool's repository, as the welcome pull request reads it.
TOOL_FILES = {
    "tools/tracerworks/__init__.py": "",
    "tools/session_guard/__init__.py": "GUARD = 'the guard'\n",
    "tools/session_guard/__main__.py": "print('guard')\n",
    ".claude/session_guard.json": '{"read_only_dirs": ["old-app"]}\n',
    ".claude/skills/GUIDE.md": "the skills' guide\n",
    ".claude/skills/tdd/SKILL.md": "tdd\n",
    ".claude/skills/implement/SKILL.md": "implement\n",
    ".claude/skills/implement/notes/more.md": "more\n",
}


def git(where: Path, *argv: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(where), *argv], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


@dataclass
class World:
    root: Path
    fake: FakeRunner = field(default_factory=FakeRunner)
    #: each repository's labels on GitHub
    labels: dict[str, list[str]] = field(default_factory=dict)
    #: repositories GitHub knows; another one is « not found »
    repos: set[str] = field(default_factory=set)
    #: each pull request opened: its repository, base, head, title, body
    pulls: list[dict[str, str]] = field(default_factory=list)
    #: the public repositories; any other is private
    public: set[str] = field(default_factory=set)

    @property
    def machine_file(self) -> Path:
        return self.root / "config" / "machine.toml"

    @property
    def state_file(self) -> Path:
        """The machine's state file (spec tracerworks-dev#123)."""
        return self.root / "config" / "state.yaml"

    @property
    def claude_json(self) -> Path:
        return self.root / "claude" / ".claude.json"

    @property
    def dev(self) -> Path:
        """Where the machine's clones are: its first project's beside them."""
        return self.root / "dev"

    def machine(self) -> Machine:
        return load_machine(str(self.machine_file), {})

    def github(self, repo: str, files: dict[str, str] | None = None) -> Path:
        """A repository on GitHub, its `main` holding `files`."""
        bare = self.root / "github" / f"{repo}.git"
        subprocess.run(
            ["git", "init", "--quiet", "--bare", "-b", "main", str(bare)], check=True
        )
        work = self.root / "work" / repo
        subprocess.run(["git", "init", "--quiet", "-b", "main", str(work)], check=True)
        for name, text in {"README.md": "hello\n", **(files or {})}.items():
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        git(work, "add", "-A")
        git(work, "commit", "--quiet", "-m", "start")
        git(work, "push", "--quiet", str(bare), "main")
        self.repos.add(repo)
        self.labels.setdefault(repo, [])
        return bare

    def tracerworks(self, *argv: str) -> tuple[int, str, str]:
        machine = self.machine()
        out, err = io.StringIO(), io.StringIO()
        env = Env(
            machine.shared,
            runner=self.fake,
            machine=machine,
            stdin=io.BytesIO(),
            out=out,
            err=err,
        )
        return run(env, list(argv)), out.getvalue(), err.getvalue()

    # --- gh, as GitHub answers it ---

    def _label_list(self, argv: Sequence[str], stdin: bytes | None) -> Result:
        repo = argv[argv.index("--repo") + 1]
        if repo not in self.repos:
            return Result(1, "", f"GraphQL: Could not resolve to a Repository {repo}")
        return Result(0, "".join(f"{name}\n" for name in self.labels[repo]))

    def _label_create(self, argv: Sequence[str], stdin: bytes | None) -> Result:
        name, repo = argv[3], argv[argv.index("--repo") + 1]
        if name in self.labels[repo]:
            return Result(1, "", f"label with name {name!r} already exists")
        self.labels[repo].append(name)
        return Result(0, "")

    def _visibility(self, argv: Sequence[str], stdin: bytes | None) -> Result:
        repo = argv[3]
        return Result(0, "PUBLIC\n" if repo in self.public else "PRIVATE\n")

    def _pr_list(self, argv: Sequence[str], stdin: bytes | None) -> Result:
        repo, head = argv[argv.index("--repo") + 1], argv[argv.index("--head") + 1]
        urls = [
            p["url"]
            for p in self.pulls
            if p["repo"] == repo and p["head"] == head and p["state"] == "open"
        ]
        return Result(0, "".join(f"{url}\n" for url in urls))

    def _pr_create(self, argv: Sequence[str], stdin: bytes | None) -> Result:
        def arg(name: str) -> str:
            return argv[argv.index(name) + 1]

        repo = arg("--repo")
        url = f"https://github.com/{repo}/pull/{len(self.pulls) + 1}"
        self.pulls.append(
            {
                "repo": repo,
                "base": arg("--base"),
                "head": arg("--head"),
                "title": arg("--title"),
                "body": (stdin or b"").decode("utf-8"),
                "url": url,
                "state": "open",
                "draft": str("--draft" in argv),
            }
        )
        return Result(0, f"{url}\n")

    def branch_files(self, repo: str, branch: str) -> dict[str, str]:
        """The files of a branch on GitHub, by path."""
        bare = self.root / "github" / f"{repo}.git"
        names = git(bare, "ls-tree", "-r", "--name-only", branch).splitlines()
        return {name: git(bare, "show", f"{branch}:{name}") + "\n" for name in names}

    def merge(self, repo: str, branch: str) -> None:
        """The pull request of `branch` merged on GitHub: main moves to it."""
        bare = self.root / "github" / f"{repo}.git"
        git(bare, "update-ref", "refs/heads/main", f"refs/heads/{branch}")
        for pull in self.pulls:
            if pull["repo"] == repo and pull["head"] == branch:
                pull["state"] = "merged"

    def created_labels(self, repo: str) -> list[str]:
        return [
            c.argv[3]
            for c in self.fake.ran("gh", "label", "create")
            if c.argv[c.argv.index("--repo") + 1] == repo
        ]


def _real(argv: Sequence[str], stdin: bytes | None) -> Result:
    return run_process(argv, stdin=stdin)


def make_world(root: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    world = World(root)
    gitconfig = root / "gitconfig"
    gitconfig.write_text(
        "[user]\n\tname = t\n\temail = t@example.invalid\n"
        "[commit]\n\tgpgsign = false\n"
        "[init]\n\tdefaultBranch = main\n"
        f'[url "file://{root / "github"}/"]\n\tinsteadOf = https://github.com/\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)
    config = root / "config"
    config.mkdir()
    shutil.copy(MACHINE_FILE, world.machine_file)
    for name, clone in (("owner.toml", "widgets"), ("other.toml", "gadgets")):
        text = (MACHINE_FILE.parent / name).read_text(encoding="utf-8")
        text = text.replace(f'"/home/dev/dev/{clone}"', f'"{root / "dev" / clone}"')
        (config / name).write_text(text, encoding="utf-8")
    world.fake.on("git", prefix=True)(_real)
    world.fake.on("gh", "label", "list", prefix=True)(world._label_list)
    world.fake.on("gh", "label", "create", prefix=True)(world._label_create)
    world.fake.on("gh", "pr", "list", prefix=True)(world._pr_list)
    world.fake.on("gh", "pr", "create", prefix=True)(world._pr_create)
    world.fake.on("gh", "repo", "view", prefix=True)(world._visibility)
    # The workers' token, which GitHub accepts — unless a test says
    token = root / "worker.token"
    token.write_text("github_pat_x\n", encoding="utf-8")
    token.chmod(0o600)
    text = world.machine_file.read_text(encoding="utf-8")
    world.machine_file.write_text(
        text.replace('"/nonexistent/worker-github.token"', f'"{token}"').replace(
            '"/nonexistent/state.yaml"', f'"{world.state_file}"'
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(worker_token, "fetch_status", lambda url, token: 200)
    # Claude Code's configuration, of the test's own
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(root / "claude"))
    (root / "claude").mkdir()
    world.claude_json.write_text('{"projects": {}}\n', encoding="utf-8")
    # The tool's repository: the machine's first project's (no tool_repo_dir)
    world.github("owner/repo", TOOL_FILES)
    git(root, "clone", "--quiet", "https://github.com/owner/repo.git",
        str(root / "dev" / "widgets"))  # fmt: skip
    assert os.environ["GIT_CONFIG_GLOBAL"] == str(gitconfig)
    return world
