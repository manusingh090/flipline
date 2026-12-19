"""Every call to Git: timeouts, plain errors, revisions, and the history of a file."""

import math
import os
import re
import subprocess
from dataclasses import dataclass
from typing import Final

from flipline.errors import GitError, InputError

DEFAULT_TIMEOUT: Final = 30.0
TIMEOUT_VARIABLE: Final = "FLIPLINE_GIT_TIMEOUT"
UNSHALLOW: Final = "run git fetch --unshallow"
# SPEC.md section 8 shows commits with 9 characters; Git makes them longer if needed.
ABBREV: Final = "--abbrev=9"
_NO_BLOB: Final = frozenset("0")
_HASH: Final = re.compile(r"[0-9a-f]{40,64}")

# Set inside a Git hook, for example; they would silently win over --repo.
_OTHER_REPOSITORY: Final = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")

# The user's own settings must not change what Git prints for us, and a path is
# always the name of one file, even if it looks like a pattern.
_SETTINGS: Final = (
    "--literal-pathspecs",
    *("-c", "core.quotepath=off"),
    *("-c", "log.showSignature=false"),
    *("-c", "diff.relative=false"),
)


@dataclass(frozen=True)
class Commit:
    full: str
    short: str
    date: str


@dataclass(frozen=True)
class Version:
    """A file as one commit left it; `blob` is None if the commit deleted it."""

    commit: Commit
    path: str
    blob: str | None


@dataclass(frozen=True)
class Change:
    """A changed file; a path is None on the side where the file does not exist."""

    old_path: str | None
    new_path: str | None


def timeout_seconds() -> float:
    """The time limit for one Git call (SPEC.md section 8)."""
    text = os.environ.get(TIMEOUT_VARIABLE)
    if text is None:
        return DEFAULT_TIMEOUT
    try:
        seconds = float(text)
    except ValueError:
        seconds = math.nan
    if not (math.isfinite(seconds) and seconds > 0):
        raise InputError(f"{TIMEOUT_VARIABLE} must be a positive number of seconds")
    return seconds


def git_program() -> str:
    """Return the full path of `git`.

    Started by its bare name, Windows would first look in the current folder, and
    so could run a `git.exe` that belongs to the analysed project.
    """
    name = "git.exe" if os.name == "nt" else "git"
    for folder in os.get_exec_path():
        folder = folder.strip('"')
        program = os.path.join(folder, name)
        usable = os.path.isfile(program) and os.access(program, os.X_OK)
        if os.path.isabs(folder) and usable:
            return program
    raise GitError("git not found")


