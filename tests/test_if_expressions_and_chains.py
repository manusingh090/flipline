"""SPEC.md section 3: `b if a else c`, and chains with a step outside the chain rule.

- `b if a else c` in a yes/no position is a condition on `a`, `b` and `c`, each in a
  yes/no position. Only the chosen branch is evaluated.
- A chain that has a step outside the rules stands for its steps joined with `and`,
  if every middle operand is a reference, a literal or `len()` of a reference.
  Otherwise it is one opaque part (3.1).

Expected answers come from these rules and from plain Python. Every `SAME` pair also
runs in plain Python on a fixed grid of values of many kinds, and must give the same
outcome on both sides there. `check()` in support.py replays every `DIFFERENT`
witness and runs it in plain Python.
"""

import ast
import time
from collections.abc import Mapping, Sequence
from itertools import product
from pathlib import Path
from types import CodeType
from types import SimpleNamespace as N

import pytest
from git_support import Repo, assert_timeline, module, timeline
from support import NUMBER_NOTE, Checked, F, check, outcome, python_outcome, run_cli


def plain(condition: str | CodeType, scope: Mapping[str, object]) -> str:
    """The outcome in plain Python: the truth value, or the type name of the error."""
    try:
        return str(bool(eval(condition, {}, dict(scope))))
    except Exception as error:  # noqa: BLE001 - any error is a valid outcome
        return type(error).__name__


def names_in(*conditions: str) -> list[str]:
    found = {
        node.id
        for condition in conditions
        for node in ast.walk(ast.parse(condition, mode="eval"))
        if isinstance(node, ast.Name)
    }
    return sorted(found - {"len"})


# Values of every kind the pairs below use: numbers, NaN, text, None, lists, dicts
# with and without the key `k`, objects with and without `a`, and objects that count
# as false.
GRID: list[object] = [
    False,
    True,
    0,
    1,
    2,
    -1,
    0.5,
    float("nan"),
    "",
    "ab",
    None,
    [],
    [1, 2],
    {},
    {"k": 0},
    {"k": 1},
    N(),
    N(a=0),
    N(a=1),
    F(),
    F(a=1),
]

# Enough for pairs that only ask for truth values, with five names or more.
TRUTH_GRID: list[object] = [False, True, 0, "ab", None, [], F()]


def assert_same_in_python(
    old: str, new: str, values: Sequence[object] = tuple(GRID)
) -> None:
    names = names_in(old, new)
    old_code, new_code = compile(old, "<old>", "eval"), compile(new, "<new>", "eval")
    for chosen in product(values, repeat=len(names)):
        scope = dict(zip(names, chosen, strict=True))
        assert plain(old_code, scope) == plain(new_code, scope), scope


def assert_assumes(result: Checked, part: str) -> None:
    """Section 4.8: the assumption names the part by its `ast.unparse` text."""
    text = ast.unparse(ast.parse(part))
    sentence = f"assumes {text} gives a fixed yes/no without error"
    assert any(sentence in found for found in result.data["assumptions"]), sentence
    assert sentence in result.text.out


def assumes_part(result: Checked, part: str) -> bool:
    return any(f"assumes {part} gives" in found for found in result.data["assumptions"])


def answers(shown: Mapping[str, object]) -> tuple[str, str]:
    """The old and new outcome of a verdict's JSON, or of one of its witnesses."""
    return outcome(shown["old"]), outcome(shown["new"])


# --- SAME -------------------------------------------------------------------------


# (old, new, cases, parts left to assume, whether 5.4's number note applies). The
# cases are given only where 4.3 fixes them: in `x if x else y` both names are used
# alone, so each gets just True and False, 4 cases. Each chain here has a step
# outside the rule: two names (`a < b`, `i < len(a)`) or a literal step on text
# (`1 < "a"`). The middle operand is a reference or a literal, so the chain becomes
# its steps joined with `and`, which is what the new side writes. Each opaque step
# keeps its own key (3.1), and `1 < "a"` is not opaque at all: its value is TypeError.
SAME_PAIRS = [
    ("x if x else y", "x or y", 4, [], False),
    ("0 <= i < len(a)", "0 <= i and i < len(a)", None, ["i < len(a)"], True),
    ("a < b < c", "a < b and b < c", None, ["a < b", "b < c"], False),
    ('x < 1 < "a"', 'x < 1 and 1 < "a"', None, [], True),
]


