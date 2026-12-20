"""Checks of the oracle itself, on pairs whose answer is known from plain Python.

Nothing here needs Flipline. A judge that misses these could not be trusted to
judge the program.
"""

import ast
import math
import random
import sys
from types import SimpleNamespace

import oracle
import pytest

ALWAYS_AGREE = [
    ("not (a and b)", "not a or not b"),
    ("x in (1, 2)", "x == 1 or x == 2"),
    ("x not in {1, 2}", "not (x in {1, 2})"),
    ("1 < x", "x > 1"),
    ("x == 1", "x == 1.0"),
    ("0 < x < 1", "x > 0 and x < 1"),
    ("len(x) > 3", "len(x) >= 4"),
    ("len(x) > 3", "len(x) > 3 and x"),
    ("True", "x or not x"),
    ("x > 1.0", "x >= 1.0000000000000002"),
    ("x > 9007199254740993", "x >= 9007199254740994"),
    ("x == 'a'", "x in ('a',)"),
    ("user.age > 18 and user.age > 5", "user.age > 18"),
    ("is_valid(x) and y", "y and is_valid(x)"),
    ("a < b", "b > a"),
    ("a < b and x", "x and b > a"),
    ("x + y > 10", "10 < x + y"),
    ("0", "False"),  # SPEC.md rows 116 to 118
    ("x and 0", "False"),
    ("1 < 2", "True"),
    ("not ()", "[None] and {0: 0}"),
    ("[] in [1] or 'a' in ''", "None"),
    ("{1, True} == {1}", "(1, 'a') < (2,)"),
    ("x not in {}", "not x in {}"),
    ("x in set()", "x in {1} and False"),  # a set is looked up as a frozenset
    ("x > 2 ** 64", "x > 18446744073709551616"),
    ("x >= 7 // 2 + 0.5", "x >= 3.5"),
    ("x < float('inf')", "x < 1e999"),
    ("-float('inf') < x", "x > float('-inf')"),
    ("x < 1 < 2", "x < 1"),
    ("1 < 2 < x", "2 < x"),
    ("x == 1 == 1.0", "x == 1"),
    ("2 < 1 < x", "False"),
    ("x == float('nan')", "False"),
    ("x != float('inf') - float('inf')", "True"),
    ("x in [float('nan')]", "False"),  # a new NaN, never one from outside
    ("x in (float('nan'), 1)", "x == 1"),
    ("float('nan') == float('nan')", "False"),
    ("bool(x)", "not not x"),  # `bool(...)` as a yes/no stands for its operand
    ("not bool(x.a)", "not x.a"),
    ("bool(bool(x)) and bool(x or y)", "x and (x or y)"),
    ("bool(1 < 'a')", "1 < 'a'"),
    ("bool(x > 1)", "x > 1"),
    ("x == 1 / 0", "x != 1 % 0"),  # a literal that raises gives its error
    ("x.a > 1 / 0", "x.a in [1 // 0]"),  # after `x.a` is evaluated
    ("1 / 0 < x", "1 / 0 > y"),  # before anything else
    ("x == 1 == 1 / 0", "x == 1 and 1 / 0 == 0"),
    ("x == (1, 1 / 0)", "x == (1, 1 // 0)"),  # ZeroDivisionError either way
    ("x if x else y", "x or y"),  # SPEC.md 3: a condition on its three parts
    ("y if x else x", "x and y"),
    ("a if (b if c else d) else e", "a if (c and b or not c and d) else e"),
    ("x.a if x else y", "x and x.a or not x and y"),
    ("a if bool(x) else b", "a if x else b"),
    ("0 <= i < len(a)", "0 <= i and i < len(a)"),  # a chain read as its steps
    ("a < b < c", "a < b and b < c"),
    ("c > b > a", "a < b and b < c"),
    ("0 < x in (1, 2)", "0 < x and x in (1, 2)"),
    ("x < 1 < 'a'", "x < 1 and 1 < 'a'"),
    ("a < b < 1 / 0", "a < b and b < 1 // 0"),
    ("x.a < y['k'] < -1.5 is None", "x.a < y['k'] and y['k'] < -1.5 and False"),
]

