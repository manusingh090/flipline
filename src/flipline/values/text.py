"""Candidates for a reference compared with text, or used with `len()` (SPEC.md 4.2, 4.5)."""

import math
from collections.abc import Iterable, Sequence
from itertools import count
from typing import Final

from flipline.errors import Undecided

MAX_TEXT_LENGTH: Final = 10_000


def text_values(literals: Sequence[str]) -> list[object]:
    """Return each literal, the empty text and a text equal to none of them."""
    # `""` is the one false text, and one text equal to no literal stands for all
    # the others (SPEC.md 4.2).
    return [*literals, "", text_of_length(1, literals)]


def needed_lengths(literals: Iterable[object]) -> list[int]:
    """Return the lengths around every length literal, and always 0 and a positive one."""
    lengths = {0}
    for literal in literals:
        if not isinstance(literal, (int, float)):
            continue
        if literal > MAX_TEXT_LENGTH:
            raise Undecided("length too large")
        if literal >= 0:
            whole = math.floor(literal)
            # One length on each side of every length literal, as for numbers (SPEC.md 4.5).
            lengths |= {whole - 1, whole, whole + 1} - {-1}
    return sorted(lengths | {1} if lengths == {0} else lengths)


def text_of_length(length: int, literals: Sequence[str]) -> str:
    """Return a text of this length that equals no literal, unless it is empty."""
    if length == 0:
        return ""
    texts = (chr(code) * length for code in count(ord("a")))
    return next(text for text in texts if text not in literals)
