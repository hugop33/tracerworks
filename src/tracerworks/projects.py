"""Put a repository on the machine, take it off (spec tracerworks-dev#9).

`tracerworks project add <owner/name>` does by itself what putting a project on
the factory took an hour of gestures for on 18/11:

- the workers' token must reach the repository — refused otherwise, with
  the remedy, before anything is made;
- the repository is cloned beside the machine's other clones (its first
  project's), under its own name;
- its project file is written in the machine's own folder, `projects/<slug>/`
  beside the machine file: the defaults of `welcome_kit/project.toml`, the names
  a worker is found by drawn from its slug — tmux session, scope prefix,
  worktree root, cache —, the machine's trust and deny rules, its CI: the
  workflow of the repository that runs on pull requests (the first by name);
- the factory's labels are created where missing, existing ones untouched;
- the machine file lists it last, `[[project]]` — and must load: a name
  shared with another project is refused before anything is made, as the
  machine's own load would;
- Claude Code trusts its main clone, whose worktrees inherit it
  (`claude_trust`): no first worker stops on « Do you trust this folder? »;
- its welcome pull request (`welcome`) brings the session guard, its
  rulebook and hook, the skills, the project file, a CLAUDE.md block and,
  without CI, a template — through the project's merge queue.

Once the repository holds its project file, the machine's `self-update`
installs it from there, and `follow` points the project's entry at that
installed copy: the file `project add` wrote is no longer read.

Each step first sees what is there: a second pass breaks nothing, doubles
nothing, keeps a file edited since, and says what is left. The report says
each step.

`tracerworks project remove <slug>` takes a project off the machine file, its
repository, clone, file and history untouched — refused while a window of
one of its workers is open, and for the machine's last project.

THE STATE FILE'S SETTINGS (spec tracerworks-dev#123): `remove` forgets what
the Settings tab set for the project; for a slug the machine no longer
serves (taken off by hand), it forgets those lines alone. `add` refuses a
slug whose settings were set for another repository — or for one the file
does not name —, before anything is made: they never land on a new
project; set for the same repository, they apply again, said.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tracerworks import claude_trust, state_file, texts, worker_token
from tracerworks.claude_trust import Trust
from tracerworks.errors import Refused
from tracerworks.level import EFFORTS
from tracerworks.machine import Machine
from tracerworks.machine import parse as parse_machine
from tracerworks.process import CommandError, Runner, checked
from tracerworks.runtime.tmux import Tmux
from tracerworks.self_update import LISTED
from tracerworks.settings import REPO, SLUG, ConfigError, Settings, read, slug_of
from tracerworks.welcome import State, welcome

#: The project file's defaults; `{{field}}` is filled with a TOML value.
TEMPLATE = Path(__file__).parent / "welcome_kit" / "project.toml"
FIELD = re.compile(r"\{\{([a-z_]+)\}\}")
#: The machine's folder of the project files it wrote, beside its own file.
FOLDER = "projects"
#: The workflow a project without CI is given (the welcome pull request's).
CI_FILE = "ci.yml"
WORKFLOWS = ".github/workflows"
#: A workflow started by a pull request: `pull_request`, never
#: `pull_request_target` nor `pull_request_review`.
ON_PULL_REQUEST = re.compile(r"(?<![\w-])pull_request(?![\w-])")


@dataclass
class Report:
    """What `project add` did, step by step, and what is left to do."""

    repo: str
    slug: str
    steps: list[tuple[str, str]] = field(default_factory=list)
    left: list[str] = field(default_factory=list)
    failed: bool = False

    def step(self, name: str, text: str) -> None:
        self.steps.append((name, text))

    def text(self) -> str:
        lines = [texts.ADD_HEAD.format(repo=self.repo, slug=self.slug)]
        lines += [texts.ADD_STEP.format(name=n, text=t) for n, t in self.steps]
        if not self.left:
            lines.append(texts.ADD_NOTHING_LEFT)
        else:
            lines.append(texts.ADD_LEFT)
            lines += [texts.ADD_LEFT_ITEM.format(text=t) for t in self.left]
        return "\n".join(lines)


def add(runner: Runner, machine: Machine, repo: str, slug: str | None) -> Report:
    if not REPO.fullmatch(repo):
        raise Refused(texts.NOT_A_REPO.format(repo=repo))
    if not machine.listed:
        raise Refused(texts.NOT_A_MACHINE.format(file=machine.file))
    served = _served(machine, repo)
    if served is not None:
        if slug is not None and slug != served.slug:
            raise Refused(texts.ALREADY_SERVED.format(repo=repo, slug=served.slug))
        slug = served.slug
    else:
        slug = slug or slug_of(repo)
        if not SLUG.fullmatch(slug):
            raise Refused(texts.BAD_SLUG.format(slug=slug))
        if slug in machine.slugs:
            raise Refused(
                texts.SLUG_TAKEN.format(
                    slug=slug, repo=machine.project(slug).github_repo
                )
            )
    kept = served is None and _settings_kept(machine, repo, slug)
    report = Report(repo, slug)
    name = repo.split("/", 1)[1]
    clone = served.repo_dir if served else machine.shared.repo_dir.parent / name
    file = machine.file.parent / FOLDER / slug / _config_name()
    if served is None:  # the names, before anything is made
        _listed(machine, slug, file, _render(machine, repo, slug, clone, "main", None))
    _token(machine, repo, report)
    _clone(runner, repo, clone, report)
    base = served.base_branch if served else _base_branch(runner, clone)
    names, found = _workflows(runner, clone, base)
    if served is not None:
        project = served
        needs_ci = _ci(report, names, found, served.ci_workflow)
        report.step("file", texts.ADD_FILE_KEPT.format(path=served.config_file))
    else:
        ci = found[0] if found else CI_FILE
        needs_ci = _ci(report, names, found, ci)
        text = _render(machine, repo, slug, clone, base, ci)
        if file.exists():
            text = file.read_text(encoding="utf-8")
            report.step("file", texts.ADD_FILE_KEPT.format(path=file))
        else:
            file.parent.mkdir(parents=True, exist_ok=True)
            _write(file, text)
            report.step("file", texts.ADD_FILE_WRITTEN.format(path=file))
        project = _listed(machine, slug, file, text).project(slug)
    _labels(runner, project, report)
    if served is not None:
        report.step(
            "machine", texts.ADD_ALREADY_LISTED.format(slug=slug, file=machine.file)
        )
    else:
        _inscribe(machine.file, slug, file)
        report.step("machine", texts.ADD_LISTED.format(slug=slug, file=machine.file))
    if kept:
        path = machine.shared.state_file
        report.step("settings", texts.ADD_SETTINGS_KEPT.format(repo=repo, path=path))
    _trust(project.repo_dir, report)
    _welcome(runner, machine, project, needs_ci, report)
    return report


def _settings_kept(machine: Machine, repo: str, slug: str) -> bool:
    """True: the state file holds settings of `slug` set for `repo`, which
    apply again; Refused when they were another repository's or one it
    does not name; False: none."""
    path = machine.shared.state_file
    state = state_file.load(path)
    if slug not in state_file.set_slugs(state):
        return False
    whose = state.repos.get(slug)
    if whose is not None and whose.lower() == repo.lower():
        return True
    raise Refused(
        texts.SLUG_SETTINGS_OF_ANOTHER.format(
            path=path, slug=slug, whose=whose or texts.SETTINGS_UNNAMED, repo=repo
        )
    )


def _forget(path: Path, slug: str) -> bool:
    """The state file without `slug`'s settings; False: it had none."""
    if slug not in state_file.set_slugs(state_file.load(path)):
        return False
    state_file.update(path, lambda now: state_file.forget_project(now, slug))
    return True


