"""Turn Python values into ranked `Value`s with replay text (SPEC.md 6.1 and 6.3)."""

import math
from collections.abc import Iterable
from types import SimpleNamespace
from typing import Final

from flipline.types import Value

BOOL, INT, TEXT, NONE, OBJECT, FRACTION, INFINITE, NAN = range(8)

# Far above any number of candidates, so the kind of value always counts first.
KIND_STEP: Final = 1_000_000

# Far above any sum of kinds, so objects with fewer missing children come first.
MISSING_STEP: Final = 100_000 * KIND_STEP

_SHOWN_LENGTH: Final = 20


def ranked(values: Iterable[object]) -> list[Value]:
    """Return the distinct values in order of rank.

    A rank is the kind of value, then its place by size among the values given.
    """
    distinct = {(type(value), replay(value)): value for value in values}
    sizes = sorted({(_kind(value), _size(value)) for value in distinct.values()})
    places = {size: place for place, size in enumerate(sizes)}
    found = [
        Value(
            value,
            text,
            _kind(value) * KIND_STEP + places[_kind(value), _size(value)],
        )
        for (_, text), value in distinct.items()
    ]
    return in_order(found)


def has_missing(value: Value) -> bool:
    """Tell whether an object or dict lacks one of its children, at any depth."""
    # A child's rank, missing children included, is part of its parent's rank.
    return value.rank >= MISSING_STEP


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
    if isinstance(value, float) and not math.isfinite(value):
        return f'float("{value}")'
    if isinstance(value, int) and value.bit_length() > 10_000:
        return hex(value)  # Python refuses to write ints of over 4,300 digits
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


def _size(value: object) -> float:
    if isinstance(value, float) and math.isnan(value):
        return 0
    if isinstance(value, (int, float)):
        return abs(value)  # an int too large for a float still compares exactly
    return len(value) if isinstance(value, (str, list)) else 0
