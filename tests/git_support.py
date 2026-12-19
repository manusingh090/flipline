"""Small Git repositories for the tests, and readers for `diff` and `blame` output."""

import itertools
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from support import Result, base_env, outcome, run_cli


@dataclass
class Repo:
    path: Path
    dates: dict[str, str] = field(default_factory=dict)

    @classmethod
    def create(cls, path: Path) -> "Repo":
        path.mkdir()
        repo = cls(path)
        repo.git("init", "--quiet", "--initial-branch=main")
        # What two `git config` calls would add, without starting Git twice more.
        with (path / ".git" / "config").open("a", encoding="utf-8") as config:
            config.write("[user]\n\tname = Test\n\temail = test@example.com\n")
        return repo

    def git(self, *args: str, day: str = "2024-01-01") -> str:
        stamp = f"{day}T12:00:00+0000"
        env = base_env(self.path)
        env |= {"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}
        done = subprocess.run(
            ["git", *args],
            check=False,
            capture_output=True,
            cwd=self.path,
            env=env,
            timeout=60,
        )
        assert done.returncode == 0, done.stderr.decode()
        return done.stdout.decode().strip()

    def _record(self, *command: str) -> str:
        day = str(date(2024, 1, 1) + timedelta(days=len(self.dates)))
        self.git(*command, day=day)
        commit = self.head()
        self.dates[commit] = day
        return commit

    def head(self) -> str:
        """The commit HEAD names, read from `.git` without starting Git when it can be."""
        folder = self.path / ".git"
        head = (folder / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref: "):
            return head
        ref = folder / head.removeprefix("ref: ")
        if ref.is_file():
            return ref.read_text(encoding="utf-8").strip()
        return self.git("rev-parse", "HEAD")

    def commit(self, files: Mapping[str, str | bytes]) -> str:
        """Commit the given file contents, one day after the previous commit."""
        for name, content in files.items():
            target = self.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            data = content.encode() if isinstance(content, str) else content
            target.write_bytes(data)
        self.git("add", "--all")
        return self._record("commit", "--quiet", "-m", "change")

    def merge(self, branch: str) -> str:
        return self._record("merge", "--quiet", "--no-ff", "-m", "merge", branch)

    def shallow_clone(self, path: Path) -> "Repo":
        self.git("clone", "--quiet", "--depth=1", self.path.as_uri(), str(path))
        return Repo(path, self.dates)

    def diff(self, revisions: str, *options: str, new_process: bool = False) -> Result:
        return run_cli(
            *("diff", revisions, "--repo", str(self.path), *options),
            cwd=self.path.parent,
            new_process=new_process,
        )

    def blame(
        self, place: str, case: str, *options: str, new_process: bool = False
    ) -> Result:
        return run_cli(
            *("blame", place, "--case", case, "--repo", str(self.path)),
            *options,
            cwd=self.path.parent,
            new_process=new_process,
        )


def module(**conditions: str) -> str:
    """One function per condition. The first `if` is on line 2, the next on line 7."""
    return "\n".join(
        f"def {name}(x):\n    if {condition}:\n        return 1\n    return 0\n"
        for name, condition in conditions.items()
    )


def function(*conditions: str) -> str:
    """One function `f` with an `if` per condition, on lines 2, 4, 6 and so on."""
    body = "".join(
        f"    if {condition}:\n        return 1\n" for condition in conditions
    )
    return f"def f(x):\n{body}    return 0\n"


# --- diff -------------------------------------------------------------------------


@dataclass(frozen=True)
class Pair:
    file: str
    line: int
    function: str
    old: str
    new: str
    verdict: str
    verdict_line: str


def reported_pairs(out: str) -> list[Pair]:
    """Read the blocks shown in SPEC.md section 7."""
    block = re.compile(
        r"^(?P<file>\S.*):(?P<line>\d+)  (?P<function>\S+)\n"
        r"  old: (?P<old>.+)\n"
        r"  new: (?P<new>.+)\n"
        r"  (?P<verdict_line>(?P<verdict>[A-Z]+)\b.*)$",
        re.MULTILINE,
    )
    return [
        Pair(**{**found.groupdict(), "line": int(found["line"])})
        for found in block.finditer(out)
    ]


def json_items(data: Any) -> list[dict[str, Any]]:
    """SPEC 6.4 leaves the outer shape open: a list, or an object around one list."""
    if isinstance(data, dict):
        (data,) = [v for v in data.values() if isinstance(v, list)]
    return data


def assert_skipped(result: Result, file: str, reason: str) -> None:
    wanted = f"skipped: {reason}"
    assert any(file in line and wanted in line for line in result.out.splitlines()), (
        result.text
    )


# --- blame ------------------------------------------------------------------------


@dataclass(frozen=True)
class Row:
    date: str
    commit: str
    outcome: str
    flipped: bool
    introduced: bool


def timeline(out: str) -> list[Row]:
    """Read the lines shown in SPEC.md section 8."""
    row = re.compile(
        r"^(\d{4}-\d\d-\d\d)  ([0-9a-f]{7,40})  (\S+)(?: +(\S.*))?$", re.MULTILINE
    )
    return [
        Row(
            found[1],
            found[2],
            outcome(found[3]),
            "<- answer flipped" in (found[4] or ""),
            "introduced" in (found[4] or ""),
        )
        for found in row.finditer(out)
    ]


def assert_timeline(
    repo: Repo,
    result: Result,
    versions: Sequence[tuple[str, str]],
    *,
    unchanged: Mapping[str, str] | None = None,
    introduced: bool = True,
) -> None:
    """Compare a blame with the (commit, outcome) of each version, newest first.

    `unchanged` holds commits that touched the file but not the condition. SPEC.md
    does not say whether they get a line, so they may appear, without a flip.
    """
    unchanged = unchanged or {}
    known = {**dict(versions), **unchanged}
    flips = {
        commit
        for (commit, newer), (_, older) in itertools.pairwise(versions)
        if newer != older
    }
    listed = []
    for row in timeline(result.out):
        (commit,) = [c for c in known if c.startswith(row.commit)]
        listed.append(commit)
        assert row.outcome == known[commit]
        assert row.date == repo.dates[commit]
        assert row.flipped == (commit in flips)
        assert row.introduced == (introduced and commit == versions[-1][0])
    assert [c for c in listed if c not in unchanged] == [c for c, _ in versions]
    assert len(set(listed)) == len(listed)
