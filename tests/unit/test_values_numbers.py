import math
import operator
from collections.abc import Sequence

import pytest

from flipline.values.numbers import number_values

COMPARISONS = (operator.lt, operator.le, operator.eq)


def behaviour(value: object, literals: Sequence[int | float]) -> tuple[bool, ...]:
    found = [compare(value, c) for compare in COMPARISONS for c in literals]
    return (*found, bool(value))


def test_whole_number_literal() -> None:
    values = number_values([18])
    assert {17, 18, 19, 0, math.inf, -math.inf} <= set(values)
    assert any(isinstance(value, float) and math.isnan(value) for value in values)


def test_float_literal_has_its_exact_neighbours() -> None:
    values = number_values([0.1])
    assert math.nextafter(0.1, -math.inf) in values
    assert math.nextafter(0.1, math.inf) in values


@pytest.mark.parametrize(
    ("low", "high", "fraction"),
    [(0, 1, 0.5), (4, 5, 4.5), (-6, -5, -5.5), (1, 2, 1.5), (0, 10, 0.5)],
)
def test_gap_between_ints_has_a_fraction(low: int, high: int, fraction: float) -> None:
    assert fraction in number_values([low, high])


def test_nothing_lies_between_neighbouring_floats() -> None:
    low, high = 1.0, 1.0000000000000002
    assert not [value for value in number_values([low, high]) if low < value < high]


def test_big_ints_are_exact() -> None:
    low = 9007199254740993
    values = number_values([low, low + 1])
    assert {low - 1, low, low + 1, low + 2} <= set(values)
    assert not [value for value in values if low < value < low + 1]


def test_types_of_literals_are_kept() -> None:
    values = [value for value in number_values([1, 1.0]) if value == 1]
    assert [type(value) for value in values] == [int, float]


SMALLEST = math.ulp(0.0)
EDGES = [
    [0],
    [0.0],
    [-1, 1],
    [-0.5, 0.5],
    [-SMALLEST, SMALLEST],
    [0, SMALLEST],
    [0, 2 * SMALLEST],
    [2**53, 2**53 + 1, 2**53 + 2],
    [10**400, 10**400 + 2, -(10**400)],
    [1e308, 1.7976931348623157e308, math.inf],
    [-math.inf, math.inf],
    [-math.inf, 3],
    [0.1, 0.2, 0.30000000000000004],
]


@pytest.mark.parametrize("literals", EDGES, ids=range(len(EDGES)))
def test_every_number_behaves_like_a_candidate(literals: list[int | float]) -> None:
    candidates = {behaviour(value, literals) for value in number_values(literals)}
    tries: list[int | float] = [0, -0.0, math.nan, math.inf, -math.inf, 3.5, 10**500]
    for literal in literals:
        tries += [literal, literal - 1, literal + 1]
        if abs(literal) < 10**300 or isinstance(literal, float):
            for target in (-math.inf, math.inf):
                near = math.nextafter(float(literal), target)
                tries += [near, math.nextafter(near, target), float(literal)]
    for low in literals:
        for high in literals:
            if max(abs(low), abs(high)) < 1e300:
                tries += [(low + high) / 2, (low + high) // 2]
    for value in tries:
        assert behaviour(value, literals) in candidates, value


def test_nan_is_no_border_and_never_the_literal_itself() -> None:
    nan = float("nan")
    values = number_values([1, nan])
    assert values == number_values([1])
    assert all(value is not nan for value in values)
