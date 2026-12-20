"""Custom objects that bend Python's rules, against pairs that Flipline calls `SAME`.

The value model (`SPEC.md` section 4) has no custom classes, and section 13 lists
custom objects with their own `==` among what is not handled. These tests show where
that matters and where it does not.

Every pair here is `SAME` for Flipline, with no assumption. Each condition then runs
in plain Python with an object of each class below as `x`, a new one for each side.
The outcome is the truth value of the result, or the type name of the error, as in
`SPEC.md` 5.1 and 5.2.

- `test_same_holds_for_these_hostile_objects`: pairs on which every class below gives
  the same outcome on both sides, with `y` and `z` set to `True` and `False` in every
  mix. That is all it shows; an object of another class can still tell the two sides
  apart.
- `test_same_fails_for_some_hostile_objects`: pairs that some of these classes break,
  which ones, and the outcome on each side with `y = True` and `z = False`. Every
  other class agrees on both sides, with `y` and `z` in every mix.
"""

import ast
from collections.abc import Mapping
from itertools import product
from pathlib import Path

import pytest
from support import ODD_NOTE, check


class AlwaysEqual:
    """`==` is always true, so `!=` is always false."""

    def __eq__(self, other: object) -> bool:
        return True

    # Defining `__eq__` alone would make the class unhashable; it keeps the default.
    __hash__ = object.__hash__


class NeverEqual:
    """`==` is always false, even with itself."""

    def __eq__(self, other: object) -> bool:
        return False

    __hash__ = object.__hash__


class EqualAndUnequal:
    """`==` and `!=` are both true: its `__ne__` contradicts its `__eq__`."""

    def __eq__(self, other: object) -> bool:
        return True

    def __ne__(self, other: object) -> bool:
        return True

    __hash__ = object.__hash__


class EqualityRaises:
    """`==` raises, and so does `!=`, since the class has no `__ne__` of its own."""

    def __eq__(self, other: object) -> bool:
        raise RuntimeError("cannot compare")

    __hash__ = object.__hash__


class TruthRaises:
    """Asking for its truth value raises."""

    def __bool__(self) -> bool:
        raise ValueError("no truth value")


class ArrayLike:
    """Like a NumPy array with several elements, without NumPy.

    Every comparison gives another such array, and asking an array for its truth
    value raises `ValueError`. Like a NumPy array, it cannot be hashed.
    """

    __hash__ = None  # type: ignore[assignment]

    def __bool__(self) -> bool:
        raise ValueError("the truth value of an array is ambiguous")

    def elementwise(self, other: object) -> "ArrayLike":
        return ArrayLike()

    __eq__ = __ne__ = __lt__ = __le__ = __gt__ = __ge__ = elementwise  # type: ignore[assignment]


class LyingOrder:
    """Less than anything, yet neither less-or-equal, greater nor greater-or-equal."""

    def __lt__(self, other: object) -> bool:
        return True

    def __le__(self, other: object) -> bool:
        return False

    def __gt__(self, other: object) -> bool:
        return False

    def __ge__(self, other: object) -> bool:
        return False


class ChangingTruth:
    """Counts as false, then true, then false, each time its truth value is asked.

    Its first answer is False. Which pairs it breaks depends on that: one that
    answers True first breaks `not (x or y)` / `not x and not y`, and not
    `not (x and y)` / `not x or not y`.
    """

    def __init__(self) -> None:
        self.asked = 0

    def __bool__(self) -> bool:
        self.asked += 1
        return self.asked % 2 == 0


class LengthContradictsTruth:
    """Has three elements, yet counts as false."""

    def __len__(self) -> int:
        return 3

    def __bool__(self) -> bool:
        return False


HOSTILE: list[type] = [
    AlwaysEqual,
    NeverEqual,
    EqualAndUnequal,
    EqualityRaises,
    TruthRaises,
    ArrayLike,
    LyingOrder,
    ChangingTruth,
    LengthContradictsTruth,
]

# `y` and `z` in every mix of True and False.
OTHERS = [{"y": y, "z": z} for y, z in product((True, False), repeat=2)]

# A class that breaks a pair is shown with these values (see the last pair below).
SHOWN_WITH = {"y": True, "z": False}


HOLDING = [
    pytest.param("not (x or y)", "not x and not y", id="not_of_or"),
    pytest.param("x", "not not x", id="double_not"),
    pytest.param("bool(x)", "x", id="bool_call"),
    pytest.param("not x is None", "x is not None", id="not_is_none"),
    pytest.param("x == 1 or x == 2", "x in (1, 2)", id="equals_or_equals"),
    pytest.param("1 < x < 3", "x > 1 and x < 3", id="chain"),
    pytest.param("x > 1", "1 < x", id="mirrored"),
    pytest.param("len(x) > 0", "len(x) >= 1", id="length"),
]