CAN_DISAGREE = [
    ("x > 18", "x >= 18"),
    ("not (age < 18 or banned)", "age >= 18 and not banned"),
    ("0 < x < 1", "False"),
    ("x == x", "True"),
    ("not x", "x is None"),
    ("x is True", "x == True"),
    ("x is not None and x.flag", "x.flag and x is not None"),
    ("a and b or c", "a and (b or c)"),
    ("x < 5", "x <= 4"),
    ("x < 5", "x or x < 5"),
    ("x < -5", "x <= -6"),
    ("x > 100", "x > 100 and x < 1e400"),
    ("x > 9007199254740992", "x >= 9007199254740994"),
    ("x > 1.0", "x > 1.0000000000000002"),
    ("x in {1, 2}", "x == 1 or x == 2"),
    ("x == 0", "x == 0 and x is not False"),
    ("data['a'] and data['b']", "data['b'] and data['a']"),
    ("self.user['x'] > 1", "self.user['x'] >= 2"),
    ("user.profile.age > 18", "user.profile is not None and user.profile.age > 18"),
    ("items[0] > 1", "items[0] >= 2"),
    ("items[-1] > 1", "items[-1] >= 2"),
    ("len(x) > 0", "x"),
    ("not x or len(x) > 0", "True"),
    ("len(x) == 3 and x == 'aaa'", "len(x) == 3"),
    ("is_valid(x)", "is_ok(x)"),
    ("f(x) == f(x)", "True"),
    ("is_valid(x)", "is_valid(y)"),
    ("obj.count() > 3", "obj.count() >= 4"),
    ("x is 5", "x == 5"),
    ("x.a and x", "x.a"),
    ("x.user.a and x.user", "x.user.a"),
    (
        "x is not None and not x and x.a and (x.b or True)",
        "x is not None and not x and x.a",
    ),
    ("1 < 'a'", "False"),  # SPEC.md row 119
    ("{[]}", "True"),
    ("[] in {1}", "[] in [1]"),
    ("x and 1 < 'a'", "x and False"),
    ("x or {[]: 1}", "x"),
    ("x not in set()", "True"),  # only an unhashable value raises
    ("x in {}", "x in ()"),
    ("x in {}", "x in set()"),  # only a set: unhashable in a dict, not in a set
    ("set or x in {}", "set or x in {1} and False"),
    ("x < float('inf')", "x <= 1.7976931348623157e308"),  # ints past the floats
    ("x > float('-inf')", "x >= -1.7976931348623157e308"),
    ("x > 2 ** 64", "x > 2 ** 64 + 1"),
    ("x < 1 < 0", "False"),  # `x < 1` is still evaluated, and may raise
    ("x < float('nan')", "False"),
    ("x in {float('nan')}", "False"),
    ("bool(x) == True", "x"),  # compared, so an unknown call
    ("bool and bool(x)", "bool and x"),  # `bool` is a variable, so is `bool(x)`
    ("bool()", "False"),
    ("x == 1 / 0", "False"),
    ("x in {[]}", "False"),
    ("x.a == 1 / 0", "1 / 0 == x.a"),  # `x.a` may raise first
    ("len(x) == 1 / 0", "x == 1 / 0"),
    ("0 < x < 1 % 0", "0 < x"),
    ("x == 1 << -1", "x == 10.0 ** 400"),  # ValueError and OverflowError
    ("x if y else z", "y and x or z"),  # x=False, y=True, z=True
    ("x.a if x else y", "x.a"),  # only `x.a` is evaluated where `x` is false
    ("(x.a if x else y) if 1 < 'a' else z", "z"),  # the test raises first
    ("0 < x in (1, 2)", "x == 1"),  # SPEC.md row 95, x=2
    ("x < 1 < 'a'", "False"),
    ("a < b < c", "a < b and b <= c"),  # other opaque steps
    ("a < f(x) < c", "a < f(x) and f(x) < c"),  # one opaque part against two
]
# Only an object that counts as false shows the difference (SPEC.md row 114).
NEEDS_FALSE_OBJECT = [
    ("x.a and x", "x.a", "F(a=True)"),
    ("x.user.a and x.user", "x.user.a", "N(user=F(a=True))"),
    (
        "x is not None and not x and x.a and (x.b or True)",
        "x is not None and not x and x.a",
        "F(a=True)",
    ),
]


@pytest.mark.parametrize(("old", "new"), ALWAYS_AGREE)
def test_equal_conditions_give_no_disagreement(old: str, new: str) -> None:
    assert oracle.find_disagreement(old, new) is None


@pytest.mark.parametrize(("old", "new"), CAN_DISAGREE)
def test_different_conditions_are_told_apart(old: str, new: str) -> None:
    found = oracle.find_disagreement(old, new)
    assert found is not None
    if not oracle.unknown_parts(old, new):
        assert oracle.real_outcome(old, found.values) == found.old
        assert oracle.real_outcome(new, found.values) == found.new
    assert found.old != found.new


