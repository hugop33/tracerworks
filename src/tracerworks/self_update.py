"""`tracerworks self-update`: install the tool from the base branch, never a worktree.

A worker editing its worktree — even the tool's own folder on its branch — must
not change the tool that drives it (architecture §6.1). So the installed copy
is extracted from the COMMIT the remote base branch points to, by `git
archive`, into `<install_dir>/<sha>/`, together with the project's
configuration file (reviewed like the code, installed with it); a `current`
symlink is swapped atomically; and the launcher `<bin_dir>/tracerworks` runs that
copy with the system Python — the tool needs nothing outside the standard
library — pointing `TRACERWORKS_CONFIG` at the installed configuration unless the
caller set one.

When the tool lives in its own repository (`[install] tool_repo_dir`,
tracerworks-dev#1), `source_dir` comes from the base commit of THAT clone's
branch and the project file from the served repository's: one copy
`<tool sha>-<file sha>/`, laid out as before, so the launcher and the service
unit do not change.

Bootstrap, once, from the main clone of the project:
    PYTHONPATH=<parent of the tool's folder> python3 -m tracerworks \\
        --config <project file> self-update

A machine of several projects (spec tracerworks-dev#3, `machine_update`)
installs the tool once — from its own repository, else from the first
project's — and each project's file from its own repository, at its base
commit, into `projects/<slug>/` of the same copy; `.machine.json` in it says
which commit gave each. The launcher points `TRACERWORKS_CONFIG` at the machine
file, whose projects name those copies (`<install_dir>/current/projects/
<slug>/<config_in_repo>`).

A project put on the machine by `project add` (spec tracerworks-dev#9) is
listed before its welcome pull request brings its file into its repository:
until its base commit holds one, the file the machine lists is installed in
its place — `listed:<its content's digest>` in `.machine.json` —, never a
failed archive for the whole machine.

THE WEB APP (spec tracerworks-dev#123): when the tool's commit holds
`web/package.json`, its `web/` is archived with the tool and built in the
staging folder, with the machine's Node (`npm ci`, then `npm run build`, that
is `vite build`), before the copy is renamed into place. `serve` serves its
`web/dist` under `/app/`; what the build needed (`node_modules`) is not kept.
A build that fails leaves nothing behind and `current` untouched: the copy
installed before stays, and the reason is said — as a tool repository
missing is. An app whose tree did not change since the copy installed is not
built again: that copy's build is taken over (`web/dist/.tree` says the tree
it was built from).

NODE OFF THE SHELL'S PATH (spec tracerworks-dev#137): a plain `ssh` command,
the dashboard's MCP, are not a login shell, and a Node that `.bashrc` puts on
the PATH (fnm) is not there. `npm` is looked for on self-update's PATH, then
in `[install] node_bin`, then in fnm's stable folder; the first that holds it
is put first on the PATH of the build's commands alone, for `npm` to find its
`node`. None, for an app to build: refused before anything is archived, the
three places said, and the key to set.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import tarfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from tracerworks import texts
from tracerworks.machine import Machine
from tracerworks.process import CommandError, Runner, checked
from tracerworks.settings import Settings

LAUNCHER = """#!/bin/sh
# Written by `tracerworks self-update` — do not edit; rerun it to update.
: "${{TRACERWORKS_CONFIG:={config}}}"
export TRACERWORKS_CONFIG
PYTHONPATH={path} exec python3 -m tracerworks "$@"
"""


#: The web app's folder in the tool's repository and in an installed copy
#: (spec tracerworks-dev#123), what its build leaves in it, and the record of
#: the tree it was built from.
WEB_DIR = "web"
WEB_BUILT = "dist"
WEB_TREE = ".tree"
NPM_CI = ("npm", "ci", "--no-audit", "--no-fund")
NPM_BUILD = ("npm", "run", "build")
#: fnm's default Node, under the home: a folder that does not move when the
#: default version changes (spec tracerworks-dev#137).
FNM_BIN = ".local/share/fnm/aliases/default/bin"
#: A cold `npm ci` downloads the whole kit's dependencies.
BUILD_DEADLINE = 900.0
#: The end of a failed step's output, said: its error, not its whole log.
FAILURE_LINES = 12
#: What became of the app: built now, or taken over from an earlier build.
BUILT = "built"
REUSED = "reused"


def app_dir(source_dir: str, package: Path | None = None) -> Path:
    """The built app beside the running tool: `<the copy>/web/dist`, the copy
    being the folder that holds `source_dir` (`tools/tracerworks`), whatever the
    copy — an installed one, a clone."""
    here = package or Path(__file__).resolve().parent
    depth = len(PurePosixPath(source_dir).parts)
    return here.parents[depth - 1] / WEB_DIR / WEB_BUILT


@dataclass(frozen=True)
class Installed:
    """The copies `current` named before and after: a commit, or the pair
    `<tool's commit>-<project file's commit>` with a tool repository; and
    what became of the web app (None: the tool has none)."""

    previous: str | None
    current: str
    app: str | None = None


def commits(copy: str) -> tuple[str, str]:
    """The tool's commit and the project file's: one commit gave both, or a pair."""
    tool, _, project_file = copy.partition("-")
    return tool, project_file or tool


def short(copy: str) -> str:
    """A copy's name for a person: each commit cut to nine characters."""
    return "-".join(sha[:9] for sha in copy.split("-"))


