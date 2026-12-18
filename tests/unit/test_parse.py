import time
import warnings

import pytest

from flipline.errors import InputError, Unsupported, exit_code
from flipline.parse import parse


@pytest.mark.parametrize(
    ("source", "line", "column"),
    [
        ("", 1, 1),
        (" \t\n", 1, 1),
        ("x <", 1, 4),
        ("  x <", 1, 6),
        ("x\0", 1, 2),
        ("(x\nand \0)", 2, 5),
        ("(x and\n é <)", 2, 5),
        ("é == 1 y", 1, 8),
        ("(x < 1", 1, 1),
        ("x = 5", 1, 3),
        ("x < 1\ny < 2", 2, 1),
        ("# only a comment", 1, 1),
        ("x == '\ud800'", 1, 7),
        ("9" * 5_000, 1, 1),
    ],
)
def test_input_errors_give_a_position(source: str, line: int, column: int) -> None:
    with pytest.raises(InputError) as caught:
        parse(source)
    assert (caught.value.line, caught.value.column) == (line, column)
    assert exit_code(caught.value) == 64


def test_spaces_around_a_condition_are_allowed() -> None:
    tree = parse("  x < 5 ").tree
    assert (tree.lineno, tree.col_offset, tree.end_col_offset) == (1, 2, 7)


def test_python_warnings_stay_silent() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        parse(r"x == '\d'")
    assert caught == []


def test_length_limit() -> None:
    assert parse("x".ljust(10_000))
    with pytest.raises(Unsupported, match="^input too long: x"):
        parse("x".ljust(10_001))


def test_case_50_a_million_characters_is_rejected_instantly() -> None:
    start = time.perf_counter()
    with pytest.raises(Unsupported) as caught:
        parse("x" * 1_000_000)
    assert time.perf_counter() - start < 0.5
    assert caught.value.kind == "input too long"