def test_only_nan_separates_a_negated_comparison() -> None:
    found = oracle.find_disagreement("x < 5", "not x >= 5")
    assert found is not None
    assert isinstance(found.values["x"], float)
    assert math.isnan(found.values["x"])


def test_the_judge_repeats_itself() -> None:
    pair = ("a > 1 and b.c < 2", "a >= 1 and b.c <= 2")
    assert repr(oracle.find_disagreement(*pair)) == repr(
        oracle.find_disagreement(*pair)
    )


@pytest.mark.parametrize(
    ("text", "values", "expected"),
    [
        ("x > 18", {"x": 19}, oracle.Outcome(True)),
        ("x and y", {"x": ""}, oracle.Outcome(False)),
        ("x < 5", {"x": "a"}, oracle.Outcome(None, "TypeError")),
        ("x.a", {"x": None}, oracle.Outcome(None, "AttributeError")),
        ("x['a']", {"x": {}}, oracle.Outcome(None, "KeyError")),
        ("x in {1}", {"x": []}, oracle.Outcome(None, "TypeError")),
        ("x in {}", {"x": []}, oracle.Outcome(None, "TypeError")),
        ("x in set()", {"x": []}, oracle.Outcome(None, "TypeError")),
        ("x in {}", {"x": {1}}, oracle.Outcome(None, "TypeError")),
        ("x in set()", {"x": {1}}, oracle.Outcome(False)),
        ("x not in {}", {"x": None}, oracle.Outcome(True)),
        ("x < float('inf')", {"x": 10**309}, oracle.Outcome(True)),
        ("x > 1e308", {"x": 10**309}, oracle.Outcome(True)),
        ("2 < 1 < x", {}, oracle.Outcome(False)),  # `x` is never looked at
        ("x < 1 < 0", {"x": "a"}, oracle.Outcome(None, "TypeError")),
        ("x in [float('nan')]", {"x": math.nan}, oracle.Outcome(False)),
        ("x < float('nan')", {"x": 1}, oracle.Outcome(False)),
        ("len(x) == 2", {"x": "ab"}, oracle.Outcome(True)),
        ("1 < 'a'", {}, oracle.Outcome(None, "TypeError")),
        ("{[]}", {}, oracle.Outcome(None, "TypeError")),
        ("{([],): 0}", {}, oracle.Outcome(None, "TypeError")),
        ("-'a'", {}, oracle.Outcome(None, "TypeError")),
        ("not {0: 0}", {}, oracle.Outcome(False)),
        ("-0.0", {}, oracle.Outcome(False)),
        ("bool(x)", {"x": ""}, oracle.Outcome(False)),
        ("bool(x.a)", {"x": None}, oracle.Outcome(None, "AttributeError")),
        ("bool and x", {"bool": 1, "x": 2}, oracle.Outcome(True)),
        ("x.a == 1 / 0", {"x": None}, oracle.Outcome(None, "AttributeError")),
        ("0 < x < 1 / 0", {"x": -1}, oracle.Outcome(False)),
        ("1 / 0 == x", {}, oracle.Outcome(None, "ZeroDivisionError")),
        ("x == 1 << -1", {"x": 1}, oracle.Outcome(None, "ValueError")),
        ("x.a if x else y", {"x": None, "y": 1}, oracle.Outcome(True)),
        ("x if y else z.a", {"x": 0, "y": 1}, oracle.Outcome(False)),
        ("x < 1 < 'a'", {"x": 0}, oracle.Outcome(None, "TypeError")),
        ("x < 1 < 'a'", {"x": 1}, oracle.Outcome(False)),
    ],
)
def test_outcomes_are_pythons_own(
    text: str, values: dict[str, object], expected: oracle.Outcome
) -> None:
    assert oracle.real_outcome(text, values) == expected


@pytest.mark.parametrize(("old", "new", "only"), NEEDS_FALSE_OBJECT)
def test_objects_that_count_as_false_are_drawn(old: str, new: str, only: str) -> None:
    search = oracle.Search(old, new)
    assert search.complete
    found = [repr(disagreement.values["x"]) for disagreement in search]
    assert found == [repr(oracle.rebuild(only))]
    values = {"x": oracle.rebuild(only)}
    assert oracle.real_outcome(old, values) != oracle.real_outcome(new, values)
    plain = {"x": oracle.rebuild(only.replace("F(", "N("))}
    assert oracle.real_outcome(old, plain) == oracle.real_outcome(new, plain)


