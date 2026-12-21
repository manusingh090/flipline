"""Looking for a real input before answering MAYBE (SPEC.md 5.4)."""

import math
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from flipline import search
from flipline.compare import check
from flipline.parse import parse_pair
from flipline.verdicts import Ok, Verdict, Witness

SRC = Path(__file__).resolve().parents[2] / "src"


def python_gives(condition: str, witness: Witness) -> bool:
    """Plain Python's answer for the witness, built again from its replay text."""
    false_class = type("F", (SimpleNamespace,), {"__bool__": lambda s: False})
    made = {"N": SimpleNamespace, "F": false_class}
    scope: dict[str, object] = dict(made)
    for name, value in witness.values.items():
        scope[name] = eval(value.replay, dict(made))
    return bool(eval(condition, scope))


def found(old: str, new: str, witnesses: int = 1) -> Verdict:
    verdict = check(old, new, max_witnesses=witnesses)
    assert verdict.kind == "DIFFERENT", verdict
    assert verdict.notes[0] == search.FOUND_NOTE
    assert verdict.assumptions == ()
    for witness in verdict.witnesses:
        assert witness.old == Ok(python_gives(old, witness))
        assert witness.new == Ok(python_gives(new, witness))
        assert witness.old != witness.new
    return verdict


def shown(verdict: Verdict) -> dict[str, str]:
    assert verdict.witness is not None
    return {name: value.replay for name, value in verdict.witness.values.items()}


@pytest.mark.parametrize(
    ("old", "new", "values"),
    [
        # 0 and 0 come first, so the simplest input is shown.
        ("a < b", "a <= b", {"a": "0", "b": "0"}),
        ('s < "b"', 's <= "a"', {"s": '"ab"'}),
        ("x + y > 10", "x > 10", {"x": "1", "y": "10"}),
        ("v < (3, 9)", "v < (3, 10)", {"v": "(3, 9)"}),
        ("user.age < limit", "user.age <= limit", {"user": "N(age=0)", "limit": "0"}),
        ('d["n"] < m', 'd["n"] <= m', {"d": '{"n": 0}', "m": "0"}),
    ],
)
def test_a_tried_input_shows_the_difference(
    old: str, new: str, values: dict[str, str]
) -> None:
    assert shown(found(old, new)) == values


def test_membership_against_its_negation() -> None:
    verdict = found("k in d", "k not in d")
    assert verdict.witness is not None
    assert verdict.witness.label == "membership"


def test_several_witnesses_are_all_real() -> None:
    verdict = found("k in d", "k not in d", witnesses=3)
    assert len(verdict.witnesses) == 3