@pytest.mark.parametrize(
    ("old", "new", "cases", "parts", "noted"),
    SAME_PAIRS,
    ids=["or", "length_chain", "names_chain", "literal_chain"],
)
def test_same_pairs(
    tmp_path: Path,
    old: str,
    new: str,
    cases: int | None,
    parts: list[str],
    noted: bool,
) -> None:
    result = check(old, new, cwd=tmp_path, verdict="SAME")
    if cases is not None:
        assert result.data["cases_checked"] == cases
    assert len(result.data["assumptions"]) == len(parts), result.data["assumptions"]
    for part in parts:
        assert_assumes(result, part)
    # The whole chain is no longer one opaque part.
    assert not assumes_part(result, old)
    assert (NUMBER_NOTE in result.data["notes"]) == noted, result.data["notes"]
    assert_same_in_python(old, new)


def test_chain_with_a_length_in_the_middle(tmp_path: Path) -> None:
    # `len(a)` is the middle operand, so the chain is `0 < len(a) and len(a) < b`.
    # Section 3.1 may write the opaque step with its operands swapped, so only the
    # number of assumptions is checked, and that the whole chain is not one of them.
    old, new = "0 < len(a) < b", "0 < len(a) and len(a) < b"
    result = check(old, new, cwd=tmp_path, verdict="SAME")
    assert len(result.data["assumptions"]) == 1, result.data["assumptions"]
    assert not assumes_part(result, old)
    assert_same_in_python(old, new)


# The nested `if`-expression is true when its test is (`b` if `c`, else `d`) and `a`
# is, or when its test is false and `e` is. The new side writes exactly that with
# `and`, `or` and `not`. All five names are used alone, so each gets True and False
# (4.3): 32 cases.
NESTED = "a if (b if c else d) else e"
NESTED_AND_OR = "(c and b or not c and d) and a or not (c and b or not c and d) and e"


def test_nested_if_expressions_against_and_or(tmp_path: Path) -> None:
    result = check(NESTED, NESTED_AND_OR, cwd=tmp_path, verdict="SAME")
    assert result.data["cases_checked"] == 32
    assert result.data["assumptions"] == []
    assert_same_in_python(NESTED, NESTED_AND_OR, TRUTH_GRID)


def nested_in_test(depth: int) -> str:
    """`x if (x if (... y ...) else y) else y`: `x and y` at odd depths, else `y`."""
    text = "y"
    for _ in range(depth):
        text = f"x if ({text}) else y"
    return text


def nested_in_branch(depth: int) -> str:
    """`x if y else (x if y else (... y ...))`: `x and y` at every depth from 1."""
    text = "y"
    for _ in range(depth):
        text = f"x if y else ({text})"
    return text


# 60 levels are far below the 200 of 3.2, and `x` and `y` are used alone, so 4.3
# gives 4 cases: section 3 leaves only SAME, without assumptions. Nesting in the test
# is the case where rewriting each level into `and`/`or` would copy the test and
# double the condition 60 times.
@pytest.mark.parametrize(
    ("deep", "simple"),
    [(nested_in_test(60), "y"), (nested_in_branch(60), "x and y")],
    ids=["in_test", "in_branch"],
)
def test_sixty_nested_if_expressions_are_quick(
    tmp_path: Path, deep: str, simple: str
) -> None:
    assert deep.count(" if ") == 60
    assert_same_in_python(deep, simple)
    started = time.monotonic()
    first = run_cli("check", deep, simple, cwd=tmp_path)
    assert time.monotonic() - started < 5
    assert first.code == 0, first.text
    result = check(deep, simple, cwd=tmp_path, verdict="SAME")
    assert result.data["cases_checked"] == 4
    assert result.data["assumptions"] == []