def _trust(clone: Path, report: Report) -> None:
    """Claude Code's trust of the main clone: its worktrees inherit it."""
    given = claude_trust.trust(clone)
    if given is Trust.GIVEN:
        report.step("trust", texts.ADD_TRUST_GIVEN.format(path=clone))
    elif given is Trust.ALREADY:
        report.step("trust", texts.ADD_TRUST_ALREADY.format(path=clone))
    else:
        why = texts.TRUST_WHY[given.value].format(file=claude_trust.config_file())
        report.step("trust", texts.ADD_TRUST_NOT_GIVEN.format(why=why))
        report.left.append(texts.ADD_LEFT_TRUST.format(path=clone))


def _welcome(
    runner: Runner, machine: Machine, project: Settings, needs_ci: bool, report: Report
) -> None:
    try:
        welcomed = welcome(runner, machine, project, needs_ci)
    except (CommandError, OSError) as exc:
        report.step("welcome", texts.ADD_WELCOME_FAILED.format(error=exc))
        report.left.append(texts.ADD_LEFT_WELCOME)
        report.failed = True
        return
    if welcomed.state is State.OPENED:
        report.step("welcome", texts.ADD_WELCOME_OPENED.format(url=welcomed.url))
    elif welcomed.state is State.OPEN:
        report.step("welcome", texts.ADD_WELCOME_OPEN.format(url=welcomed.url))
    elif welcomed.state is State.PUBLIC:
        report.step(
            "welcome", texts.ADD_WELCOME_PUBLIC.format(repo=project.github_repo)
        )
        report.left.append(texts.ADD_LEFT_PUBLIC)
    else:
        report.step("welcome", texts.ADD_WELCOME_NOTHING)
    report.left.extend(welcomed.left)