BREAKING = [
    # `x != 1` calls `__ne__` and `not x == 1` calls `__eq__`. Python makes `__ne__`
    # the opposite of `__eq__` only for a class that does not define its own.
    pytest.param(
        "x != 1",
        "not x == 1",
        {EqualAndUnequal: ("True", "False")},
        id="not_equal",
    ),
    # `x != None` calls `__ne__`, which by default asks `__eq__`; `x is not None`
    # compares identity and calls nothing on `x`.
    pytest.param(
        "x != None",
        "x is not None",
        {
            AlwaysEqual: ("False", "True"),
            EqualityRaises: ("RuntimeError", "True"),
            ArrayLike: ("ValueError", "True"),
        },
        id="not_equal_none",
    ),
    # `x and x` asks `x` once, gets False and gives `x` itself, which answers True
    # when asked again for the result. `x` alone is asked once.
    pytest.param(
        "x and x",
        "x",
        {ChangingTruth: ("True", "False")},
        id="and_with_itself",
    ),
    # `x and y` gives `x` itself after its first answer, False; `not` asks again,
    # gets True and gives False. On the right, `not x` asks once and gives True.
    pytest.param(
        "not (x and y)",
        "not x or not y",
        {ChangingTruth: ("False", "True")},
        id="not_of_and",
    ),
    # The right asks `x` twice: False for `and`, then True for the result. On the
    # left, after the first False, `or` may ask `x` again (True, so `x` is the result
    # and is asked a third time: False), or Python may skip that repeated question
    # and go on to `x and z` (True, so `z` is the result). Either way the left gives
    # False while `z` is False. With `z` True, Python 3.11 and 3.14 skip the question
    # and both sides give True, while 3.12 asks it and they differ. So a class that
    # breaks a pair is shown with `SHOWN_WITH`.
    pytest.param(
        "x and y or x and z",
        "x and (y or z)",
        {ChangingTruth: ("False", "True")},
        id="distributive",
    ),
]


def plain_python(condition: str, kind: type, others: Mapping[str, bool]) -> str:
    """The outcome in plain Python, with a new object of `kind` as `x`."""
    names = {"x": kind(), **others}
    try:
        return str(bool(eval(condition, {}, names)))
    except Exception as error:  # noqa: BLE001 - any error is a valid outcome
        return type(error).__name__


# SPEC 5.4: the five kinds of stand-in that a SAME is tried with, in concrete mode,
# for one name at a time while the others are True or False. `ChangingTruth` is
# left out on purpose, and so are the classes that only bend `==` the other way, the
# order or `len()`.
FIVE_KINDS: list[type] = [
    AlwaysEqual,
    EqualityRaises,
    EqualAndUnequal,
    ArrayLike,
    TruthRaises,
]


def names_in(*conditions: str) -> list[str]:
    found = {
        node.id
        for condition in conditions
        for node in ast.walk(ast.parse(condition, mode="eval"))
        if isinstance(node, ast.Name)
    }
    return sorted(found - {"bool", "len"})


def outcome_with(condition: str, scope: Mapping[str, object]) -> str:
    try:
        return str(bool(eval(condition, {}, dict(scope))))
    except Exception as error:  # noqa: BLE001 - any error is a valid outcome
        return type(error).__name__


def broken_by_a_stand_in(old: str, new: str) -> bool:
    """Whether one of the five kinds, in place of one name, tells the sides apart."""
    names = names_in(old, new)
    for kind, name in product(FIVE_KINDS, names):
        others = [other for other in names if other != name]
        for answers in product((True, False), repeat=len(others)):
            scope = {name: kind(), **dict(zip(others, answers, strict=True))}
            # A new object for each side, as each side would be run on its own.
            again = {**scope, name: kind()}
            if outcome_with(old, scope) != outcome_with(new, again):
                return True
    return False


def assert_same(old: str, new: str, cwd: Path) -> None:
    result = check(old, new, cwd=cwd, verdict="SAME")
    # No unknown call or opaque part: the answer rests on the value model alone.
    assert result.data["assumptions"] == []
    noted = broken_by_a_stand_in(old, new)
    assert (ODD_NOTE in result.data["notes"]) == noted, result.data["notes"]
    assert (f"  note: {ODD_NOTE}" in result.text.out.splitlines()) == noted


def assert_agree(old: str, new: str, kind: type) -> None:
    for others in OTHERS:
        seen = plain_python(old, kind, others), plain_python(new, kind, others)
        assert seen[0] == seen[1], (kind.__name__, others, seen)


@pytest.mark.parametrize(("old", "new"), HOLDING)
def test_same_holds_for_these_hostile_objects(
    tmp_path: Path, old: str, new: str
) -> None:
    assert not broken_by_a_stand_in(old, new)
    assert_same(old, new, tmp_path)
    for kind in HOSTILE:
        assert_agree(old, new, kind)


@pytest.mark.parametrize(("old", "new", "broken_by"), BREAKING)
def test_same_fails_for_some_hostile_objects(
    tmp_path: Path, old: str, new: str, broken_by: dict[type, tuple[str, str]]
) -> None:
    # The note (5.4) comes with the pairs that one of the five kinds breaks; a pair
    # broken only by `ChangingTruth` gets none.
    noted = any(kind in FIVE_KINDS for kind in broken_by)
    assert broken_by_a_stand_in(old, new) == noted
    assert_same(old, new, tmp_path)
    for kind, expected in broken_by.items():
        assert expected[0] != expected[1]
        seen = plain_python(old, kind, SHOWN_WITH), plain_python(new, kind, SHOWN_WITH)
        assert seen == expected, kind.__name__
    for kind in HOSTILE:
        if kind not in broken_by:
            assert_agree(old, new, kind)
