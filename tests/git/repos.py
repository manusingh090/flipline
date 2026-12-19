"""Small Git repositories built in a temporary folder, without any network."""

import os
import subprocess
from collections.abc import Mapping
from pathlib import Path


class GitRepo:
    """A repository whose commits get one day each, starting on 2024-01-01."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.days = 0
        path.mkdir()
        self.git("init", "--quiet", "--initial-branch=main")
        # Written directly: on Windows every git process costs about 60 ms.
        with (path / ".git" / "config").open("a", encoding="utf-8") as config:
            config.write("[user]\n\tname = Test\n\temail = test@example.com\n")

    def git(self, *args: str, date: str = "2024-01-01T12:00:00+00:00") -> str:
        return self.git_with_input(b"", *args, date=date)

    def git_with_input(
        self, data: bytes, *args: str, date: str = "2024-01-01T12:00:00+00:00"
    ) -> str:
        env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        done = subprocess.run(
            ["git", *args],
            cwd=self.path,
            env=env,
            input=data,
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
        return self.head()

    def merge(self, branch: str) -> str:
        self.days += 1
        stamp = f"2024-01-{self.days:02d}T12:00:00+00:00"
        self.git("merge", "--quiet", "--no-ff", "-m", "merge", branch, date=stamp)
        return self.head()

    def head(self) -> str:
        """The commit HEAD names, read from the files where Git keeps it."""
        git = self.path / ".git"
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head
        branch = git / head.removeprefix("ref: ")
        if branch.is_file():
            return branch.read_text(encoding="utf-8").strip()
        return self.git("rev-parse", "HEAD")  # a packed ref
