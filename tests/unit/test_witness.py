import math
import subprocess
import sys

import pytest

from flipline.compare import check
from flipline.parse import Reference, parse_pair
from flipline.values import values_for
from flipline.values.ranking import FalseObject, ranked
from flipline.verdicts import Err, Ok, Outcome, Value
from flipline.witness import (
    Findings,
    assignments,
    label,
    outcome_text,
    replay_command,
    replay_program,
    shown_assignments,
)


def value(py: object) -> Value:
    (found,) = ranked([py])
    return found


def candidate(root: str, old: str, new: str, replay: str) -> Value:
    pair = parse_pair(old, new)
    found = values_for(Reference(root), pair.references)
    return next(v for v in found if v.replay == replay)


@pytest.mark.parametrize(
    ("old", "new", "values", "outcomes", "expected"),
    [
        ("x < 1", "False", {"x": "a"}, (Err("TypeError"), Ok(False)), "crash"),
        ("x < 1", "x > 1", {"x": "a"}, (Err("TypeError"), Err("TypeError")), None),
        ("x == x", "True", {"x": math.nan}, (Ok(False), Ok(True)), "NaN"),
        ("x < 5", "x <= 4", {"x": 4.5}, (Ok(True), Ok(False)), "fraction"),
        (
            "x in (1, 2, 3)",
            "x in (1, 2)",
            {"x": 3},
            (Ok(True), Ok(False)),
            "membership",
        ),
        (
            "x in ('a', 'b')",
            "x == 'a'",
            {"x": "b"},
            (Ok(True), Ok(False)),
            "membership",
        ),
        ("not x", "x is None", {"x": False}, (Ok(True), Ok(False)), "truthiness"),
        (
            "x > 18",
            "x >= 18 or x == 0",
            {"x": False},
            (Ok(False), Ok(True)),
            "boundary",
        ),
        ("x > 18", "x >= 18", {"x": 18}, (Ok(False), Ok(True)), "boundary"),
        ("True", "False", {}, (Ok(True), Ok(False)), "boundary"),
        # Only the branch that Python takes counts.
        (
            "x in (1, 2) if y else z",
            "x in (1, 3) if y else z",
            {"x": 2, "y": True, "z": False},
            (Ok(True), Ok(False)),
            "membership",
        ),
        (
            "x in (1, 2) if y else z",
            "x in (1, 3) if y else not z",
            {"x": 2, "y": False, "z": False},
            (Ok(False), Ok(True)),
            "boundary",
        ),
        # The comparisons are taken per subject (docs/NOTES.md, step 5): `2 < x` and
        # `x` test x, as `x in (0, 1)` does, and only the old condition reaches them.
        (
            "x in (0, 1) or 2 < x",
            "x in (1, 0)",
            {"x": 3},
            (Ok(True), Ok(False)),
            "membership",
        ),
        (
            "x in (0, 1) or x",
            "x in (1, 0)",
            {"x": 2},
            (Ok(True), Ok(False)),
            "membership",
        ),
        # Next to a literal that always raises, x is evaluated but not used alone.
        (
            "x == 1 / 0",
            "x == 1 << -1",
            {"x": False},
            (Err("ZeroDivisionError"), Err("ValueError")),
            "boundary",
        ),
        (
            "1 / 0 == x",
            "x and 1 / 0 == x",
            {"x": False},
            (Err("ZeroDivisionError"), Ok(False)),
            "crash",
        ),
    ],
)
def test_labels(
    old: str,
    new: str,
    values: dict[str, object],
    outcomes: tuple[Outcome, Outcome],
    expected: str | None,
) -> None:
    pair = parse_pair(old, new)
    found = label(pair, {name: value(py) for name, py in values.items()}, *outcomes)
    # Two different errors are not a crash on one side only.
    assert found == (expected or "boundary")


def test_missing_attribute_comes_before_nan() -> None:
    old, new = "x.a == x.a and x.b", "x.b and x.a == x.a"
    missing = candidate("x", old, new, 'N(a=float("nan"))')
    pair = parse_pair(old, new)
    assert label(pair, {"x": missing}, Ok(False), Ok(True)) == "missing key/attribute"


