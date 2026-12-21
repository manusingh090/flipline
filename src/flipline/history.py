"""Every call to Git: timeouts, plain errors, revisions, and the history of a file."""

import math
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Final

from flipline.errors import GitError, InputError

DEFAULT_TIMEOUT: Final = 30.0
TIMEOUT_VARIABLE: Final = "FLIPLINE_GIT_TIMEOUT"
UNSHALLOW: Final = "run git fetch --unshallow"
# SPEC.md section 8 shows commits with 9 characters; Git makes them longer if needed.
ABBREV: Final = "--abbrev=9"
_NO_BLOB: Final = frozenset("0")
_SUBMODULE: Final = "160000"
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
    """A changed file; a path is None on the side where the file does not exist.

    The blobs hold its two versions. They are read by id, because not every system
    can pass a file name that isn't UTF-8 on to Git.
    """

    old_path: str | None
    new_path: str | None
    old_blob: str | None = field(default=None, compare=False)
    new_blob: str | None = field(default=None, compare=False)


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
        self.given = path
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

    def prefix(self) -> str:
        """The folder the repository was given in, below its top, such as `sub/`."""
        done = self._call(("rev-parse", "--show-prefix"), b"", self.given)
        if done.returncode != 0:
            return ""
        return done.stdout.decode("utf-8", "surrogateescape").strip()

    def _try(self, *args: str) -> bytes | None:
        done = self._call(args, b"")
        return done.stdout if done.returncode == 0 else None

    def _call(
        self, args: tuple[str, ...], stdin: bytes, folder: str | None = None
    ) -> "subprocess.CompletedProcess[bytes]":
        command = [self.program, "-C", folder or self.path, *_SETTINGS, *args]
        env = {k: v for k, v in os.environ.items() if k not in _OTHER_REPOSITORY}
        # No password prompt that would wait until the time limit, and no lock on the
        # index: Flipline only reads (SPEC.md 8).
        env |= {"GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0"}
        pipe = subprocess.PIPE
        try:
            process = subprocess.Popen(
                command,
                stdin=pipe,
                stdout=pipe,
                stderr=pipe,
                env=env,
                creationflags=_START_FLAGS,
            )
        except (OSError, ValueError) as error:
            raise GitError(f"cannot run git: {error}") from None
        job = _hold(process.pid)
        try:
            out, err = process.communicate(stdin, self.timeout)
        except subprocess.TimeoutExpired:
            _stop(process, job)
            seconds = f"{self.timeout:g}"
            raise GitError(f"git timed out after {seconds} s") from None
        except BaseException:
            _stop(process, job)
            raise
        finally:
            _close_job(job)
        return subprocess.CompletedProcess(command, process.returncode, out, err)

    def is_shallow(self) -> bool:
        return self.run("rev-parse", "--is-shallow-repository").strip() == b"true"

    def commit(self, revision: str) -> Commit:
        """Resolve a commit, branch, tag or other revision; unknown ones exit 66."""
        # An annotated tag becomes its commit; a tree or blob name fails here and
        # exits 66 like any unknown revision (SPEC.md 10, row 48).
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
        # --raw lists the same files as --name-status, with their modes and blobs.
        out = self.run(
            *("diff", "--raw", "--no-abbrev", "-z", "-M", "--no-ext-diff"), old, new
        )
        fields = iter(_decode(out).split("\0"))
        changes: list[Change] = []
        for line in fields:
            if not line:
                break
            old_mode, new_mode, old_blob, new_blob, status = line[1:].split(" ")
            old_path = new_path = next(fields)
            if status[0] in "RC":
                new_path = next(fields)
            before = _is_file(old_mode, old_blob)
            after = _is_file(new_mode, new_blob)
            if before or after:
                changes.append(
                    Change(
                        old_path if before else None,
                        new_path if after else None,
                        old_blob if before else None,
                        new_blob if after else None,
                    )
                )
        return changes

    def blob(self, commit: str, path: str) -> str | None:
        """The blob id of a file at a commit, or None if the file is not there."""
        found = self._try("rev-parse", "--verify", "--quiet", f"{commit}:{path}")
        return found.decode().strip() if found else None

    def is_folder(self, name: str) -> bool:
        """Tell whether a name returned by `blob` is a folder instead of a file."""
        return self.run("cat-file", "-t", name).strip() == b"tree"

    def show(self, blob: str) -> bytes:
        """The bytes of one file version."""
        # A textconv filter in the user's Git settings could change the bytes, or run
        # a program of the analysed project.
        return self.run("show", "--no-textconv", blob)

    def file_history(self, start: str, path: str, limit: int) -> list[Version]:
        """Commits that touched the file, newest first (SPEC.md section 8, step 2)."""
        # First parents only, so a flip made on a merged branch shows at the merge, and
        # renames followed (SPEC.md 8, step 2).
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
        for entry in fields:
            entry = entry.lstrip("\n")
            if not entry:
                continue
            if not entry.startswith(":"):
                if commit is not None:
                    versions.append(self._unlisted(commit, versions, path))
                full, date = entry.split(" ")
                commit = Commit(full, short[full], date)
            else:
                assert commit is not None
                status = entry.split()[-1]
                blob = entry.split()[3]
                changed = next(fields)
                if status[0] in "RC":
                    changed = next(fields)
                # A deleted file ends the walk with `file not present` (SPEC.md 8, 6).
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


