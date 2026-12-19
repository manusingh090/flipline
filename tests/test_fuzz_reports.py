"""Checks of what Flipline says about a disagreement, and checks of those checks.

Labels (SPEC.md 5.5), the choice of witnesses (6.1), their order (5.6) and the
`only if` notes (5.5) are worked out again here from the spec and real Python.
Where the spec leaves a question open, every reading of it is accepted.
"""

import itertools
import math
from collections.abc import Iterator
from dataclasses import dataclass
from types import SimpleNamespace

import oracle
import pytest

Values = dict[str, object]  # by variable of an `oracle.Pair`

MAX_FIXED = 600  # combinations of values that the spec fixes, simplest first
MAX_FIXED_OBJECTS = 150
UNUSUAL = "\x01\x02\x03\x04\x05\x06"  # letters of texts that are made up here
CRASH, MISSING, NAN, FRACTION = "crash", "missing key/attribute", "NaN", "fraction"
MEMBERSHIP, TRUTHINESS, BOUNDARY = "membership", "truthiness", "boundary"
LABELS = (CRASH, MISSING, NAN, FRACTION, MEMBERSHIP, TRUTHINESS, BOUNDARY)


@dataclass(frozen=True)
class Case:
    """Values on which the two conditions disagree, with both outcomes."""

    values: Values
    old: oracle.Outcome
    new: oracle.Outcome


def run_both(pair: oracle.Pair, values: Values) -> Case:
    return Case(values, oracle.run(pair.old, values), oracle.run(pair.new, values))


def parts(value: object) -> Iterator[object]:
    """The value and everything inside it."""
    yield value
    if isinstance(value, SimpleNamespace):
        value = vars(value)
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        for item in value:
            yield from parts(item)


def contains(values: Values, wanted) -> bool:
    return any(wanted(part) for value in values.values() for part in parts(value))


def shape(value: object, spelled: bool = True) -> str:
    """Equal for the same value made twice, also for NaN and `object()`.

    Unless `spelled`, texts of the same length are equal too.
    """
    if isinstance(value, str) and not spelled:
        return f"text of length {len(value)}"
    if isinstance(value, (dict, SimpleNamespace)):
        items = value if isinstance(value, dict) else vars(value)
        inside = sorted(f"{key!r}: {shape(v, spelled)}" for key, v in items.items())
        name = "" if isinstance(value, dict) else "N"
        return f"{name}{{{', '.join(inside)}}}"
    return "object()" if type(value) is object else repr(value)


def children(variable: oracle.Variable, value: object) -> Values | None:
    """The named attributes or keys of an object or dict."""
    if not variable.children or not isinstance(value, (dict, SimpleNamespace)):
        return None
    items = value if isinstance(value, dict) else vars(value)
    return {repr(name): item for name, item in items.items()}


def below(variable: oracle.Variable) -> dict[str, oracle.Variable]:
    return {repr(name): child for (_, name), child in variable.children.items()}


def missing(variable: oracle.Variable, value: object) -> tuple[int, int]:
    """The fewest and the most children that can be said to be missing.

    The spec does not say whether the children of a missing child, or of a child
    that is `None`, are missing too.
    """
    held = children(variable, value)
    if held is None:
        return 0, _descendants(variable)
    fewest = most = 0
    for name, child in below(variable).items():
        low, high = (1, 1 + _descendants(child))
        if name in held:
            low, high = missing(child, held[name])
        fewest, most = fewest + low, most + high
    return fewest, most


def _descendants(variable: oracle.Variable) -> int:
    return sum(1 + _descendants(child) for child in variable.children.values())


# --- simplicity (6.1) --------------------------------------------------------


def kind(value: object) -> int | None:
    """The place of a value's kind, or None for a whole float, which has none."""
    if isinstance(value, float):
        if math.isnan(value):
            return 7
        if math.isinf(value):
            return 6
        return None if value.is_integer() else 5
    if value is None:
        return 3
    return next((i for i, t in enumerate((bool, int, str)) if isinstance(value, t)), 4)


def sign(one, other) -> int | None:
    return -1 if one < other else 1 if one > other else None


def compare_values(variable: oracle.Variable, one: object, other: object) -> int | None:
    """-1 if the first is simpler, 1 if the second is, None if undecided."""
    kinds = kind(one), kind(other)
    if None in kinds:
        return None
    if kinds[0] != kinds[1]:
        return sign(*kinds)
    if isinstance(one, str) and isinstance(other, str):
        return sign(len(one), len(other))
    if isinstance(one, (int, float)) and isinstance(other, (int, float)):
        return sign(abs(one), abs(other))
    held = children(variable, one), children(variable, other)
    if held[0] is None or held[1] is None:
        return None
    fewest, most = zip(missing(variable, one), missing(variable, other), strict=True)
    if most[0] < fewest[1]:
        return -1
    if most[1] < fewest[0]:
        return 1
    named = below(variable)
    if fewest != most or not all(set(items) <= set(named) for items in held):
        return None
    return compare_sums(named, *held)