def test_membership_needs_the_membership_to_differ() -> None:
    pair = parse_pair("x in (1, 2) and y > 3", "x in (1, 2, 3) and y >= 3")
    values = {"x": value(1), "y": value(3)}
    assert label(pair, values, Ok(False), Ok(True)) == "boundary"


@pytest.mark.parametrize(
    ("old", "new", "x", "expected"),
    [
        ("not (x in (None,) and x)", "not (x in (None,) or x)", True, "boundary"),
        ("0 < x and x in (None,)", "x in (None,) or 0 < x", True, "boundary"),
        ("x in (None,) and x != x", "x in (None,) or x != x", None, "boundary"),
        ("not (0 < x or x in (1,)) and x", "0 < x or x in (1,)", False, "truthiness"),
        ("x in (1, 2) and x > 1", "x in (1, 2) and x >= 1", 1, "boundary"),
        # Python reaches the `in` in one condition only, but it is in both.
        ("x >= 1 and x in (1, 2)", "x > 1 and x in (1, 2)", 1, "boundary"),
        ("x > 1 and x in (1, 2)", "x >= 1 and x in (1, 2)", 1, "boundary"),
        ("x > 1 or x not in (3,)", "x >= 1 or x not in (3,)", 1, "boundary"),
        ("x >= 1 and x in (1, 2)", "x > 1 and x in (1, 3)", 1, "membership"),
        ("x > 1 or x in (1, 2)", "x > 1 or x in (2, 3)", 1, "membership"),
        ("x in (1, 2) or x > 5", "x in (3,) and x > 0", 2, "membership"),
    ],
)
def test_membership_with_the_same_answer_on_both_sides_does_not_count(
    old: str, new: str, x: object, expected: str
) -> None:
    found = label(parse_pair(old, new), {"x": value(x)}, Ok(True), Ok(False))
    assert found == expected


def findings_for(
    old: str, new: str, wanted: int, mismatches: list[dict[str, object]]
) -> Findings:
    pair = parse_pair(old, new)
    findings = Findings(pair, wanted)
    for found in mismatches:
        findings.add({k: value(v) for k, v in found.items()}, Ok(True), Ok(False))
    return findings


def test_one_witness_is_complete_once_the_notes_are_decided() -> None:
    findings = findings_for("x < 5", "x <= 4 or x != x", 1, [{"x": 4.5}])
    assert not findings.complete
    assert findings.notes() == ["only for fractions"]
    findings.add({"x": value(math.nan)}, Ok(False), Ok(True))
    assert findings.complete
    assert findings.notes() == []


def test_simplest_of_each_label_first_then_by_simplicity() -> None:
    mismatches: list[dict[str, object]] = [{"x": 1}, {"x": 2}, {"x": 4.5}, {"x": 3}]
    findings = findings_for("x < 5", "x <= 4", 3, mismatches)
    assert [assignments(w.values) for w in findings.shown()] == [
        "x=1",
        "x=4.5",
        "x=2",
    ]


def test_nan_note_names_the_variable_nan_in_every_mismatch() -> None:
    nan = math.nan
    every = findings_for("x", "y", 1, [{"x": nan, "y": 1}, {"x": nan, "y": nan}])
    assert every.notes() == ["only if x is NaN"]
    both = findings_for("x", "y", 1, [{"x": nan, "y": nan}])
    assert both.notes() == ["only if x and y are NaN"]
    either = findings_for("x", "y", 1, [{"x": nan, "y": 1}, {"x": 1, "y": nan}])
    assert either.notes() == ["only if x or y is NaN"]
    later = findings_for("x", "y", 1, [{"x": 1, "y": 1}, {"x": nan, "y": 1}])
    assert later.notes() == []


def test_outcome_text() -> None:
    assert [outcome_text(o) for o in (Ok(True), Ok(False), Err("KeyError"))] == [
        "True",
        "False",
        "ERROR(KeyError)",
    ]


