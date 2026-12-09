"""One machine, several projects (spec tracerworks-dev#3).

A MACHINE FILE says once what the projects of a machine share — its paths,
workshop, alerts, Claude quota and billing, history, the workers' slice, the
operator, their one GitHub token, the limit on chantiers in flight
(`settings.MACHINE_KEYS`) — and lists the projects, each by a slug and its
own project file:

    [[project]]
    slug = "shop"
    file = "~/.local/share/tracerworks/current/shop/tracerworks.toml"

A file is a machine's when it lists `[[project]]`; any other is a project
file alone, which loads as it always did: a machine of one, its slug its
repository's name. A relative `file` is the machine file's neighbour.

Each project loads into the `Settings` of before, the machine's values in
it: the modules keep their signatures. What would let two projects meet is
refused at load — a collision made impossible rather than rare: two projects
sharing a tmux session, a worktree root, a cache or a repository, or whose
workers' scopes (`scope_prefix` + `window_prefix`) begin one another — the
scans read every process's scope by that prefix.

A chantier is `(project, n)`: `<slug>#<n>` on the command line and at the
door, `<n>` alone where the machine serves one project.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from itertools import combinations
from pathlib import Path
from typing import Any

from tracerworks import texts
from tracerworks.conventions import Scopes
from tracerworks.errors import Refused
from tracerworks.settings import (
    SLUG,
    ConfigError,
    Listing,
    Settings,
    config_path,
    read,
)
from tracerworks.settings import parse as parse_project

#: A chantier as a person names it: `12`, or `shop#12`.
CHANTIER = re.compile(rf"(?:(?P<slug>{SLUG.pattern})#)?(?P<n>[0-9]+)")


@dataclass(frozen=True)
class Machine:
    """The projects one tracerworks serves, each with the machine's values."""

    file: Path
    projects: tuple[Settings, ...]

    @classmethod
    def alone(cls, settings: Settings) -> Machine:
        return cls(settings.config_file, (settings,))

    @property
    def listed(self) -> bool:
        """Its projects are listed by a machine file — not a project file
        alone: its install is a machine's, even with one project."""
        return self.file != self.projects[0].config_file

    @property
    def several(self) -> bool:
        """More than one project: each says its name, `<n>` alone is not enough."""
        return len(self.projects) > 1

    @property
    def slugs(self) -> tuple[str, ...]:
        return tuple(p.slug for p in self.projects)

    @property
    def scopes(self) -> Scopes:
        """Its workers' scopes, each given to its project."""
        return Scopes(tuple((p.slug, p.conventions) for p in self.projects))

    @property
    def shared(self) -> Settings:
        """The machine's values, which every project carries: its first."""
        return self.projects[0]

    def project(self, slug: str) -> Settings:
        for project in self.projects:
            if project.slug == slug:
                return project
        raise Refused(
            texts.NO_SUCH_PROJECT.format(slug=slug, slugs=", ".join(self.slugs))
        )

    def chantier(self, n: int, named: str | None, restricted: str | None) -> Settings:
        """The project of chantier #n, `named` by `<slug>#<n>` or by
        `--project` (`restricted`); `<n>` alone holds on one project only."""
        if named is not None and restricted is not None and named != restricted:
            raise Refused(
                texts.NOT_OF_PROJECT.format(slug=named, n=n, project=restricted)
            )
        slug = named or restricted
        if slug is not None:
            return self.project(slug)
        return self._only(f"#{n}", n)

    def named(self, text: str) -> tuple[Settings, str]:
        """`<slug>#<thing>`, or `<thing>` alone on one project (a pull
        request's number, a workflow's file): its project, and the thing."""
        slug, hash_, thing = text.partition("#")
        if hash_:
            return self.project(slug), thing
        return self._only(f"#{text}" if text.isdigit() else text, text), text

    def _only(self, what: str, thing: object) -> Settings:
        if len(self.projects) == 1:
            return self.projects[0]
        choices = ", ".join(f"{slug}#{thing}" for slug in self.slugs)
        raise Refused(texts.WHICH_ONE.format(what=what, choices=choices))


