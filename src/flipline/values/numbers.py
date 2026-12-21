"""Candidates for a reference compared with numbers (SPEC.md 4.1)."""

import math
from collections.abc import Iterable
from itertools import pairwise

Number = int | float


def number_values(literals: Iterable[Number]) -> list[object]:
    """Return every literal, its neighbours and a value from every gap.

    The literals cut the number line into pieces. Two numbers in one piece compare
    alike with every literal, so one number from each piece is enough.
    """
    # NaN can't be ordered among the other numbers, so it is no border; and the
    # literal itself must not be a candidate: `x in [nan]` would be true by identity
    # here, but false in the replay, where `float("nan")` is another object.
    literals = [
        literal
        for literal in literals
        if not (isinstance(literal, float) and math.isnan(literal))
    ]
    points = sorted(set(literals))
    # Always: both ends of the number line, the one number that is false, and NaN,
    # which every ordering calls false (SPEC.md 4.1).
    values: list[object] = [-math.inf, math.inf, 0, math.nan]
    for literal in literals:
        values.append(literal)
        # The ints next to an int border; the floats between two ints come from the
        # gaps below (SPEC.md 4.1).
        if isinstance(literal, int):
            values += [literal - 1, literal + 1]
        else:
            values.append(math.nextafter(literal, -math.inf))
            values.append(math.nextafter(literal, math.inf))
    for low, high in pairwise(points):
        values += _inside(low, high)
    return values


def _inside(low: Number, high: Number) -> list[object]:
    return [*_int_inside(low, high), *_float_inside(low, high)]


def _int_inside(low: Number, high: Number) -> list[int]:
    if low == -math.inf:
        found = 0 if high == math.inf else math.ceil(high) - 1
    else:
        found = math.floor(low) + 1
    return [found] if found < high else []  # found > low already


def _float_inside(low: Number, high: Number) -> list[float]:
    tries = [_float(low) + 0.5, _float(high) - 0.5]
    tries.append(_float(low) / 2 + _float(high) / 2)
    tries.append(_float_above(low))
    tries.append(math.nextafter(_float_above(low), math.inf))
    # 0.0 is the one number in its gap that is false, so it can't stand for the rest.
    inside = [value for value in tries if low < value < high and value != 0]
    fractions = [value for value in inside if not value.is_integer()]
    return (fractions or inside)[:1]


def _float_above(number: Number) -> float:
    near = _float(number)
    return near if near > number else math.nextafter(near, math.inf)


def _float(number: Number) -> float:
    try:
        return float(number)
    except OverflowError:
        return math.inf if number > 0 else -math.inf