# --- DIFFERENT ----------------------------------------------------------------------


# (old, new, witness, old and new outcome). The names are used alone, so each gets
# True and False (4.3); the witness is the simplest disagreeing combination (6.1).
# - `x if y else z` against `y and x or z`: with `y` true and `x` false, the old side
#   is `x`, but the new side falls through to `z`. No other combination disagrees.
# - `b if a else c` against `False`: one name true is the fewest; with only `c` true
#   the old side is `c`.
# - The two nested ones differ where `b` and `d` differ and `a` and `e` differ, so
#   at least two names are true, one of `b`, `d` and one of `a`, `e`, and `c` is
#   false. The ties are broken by the replay texts in name order (`False` before
#   `True`), so `a` and `b` are false.
# None of the witnesses is only None, 0, "" and False, so 5.5 labels each boundary.
DIFFERENT_PAIRS = [
    (
        "x if y else z",
        "y and x or z",
        {"x": False, "y": True, "z": True},
        ("False", "True"),
    ),
    ("b if a else c", "False", {"a": False, "b": False, "c": True}, ("True", "False")),
    (
        NESTED,
        "a if (d if c else b) else e",
        {"a": False, "b": False, "c": False, "d": True, "e": True},
        ("False", "True"),
    ),
]


@pytest.mark.parametrize(
    ("old", "new", "witness", "outcomes"),
    DIFFERENT_PAIRS,
    ids=["and_or", "against_false", "nested"],
)
def test_if_expressions_that_differ(
    tmp_path: Path,
    old: str,
    new: str,
    witness: dict[str, object],
    outcomes: tuple[str, str],
) -> None:
    result = check(
        old, new, cwd=tmp_path, verdict="DIFFERENT", label="boundary", witness=witness
    )
    assert answers(result.data) == outcomes
    assert result.data["assumptions"] == []
    assert (plain(old, witness), plain(new, witness)) == outcomes


def test_chain_with_a_raising_literal_step(tmp_path: Path) -> None:
    # Moved from test_not_handled.py. `x < 1 < "a"` is `x < 1 and 1 < "a"`, and
    # `1 < "a"` raises TypeError (3.1), so wherever `x < 1` is true the old side
    # raises. `x` is only ordered against 1, so it gets no bools (4.1), and the int
    # of smallest size below 1 is 0 (6.1).
    result = check(
        'x < 1 < "a"',
        "x < 1",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": 0},
    )
    assert answers(result.data) == ("TypeError", "True")
    assert result.data["assumptions"] == []


# --- errors -----------------------------------------------------------------------


def test_branch_not_taken_is_not_evaluated(tmp_path: Path) -> None:
    # A false `x` takes `y`, so `x.a` is never read on the old side; the new side
    # reads it and raises. `x` is used alone (the test), so besides its objects it
    # gets None, True, False, 0 and "" (4.3, combined as section 4 says), and an
    # object without `a` that counts as false (4.9). False ranks first (6.1). Every
    # false value without `a` gives the same crash, so all witnesses are asked for.
    old, new = "x.a if x else y", "x.a"
    result = check(
        old,
        new,
        "--witnesses",
        "20",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": False, "y": False},
    )
    assert answers(result.data) == ("False", "AttributeError")
    crashes = [item for item in result.data["witnesses"] if item["label"] == "crash"]
    for item in crashes:
        y = item["witness"]["y"]
        assert answers(item) == (python_outcome("y", {"y": y}), "AttributeError")
    assert {"False", "None", "F()"} <= {item["witness"]["x"] for item in crashes}
    assert plain(old, {"x": None, "y": True}) == "True"
    assert plain(new, {"x": None, "y": True}) == "AttributeError"


