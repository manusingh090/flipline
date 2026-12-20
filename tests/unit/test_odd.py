"""The note on SAME for objects with their own == or truth value (SPEC.md 5.4)."""

import time

import pytest

from flipline import odd
from flipline.compare import NUMBER_NOTE, check


@pytest.mark.parametrize(
    ("old", "new", "noted"),
    [
        ("x != None", "x is not None", True),
        ("x == None", "x is None", True),
        ("x != 1", "not x == 1", True),
        ("x and y", "y and x", True),
        ("not (x and y)", "not x or not y", False),
        ("not (x or y)", "not x and not y", False),
        ("x == 1 or x == 2", "x in (1, 2)", False),
        ("x > 1", "1 < x", False),
        ("0 < x < 9", "x > 0 and x < 9", False),
        ("x if x else y", "x or y", False),
        # Calls take True and False like the other references.
        ("is_valid(x) and y", "y and is_valid(x)", True),
        ("x.a != None", "x.a is not None", True),
        ('d["k"] == None', 'd["k"] is None', True),
        ("x", "x", False),
    ],
)
def test_the_note_on_same(old: str, new: str, noted: bool) -> None:
    verdict = check(old, new)
    assert verdict.kind == "SAME"
    assert (odd.ODD_NOTE in verdict.notes) is noted


def test_it_comes_after_the_note_on_numbers() -> None:
    # An object equal to everything has no order, so `>=` raises on one side only.
    verdict = check("x >= 1 and x != 5", "x != 5 and x >= 1")
    assert verdict.kind == "SAME"
    assert verdict.notes == (NUMBER_NOTE, odd.ODD_NOTE)


@pytest.mark.parametrize(
    ("old", "new"),
    [("x != None", "x == 1"), ("x == None", "f(x)"), ("a < b", "a <= b")],
)
def test_only_same_gets_it(old: str, new: str) -> None:
    verdict = check(old, new)
    assert verdict.kind != "SAME"
    assert odd.ODD_NOTE not in verdict.notes


@pytest.mark.parametrize(
    ("old", "new", "stand_in"),
    [
        ("x == None", "x is None", odd._EqualToAll),
        ("x == None", "x is None", odd._EqualityRaises),
        ("x != 1", "not x == 1", odd._UnequalAndEqual),
        ("x > 1 and y", "y and x > 1", odd._LikeAnArray),
        ("x and y", "y and x", odd._TruthRaises),
    ],
)
def test_each_stand_in_shows_its_own_kind(old: str, new: str, stand_in: type) -> None:
    def answer(condition: str, x: object) -> str:
        try:
            return str(bool(eval(condition, {"x": x, "y": False})))
        except Exception as error:  # noqa: BLE001 - the answer is the error
            return type(error).__name__

    assert answer(old, stand_in()) != answer(new, stand_in())


def test_a_changing_truth_value_is_not_a_stand_in() -> None:
    # It would break `x and x` against `x`.
    verdict = check("x and x", "x")
    assert verdict.kind == "SAME"
    assert odd.ODD_NOTE not in verdict.notes


def test_a_name_with_its_own_attribute_gets_no_note() -> None:
    # One value can't be the stand-in and hold `.flag`; nothing is tried.
    verdict = check("x is not None and x.flag", "x is not None and x.flag == True")
    assert odd.ODD_NOTE not in verdict.notes


def test_a_long_pair_finishes() -> None:
    # 400 parts: the tries are shared out, at most 4,000 in all.
    old = "y and " + "x == 1 and " * 399 + "x == 1"
    new = "x == 1 and " * 400 + "y"
    start = time.perf_counter()
    verdict = check(old, new)
    assert verdict.kind == "SAME"
    assert odd.ODD_NOTE in verdict.notes
    assert time.perf_counter() - start < 20