def test_replay_texts_become_values() -> None:
    assert oracle.rebuild("N(user={'x': 1.5})") == SimpleNamespace(user={"x": 1.5})
    assert oracle.rebuild("set()") == set()
    assert oracle.rebuild("{0}") == {0}
    assert oracle.rebuild("set(range(30))") == set(range(30))
    assert oracle.rebuild('float("-inf")') == -math.inf
    assert type(oracle.rebuild("object()")) is object
    false = oracle.rebuild("F(a=True)")
    assert isinstance(false, SimpleNamespace)
    assert not false
    assert false.a is True
    assert repr(false) == "F(a=True)"
    nested = oracle.rebuild("N(user=F(), d={'k': F(b=0)})")
    assert nested and not nested.user and not nested.d["k"]


@pytest.mark.parametrize(
    ("text", "unknown"),
    [
        ("x < 5 and data['a'].b in (1, None)", set()),
        ("1 < len(x) <= 3 and x == x and x is not None", set()),
        ("is_valid(x) and obj.count() > 3", {"is_valid(x)", "obj.count()"}),
        ("b > a or a < b", {"a < b"}),
        ("x + y > 10", {"10 < x + y"}),
        ("x < None", {"None > x"}),
        ("0 < x in (1, 2)", set()),  # SPEC.md 3: its steps, both modelled
        ("a < b < 3", {"a < b"}),
        ("c > b > a", {"b < c", "a < b"}),
        ("0 <= i < len(a)", {"i < len(a)"}),
        ("x < len(y) < z", {"len(y) > x", "len(y) < z"}),
        ("x.a < y['k'] < -1.5 is None", {"x.a < y['k']"}),
        ("x < None < 1", {"None > x"}),  # `None < 1` raises
        ("x < 1 < 2 in y", {"2 in y"}),
        ("a < f(x) < 3", {"a < f(x) < 3"}),  # an unknown call in the middle
        ("x < [1] < y", {"x < [1] < y"}),  # no section 3 literal in the middle
        ("x if y else z", set()),
        ("not (x if x else y) or (a < b if c else f(x))", {"a < b", "f(x)"}),
        ("(x if y else z) == 1", {"1 == (x if y else z)"}),  # no yes/no is asked
        ("a if (b if c > 1 else 1 / 0) else d", {"1 / 0"}),
        ("x in 'abc'", {"x in 'abc'"}),
        ("0 or None or 'a' or -1.5 or -'a'", set()),
        ("1 < 2 < 'a' and (1, [not 0]) and {(): {None}} != {}", set()),
        ("[] in {1} or not {[]}", set()),
        ("1 + 1 == 2", set()),  # arithmetic on number literals stands for its value
        ("x > 2 ** 64 or float('-inf') < y or z == float('nan')", set()),
        ("x < 1 < 2 and 2 < 1 < y", set()),
        ("x > 1 / 0", set()),  # a literal that raises is evaluated (section 3)
        ("x.a == 1 % 0 or 1 / 0 < y or f(x) in [1 / 0] or len(s) is {[]}", {"f(x)"}),
        ("0 < x < 1 / 0 and x == 1 == {[]} and [1, 2] == -(1 // 0)", set()),
        ("x == [1 / 0, 9 ** 9 ** 9]", set()),  # raises before it gets too large
        ("x == ('a' * 999999, 1 / 0)", set()),
        ("x or 1 / 0", {"1 / 0"}),  # no comparison
        ("x + 1 == 1 / 0", {"1 / 0 == x + 1"}),  # no values for `x + 1`
        ("a < b < 1 / 0", {"a < b"}),  # nor for `a < b`, a step of its own now
        ("x == [1, 2] == 1 / 0", {"x == [1, 2] == 1 / 0"}),
        ("1 / 0 == x + 1", {"1 / 0 == x + 1"}),  # after it too
        ("x < 1 / 0 < y + 1", {"x < 1 / 0 < y + 1"}),
        ("1 / 0 == x in (1, 2)", set()),  # `in` in a chain: its steps
        ("1 / 0 < x is None", set()),
        ("1 / 0 < a < b and x == 1 / 0 == 'a' * 3", set()),  # never evaluated
        ("1 / 0 == f(x) or 1 / 0 < set()", {"f(x)", "set()"}),
        ("x in (1, 2) == 1 / 0", {"x in (1, 2) == 1 / 0"}),
        ("'a' * 3 == 1 / 0", {"'a' * 3 == 1 / 0"}),  # text arithmetic is no literal
        ("x == [9 ** 9 ** 9, 1 / 0]", {"[9 ** 9 ** 9, 1 / 0] == x"}),
        (
            "x == ('a' * 999999, 'b' * 2, 1 / 0)",  # over 1,000,000 characters made
            {"('a' * 999999, 'b' * 2, 1 / 0) == x"},
        ),
        ("x < 9 ** 9 ** 9", {"9 ** 9 ** 9 > x"}),  # too large to compute
        ("x == (-8) ** 0.5", {"(-8) ** 0.5 == x"}),  # complex
        ("x <= True + 1", {"True + 1 >= x"}),
        ("x < 1 < 'a'", set()),  # its steps; `1 < 'a'` raises
        ("(x,) == (1,)", {"(1,) == (x,)"}),
        ("x in {'a': 1}", {"x in {'a': 1}"}),
        ("x in {} or y.a not in set()", set()),
        ("f(x) in set() and x in {}", {"f(x)"}),
        ("x in set(()) or x in frozenset()", {"x in set(())", "x in frozenset()"}),
        ("set or x in set()", {"x in set()"}),  # `set()` calls the name `set`
        ("set.a and x in {}", set()),
        ("bool(x) and not bool(y.a) or bool(bool(z) or w)", set()),
        ("bool(f(x)) or bool(a < b)", {"f(x)", "a < b"}),
        ("bool(x) == True or bool(x) > 0", {"bool(x)"}),
        ("bool() or bool(x, y) or bool(x=1)", {"bool()", "bool(x, y)", "bool(x=1)"}),
        ("bool and bool(x)", {"bool(x)"}),  # `bool` is a variable in the pair
        ("a if bool(x) else b", set()),  # the test is a yes/no too
        ("bool or (a if bool(x) else b)", {"bool(x)"}),
    ],
)
def test_unknown_parts_follow_section_3_1(text: str, unknown: set[str]) -> None:
    assert oracle.unknown_parts(text, "True") == unknown


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("a < b", "b > a", {"b > a gives the same answer as a < b"}),
        ("a < b and x", "x and b > a", {"b > a gives the same answer as a < b"}),
        ("b > a", "b > a or c", set()),
        ("a < b", "a<b and (a < b)", set()),
        (
            "x + y > 10",
            "10 < x + y",
            {"x + y > 10 gives the same answer as 10 < x + y"},
        ),
        ("x < None", "None > x", {"x < None gives the same answer as None > x"}),
        (
            "f(a) == g(b)",
            "g(b) == f(a)",
            {"g(b) == f(a) gives the same answer as f(a) == g(b)"},
        ),
        (
            "x is SENTINEL",
            "SENTINEL is x",
            {"x is SENTINEL gives the same answer as SENTINEL is x"},
        ),
        ("is_valid(x)", "is_valid(x) and y", set()),
        ("0 < x in (1, 2)", "x in (1, 2) > 0", set()),
        ("x > 1", "1 < x", set()),
        (
            "c > b > a",
            "a < b < c",
            {
                "c > b gives the same answer as b < c",
                "b > a gives the same answer as a < b",
            },
        ),
        ("a < b if x else c", "b > a or x", {"b > a gives the same answer as a < b"}),
    ],
)
def test_mirrored_parts_follow_section_3_1(
    old: str, new: str, expected: set[str]
) -> None:
    assert oracle.mirrored_parts(old, new) == expected


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ("x.a > 1", "x['a'] > 1", {"attr and key"}),
        ("u.x.a", "u.x['a']", {"attr and key"}),
        ("len(x) > 0 and x[0] > 1", "x[0] > 1", {"len and key"}),
        ("len(x) > 0", "x.a > 1", {"len and attr"}),
        ("len(u.x) > 0 and u.x.a", "True", {"len and attr"}),
        ("len(u.name) > 0 and u.age > 1", "u['x'].a or u", {"attr and key"}),
        ("len(u.name) > 0 and u.age > 1", "u.d['x'].a or u", set()),
        ("len(x) > 0", "f(x.a) and x.a < y['b'] and g(x[0])", set()),
        ("x[0] == '#' and x in {'b'}", "x[0] == '#'", {"set and key", "text and key"}),
        ("x[0] == '#'", "x not in {'b'}", {"set and key", "text and key"}),
        ("x.a == x.a", "x in {None}", {"set and attr"}),
        ("x.a.b and x.a in {1}", "True", {"set and attr", "number and attr"}),
        ("x.a['b'] and x.a in {1}", "x", {"set and key", "number and key"}),
        ("x.a.b and x.a.b in {1}", "x and x.a", set()),
        ("x.a in {1} and x.b in {1}", "x in (True, None) or x in [False]", set()),
        ("x.a in {1} and x.b in {1}", "x in (1, 2) or x in [1]", {"number and attr"}),
        ("len(x.a) in {1} and x.a in {'b'}", "x.b", set()),
        ("f(x.a) and x in {1}", "x.a < y", set()),
        ("x.a and x in {y}", "x in {1} < 2", set()),
        ("x > 0 and x.real == 5", "x > 0 and False", {"number and attr"}),
        ("x == 'ab' and x[0] == 'a'", "x == 'ab' and False", {"text and key"}),
        ("u.n['k'] and 0 <= u.n < 1.5", "True", {"number and key"}),
        ("u.t in ('a', None)", "u.t.a", {"text and attr"}),
        ("x == -1", "x[0]", {"number and key"}),
        ("x is not None and x.a", "x == None or x != True", set()),
        ("x is True or x.a", "x in (None, False) or x[0] in {1}", {"attr and key"}),
        ("len(x) == 2", "x == x and x.a", {"len and attr"}),
        ("x < y and x.a", "x is 5 or x in 'abc' or f(x) > 1", set()),
        ("x > 2 ** 3 and x.a", "True", {"number and attr"}),
        ("x == float('nan')", "x[0]", {"number and key"}),
        ("2 < 1 < x", "x.a", set()),  # `x` is never compared there
        ("x.a == x.a", "x in {}", {"set and attr"}),
        ("x[0] is None", "x not in set()", {"set and key"}),
        ("len(x.a) in set() and x.a in {}", "x.b", set()),
        ("len(x) == 1 / 0", "x.a", {"len and attr"}),
        ("x == 1 / 0 or x in {[]} or x in [1 / 0]", "x.a", set()),  # no literal
        ("0 < x < 1 / 0", "x.a", {"number and attr"}),
        ("1 / 0 < x", "x.a or x['a']", {"attr and key"}),
        ("1 / 0 < x < 1", "x.a", set()),  # `x` is never compared there
        ("1 / 0 == x.a", "x > 0", {"number and attr"}),  # but it is a reference
        ("1 / 0 < len(x)", "x.a", {"len and attr"}),
        ("0 < x in (1, 2)", "x.a", {"number and attr"}),  # a chain read as its steps
        ("a < x < b", "x.a", set()),  # only opaque steps
        ("0 <= i < len(x)", "x.a", set()),
        ("x.a if x > 0 else y", "True", {"number and attr"}),
        ("y if x['k'] else len(x) > 1", "True", {"len and key"}),
    ],
)
def test_conflicting_uses_follow_section_3_2(
    old: str, new: str, expected: set[str]
) -> None:
    assert oracle.conflicts(old, new) == expected