def parse(
    data: dict[str, Any],
    source: Path,
    env: Mapping[str, str],
    read: Callable[[Path], dict[str, Any]] | None = None,
) -> Machine:
    """A machine file — or a project file alone, a machine of one. `read`
    reads each project file the machine lists."""
    if "project" not in data:
        return _tool_deploys(Machine.alone(parse_project(data, source, env)))
    entries = data["project"]
    if not isinstance(entries, list) or not all(
        isinstance(e, dict) and set(e) == {"slug", "file"} for e in entries
    ):
        raise ConfigError(f"{source}: [[project]] must be tables of slug and file")
    if not entries:
        raise ConfigError(f"{source}: [[project]] lists no project")
    shared = {k: v for k, v in data.items() if k != "project"}
    listed = read or _listed(source)
    projects: list[Settings] = []
    for entry in entries:
        slug, file = entry["slug"], entry["file"]
        if not isinstance(slug, str) or not SLUG.fullmatch(slug):
            raise ConfigError(
                f"{source}: [[project]] slug {slug!r} must be lowercase letters,"
                " digits and dashes, a letter or digit first"
            )
        if slug in (p.slug for p in projects):
            raise ConfigError(f"{source}: [[project]] slug {slug!r} is listed twice")
        if not isinstance(file, str) or not file.strip():
            raise ConfigError(f"{source}: [[project]] file must be a non-empty string")
        path = _beside(source, file)
        project = parse_project(listed(path), path, env, Listing(slug, shared, source))
        # its place: its pastel while none is chosen (spec tracerworks-dev#157)
        projects.append(replace(project, place=len(projects)))
    _apart(projects, source)
    return _tool_deploys(Machine(source, tuple(projects)))


def _tool_deploys(machine: Machine) -> Machine:
    """The tool's installation is the deployment of one project only (spec
    tracerworks-dev#38): the one whose repository the tool comes from —
    `[install] tool_repo_dir`, else the first project's."""
    first = machine.projects[0]
    tool = (first.tool_repo.dir if first.tool_repo else first.repo_dir).resolve()
    for p in machine.projects:
        if p.deploy_install and p.repo_dir.resolve() != tool:
            raise ConfigError(
                f"{p.config_file}: [github] deploy_install: the tool installed on"
                f" this machine comes from {tool}, not from {p.github_repo}"
                f" ({p.repo_dir}) — its installation is not this project's"
                " deployment"
            )
    return machine


def _beside(source: Path, file: str) -> Path:
    path = Path(file).expanduser()
    return path if path.is_absolute() else source.parent / path


def _listed(source: Path) -> Callable[[Path], dict[str, Any]]:
    def listed(path: Path) -> dict[str, Any]:
        return read(path, f"no such project file (listed in {source})")

    return listed


def _apart(projects: Sequence[Settings], source: Path) -> None:
    """No two projects share a name the tool finds a worker by."""
    for a, b in combinations(projects, 2):
        pair = f"{source}: {a.slug} and {b.slug}"
        if a.github_repo == b.github_repo:
            raise ConfigError(f"{pair} serve the same repository {a.github_repo}")
        if a.tmux_session == b.tmux_session:
            raise ConfigError(
                f"{pair} share [workers] tmux_session: {a.tmux_session!r}"
            )
        first, second = a.conventions.unit_prefix, b.conventions.unit_prefix
        if first.startswith(second) or second.startswith(first):
            raise ConfigError(
                f"{pair}: their workers' scopes begin {first!r} and {second!r}"
                " ([workers] scope_prefix and window_prefix) — neither may begin"
                " the other"
            )
        for name, mine, theirs in (
            ("[workers] worktree_root", a.worktree_root, b.worktree_root),
            ("[paths] cache_dir", a.cache_dir, b.cache_dir),
        ):
            if mine == theirs or mine in theirs.parents or theirs in mine.parents:
                raise ConfigError(
                    f"{pair} share {name}: {str(mine)!r} and {str(theirs)!r} —"
                    " each its own, neither inside the other"
                )


def load(explicit: str | None = None, env: Mapping[str, str] | None = None) -> Machine:
    """The machine `--config`, else `$TRACERWORKS_CONFIG`, names — or the
    project file alone it names."""
    env = os.environ if env is None else env
    path = config_path(explicit, env)
    return parse(read(path), path, env)
