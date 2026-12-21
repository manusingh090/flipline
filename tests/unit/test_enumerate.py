import math
import random
from itertools import product

import pytest

from flipline.enumerate import cases, count_cases
from flipline.parse import Reference, parse_pair
from flipline.values import values_for
from flipline.values.ranking import ranked
from flipline.verdicts import Value


def brute_force(lists: list[list[Value]]) -> list[tuple[Value, ...]]:
    return sorted(
        product(*lists),
        key=lambda combo: (
            sum(value.rank for value in combo),
            tuple(value.replay for value in combo),
        ),
    )


# Raw values, ranked inside the test, so that a broken `ranked` fails the test
# instead of the loading of this file.
LISTS = [
    [[True, False]],
    [[True, False], [None, 0, "", math.nan, 1.5]],
    [[18, 17, 19, "a", math.inf], [True, False], [0, 1]],
    [[0, 0.0, False], [0, 0.0, False]],
    [[7], [True, False]],
]


@pytest.mark.parametrize("raw", LISTS, ids=range(len(LISTS)))
def test_order_is_sum_of_ranks_then_replay_text(raw: list[list[object]]) -> None:
    lists = [ranked(values) for values in raw]
    assert list(cases(lists)) == brute_force(lists)


def test_objects_with_fewer_missing_children_come_first() -> None:
    pair = parse_pair("user.age > 18 and user.active", "user.active and user.age >= 18")
    lists = [values_for(Reference("user"), pair.references)]
    assert list(cases(lists)) == brute_force(lists)


def test_every_combination_once() -> None:
    lists = [ranked(range(4)), ranked("abc"), ranked([True, False, None])]
    found = list(cases(lists))
    assert len(found) == count_cases([4, 3, 3]) == 36
    assert len(set(found)) == 36


def test_no_variables_gives_one_empty_combination() -> None:
    assert list(cases([])) == [()]
    assert count_cases([]) == 1


def test_an_empty_list_gives_nothing() -> None:
    assert list(cases([ranked([1]), []])) == []
    assert count_cases([1, 0]) == 0


def test_lazy_so_the_first_case_comes_at_once() -> None:
    lists = [ranked(range(1000))] * 4
    first = next(cases(lists))
    assert [value.py for value in first] == [0, 0, 0, 0]


def test_random_lists_come_in_the_same_order_as_sorting_them() -> None:
    chosen = random.Random(5)
    pool = [0, 1, -1, 2, 0.5, "", "a", "b", None, True, False, math.nan, math.inf]
    for _ in range(200):
        lists = [
            ranked(chosen.sample(pool, chosen.randint(1, 5)))
            for _ in range(chosen.randint(0, 4))
        ]
        assert list(cases(lists)) == brute_force(lists)
