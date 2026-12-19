"""Candidates for truthiness, identity and wrong types (SPEC.md 4.3 and 4.4)."""

import math
from collections.abc import Sequence
from types import SimpleNamespace

from flipline.parse import Use


def plain_values(uses: Sequence[Use]) -> list[object]:
    """Return the values that truthiness, identity and equality can tell apart."""
    values: list[object] = []
    if any(_needs_plain_values(use) for use in uses):
        values += [None, True, False, 0, ""]
    if any(use.kind == "equality" for use in uses):
        values.append(math.nan)
    if any(use.kind != "identity" and _has_true(use) for use in uses):
        # Otherwise the only true value that isn't equal to True would be NaN, and
        # `x` against `x == True` would seem to differ only if x is NaN.
        values.append(2)
    return values


def _has_true(use: Use) -> bool:
    return any(literal is True for literal in use.literals)


def _needs_plain_values(use: Use) -> bool:
    if use.kind == "membership":
        # `x in (None,)` asks `x == None`; `x in ()` still needs some value for `x`.
        return not use.literals or any(
            literal is None or isinstance(literal, bool) for literal in use.literals
        )
    return use.kind in ("truth", "equality", "identity")


def wrong_type_values(uses: Sequence[Use], lengths: Sequence[int]) -> list[object]:
    """Return values of a type that a use of the reference doesn't expect.

    `lengths` are those needed by `len()` uses of the same reference, if any.
    """
    values: list[object] = []
    if any(use.kind == "order" for use in uses):
        values.append("a")
    if any(
        use.kind == "identity" and isinstance(use.literals[0], bool) for use in uses
    ):
        values.append(1)
    if lengths and any(use.kind == "order" for use in uses):
        values.append(object())  # true, but with no length and no order
    if any(use.in_set for use in uses):
        values += _unhashable_values(uses, lengths)
    return values


def _unhashable_values(uses: Sequence[Use], lengths: Sequence[int]) -> list[object]:
    # [] alone is not enough: it is false and has length 0, so a condition that also
    # asks `x` or `len(x) > 2` would never reach the membership test with it.
    values: list[object] = [[0] * length for length in {0, *lengths}]
    if lengths:
        values.append(SimpleNamespace())  # true, but with no length and no hash
    if any(use.kind == "truth" for use in uses):
        values.append([0])
    if any(use.in_dict for use in uses) and not all(
        use.in_dict for use in uses if use.in_set
    ):
        # A set can't be hashed for `{}`, but a set looks it up as a frozenset:
        # `set() in {}` raises TypeError where `set() in {1}` is False.
        values += [set(range(length)) for length in {0, *lengths}]
        if any(use.kind == "truth" for use in uses):
            values.append({0})
    return values
