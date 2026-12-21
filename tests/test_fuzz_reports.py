"""Checks of what Flipline says about a disagreement, and checks of those checks.

Labels (SPEC.md 5.5), the choice of witnesses (6.1), their order (5.6) and the
`only if` notes (5.5) are worked out again here from the spec and real Python.
Where the spec leaves a question open, every reading of it is accepted.
"""

import ast
import functools
import itertools
import math
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from types import CodeType, SimpleNamespace

import oracle
import pytest

Values = dict[str, object]  # by variable of an `oracle.Pair`

MAX_FIXED = 600  # combinations of values that the spec fixes, simplest first
MAX_TRIED = 20_000  # combinations tried over the budget (SPEC.md 5.3)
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
        name = "" if isinstance(value, dict) else "F" if is_false_object(value) else "N"
        return f"{name}{{{', '.join(inside)}}}"
    return "object()" if type(value) is object else repr(value)


def is_false_object(value: object) -> bool:
    return isinstance(value, SimpleNamespace) and not value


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
    if all(isinstance(value, (dict, SimpleNamespace)) for value in (one, other)):
        falsity = [contains({"": value}, is_false_object) for value in (one, other)]
        if falsity[0] != falsity[1]:
            return sign(*falsity)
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


# --- candidates that the spec fixes (4.1 to 4.9) -----------------------------


@functools.cache
def use(text: str) -> tuple[type[ast.cmpop] | None, bool, ast.expr | None]:
    """The operator of a test, whether it is of `len()`, and the other side."""
    node = ast.parse(text, mode="eval").body
    if not isinstance(node, ast.Compare):
        return None, isinstance(node, ast.Call), None
    left, right = node.left, node.comparators[0]
    terms = [
        term
        for term in (left, right)
        if isinstance(term, (ast.Name, ast.Call))
        and not oracle.is_empty_set(term)
        and not oracle.literal(term)[0]
    ]
    others = [term for term in (left, right) if term not in terms]
    measured = isinstance(terms[0], ast.Call)
    return type(node.ops[0]), measured, others[0] if others else None


def fixed_values(variable: oracle.Variable) -> list[object]:
    """Candidates that every reading of section 4 gives, simplest first.

    Left out: a value inside a gap, the text that equals no literal, the dict with
    none of the keys, the non-empty sets of a needed length (4.4), and `True` and
    `False` for a name used alone that also has attributes or keys. The spec does
    not say which ones they are.
    """
    if variable.yes_no_only:
        return [False, True]
    uses = [use(text) for text in variable.tests]
    alone = any(op is None and not measured for op, measured, _ in uses)
    if not all(op is None and not measured for op, measured, _ in uses):
        found = _fixed_for_uses(variable, uses, alone)
    else:
        found = [] if variable.children else [False, True]
    if variable.children:
        found += [None, *_fixed_objects(variable)]
    return _simplest_first({shape(value): value for value in found}.values())


def _simplest_first(values: Iterable[object]) -> list[object]:
    def key(value: object) -> tuple[float, float]:
        place = kind(value)
        size: float = 0
        if isinstance(value, str):
            size = len(value)
        elif isinstance(value, (int, float)) and abs(value) < 1e300:
            size = abs(value)
        return 4.5 if place is None else place, size

    return sorted(values, key=key)


def _fixed_for_uses(variable: oracle.Variable, uses: list, alone: bool) -> list[object]:
    plain = [(op, other) for op, measured, other in uses if not measured]
    ops = {op for op, _ in plain}
    equality = bool(ops & set(oracle.EQUALITY))
    compared = [
        value
        for op, other in plain
        if op not in (ast.Is, ast.IsNot)
        for value in oracle.literals_of(other)
    ]
    texts = [value for value in compared if isinstance(value, str)]
    literals = {shape(value) for value in compared}
    empty = any(
        op in (ast.In, ast.NotIn) and not oracle.elements(other) for op, other in plain
    )
    singletons = literals & {"None", "True", "False"}
    looked_in = {type(other) for op, other in plain if op in (ast.In, ast.NotIn)}
    dict_and_set = ast.Dict in looked_in and bool(looked_in & {ast.Set, ast.Call})
    found: list[object] = []
    if variable.numbers:  # 4.1
        found += [-math.inf, math.inf, 0, math.nan]
    for number in variable.numbers:
        found.append(number)
        if isinstance(number, int):
            found += [number - 1, number + 1]
        else:
            found += [math.nextafter(number, side) for side in (-math.inf, math.inf)]
    if texts:  # 4.2
        found += [*texts, ""]
    identity = [other for op, other in plain if op in (ast.Is, ast.IsNot)]
    if alone or equality or identity or singletons or empty:  # 4.3 and 4.9
        found += [None, True, False, 0, ""]
    if equality:
        found.append(math.nan)
    ordering = bool(ops & set(oracle.ORDERING))
    if ordering:  # 4.4
        found.append("a")
    if any(oracle.literal(other)[1] is not None for other in identity):
        found.append(1)
    if variable.in_set:
        found.append([])
    if dict_and_set:
        found.append(set())
    sizes = set()
    if variable.measured:  # 4.5
        for length in variable.lengths:
            if abs(length) <= oracle.MAX_LENGTH:
                near = math.floor(length)
                sizes |= {size for size in (near - 1, near, near + 1) if size >= 0}
        found += [None, 1, "", *(some_text(variable, size) for size in sorted(sizes))]
    if "True" in literals:  # 4.9
        found.append(2)
    if variable.in_set and alone:
        found.append([0])
    if dict_and_set and alone:
        found.append({0})
    if variable.in_set and variable.measured:
        found += [SimpleNamespace(), *([0] * size for size in sorted(sizes))]
    if variable.measured and ordering:
        found.append(object())
    if "" in texts and (alone or variable.measured):
        found.append(())
    return found


