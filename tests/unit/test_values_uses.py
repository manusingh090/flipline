import math
from itertools import combinations
from types import SimpleNamespace

import pytest

from flipline.evaluate import evaluate_model
from flipline.parse import Use, parse, parse_pair
from flipline.values.uses import values_for_uses
from flipline.verdicts import Err, Ok, Value


def uses_in(*sources: str) -> list[Use]:
    """Return every use of the only reference or unknown call in the conditions."""
    found = []
    for source in sources:
        condition = parse(source)
        for uses in condition.references.values():
            found += uses
        for unknown in condition.unknowns.values():
            found += unknown.uses
    return found


def texts(*sources: str) -> list[str]:
    return [value.replay for value in values_for_uses(uses_in(*sources))]


PLAIN = {"None", "True", "False", "0", '""'}


def test_only_true_and_false_when_used_alone() -> None:
    assert texts("x", "not x") == ["False", "True"]
    assert texts("is_valid(x)") == ["False", "True"]
    assert texts("a < b") == ["False", "True"]


def test_other_uses_end_the_truth_only_shortcut() -> None:
    assert PLAIN <= set(texts("x", "x > 5"))
    assert PLAIN <= set(texts("len(x)", "x"))


@pytest.mark.parametrize("source", ["x == 5", "x != 'a'", "x is None", "x or x < 5"])
def test_truth_equality_and_identity_add_plain_values(source: str) -> None:
    assert PLAIN <= set(texts(source))


def test_equality_adds_nan() -> None:
    assert 'float("nan")' in texts("x == 'a'")
    assert 'float("nan")' in texts("x == x")
    assert 'float("nan")' not in texts("x is None")


def test_comparing_with_true_adds_another_true_value() -> None:
    assert "2" in texts("x == True")
    assert "2" in texts("x in (True,)")


def test_fraction_between_two_literals() -> None:
    assert "0.5" in texts("0 < x < 1")


def test_literals_of_both_conditions_are_combined() -> None:
    assert "4.5" in texts("x < 5", "x <= 4")


def test_ordering_adds_truthy_text() -> None:
    assert '"a"' in texts("x > 5")


def test_identity_with_true_or_false_adds_one() -> None:
    assert "1" in texts("x is True")
    assert "1" in texts("x is not False")
    assert "1" not in texts("x is None")


def test_set_membership_adds_an_unhashable_value() -> None:
    assert "[]" in texts("x in {1, 2}")
    assert "[]" not in texts("x in (1, 2)")


def test_set_membership_with_truthiness_adds_a_truthy_unhashable_value() -> None:
    assert {"[]", "[0]"} <= set(texts("x and x in {1, 2}"))
    # Only together with truthiness (SPEC.md 4.9).
    assert "[0]" not in texts("x in {1, 2}")


def test_set_membership_with_len_adds_unhashable_values_of_each_length() -> None:
    assert {"[]", "[0, 0]", "[0, 0, 0]", "[0, 0, 0, 0]", "N()"} <= set(
        texts("len(x) > 3 and x in {1, 2}")
    )


@pytest.mark.parametrize(
    ("sources", "wanted"),
    [
        (("x in {}", "x in set()"), {"set()"}),
        (("x in {}", "x in {1}"), {"set()"}),
        (("x not in {}", "x and x in {None}"), {"set()", "{0}"}),
        (("len(x) == 2 and x in {}", "x in {1}"), {"set()", "{0, 1}"}),
        (("len(x) == 30 and x in {}", "x in {1}"), {"set(range(30))"}),
    ],
)
def test_an_empty_dict_beside_a_set_adds_sets(
    sources: tuple[str, ...], wanted: set[str]
) -> None:
    assert wanted <= set(texts(*sources))


@pytest.mark.parametrize(
    "sources", [("x in {}",), ("x in {}", "x not in {}"), ("x in set()", "x in {1}")]
)
def test_no_sets_without_both_an_empty_dict_and_a_set(sources: tuple[str, ...]) -> None:
    assert not any("set" in text or "{" in text for text in texts(*sources))


def test_no_set_of_one_element_without_truthiness() -> None:
    # `{0}` only if the reference is also used for truthiness (SPEC.md 4.4).
    assert "{0}" not in texts("x in {}", "x in {1}")


def test_sets_tell_an_empty_dict_from_an_empty_set_as_python_does() -> None:
    old, new = parse("not x and x in {}"), parse("not x and x in set()")
    assert (
        evaluate_model(old, {"x": set()}, {}),
        evaluate_model(new, {"x": set()}, {}),
    ) == (
        Err("TypeError"),
        Ok(False),
    )


def test_len_with_ordering_adds_a_value_with_neither() -> None:
    assert "object()" in texts("len(x) > 3 or x < 5")
    assert {"object()", "N()"} <= set(texts("len(x) > 3 or x < 5 or x in {1}"))


def test_membership_tests_every_literal_and_something_else() -> None:
    assert {"None", "True", "5", '"b"'} <= set(texts("x in (None, True, 5, 'b')"))
    assert texts("x in ()")