def compare_sums(
    variables: dict[str, oracle.Variable], one: Values, other: Values
) -> int | None:
    """Compare sums of ranks, where they do not depend on Flipline's own lists.

    A rank is the kind, then the place by size among the candidates (NOTES.md).
    So the sum of the kinds decides first. The places decide only if no value is
    simpler on one side and another value on the other side.
    """
    names = [
        name
        for name in sorted({*one, *other})
        if not (
            name in one and name in other and shape(one[name]) == shape(other[name])
        )
    ]
    kinds = [[kind(v[name]) for name in names if name in v] for v in (one, other)]
    if any(None in some for some in kinds):
        return None
    if sum(kinds[0]) != sum(kinds[1]):
        return sign(sum(kinds[0]), sum(kinds[1]))
    if one.keys() != other.keys():
        return None
    signs = {compare_values(variables[n], one[n], other[n]) for n in names}
    return signs.pop() if len(signs) == 1 else None


def compare(pair: oracle.Pair, one: Values, other: Values) -> int | None:
    """-1 if the first combination is certainly simpler, 1 if the second is."""
    decided = compare_sums(pair.variables, one, other)
    names = [n for n in sorted(one) if shape(one[n]) != shape(other[n])]
    if decided or not names or not all(name in pair.uses for name in names):
        return decided
    values = [[found[name] for name in names] for found in (one, other)]
    if all(isinstance(value, bool) for value in itertools.chain(*values)):
        # False and True are always the first two candidates, so the sums are
        # known. Then the replay texts decide, in the order of the names.
        return sign(sum(values[0]), sum(values[1])) or sign(*values)
    if len(names) == 1 and kind(values[0][0]) == kind(values[1][0]) == 2:
        texts = [str(value[0]) for value in values]
        if len(texts[0]) == len(texts[1]) and all(map(_is_plain, texts)):
            return sign(*texts)
    return None


def _is_plain(text: str) -> bool:
    """Whether the replay is the text itself in quotes, without escapes."""
    return text.isascii() and text.isalnum()


# --- each check catches a mistake --------------------------------------------


@pytest.mark.parametrize(
    ("simple", "other"),
    [
        ("True", "0"),
        ("-7", "''"),
        ("'abc'", "None"),
        ("None", "N()"),
        ("[0]", "0.5"),
        ("0.5", "float('-inf')"),
        ("float('inf')", "float('nan')"),
        ("False", "True"),
        ("2", "-3"),
        ("'b'", "'aa'"),
        ("'a'", "'b'"),
        ("-0.5", "1.5"),
    ],
)
def test_simplicity_follows_section_6_1(simple: str, other: str) -> None:
    pair = oracle.Pair("x", "True")
    values = [{"x": oracle.rebuild(text)} for text in (simple, other)]
    assert compare(pair, *values) == -1
    assert compare(pair, *values[::-1]) == 1


@pytest.mark.parametrize(
    ("one", "other"),
    [("3", "-3"), ("1.0", "2"), ("0.0", "0.5"), ("[0]", "()"), ("'\"'", "'a'")],
)
def test_simplicity_is_left_open_where_the_spec_is(one: str, other: str) -> None:
    pair = oracle.Pair("x", "True")
    assert compare(pair, {"x": oracle.rebuild(one)}, {"x": oracle.rebuild(other)}) is (
        None
    )


@pytest.mark.parametrize(
    ("simple", "other", "decided"),
    [
        ("N(a=None, b=1.5)", "N(a=True)", True),  # fewer missing children
        ("N(a=0, b=0)", "N(a=True, b=None)", True),  # smaller sum of kinds
        ("N(a=1, b=0)", "N(a=2, b=0)", True),
        ("N(a=1, b=2)", "N(a=3, b=0)", False),  # places depend on the lists
        ("N(a=1)", "N(b=1)", False),
    ],
)
def test_objects_are_compared_by_their_children(
    simple: str, other: str, decided: bool
) -> None:
    pair = oracle.Pair("x.a", "x.b > 1")
    values = [{"x": oracle.rebuild(text)} for text in (simple, other)]
    assert compare(pair, *values) == (-1 if decided else None)