def installed_commit(settings: Settings) -> str | None:
    link = settings.install_dir / "current"
    return link.readlink().name if link.is_symlink() else None


@dataclass(frozen=True)
class _Part:
    """What one repository gives the copy: these paths, at that commit —
    under `prefix` in the copy (a project's file on a machine). With
    `source`, that file's bytes instead (a listed file, spec
    tracerworks-dev#9)."""

    repo: Path
    sha: str
    paths: tuple[str, ...]
    prefix: str = ""
    source: bytes | None = None


#: A project's file installed from the machine's listing, not its repository
#: (spec tracerworks-dev#9): `listed:<digest>` in `.machine.json`.
LISTED = "listed:"


def base_commit(runner: Runner, repo: Path, remote: str, branch: str) -> str:
    where = str(repo)
    checked(
        runner(["git", "-C", where, "fetch", "--quiet", remote, branch]),
        f"git fetch {remote} {branch} in {repo}",
    )
    ref = f"{remote}/{branch}"
    return checked(
        runner(["git", "-C", where, "rev-parse", "--verify", f"{ref}^{{commit}}"]),
        f"git rev-parse {ref} in {repo}",
    ).strip()


def _web_tree(runner: Runner, repo: Path, sha: str) -> str | None:
    """The tree of the tool's web app at its commit, or None: it has none."""
    if not _holds(runner, repo, sha, f"{WEB_DIR}/package.json"):
        return None
    return checked(
        runner(["git", "-C", str(repo), "rev-parse", f"{sha}:{WEB_DIR}"]),
        f"git rev-parse {sha[:9]}:{WEB_DIR} in {repo}",
    ).strip()


def _tool_paths(source_dir: str, web: str | None) -> tuple[str, ...]:
    return (source_dir,) if web is None else (source_dir, WEB_DIR)


def _parts(
    runner: Runner, settings: Settings
) -> tuple[str, tuple[_Part, ...], str | None]:
    """The copy's name, what goes in it, and the tree of the tool's web app
    (None: none). Both repositories are fetched before anything is
    archived."""
    tool = settings.tool_repo
    if tool is not None and not tool.dir.is_dir():
        raise CommandError(texts.TOOL_REPO_MISSING.format(path=tool.dir))
    served = base_commit(
        runner, settings.repo_dir, settings.remote, settings.base_branch
    )
    if tool is None:
        web = _web_tree(runner, settings.repo_dir, served)
        paths = (*_tool_paths(settings.source_dir, web), settings.config_in_repo)
        return served, (_Part(settings.repo_dir, served, paths),), web
    sha = base_commit(runner, tool.dir, tool.remote, tool.branch)
    web = _web_tree(runner, tool.dir, sha)
    return (
        f"{sha}-{served}",
        (
            _Part(tool.dir, sha, _tool_paths(settings.source_dir, web)),
            _Part(settings.repo_dir, served, (settings.config_in_repo,)),
        ),
        web,
    )