def some_text(variable: oracle.Variable, size: int) -> str:
    """A text of this length that stands for the one Flipline made.

    Its letters are not the same, but nothing here may depend on them: they are
    never plain, so `compare` does not use them, and `is_made_up` finds them.
    """
    texts = (letter * size for letter in UNUSUAL)
    return next(text for text in texts if not text or text not in variable.texts)


def is_made_up(value: object) -> bool:
    return isinstance(value, str) and value != "" and set(value) <= set(UNUSUAL)


def _fixed_objects(variable: oracle.Variable) -> list[object]:
    found: list[object] = []
    (is_key,) = {step[0] == "key" for step in variable.children}
    choices = [
        [(step[1], value) for value in fixed_values(child)]
        for step, child in variable.children.items()
    ]
    for absent in oracle.missing_patterns(len(choices)):
        kept = [options for i, options in enumerate(choices) if i not in absent]
        for items in simplest_combinations(kept, MAX_FIXED_OBJECTS):
            named = {name: value for name, value in items}
            found.append(
                named
                if is_key
                else SimpleNamespace(**{str(name): v for name, v in named.items()})
            )
    if is_key:
        return [*found, {}]
    if "_value" in variable.tests:  # 4.9: the node is also used alone
        found += [oracle.F(**vars(value)) for value in found]
    return found


def simplest_combinations(choices: list[list], limit: int) -> Iterator[tuple]:
    """All combinations, leaving out the last options if there are too many."""
    choices = [list(options) for options in choices]
    while math.prod(len(options) for options in choices) > limit:
        max(choices, key=len).pop()
    return itertools.product(*choices)


def fixed_cases(pair: oracle.Pair) -> list[Case]:
    """Disagreements that Flipline must find too, whatever else it tries."""
    choices = [fixed_values(variable) for variable in pair.variables.values()]
    cases = (
        run_both(pair, dict(zip(pair.variables, chosen, strict=True)))
        for chosen in simplest_combinations(choices, MAX_FIXED)
    )
    return [case for case in cases if case.old != case.new]


# --- labels (5.5) ------------------------------------------------------------


def possible_labels(pair: oracle.Pair, case: Case) -> set[str]:
    """The label by the first rule that matches; several if the spec is open."""
    if (case.old.error is None) != (case.new.error is None):
        return {CRASH}
    found = set()
    ranges = [missing(pair.variables[name], v) for name, v in case.values.items()]
    if any(fewest for fewest, _ in ranges):
        return {MISSING}
    if any(most for _, most in ranges):
        found.add(MISSING)
    if contains(case.values, oracle.is_nan):
        return found | {NAN}
    if contains(case.values, oracle.is_fraction):
        return found | {FRACTION}
    for label, matches in (
        (MEMBERSHIP, _by_membership(pair, case.values)),
        (TRUTHINESS, _by_truthiness(pair, case.values)),
    ):
        if matches is None or matches:
            found.add(label)
        if matches:
            return found
    return found | {BOUNDARY}


def _by_membership(pair: oracle.Pair, values: Values) -> bool | None:
    """Whether the comparison that differs is `in` or `not in`; None if unclear.

    Per subject (NOTES.md): its comparisons that Python reaches give other answers
    in the two conditions, and one of them uses `in` or `not in`.
    """
    old, new = (list(reached(tree, values)) for tree in pair.trees)
    texts = {name: key for key, name in pair.unknowns.items()}
    names = {leaf.id for leaf, _ in (*old, *new) if isinstance(leaf, ast.Name)}
    if any(_has_lookup(texts[name]) for name in names & set(texts)):
        return None  # an opaque part such as `x in 'abc'`
    literals = [ast.unparse(leaf) for leaf, _ in (*old, *new)]
    if any(
        _has_lookup(text) and oracle.is_literal_operand(_tree(text))
        for text in literals
    ):
        return None  # a lookup without a subject, such as `[] in {1}`
    lookups = {_subject(leaf) for leaf, _ in (*old, *new) if _is_lookup(leaf)}
    differing = [s for s in lookups if _answers(old, s) != _answers(new, s)]
    if not differing:
        return False
    whole = all(isinstance(tree, ast.Compare) for tree in pair.trees)
    if whole and _subject(pair.trees[0]) == _subject(pair.trees[1]):
        return True  # each condition is one comparison of the same subject
    return None