def run(program: str) -> list[str]:
    done = subprocess.run(
        [sys.executable, "-I", "-c", program],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.splitlines()


@pytest.mark.parametrize(
    ("old", "new", "values", "expected"),
    [
        ("x > 18", "x >= 18", {"x": 18}, ["False", "True"]),
        ("x and x['a']", "True", {"x": {"b": 1}}, ["ERROR(KeyError)", "True"]),
        ("r and print", "r", {"r": True, "print": False}, ["False", "True"]),
        ("float == 1", "N", {"float": 1, "N": False}, ["True", "False"]),
        ("(x and\n  y)  # note", "x", {"x": True, "y": 0}, ["False", "True"]),
        ("e == 'it''s'", "False", {"e": "its"}, ["True", "False"]),
    ],
)
def test_replay_prints_both_outcomes(
    old: str, new: str, values: dict[str, object], expected: list[str]
) -> None:
    named = {name: value(py) for name, py in values.items()}
    assert run(replay_program(old, new, named)) == expected


def test_replay_command_is_posix_quoted() -> None:
    command = replay_command("x == 'a'", "x", {"x": value("a")})
    assert command.startswith("python3 -c 'import types; N = types.SimpleNamespace\n")
    assert "'\"'\"'a'\"'\"'" in command


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("x.a and x", "x.a", ["False", "True"]),
        (
            "not x.u and x.u.v and (x.u.w or True)",
            "not x.u and x.u.v",
            ["ERROR(AttributeError)", "True"],
        ),
        ("F.a and F", "F.a", ["False", "True"]),
    ],
)
def test_replay_defines_the_false_class_when_used(
    old: str, new: str, expected: list[str]
) -> None:
    witness = check(old, new).witness
    assert witness is not None
    program = replay_program(old, new, witness.values)
    assert program.count('F = type("F", (N,), {"__bool__": lambda s: False})') == 1
    assert run(program) == expected
    assert expected == [outcome_text(witness.old), outcome_text(witness.new)]


def test_replay_without_a_false_object_has_no_false_class() -> None:
    old, new = "x.a > 1", "x.a >= 1"
    witness = check(old, new).witness
    assert witness is not None
    assert assignments(witness.values) == "x=N(a=1)"
    assert "F = type(" not in replay_program(old, new, witness.values)


def named(**texts: str) -> dict[str, Value]:
    return {name: Value(None, text, 0) for name, text in texts.items()}


def test_up_to_12_names_are_all_shown() -> None:
    values = named(**{f"v{i}": "False" for i in range(12)})
    assert shown_assignments(values) == ", ".join(f"v{i}=False" for i in range(12))


def test_names_with_the_most_common_value_go_together() -> None:
    values = named(**{f"v{i}": "True" if i == 1 else "False" for i in range(300)})
    assert shown_assignments(values) == "v1=True, and 299 more names are False"
    one = named(**{f"v{i}": "False" if i == 12 else "True" for i in range(13)})
    assert shown_assignments(one) == ("v12=False, and 12 more names are True")
    assert shown_assignments(named(**{f"v{i}": "0" for i in range(14)})) == (
        "14 names are 0"
    )


def test_12_other_names_are_all_named() -> None:
    # 13 values, each once: the first is the most common one (docs/NOTES.md).
    values = named(**{f"v{i}": str(i) for i in range(13)})
    shown = ", ".join(f"v{i}={i}" for i in range(1, 13))
    assert shown_assignments(values) == f"{shown}, and 1 more name is 0"
    twice = named(**{f"v{i}": str(i % 13) for i in range(14)})
    shown = ", ".join(f"v{i}={i}" for i in range(1, 13))
    assert shown_assignments(twice) == f"{shown}, and 2 more names are 0"


def test_at_most_12_names_are_named() -> None:
    values = named(**{f"v{i}": str(i % 2) for i in range(30)})
    shown = ", ".join(f"v{i}=1" for i in range(1, 25, 2))
    assert shown_assignments(values) == f"{shown}, ... and 18 more"


def test_a_name_f_does_not_hide_the_false_class() -> None:
    values = {
        "F": Value(FalseObject(a=True), "F(a=True)", 0),
        "x": Value(FalseObject(b=1), "F(b=1)", 0),
    }
    program = replay_program("F.a and not x", "x.b == 1 and not F", values)
    # Both are true in plain Python: F and x are objects that count as false.
    assert run(program) == ["True", "True"]
