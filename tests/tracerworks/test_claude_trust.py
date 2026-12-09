"""Claude Code's trust of a folder, given ahead of the first worker (spec
tracerworks-dev#9, ticket #11): on 18/11 the first worker of a project newly
put on the factory stopped on « Do you trust this folder? ».

Claude Code 2.1.327 (the VPS's, measured 18/11) keeps it in its global
configuration — `~/.claude.json`, or `$CLAUDE_CONFIG_DIR/.claude.json` —,
`projects[<folder>].hasTrustDialogAccepted`, given once for a main clone:
its worktrees inherit it (measured 26/09).
"""

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from tracerworks import claude_trust


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    path = tmp_path / "claude" / ".claude.json"
    path.parent.mkdir()
    path.write_text(
        json.dumps(
            {
                "numStartups": 12,
                "projects": {
                    "/home/x/dev/old": {
                        "hasTrustDialogAccepted": True,
                        "allowedTools": [],
                    },
                    "/home/x/dev/shop": {"lastCost": 1.5},
                },
            }
        ),
        encoding="utf-8",
    )
    path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return path


def test_the_config_file_is_claude_s_own_or_its_config_dir_s(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert claude_trust.config_file() == tmp_path / ".claude.json"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "elsewhere"))
    assert claude_trust.config_file() == tmp_path / "elsewhere" / ".claude.json"


def test_a_folder_is_trusted_and_everything_else_kept(config: Path) -> None:
    assert claude_trust.trust(Path("/home/x/dev/shop")) is claude_trust.Trust.GIVEN

    data = json.loads(config.read_text(encoding="utf-8"))
    assert data == {
        "numStartups": 12,
        "projects": {
            "/home/x/dev/old": {"hasTrustDialogAccepted": True, "allowedTools": []},
            "/home/x/dev/shop": {"lastCost": 1.5, "hasTrustDialogAccepted": True},
        },
    }
    assert stat.S_IMODE(config.stat().st_mode) == 0o600

    claude_trust.trust(Path("/home/x/dev/new"))
    projects = json.loads(config.read_text(encoding="utf-8"))["projects"]
    assert projects["/home/x/dev/new"] == {"hasTrustDialogAccepted": True}


def test_a_folder_already_trusted_leaves_the_file_untouched(config: Path) -> None:
    before = config.read_bytes()

    assert claude_trust.trust(Path("/home/x/dev/old")) is claude_trust.Trust.ALREADY

    assert config.read_bytes() == before


def test_without_claude_s_configuration_nothing_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "none"))

    assert claude_trust.trust(Path("/home/x/dev/shop")) is claude_trust.Trust.NO_CONFIG

    assert not (tmp_path / "none").exists()


def test_a_configuration_it_cannot_read_is_never_overwritten(config: Path) -> None:
    config.write_text("{not json", encoding="utf-8")

    assert claude_trust.trust(Path("/home/x/dev/shop")) is claude_trust.Trust.UNREADABLE

    assert config.read_text(encoding="utf-8") == "{not json"