@functools.cache
def _tree(text: str) -> ast.expr:
    return ast.parse(text, mode="eval").body


def _has_lookup(text: str) -> bool:
    return any(isinstance(node, ast.In | ast.NotIn) for node in ast.walk(_tree(text)))


@functools.lru_cache(maxsize=4096)
def _code(leaf: ast.expr) -> CodeType:
    return oracle.compiled(leaf)


def reached(
    node: ast.expr, values: Values
) -> Iterator[tuple[ast.expr, oracle.Outcome]]:
    """The comparisons and names that Python evaluates, in order, with outcomes."""

    def walk(node: ast.expr) -> oracle.Outcome:
        if isinstance(node, ast.BoolOp):
            stops_at = isinstance(node.op, ast.Or)
            for value in node.values:
                outcome = walk(value)
                if outcome.error or outcome.value is stops_at:
                    break
            return outcome
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            outcome = walk(node.operand)
            return outcome if outcome.error else oracle.Outcome(not outcome.value)
        if oracle.is_bool_call(node):  # left in the tree only as a yes/no (3)
            return walk(node.args[0])  # type: ignore[attr-defined]
        if isinstance(node, ast.IfExp):  # only the branch that Python takes
            outcome = walk(node.test)
            if outcome.error:
                return outcome
            return walk(node.body if outcome.value else node.orelse)
        outcome = oracle.run(_code(node), values)
        seen.append((node, outcome))
        return outcome

    seen: list[tuple[ast.expr, oracle.Outcome]] = []
    walk(node)
    return iter(seen)


def _is_lookup(leaf: ast.expr) -> bool:
    return isinstance(leaf, ast.Compare) and isinstance(leaf.ops[0], ast.In | ast.NotIn)


def _subject(leaf: ast.expr) -> str | None:
    if not isinstance(leaf, ast.Compare):
        return None
    terms = [leaf.left, *leaf.comparators]
    subjects = {
        ast.unparse(term)
        for term in terms
        if isinstance(term, (ast.Name, ast.Attribute, ast.Subscript, ast.Call))
        and not oracle.is_empty_set(term)
        and not oracle.literal(term)[0]
    }
    return min(subjects, default=None)  # None: made only of literals (3.1)


def _answers(seen: list, subject: str | None) -> set:
    return {
        (ast.unparse(leaf), outcome)
        for leaf, outcome in seen
        if _subject(leaf) == subject
    }


def _by_truthiness(pair: oracle.Pair, values: Values) -> bool | None:
    """Whether every value is an ordinary false one of a name used alone."""
    answers: list[bool | None] = [None] if not values else []
    for name, value in values.items():
        if value is None or (type(value) in (bool, int, str) and not value):
            # An unknown part is no reference, so the rule may not mean it.
            known = name in pair.uses
            answers.append("_value" in pair.variables[name].tests if known else None)
        else:
            answers.append(None if type(value) is float and not value else False)
    if False in answers:
        return False
    return None if None in answers else True


# --- the report as a whole ---------------------------------------------------


def shown_cases(pair: oracle.Pair, witnesses: Iterable) -> list[Case]:
    """The witnesses, rebuilt from their replay texts and run in real Python."""
    cases = []
    for witness in witnesses:
        values = {}
        for name, value in witness.values.items():
            if name not in pair.uses:
                name = pair.unknowns[oracle.unknown_key(_tree(name))]
            values[name] = oracle.rebuild(value.replay)
        case = run_both(pair, values)
        assert case.old != case.new, f"the witness shows no difference: {values}"
        for real, said in ((case.old, witness.old), (case.new, witness.new)):
            reported = getattr(said, "type_name", None), getattr(said, "value", None)
            assert reported == (real.error, real.value), (values, real, said)
        cases.append(case)
    return cases


def check_labels(pair: oracle.Pair, shown: list[Case], labels: list[str]) -> None:
    for case, label in zip(shown, labels, strict=True):
        possible = possible_labels(pair, case)
        assert label in possible, f"{label!r} instead of {possible} for {case}"