def test_test_that_raises_before_either_branch(tmp_path: Path) -> None:
    # With x=None, `x.a` raises before Python picks a branch, so `y` and `z` don't
    # matter. `x` is only used with its attribute, so it gets None and objects (4.6),
    # not the values of 4.3, and None ranks before objects (6.1). `y` and `z` are used
    # alone and get True and False.
    result = check(
        "y if x.a else z",
        "y",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": None, "y": False, "z": False},
    )
    assert answers(result.data) == ("AttributeError", "False")


# Both sides agree in Python, errors included, only because the test is evaluated
# first and only the branch it picks is evaluated after it. Evaluating a branch
# first would give `y["k"]`'s TypeError for x=None and y=None, where Python gives
# AttributeError; evaluating both branches would raise where `x` is false.
ERROR_PAIRS = [
    ('y["k"] if x.a else z', 'x.a and y["k"] or not x.a and z'),
    ("x.a if x else y", "x and x.a or not x and y"),
]


@pytest.mark.parametrize(("old", "new"), ERROR_PAIRS, ids=["test_first", "lazy"])
def test_errors_follow_python(tmp_path: Path, old: str, new: str) -> None:
    result = check(old, new, cwd=tmp_path, verdict="SAME")
    assert result.data["assumptions"] == []
    assert_same_in_python(old, new)


def test_error_of_the_test_comes_first_in_python() -> None:
    scope = {"x": None, "y": None, "z": True}
    assert plain('y["k"] if x.a else z', scope) == "AttributeError"
    assert plain('y["k"]', scope) == "TypeError"


# --- chains that stay whole, and MAYBE ----------------------------------------------