def remove(runner: Runner, machine: Machine, slug: str) -> str:
    path = machine.shared.state_file
    if slug not in machine.slugs and _forget(path, slug):
        return texts.ONLY_SETTINGS_FORGOTTEN.format(slug=slug, path=path)
    project = machine.project(slug)
    state_file.load(path)  # a file that cannot be read: nothing done
    if len(machine.projects) == 1:
        raise Refused(texts.LAST_PROJECT.format(slug=slug))
    tmux = Tmux(runner, project.tmux_session, project.tmux_socket)
    running = [
        n
        for w in tmux.list_windows()
        if (n := project.conventions.spec_of_window(w.name)) is not None
    ]
    if running:
        raise Refused(
            texts.WORKER_RUNNING.format(
                slug=slug, specs=", ".join(f"{slug}#{n}" for n in sorted(running))
            )
        )
    before = machine.file.read_text(encoding="utf-8")
    _write(machine.file, _without(before, slug, machine.file))
    _loads_or_restore(machine.file, before)
    said = texts.PROJECT_REMOVED.format(
        slug=slug,
        file=machine.file,
        clone=project.repo_dir,
        project_file=project.config_file,
    )
    if _forget(path, slug):
        said += "\n" + texts.SETTINGS_FORGOTTEN.format(slug=slug, path=path)
    return said


def follow(machine: Machine, files: Mapping[str, str]) -> list[str]:
    """After a machine's self-update (`files`: what gave each project's
    file): a project whose file `project add` wrote in the machine's folder,
    now installed from its own repository, is pointed at that installed copy
    — its repository's file is the one read from then on."""
    said = []
    folder = machine.file.parent / FOLDER
    for project in machine.projects:
        given = files.get(project.slug, LISTED)
        if given.startswith(LISTED) or folder not in project.config_file.parents:
            continue
        copy = (
            machine.shared.install_dir
            / "current"
            / "projects"
            / project.slug
            / project.config_in_repo
        )
        before = machine.file.read_text(encoding="utf-8")
        try:
            _write(machine.file, _pointed(before, project.slug, copy, machine.file))
            _loads_or_restore(machine.file, before)
        except Refused as exc:
            said.append(texts.NOT_FOLLOWED.format(slug=project.slug, error=exc))
            continue
        said.append(
            texts.FOLLOWED.format(
                slug=project.slug, path=copy, written=project.config_file
            )
        )
    return said


def _served(machine: Machine, repo: str) -> Settings | None:
    for project in machine.projects:
        if project.github_repo.lower() == repo.lower():
            return project
    return None


def _config_name() -> str:
    """The project file's name, as its template names it in its repository."""
    said = re.search(
        r'^config_in_repo = "([^"]+)"$', TEMPLATE.read_text(encoding="utf-8"), re.M
    )
    assert said is not None, f"{TEMPLATE} names no config_in_repo"
    return said[1]


