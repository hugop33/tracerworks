"""`tracerworks project add <owner/repo>` puts a repository on the machine
(spec tracerworks-dev#9, ticket #10): the workers' token checked, the clone,
the project file — the public example's defaults, names drawn from the slug,
its CI found —, the factory's labels, the project listed in the machine file.
Each step is said; a second pass breaks nothing and doubles nothing.

`tracerworks project remove <slug>` takes it off the machine, its repository and
clone untouched, refused while one of its workers runs.

Judged by what they leave: the clone, the files, the labels on GitHub, the
machine as it loads — and the report.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.tracerworks.fakes import FIXTURES
from tests.tracerworks.project_world import World, git, make_world
from tracerworks import worker_token
from tracerworks.cli import EXIT_OK, EXIT_REFUSED
from tracerworks.runtime.tmux import WINDOW_FORMAT
from tracerworks.state_file import State, assign_project, load, save

CI = """name: ci
on:
  pull_request:
  push:
    branches: [main]
jobs: {}
"""
DEPLOY = "name: deploy\non:\n  push:\n    branches: [main]\njobs: {}\n"

#: The factory's labels, as the project file it writes names them.
LABELS = [
    "ready-for-agent",
    "to-launch",
    "priority",
    "starred",
    "in-progress",
    "needs-human",
    "spec",
    "ticket",
    "bug",
    "task",
    "idea",
    "merge-queue-testing",
    "skip-queue",
    "model-opus",
    "model-sonnet",
    "effort-low",
    "effort-medium",
    "effort-high",
    "effort-xhigh",
    "effort-max",
]


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    return make_world(tmp_path, monkeypatch)


def written(world: World, slug: str = "shop") -> Path:
    return world.machine_file.parent / "projects" / slug / "tracerworks.toml"


def test_a_blank_repository_is_cloned_filed_labelled_and_listed(world: World) -> None:
    world.github(
        "owner/shop",
        {".github/workflows/ci.yml": CI, ".github/workflows/deploy.yml": DEPLOY},
    )
    world.labels["owner/shop"] = ["bug", "custom"]

    code, out, err = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK, err
    clone = world.dev / "shop"
    assert git(clone, "config", "--get", "remote.origin.url") == (
        "https://github.com/owner/shop.git"
    )
    assert (clone / "README.md").read_text(encoding="utf-8") == "hello\n"
    # the labels: the missing ones created, the existing ones untouched
    assert world.created_labels("owner/shop") == [n for n in LABELS if n != "bug"]
    assert world.labels["owner/shop"][:2] == ["bug", "custom"]
    # listed: the machine loads it, its names its own
    machine = world.machine()
    assert machine.slugs == ("owner", "other", "shop")
    shop = machine.project("shop")
    assert shop.config_file == written(world)
    assert shop.github_repo == "owner/shop"
    assert shop.repo_dir == clone
    assert (shop.remote, shop.base_branch) == ("origin", "main")
    assert shop.tmux_session == "shop"
    assert shop.conventions.unit_prefix.startswith("shop-")
    assert shop.worktree_root == Path("~/.agent-worktrees-shop").expanduser()
    assert shop.cache_dir == Path("~/.cache/tracerworks/shop").expanduser()
    assert shop.ci_workflow == "ci.yml"
    assert shop.runner_name == ""
    assert shop.project_in_flight == 1
    # the machine's trust, and every rule its projects deny, carried
    assert shop.operator_login == "operator-login"
    assert {"mcp__database", "Read(~/corpus/**)", "Bash(gh secret*)"} <= set(
        shop.disallowed_tools
    )
    # the report: each step
    assert out.splitlines() == [
        "project add owner/shop — slug shop",
        "  token: the workers' token reaches owner/shop",
        f"  clone: cloned into {clone}",
        "  ci: ci.yml runs on pull requests",
        f"  file: written: {written(world)}",
        f"  labels: {len(LABELS) - 1} created, 1 there already",
        f"  machine: shop listed in {world.machine_file}",
        f"  trust: Claude Code trusts {clone} now, and its worktrees with it",
        "  welcome: opened https://github.com/owner/shop/pull/1: the merge queue"
        " takes it once its CI is green",
        "Left to do: nothing.",
    ]


def test_a_second_pass_breaks_nothing_and_doubles_nothing(world: World) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    assert world.tracerworks("project", "add", "owner/shop")[0] == EXIT_OK
    machine_text = world.machine_file.read_text(encoding="utf-8")
    written(world).write_text(
        written(world)
        .read_text(encoding="utf-8")
        .replace('model = "opus"', 'model = "sonnet"'),
        encoding="utf-8",
    )
    file_text = written(world).read_text(encoding="utf-8")
    created = len(world.fake.ran("gh", "label", "create"))

    code, out, err = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK, err
    assert world.machine_file.read_text(encoding="utf-8") == machine_text
    assert written(world).read_text(encoding="utf-8") == file_text  # kept, edited
    assert len(world.fake.ran("gh", "label", "create")) == created
    assert world.labels["owner/shop"] == LABELS
    clone = world.dev / "shop"
    assert out.splitlines()[2:] == [
        f"  clone: already cloned: {clone} (fetched)",
        "  ci: ci.yml runs on pull requests",
        f"  file: already there, kept as it is: {written(world)}",
        f"  labels: all {len(LABELS)} there already",
        f"  machine: shop already listed in {world.machine_file}",
        f"  trust: Claude Code trusts {clone} already",
        "  welcome: already open: https://github.com/owner/shop/pull/1",
        "Left to do: nothing.",
    ]
    assert len(world.pulls) == 1


def test_a_label_that_appeared_since_is_the_only_one_created(world: World) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    world.tracerworks("project", "add", "owner/shop")
    world.labels["owner/shop"].remove("starred")

    code, out, _ = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK
    assert world.created_labels("owner/shop")[-1] == "starred"
    assert f"  labels: 1 created, {len(LABELS) - 1} there already" in out


def test_without_a_ci_on_pull_requests_it_is_said_and_left_to_do(
    world: World,
) -> None:
    world.github("owner/shop", {".github/workflows/deploy.yml": DEPLOY})

    code, out, err = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK, err
    assert world.machine().project("shop").ci_workflow == "ci.yml"
    lines = out.splitlines()
    assert (
        "  ci: no workflow runs on pull requests: the welcome pull request brings a"
        " template, .github/workflows/ci.yml"
    ) in lines
    assert lines[-2:] == [
        "Left to do:",
        "  - the CI template .github/workflows/ci.yml: complete it with the"
        " project's checks",
    ]
    assert ".github/workflows/ci.yml" in world.branch_files(
        "owner/shop", "tracerworks/welcome"
    )


def test_of_several_ci_workflows_the_first_by_name_and_it_is_said(
    world: World,
) -> None:
    world.github(
        "owner/shop",
        {
            ".github/workflows/tests.yml": CI,
            ".github/workflows/lint.yaml": "on: [push, pull_request]\njobs: {}\n",
            ".github/workflows/bots.yml": "on: pull_request_target\njobs: {}\n",
            ".github/workflows/quiet.yml": "on:\n  push:\n# pull_request:\njobs: {}\n",
        },
    )

    code, out, _ = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK
    assert world.machine().project("shop").ci_workflow == "lint.yaml"
    assert "  ci: lint.yaml runs on pull requests (of lint.yaml, tests.yml)" in out


def test_the_slug_comes_from_the_name_or_from_slug(world: World) -> None:
    world.github("owner/My.Shop_v2", {".github/workflows/ci.yml": CI})

    code, _, err = world.tracerworks("project", "add", "owner/My.Shop_v2")

    assert code == EXIT_OK, err
    assert world.machine().project("my-shop-v2").repo_dir == world.dev / "My.Shop_v2"

    world.github("owner/blog", {".github/workflows/ci.yml": CI})
    code, _, err = world.tracerworks("project", "add", "owner/blog", "--slug", "words")
    assert code == EXIT_OK, err
    assert world.machine().project("words").tmux_session == "words"


@pytest.mark.parametrize(
    ("argv", "said"),
    [
        # a slug another repository holds
        (
            ["owner/shop", "--slug", "other"],
            "the slug 'other' is other/repo's on this machine — choose another:"
            " --slug <slug>",
        ),
        # a name drawn from the slug another project holds: its tmux session
        (
            ["owner/shop", "--slug", "widgets"],
            "share [workers] tmux_session: 'widgets' — choose another slug:"
            " --slug <slug>",
        ),
        (["owner/shop", "--slug", "Shop"], "slug 'Shop': lowercase letters,"),
        (["owner"], "'owner' is not a repository: <owner>/<name>"),
        # a repository already served, under another slug
        (
            ["owner/repo", "--slug", "again"],
            "owner/repo is already on this machine, as owner",
        ),
    ],
)
def test_a_collision_or_a_bad_name_is_refused_before_anything_is_made(
    world: World, argv: list[str], said: str
) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    before = world.machine_file.read_text(encoding="utf-8")

    code, _, err = world.tracerworks("project", "add", *argv)

    assert code == EXIT_REFUSED
    assert said in err
    assert world.machine_file.read_text(encoding="utf-8") == before
    assert not (world.dev / "shop").exists()
    assert not (world.machine_file.parent / "projects").exists()
    assert world.fake.ran("gh", "label") == []


def token_file(world: World) -> Path:
    return world.root / "worker.token"


def test_a_token_that_does_not_reach_the_repository_is_refused_with_its_remedy(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    path = token_file(world)
    asked: list[str] = []

    def fetch(url: str, token: str) -> int:
        asked.append(url)
        return 404

    monkeypatch.setattr(worker_token, "fetch_status", fetch)

    code, _, err = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_REFUSED
    assert asked == ["https://api.github.com/repos/owner/shop"]
    assert f"the workers' GitHub token {path} does not reach owner/shop" in err
    assert "HTTP 404" in err
    assert "give it access to owner/shop" in err
    assert not (world.dev / "shop").exists()
    assert world.machine().slugs == ("owner", "other")


def test_a_token_that_reaches_the_repository_is_said(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    token_file(world)
    monkeypatch.setattr(worker_token, "fetch_status", lambda url, token: 200)

    code, out, _ = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK
    assert "  token: the workers' token reaches owner/shop" in out


def test_a_folder_in_the_way_of_the_clone_stops_before_the_machine_lists_it(
    world: World,
) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    world.github("someone/shop")
    git(world.root, "clone", "--quiet", "https://github.com/someone/shop.git",
        str(world.dev / "shop"))  # fmt: skip

    code, _, err = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_REFUSED
    assert (
        f"{world.dev / 'shop'} is a clone of https://github.com/someone/shop.git,"
        " not of owner/shop: move it away, then run again"
    ) in err
    assert world.machine().slugs == ("owner", "other")


def test_a_machine_of_a_project_file_alone_is_told_how_to_list_projects(
    world: World,
) -> None:
    world.machine_file.write_text(
        (FIXTURES / "project.toml").read_text(encoding="utf-8"), encoding="utf-8"
    )

    code, _, err = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_REFUSED
    assert "a machine file lists the projects ([[project]])" in err


# --- remove ---


def windows(world: World, *names: str) -> None:
    text = "".join(f"{name}\tclaude\t0\tclaude\n" for name in names)
    world.fake.answer(
        "tmux", "list-windows", "-t", "=shop", "-F", WINDOW_FORMAT, stdout=text
    )


def test_remove_takes_the_project_off_the_machine_only(world: World) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    before = world.machine_file.read_text(encoding="utf-8")
    world.tracerworks("project", "add", "owner/shop")
    windows(world, "editor")
    gh_before = len(world.fake.ran("gh"))

    code, out, err = world.tracerworks("project", "remove", "shop")

    assert code == EXIT_OK, err
    assert world.machine().slugs == ("owner", "other")
    assert world.machine_file.read_text(encoding="utf-8") == before
    assert (world.dev / "shop" / "README.md").exists()  # the clone stays
    assert written(world).exists()  # and its file
    assert out.splitlines() == [
        f"shop taken off {world.machine_file}: its repository, its clone"
        f" {world.dev / 'shop'}, its file {written(world)} and its history"
        " stay; tracerworks self-update drops its file from the installed copy",
    ]
    assert len(world.fake.ran("gh")) == gh_before  # GitHub untouched


def test_remove_is_refused_while_one_of_its_workers_runs(world: World) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    world.tracerworks("project", "add", "owner/shop")
    listed = world.machine_file.read_text(encoding="utf-8")
    windows(world, "editor", "worker-12")

    code, _, err = world.tracerworks("project", "remove", "shop")

    assert code == EXIT_REFUSED
    assert "shop has a worker running: shop#12 — stop it first" in err
    assert world.machine_file.read_text(encoding="utf-8") == listed


def test_remove_of_an_unknown_or_the_last_project_is_refused(world: World) -> None:
    code, _, err = world.tracerworks("project", "remove", "nope")
    assert code == EXIT_REFUSED
    assert "no project 'nope' on this machine: owner, other" in err

    windows_of = {"owner": "widgets", "other": "gadgets"}
    for slug, session in windows_of.items():
        world.fake.answer(
            "tmux", "list-windows", "-t", f"={session}", "-F", WINDOW_FORMAT
        )
        if slug == "other":
            code, _, err = world.tracerworks("project", "remove", slug)
            assert code == EXIT_OK, err
    code, _, err = world.tracerworks("project", "remove", "owner")
    assert code == EXIT_REFUSED
    assert "owner is the machine's last project" in err


def test_without_a_token_of_the_workers_it_is_left_to_do(world: World) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    path = token_file(world)
    path.unlink()

    code, out, _ = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK
    assert (
        f"  token: none of the workers' (no workers' GitHub token ({path})): they"
        " will use the machine's authentication"
    ) in out
    assert out.splitlines()[-1] == (
        f"  - the workers' token {path}: none — write a fine-grained token reaching"
        " owner/shop there, or the workers use the machine's gh login"
    )


@pytest.mark.parametrize(
    "workflow",
    [
        # pull_request named in a job's condition, not among the triggers
        "on:\n  push:\njobs:\n  a:\n    if: github.event_name == 'pull_request'\n",
        "on: push\nenv:\n  pull_request: 1\n",
    ],
)
def test_pull_request_outside_the_triggers_is_no_ci(
    world: World, workflow: str
) -> None:
    world.github("owner/shop", {".github/workflows/build.yml": workflow})

    world.tracerworks("project", "add", "owner/shop")

    assert world.machine().project("shop").ci_workflow == "ci.yml"


@pytest.mark.parametrize(
    "workflow",
    [
        "on:\n  pull_request:\n    branches: [main]\n",
        '"on": [push, pull_request]\n',
        "true:\n  pull_request: {}\n",
        "on: pull_request\n",
    ],
)
def test_the_triggers_are_read_in_every_form(world: World, workflow: str) -> None:
    world.github("owner/shop", {".github/workflows/tests.yml": workflow})

    world.tracerworks("project", "add", "owner/shop")

    assert world.machine().project("shop").ci_workflow == "tests.yml"


def test_a_ci_yml_that_does_not_run_on_pull_requests_is_said_never_replaced(
    world: World,
) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": DEPLOY})

    code, out, _ = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK
    lines = out.splitlines()
    assert (
        "  ci: .github/workflows/ci.yml does not run on pull requests: the merge"
        " queue needs it to"
    ) in lines
    assert lines[-1] == (
        "  - .github/workflows/ci.yml: make it run on pull requests (on: pull_request)"
    )
    files = world.branch_files("owner/shop", "tracerworks/welcome")
    assert files[".github/workflows/ci.yml"] == DEPLOY


# --- the state file's settings (spec tracerworks-dev#123) --------------------


def set_for(world: World, slug: str, repo: str | None) -> None:
    """The Settings tab's switch for `slug`, set for `repo` (None: before
    the file named its repository)."""
    state = load(world.state_file)
    on = {"chains.early_start": True}
    save(world.state_file, assign_project(state, slug, on, repo=repo))


def test_remove_forgets_the_project_s_settings(world: World) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    world.tracerworks("project", "add", "owner/shop")
    set_for(world, "shop", "owner/shop")
    set_for(world, "owner", "owner/repo")
    windows(world, "editor")

    code, out, err = world.tracerworks("project", "remove", "shop")

    assert code == EXIT_OK, err
    state = load(world.state_file)
    assert state.projects == {"chains.early_start": {"owner": True}}
    assert state.repos == {"owner": "owner/repo"}
    assert out.splitlines()[-1] == (
        f"shop's settings forgotten from {world.state_file}"
    )


def test_remove_of_a_project_no_longer_served_forgets_its_settings(
    world: World,
) -> None:
    """A project taken off by hand: its lines, set aside by every reader,
    are forgotten by `project remove` — the remedy the readers name."""
    set_for(world, "gone", "owner/gone")
    machine = world.machine_file.read_text(encoding="utf-8")

    code, out, err = world.tracerworks("project", "remove", "gone")

    assert code == EXIT_OK, err
    assert out.splitlines() == [
        f"gone is not on this machine; its settings forgotten from {world.state_file}"
    ]
    assert load(world.state_file) == State()
    assert world.machine_file.read_text(encoding="utf-8") == machine


@pytest.mark.parametrize("recorded", ["owner/old-shop", None])
def test_add_refuses_a_slug_holding_another_repository_s_settings(
    world: World, recorded: str | None
) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    set_for(world, "shop", recorded)
    machine = world.machine_file.read_text(encoding="utf-8")

    code, _, err = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_REFUSED
    whose = recorded or "a repository it does not name"
    assert (
        f"{world.state_file} holds settings of 'shop' set for {whose}, not owner/shop"
        " — tracerworks project remove shop forgets them" in err
    )
    assert world.machine_file.read_text(encoding="utf-8") == machine
    assert not (world.dev / "shop").exists(), "nothing made"


def test_add_takes_back_the_settings_set_for_the_same_repository(world: World) -> None:
    world.github("owner/shop", {".github/workflows/ci.yml": CI})
    set_for(world, "shop", "owner/shop")

    code, out, err = world.tracerworks("project", "add", "owner/shop")

    assert code == EXIT_OK, err
    assert (
        f"  settings: those set before for owner/shop in {world.state_file} apply"
        " again" in out.splitlines()
    )
    assert load(world.state_file).repos == {"shop": "owner/shop"}
