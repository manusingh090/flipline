"""Literals that stand for their value, and literal steps in a chain (SPEC.md section 3).

`float("inf")`, `float("-inf")`, `float("nan")` and arithmetic on number literals
stand for their value, so they take part in the value model like any number literal
(4.1). In a chain, a step between two literals is decided at once: Python never
looks past a false one. What is still not handled (arithmetic that raises or is too
large, a literal step that raises) is in tests/test_not_handled.py.
"""

import ast
import itertools
import math
from pathlib import Path

import pytest
from support import check, outcome, printed_replays, python_outcome

# Replay texts of values around every literal used below, of every type that a
# comparison with a number treats differently.
SAMPLES = [
    "0",
    "1",
    "2",
    "3",
    "0.5",
    "3599",
    "3599.5",
    "3600",
    "18446744073709551616",
    "18446744073709551617",
    "1.8446744073709552e+19",
    "10**400",
    'float("inf")',
    'float("-inf")',
    'float("nan")',
    "True",
    '"a"',
    "None",
]
NUMBERS = SAMPLES[:-2]


def names_of(condition: str) -> set[str]:
    tree = ast.parse(condition, mode="eval")
    return {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)}


def python_agrees(old: str, new: str) -> bool:
    """Plain Python gives the same outcome for both on every mix of SAMPLES."""
    names = sorted((names_of(old) | names_of(new)) - {"float"})
    for values in itertools.product(SAMPLES, repeat=len(names)):
        scope = dict(zip(names, values, strict=True))
        if python_outcome(old, scope) != python_outcome(new, scope):
            return False
    return True


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # No int and no float lies strictly between 2**64 and 2**64 + 1.
        ("x > 2**64", "x >= 2**64 + 1"),
        ("2 ** 64 > x", "x < 18446744073709551616"),
        ("x < 1 < 2", "x < 1"),
        # `2 < 1` is false, so Python never compares x.
        ("2 < 1 < x", "False"),
        ("x < 1 < 2 < y", "x < 1 and 2 < y"),
        # NaN equals nothing, itself included.
        ('x == float("nan")', "False"),
        ('x != float("nan")', "True"),
        # A list finds its own NaN object by identity, but `float("nan")` makes a
        # new object, which no value of x can be.
        ('x in [float("nan")]', "False"),
        # Only a number gets past `x < 1`, and no number is above NaN.
        ('x < 1 or x > float("nan")', "x < 1"),
    ],
    ids=[
        "power_plus_one",
        "power_as_number",
        "true_step",
        "false_step_first",
        "step_between_names",
        "equal_to_nan",
        "unequal_to_nan",
        "in_list_of_nan",
        "above_nan_after_or",
    ],
)
def test_literal_values_same(tmp_path: Path, old: str, new: str) -> None:
    assert python_agrees(old, new)
    result = check(old, new, cwd=tmp_path, verdict="SAME")
    assert result.data["assumptions"] == []
    assert "assumes" not in result.text.out


# Every number gives False, and text or None raises before anything else is looked
# at. In `x < 1 < 0` Python compares x before it reaches the false step `1 < 0`.
@pytest.mark.parametrize(
    "old",
    ['x > float("inf")', 'x < float("-inf")', 'x > float("nan")', "x < 1 < 0"],
    ids=["above_inf", "below_minus_inf", "above_nan", "false_step_last"],
)
def test_no_number_passes_and_text_raises(tmp_path: Path, old: str) -> None:
    assert {python_outcome(old, {"x": text}) for text in NUMBERS} == {"False"}
    assert python_outcome(old, {"x": '"a"'}) == "TypeError"
    assert python_outcome(old, {"x": "None"}) == "TypeError"

    result = check(
        old,
        "False",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": "a"},
    )
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "TypeError",
        "False",
    )


def test_arithmetic_literal_leaves_a_fraction_between(tmp_path: Path) -> None:
    old, new = "x < 60 * 60", "x <= 3599"
    assert python_outcome(old, {"x": "3599.5"}) == "True"
    assert python_outcome(new, {"x": "3599.5"}) == "False"

    result = check(old, new, cwd=tmp_path, verdict="DIFFERENT", label="fraction")
    value = result.witness["x"]
    assert isinstance(value, float)
    assert 3599 < value < 3600
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "True",
        "False",
    )
    # Every disagreeing value lies between 3599 and 3600 (5.5).
    assert "only for fractions" in result.text.first_line
    # The replay runs the condition as written (6.3).
    (program,) = printed_replays(result.text.out)
    assert "x < 60 * 60" in program


def test_infinity_is_not_a_big_number(tmp_path: Path) -> None:
    old, new = 'x == float("inf")', "x > 1e308"
    assert python_outcome(old, {"x": "10**400"}) == "False"
    assert python_outcome(new, {"x": "10**400"}) == "True"

    # A number between 1e308 and inf ranks before the text "a" (6.1), and every float
    # that large is a whole number, so the label is boundary.
    result = check(old, new, cwd=tmp_path, verdict="DIFFERENT", label="boundary")
    value = result.witness["x"]
    assert isinstance(value, int | float) and not isinstance(value, bool), value
    assert math.isfinite(value)
    assert value > 1e308
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "False",
        "True",
    )


def test_opaque_part_keeps_the_arithmetic_as_written(tmp_path: Path) -> None:
    # `x + 1` is arithmetic on a name, so the comparison stays opaque (3.1). Its
    # literal side stands for 3600, but the text shown is the text written. The
    # call `callable(y)` keeps the answer MAYBE: 5.4 tries no values where a built-in
    # is called (tests/test_search_cli.py shows the part without it).
    part = "x + 1 > 60 * 60"
    result = check(f"{part} and callable(y)", "False", cwd=tmp_path, verdict="MAYBE")
    sentence = f"assumes {part} gives a fixed yes/no without error"
    assert len(result.data["assumptions"]) == 2, result.data["assumptions"]
    assert any(sentence in found for found in result.data["assumptions"])
    assert sentence in result.text.out
    assert "3600" not in result.text.out