@pytest.mark.parametrize(
    ("old", "new", "due"),
    [
        ("x > 1", "True", True),
        ("True", "x.a <= -1.5", True),
        ("d['k'] >= 2 ** 64", "d", True),
        ("x < float('nan')", "False", True),
        ("False and 0 < x", "False", True),  # never run, but a use all the same
        ("x < 1 < 0", "False", True),  # `x < 1` runs before the false step
        ("1 < 2 < x", "x", True),
        ("bool(x > 1)", "True", True),
        ("len(x) > 1", "x == 1 or x in (1, 2)", False),
        ("x > True", "x != 1.5", False),  # no number for ordering (section 3)
        ("x + 1 > 3", "-x < 0 or 1 < 2", False),
        ("2 < 1 < x", "1 < 'a' < x", False),  # Python never compares `x`
        ("x > float('1e5')", "x < y", False),
        # A chain read as its steps (SPEC.md 3), or an `if`-expression's part.
        ("x < 1 < 'a'", "True", True),
        ("0 < x in (1, 2)", "True", True),
        ("a < b < 3", "True", True),
        ("a < b < c", "True", False),
        ("x > 1 if y else z", "True", True),
        ("y if x is None else z", "True", False),
        # Left open by the spec: an unknown call, or an opaque part.
        ("f() > 3", "True", None),
        ("len(f()) > 3", "True", None),
        ("a < f(x) < 3", "True", None),
        ("(x if x > 1 else y) == 2", "True", None),
        ("x > 1 / 0", "True", False),  # `x` is never compared with it
        ("0 < x < 1 / 0", "True", True),
        ("x <= True + 1", "True", None),
        ("f(x > 1)", "True", None),
        ("bool(x > 1) or bool", "True", None),  # `bool(...)` is an unknown call
    ],
)
def test_the_note_on_numbers_follows_section_5_4(
    old: str, new: str, due: bool | None
) -> None:
    assert oracle.orders_a_name(old, new) is due
    assert oracle.orders_a_name(new, old) is due