def check_order(
    pair: oracle.Pair,
    shown: list[Case],
    labels: list[str],
    max_witnesses: int,
    fixed: list[Case],
    cut: bool = False,
) -> None:
    """Sections 5.6 and 6.1, against each other and against the fixed cases.

    If the enumeration was `cut` by the budget, a fixed case may never have been
    tried, unless it is simpler than a witness shown.
    """

    def simpler(one: Case, other: Case) -> bool:
        return compare(pair, one.values, other.values) == -1

    def same(case: Case, spelled: bool = True) -> tuple[str, ...]:
        values = case.values
        return tuple(
            f"{name}={shape(values[name], spelled)}" for name in sorted(values)
        )

    seen = {same(case) for case in shown}
    outlines = {same(case, spelled=False) for case in shown}
    assert len(seen) == len(shown) <= max_witnesses, f"shown twice: {shown}"
    firsts = len(set(labels))
    assert len(set(labels[:firsts])) == firsts, f"a label comes too late: {labels}"
    for one, other in itertools.combinations(range(len(shown)), 2):
        if one >= firsts or other < firsts or labels[one] == labels[other]:
            assert not simpler(shown[other], shown[one]), (
                f"{shown[other]} is simpler than {shown[one]}, shown before it"
            )
    for case in fixed:
        if contains(case.values, is_made_up):
            if same(case, spelled=False) in outlines:
                continue  # probably shown, with the letters that Flipline chose
        elif same(case) in seen:
            continue
        assert not simpler(case, shown[0]), f"{case} is simpler than {shown[0]}"
        if cut and not any(simpler(case, other) for other in shown):
            continue
        assert len(shown) == max_witnesses, f"{case} is missing, but there is room"
        if firsts < len(shown):
            assert not simpler(case, shown[-1]), f"{case} instead of {shown[-1]}"
        possible = possible_labels(pair, case)
        if len(possible) > 1:
            continue
        (label,) = possible
        if label in labels:
            first = shown[labels.index(label)]
            assert not simpler(case, first), f"{case} is a simpler {label} than {first}"
        else:
            assert firsts == len(shown), f"no witness for {label}, such as {case}"
            assert not simpler(case, shown[-1]), f"{case} instead of {shown[-1]}"


ONLY_NAN = re.compile(r"only if (.+) (is|are) NaN")
ONLY_FRACTIONS = "only for fractions"
# SPEC.md 5.4, on `SAME` only: see `oracle.orders_a_name` for when it is due.
HOLDS_FOR_NUMBERS = (
    "holds for int, float and bool, not checked for complex, Decimal or Fraction"
)


def check_notes(
    old: str,
    new: str,
    notes: Iterable[str],
    shown: list[Case],
    fixed: list[Case],
    cut: bool = False,
) -> None:
    """Section 5.5: a note holds in every disagreement, and is never left out,
    unless the budget `cut` the enumeration (5.3)."""
    nan_note = None
    fraction_note = False
    for note in (note for note in notes if note.startswith("only")):
        if note == ONLY_FRACTIONS:
            fraction_note = True
        else:
            nan_note = ONLY_NAN.fullmatch(note)
            assert nan_note, f"unknown note: {note}"
    search = oracle.Search(old, new)
    pair = search.pair
    names = {key: name for key, name in pair.unknowns.items()}
    real = (
        Case(
            {names.get(n, n): v for n, v in found.values.items()}, found.old, found.new
        )
        for found in search
    )
    always_nan: set | None = None
    always_fraction = True
    some_without_nan = False
    for case in itertools.chain(shown, fixed, real):
        nans = set(nan_parts(pair, case.values))
        always_nan = nans if always_nan is None else always_nan & nans
        some_without_nan |= not nans
        always_fraction &= contains(case.values, oracle.is_fraction)
        if nan_note:
            named = named_parts(pair, nan_note[1])
            holds = named & nans if " or " in nan_note[1] else named <= nans
            assert holds, f"{nan_note[0]!r}, but also for {case}"
        assert always_fraction or not fraction_note, f"{ONLY_FRACTIONS}, but {case}"
        if some_without_nan and not always_fraction:
            return
    if cut or not search.complete:
        return
    assert nan_note or some_without_nan, "every disagreement has NaN, without a note"
    assert fraction_note or not always_fraction, "every one has a fraction, no note"
    if nan_note and " or " in nan_note[1]:
        assert not always_nan, f"{nan_note[0]!r}, but {always_nan} always is"
    elif nan_note:
        assert named_parts(pair, nan_note[1]) == always_nan, (nan_note[0], always_nan)


def nan_parts(pair: oracle.Pair, values: Values) -> Iterator[tuple]:
    """The path of every NaN: a variable of the pair and the steps below it."""

    def walk(variable: oracle.Variable, value: object, path: tuple) -> Iterator[tuple]:
        if oracle.is_nan(value):
            yield path
        held = children(variable, value) or {}
        for name, child in below(variable).items():
            if name in held:
                yield from walk(child, held[name], (*path, name))

    for name, value in values.items():
        yield from walk(pair.variables[name], value, (name,))


def named_parts(pair: oracle.Pair, text: str) -> set[tuple]:
    """The paths of the names in a note, such as `x, y.a and data['n']`."""
    found = set()
    for name in re.split(r", | and | or ", text):
        node = _tree(name)
        reference = oracle.path(node)
        if reference:
            found.add((reference[0], *(repr(step) for _, step in reference[1])))
        else:
            found.add((pair.unknowns[oracle.unknown_key(node)],))
    return found


def check_report(
    old: str, new: str, verdict, max_witnesses: int, budget: int | None = None
) -> None:
    """Everything a `DIFFERENT` or `MAYBE` verdict says about its witnesses.

    Over the `budget`, only the first combinations are tried (SPEC.md 5.3), which
    shows as that many cases checked.
    """
    pair = oracle.Pair(old, new)
    assert 1 <= len(verdict.witnesses) <= max_witnesses
    assert verdict.witness == verdict.witnesses[0]
    shown = shown_cases(pair, verdict.witnesses)
    labels = [witness.label for witness in verdict.witnesses]
    fixed = fixed_cases(pair)
    tried = min(budget, MAX_TRIED) if budget else None
    cut = tried is not None and (verdict.cases_checked or 0) >= tried
    check_labels(pair, shown, labels)
    check_order(pair, shown, labels, max_witnesses, fixed, cut)
    check_notes(old, new, verdict.notes, shown, fixed, cut)