def _toml(value: object) -> str:
    """A TOML value: a JSON string or list of strings is one."""
    return json.dumps(value, ensure_ascii=False)


def _render(
    machine: Machine,
    repo: str,
    slug: str,
    clone: Path,
    base: str,
    ci: str | None,
) -> str:
    """The project file: the template, filled. Its deny rules are the
    template's, then every other one of the machine's projects."""
    template = TEMPLATE.read_text(encoding="utf-8")
    shared = machine.shared
    values: dict[str, str] = {
        "repo": repo,
        "slug": slug,
        "operator_login": _toml(shared.operator_login),
        "worker_logins": _toml(list(shared.worker_logins)),
        "repo_dir": _toml(str(clone)),
        "base_branch": _toml(base),
        "ci_workflow": _toml(ci or CI_FILE),
        "denied_too": "",
    }
    defaults = tomllib.loads(FIELD.sub(lambda m: values[m[1]], template))
    denied = list(defaults["workers"]["disallowed_tools"])
    more: list[str] = []
    for project in machine.projects:
        for rule in project.disallowed_tools:
            if rule not in denied and rule not in more:
                more.append(rule)
    values["denied_too"] = "".join(f"    {_toml(rule)},\n" for rule in more)
    return FIELD.sub(lambda m: values[m[1]], template)


def _listed(machine: Machine, slug: str, file: Path, text: str) -> Machine:
    """The machine with the project listed last, as its load would see it:
    a name shared with another project is refused, with the remedy."""
    data = read(machine.file)
    data["project"] = [*data["project"], {"slug": slug, "file": str(file)}]

    def project_data(path: Path) -> dict[str, Any]:
        return tomllib.loads(text) if path == file else read(path)

    try:
        return parse_machine(data, machine.file, os.environ, project_data)
    except (ConfigError, tomllib.TOMLDecodeError) as exc:
        raise Refused(texts.NAMES_SHARED.format(error=exc)) from exc


def _token(machine: Machine, repo: str, report: Report) -> None:
    path = machine.shared.worker_token_file
    status = worker_token.reach(path, repo)
    if status is None:
        why = worker_token.missing(path)
        report.step("token", texts.ADD_NO_TOKEN.format(why=why))
        report.left.append(texts.ADD_LEFT_TOKEN.format(path=path, repo=repo))
    elif status == 200:
        report.step("token", texts.ADD_TOKEN_REACHES.format(repo=repo))
    else:
        raise Refused(
            texts.TOKEN_DOES_NOT_REACH.format(
                path=path, repo=repo, status=status or "unreachable"
            )
        )


def _origin(runner: Runner, clone: Path) -> str:
    result = runner(["git", "-C", str(clone), "config", "--get", "remote.origin.url"])
    return result.stdout.strip() if result.ok else ""


def _is_of(url: str, repo: str) -> bool:
    """A remote URL of `repo` on GitHub: https, ssh or scp-like."""
    path = re.sub(r"^(?:https://|ssh://git@|git@)github\.com[:/]", "", url)
    return path != url and path.removesuffix(".git").lower() == repo.lower()


def _clone(runner: Runner, repo: str, clone: Path, report: Report) -> None:
    if clone.exists() and any(clone.iterdir()):
        url = _origin(runner, clone)
        if not url:
            raise Refused(texts.FOLDER_IN_THE_WAY.format(path=clone, repo=repo))
        if not _is_of(url, repo):
            raise Refused(texts.CLONE_OF_ANOTHER.format(path=clone, url=url, repo=repo))
        checked(
            runner(["git", "-C", str(clone), "fetch", "--quiet", "origin"]),
            f"git fetch origin in {clone}",
        )
        report.step("clone", texts.ADD_ALREADY_CLONED.format(path=clone))
        return
    clone.parent.mkdir(parents=True, exist_ok=True)
    result = runner(
        ["git", "clone", "--quiet", f"https://github.com/{repo}.git", str(clone)]
    )
    if not result.ok:
        raise Refused(
            texts.CLONE_FAILED.format(
                repo=repo, path=clone, error=(result.stderr or result.stdout).strip()
            )
        )
    report.step("clone", texts.ADD_CLONED.format(path=clone))