@pytest.mark.parametrize(
    ("old", "new", "same"),
    [
        ("a and b", "a and b", True),
        ("a and b", "bool(a and b)", True),
        ("bool(bool(a) and b) or c", "a and b or c", True),
        ("(a and b) and c", "a and (b and c)", True),
        ("a if bool(x) else b", "a if x else b", True),
        ("0 < x < 1", "0 < x and x < 1", True),
        ("x < y < 1", "x < y and y < 1", True),  # `x < y` is an opaque part
        ("f(x) and a", "f( x ) and a", True),
        ("a < b", "b > a", True),  # one opaque part, keyed after mirroring (3.1)
        ("a and b", "b and a", False),
        ("(a or b) and c", "a or b and c", False),
        ("not not a", "a", False),
        ("bool(a) == True", "a", False),  # not a yes/no position
        ("bool(x) and bool", "x and bool", False),  # `bool` is a name here
        ("x == 1", "1 == x", False),
        ("0 < f(x) < 1", "0 < f(x) and f(x) < 1", True),  # one answer per call (4.8)
        ("a < f(x) < 3", "a < f(x) and f(x) < 3", False),  # one opaque part
        # Literals stand for their value (section 3), compared by type and repr.
        ("x < 60 * 60", "x < 3600", True),
        ("x < -1", "x < 0 - 1", True),
        ("x in (60 * 60, 1)", "x in (3600, 1)", True),
        ("x < 1e999", "x < float('inf')", True),
        ("x < 0 * 1e999", "x < float('nan')", True),  # NaN is NaN
        ("x < 3600", "x < 3600.0", False),
        ("x == 0", "x == False", False),
        ("x == 0.0", "x == -0.0", False),
        ("x < 0.1 + 0.2", "x < 0.3", False),
        # No value if it raises or is too large: kept as written, inside too.
        ("x < 1 / (2 - 2)", "x < 1 / 0", False),
        ("x < 9 ** 9 ** 9", "x < 9 ** 387420489", False),
    ],
)
def test_the_same_condition_is_read_by_section_3(
    old: str, new: str, same: bool
) -> None:
    assert oracle.same_condition(old, new) is same
    assert oracle.same_condition(new, old) is same


