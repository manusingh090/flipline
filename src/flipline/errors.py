"""Error classes and every exit code (SPEC.md section 5.4, plus Ctrl-C)."""

from typing import Final

EXIT_INPUT: Final = 64
EXIT_GIT_OR_FILE: Final = 66
EXIT_INTERNAL: Final = 70
EXIT_INTERRUPTED: Final = 130

VERDICT_EXIT_CODES: Final[dict[str, int]] = {
    "SAME": 0,
    "DIFFERENT": 1,
    "MAYBE": 2,
    "UNKNOWN": 3,
    "UNSUPPORTED": 4,
}


class FliplineError(Exception):
    """An error reported to the user as one line, without a traceback."""


class InputError(FliplineError):
    """Bad command, condition or case, with its position when there is one."""

    def __init__(
        self, what: str, line: int | None = None, column: int | None = None
    ) -> None:
        super().__init__(what)
        self.what = what
        self.line = line
        self.column = column

    def __str__(self) -> str:
        if self.line is None or self.column is None:
            return self.what
        return f"{self.what} at line {self.line}, column {self.column}"


class GitError(FliplineError):
    """Not a Git repository, unknown commit, missing file, or Git failing."""


def exit_code(error: Exception) -> int:
    """Return the exit code for an error; unexpected ones are internal errors."""
    if isinstance(error, InputError):
        return EXIT_INPUT
    if isinstance(error, GitError):
        return EXIT_GIT_OR_FILE
    return EXIT_INTERNAL


def error_message(error: Exception) -> str:
    """Return the line shown to the user for an error."""
    if isinstance(error, FliplineError):
        return f"error: {error}"
    return "error: internal error, please report"
