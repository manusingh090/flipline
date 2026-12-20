"""SPEC.md 5.4: before `MAYBE`, `check` tries a fixed list of real values.

When neither condition has an unknown call, `check` tries real values for the names,
attributes and constant keys, and evaluates both conditions for real. If both give
True or False and the answers differ, the verdict is `DIFFERENT` with that input.

SPEC.md fixes the list and its order but does not give it, so these tests never name
the input that is found. They check it instead: `check()` in support.py replays every
witness and runs it in plain Python, and `assert_found_by_trying` asks for answers
that are both True or False, the note, and no assumption left. Each pair also comes
with one input of plain values on which Python gives two different answers, to show
that a difference exists at all.
"""

import re
import time
from collections.abc import Mapping
from pathlib import Path

import pytest
from support import (
    TRIED_NOTE,
    Checked,
    assert_found_by_trying,
    check,
    outcome,
    run_cli,
    run_emitted_test,
)


def plain(condition: str, scope: Mapping[str, object]) -> str:
    """The outcome in plain Python: the truth value, or the type name of the error."""
    try:
        return str(bool(eval(condition, {}, dict(scope))))
    except Exception as error:  # noqa: BLE001 - any error is a valid outcome
        return type(error).__name__


def assert_not_tried(result: Checked) -> None:
    assert TRIED_NOTE not in result.data["notes"]
    assert TRIED_NOTE not in result.text.out


# (old, new, an input on which plain Python answers differently). Each pair has an
# opaque part (3.1) and no unknown call, so before 5.4 it was MAYBE. The last two are
# the pairs that tests/test_literal_values.py and test_if_expressions_and_chains.py
# now keep MAYBE with a call.
TRIED = [
    ("a < b", "a <= b", {"a": 0, "b": 0}),
    ('s < "b"', 's <= "a"', {"s": "ab"}),
    ("x + y > 10", "x > 10", {"x": 0, "y": 11}),
    ("k in d", "k not in d", {"k": 0, "d": {}}),
    ("v < (3, 9)", "v < (3, 10)", {"v": (3, 9)}),
    ("x + 1 > 60 * 60", "False", {"x": 3600}),
    ("a < b < c", "a < b and b <= c", {"a": 0, "b": 1, "c": 1}),
]
TRIED_IDS = [
    "names",
    "text",
    "arithmetic",
    "membership",
    "tuple",
    "arithmetic_on_literals",
    "chain",
]


@pytest.mark.parametrize(("old", "new", "example"), TRIED, ids=TRIED_IDS)
def test_tried_values_show_the_difference(
    tmp_path: Path, old: str, new: str, example: dict[str, object]
) -> None:
    assert {plain(old, example), plain(new, example)} == {"True", "False"}
    assert_found_by_trying(check(old, new, cwd=tmp_path, verdict="DIFFERENT"))


MEMBERSHIP = ("k in d", "k not in d")


def test_verify_confirms_a_tried_input(tmp_path: Path) -> None:
    # 5.8: --verify runs the replay in a separate Python and compares its answers.
    # It adds two JSON keys, so check() of support.py, which wants the keys of 6.4
    # exactly, is not used here.
    text = run_cli("check", *MEMBERSHIP, "--verify", cwd=tmp_path)
    data = run_cli("check", *MEMBERSHIP, "--verify", "--json", cwd=tmp_path).json
    assert text.code == 1, text.text
    assert f"  note: {TRIED_NOTE}" in text.out.splitlines()
    assert TRIED_NOTE in data["notes"]
    old, new = outcome(data["old"]), outcome(data["new"])
    assert {old, new} == {"True", "False"}
    assert re.findall(r"^  verified: (.*)$", text.out, re.MULTILINE) == [
        f"OK, Python gives {old} and {new}"
    ]
    assert data["verified"] is True
    assert [item["verified"] for item in data["witnesses"]] == [True]


def test_several_tried_inputs(tmp_path: Path) -> None:
    # With an empty dict `d`, every `k` gives False against True, and 5.6 shows up to
    # N witnesses, none twice. Several values for `k` and `{}` for `d` are on the
    # list (docs/NOTES.md, Improvements 9, 2), so all three are filled.
    result = check(*MEMBERSHIP, "--witnesses", "3", cwd=tmp_path, verdict="DIFFERENT")
    assert_found_by_trying(result)
    shown = [item["witness"] for item in result.data["witnesses"]]
    assert len(shown) == 3
    assert len({tuple(sorted(witness.items())) for witness in shown}) == 3
    assert all(set(witness) == {"k", "d"} for witness in shown)


