"""Literal arithmetic: what is worked out and what is too large (SPEC.md 3.1)."""

import sys

import pytest

from flipline.compare import check
from flipline.verdicts import Err

# docs/NOTES.md: a result of at most 1,000,000 characters or items is built.


@pytest.mark.parametrize("built", ['"a" * 1000000', "1000000 * [0]", "2 ** 500000"])
def test_a_result_at_the_limit_is_worked_out(built: str) -> None:
    # x = False makes the old side false and the new one true, in plain Python.
    assert check(f"x == {built}", "x == 1").kind == "DIFFERENT"


@pytest.mark.parametrize("count", [1000001, sys.maxsize])
def test_a_repetition_over_the_limit_is_not_worked_out(count: int) -> None:
    # Python would build it, or try to, instead of answering.
    verdict = check(f'x == "a" * {count}', "x == 1")
    assert verdict.kind == "MAYBE"
    assert verdict.assumptions == (
        f"assumes x == 'a' * {count} gives a fixed yes/no without error",
    )


def test_the_error_of_a_part_at_the_limit_is_found() -> None:
    # 1,000,000 characters are built in all, so the TypeError of + 1 is found.
    verdict = check('x == "a" * 1000000 + 1', "x == 1")
    assert verdict.kind == "DIFFERENT"
    assert verdict.witness is not None
    assert verdict.witness.old == Err("TypeError")


def test_a_shift_of_1000000_is_built_and_one_more_is_not() -> None:
    # NOTES.md: at most 1,000,000 characters or items are built; for `<<` the
    # shift itself is what is measured.
    import ast

    from flipline.literals import is_huge

    assert not is_huge(ast.LShift(), 1, 1_000_000)
    assert is_huge(ast.LShift(), 1, 1_000_001)