def _stop(process: "subprocess.Popen[bytes]", job: int | None) -> None:
    """End Git without waiting for programs it started, such as ssh.

    They keep the output pipes open, so reading to the end could take far longer
    than the time limit.
    """
    if job is not None:
        _end_job(job)
    process.kill()
    process.wait()


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    # Windows does not end the programs Git started along with Git. `taskkill /T`
    # would, but it also ends any process whose long-gone parent had the same
    # process id. A job object holds Git and exactly the programs it starts.
    _KERNEL32: Final = ctypes.WinDLL("kernel32", use_last_error=True)
    _KERNEL32.CreateJobObjectW.restype = wintypes.HANDLE
    _KERNEL32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    _KERNEL32.OpenProcess.restype = wintypes.HANDLE
    _KERNEL32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _KERNEL32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _KERNEL32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    _KERNEL32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _NTDLL: Final = ctypes.WinDLL("ntdll")
    _NTDLL.NtResumeProcess.argtypes = (wintypes.HANDLE,)
    # Git starts suspended: git.exe is itself a launcher that starts the real Git
    # at once, which would otherwise run before it is in the job.
    _START_FLAGS: Final = 0x00000004
    # PROCESS_SET_QUOTA | PROCESS_TERMINATE | PROCESS_SUSPEND_RESUME
    _ACCESS: Final = 0x0100 | 0x0001 | 0x0800

    def _hold(pid: int) -> int | None:
        """Put the new process in a new job object, then let it run.

        Returns the job, or None if Windows refuses one; Git runs either way.
        """
        process = _KERNEL32.OpenProcess(_ACCESS, False, pid)
        if not process:
            return None
        job = _KERNEL32.CreateJobObjectW(None, None)
        held = bool(job) and bool(_KERNEL32.AssignProcessToJobObject(job, process))
        _NTDLL.NtResumeProcess(process)
        _KERNEL32.CloseHandle(process)
        if job and not held:
            _KERNEL32.CloseHandle(job)
        return int(job) if held else None

    def _end_job(job: int) -> None:
        _KERNEL32.TerminateJobObject(job, 1)

    def _close_job(job: int | None) -> None:
        # Closing it leaves anything still in it running, such as a daemon Git
        # started on purpose.
        if job is not None:
            _KERNEL32.CloseHandle(job)

else:
    # Elsewhere only Git is ended, as before: nothing waits for its pipes afterwards.
    _START_FLAGS: Final = 0

    def _hold(pid: int) -> int | None:
        return None

    def _end_job(job: int) -> None:
        pass

    def _close_job(job: int | None) -> None:
        pass


def _is_file(mode: str, blob: str) -> bool:
    # A submodule is listed like a file, but its id is a commit of another repository.
    return mode != _SUBMODULE and not set(blob) <= _NO_BLOB


def _commit(line: str) -> Commit:
    full, short, date = line.split(" ")
    return Commit(full, short, date)


def _decode(out: bytes) -> str:
    return out.decode("utf-8", "surrogateescape")
