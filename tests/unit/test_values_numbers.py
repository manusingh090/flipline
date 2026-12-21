import math
import operator
import sys
from collections.abc import Sequence
from fractions import Fraction

import pytest

from flipline.values import numbers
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


INF = math.inf

# Gaps between two neighbouring literals, with some that hold one number or none.
GAPS: list[tuple[int | float, int | float]] = [
    (0, 1),
    (0, 1.0),
    (0.5, 1.5),
    (0.5, 2),
    (1, 1.0000000000000002),
    (1.0, 1.0000000000000002),
    (1.0, 1.0000000000000004),
    (0.9999999999999999, 1.0000000000000002),
    (-0.5, 0.5),
    (-1e300, 1e300),
    (2**60, 2**60 + 1),
    (2**60, 2**61),
    (-(10**400), -(10**300)),
    (-(10**400), 5),
    # float() of the upper end is above it, so only the floats above -inf are inside.
    (-(10**400), -(int(1e300) + 1)),
    (10**300, 10**400),
    (10**400, 10**401),
    (-INF, 5),
    (-INF, 5.5),
    (5, INF),
    (-INF, INF),
    (-INF, -(10**400)),
]


def exact(number: float) -> Fraction | float:
    return (
        number if isinstance(number, float) and math.isinf(number) else Fraction(number)
    )


def strictly_inside(low: float, value: float, high: float) -> bool:
    return exact(low) < exact(value) < exact(high)


def floats_inside(low: float, high: float) -> list[float]:
    """The two smallest floats above low that lie below high, found by plain Python."""
    largest = sys.float_info.max
    if low == -INF or exact(low) < -largest:
        value = -largest
    elif exact(low) >= largest:
        return []
    else:
        value = float(low)
        if Fraction(value) <= exact(low):
            value = math.nextafter(value, INF)
    found: list[float] = []
    while len(found) < 2 and strictly_inside(low, value, high):
        found.append(value)
        value = math.nextafter(value, INF)
    return found


@pytest.mark.parametrize(
    ("low", "high"), GAPS, ids=[f"gap{i}" for i in range(len(GAPS))]
)
def test_one_int_strictly_inside_each_gap_if_one_exists(
    low: float, high: float
) -> None:
    found = numbers._int_inside(low, high)
    # Below any number there are ints; otherwise the first int above low decides.
    exists = low == -INF or strictly_inside(low, math.floor(exact(low)) + 1, high)
    assert len(found) == (1 if exists else 0)
    assert all(type(n) is int and strictly_inside(low, n, high) for n in found)


@pytest.mark.parametrize(
    ("low", "high"), GAPS, ids=[f"gap{i}" for i in range(len(GAPS))]
)
def test_one_float_strictly_inside_each_gap_if_one_exists(
    low: float, high: float
) -> None:
    # Never 0.0, which is false where the rest of its gap is true (SPEC 4.1).
    found = numbers._float_inside(low, high)
    exists = [value for value in floats_inside(low, high) if value != 0]
    assert len(found) == (1 if exists else 0)
    assert all(
        type(f) is float and f != 0 and strictly_inside(low, f, high) for f in found
    )


# Which value stands for a gap between two literals (SPEC.md 4.1): the whole number
# just above the lower end, or just below the upper end when there is no lower end,
# and 0 when there is neither.
@pytest.mark.parametrize(
    ("low", "high", "found"),
    [
        (-math.inf, math.inf, [0]),
        (-math.inf, 5, [4]),
        (-math.inf, 5.5, [5]),
        (2, math.inf, [3]),
        (2.5, 7, [3]),
        (2.5, 3, []),
    ],
)
def test_the_whole_number_of_a_gap(low: float, high: float, found: list[int]) -> None:
    assert numbers._int_inside(low, high) == found


# Then the first of: half above the lower end, half below the upper end, the middle,
# the first float above the lower end, the one after it; one that is not a whole
# number first.
@pytest.mark.parametrize(
    ("low", "high", "found"),
    [
        (1, 3, 1.5),
        (0.5, 10, 9.5),
        (0.1, 0.5, 0.3),
        (1, 1.25, 1.125),
    ],
)
def test_the_float_of_a_gap(low: float, high: float, found: float) -> None:
    assert numbers._float_inside(low, high) == [pytest.approx(found)]


@pytest.mark.parametrize(
    ("number", "above"),
    [
        (1, math.nextafter(1.0, math.inf)),
        (2**53 + 1, math.nextafter(2.0**53, math.inf)),
        (2**53 + 3, 2.0**53 + 4),  # the nearest float is already above it
    ],
)
def test_the_first_float_above_a_number(number: int, above: float) -> None:
    assert numbers._float_above(number) == above
