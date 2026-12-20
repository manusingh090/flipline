"""The note on `SAME` for objects with their own `==` or truth value (SPEC.md 5.4).

Each name, attribute or key in turn becomes one of five stand-in objects, the
others `True` or `False`, and both conditions are evaluated in concrete mode. The
stand-ins are Flipline's own; nothing of the analysed project runs.
"""

import ast
from collections.abc import Callable
from itertools import islice, product
from typing import Final, NoReturn

from flipline import search
from flipline.errors import Undecided
from flipline.evaluate import MissingValue, evaluate_concrete, unknown_calls
from flipline.parse import Pair, normalised_text

ODD_NOTE: Final = (
    "holds for built-in values, not for objects with their own == or truth value,"
    " such as NumPy arrays"
)
TRIES: Final = 4_000


class _NoTruth(Exception):
    """What a stand-in raises, like `ValueError` from a NumPy array."""


def _refuse(*_: object) -> NoReturn:
    raise _NoTruth


class _EqualToAll:
    __hash__ = object.__hash__

    def __eq__(self, other: object) -> bool:
        return True

    def __ne__(self, other: object) -> bool:
        return False


class _EqualityRaises:
    __hash__ = object.__hash__
    __eq__ = __ne__ = _refuse


class _UnequalAndEqual:
    # `!=` doesn't follow from `==`, as Python allows.
    __hash__ = object.__hash__

    def __eq__(self, other: object) -> bool:
        return True

    def __ne__(self, other: object) -> bool:
        return True


class _TruthRaises:
    __bool__ = _refuse


class _LikeAnArray:
    # Comparisons give an object without a truth value, as a NumPy array's do.
    __hash__ = None  # type: ignore[assignment]
    __bool__ = _refuse

    def _compare(self, other: object) -> _TruthRaises:
        return _TruthRaises()

    __eq__ = __ne__ = __lt__ = __le__ = __gt__ = __ge__ = _compare  # type: ignore[assignment]


# A truth value that changes each time is left out: it breaks `x and x` against
# `x`, which nobody needs to hear about.
STAND_INS: Final[tuple[Callable[[], object], ...]] = (
    _EqualToAll,
    _EqualityRaises,
    _UnequalAndEqual,
    _LikeAnArray,
    _TruthRaises,
)


def odd_objects_differ(pair: Pair) -> bool:
    """Tell whether a stand-in object makes the two conditions answer differently."""
    leaves = search.leaves_of(pair)
    if not leaves:
        return False
    calls = list(
        dict.fromkeys(
            normalised_text(condition.source, call)
            for condition in (pair.old, pair.new)
            for call in unknown_calls(condition.tree)
        )
    )
    nodes = sum(
        1 for condition in (pair.old, pair.new) for _ in ast.walk(condition.tree)
    )
    limit = max(1, min(TRIES, search.NODE_BUDGET // nodes))
    # The same share of tries for every name and stand-in, so a long pair is not
    # decided by its first name alone.
    each = max(1, limit // (len(leaves) * len(STAND_INS)))
    others = len(leaves) - 1 + len(calls)
    for place in range(len(leaves)):
        for stand_in in STAND_INS:
            for rest in islice(product((True, False), repeat=others), each):
                chosen = [*rest[:place], stand_in(), *rest[place : len(leaves) - 1]]
                answers = dict(zip(calls, rest[len(leaves) - 1 :], strict=True))
                values = search.build(leaves, chosen)
                try:
                    old = evaluate_concrete(pair.old, values, answers)
                    new = evaluate_concrete(pair.new, values, answers)
                except Undecided:
                    continue
                except MissingValue:
                    return False
                if old != new:
                    return True
    return False
