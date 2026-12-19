"""Error classes and every exit code, as fixed in SPEC.md section 5.4."""

from typing import Final

EXIT_INPUT: Final = 64
EXIT_GIT_OR_FILE: Final = 66
EXIT_INTERNAL: Final = 70
EXIT_OUTPUT: Final = 73
EXIT_INTERRUPTED: Final = 130

SHOWN_TEXT: Final = 60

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


class OutputError(FliplineError):
    """A file, such as the one for `--emit-test`, or the output can't be written."""


class Unsupported(Exception):
    """Syntax outside SPEC.md section 3; becomes the UNSUPPORTED verdict."""

    def __init__(self, kind: str, text: str, line: int, column: int) -> None:
        super().__init__(kind, text, line, column)
        self.kind = kind
        self.text = text
        self.line = line
        self.column = column

    def __str__(self) -> str:
        shown = " ".join(self.text[: SHOWN_TEXT + 1].split())
        if len(self.text) > SHOWN_TEXT:
            shown = shown[:SHOWN_TEXT] + "..."
        return f"{self.kind}: {shown} at line {self.line}, column {self.column}"


class Undecided(Exception):
    """Something the value model can't settle; becomes the UNKNOWN verdict."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def exit_code(error: Exception) -> int:
    """Return the exit code for an error; unexpected ones are internal errors."""
    if isinstance(error, InputError):
        return EXIT_INPUT
    if isinstance(error, GitError):
        return EXIT_GIT_OR_FILE
    if isinstance(error, OutputError):
        return EXIT_OUTPUT
    return EXIT_INTERNAL


def error_message(error: Exception) -> str:
    """Return the line shown to the user for an error."""
    if isinstance(error, FliplineError):
        return f"error: {error}"
    return "error: internal error, please report"