def _base_branch(runner: Runner, clone: Path) -> str:
    """The repository's default branch, as its clone's `origin/HEAD` says."""
    where = str(clone)
    head = ["git", "-C", where, "symbolic-ref", "--short", "refs/remotes/origin/HEAD"]
    result = runner(head)
    if not result.ok:
        checked(
            runner(["git", "-C", where, "remote", "set-head", "origin", "--auto"]),
            f"git remote set-head origin --auto in {clone}",
        )
        result = runner(head)
    return checked(result, f"origin/HEAD in {clone}").strip().removeprefix("origin/")


def _workflows(runner: Runner, clone: Path, base: str) -> tuple[list[str], list[str]]:
    """The workflows of the base branch, and those that run on pull
    requests, by name."""
    where, ref = str(clone), f"origin/{base}"
    listed = runner(
        ["git", "-C", where, "ls-tree", "--name-only", ref, f"{WORKFLOWS}/"]
    )
    if not listed.ok:
        return [], []
    names = sorted(
        Path(line).name
        for line in listed.stdout.splitlines()
        if line.endswith((".yml", ".yaml"))
    )
    found = []
    for name in names:
        shown = runner(["git", "-C", where, "show", f"{ref}:{WORKFLOWS}/{name}"])
        if shown.ok and _on_pull_request(shown.stdout):
            found.append(name)
    return names, found


#: A workflow's top-level `on:` key (YAML 1.1 reads a bare `on` as true).
ON = re.compile(r"""(?:on|"on"|'on'|true)\s*:(.*)""")


def _on_pull_request(workflow: str) -> bool:
    """`pull_request` among the workflow's triggers: in its `on:` key, never
    in a job's `if:` or a step."""
    triggers: list[str] = []
    inside = False
    for raw in workflow.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not line[0].isspace():
            key = ON.fullmatch(line)
            inside = key is not None
            if key is not None:
                triggers.append(key[1])
        elif inside:
            triggers.append(line)
    return ON_PULL_REQUEST.search("\n".join(triggers)) is not None


def _ci(report: Report, names: Sequence[str], found: Sequence[str], ci: str) -> bool:
    """Say the CI; True: no workflow runs on pull requests, the welcome
    pull request brings the template."""
    if ci in found:
        among = texts.ADD_CI_AMONG.format(names=", ".join(found)) if found[1:] else ""
        report.step("ci", texts.ADD_CI.format(ci=ci, among=among))
        return False
    if found:
        report.step("ci", texts.ADD_CI_OTHER.format(ci=ci, found=", ".join(found)))
        report.left.append(texts.ADD_LEFT_CI_NAME.format(ci=ci, found=found[0]))
        return False
    path = f"{WORKFLOWS}/{ci}"
    if ci in names:  # there, but not on pull requests: never overwritten
        report.step("ci", texts.ADD_CI_NOT_ON_PULLS.format(path=path))
        report.left.append(texts.ADD_LEFT_CI_ON_PULLS.format(path=path))
        return False
    report.step("ci", texts.ADD_CI_TEMPLATE.format(path=path))
    report.left.append(texts.ADD_LEFT_CI_TEMPLATE.format(path=path))
    return True


def factory_labels(project: Settings) -> list[str]:
    """Every label the factory puts or reads on the project's issues."""
    natures = project.natures
    names = [
        project.ready_label,
        project.launch_label,
        project.priority_label,
        project.star_label,
        project.progress_label,
        project.human_label,
        natures.spec,
        natures.ticket,
        natures.bug,
        natures.task,
        natures.idea,
        project.merge_queue.testing_label,
        project.merge_queue.off_label,
        *(f"{project.level.model_prefix}{m}" for m in project.level.models),
        *(f"{project.level.effort_prefix}{e}" for e in EFFORTS),
    ]
    return list(dict.fromkeys(names))