def test_len_of_text_and_two_values_without_a_length() -> None:
    assert texts("len(x) > 3") == ["1", '""', '"aa"', '"aaa"', '"aaaa"', "None"]


def test_len_with_truthiness_adds_a_false_value_without_a_length() -> None:
    assert "F()" in texts("len(x) > 3", "not x")
    assert "F()" in texts("s not in (0, None) and not s and len(s) == 0")
    assert "F()" not in texts("len(x) > 3", "x is None")
    assert texts("x in {} and len(x) > 0 and x")[-3:] == ["[]", "[0]", "F()"]


def test_len_texts_differ_from_text_literals() -> None:
    found = [v.py for v in values_for_uses(uses_in("len(x) == 3 and x == 'aaa'"))]
    assert {"aaa", "bbb"} <= {value for value in found if isinstance(value, str)}


def test_empty_text_adds_something_else_that_is_empty() -> None:
    assert "()" in texts("not x or x == ''")
    assert "()" in texts("len(x) == 0 or x == ''")
    assert "()" not in texts("len(x) == 0 or x == 'a'")
    # Only with truthiness or len() (SPEC.md 4.9).
    assert "()" not in texts("x == ''")


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("x in (None, '') or x or x > 0.5", "x in (None, '') or x"),
        (
            "len(x) == 0 and x not in {''} and True",
            "len(x) == 0 and x not in {''} and False",
        ),
        ("not x", "x is None or x == 0 or x == ''"),
        ("not len(x)", "x == ''"),
        ("x and x in {1, 2}", "x and x in (1, 2)"),
        ("len(x) > 2 and x in {1, 2}", "len(x) > 2 and x in (1, 2)"),
        ("x in ()", "True"),
        ("x in (None, 1)", "x == 1"),
        ("len(x) == 'a' or x", "len(x) == 'a'"),
    ],
)
def test_pairs_that_once_looked_the_same(old: str, new: str) -> None:
    pair = parse_pair(old, new)
    (uses,) = pair.references.values()
    assert any(
        evaluate_model(pair.old, {"x": value.py}, {})
        != evaluate_model(pair.new, {"x": value.py}, {})
        for value in values_for_uses(uses)
    )


def test_compared_call_gets_the_candidates_of_a_reference() -> None:
    assert texts("f() > 3") == texts("x > 3")
    assert {"17", "18", "19", 'float("inf")'} <= set(texts("f() > 18"))


PARTS = [
    *("x", "x is None", "x is True", "x is False", "x == x"),
    *("x == 1", "x == 'ab'", "x == 'a'", "x == None", "x == True", "x == False"),
    *("x < 5", "x >= 0.0", "-1 < x < 1", "x > 1e400"),
    *("x in ()", "x in (1, 'b')", "x in (None, 0)", "x in (True,)", "x in {1, 'ab'}"),
    *("x == ''", "x in {'', 2}", "x in (None, '')", "x > 0.5"),
    *("len(x)", "len(x) > 2", "len(x) == 'a'", "len(x) == True", "len(x) in {1, 3.5}"),
]
VALUES = [
    *(None, True, False, 0, 1, 2, 5, -1, 0.0, 0.5, 1.0, 2.5, 1e300, math.nan),
    *(math.inf, -math.inf, 10**400, "", "a", "b", "ab", "cd", "abc", "a" * 50),
    *([], [0], [0, 1], [0] * 3, [None] * 30, (), (1,), (1, 2, 3), (0,) * 9),
    *({}, {"k": 1}, {1: 1, 2: 2}, frozenset(), object(), SimpleNamespace(a=1)),
]


def outcome(part: str, value: object) -> object:
    try:
        return bool(eval(part, {"x": value}))
    except TypeError as error:
        return type(error)


def is_ordinary(value: object) -> bool:
    return not isinstance(value, float) or math.isinf(value) or value.is_integer()


def test_every_value_behaves_like_a_candidate() -> None:
    # Ordinary values need an ordinary candidate, or the notes `only if x is NaN` and
    # `only for fractions` could be false.
    parsed = {part: uses_in(part) for part in PARTS}
    of_value = {part: [outcome(part, value) for value in VALUES] for part in PARTS}
    for size in (1, 2, 3):
        for parts in combinations(PARTS, size):
            found = values_for_uses([use for part in parts for use in parsed[part]])
            covered = {
                (is_ordinary(value.py), *(cached(part, value) for part in parts))
                for value in found
            }
            for place, value in enumerate(VALUES):
                behaviour = tuple(of_value[part][place] for part in parts)
                if is_ordinary(value):
                    assert (True, *behaviour) in covered, (parts, value)
                else:
                    assert {(True, *behaviour), (False, *behaviour)} & covered


OUTCOMES: dict[tuple[str, str, int], object] = {}


def cached(part: str, value: Value) -> object:
    key = (part, value.replay, id(type(value.py)))
    if key not in OUTCOMES:
        OUTCOMES[key] = outcome(part, value.py)
    return OUTCOMES[key]
