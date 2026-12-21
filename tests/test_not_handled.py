"""The limits listed under "Not handled" in SPEC.md section 13 and the README.

Each test shows the documented behaviour, and where it helps, plain Python with
a value outside the model, so the limit is visible rather than only described.
Items that a matrix row already shows are not repeated here.
"""

import ast
import re
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from git_support import Repo, assert_timeline, function, module, reported_pairs
from support import (
    NUMBER_NOTE,
    Checked,
    assert_found_by_trying,
    check,
    outcome,
    run_cli,
    value_of,
)


def assert_assumes(result: Checked, part: str) -> None:
    """Section 4.8: the assumption names the part by its `ast.unparse` text."""
    sentence = (
        f"assumes {ast.unparse(ast.parse(part))} gives a fixed yes/no without error"
    )
    assert any(sentence in text for text in result.data["assumptions"]), sentence
    assert sentence in result.text.out


def real(condition: str, **names: Any) -> str:
    """What plain Python gives, with values the model does not contain."""
    try:
        return str(bool(eval(condition, {}, names)))
    except Exception as error:  # noqa: BLE001 - any error is a valid outcome
        return type(error).__name__


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo.create(tmp_path / "repo")


# The `elif` is only reached when `x` is not None, so in its function the change
# cannot alter any result. Flipline compares the condition on its own.
REACHED_BEFORE = """\
def f(x, total):
    if x is None:
        return 0
    elif total > 100 or x is None:
        return 1
    return 2
"""
REACHED_AFTER = REACHED_BEFORE.replace("total > 100 or x is None", "total > 100")


def test_not_handled_reachability_is_not_checked(repo: Repo) -> None:
    repo.commit({"a.py": REACHED_BEFORE})
    repo.commit({"a.py": REACHED_AFTER})
    result = repo.diff("HEAD")
    assert result.code == 1, result.text
    (pair,) = reported_pairs(result.out)
    assert (pair.line, pair.function, pair.verdict) == (4, "f", "DIFFERENT")

    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    exec(REACHED_BEFORE, before)  # noqa: S102 - the test's own text above
    exec(REACHED_AFTER, after)  # noqa: S102
    for x in (None, 0, 1):
        for total in (0, 100, 101, float("nan")):
            assert before["f"](x, total) == after["f"](x, total)


class EqualAndUnequal:
    """A custom class whose `==` and `!=` both say yes."""

    def __eq__(self, other: object) -> bool:
        return True

    def __ne__(self, other: object) -> bool:
        return True

    __hash__ = object.__hash__


def test_not_handled_custom_equality_can_make_same_wrong(tmp_path: Path) -> None:
    old, new = "x == 1", "not x != 1"
    result = check(old, new, cwd=tmp_path, verdict="SAME")
    assert result.data["assumptions"] == []
    custom = EqualAndUnequal()
    assert (real(old, x=custom), real(new, x=custom)) == ("True", "False")


class Raises:
    def __call__(self, value: object) -> bool:
        raise ValueError(value)


