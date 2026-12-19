"""Count the combinations of candidates and walk them in simplicity order (SPEC.md 5.3)."""

import heapq
from collections.abc import Iterator, Sequence
from math import prod
from operator import getitem

from flipline.verdicts import Value


def count_cases(sizes: Sequence[int]) -> int:
    """Return the number of combinations, one candidate from each list."""
    return prod(sizes)


def cases(lists: Sequence[Sequence[Value]]) -> Iterator[tuple[Value, ...]]:
    """Yield every combination of one value from each list, simplest first.

    Each list must already be in order of rank, then replay text, and the lists
    in sorted order of their names. Combinations then come by the sum of their
    ranks, ties broken by their replay texts in that same order (SPEC.md 6.1).
    """
    if any(not values for values in lists):
        return
    places, weights = _tie_digits(lists)
    rank = sum(values[0].rank for values in lists)
    tie = sum(found[0] * weight for found, weight in zip(places, weights))
    # A waiting combination is kept as the one it came from and the place that
    # moved on; its indices are only built once it is taken.
    start = (0,) * len(lists)
    waiting: list[tuple[int, int, tuple[int, ...], int]] = [(rank, tie, start, -1)]
    while waiting:
        rank, tie, parent, moved = heapq.heappop(waiting)
        indices = parent
        if moved >= 0:
            indices = (*parent[:moved], parent[moved] + 1, *parent[moved + 1 :])
        yield tuple(map(getitem, lists, indices))
        # Each combination is pushed once, by the one with its last non-zero
        # index lowered by one. Moving to a later value never lowers the key,
        # so nothing is yielded before a simpler combination.
        for place in range(max(moved, 0), len(lists)):
            values, index = lists[place], indices[place]
            if index + 1 < len(values):
                found = places[place]
                heapq.heappush(
                    waiting,
                    (
                        rank - values[index].rank + values[index + 1].rank,
                        tie + (found[index + 1] - found[index]) * weights[place],
                        indices,
                        place,
                    ),
                )


def _tie_digits(
    lists: Sequence[Sequence[Value]],
) -> tuple[list[list[int]], list[int]]:
    """Return each value's place among its list's replay texts, and each list's weight.

    Comparing the replay texts variable by variable is the same as comparing one
    number whose digits are those places, the first list's being worth the most.
    """
    places = [_places_by_replay(values) for values in lists]
    weights = [
        prod(len(values) for values in lists[i + 1 :]) for i in range(len(lists))
    ]
    return places, weights


def _places_by_replay(values: Sequence[Value]) -> list[int]:
    order = sorted(range(len(values)), key=lambda index: values[index].replay)
    places = [0] * len(values)
    for place, index in enumerate(order):
        places[index] = place
    return places