class Rising:
    """A call that answers 1, then 3, then 5: it changes its answer each time."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, value: object) -> int:
        self.calls += 1
        return 2 * self.calls - 1


def test_call_in_the_middle_keeps_the_chain_whole(tmp_path: Path) -> None:
    # `f(x)` is neither a reference, a literal nor `len()` of a reference, so the
    # chain is one opaque part, named as a whole. The new side has two other parts.
    old, new = "a < f(x) < c", "a < f(x) and f(x) < c"
    result = check(old, new, cwd=tmp_path, verdict="MAYBE")
    assert_assumes(result, old)
    # Python calls `f(x)` once on the old side and twice on the new side, so a call
    # that changes its answer tells them apart: 0 < 1 < 2, but then 3 < 2 is false.
    scope = {"a": 0, "c": 2, "x": None}
    assert plain(old, {**scope, "f": Rising()}) == "True"
    assert plain(new, {**scope, "f": Rising()}) == "False"


def test_chain_against_a_changed_step_stays_maybe(tmp_path: Path) -> None:
    # The chain is `a < b and b < c`, but `b < c` and `b <= c` are separate opaque
    # parts with independent answers (4.8), so a disagreement exists. The call `f(y)`
    # keeps it MAYBE: 5.4 tries real values only where there is no unknown call
    # (tests/test_search_cli.py shows the pair without it).
    old, new = "a < b < c and f(y)", "a < b and b <= c and f(y)"
    result = check(old, new, cwd=tmp_path, verdict="MAYBE")
    for part in ("b < c", "b <= c"):
        assert_assumes(result, part)
    assert not assumes_part(result, "a < b < c")
    assert "replay" not in result.text.out
    scope = {"a": 1, "b": 2, "c": 2, "y": None, "f": lambda value: True}
    assert (plain(old, scope), plain(new, scope)) == ("False", "True")


# --- blame ------------------------------------------------------------------------


# One function per form; module() puts the k-th `if` on line 2 + 5k.
FORMS = {
    "if_expression": "b if a else c",
    "branch_not_taken": "x.a if x else y",
    "names_chain": "a < b < c",
    "length_chain": "0 <= i < len(a)",
    "membership_chain": "0 < x in (1, 2)",
    "literal_chain": 'x < 1 < "a"',
}
LINES = {form: 2 + 5 * index for index, form in enumerate(FORMS)}


@pytest.fixture(scope="module")
def forms(tmp_path_factory: pytest.TempPathFactory) -> Repo:
    repo = Repo.create(tmp_path_factory.mktemp("forms") / "repo")
    repo.commit({"a.py": module(**FORMS)})
    return repo


# (form, case, what plain Python gives). Section 8: blame evaluates the case for
# real, with Python's own semantics, so its answer is plain Python's.
BLAME_CASES = [
    ("if_expression", {"a": "1", "b": "0", "c": "1"}, "False"),
    ("if_expression", {"a": "0", "b": "0", "c": "1"}, "True"),
    ("if_expression", {"a": "[]", "b": "1", "c": '""'}, "False"),
    ("branch_not_taken", {"x": "None", "y": "1"}, "True"),
    ("branch_not_taken", {"x": "N(b=1)", "y": "1"}, "AttributeError"),
    ("branch_not_taken", {"x": "N(a=0)", "y": "1"}, "False"),
    ("names_chain", {"a": "1", "b": "2", "c": "3"}, "True"),
    ("names_chain", {"a": "1", "b": "3", "c": "2"}, "False"),
    ("names_chain", {"a": "1", "b": '"x"', "c": "3"}, "TypeError"),
    # `3 < 1` is false, so Python never compares 1 with "x".
    ("names_chain", {"a": "3", "b": "1", "c": '"x"'}, "False"),
    ("length_chain", {"i": "0", "a": '"ab"'}, "True"),
    ("length_chain", {"i": "2", "a": "[1, 2]"}, "False"),
    ("length_chain", {"i": "0", "a": "None"}, "TypeError"),
    ("length_chain", {"i": "-1", "a": "None"}, "False"),
    ("membership_chain", {"x": "2"}, "True"),
    ("membership_chain", {"x": "3"}, "False"),
    ("membership_chain", {"x": "0"}, "False"),
    ("literal_chain", {"x": "0"}, "TypeError"),
    ("literal_chain", {"x": "1"}, "False"),
]


@pytest.mark.parametrize(("form", "names", "answer"), BLAME_CASES)
def test_blame_gives_what_python_gives(
    forms: Repo, form: str, names: dict[str, str], answer: str
) -> None:
    assert python_outcome(FORMS[form], names) == answer
    case = ", ".join(f"{name}={value}" for name, value in names.items())
    result = forms.blame(f"a.py:{LINES[form]}", case)
    assert result.code == 0, result.text
    (row,) = timeline(result.out)
    assert (row.outcome, row.flipped, row.introduced) == (answer, False, True)


# (old, new, case). Each change keeps the shape and changes one operator or literal,
# so blame pairs the two versions (section 7, rule 3). Plain Python gives different
# answers for the case, so the newer commit is a flip.
FLIPS = [
    ("b if a > 1 else c", "b if a > 2 else c", {"a": "2", "b": "1", "c": "0"}),
    ("a < b < c", "a < b <= c", {"a": "1", "b": "2", "c": "2"}),
    ("0 <= i < len(a)", "0 < i < len(a)", {"i": "0", "a": '"ab"'}),
    ("0 < x in (1, 2)", "0 < x in (1, 3)", {"x": "2"}),
]


@pytest.mark.parametrize(
    ("old", "new", "names"),
    FLIPS,
    ids=["if_expression", "names_chain", "length_chain", "membership_chain"],
)
def test_blame_finds_the_flip(
    tmp_path: Path, old: str, new: str, names: dict[str, str]
) -> None:
    before, after = python_outcome(old, names), python_outcome(new, names)
    assert before != after
    repo = Repo.create(tmp_path / "repo")
    first = repo.commit({"a.py": module(f=old)})
    second = repo.commit({"a.py": module(f=new)})
    case = ", ".join(f"{name}={value}" for name, value in names.items())
    result = repo.blame("a.py:2", case)
    assert result.code == 1, result.text
    assert_timeline(repo, result, [(second, after), (first, before)])
