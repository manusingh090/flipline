"""Combine every rule that applies to one reference without its steps (SPEC.md 4)."""

from collections.abc import Sequence

from flipline.parse import Use
from flipline.values.numbers import number_values
from flipline.values.probes import plain_values, wrong_type_values
from flipline.values.ranking import FalseObject, ranked
from flipline.values.text import needed_lengths, text_of_length, text_values
from flipline.verdicts import Value


def values_for_uses(uses: Sequence[Use], has_steps: bool = False) -> list[Value]:
    """Return the candidates that the uses of one reference or unknown call need.

    `has_steps` tells that the reference is also followed by attributes or keys.
    """
    if not has_steps and all(use.kind == "truth" and not use.with_len for use in uses):
        # Used only for its truth value, every value acts as True or as False, so
        # those two stand for all of them (SPEC.md 4.3).
        return ranked([True, False])
    direct = [use for use in uses if not use.with_len]
    literals = [literal for use in direct for literal in use.literals]
    numbers = [
        literal
        for literal in literals
        if isinstance(literal, (int, float)) and not isinstance(literal, bool)
    ]
    texts = [literal for literal in literals if isinstance(literal, str)]
    lengths = _lengths(uses)

    values = plain_values(direct) + wrong_type_values(direct, lengths)
    if numbers:
        values += number_values(numbers)
    if texts:
        values += text_values(texts)
    if "" in texts and (lengths or any(use.kind == "truth" for use in direct)):
        values.append(())  # empty, yet not equal to "": tells `not x` from `x == ""`
    if lengths:
        values += [text_of_length(length, texts) for length in lengths]
        values += [None, 1]  # len() fails on both, but only one of them is true
        if any(use.kind == "truth" for use in direct):
            values.append(FalseObject())  # false and no length, yet not None or 0
    return ranked(values)


def _lengths(uses: Sequence[Use]) -> list[int]:
    if not any(use.with_len for use in uses):
        return []
    return needed_lengths(
        literal for use in uses if use.with_len for literal in use.literals
    )
