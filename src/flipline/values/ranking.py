"""Turn Python values into ranked `Value`s with replay text (SPEC.md 6.1 and 6.3)."""

import math
from collections.abc import Iterable
from dataclasses import dataclass, replace
from types import SimpleNamespace
from typing import Final

from flipline.verdicts import Value

BOOL, INT, TEXT, NONE, OBJECT, FRACTION, INFINITE, NAN = range(8)

# Far above any number of candidates, so the kind of value always counts first.
KIND_STEP: Final = 10**12

_SHOWN_LENGTH: Final = 20


def ranked(values: Iterable[object]) -> list[Value]:
    """Return the distinct values in order of rank.

    A rank is the kind of value, then its place by size among the values given.
    """
    distinct = {(type(value), replay(value)): value for value in values}
    sizes = sorted({_order(value) for value in distinct.values()})
    places = {size: place for place, size in enumerate(sizes)}
    found = [
        Value(value, text, _kind(value) * KIND_STEP + places[_order(value)])
        for (_, text), value in distinct.items()
    ]
    return in_order(found)


class FalseObject(SimpleNamespace):
    """A stand-in object that counts as false, replayed as `F(...)` (SPEC.md 4.9)."""

    def __bool__(self) -> bool:
        return False


class StandIn:
    """A function that returns one answer for any arguments (SPEC.md 5.4).

    Replayed as `(lambda *a, **k: <answer>)`, which builds its answer again on
    each call, so this returns a fresh copy each time too.
    """

    def __init__(self, answer: object) -> None:
        self.answer = answer

    def __call__(self, *args: object, **kwargs: object) -> object:
        return fresh(self.answer)


def fresh(value: object) -> object:
    """Return a copy of the value that shares no list, dict or NaN with it."""
    # Two names never share one object: `[nan] == [nan]` is true for one list and
    # false for two, and a replay always builds two.
    if isinstance(value, float) and math.isnan(value):
        return float("nan")
    if isinstance(value, list):
        return [fresh(item) for item in value]
    if isinstance(value, tuple):
        return tuple(fresh(item) for item in value)
    if isinstance(value, dict):
        return {key: fresh(item) for key, item in value.items()}
    return value


@dataclass(frozen=True)
class Built(Value):
    """An object or dict made of candidates for its children."""

    missing: int = 0  # how many children it lacks, at any depth
    has_false: bool = False  # whether it is or holds a FalseObject, at any depth


def holds_false(value: Value) -> bool:
    """Tell whether the value is or holds an object that counts as false."""
    if isinstance(value, Built):
        return value.has_false
    return isinstance(value.py, FalseObject)


def ranked_with_built(plain: Iterable[Value], built: Iterable[Built]) -> list[Value]:
    """Return ranked values and objects or dicts together, in order of rank.

    Objects and dicts without a false object in them come first, then those with
    fewer missing children, then those whose children's ranks, given as their own
    rank for now, have the smaller sum. So they share a place among other values of
    their kind, such as lists.
    """
    first = OBJECT * KIND_STEP
    keys: list[tuple[Value, tuple[bool, int, int]]] = [
        (value, (value.has_false, value.missing, value.rank)) for value in built
    ]
    others = []
    for value in plain:
        if first <= value.rank < first + KIND_STEP:
            keys.append((value, (holds_false(value), 0, value.rank - first)))
        else:
            others.append(value)
    places = {key: place for place, key in enumerate(sorted({key for _, key in keys}))}
    return in_order(
        [*others, *(replace(value, rank=first + places[key]) for value, key in keys)]
    )


def has_missing(value: Value) -> bool:
    """Tell whether an object or dict lacks one of its children, at any depth."""
    return isinstance(value, Built) and value.missing > 0


def in_order(values: Iterable[Value]) -> list[Value]:
    """Sort by rank, then by replay text."""
    return sorted(values, key=lambda value: (value.rank, value.replay))


def replay(value: object) -> str:
    """Return Python source that builds the value, given `N = SimpleNamespace`."""
    if isinstance(value, str):
        if len(value) > _SHOWN_LENGTH and len(set(value)) == 1:
            return f"{quoted(value[0])} * {len(value)}"
        return quoted(value)
    if isinstance(value, list) and len(value) > _SHOWN_LENGTH:
        return f"[0] * {len(value)}"
    if isinstance(value, set) and len(value) > _SHOWN_LENGTH:
        return f"set(range({len(value)}))"
    if isinstance(value, float) and not math.isfinite(value):
        return f'float("{value}")'
    if isinstance(value, int) and value.bit_length() > 10_000:
        return hex(value)  # Python refuses to write ints of over 4,300 digits
    if isinstance(value, FalseObject):
        return "F()"
    if isinstance(value, SimpleNamespace):
        return "N()"  # the only stand-in object built without its attributes
    if type(value) is object:
        return "object()"
    return repr(value)


def quoted(text: str) -> str:
    """Return a string literal in double quotes, as in `{"event": ""}`."""
    inner = "".join('\\"' if char == '"' else repr(char)[1:-1] for char in text)
    return f'"{inner}"'


def _kind(value: object) -> int:
    match value:
        case bool():
            return BOOL
        case int():
            return INT
        case float():
            if math.isnan(value):
                return NAN
            if math.isinf(value):
                return INFINITE
            return INT if value.is_integer() else FRACTION
        case str():
            return TEXT
        case None:
            return NONE
    return OBJECT


def _order(value: object) -> tuple[int, bool, float]:
    # An object that counts as false comes after the other objects, as it does
    # in `ranked_with_built` (SPEC.md 6.1).
    return _kind(value), isinstance(value, FalseObject), _size(value)


def _size(value: object) -> float:
    if isinstance(value, float) and math.isnan(value):
        return 0
    if isinstance(value, (int, float)):
        return abs(value)  # an int too large for a float still compares exactly
    return len(value) if isinstance(value, (str, list, set)) else 0