FOUND = "found by trying values"  # the note on a `DIFFERENT` of SPEC.md 5.4
STAND_INS = "stand-in functions for {}, each returning the value shown"


def check_tried(old: str, new: str, verdict, max_witnesses: int) -> None:
    """A `DIFFERENT` that real values showed before `MAYBE` (SPEC.md 5.4).

    Values are tried only where every unknown call can get a stand-in function,
    and count only where both conditions answer. Their list and order are Flipline's own, so of the labels
    only what the values themselves decide is checked.
    """
    functions, refused = oracle.stand_in_functions(old, new)
    expected = [FOUND]
    if functions:
        expected.append(STAND_INS.format(", ".join(sorted(functions))))
    assert list(verdict.notes) == expected, verdict.notes
    assert not refused, refused
    assert not oracle.loose_identities(old, new), oracle.loose_identities(old, new)
    both = oracle.names_with_both_steps(old, new)
    assert not both, both
    assert not verdict.assumptions, verdict.assumptions
    assert 1 <= len(verdict.witnesses) <= max_witnesses
    assert verdict.witness == verdict.witnesses[0]
    listed = {_listed(value) for value in oracle.tried_values(old, new)}
    steps = references(old, new)
    shown = set()
    for witness in verdict.witnesses:
        replays = tuple(sorted((name, v.replay) for name, v in witness.values.items()))
        assert replays not in shown, f"shown twice: {replays}"
        shown.add(replays)
        values = {name: oracle.rebuild(replay) for name, replay in replays}
        for name, value in values.items():
            check_listed(value, steps.get(name, {}), name, listed)
        for text in (old, new):
            outcome = oracle.real_outcome(text, values)
            assert outcome.error is None, f"{text} raises {outcome.error}: {values}"
        possible = tried_labels(old, new, _answered(values))
        assert witness.label in possible, f"{witness.label!r}, not {possible}: {values}"


def _listed(value: object) -> tuple[str, str]:
    """Tells apart `0`, `0.0` and `False`, and finds NaN again."""
    return type(value).__name__, repr(value)


def references(old: str, new: str) -> dict:
    """The steps that the pair takes below each name, as a tree."""
    found: dict = {}
    for text in (old, new):
        for node in ast.walk(_tree(text.strip())):
            reference = oracle.path(node)
            if reference:
                below = found.setdefault(reference[0], {})
                for _, step in reference[1]:
                    below = below.setdefault(step, {})
    return found


def _answered(value: object) -> object:
    """The value with each stand-in function replaced by what it returns."""
    if isinstance(value, dict) and not isinstance(value, SimpleNamespace):
        return {key: _answered(item) for key, item in value.items()}
    if isinstance(value, SimpleNamespace):
        made = type(value)()
        for key, item in vars(value).items():
            setattr(made, key, _answered(item))
        return made
    if callable(value) and not isinstance(value, type):
        return _answered(value())
    return value


def check_listed(value: object, below: dict, where: str, listed: set) -> None:
    """A value from the list of SPEC.md 5.4, a stand-in function returning one, or
    an object or dict holding them where the pair looks up attributes or keys."""
    if callable(value) and not isinstance(value, type):
        check_listed(value(), {}, f"{where}()", listed)
        return
    if below and isinstance(value, dict | SimpleNamespace):
        items = value if isinstance(value, dict) else vars(value)
        for step, child in items.items():
            if step in below:
                check_listed(child, below[step], f"{where}[{step!r}]", listed)
        return
    assert _listed(value) in listed, f"{where} = {value!r} is not on the list of 5.4"


def tried_labels(old: str, new: str, values: Values) -> set[str]:
    """Section 5.5 where both conditions answer, so rule 1 cannot match.

    Rules 2 to 4 read the values alone. Which comparison differs (rule 5) and
    which references are used alone (rule 6) are left open here.
    """
    lacking = lacks_a_step(old, new, values)
    if lacking:
        return {MISSING}
    found = set() if lacking is False else {MISSING}
    if contains(values, oracle.is_nan):
        return found | {NAN}
    if contains(values, oracle.is_fraction):
        return found | {FRACTION}
    return found | {MEMBERSHIP, TRUTHINESS, BOUNDARY}


def lacks_a_step(old: str, new: str, values: Values) -> bool | None:
    """Whether the values lack an attribute or key that the pair looks up.

    Read as `missing` reads it: certainly where an object or dict lacks it, and
    maybe below anything else, such as `None`. Lists are no dicts here.
    """
    answer: bool | None = False
    for text in (old, new):
        for node in ast.walk(_tree(text.strip())):
            reference = oracle.path(node)
            if not reference or reference[0] not in values:
                continue
            value = values[reference[0]]
            for _, step in reference[1]:
                if not isinstance(value, dict | SimpleNamespace):
                    answer = None
                    break
                items = value if isinstance(value, dict) else vars(value)
                if step not in items:
                    return True
                value = items[step]
    return answer


