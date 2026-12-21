import pytest

from flipline.errors import (
    VERDICT_EXIT_CODES,
    GitError,
    InputError,
    Unsupported,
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


def test_unsupported_names_kind_text_and_position() -> None:
    error = Unsupported("lambda", "lambda: 1", line=1, column=3)
    assert str(error) == "lambda: lambda: 1 at line 1, column 3"


def test_unsupported_shows_long_text_shortened_on_one_line() -> None:
    error = Unsupported("input too long", "x or\n" * 100_000, line=1, column=1)
    assert str(error) == f"input too long: {'x or ' * 12}... at line 1, column 1"


@pytest.mark.parametrize(
    ("line", "column"),
    [(None, None), (2, None), (None, 5)],
    ids=["none", "line", "col"],
)
def test_a_position_is_shown_only_when_whole(
    line: int | None, column: int | None
) -> None:
    assert str(InputError("invalid syntax", line=line, column=column)) == (
        "invalid syntax"
    )


def test_unsupported_text_of_exactly_60_characters_is_shown_whole() -> None:
    whole = Unsupported("lambda", "x" * 60, line=1, column=1)
    assert str(whole) == f"lambda: {'x' * 60} at line 1, column 1"
    cut = Unsupported("lambda", "x" * 61, line=1, column=1)
    assert str(cut) == f"lambda: {'x' * 60}... at line 1, column 1"


def test_unsupported_text_is_cut_after_collapsing_the_first_61_characters() -> None:
    # The first 61 characters, white space collapsed, then 60 of them and "...".
    text = "  " + "b" * 59 + "c" + "d" * 10
    shown = str(Unsupported("kind", text, 1, 1))
    assert shown == "kind: " + "b" * 59 + "... at line 1, column 1"
