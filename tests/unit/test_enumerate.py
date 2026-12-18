import math
from itertools import product

import pytest

from flipline.enumerate import cases, count_cases
from flipline.parse import Reference, parse_pair
from flipline.types import Value
from flipline.values import values_for
from flipline.values.ranking import ranked


def brute_force(lists: list[list[Value]]) -> list[tuple[Value, ...]]:
    return sorted(
        product(*lists),
        key=lambda combo: (
            sum(value.rank for value in combo),
            tuple(value.replay for value in combo),
        ),
    )


LISTS = [
    [ranked([True, False])],
    [ranked([True, False]), ranked([None, 0, "", math.nan, 1.5])],
    [ranked([18, 17, 19, "a", math.inf]), ranked([True, False]), ranked([0, 1])],
    [ranked([0, 0.0, False]), ranked([0, 0.0, False])],
]


@pytest.mark.parametrize("lists", LISTS, ids=range(len(LISTS)))
def test_order_is_sum_of_ranks_then_replay_text(lists: list[list[Value]]) -> None:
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
