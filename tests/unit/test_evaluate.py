import math
from types import SimpleNamespace as N

import pytest

from flipline.errors import Undecided
from flipline.evaluate import (
    MissingValue,
    evaluate_concrete,
    evaluate_model,
)
from flipline.parse import parse
from flipline.verdicts import Err, Ok, Outcome


def python_outcome(source: str, names: dict[str, object]) -> Outcome:
    try:
        return Ok(bool(eval(source, {}, names)))
    except Exception as error:  # noqa: BLE001 - the outcome is whatever is raised
        return Err(type(error).__name__)


X_VALUES = [
    *(None, True, False, 0, 1, 2, 5, -5, 0.5, 1.0, 10**400, math.nan, math.inf),
    *("", "a", "abc", [], [0], (), {}, {"a": 1}, {0: "a"}, {"a": {}}, N(), N(a=1)),
    *(N(a=N(b=2)), N(a=N(b="q"))),
]
MODELLED = [
    *("x", "not x", "x and y", "x or y", "x and y or not x", "not (x and y)", "True"),
    *("x < 5", "5 > x", "x >= -5", "0 < x < 2", "0 < x == 1 != 2", "x == x", "x != x"),
    *("x == 1", "x == 1.0", "x == 'a'", "x != None", "x is None", "x is not True"),
    *(
        "x in (1, 'a', None)",
        "x not in [1, 2]",
        "x in {1, 2}",
        "x not in {1}",
        "x in ()",
    ),
    *("len(x) > 2", "not len(x)", "len(x) == 0 or x", "len(x) in {0, 3}"),
    *("x.a", "x.a > 0", "x.a.b == 2", "x is not None and x.a", "x.a and x is not None"),
    *("x['a']", "x['a'] == 1", "x[0] == 'a'", "x and x['a']['b']"),
    *("x < 5 or y", "y or x < 5", "y and x < 5", "x < 'a' and False or x"),
    *("bool(x)", "not bool(x)", "bool(x) and y", "bool(x or y)", "bool(bool(x.a))"),
    *("x == 1/0", "x.a == 1/0", "x in {[]}", "1/0 == x", "0 < x < 1/0", "y or x < 1%0"),
    *("x['a'] in (1, 1/0)", "len(x) == [[], {[]}]", "x is {[]: 1}", "x == [1/0, {[]}]"),
]


@pytest.mark.parametrize("source", MODELLED)
def test_both_modes_match_python(source: str) -> None:
    condition = parse(source)
    for x in X_VALUES:
        for y in (False, "y"):
            names = {"x": x, "y": y}
            expected = python_outcome(source, names)
            answers = {
                key: python_outcome(key, names) == Ok(True)
                for key in condition.unknowns
            }
            if not condition.unknowns:
                assert evaluate_model(condition, names, answers) == expected, (x, y)
            assert evaluate_concrete(condition, names, {}) == expected, (x, y)


@pytest.mark.parametrize(
    "source",
    [
        *(
            "x + y > 10",
            "x - y",
            "x * y == 6",
            "x / y > 1",
            "x // y",
            "x % y",
            "x ** y",
        ),
        *("x < y", "x is y", "x in y", "y in x", "x == y == 3", "x < y < 10"),
        *("x & y", "x | y", "x ^ y", "x << y", "x >> y", "x @ y", "~x", "+x", "-x < 0"),
        *(
            "x if y else z",
            "(x or y) == 3",
            "(x < y) is True",
            "(x and y, 1) == (y, 1)",
        ),
        *("x[1:]", "x[::2] == [1]", "x[y]", "x[:-1] == 'a'", "[x, y] == [3, 2]"),
        *("{x: y} == {3: 2}", "{**x} == {'a': 1}", "{'b': 1, **x}", "{x, y}", "{x: z}"),
        *(
            "f'{x}' == '3'",
            "f'{x!r:>{y}}|{y:03}'",
            "f'a{x!s}' == 'a3'",
            "f'{x!a}' < 'b'",
        ),
        *("f'{x:d}' == '3'", "'%s-%s' % (x, y) == '3-2'", "'a' 'b' in x", "x == b'a'"),
        *("x is ...", "x == 1j", "len(x) > y", "x.a + 1 == 2", "x['a'] + y"),
    ],
)
@pytest.mark.filterwarnings("ignore:Bitwise inversion:DeprecationWarning")
def test_concrete_mode_matches_python_on_opaque_parts(source: str) -> None:
    condition = parse(source)
    others = [2, 0, "a", [1, 2, 3], -1]
    for x in [*X_VALUES, 3, "ab", b"a", [1, 2, 3], ...]:
        for y in others:
            names = {"x": x, "y": y, "z": None}
            expected = python_outcome(source, names)
            assert evaluate_concrete(condition, names, {}) == expected, (x, y)


def test_evaluation_order_decides_which_error_is_seen() -> None:
    for source in ("x.a and y['b']", "y['b'] and x.a", "x.a < y['b']", "y['b'] < x.a"):
        names: dict[str, object] = {"x": None, "y": {}}
        outcome = evaluate_concrete(parse(source), names, {})
        assert outcome == python_outcome(source, names)
    assert evaluate_model(parse("x.a or y['b']"), names, {}) == Err("AttributeError")


