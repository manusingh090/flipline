import math
from types import SimpleNamespace

import pytest

from flipline.compare import check
from flipline.values.ranking import FalseObject, ranked, replay


def test_rank_order_of_kinds() -> None:
    values = [math.nan, math.inf, 0.5, [], None, "a", 7, True]
    assert [value.replay for value in ranked(values)] == [
        "True",
        "7",
        '"a"',
        "None",
        "[]",
        "0.5",
        'float("inf")',
        'float("nan")',
    ]


def test_smaller_and_shorter_values_come_first() -> None:
    values = [-3, 2, "ccc", "b", True, False, 0.5, -0.25, 2.0]
    assert [value.replay for value in ranked(values)] == [
        *("False", "True", "2", "2.0", "-3", '"b"', '"ccc"', "-0.25", "0.5")
    ]


def test_an_object_that_counts_as_false_comes_after_other_objects() -> None:
    values = [FalseObject(), [0], SimpleNamespace(), []]
    found = ranked(values)
    assert [value.replay for value in found] == ["N()", "[]", "[0]", "F()"]
    assert found[0].rank == found[1].rank < found[2].rank < found[3].rank


def test_equal_sizes_share_a_rank() -> None:
    first, second = ranked([5, -5])
    assert (first.replay, second.replay) == ("-5", "5")
    assert first.rank == second.rank


def test_duplicates_have_the_same_type_and_text() -> None:
    values = ranked([0, 0.0, False, 0, math.nan, -math.nan, "a", "a"])
    assert [value.replay for value in values] == [
        *("False", "0", "0.0", '"a"', 'float("nan")')
    ]


@pytest.mark.parametrize(
    "value",
    [
        *(0, -5, 1.5, 1e300, math.inf, -math.inf, 16**5_000, True, None),
        *("", "a", "it's", 'say "hi"', "'\"", "a\\", "tab\t\n\r\0", "é\u200b\u2028😀"),
        *("\ud800", "a" * 5_000, '"' * 30, [], [0], [0] * 500),
    ],
    ids=lambda value: type(value).__name__,
)
def test_replay_builds_the_value(value: object) -> None:
    text = replay(value)
    rebuilt = eval(text, {"N": SimpleNamespace})
    assert (type(rebuilt), rebuilt) == (type(value), value)
    assert len(text) < 5_100
    assert text.isprintable()


def test_replay_of_text_uses_double_quotes() -> None:
    assert replay("push") == '"push"'
    assert replay("a" * 21) == '"a" * 21'


def test_ints_too_large_for_a_float_are_ranked_by_size() -> None:
    huge = 10**400
    found = [value.py for value in ranked([huge + 1, math.inf, huge, 0, math.nan])]
    assert found == [0, huge, huge + 1, math.inf, math.nan]


def test_an_object_with_every_attribute_is_not_labelled_missing() -> None:
    verdict = check("user.age > 18 and user.active", "user.active and user.age >= 18")
    assert verdict.witness is not None
    assert verdict.witness.label == "boundary"
    assert verdict.witness.values["user"].replay == "N(age=18, active=True)"


def test_none_and_false_keep_their_kinds_beside_objects() -> None:
    # y=True, x=None has the ranks of a bool and None; y=False, x=N(a=False) those of
    # a bool and an object, which come later (SPEC 6.1). Both disagree.
    verdict = check(
        "not y and not (not x.a and y is None)", "not (not x.a or y is False)"
    )
    assert verdict.witness is not None
    shown = {name: value.replay for name, value in verdict.witness.values.items()}
    assert shown == {"y": "True", "x": "None"}
