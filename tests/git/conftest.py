"""Small Git repositories built in a temporary folder, without any network."""

import os
import subprocess
from collections.abc import Mapping
from pathlib import Path

import pytest


class GitRepo:
    """A repository whose commits get one day each, starting on 2024-01-01."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.days = 0
        path.mkdir()
        self.git("init", "--quiet", "--initial-branch=main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")

    def git(self, *args: str, date: str = "2024-01-01T12:00:00+00:00") -> str:
        env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        done = subprocess.run(
            ["git", *args],
            cwd=self.path,
            env=env,
            capture_output=True,
            check=False,
            timeout=60,
        )
        assert done.returncode == 0, done.stderr.decode()
        return done.stdout.decode().strip()

    def commit(
        self, files: Mapping[str, str | bytes | None], date: str | None = None
    ) -> str:
        """Write the files (None deletes one) and commit them; return the hash."""
        for name, content in files.items():
            target = self.path / name
            if content is None:
                target.unlink()
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            data = content.encode() if isinstance(content, str) else content
            target.write_bytes(data)
        self.days += 1
        stamp = date or f"2024-01-{self.days:02d}T12:00:00+00:00"
        self.git("add", "--all")
        self.git("commit", "--quiet", "--allow-empty", "-m", "change", date=stamp)
        return self.git("rev-parse", "HEAD")

    def merge(self, branch: str) -> str:
        self.days += 1
        stamp = f"2024-01-{self.days:02d}T12:00:00+00:00"
        self.git("merge", "--quiet", "--no-ff", "-m", "merge", branch, date=stamp)
        return self.git("rev-parse", "HEAD")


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