@pytest.mark.parametrize(
    ("old", "new", "kind"),
    [
        ("a < b", "b > a", "SAME"),  # one opaque part, so nothing to search
        ("is_valid(x)", "is_valid(y)", "MAYBE"),  # an unknown call
        ("x is 5", "x == 5", "MAYBE"),  # `is` with a number depends on the build
        ("x is y", "x == y", "MAYBE"),  # a replay can't make two names one object
        ('"a" * x == "aaa"', "x == 3", "MAYBE"),  # `x=3.0` only gives an error
        ("a - b == 0", "a == b", "MAYBE"),  # differences are error against answer
        ('d.a < d["a"]', 'd.a <= d["a"]', "MAYBE"),  # attribute and key on one name
        ("x.__class__ < y", "x.__class__ <= y", "MAYBE"),
        # Only text could hold `items[1]`, and `"ab" < "b" < 0` raises.
        ("items < items[1] < 0", "not (items < items[1] < 0)", "MAYBE"),
    ],
)
def test_no_difference_is_claimed(old: str, new: str, kind: str) -> None:
    verdict = check(old, new)
    assert verdict.kind == kind
    assert search.FOUND_NOTE not in verdict.notes


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("a < b", "b > a"),
        ("x + y > 10 and z", "z and x + y > 10"),
        ("x == 3", "3 == x"),
        ("a < b or c", "c or a < b"),
    ],
)
def test_same_is_never_searched(
    old: str, new: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = check(old, new)

    def refuse(*_: object) -> None:
        raise AssertionError("searched")

    monkeypatch.setattr(search, "differences", refuse)
    assert check(old, new) == before
    assert before.kind == "SAME"


def test_values_come_simplest_first_then_from_the_conditions() -> None:
    pool = [value.replay for value in search._pool(parse_pair("x < 7", "x < (3, 9)"))]
    # The tuple comes before its own numbers, as ast.walk visits it first; values
    # already in the list (2 and 8) keep their first place.
    assert pool[:21] == [
        *("0", "1", "-1", "2"),
        *("7", "6", "8", "[7]"),
        *("(3, 9)", "(3, 8)", "(3, 10)", "[(3, 9)]"),
        *("3", "4", "[3]", "9", "10", "[9]"),
        *('""', '"a"', "None"),
    ]
    assert 'float("nan")' in pool
    assert [
        rank for rank in (value.rank for value in search._pool(parse_pair("x", "y")))
    ] == list(range(len(search._pool(parse_pair("x", "y")))))


def test_every_name_gets_its_own_nan() -> None:
    leaves = search._searchable(parse_pair("a == b", "a != b"))
    assert leaves is not None
    built = search.build(leaves, [math.nan, math.nan])
    assert built["a"] is not built["b"]
    nested = search.build(leaves, [[math.nan], [math.nan]])
    assert nested["a"] == nested["a"]  # one list holds one object
    assert nested["a"] != nested["b"]


def test_replays_of_built_values() -> None:
    assert search._replay(SimpleNamespace(a=1, b="x")) == 'N(a=1, b="x")'
    assert search._replay({"k": [0, (1,)]}) == '{"k": [0, (1,)]}'
    assert search._replay(math.nan) == 'float("nan")'
    assert search._replay(()) == "()"


def test_same_output_with_any_hash_seed() -> None:
    outputs = set()
    for seed in ("0", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": str(SRC)}
        done = subprocess.run(
            [sys.executable, "-m", "flipline", "check", "k in d", "k not in d"]
            + ["--witnesses", "3", "--json"],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        assert done.returncode == 1, done.stderr
        outputs.add(done.stdout)
    assert len(outputs) == 1


def long_pair() -> tuple[str, str]:
    # x * y and y * x are two opaque parts that never give different answers, so
    # every allowed try is made.
    rest = " and ".join(["(x <= y or y <= x)"] * 400)
    return f"x * y == 6 and {rest}", f"y * x == 6 and {rest}"


@pytest.mark.parametrize(
    ("old", "new", "kind"),
    [
        (*long_pair(), "MAYBE"),
        (" + ".join(f"v{i}" for i in range(60)) + " > 10", "v0 > 10", "MAYBE"),
        ("x ** y ** z > 10**18", "x > 10**18", "DIFFERENT"),
        ('"a" * x == "a" * 9223372036854775807', "x == 3", "MAYBE"),
        ("x ** 10**18 > y", "x > y", "DIFFERENT"),
    ],
)
def test_hostile_pairs_finish(old: str, new: str, kind: str) -> None:
    assert len(old) < 10_000
    start = time.perf_counter()
    assert check(old, new).kind == kind
    assert time.perf_counter() - start < 20


def test_a_negative_index_is_a_key_of_its_own() -> None:
    verdict = found("d[-1] < m", "d[-1] <= m")
    assert shown(verdict) == {"d": "{-1: 0}", "m": "0"}


@pytest.mark.parametrize(
    ("old", "new", "values"),
    [
        # A stand-in function returning 0 makes `not f(b)` true: a function can.
        ("f(b)", "not f(b)", {"f": "(lambda *a, **k: 0)", "b": "0"}),
        (
            "not self.is_in_memory_db()",
            "not is_uri and not self.is_in_memory_db()",
            {"self": "N(is_in_memory_db=(lambda *a, **k: 0))", "is_uri": "1"},
        ),
        (
            "is_valid(x) and a < b",
            "is_valid(x) and a <= b",
            {"is_valid": "(lambda *a, **k: 1)", "x": "0", "a": "0", "b": "0"},
        ),
        ("obj.count() > 3", "obj.count() > 4", {"obj": "N(count=(lambda *a, **k: 4))"}),
    ],
)
def test_a_called_function_gets_a_stand_in(
    old: str, new: str, values: dict[str, str]
) -> None:
    verdict = found(old, new)
    assert shown(verdict) == values
    assert verdict.notes[1].startswith("stand-in functions for ")


def test_the_note_names_each_stand_in() -> None:
    verdict = found("is_valid(x) and is_ok(x)", "is_valid(x) or is_ok(x)")
    assert verdict.notes == (
        search.FOUND_NOTE,
        "stand-in functions for is_ok, is_valid, each returning the value shown",
    )


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # A built-in function is never replaced: a replay with its own `isinstance`
        # would show nothing about the real one.
        ("isinstance(x, A)", "isinstance(x, B)"),
        ("hasattr(x, 'a')", "not hasattr(x, 'a')"),
        ("len(name.strip()) > 0", "len(name.strip()) > 1"),
        # One function answers the same whatever it is given.
        ("is_valid(x)", "is_valid(y)"),
        # A call on one side only, as when a function is renamed: the two could
        # well answer alike, so no stand-in shows a difference.
        ("is_valid(x)", "is_ok(x)"),
        ("width(x) > n", "str_width(x) > n"),
        ("is_valid(x) and a < b", "a <= b"),
        ("a and b", "not f(x) and a and b"),
        # A function that is also used as a value.
        ("callback and callback()", "callback()"),
        # The function is not a name or a path of names.
        ("' '.join(a) == b", "' '.join(a) != b"),
        ("f(x)(y)", "not f(x)(y)"),
        ("f(**k)", "not f(**k)"),
    ],
)
def test_some_calls_get_no_stand_in(old: str, new: str) -> None:
    verdict = check(old, new)
    assert verdict.kind == "MAYBE"
    assert search.FOUND_NOTE not in verdict.notes


@pytest.mark.parametrize(
    ("old", "new", "values"),
    [
        ("x and x.a < y", "x and x.a <= y", {"x": "N(a=0)", "y": "0"}),
        ('d and d["k"] < m', 'd and d["k"] <= m', {"d": '{"k": 0}', "m": "0"}),
        ("items and items[0] < m", "items[0] <= m", {"items": "{0: 0}", "m": "0"}),
        # Only an object that counts as false gets past `not x`.
        (
            "x is not None and not x and x.a < y",
            "x is not None and not x and x.a <= y",
            {"x": "F(a=0)", "y": "0"},
        ),
        (
            "x and x.check()",
            "x and not x.check()",
            {"x": "N(check=(lambda *a, **k: 0))"},
        ),
    ],
)
def test_a_name_used_alone_and_with_steps_holds_them(
    old: str, new: str, values: dict[str, str]
) -> None:
    assert shown(found(old, new)) == values


def test_a_name_used_alone_and_by_key_can_be_text() -> None:
    # `"a" < "a"` is false, so the chain stops before `< 0` can raise.
    old = "items < items[-1] < 0"
    verdict = found(old, f"not ({old})")
    assert shown(verdict) == {"items": '"a"'}


def test_a_name_used_alone_can_also_be_a_plain_value() -> None:
    # A dict holding `d["k"]` answers alike on both sides; `d=0` does not.
    verdict = found('d and d["k"] < m', 'd == 0 or d["k"] < m')
    assert shown(verdict)["d"] == "0"


def test_a_stand_in_returns_a_fresh_value_each_call() -> None:
    # A lambda builds a new list each call, so `[nan] == [nan]` is false for two.
    verdict = check("f() == f()", "f() == f() or True")
    assert verdict.kind == "DIFFERENT"
    assert verdict.witness is not None
    assert verdict.witness.old == Ok(python_gives("f() == f()", verdict.witness))


def test_the_replay_of_a_stand_in_and_a_false_holder() -> None:
    assert search._replay(search.StandIn(True)) == "(lambda *a, **k: True)"
    assert search._replay(search.FalseObject(a=1)) == "F(a=1)"


def test_an_input_is_shown_once_when_steps_are_left_out() -> None:
    # `x=[0]` leaves `x[0]` out, so tries that differ only in `x[0]` are one input.
    old = "(len(x) < obj.count() < 0) and (x[0] < obj.count() > x[0])"
    new = "len(x) < obj.count() < 0 or x[0] < obj.count() > x[0]"
    verdict = found(old, new, witnesses=20)
    shown_inputs = [
        tuple(sorted((name, v.replay) for name, v in witness.values.items()))
        for witness in verdict.witnesses
    ]
    assert len(shown_inputs) == len(set(shown_inputs))