def _labels(runner: Runner, project: Settings, report: Report) -> None:
    repo = project.github_repo
    listed = runner(
        ["gh", "label", "list", "--repo", repo, "--limit", "1000",
         "--json", "name", "--jq", ".[].name"]
    )  # fmt: skip
    if not listed.ok:
        error = (listed.stderr or listed.stdout).strip()
        report.step("labels", texts.ADD_LABELS_UNREAD.format(error=error))
        report.left.append(texts.ADD_LEFT_LABELS)
        report.failed = True
        return
    there = set(listed.stdout.splitlines())
    wanted = factory_labels(project)
    missing = [name for name in wanted if name not in there]
    failed = []
    for name in missing:
        if not runner(["gh", "label", "create", name, "--repo", repo]).ok:
            failed.append(name)
    created = len(missing) - len(failed)
    if not missing:
        report.step("labels", texts.ADD_LABELS_ALL.format(count=len(wanted)))
    else:
        report.step(
            "labels",
            texts.ADD_LABELS.format(created=created, there=len(wanted) - len(missing)),
        )
    if failed:
        report.left.append(texts.ADD_LABELS_FAILED.format(names=", ".join(failed)))
        report.failed = True


def _write(path: Path, text: str) -> None:
    """Written beside, then renamed over: never half-written."""
    tmp = path.parent / f".{path.name}.{os.getpid()}"
    tmp.write_text(text, encoding="utf-8")
    if path.exists():
        tmp.chmod(path.stat().st_mode & 0o777)
    tmp.replace(path)


def _loads_or_restore(machine_file: Path, before: str) -> None:
    """The machine file as written must load, or it is put back."""
    try:
        parse_machine(read(machine_file), machine_file, os.environ)
    except (ConfigError, tomllib.TOMLDecodeError) as exc:
        _write(machine_file, before)
        raise Refused(texts.MACHINE_NOT_WRITTEN.format(error=exc)) from exc


def _inscribe(machine_file: Path, slug: str, file: Path) -> None:
    """`[[project]]` after the file's last one, `file` beside the machine's."""
    before = machine_file.read_text(encoding="utf-8")
    lines = before.splitlines()
    blocks = _blocks(lines)
    entry = [
        "",
        "[[project]]",
        f"slug = {_toml(slug)}",
        f"file = {_toml(str(file.relative_to(machine_file.parent)))}",
    ]
    at = blocks[-1][1] if blocks else len(lines)
    _write(machine_file, "\n".join([*lines[:at], *entry, *lines[at:]]) + "\n")
    _loads_or_restore(machine_file, before)


def _blocks(lines: Sequence[str]) -> list[tuple[int, int]]:
    """Each `[[project]]` table: its header's line and the line after its
    last key — its trailing blanks and comments are the next table's."""
    blocks = []
    for start, line in enumerate(lines):
        if line.strip() != "[[project]]":
            continue
        end = start + 1
        for i in range(start + 1, len(lines)):
            text = lines[i].strip()
            if text.startswith("["):
                break
            if text and not text.startswith("#"):
                end = i + 1
        blocks.append((start, end))
    return blocks


def _block_of(lines: Sequence[str], slug: str) -> tuple[int, int] | None:
    for start, end in _blocks(lines):
        body = tomllib.loads("\n".join(lines[start + 1 : end]))
        if body.get("slug") == slug:
            return start, end
    return None


def _pointed(text: str, slug: str, path: Path, machine_file: Path) -> str:
    """The machine file, the project's `file` naming `path`."""
    lines = text.splitlines()
    block = _block_of(lines, slug)
    if block is None:
        raise Refused(texts.ENTRY_NOT_FOUND.format(slug=slug, file=machine_file))
    start, end = block
    for i in range(start + 1, end):
        if re.match(r"\s*file\s*=", lines[i]):
            lines[i] = f"file = {_toml(str(path))}"
    return "\n".join(lines) + "\n"


def _without(text: str, slug: str, machine_file: Path) -> str:
    """The machine file without the project's `[[project]]` table, nor the
    blank line before it."""
    lines = text.splitlines()
    block = _block_of(lines, slug)
    if block is None:
        raise Refused(texts.ENTRY_NOT_FOUND.format(slug=slug, file=machine_file))
    start, end = block
    if start > 0 and not lines[start - 1].strip():
        start -= 1
    elif end < len(lines) and not lines[end].strip():
        end += 1
    return "\n".join([*lines[:start], *lines[end:]]) + "\n"
