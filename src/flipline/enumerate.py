"""Count the combinations of candidates and walk them in simplicity order (SPEC.md 5.3)."""

import heapq
from collections.abc import Iterator, Sequence
from math import prod

from flipline.types import Value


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
    start = (0,) * len(lists)
    waiting = [(_key(lists, start), start)]
    while waiting:
        _, indices = heapq.heappop(waiting)
        yield tuple(values[index] for values, index in zip(lists, indices))
        # Each combination is pushed once, by the one with its last non-zero
        # index lowered by one. Moving to a later value never lowers the key,
        # so nothing is yielded before a simpler combination.
        last = max((place for place, index in enumerate(indices) if index), default=0)
        for place in range(last, len(lists)):
            if indices[place] + 1 < len(lists[place]):
                following = (
                    indices[:place] + (indices[place] + 1,) + indices[place + 1 :]
                )
                heapq.heappush(waiting, (_key(lists, following), following))


def _key(
    lists: Sequence[Sequence[Value]], indices: tuple[int, ...]
) -> tuple[int, tuple[str, ...]]:
    chosen = [values[index] for values, index in zip(lists, indices)]
    return sum(value.rank for value in chosen), tuple(v.replay for v in chosen)