# Part 8 of the slow run: Flipline said SAME over the budget, as one condition.
FOLDED = (
    "not (not (((60 * 60 < bool(user.age) if 60 * 60 < bool(user.age) else"
    " 60 * 60 < bool(user.age) if 60 * 60 < bool(user.age) else"
    " bool(0 < x in (1, 2))) and 60 * 60 < user.age < 60 * 60) and bool(a < b))"
    " and bool(user.active) == 60 * 60)"
)


def test_arithmetic_on_literals_is_the_same_condition_as_its_value() -> None:
    new = FOLDED.replace("60 * 60 < user.age", "3600 < user.age")
    assert new != FOLDED
    assert oracle.same_condition(FOLDED, new)


@pytest.mark.parametrize(
    ("text", "error"),
    [
        ("1 / 0", "ZeroDivisionError"),
        ("-(1 // 0)", "ZeroDivisionError"),
        ("(1, 1 % 0)", "ZeroDivisionError"),
        ("{1: 2, (): 1 / 0}", "ZeroDivisionError"),
        ("{[]: 1 / 0}", "ZeroDivisionError"),  # the value comes before hashing
        ("{[]: 1}", "TypeError"),
        ("{1, []}", "TypeError"),
        ("'a' - 1", "TypeError"),
        ("1 @ 2", "TypeError"),
        ("not (1 < 'a')", "TypeError"),
        ("1 << -1", "ValueError"),
        ("10.0 ** 400", "OverflowError"),
        ("[float('nan'), 1 / 0]", "ZeroDivisionError"),
        ("[1 / 0, 9 ** 9 ** 9]", "ZeroDivisionError"),
        ("('a' * 999999, 1 / 0)", "ZeroDivisionError"),
        ("('a' * 999999, 'b' * 1, 1 / 0)", "ZeroDivisionError"),  # 1,000,000 made
        ("('a' * 499999 + 'b', 1 / 0)", "ZeroDivisionError"),  # 999,999 made
        ("('a' * 999998 + 'b', 1 / 0)", None),  # 999,998 and 999,999 made
        ("[1, 2]", None),
        ("'a' * 3", None),
        ("(-8) ** 0.5", None),
        ("9 ** 9 ** 9", None),  # too large to compute
        ("[9 ** 9 ** 9, 1 / 0]", None),
        ("('a' * 999999, 'b' * 2, 1 / 0)", None),
        ("[0] * 10 ** 12", None),
        ("x / 0", None),
        ("[][0]", None),
        ("1 if 1 else 1 / 0", None),
        ("1 and 1 / 0", None),
    ],
)
def test_errors_of_literal_operands_are_pythons_own(
    text: str, error: str | None
) -> None:
    """Section 3: a literal operand that always raises; one too large never counts."""
    assert oracle.literal_error(ast.parse(text, mode="eval").body) == error
    if error:
        assert oracle.real_outcome(text, {}).error == error