class Alternates:
    """Answers False, then True, then False: a call with a side effect."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, value: object) -> bool:
        self.calls += 1
        return self.calls % 2 == 0


@pytest.mark.parametrize(
    ("old", "new", "values", "outcomes"),
    [
        ("f(x) and y", "y and f(x)", {"y": False}, ("ValueError", "False")),
        ("f(x) or not f(x)", "True", {}, ("False", "True")),
    ],
    ids=["raises", "different_answers"],
)
def test_not_handled_unknown_calls_that_raise_or_change_their_answer(
    tmp_path: Path,
    old: str,
    new: str,
    values: dict[str, object],
    outcomes: tuple[str, str],
) -> None:
    result = check(old, new, cwd=tmp_path, verdict="SAME")
    assert_assumes(result, "f(x)")
    function = Raises() if outcomes[0] == "ValueError" else Alternates()
    seen = real(old, f=function, x=1, **values), real(new, f=function, x=1, **values)
    assert seen == outcomes


def test_not_handled_condition_moved_to_another_file(repo: Repo) -> None:
    # `a.py` stays, so Git sees no rename and `git log --follow` sees no history
    # for `b.py` before the move. At x=18 the old `x > 18` was False.
    repo.commit({"a.py": module(keep="x < 0", check="x > 18")})
    moved = repo.commit({"a.py": module(keep="x < 0"), "b.py": module(check="x >= 18")})

    diff = repo.diff("HEAD")
    assert diff.code == 0, diff.text
    assert reported_pairs(diff.out) == []
    assert "removed" in diff.out

    blame = repo.blame("b.py:2", "x=18")
    assert blame.code == 0, blame.text
    assert_timeline(repo, blame, [(moved, "True")])


# `age >= 18` and `not minor` are 0.11 alike (difflib), differ in shape and parts and
# share no part, so no rule of section 7 pairs them. With two old conditions left the
# match is ambiguous, and blame has no single condition to name (section 8, step 6).
@pytest.mark.parametrize(
    ("older", "diff_line", "blame_reason"),
    [
        (
            ["age >= 18"],
            "UNKNOWN: possibly rewritten, not compared",
            r"possibly rewritten\W*from: age >= 18$",
        ),
        (
            ["age >= 18", "pension"],
            "UNKNOWN: ambiguous condition match",
            r"possibly rewritten$",
        ),
    ],
    ids=["one_old_condition", "two_old_conditions"],
)
def test_not_handled_conditions_rewritten_beyond_pairing(
    repo: Repo, older: list[str], diff_line: str, blame_reason: str
) -> None:
    repo.commit({"a.py": function(*older)})
    second = repo.commit({"a.py": function("not minor")})

    diff = repo.diff("HEAD")
    assert diff.code == 3, diff.text
    assert reported_pairs(diff.out) == []
    assert diff.out.count("removed: ") == len(older)
    assert "added: not minor" in diff.out
    assert diff_line in diff.out

    # The reason takes the place of `introduced`, which is not an UNKNOWN stop.
    blame = repo.blame("a.py:2", "minor=False")
    assert blame.code == 0, blame.text
    assert_timeline(repo, blame, [(second, "True")], introduced=False)
    assert re.search(blame_reason, blame.out, re.MULTILINE), blame.out
    assert ("from:" in blame.out) == (len(older) == 1)


def test_not_handled_list_indexing_is_a_dict_key(tmp_path: Path) -> None:
    # `items=None` is simpler (6.1), so the dict comes as a further witness (5.6).
    old, new = "x and items[0]", "items[0] and x"
    result = check(old, new, "--witnesses", "5", cwd=tmp_path, verdict="DIFFERENT")
    missing = [
        shown
        for shown in result.data["witnesses"]
        if value_of(shown["witness"]["items"]) == {}
    ]
    assert missing, result.data["witnesses"]
    assert outcome(missing[0]["new"]) == "KeyError"
    # A real empty list fails at the same place, but with another exception.
    assert real(new, items=[], x=False) == "IndexError"


FIXED_PARTS = ['x in {"a": 1}', 'x in ""', "x in [[]]", "x == []"]


# Section 13: these are fixed yes/no answers, unless a tried input shows a
# difference (5.4). No values are tried for a pair calling a built-in, so
# `callable(y)` keeps each part a fixed answer here: MAYBE, with its assumption.
@pytest.mark.parametrize("part", FIXED_PARTS)
def test_not_handled_parts_treated_as_a_fixed_answer(tmp_path: Path, part: str) -> None:
    result = run_cli("check", f"{part} and callable(y)", "callable(y)", cwd=tmp_path)
    assert result.code == 2, result.text
    assert result.first_line.startswith("MAYBE")
    normalised = ast.unparse(ast.parse(part))
    assert f"  assumes {normalised} gives a fixed yes/no without error" in result.out
    assert "replay" not in result.out


# Without a call, the values are tried. Each part is true in plain Python for some
# value (`"a"`, `""`, `[]` and `[]`), so a tried input can show it differs from
# False; which input is found is left to the fixed list.
@pytest.mark.parametrize("part", FIXED_PARTS)
def test_not_handled_parts_found_by_trying(tmp_path: Path, part: str) -> None:
    result = check(part, "False", cwd=tmp_path, verdict="DIFFERENT")
    assert_found_by_trying(result)


# Exact values strictly between 1.0 and the next float, where no float lies (4.1).
BETWEEN_FLOATS = ("x > 1.0", "x >= 1.0000000000000002")


@pytest.mark.parametrize(
    ("old", "new", "value"),
    [
        ("x == 1 or x > 1", "x >= 1", 1 + 0j),
        ("x == x and x >= 1", "x >= 1", Decimal("NaN")),
        (*BETWEEN_FLOATS, Fraction(1) + Fraction(1, 2**60)),
        (*BETWEEN_FLOATS, Decimal("1.0000000000000001")),
    ],
    ids=["complex", "decimal_nan", "fraction", "decimal"],
)
def test_not_handled_other_number_types(
    tmp_path: Path, old: str, new: str, value: object
) -> None:
    result = check(old, new, cwd=tmp_path, verdict="SAME")
    assert result.data["assumptions"] == []
    # SPEC 5.4: every pair here orders x against a number, so the SAME says so.
    assert NUMBER_NOTE in result.data["notes"]
    assert NUMBER_NOTE in result.text.out
    assert real(old, x=value) != real(new, x=value)


OUTSIDE_IF = {
    "assert": "def f(x):\n    assert x {} 3\n    return x\n",
    "comprehension": "def f(y):\n    return [i for i in y if i {} 3]\n",
    "conditional_value": "def f(x):\n    return 1 if x {} 3 else 0\n",
    "match_guard": (
        "def f(x):\n    match x:\n        case int() if x {} 3:\n"
        "            return 1\n    return 0\n"
    ),
}


@pytest.mark.parametrize("source", OUTSIDE_IF.values(), ids=OUTSIDE_IF.keys())
def test_not_handled_conditions_outside_if_elif_while(repo: Repo, source: str) -> None:
    repo.commit({"a.py": source.format(">")})
    repo.commit({"a.py": source.format(">=")})
    result = repo.diff("HEAD")
    assert (result.code, result.out) == (0, "no if, elif or while condition changed\n")


# Section 3: arithmetic on number literals stands for its value, and a step between
# two literals in a chain is decided at once (tests/test_literal_values.py), with its
# error if it raises (tests/test_if_expressions_and_chains.py). A comparison with a
# literal operand that always raises gives that error
# (tests/test_bool_and_raising_literals.py). Section 13 lists what is left: a bare
# operand of arithmetic that raises, and arithmetic too large to compute. Each stays
# an opaque part (3.1), a fixed yes/no without error keyed by its text. The verdicts
# follow the MAYBE rule of 5.4.
@pytest.mark.parametrize(
    ("old", "new", "part", "verdict", "values", "error"),
    [
        (
            "1 / 0 and x",
            "x and 1 / 0",
            "1 / 0",
            "SAME",
            {"x": False},
            "ZeroDivisionError",
        ),
        # 9 ** 9 ** 9 has 369,693,100 digits, so the test doesn't compute it either.
        ("9 ** 9 ** 9 > x", "x > 1", "9 ** 9 ** 9 > x", "MAYBE", None, None),
    ],
    ids=["division_reordered", "too_large"],
)
def test_not_handled_arithmetic_on_literals(
    tmp_path: Path,
    old: str,
    new: str,
    part: str,
    verdict: str,
    values: dict[str, object] | None,
    error: str | None,
) -> None:
    result = check(old, new, cwd=tmp_path, verdict=verdict)
    assert_assumes(result, part)
    if values is not None:
        # The assumption is wrong here: real Python raises on one side only.
        assert real(old, **values) != real(new, **values)
        assert error in (real(old, **values), real(new, **values))
