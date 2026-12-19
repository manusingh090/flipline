"""Candidate values for each reference: one for every way it can behave (SPEC.md 4)."""

from collections.abc import Mapping, Sequence

from flipline.parse import Reference, Use
from flipline.values.objects import count_node_values, node_values, tree
from flipline.values.uses import values_for_uses
from flipline.verdicts import Value

__all__ = ["count_values", "values_for", "values_for_uses"]


def values_for(
    reference: Reference, uses: Mapping[Reference, Sequence[Use]]
) -> list[Value]:
    """Return every candidate for a reference, in order of rank.

    `uses` holds the uses of every reference in both conditions, because a
    reference followed by attributes or keys gets objects or dicts built from
    the candidates of the longer references.
    """
    return node_values(tree(reference, uses))


def count_values(reference: Reference, uses: Mapping[Reference, Sequence[Use]]) -> int:
    """Return how many candidates `values_for` gives, without building objects."""
    return count_node_values(tree(reference, uses))