@pytest.mark.parametrize("size", [2, 15, 16, 17, 18, 30, 31, 40])
@pytest.mark.parametrize("bad", [0, 1, 14, 15, 16, 17, 29, 30])
def test_order_of_errors_in_sets_and_dicts(size: int, bad: int) -> None:
    # An element that can't be hashed, then one that fails when it is evaluated.
    names: dict[str, object] = {"x": 1, "y": [], "z": None}
    elements = [str(i) for i in range(size)]
    elements[min(bad, size - 2)] = "y"
    elements[-1] = "z.q"
    as_keys = ", ".join(f"{element}: 0" for element in elements)
    for source in (
        f"x in {{{', '.join(elements)}}}",
        f"x in {{{as_keys}}}",
        f"x in {{{as_keys}, **z}}",
    ):
        outcome = evaluate_concrete(parse(source), names, {})
        assert outcome == python_outcome(source, names)


def test_each_operand_is_evaluated_once_in_a_chain() -> None:
    reads = []

    class Names(dict[str, object]):
        def __getitem__(self, name: str) -> object:
            reads.append(name)
            return 3

    # Chains that stay whole: one the model handles, one with a call in the middle.
    assert evaluate_concrete(parse("1 <= a <= 3 < 4"), Names(), {}) == Ok(True)
    assert evaluate_concrete(parse("a <= f(b) <= c"), Names(), {"f(b)": 3}) == Ok(True)
    assert reads == ["a", "a", "c"]
    reads.clear()
    # The others are their steps joined with `and` (SPEC.md 3): a name in the middle
    # is read once per step, which gives the same value.
    assert evaluate_concrete(parse("a < b < c"), Names(), {}) == Ok(False)
    assert evaluate_concrete(parse("a <= b <= c"), Names(), {}) == Ok(True)
    assert reads == ["a", "b", "a", "b", "b", "c"]


def test_model_mode_takes_answers_for_calls_and_opaque_parts() -> None:
    condition = parse("is_valid(x) and b > a")
    assert list(condition.unknowns) == ["is_valid(x)", "a < b"]
    for valid in (True, False):
        for less in (True, False):
            answers = {"is_valid(x)": valid, "a < b": less}
            assert evaluate_model(condition, {}, answers) == Ok(valid and less)


def test_model_mode_compares_the_answer_of_a_call() -> None:
    condition = parse("3 < f() < 5 and f() == f()")
    assert evaluate_model(condition, {}, {"f()": 4}) == Ok(True)
    assert evaluate_model(condition, {}, {"f()": 5}) == Ok(False)
    assert evaluate_model(condition, {}, {"f()": "a"}) == Err("TypeError")


def test_concrete_mode_takes_answers_only_for_calls() -> None:
    condition = parse("is_valid( x ) and total + fee(y) > 10")
    answers = {"is_valid(x)": True, "fee(y)": 4}
    assert evaluate_concrete(condition, {"total": 7}, answers) == Ok(True)
    assert evaluate_concrete(condition, {"total": 6}, answers) == Ok(False)


def test_a_missing_name_or_answer_is_not_an_outcome() -> None:
    for source, values, text in [
        ("x and zz", {"x": 1}, "zz"),
        ("x and f( x )", {"x": 1}, "f(x)"),
    ]:
        with pytest.raises(MissingValue) as caught:
            evaluate_concrete(parse(source), values, {})
        assert caught.value.text == text


@pytest.mark.parametrize(
    "source",
    ["x ** x ** x", "1 << x", "2 << x", "'a' * x", "x * [0]", "x ** x", "10 ** x > 5"],
)
def test_results_too_large_to_compute_are_refused(source: str) -> None:
    with pytest.raises(Undecided, match="too large"):
        evaluate_concrete(parse(source), {"x": 10**9}, {})


def test_large_results_that_fail_at_once_or_stay_small_are_not_refused() -> None:
    for source in ("'a' * x", "1 ** x", "0 << x", "(-1) ** x", "'' * 5"):
        names: dict[str, object] = {"x": 10**30}
        expected = python_outcome(source, names)
        assert evaluate_concrete(parse(source), names, {}) == expected


def test_deepest_allowed_condition_is_evaluated() -> None:
    assert evaluate_model(parse("not " * 200 + "x"), {"x": 1}, {}) == Ok(True)
    nested = "(" * 99 + "x" + " and y) or z" * 99
    assert evaluate_model(parse(nested), {"x": 1, "y": 1, "z": 0}, {}) == Ok(True)


def test_a_literal_that_always_raises_raises_after_the_left_side() -> None:
    condition = parse("x.a == 1/0")
    assert evaluate_model(condition, {"x": None}, {}) == Err("AttributeError")
    assert evaluate_model(condition, {"x": N(a=1)}, {}) == Err("ZeroDivisionError")
    assert evaluate_concrete(condition, {"x": None}, {}) == Err("AttributeError")


@pytest.mark.parametrize(
    ("source", "x"),
    [("{**{}, 1: 2} == x", {1: 2}), ("{**{0: 1}, 1: 2} == x", {0: 1, 1: 2})],
)
def test_keys_after_an_unpacked_dict_are_kept(source: str, x: object) -> None:
    found = evaluate_concrete(parse(source), {"x": x}, {})
    assert found == python_outcome(source, {"x": x}) == Ok(True)