# --- each check catches a mistake --------------------------------------------


def witness(pair: oracle.Pair, label: str, replays: dict[str, str]) -> SimpleNamespace:
    """What Flipline would report for these values, with true outcomes."""
    values = {
        pair.unknowns.get(name, name): oracle.rebuild(text)
        for name, text in replays.items()
    }

    def reported(code: CodeType) -> SimpleNamespace:
        real = oracle.run(code, values)
        if real.error:
            return SimpleNamespace(type_name=real.error)
        return SimpleNamespace(value=real.value)

    replayed = {name: SimpleNamespace(replay=text) for name, text in replays.items()}
    old, new = reported(pair.old), reported(pair.new)
    return SimpleNamespace(values=replayed, old=old, new=new, label=label)


def report(old: str, new: str, *found: tuple, most: int = 1, notes: tuple = ()) -> None:
    """Check a made-up report; each witness is its label and its replay texts."""
    pair = oracle.Pair(old, new)
    witnesses = tuple(witness(pair, label, texts) for label, texts in found)
    verdict = SimpleNamespace(witness=witnesses[0], witnesses=witnesses, notes=notes)
    check_report(old, new, verdict, most)


# A pair, values that show a difference, their label, and a label that is wrong.
LABELLED = [
    ("0 < x < 1", "False", {"x": "'a'"}, CRASH, BOUNDARY),
    ("x.b or x.a", "x.b is None", {"x": "N(b=True)"}, MISSING, BOUNDARY),
    ("x.a is None", "x.a is not None", {"x": "N(a=None)"}, BOUNDARY, TRUTHINESS),
    ("x < 5", "not x >= 5", {"x": "float('nan')"}, NAN, BOUNDARY),
    ("x < 5", "x <= 4", {"x": "4.5"}, FRACTION, BOUNDARY),
    ("x in (1, 2)", "x in (1, 3)", {"x": "2"}, MEMBERSHIP, BOUNDARY),
    ("not x", "x is None", {"x": "False"}, TRUTHINESS, BOUNDARY),
    ("x > 18", "x >= 18", {"x": "18"}, BOUNDARY, TRUTHINESS),
    ("x == 0", "x == 0 and x is not False", {"x": "False"}, BOUNDARY, TRUTHINESS),
    ("f(x) and y", "f(x) and y == 0", {"f(x)": "True", "y": "0"}, BOUNDARY, CRASH),
]


@pytest.mark.parametrize(("old", "new", "replays", "right", "wrong"), LABELLED)
def test_a_wrong_label_is_caught(
    old: str, new: str, replays: dict[str, str], right: str, wrong: str
) -> None:
    pair = oracle.Pair(old, new)
    shown = shown_cases(pair, [witness(pair, right, replays)])
    check_labels(pair, shown, [right])
    for label in {CRASH, MISSING, NAN, FRACTION, MEMBERSHIP, wrong} - {right}:
        with pytest.raises(AssertionError, match="instead of"):
            check_labels(pair, shown, [label])


def test_a_wrong_outcome_is_caught() -> None:
    pair = oracle.Pair("f(x) and y", "f(x)")
    found = witness(pair, BOUNDARY, {"f(x)": "True", "y": "0"})
    assert len(shown_cases(pair, [found])) == 1
    found.new, found.old = found.old, found.new
    with pytest.raises(AssertionError):
        shown_cases(pair, [found])


THREE = ("x > 18", "x >= 18 or x == 0")
FOUR = ("x > 18", "x >= 18 or x == 0 or x != x")
FIRST, SECOND = (BOUNDARY, {"x": "False"}), (BOUNDARY, {"x": "0"})
THIRD, LAST = (BOUNDARY, {"x": "18"}), (NAN, {"x": "float('nan')"})
USER = ("user.age > 18 and user.active", "user.active and user.age >= 18")
ROW_12 = ("a and b or c", "a and (b or c)")
ROW_114 = ("x.a and x", "x.a")
GUARDED = (
    "x is not None and not x and x.a and (x.b or True)",
    "x is not None and not x and x.a",
)
FALSE_LAST = ("x.a and x", "x.a and not x.b")
TWINS = ("x.a", "x.a and x is None")
TWINS_FOUND = [(BOUNDARY, {"x": "N(a=True)"}), (BOUNDARY, {"x": "F(a=True)"})]


@pytest.mark.parametrize(
    ("pair", "most", "found"),
    [
        (THREE, 1, [FIRST]),
        (THREE, 2, [FIRST, SECOND]),
        (THREE, 5, [FIRST, SECOND, THIRD]),
        (FOUR, 2, [FIRST, LAST]),
        (FOUR, 3, [FIRST, LAST, SECOND]),
        (USER, 1, [(BOUNDARY, {"user": "N(age=18, active=True)"})]),
        (ROW_12, 1, [(BOUNDARY, {"a": "False", "b": "False", "c": "True"})]),
        (ROW_114, 1, [(BOUNDARY, {"x": "F(a=True)"})]),
        (GUARDED, 1, [(CRASH, {"x": "F(a=True)"})]),
        (FALSE_LAST, 1, [(BOUNDARY, {"x": "N(a=True, b=True)"})]),
        (TWINS, 2, TWINS_FOUND),
    ],
)
def test_the_right_choice_of_witnesses_passes(
    pair: tuple[str, str], most: int, found: list
) -> None:
    report(*pair, *found, most=most)


