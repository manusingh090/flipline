"""Membership in an empty dict or set: `x in {}` and `x in set()` (SPEC.md section 3).

Both follow the rule for set literals, with no elements. So the reference gets the
unhashable probe `[]` (4.4) and the values of 4.3 (4.9, an empty collection). Real
Python hashes the value before it looks inside, so `[]` raises `TypeError` although
nothing is there, and every value that can be hashed gives False.
"""

from pathlib import Path

import pytest
from support import check, outcome, python_outcome

EMPTY = ["{}", "set()"]

# Replay texts of values that can be hashed, including the values of 4.3.
HASHABLE = ["None", "True", "False", "0", '""', "1.5", "(1,)"]


@pytest.mark.parametrize("empty", EMPTY, ids=["dict", "set"])
def test_empty_membership_crashes_only_for_a_value_that_cannot_be_hashed(
    tmp_path: Path, empty: str
) -> None:
    old = f"x in {empty}"
    assert python_outcome(old, {"x": "[]"}) == "TypeError"
    assert {python_outcome(old, {"x": value}) for value in HASHABLE} == {"False"}

    result = check(
        old,
        "False",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": []},
    )
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "TypeError",
        "False",
    )


@pytest.mark.parametrize("empty", EMPTY, ids=["dict", "set"])
def test_empty_non_membership_crashes_only_for_a_value_that_cannot_be_hashed(
    tmp_path: Path, empty: str
) -> None:
    old = f"x not in {empty}"
    assert python_outcome(old, {"x": "[]"}) == "TypeError"
    assert {python_outcome(old, {"x": value}) for value in HASHABLE} == {"True"}

    result = check(
        old, "True", cwd=tmp_path, verdict="DIFFERENT", label="crash", witness={"x": []}
    )
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "TypeError",
        "True",
    )


def test_empty_set_and_empty_dict_agree(tmp_path: Path) -> None:
    # Both raise TypeError for `[]` and give False for the rest. Neither is an opaque
    # part any more, so nothing is assumed.
    result = check("x in set()", "x in {}", cwd=tmp_path, verdict="SAME")
    assert result.data["assumptions"] == []
    assert "assumes" not in result.text.out


def test_empty_membership_reached_after_or(tmp_path: Path) -> None:
    # Only y=False reaches the membership; `[]` is the one value that then raises.
    result = check(
        "y or x in {}",
        "y",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": [], "y": False},
    )
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "TypeError",
        "False",
    )
