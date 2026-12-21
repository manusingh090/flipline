import math

import pytest

from flipline.errors import Undecided
from flipline.values.text import needed_lengths, text_of_length, text_values


def test_text_literals_empty_text_and_another_text() -> None:
    assert text_values(["push", "pull"]) == ["push", "pull", "", "a"]


def test_the_other_text_equals_no_literal() -> None:
    assert text_values(["a", "b"])[-1] == "c"


@pytest.mark.parametrize(
    ("literals", "lengths"),
    [
        ([3], [0, 2, 3, 4]),
        ([3, 10], [0, 2, 3, 4, 9, 10, 11]),
        ([0], [0, 1]),
        # k - 1, k, k + 1 for k = 0 too; a fraction is rounded down (SPEC 4.5, 4.9).
        ([0, 5], [0, 1, 4, 5, 6]),
        ([0.5, 5], [0, 1, 4, 5, 6]),
        ([-4], [0, 1]),
        ([], [0, 1]),
        (["a", None], [0, 1]),
        ([2.5], [0, 1, 2, 3]),
        ([3.0], [0, 2, 3, 4]),
        ([True], [0, 1, 2]),
        ([10_000], [0, 9_999, 10_000, 10_001]),
    ],
)
def test_lengths_around_every_literal(
    literals: list[object], lengths: list[int]
) -> None:
    assert needed_lengths(literals) == lengths


@pytest.mark.parametrize("literal", [10_001, 10**10, 1e300, math.inf])
def test_case_33_length_too_large(literal: float) -> None:
    with pytest.raises(Undecided) as caught:
        needed_lengths([5, literal])
    assert caught.value.reason == "length too large"


def test_text_of_a_length_avoids_the_literals() -> None:
    assert text_of_length(3, ["aaa", "bbb"]) == "ccc"
    assert text_of_length(0, [""]) == ""