@pytest.mark.parametrize(
    ("pair", "most", "found", "why"),
    [
        (THREE, 1, [SECOND], "simpler than"),
        (THREE, 2, [FIRST, THIRD], "instead of"),
        (THREE, 3, [FIRST, THIRD, SECOND], "shown before it"),
        (THREE, 3, [FIRST, SECOND], "there is room"),
        (THREE, 3, [FIRST, SECOND, SECOND], "shown twice"),
        (THREE, 1, [FIRST, SECOND], "2 <= 1"),
        (FOUR, 2, [FIRST, SECOND], "no witness for NaN"),
        (FOUR, 3, [FIRST, SECOND, LAST], "too late"),
        (FOUR, 3, [SECOND, LAST, FIRST], "shown before it"),
        (FOUR, 2, [LAST, FIRST], "shown before it"),
        (USER, 1, [(CRASH, {"user": "N(age=0)"})], "simpler than"),
        (
            ROW_12,
            1,
            [(BOUNDARY, {"a": "False", "b": "True", "c": "True"})],
            "simpler than",
        ),
        # Its children are simpler, but it holds an object that counts as false.
        (FALSE_LAST, 1, [(BOUNDARY, {"x": "F(a=True, b=False)"})], "simpler than"),
        (ROW_114, 2, [(BOUNDARY, {"x": "F(a=True)"})] * 2, "shown twice"),
        (TWINS, 2, [TWINS_FOUND[1], TWINS_FOUND[0]], "shown before it"),
    ],
)
def test_a_wrong_choice_of_witnesses_is_caught(
    pair: tuple[str, str], most: int, found: list, why: str
) -> None:
    with pytest.raises(AssertionError, match=why):
        report(*pair, *found, most=most)


NOTED = [
    ("x < 5", "not x >= 5", ("only if x is NaN",)),
    ("u.age < 5", "not u.age >= 5", ("only if u.age is NaN",)),
    ("d['n'] < 5", "not d['n'] >= 5", ("only if d['n'] is NaN",)),
    ("f(x) < 5", "not f(x) >= 5", ("only if f(x) is NaN",)),
    ("x == x and y == y", "True", ("only if x or y is NaN",)),
    ("x == x or y == y", "True", ("only if x and y are NaN",)),
    ("x < 5", "x <= 4", (ONLY_FRACTIONS,)),
    ("x > 18 or x != x", "x >= 19", ()),
    ("x > 18", "x >= 18", ()),
]


@pytest.mark.parametrize(("old", "new", "notes"), NOTED)
def test_a_wrong_or_missing_note_is_caught(
    old: str, new: str, notes: tuple[str, ...]
) -> None:
    """Without any witness at hand, so that the oracle has to find the reason."""
    check_notes(old, new, notes, [], [])
    others = {name for _, _, some in NOTED for name in some} - set(notes)
    known = {*oracle.Pair(old, new).variables, "x"}
    wrong: list[tuple[str, ...]] = [(), (ONLY_FRACTIONS,), ("only if x is NaN",)]
    if {"x", "y"} <= known:
        wrong += [(note,) for note in others if " or " in note or " and " in note]
    for claimed in wrong:
        if claimed != notes:
            with pytest.raises(AssertionError):
                check_notes(old, new, claimed, [], [])


