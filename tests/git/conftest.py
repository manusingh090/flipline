"""Fixtures for the Git tests: a plain Git setup and an empty repository."""

import os
from pathlib import Path

import pytest
from repos import GitRepo


@pytest.fixture(autouse=True)
def plain_git(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep the settings of the machine running the tests away from Git."""
    for name in list(os.environ):
        if name.upper().startswith("GIT_") or name == "FLIPLINE_GIT_TIMEOUT":
            monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))


@pytest.fixture
def repo(tmp_path: Path) -> GitRepo:
    return GitRepo(tmp_path / "repo")
