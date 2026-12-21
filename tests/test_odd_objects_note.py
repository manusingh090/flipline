"""SPEC.md 5.4: a SAME that objects with their own `==` or truth value can break.

`check` puts one of five stand-in objects in place of one name at a time (`==`
always true, `==` raising, `!=` contradicting `==`, comparisons without a truth
value like a NumPy array, a truth value that raises), with the other names True or
False, and adds a note to `SAME` if the two conditions then answer differently in
concrete mode. The verdict and the exit code stay those of `SAME`.

Which pairs get the note is worked out here with the classes of
tests/test_hostile_objects.py and plain `eval`, never read from Flipline.
"""

from pathlib import Path

import pytest
from support import ODD_NOTE, check, run_cli
from test_hostile_objects import broken_by_a_stand_in

NOTED = [
    pytest.param("x != None", "x is not None", id="not_equal_none"),
    pytest.param("x == None", "x is None", id="equal_none"),
    pytest.param("x != 1", "not x == 1", id="not_equal"),
    pytest.param("x and y", "y and x", id="and_swapped"),
]

NOT_NOTED = [
    pytest.param("not (x and y)", "not x or not y", id="not_of_and"),
    pytest.param("not (x or y)", "not x and not y", id="not_of_or"),
    pytest.param("x == 1 or x == 2", "x in (1, 2)", id="equals_or_equals"),
    pytest.param("x > 1", "1 < x", id="mirrored"),
    pytest.param("0 < x < 9", "x > 0 and x < 9", id="chain"),
    pytest.param("x if x else y", "x or y", id="if_expression"),
]


def assert_note(old: str, new: str, cwd: Path, noted: bool) -> None:
    assert broken_by_a_stand_in(old, new) == noted
    result = check(old, new, cwd=cwd, verdict="SAME")
    assert (ODD_NOTE in result.data["notes"]) == noted, result.data["notes"]
    lines = result.text.out.splitlines()
    assert (f"  note: {ODD_NOTE}" in lines) == noted, result.text.out


@pytest.mark.parametrize(("old", "new"), NOTED)
def test_same_with_the_note(tmp_path: Path, old: str, new: str) -> None:
    assert_note(old, new, tmp_path, noted=True)


@pytest.mark.parametrize(("old", "new"), NOT_NOTED)
def test_same_without_the_note(tmp_path: Path, old: str, new: str) -> None:
    assert_note(old, new, tmp_path, noted=False)


def test_the_note_keeps_exit_code_zero(tmp_path: Path) -> None:
    for args in (("x != None", "x is not None"), ("x and y", "y and x")):
        for extra in ((), ("--json",)):
            assert run_cli("check", *args, *extra, cwd=tmp_path).code == 0


# Pairs that a stand-in would break, but whose verdict is not SAME.
@pytest.mark.parametrize(
    ("old", "new", "verdict"),
    [
        ("x != None", "x == 1", "DIFFERENT"),
        ("x and y", "y or x", "DIFFERENT"),
        ("x != None and callable(y)", "x is not None and isinstance(y, A)", "MAYBE"),
    ],
    ids=["different", "different_and", "maybe"],
)
def test_no_note_without_same(tmp_path: Path, old: str, new: str, verdict: str) -> None:
    result = check(old, new, cwd=tmp_path, verdict=verdict)
    assert ODD_NOTE not in result.data["notes"]
    assert ODD_NOTE not in result.text.out