@pytest.mark.parametrize("sign", [1, -1])
def test_an_infinite_border_gets_ints_past_the_largest_float(sign: int) -> None:
    """`10**309 > 1e308`, but `10**309 < float("inf")`."""
    text = f"x < {'-' if sign < 0 else ''}float('inf')"
    variable = oracle.Pair(text, "True").variables["x"]
    values = oracle.plain_values(variable, random.Random(0))
    largest = sys.float_info.max
    assert any(
        type(value) is int and largest < sign * value < math.inf for value in values
    )


def test_values_looked_up_in_empty_sets_include_unhashable_ones() -> None:
    """Hashable, unhashable, and a set, which only `{}` finds unhashable."""
    pair = oracle.Pair("x in {}", "x not in set()")
    values = oracle.distinct_values(pair.variables["x"], random.Random(0))
    errors = {
        tuple(oracle.real_outcome(text, {"x": value}).error for text in pair.uses["x"])
        for value in values
    }
    assert errors == {(None, None), ("TypeError", "TypeError"), ("TypeError", None)}


@pytest.mark.parametrize(("names", "fewest"), [("abcd", 0), ("abcde", 4)])
def test_missing_attributes_follow_section_4_6(names: str, fewest: int) -> None:
    condition = " and ".join(f"x.{name}" for name in names)
    variable = oracle.Pair(condition, "True").variables["x"]
    values = oracle.distinct_values(variable, random.Random(0))
    present = [len(vars(v)) for v in values if isinstance(v, SimpleNamespace)]
    assert min(present) == fewest
    assert max(present) == len(names)


@pytest.mark.parametrize(
    ("old", "new", "calls"),
    [
        ("a < b", "x in {}", set()),
        ("len(x) + 1 > y", "True", set()),  # `len()` of a reference
        ("bool(a) and b < c", "a if bool(x) else b", set()),  # where a yes/no is asked
        ("x == float('nan')", "x < float('-inf')", set()),
        ("x in set()", "True", set()),  # looked in: the empty set of section 3
        ("f(x) < y", "y > 2", {"f(x)"}),  # inside an opaque part too
        ("bool(a) < b", "True", {"bool(a)"}),  # compared, not a yes/no
        ("x < float(y)", "x == set()", {"float(y)", "set()"}),
        ("bool and bool(x)", "True", {"bool(x)"}),  # `bool` is a name here
        ("x in set() or set", "True", {"set()"}),
        ("x.lower() == 'a'", "len(x + y) > 1", {"x.lower()", "len(x + y)"}),
    ],
)
def test_unknown_calls_follow_sections_3_and_4_8(
    old: str, new: str, calls: set[str]
) -> None:
    assert oracle.unknown_calls(old, new) == calls


@pytest.mark.parametrize(
    ("text", "loose"),
    [
        ("x is None", set()),
        ("None is not x", set()),
        ("x is True or x is not False", set()),
        ("a < b is None", set()),
        ("x is SENTINEL", {"x is SENTINEL"}),
        ("x is 5", {"x is 5"}),
        ("a is not b", {"a is not b"}),
        ("x is None is y", set()),  # each step has a singleton beside it
    ],
)
def test_identities_without_a_singleton_are_found(text: str, loose: set[str]) -> None:
    assert oracle.loose_identities(text, "True") == loose