def _npm(node_bin: Path | None, environ: Mapping[str, str]) -> tuple[str, ...] | None:
    """What runs `npm` for the build: itself, on the PATH; else, found in
    `node_bin` or fnm's folder, that folder first on the PATH of its command
    (`env PATH=…`), for `npm` to find its `node`. None: nowhere."""
    path = environ.get("PATH", os.defpath)
    if shutil.which("npm", path=path):
        return ("npm",)
    for folder in _node_folders(node_bin, environ):
        npm = folder / "npm"
        if os.access(npm, os.X_OK) and npm.is_file():
            return ("env", f"PATH={folder}{os.pathsep}{path}", str(npm))
    return None


def _node_folders(node_bin: Path | None, environ: Mapping[str, str]) -> list[Path]:
    return [*([node_bin] if node_bin else []), _fnm_folder(environ)]


def _fnm_folder(environ: Mapping[str, str]) -> Path:
    return Path(environ.get("HOME") or Path.home()) / FNM_BIN


def _no_npm(
    node_bin: Path | None, environ: Mapping[str, str], previous: str | None
) -> CommandError:
    return CommandError(
        texts.NODE_MISSING.format(
            path=environ.get("PATH", os.defpath),
            node_bin=node_bin or texts.NODE_BIN_UNSET,
            fnm=_fnm_folder(environ),
            kept=_kept(previous),
        )
    )


def _kept(previous: str | None) -> str:
    """What stays installed when nothing is."""
    if previous:
        return texts.APP_KEPT.format(current=short(previous))
    return texts.APP_NONE_KEPT


def _earlier_build(install_dir: Path, tree: str) -> Path | None:
    """The installed copy's app, when it was built from this tree."""
    earlier = install_dir / "current" / WEB_DIR / WEB_BUILT
    try:
        same = (earlier / WEB_TREE).read_text(encoding="utf-8").strip() == tree
    except OSError:
        return None
    return earlier if same and (earlier / "index.html").is_file() else None


def _step(
    runner: Runner, npm: tuple[str, ...], argv: tuple[str, ...], web: Path
) -> None:
    """One step of the build, in the copy's `web/`, or its error's end."""
    result = runner([*npm, *argv[1:]], cwd=web, timeout=BUILD_DEADLINE)
    if not result.ok:
        lines = (result.stderr or result.stdout).strip().splitlines()
        end = "\n".join(lines[-FAILURE_LINES:])
        raise CommandError(f"{' '.join(argv)} failed (exit {result.returncode}): {end}")


def _build_app(
    runner: Runner,
    copy: Path,
    tree: str,
    npm: tuple[str, ...],
    previous: str | None,
) -> str:
    """The copy's web app, built in it with `npm`. A failure says what stays
    installed."""
    web = copy / WEB_DIR
    built = web / WEB_BUILT
    try:
        _step(runner, npm, NPM_CI, web)
        _step(runner, npm, NPM_BUILD, web)
        if not (built / "index.html").is_file():
            raise CommandError(f"{' '.join(NPM_BUILD)} left no {WEB_BUILT}/index.html")
    except CommandError as exc:
        raise CommandError(
            texts.APP_NOT_BUILT.format(error=exc, kept=_kept(previous))
        ) from exc
    finally:
        shutil.rmtree(web / "node_modules", ignore_errors=True)
    (built / WEB_TREE).write_text(f"{tree}\n", encoding="utf-8")
    return BUILT


def _whole(target: Path, web: str | None) -> bool:
    """The web app of a copy already there is built, when its tool has one."""
    return web is None or (target / WEB_DIR / WEB_BUILT / "index.html").is_file()


