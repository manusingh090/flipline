"""SPEC.md section 3: `bool(<operand>)` in a yes/no position stands for the operand,
and a comparison with a literal operand that always raises gives that error.

Where `bool()` counts as a yes/no, and what a literal operand is, come from
docs/NOTES.md (Improvements 5, 4.1): the whole condition, an operand of `and`/`or`
there and the operand of `not` there; a literal operand is made only of constants,
operators, tuples, lists, sets, dicts and comparisons of these, without subscripts.
"""

import ast
from pathlib import Path

import pytest
from support import NUMBER_NOTE, Checked, check


def assert_assumes(result: Checked, part: str) -> None:
    """Section 4.8: the assumption names the part by its `ast.unparse` text."""
    text = ast.unparse(ast.parse(part))
    sentence = f"assumes {text} gives a fixed yes/no without error"
    assert any(sentence in found for found in result.data["assumptions"]), sentence
    assert sentence in result.text.out


# `x` is only used alone or under `not` (once `bool(x)` stands for `x`), so 4.3 gives
# it just True and False: 2 cases, and 4 with `y` too. No call is left to assume.
@pytest.mark.parametrize(
    ("old", "new", "cases"),
    [
        ("bool(x)", "not not x", 2),
        ("bool(x)", "x", 2),
        ("not bool(x)", "not x", 2),
        ("bool(x) and y", "x and y", 4),
        ("y or bool(x)", "y or x", 4),
    ],
    ids=["double_not", "alone", "under_not", "and_operand", "or_operand"],
)
def test_bool_stands_for_its_operand(
    tmp_path: Path, old: str, new: str, cases: int
) -> None:
    result = check(old, new, cwd=tmp_path, verdict="SAME")
    assert result.data["cases_checked"] == cases
    assert result.data["assumptions"] == []
    assert result.data["notes"] == []


def test_bool_of_a_comparison_stands_for_the_comparison(tmp_path: Path) -> None:
    # `x > 1` orders a name against a number, so 5.4 adds its note.
    result = check("bool(x > 1)", "x > 1", cwd=tmp_path, verdict="SAME")
    assert result.data["assumptions"] == []
    assert result.data["notes"] == [NUMBER_NOTE]


# Each stays as it was before the rule: `bool(x) == True` is not in a yes/no
# position, `bool` used as a variable makes `bool(x)` an ordinary call, `bool()`
# has no operand, the test of an `if`-expression keeps its text in the part's key
# (NOTES), `9**9**9` is too large to compute, `[][0]` has a subscript, and the value
# model has no values for `x + 1`. Each part has a candidate answer that disagrees
# with the other side, so 5.4 gives MAYBE. The assumption names each part as written,
# as for `x + y > 10` in row 18.
@pytest.mark.parametrize(
    ("old", "new", "parts"),
    [
        ("x == 9**9**9", "False", ["x == 9 ** 9 ** 9"]),
        ("bool(x) and bool", "x and bool", ["bool(x)"]),
        ("bool()", "False", ["bool()"]),
        (
            "b if bool(a) else c",
            "b if a else c",
            ["b if bool(a) else c", "b if a else c"],
        ),
        ("x == [][0]", "False", ["x == [][0]"]),
        ("x + 1 == 1/0", "False", ["x + 1 == 1 / 0"]),
    ],
    ids=["too_large", "bool_as_variable", "no_operand", "if_test", "subscript", "sum"],
)
def test_parts_that_stay_unknown(
    tmp_path: Path, old: str, new: str, parts: list[str]
) -> None:
    result = check(old, new, cwd=tmp_path, verdict="MAYBE")
    for part in parts:
        assert_assumes(result, part)


def test_bool_compared_with_a_literal_stays_an_unknown_call(tmp_path: Path) -> None:
    # 4.8: a call inside a comparison gets candidates as if it were a reference, and
    # is independent of `x`, so `bool(x)` can be 2 while `x` is false.
    result = check("bool(x) == True", "x", cwd=tmp_path, verdict="MAYBE")
    assert any("bool(x)" in found for found in result.data["assumptions"])
