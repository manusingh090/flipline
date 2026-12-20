"""SPEC.md section 3: `bool(<operand>)` in a yes/no position stands for the operand,
and a comparison with a literal operand that always raises gives that error.

Where `bool()` counts as a yes/no, and what a literal operand is, come from
docs/NOTES.md (Improvements 5, 4.1): the whole condition, an operand of `and`/`or`
there and the operand of `not` there; a literal operand is made only of constants,
operators, tuples, lists, sets, dicts and comparisons of these, without subscripts.
Section 3 adds the three parts of `b if a else c` in a yes/no position.
"""

import ast
import re
from pathlib import Path

import pytest
from git_support import Repo, module, timeline
from support import NUMBER_NOTE, Checked, check, outcome, python_outcome, run_cli


def assert_assumes(result: Checked, part: str) -> None:
    """Section 4.8: the assumption names the part by its `ast.unparse` text."""
    text = ast.unparse(ast.parse(part))
    sentence = f"assumes {text} gives a fixed yes/no without error"
    assert any(sentence in found for found in result.data["assumptions"]), sentence
    assert sentence in result.text.out


# `x` is only used alone or under `not` (once `bool(x)` stands for `x`), so 4.3 gives
# it just True and False: 2 cases, 4 with `y` too, and 8 for the three parts of an
# `if`-expression. No call is left to assume.
@pytest.mark.parametrize(
    ("old", "new", "cases"),
    [
        ("bool(x)", "not not x", 2),
        ("bool(x)", "x", 2),
        ("not bool(x)", "not x", 2),
        ("bool(x) and y", "x and y", 4),
        ("y or bool(x)", "y or x", 4),
        # Moved from test_parts_that_stay_unknown: section 3 now puts the test of an
        # `if`-expression in a yes/no position.
        ("b if bool(a) else c", "b if a else c", 8),
    ],
    ids=["double_not", "alone", "under_not", "and_operand", "or_operand", "if_test"],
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
# has no operand, `9**9**9` is too large to compute, `[][0]` has a subscript, and
# the value model has no values for `x + 1`, before or after the operand that raises
# (NOTES: every other operand must be a reference, an unknown call or made of
# literals).
# Each part has a candidate answer that disagrees with the other side, so 5.4 gives
# MAYBE. The assumption names each part as written, as for `x + y > 10` in row 18.
@pytest.mark.parametrize(
    ("old", "new", "parts"),
    [
        ("x == 9**9**9", "False", ["x == 9 ** 9 ** 9"]),
        ("bool(x) and bool", "x and bool", ["bool(x)"]),
        ("bool()", "False", ["bool()"]),
        ("x == [][0]", "False", ["x == [][0]"]),
        ("x + 1 == 1/0", "False", ["x + 1 == 1 / 0"]),
        ("1/0 == x + 1", "False", ["1 / 0 == x + 1"]),
    ],
    ids=[
        "too_large",
        "bool_as_variable",
        "no_operand",
        "subscript",
        "sum",
        "sum_after",
    ],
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


def witness_lines(result: Checked) -> list[str]:
    lines = result.text.out.splitlines()
    assert lines[4].startswith("  replay: python3 -c "), result.text.out
    return lines[:4]


# (old, new, witness line, old answer, new answer). Every case of the model raises
# on the old side, where Python raises too, and the new side does not, so 5.5 labels
# it crash. The witness is the simplest of 6.1: False is the simplest value of all,
# and 4.3 gives it to a name used with `==`; a root with an attribute is None or an
# object (4.6), and None ranks first. `x in {[]}` is left open: SPEC gives no
# candidates for a set that can't be built, and any value shows the crash.
RAISING = [
    ("x == 1/0", "False", "x=False", "ERROR(ZeroDivisionError)", "False"),
    # Python never reads `x` here, but it is still a reference of the pair, so it
    # gets the candidates of section 4 and the same witness.
    ("1/0 == x", "False", "x=False", "ERROR(ZeroDivisionError)", "False"),
    ("x in {[]}", "False", None, "ERROR(TypeError)", "False"),
    ("x.a == 1/0", "False", "x=None", "ERROR(AttributeError)", "False"),
    # Moved from test_not_handled.py: `1 / 0 > 0` is a comparison whose literal
    # operand always raises, so it is no longer a fixed yes/no. `x` is truth-only.
    ("x and 1 / 0 > 0", "x", "x=True", "ERROR(ZeroDivisionError)", "True"),
]
RAISING_IDS = ["equal", "raising_first", "unhashable", "attribute_first", "and"]


FIELDS = ("old", "new", "shown", "old_answer", "new_answer")


@pytest.mark.parametrize(FIELDS, RAISING, ids=RAISING_IDS)
def test_comparison_with_a_raising_literal_gives_its_error(
    tmp_path: Path,
    old: str,
    new: str,
    shown: str | None,
    old_answer: str,
    new_answer: str,
) -> None:
    # check() also replays the witness and evaluates both sides in real Python.
    result = check(old, new, cwd=tmp_path, verdict="DIFFERENT", label="crash")
    lines = witness_lines(result)
    assert lines[0] == "DIFFERENT (crash)"
    assert lines[2:] == [f"  old: {old_answer}", f"  new: {new_answer}"]
    if shown is not None:
        assert lines[1] == f"  {shown}"
    else:
        assert re.fullmatch(r"  x=\S.*", lines[1]), lines[1]
    assert result.data["assumptions"] == []


@pytest.mark.parametrize(FIELDS, RAISING, ids=RAISING_IDS)
def test_verify_confirms_each_raising_comparison(
    tmp_path: Path,
    old: str,
    new: str,
    shown: str | None,
    old_answer: str,
    new_answer: str,
) -> None:
    result = run_cli("check", old, new, "--verify", cwd=tmp_path)
    assert result.code == 1
    assert re.findall(r"^  verified: (.*)$", result.out, re.MULTILINE) == [
        f"OK, Python gives {old_answer} and {new_answer}"
    ]
    data = run_cli("check", old, new, "--verify", "--json", cwd=tmp_path).json
    assert data["verified"] is True
    assert [item["verified"] for item in data["witnesses"]] == [True]


def test_left_operand_is_evaluated_first(tmp_path: Path) -> None:
    # Python looks up `x.a` before it divides, so an `x` without `a` gives
    # AttributeError and one with `a` gives ZeroDivisionError.
    result = check(
        "x.a == 1/0", "False", "--witnesses", "20", cwd=tmp_path, verdict="DIFFERENT"
    )
    seen = set()
    for item in result.data["witnesses"]:
        has_a = re.match(r"[NF]\(a=", item["witness"]["x"]) is not None
        wanted = "ZeroDivisionError" if has_a else "AttributeError"
        assert outcome(item["old"]) == wanted, item
        assert python_outcome("x.a == 1/0", item["witness"]) == wanted
        seen.add((item["witness"]["x"] == "None", has_a))
    # None, an object without `a` and an object with `a` are all candidates (4.6).
    assert seen == {(True, False), (False, False), (False, True)}


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    made = Repo.create(tmp_path / "repo")
    made.commit({"a.py": module(f="bool(x) or y")})
    return made


def test_blame_needs_the_operand_of_bool(repo: Repo) -> None:
    # Section 8: a name the condition at --rev needs, missing from the case, is an
    # input error naming it. `bool(x)` is evaluated as `x`, so no call is asked for.
    result = repo.blame("a.py:2", "y=1")
    assert result.code == 64
    assert result.out == ""
    assert result.err.startswith("error: ")
    assert re.search(r"(?<![\w(])x\b", result.err), result.err
    assert "bool(x)" not in result.err


@pytest.mark.parametrize(
    ("case", "names", "answer"),
    [
        ("x=0, y=1", {"x": "0", "y": "1"}, "True"),
        ("x=[], y=0", {"x": "[]", "y": "0"}, "False"),
        ("x=[0], y=0", {"x": "[0]", "y": "0"}, "True"),
    ],
)
def test_blame_evaluates_bool_of_the_operand(
    repo: Repo, case: str, names: dict[str, str], answer: str
) -> None:
    assert python_outcome("bool(x) or y", names) == answer
    result = repo.blame("a.py:2", case)
    assert result.code == 0
    (row,) = timeline(result.out)
    assert (row.outcome, row.flipped, row.introduced) == (answer, False, True)