def _extract(
    runner: Runner,
    settings: Settings,
    name: str,
    parts: tuple[_Part, ...],
    manifest: str | None = None,
    build: Callable[[Path], None] | None = None,
) -> None:
    """Every part into one staging folder, built there (`build`, the web
    app), renamed into place only whole: a failed archive or build leaves
    nothing behind, and `current` untouched."""
    install_dir = settings.install_dir
    install_dir.mkdir(parents=True, exist_ok=True)
    staging = install_dir / f".{name}.staging"
    archive = install_dir / f".{name}.tar"
    # A crashed earlier run may have left these: start clean.
    shutil.rmtree(staging, ignore_errors=True)
    try:
        for part in parts:
            if part.source is not None:
                [path] = part.paths
                copied = staging / part.prefix / path
                copied.parent.mkdir(parents=True, exist_ok=True)
                copied.write_bytes(part.source)
                continue
            checked(
                runner(
                    [
                        "git",
                        "-C",
                        str(part.repo),
                        "archive",
                        "--format=tar",
                        f"--output={archive}",
                        *([f"--prefix={part.prefix}"] if part.prefix else []),
                        part.sha,
                        *part.paths,
                    ]
                ),
                f"git archive {part.sha[:9]} in {part.repo}",
            )
            with tarfile.open(archive) as tar:
                tar.extractall(staging, filter="data")
            archive.unlink()
        if manifest is not None:
            (staging / MANIFEST).write_text(manifest, encoding="utf-8")
        if build is not None:
            build(staging)
        target = install_dir / name
        shutil.rmtree(target, ignore_errors=True)
        staging.replace(target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    finally:
        archive.unlink(missing_ok=True)


def _replace(path: Path, write: Callable[[Path], None]) -> None:
    """Write `path` beside it, then rename it over: never half-written."""
    tmp = path.parent / f".{path.name}.{os.getpid()}"
    tmp.unlink(missing_ok=True)
    write(tmp)
    tmp.replace(path)


def _builder(
    runner: Runner,
    settings: Settings,
    web: str | None,
    previous: str | None,
    outcome: list[str],
    environ: Mapping[str, str] | None,
) -> Callable[[Path], None] | None:
    """What puts the web app in a staging copy, its outcome kept: the
    installed copy's build, when it was built from the same tree; else a
    build with the `npm` found first — none is refused before anything is
    archived (spec tracerworks-dev#137). `environ`: where `npm` is looked
    for, self-update's own unsaid."""
    if web is None:
        return None
    earlier = _earlier_build(settings.install_dir, web)
    if earlier is not None:

        def reuse(staging: Path) -> None:
            shutil.copytree(earlier, staging / WEB_DIR / WEB_BUILT)
            outcome.append(REUSED)

        return reuse
    environ = os.environ if environ is None else environ
    npm = _npm(settings.node_bin, environ)
    if npm is None:
        raise _no_npm(settings.node_bin, environ, previous)
    return lambda staging: outcome.append(
        _build_app(runner, staging, web, npm, previous)
    )


def self_update(
    runner: Runner, settings: Settings, environ: Mapping[str, str] | None = None
) -> Installed:
    """`environ`: where `npm` is looked for — self-update's own, unsaid."""
    name, parts, web = _parts(runner, settings)
    previous = installed_commit(settings)
    target = settings.install_dir / name
    whole = (
        (target / settings.source_dir / "__main__.py").exists()
        and (target / settings.config_in_repo).exists()
        and _whole(target, web)
    )
    app: list[str] = []
    if not whole:
        build = _builder(
            runner,
            settings,
            web,
            previous,
            app,
            environ,
        )
        _extract(runner, settings, name, parts, build=build)
    link = settings.install_dir / "current"
    if previous != name:
        _replace(link, lambda tmp: tmp.symlink_to(name))
    _launcher(
        settings,
        link / settings.config_in_repo,
        link / Path(settings.source_dir).parent,
    )
    return Installed(previous, name, (app or [REUSED])[0] if web else None)


#: What each commit gave a machine's copy (spec tracerworks-dev#3).
MANIFEST = ".machine.json"


@dataclass(frozen=True)
class Copy:
    """What gave a machine's copy: the tool's commit, each project's file's."""

    tool: str
    files: Mapping[str, str]

    def text(self) -> str:
        return json.dumps(
            {"tool": self.tool, "files": dict(self.files)}, sort_keys=True
        )


@dataclass(frozen=True)
class MachineInstalled:
    """A machine's copy before (None: none, or one of before) and now, and
    what became of the tool's web app (None: it has none)."""

    previous: Copy | None
    current: Copy
    name: str
    app: str | None = None


def _copy_of(install_dir: Path, name: str | None) -> Copy | None:
    if name is None:
        return None
    try:
        read = json.loads((install_dir / name / MANIFEST).read_text(encoding="utf-8"))
        return Copy(
            str(read["tool"]), {str(k): str(v) for k, v in read["files"].items()}
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None  # a copy of one project, or of before: nothing to compare


def machine_update(
    runner: Runner, machine: Machine, environ: Mapping[str, str] | None = None
) -> MachineInstalled:
    """The tool once, each project's file from its own repository: one copy.
    `environ`: where `npm` is looked for — self-update's own, unsaid."""
    shared = machine.shared
    tool = shared.tool_repo
    if tool is not None and not tool.dir.is_dir():
        raise CommandError(texts.TOOL_REPO_MISSING.format(path=tool.dir))
    bases = {
        p.slug: base_commit(runner, p.repo_dir, p.remote, p.base_branch)
        for p in machine.projects
    }
    listed = {
        p.slug: p.config_file.read_bytes()
        for p in machine.projects
        if not _holds(runner, p.repo_dir, bases[p.slug], p.config_in_repo)
    }
    files = {
        slug: (
            f"{LISTED}{hashlib.sha256(listed[slug]).hexdigest()[:12]}"
            if slug in listed
            else sha
        )
        for slug, sha in bases.items()
    }
    first = machine.projects[0]
    tool_dir = tool.dir if tool else first.repo_dir
    tool_sha = (
        base_commit(runner, tool.dir, tool.remote, tool.branch)
        if tool
        else bases[first.slug]
    )
    web = _web_tree(runner, tool_dir, tool_sha)
    current = Copy(tool_sha, files)
    text = current.text()
    name = f"{tool_sha[:12]}-{hashlib.sha256(text.encode()).hexdigest()[:12]}"
    parts = (
        _Part(tool_dir, tool_sha, _tool_paths(shared.source_dir, web)),
        *(
            _Part(
                p.repo_dir,
                bases[p.slug],
                (p.config_in_repo,),
                f"projects/{p.slug}/",
                listed.get(p.slug),
            )
            for p in machine.projects
        ),
    )
    previous_name = installed_commit(shared)
    previous = _copy_of(shared.install_dir, previous_name)
    target = shared.install_dir / name
    whole = (
        (target / shared.source_dir / "__main__.py").exists()
        and (target / MANIFEST).exists()
        and all(
            (target / "projects" / p.slug / p.config_in_repo).exists()
            for p in machine.projects
        )
        and _whole(target, web)
    )
    app: list[str] = []
    if not whole:
        build = _builder(
            runner,
            shared,
            web,
            previous_name,
            app,
            environ,
        )
        _extract(runner, shared, name, parts, manifest=text, build=build)
    link = shared.install_dir / "current"
    if previous_name != name:
        _replace(link, lambda tmp: tmp.symlink_to(name))
    _launcher(shared, machine.file, link / Path(shared.source_dir).parent)
    return MachineInstalled(
        previous, current, name, (app or [REUSED])[0] if web else None
    )


def _holds(runner: Runner, repo: Path, sha: str, path: str) -> bool:
    """The commit has the file."""
    return runner(["git", "-C", str(repo), "cat-file", "-e", f"{sha}:{path}"]).ok


def _launcher(settings: Settings, config: Path, path: Path) -> None:
    settings.bin_dir.mkdir(parents=True, exist_ok=True)
    launcher = settings.bin_dir / "tracerworks"
    text = LAUNCHER.format(config=shlex.quote(str(config)), path=shlex.quote(str(path)))
    if not launcher.exists() or launcher.read_text(encoding="utf-8") != text:

        def write(tmp: Path) -> None:
            tmp.write_text(text, encoding="utf-8")
            tmp.chmod(0o755)

        _replace(launcher, write)
