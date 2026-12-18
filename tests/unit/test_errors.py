import pytest

from flipline.errors import (
    VERDICT_EXIT_CODES,
    GitError,
    InputError,
    error_message,
    exit_code,
)


def test_verdict_exit_codes() -> None:
    assert VERDICT_EXIT_CODES == {
        "SAME": 0,
        "DIFFERENT": 1,
        "MAYBE": 2,
        "UNKNOWN": 3,
        "UNSUPPORTED": 4,
    }


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (InputError("empty input"), 64),
        (GitError("git not found"), 66),
        (RuntimeError("a bug"), 70),
    ],
)
def test_error_exit_codes(error: Exception, code: int) -> None:
    assert exit_code(error) == code


def test_message_with_position() -> None:
    error = InputError("invalid syntax", line=2, column=5)
    assert error_message(error) == "error: invalid syntax at line 2, column 5"


def test_message_without_position() -> None:
    assert error_message(GitError("git not found")) == "error: git not found"


def test_unexpected_error_hides_its_details() -> None:
    message = error_message(RuntimeError("secret detail"))
    assert message == "error: internal error, please report"