@pytest.mark.parametrize(
    ("simple", "other"),
    [
        ("True", "0"),
        ("-7", "''"),
        ("'abc'", "None"),
        ("None", "N()"),
        ("N()", "F()"),
        ("{'a': 1}", "F()"),
        ("N(a=N())", "N(a=F())"),
        ("{'k': N(a=1)}", "{'k': F()}"),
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
        ("N(a=None)", "F(a=True, b=0)", True),  # no false object, though missing b
        ("F(a=0, b=0)", "F(a=True, b=None)", True),
        ("F(a=True, b=0)", "F(a=True)", True),
        ("F(a=1, b=2)", "F(a=3, b=0)", False),
    ],
)
def test_objects_are_compared_by_their_children(
    simple: str, other: str, decided: bool
) -> None:
    pair = oracle.Pair("x.a", "x.b > 1")
    values = [{"x": oracle.rebuild(text)} for text in (simple, other)]
    assert compare(pair, *values) == (-1 if decided else None)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("x", "False, True"),
        ("x is None", "False, True, 0, '', None"),
        ("x is True", "False, True, 0, 1, '', None"),
        ("x > 5", "0, 4, 5, 6, 'a', -inf, inf, nan"),
        ("x in {'b'}", "'', 'b', []"),
        ("x == True", "False, True, 0, 2, '', None, nan"),
        ("x in ()", "False, True, 0, '', None"),
        ("x in {}", "False, True, 0, '', None, []"),
        ("x not in set() or x", "False, True, 0, '', None, [], [0]"),
        ("x in {} or x in set()", "False, True, 0, '', None, [], set()"),
        (
            "x in {} or x in {1} or x",
            "False, True, 0, 1, 2, '', None, [], set(), [0], {0}, -inf, inf, nan",
        ),
        ("len(x) and x in {'b'} ", "1, '', 'b', None, [], N{}"),
        ("f(y) in (True,)", "False, True, 0, 2, '', None"),
        (
            "f(y) in {1} and f(y)",
            "False, True, 0, 1, 2, '', None, [], [0], -inf, inf, nan",
        ),
        ("x.a", "None, N{'a': False}, N{'a': True}, N{}"),
        ("x['a']", "None, {'a': False}, {'a': True}, {}"),
        (
            "x.a and not x",
            "None, N{'a': False}, N{'a': True}, N{}, F{'a': False}, F{'a': True}, F{}",
        ),
        ("x['a'] and x", "None, {'a': False}, {'a': True}, {}"),
        (
            "x.u.a or x.u",
            (
                "None, N{'u': None}, N{'u': N{'a': False}}, N{'u': N{'a': True}}, "
                "N{'u': N{}}, N{'u': F{'a': False}}, N{'u': F{'a': True}}, "
                "N{'u': F{}}, N{}"
            ),
        ),
    ],
)
def test_fixed_values_follow_section_4(text: str, expected: str) -> None:
    (variable,) = oracle.Pair(text, "True").variables.values()
    found = ", ".join(shape(value) for value in fixed_values(variable))
    assert found == expected


def tried(
    old: str, new: str, *found: tuple, notes: tuple = (FOUND,), assumptions=()
) -> SimpleNamespace:
    """A made-up `DIFFERENT` found by trying values, its outcomes from Python."""
    witnesses = []
    for label, replays in found:
        values = {name: oracle.rebuild(text) for name, text in replays.items()}
        said = []
        for text in (old, new):
            real = oracle.real_outcome(text, values)
            error = SimpleNamespace(type_name=real.error)
            said.append(error if real.error else SimpleNamespace(value=real.value))
        replayed = {
            name: SimpleNamespace(replay=text) for name, text in replays.items()
        }
        witnesses.append(
            SimpleNamespace(values=replayed, old=said[0], new=said[1], label=label)
        )
    return SimpleNamespace(
        witness=witnesses[0], witnesses=witnesses, notes=notes, assumptions=assumptions
    )


# Values that real Python answers on both sides, their label, and a wrong one.
TRIED_LABELLED = [
    ("x + y > 10", "x > 10", {"x": "1", "y": "10"}, BOUNDARY, FRACTION),
    ("x + y > 10", "x > 10", {"x": "1.5", "y": "10"}, FRACTION, BOUNDARY),
    ("x + y > 10", "x > 10", {"x": "11", "y": "float('nan')"}, NAN, FRACTION),
    ("u.a + 1 > 1 or u.b", "u.a > 5", {"u": "N(a=1)"}, MISSING, BOUNDARY),
    ("u.a + 1 > 1 or u.b", "u.a > 5", {"u": "N(a=1.5)"}, MISSING, FRACTION),
    ("k in d", "False", {"k": "0", "d": "[0]"}, MEMBERSHIP, NAN),
]


@pytest.mark.parametrize(("old", "new", "replays", "right", "wrong"), TRIED_LABELLED)
def test_a_wrong_label_of_a_tried_value_is_caught(
    old: str, new: str, replays: dict[str, str], right: str, wrong: str
) -> None:
    check_tried(old, new, tried(old, new, (right, replays)), 3)
    with pytest.raises(AssertionError, match="not"):
        check_tried(old, new, tried(old, new, (wrong, replays)), 3)


SUM = ("x + y > 10", "x > 10")
FIRST_SUM = (BOUNDARY, {"x": "1", "y": "10"})


@pytest.mark.parametrize(
    ("old", "new", "found", "changes"),
    [
        (*SUM, [FIRST_SUM], {"notes": ()}),
        (*SUM, [FIRST_SUM], {"notes": (FOUND, ONLY_FRACTIONS)}),
        (*SUM, [FIRST_SUM], {"assumptions": ("assumes x + y > 10 gives a yes/no",)}),
        (*SUM, [FIRST_SUM, FIRST_SUM], {}),  # shown twice
        ("x + 1 > 2", "x == 'a'", [(BOUNDARY, {"x": "'a'"})], {}),  # one side raises
        ("x is y", "x == y", [(BOUNDARY, {"x": "1.0", "y": "1"})], {}),
        ("len(x + y) > 1", "x == y", [(BOUNDARY, {"x": "'a'", "y": "'b'"})], {}),
    ],
)
def test_a_wrong_difference_found_by_trying_values_is_caught(
    old: str, new: str, found: list, changes: dict
) -> None:
    with pytest.raises(AssertionError):
        check_tried(old, new, tried(old, new, *found, **changes), 3)