def test_emitted_test_of_tried_inputs_passes(tmp_path: Path) -> None:
    # 5.7: one test per shown witness, passing without Flipline.
    emitted = tmp_path / "found.py"
    args = ["check", *MEMBERSHIP, "--witnesses", "3", "--emit-test", str(emitted)]
    assert run_cli(*args, cwd=tmp_path).code == 1
    done = run_emitted_test(emitted)
    assert done.returncode == 0, done.stdout
    assert "3 passed" in done.stdout


def test_json_of_a_tried_input_is_the_same_under_two_hash_seeds(
    tmp_path: Path,
) -> None:
    # 6.5: the list and its order are fixed, so a new hash seed changes nothing.
    args = ("check", *MEMBERSHIP, "--witnesses", "3", "--json")
    first = run_cli(*args, cwd=tmp_path, env={"PYTHONHASHSEED": "0"})
    second = run_cli(*args, cwd=tmp_path, env={"PYTHONHASHSEED": "12345"})
    assert (first.code, second.code) == (1, 1), first.text
    assert first.raw_out == second.raw_out
    assert TRIED_NOTE in first.json["notes"]


# Pairs that 5.4 leaves alone:
# - `a < b` against `b > a` is SAME (row 17), and SAME is never searched.
# - A pair with an unknown call stays MAYBE (row 42).
# - `x is 5` stays MAYBE (row 82): which ints Python keeps as one object is up to
#   the implementation.
# - `x < None` raises TypeError for every value, and 5.4 counts only answers that
#   are both True or False (row 94).
NOT_TRIED = [
    ("a < b", "b > a", "SAME"),
    ("is_valid(x)", "is_valid(y)", "MAYBE"),
    ("x is 5", "x == 5", "MAYBE"),
    ("x < None", "False", "MAYBE"),
]


@pytest.mark.parametrize(
    ("old", "new", "verdict"),
    NOT_TRIED,
    ids=["same", "unknown_call", "identity_with_int", "always_raises"],
)
def test_pairs_that_are_not_searched(
    tmp_path: Path, old: str, new: str, verdict: str
) -> None:
    result = check(old, new, cwd=tmp_path, verdict=verdict)
    assert_not_tried(result)
    assert result.data["assumptions"]


def test_same_keeps_both_assumptions(tmp_path: Path) -> None:
    result = check("a < b", "b > a", cwd=tmp_path, verdict="SAME")
    sentences = [
        "assumes a < b gives a fixed yes/no without error",
        "assumes b > a gives the same answer as a < b",
    ]
    for sentence in sentences:
        assert any(sentence in found for found in result.data["assumptions"])
        assert sentence in result.text.out
    assert len(result.data["assumptions"]) == 2


def condition_just_under_the_limit() -> str:
    """`x + y in (0, 1, 2, ...)`, as long as 3.2 allows: at most 10,000 characters."""
    numbers: list[str] = []
    while len(f"x + y in ({', '.join([*numbers, str(len(numbers))])})") <= 10_000:
        numbers.append(str(len(numbers)))
    return f"x + y in ({', '.join(numbers)})"


# Pairs that make the search work hard: a long condition, many names, many parts, a
# power that could grow without end, and text repeated a number of times. Each must
# finish well within 30 s, in its own process so that a hang ends at its timeout.
# Whether a difference is found depends on the list, so the verdict is left open,
# but a DIFFERENT must hold up in plain Python like any other.
HOSTILE = {
    "long": (condition_just_under_the_limit(), "x > 10"),
    "many_names": (" + ".join(f"v{i}" for i in range(100)) + " > 10", "v0 > 10"),
    "many_parts": (
        " or ".join(f"a{i} < b{i}" for i in range(30)),
        " or ".join([*(f"a{i} < b{i}" for i in range(29)), "a29 <= b29"]),
    ),
    "power": ("x ** y ** z > 10", "x > 10"),
    "repeated_text": ('"a" * x == "aaa"', "x == 3"),
}


@pytest.mark.parametrize(("old", "new"), HOSTILE.values(), ids=HOSTILE.keys())
def test_hostile_pairs_finish(tmp_path: Path, old: str, new: str) -> None:
    assert len(old) <= 10_000
    started = time.monotonic()
    result = run_cli("check", old, new, cwd=tmp_path, new_process=True)
    assert time.monotonic() - started < 30
    assert result.code in (1, 2, 3), result.text
    if result.code == 1:
        assert_found_by_trying(check(old, new, cwd=tmp_path, verdict="DIFFERENT"))


def test_long_condition_is_just_under_the_limit() -> None:
    assert 9_990 < len(condition_just_under_the_limit()) <= 10_000
