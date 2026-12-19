"""Membership in an empty dict or set: `x in {}` and `x in set()` (SPEC.md section 3).

Both follow the rule for set literals, with no elements. So the reference gets the
unhashable probe `[]` (4.4) and the values of 4.3 (4.9, an empty collection). Real
Python hashes the value before it looks inside, so `[]` raises `TypeError` although
nothing is there, and every value that can be hashed gives False.

A set is the exception (4.4): it can't be hashed for `{}`, but a set looks a set up
as a frozenset. So a name looked up both in `{}` and in a set also gets set values.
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


# In each pair the set value is the only candidate on which the two sides disagree:
# lists raise on both sides and every other candidate can be hashed. `{0}` is the
# set that passes a truthiness test (4.4).
@pytest.mark.parametrize(
    ("old", "new", "value", "outcomes"),
    [
        ("x in set()", "x in {}", set(), ("False", "TypeError")),
        ("x in {}", "x in {1} and x != 1", set(), ("TypeError", "False")),
        ("not x and x in {}", "not x and x in set()", set(), ("TypeError", "False")),
        ("x and x in {}", "x and x in set()", {0}, ("TypeError", "False")),
    ],
    ids=["empty_set_and_empty_dict", "set_literal", "false_set", "true_set"],
)
def test_set_value_looked_up_in_empty_dict_and_in_a_set(
    tmp_path: Path, old: str, new: str, value: object, outcomes: tuple[str, str]
) -> None:
    names = {"x": repr(value)}
    assert (python_outcome(old, names), python_outcome(new, names)) == outcomes

    result = check(
        old, new, cwd=tmp_path, verdict="DIFFERENT", label="crash", witness={"x": value}
    )
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == outcomes


def test_set_of_a_needed_length_looked_up_in_empty_dict_and_in_a_set(
    tmp_path: Path,
) -> None:
    # 4.4 adds a set of each length that 4.9 adds a list for. Only a set longer than
    # 1 reaches the lookup and gets different answers; its exact elements are open.
    old, new = "len(x) > 1 and x in {}", "len(x) > 1 and x in set()"
    assert python_outcome(old, {"x": "{0, 1}"}) == "TypeError"
    assert python_outcome(new, {"x": "{0, 1}"}) == "False"

    result = check(old, new, cwd=tmp_path, verdict="DIFFERENT", label="crash")
    value = result.witness["x"]
    assert isinstance(value, set), value
    assert len(value) > 1
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "TypeError",
        "False",
    )


def test_empty_dict_against_its_negation(tmp_path: Path) -> None:
    # Every value that can be hashed differs, so the simplest (6.1) is False. A list
    # or a set raises on both sides, and no set is added: only `{}` is used.
    old, new = "x in {}", "x not in {}"
    for unhashable in ("[]", "set()"):
        assert python_outcome(old, {"x": unhashable}) == "TypeError"
        assert python_outcome(new, {"x": unhashable}) == "TypeError"

    result = check(
        old,
        new,
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="membership",
        witness={"x": False},
    )
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "False",
        "True",
    )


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