class Repository:
    """One Git repository, read only through `git` commands."""

    def __init__(self, path: str) -> None:
        self.timeout = timeout_seconds()
        self.program = git_program()
        self.path = path
        top = self._try("rev-parse", "--show-toplevel")
        if top is None and self._try("rev-parse", "--git-dir") is None:
            raise GitError(f"not a Git repository: {path}")
        if top:
            self.path = top.decode("utf-8", "surrogateescape").strip()

    def run(self, *args: str, stdin: bytes = b"") -> bytes:
        """Run one Git command and return its output; a failure is a GitError."""
        done = self._call(args, stdin)
        if done.returncode != 0:
            message = done.stderr.decode("utf-8", "replace").strip().splitlines()
            detail = message[-1] if message else f"exit {done.returncode}"
            raise GitError(f"git {args[0]} failed: {detail}")
        return done.stdout

    def _try(self, *args: str) -> bytes | None:
        done = self._call(args, b"")
        return done.stdout if done.returncode == 0 else None

    def _call(
        self, args: tuple[str, ...], stdin: bytes
    ) -> "subprocess.CompletedProcess[bytes]":
        command = [self.program, "-C", self.path, *_SETTINGS, *args]
        env = {k: v for k, v in os.environ.items() if k not in _OTHER_REPOSITORY}
        env |= {"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
        pipe = subprocess.PIPE
        try:
            process = subprocess.Popen(
                command, stdin=pipe, stdout=pipe, stderr=pipe, env=env
            )
        except (OSError, ValueError) as error:
            raise GitError(f"cannot run git: {error}") from None
        try:
            out, err = process.communicate(stdin, self.timeout)
        except subprocess.TimeoutExpired:
            _stop(process)
            seconds = f"{self.timeout:g}"
            raise GitError(f"git timed out after {seconds} s") from None
        except BaseException:
            _stop(process)
            raise
        return subprocess.CompletedProcess(command, process.returncode, out, err)

    def is_shallow(self) -> bool:
        return self.run("rev-parse", "--is-shallow-repository").strip() == b"true"

    def commit(self, revision: str) -> Commit:
        """Resolve a commit, branch, tag or other revision; unknown ones exit 66."""
        target = revision + "^{commit}"
        found = self._try(
            "rev-parse", "--verify", "--quiet", "--end-of-options", target
        )
        full = (found or b"").decode().strip()
        # `^HEAD` is valid for rev-parse too, but stands for "not HEAD".
        if not _HASH.fullmatch(full):
            raise GitError(f"unknown revision {revision}")
        info = self.run("log", "-1", ABBREV, "--format=%H %h %cs", full, "--")
        return _commit(info.decode().strip())

    def first_parent(self, commit: Commit) -> Commit | None:
        """The first parent, or None for a first commit; exit 66 if it is cut off."""
        header = self.run("cat-file", "commit", commit.full).split(b"\n\n", 1)[0]
        parents = [
            line.split()[1].decode()
            for line in header.splitlines()
            if line.startswith(b"parent ")
        ]
        if not parents:
            return None
        if self._try("cat-file", "-e", parents[0] + "^{commit}") is None:
            raise GitError(
                f"the parent of {commit.short} is missing because the clone is"
                f" shallow, {UNSHALLOW}"
            )
        return self.commit(parents[0])

    def empty_tree(self) -> str:
        return self.run("hash-object", "-t", "tree", "--stdin").decode().strip()

    def changed_files(self, old: str, new: str) -> list[Change]:
        """Files changed between two trees, with renames (SPEC.md section 7)."""
        out = self.run("diff", "--name-status", "-z", "-M", "--no-ext-diff", old, new)
        fields = _decode(out).split("\0")
        changes: list[Change] = []
        index = 0
        while index < len(fields) and fields[index]:
            status = fields[index][0]
            if status in "RC":
                changes.append(Change(fields[index + 1], fields[index + 2]))
                index += 3
                continue
            path = fields[index + 1]
            changes.append(
                Change(None if status == "A" else path, None if status == "D" else path)
            )
            index += 2
        return changes

    def blob(self, commit: str, path: str) -> str | None:
        """The blob id of a file at a commit, or None if the file is not there."""
        found = self._try("rev-parse", "--verify", "--quiet", f"{commit}:{path}")
        return found.decode().strip() if found else None

    def show(self, blob: str) -> bytes:
        """The bytes of one file version."""
        return self.run("show", "--no-textconv", blob)

    def file_history(self, start: str, path: str, limit: int) -> list[Version]:
        """Commits that touched the file, newest first (SPEC.md section 8, step 2)."""
        walk = ("log", "--first-parent", "--follow", f"-n{limit}")
        where = (start, "--", path)
        # Full blob ids and short commit names need two runs: --abbrev sets both.
        names = self.run(*walk, ABBREV, "--format=%H %h", *where).decode().split()
        short = dict(zip(names[::2], names[1::2], strict=True))
        out = self.run(
            *(*walk, "--diff-merges=first-parent", "--raw", "-z", "--no-abbrev"),
            *("--format=%H %cs", *where),
        )
        versions: list[Version] = []
        fields = iter(_decode(out).split("\0"))
        commit: Commit | None = None
        for field in fields:
            field = field.lstrip("\n")
            if not field:
                continue
            if not field.startswith(":"):
                if commit is not None:
                    versions.append(self._unlisted(commit, versions, path))
                full, date = field.split(" ")
                commit = Commit(full, short[full], date)
                continue
            assert commit is not None
            status = field.split()[-1]
            blob = field.split()[3]
            changed = next(fields)
            if status[0] in "RC":
                changed = next(fields)
            gone = status[0] == "D" or set(blob) <= _NO_BLOB
            versions.append(Version(commit, changed, None if gone else blob))
            commit = None
        if commit is not None:
            versions.append(self._unlisted(commit, versions, path))
        return versions

    def _unlisted(self, commit: Commit, newer: list[Version], path: str) -> Version:
        # A commit listed without its change, as Git may do for a merge.
        if newer:
            path = newer[-1].path
        return Version(commit, path, self.blob(commit.full, path))


def _stop(process: "subprocess.Popen[bytes]") -> None:
    """End Git without waiting for programs it started, such as ssh.

    They keep the output pipes open, so reading to the end could take far longer
    than the time limit.
    """
    if os.name == "nt":
        # Windows does not stop them along with Git.
        system = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
        subprocess.run(
            [
                os.path.join(system, "taskkill.exe"),
                "/F",
                "/T",
                "/PID",
                str(process.pid),
            ],
            capture_output=True,
            check=False,
        )
    process.kill()
    process.wait()


def _commit(line: str) -> Commit:
    full, short, date = line.split(" ")
    return Commit(full, short, date)


def _decode(out: bytes) -> str:
    return out.decode("utf-8", "surrogateescape")
