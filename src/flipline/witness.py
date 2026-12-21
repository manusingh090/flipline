"""Witness labels, which witnesses to show, notes, and replay (SPEC.md 5.5, 5.6, 6.3)."""

import ast
import math
import shlex
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field, replace
from types import SimpleNamespace
from typing import Final, Literal

from flipline.evaluate import evaluate_model, evaluate_trial
from flipline.parse import Condition, Pair, Reference, key_text, normalised_text
from flipline.values.ranking import FalseObject, StandIn, has_missing
from flipline.verdicts import Err, Ok, Outcome, Value, Witness

Label = Literal[
    "crash",
    "missing key/attribute",
    "NaN",
    "fraction",
    "membership",
    "truthiness",
    "boundary",
]

_FALSE_TEXTS: Final = frozenset({"None", "0", '""', "False"})

SHOWN_NAMES: Final = 12

# Names the replay program itself uses.
REPLAY_NAMES: Final = frozenset(
    {
        *("types", "N", "r", "print", "bool", "type", "Exception", "float"),
        *("object", "set", "range"),
    }
)

_PRELUDE: Final = (
    "import types; N = types.SimpleNamespace\n"
    "def r(f):\n"
    "  try: return bool(f())\n"
    '  except Exception as e: return f"ERROR({type(e).__name__})"'
)

# Defined only when a witness value holds an object that counts as false (6.3).
FALSE_CLASS: Final = 'F = type("F", (N,), {"__bool__": lambda s: False})'


def label(
    pair: Pair,
    values: Mapping[str, Value],
    old: Outcome,
    new: Outcome,
    concrete: bool = False,
) -> Label:
    """Return why the witness differs: the first rule of SPEC.md 5.5 that matches.

    `concrete` evaluates opaque parts for real, for an input found by trying values.
    """
    if isinstance(old, Err) != isinstance(new, Err):
        return "crash"
    if any(has_missing(value) for value in values.values()):
        return "missing key/attribute"
    if any(_contains(value.py, _is_nan) for value in values.values()):
        return "NaN"
    if any(_contains(value.py, _is_fraction) for value in values.values()):
        return "fraction"
    plain = {name: value.py for name, value in values.items()}
    if _membership_differs(pair, plain, concrete):
        return "membership"
    if values and all(
        value.replay in _FALSE_TEXTS and _used_alone(pair, name)
        for name, value in values.items()
    ):
        return "truthiness"
    return "boundary"


def _used_alone(pair: Pair, name: str) -> bool:
    unknown = pair.unknowns.get(name)
    uses = unknown.uses if unknown else pair.references.get(Reference(name), ())
    return any(use.kind == "truth" and use.alone and not use.with_len for use in uses)


def _membership_differs(
    pair: Pair, values: Mapping[str, object], concrete: bool
) -> bool:
    # A comparison written in both conditions gives the same answer in both, even if
    # Python reaches it in only one, so only the others can be the ones that differ.
    # They are compared per subject.
    both = _texts(pair.old) & _texts(pair.new)
    old = _answers_by_subject(pair.old, values, both, concrete)
    new = _answers_by_subject(pair.new, values, both, concrete)
    for subject in old.keys() | new.keys():
        one, other = old.get(subject, set()), new.get(subject, set())
        answers = [
            Counter((is_in, outcome) for _, is_in, outcome in seen)
            for seen in (one, other)
        ]
        if answers[0] != answers[1] and any(is_in for _, is_in, _ in one | other):
            return True
    return False


def _texts(condition: Condition) -> set[str]:
    return {
        normalised_text(condition.source, node) for node in _operands(condition.tree)
    }


def _operands(node: ast.expr) -> Iterator[ast.expr]:
    """Yield each comparison and operand, whether or not Python evaluates it."""
    match node:
        case ast.BoolOp(values=operands):
            for operand in operands:
                yield from _operands(operand)
        case ast.UnaryOp(op=ast.Not(), operand=operand):
            yield from _operands(operand)
        case ast.IfExp(test=test, body=body, orelse=orelse):
            for part in (test, body, orelse):
                yield from _operands(part)
        case _:
            yield node


def _answers_by_subject(
    condition: Condition,
    values: Mapping[str, object],
    skipped: set[str],
    concrete: bool,
) -> dict[str, set[tuple[str, bool, Outcome]]]:
    found: dict[str, set[tuple[str, bool, Outcome]]] = {}
    for node, outcome in _reached(condition, condition.tree, values, concrete):
        text = normalised_text(condition.source, node)
        if text not in skipped:
            subject, is_in = _subject(condition, node)
            found.setdefault(subject, set()).add((text, is_in, outcome))
    return found


def _reached(
    condition: Condition, node: ast.expr, values: Mapping[str, object], concrete: bool
) -> Iterator[tuple[ast.expr, Outcome]]:
    """Yield each comparison and operand Python evaluates, with its outcome."""
    match node:
        case ast.BoolOp(op=op, values=operands):
            for operand in operands:
                yield from _reached(condition, operand, values, concrete)
                outcome = _outcome(condition, operand, values, concrete)
                if isinstance(outcome, Err) or outcome.value is isinstance(op, ast.Or):
                    return
        case ast.UnaryOp(op=ast.Not(), operand=operand):
            yield from _reached(condition, operand, values, concrete)
        case ast.IfExp(test=test, body=body, orelse=orelse):
            yield from _reached(condition, test, values, concrete)
            outcome = _outcome(condition, test, values, concrete)
            if isinstance(outcome, Ok):
                yield from _reached(
                    condition, body if outcome.value else orelse, values, concrete
                )
        case _:
            yield node, _outcome(condition, node, values, concrete)


def _outcome(
    condition: Condition, node: ast.expr, values: Mapping[str, object], concrete: bool
) -> Outcome:
    part = replace(condition, tree=node)
    if concrete:
        return evaluate_trial(part, values)
    return evaluate_model(part, values, values)


def _subject(condition: Condition, node: ast.expr) -> tuple[str, bool]:
    """Return the text of what a comparison tests, and whether it uses `in`."""
    key = condition.unknown_nodes.get(node)
    if not isinstance(node, ast.Compare):
        return key or normalised_text(condition.source, node), False
    is_in = any(isinstance(op, (ast.In, ast.NotIn)) for op in node.ops)
    if key is not None:
        return key, is_in
    operands = [node.left, *node.comparators]
    subject = next((o for o in operands if not _is_literal(o)), node.left)
    return normalised_text(condition.source, subject), is_in


def _is_literal(node: ast.expr) -> bool:
    match node:
        case ast.Constant() | ast.UnaryOp(op=ast.USub(), operand=ast.Constant()):
            return True
    return False


def _contains(value: object, wanted: Callable[[object], bool]) -> bool:
    if isinstance(value, StandIn):
        return _contains(value.answer, wanted)
    if isinstance(value, SimpleNamespace):
        return any(_contains(child, wanted) for child in vars(value).values())
    if isinstance(value, dict):
        return any(_contains(child, wanted) for child in value.values())
    if isinstance(value, (list, tuple)):
        return any(_contains(child, wanted) for child in value)
    return wanted(value)


def _nan_paths(path: str, value: object) -> Iterator[str]:
    """Yield what is NaN in a value, written as in a condition: `user.age`."""
    if isinstance(value, SimpleNamespace):
        for name, child in vars(value).items():
            yield from _nan_paths(f"{path}.{name}", child)
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from _nan_paths(f"{path}[{key_text(key)}]", child)
    elif _is_nan(value):
        yield path


def _is_nan(value: object) -> bool:
    return isinstance(value, float) and math.isnan(value)


def _is_fraction(value: object) -> bool:
    return isinstance(value, float) and math.isfinite(value) and not value.is_integer()


@dataclass
class Findings:
    """The disagreeing combinations found so far, simplest first (SPEC.md 5.5, 5.6)."""

    pair: Pair
    wanted: int
    concrete: bool = False  # inputs found by trying values (search.py)
    count: int = 0
    first: list[Witness] = field(default_factory=list)
    by_label: dict[str, tuple[int, Witness]] = field(default_factory=dict)
    nan_in_all: set[str] | None = None
    nan_in_any: set[str] = field(default_factory=set)
    nan_everywhere: bool = True
    fraction_everywhere: bool = True

    def add(self, values: dict[str, Value], old: Outcome, new: Outcome) -> None:
        """Record one disagreeing combination, found after all earlier ones."""
        found = label(self.pair, values, old, new, self.concrete)
        witness = Witness(values, old, new, found)
        if len(self.first) < self.wanted:
            self.first.append(witness)
        self.by_label.setdefault(witness.label, (self.count, witness))
        self.count += 1
        nan = {path for name, v in values.items() for path in _nan_paths(name, v.py)}
        self.nan_in_all = nan if self.nan_in_all is None else self.nan_in_all & nan
        self.nan_in_any |= nan
        self.nan_everywhere &= bool(nan)
        if not any(_contains(v.py, _is_fraction) for v in values.values()):
            self.fraction_everywhere = False

    @property
    def complete(self) -> bool:
        """Tell whether later combinations can change neither witnesses nor notes.

        Once as many labels as wanted witnesses are found, the shown witnesses are
        fixed, because a label found later has a later, less simple witness.
        """
        notes_decided = not self.nan_everywhere and not self.fraction_everywhere
        return len(self.by_label) >= self.wanted and notes_decided

    def shown(self) -> tuple[Witness, ...]:
        """Return the simplest witness of each label, then the next simplest ones."""
        firsts = [witness for _, witness in sorted(self.by_label.values(), key=_index)]
        shown = firsts[: self.wanted]
        for witness in self.first:
            if len(shown) == self.wanted:
                break
            if all(witness is not other for other in shown):
                shown.append(witness)
        return tuple(shown)

    def notes(self) -> list[str]:
        """Return the `only if` notes; valid once every combination was checked."""
        notes = []
        if self.count and self.nan_everywhere:
            names = sorted(self.nan_in_all or self.nan_in_any)
            if self.nan_in_all:
                verb = "is" if len(names) == 1 else "are"
                notes.append(f"only if {' and '.join(names)} {verb} NaN")
            else:
                notes.append(f"only if {' or '.join(names)} is NaN")
        if self.count and self.fraction_everywhere:
            notes.append("only for fractions")
        return notes


def _index(item: tuple[int, Witness]) -> int:
    return item[0]


def outcome_text(outcome: Outcome) -> str:
    """Return the outcome as the replay prints it: `True`, `False` or `ERROR(...)`."""
    if isinstance(outcome, Ok):
        return str(outcome.value)
    return f"ERROR({outcome.type_name})"


def assignments(values: Mapping[str, Value]) -> str:
    """Return the witness as `age=18, banned=False`."""
    return ", ".join(f"{name}={value.replay}" for name, value in values.items())


def shown_assignments(values: Mapping[str, Value]) -> str:
    """Return the witness as the text output shows it (SPEC.md 6.2).

    With more than 12 names, those with the most common value go together, and at
    most 12 are named.
    """
    if len(values) <= SHOWN_NAMES:
        return assignments(values)
    common, count = Counter(value.replay for value in values.values()).most_common(1)[0]
    others = {name: value for name, value in values.items() if value.replay != common}
    if len(others) > SHOWN_NAMES:
        named = dict(list(others.items())[:SHOWN_NAMES])
        return f"{assignments(named)}, ... and {len(values) - SHOWN_NAMES} more"
    together = (
        f"{count} more name is {common}"
        if count == 1
        else f"{count} more names are {common}"
    )
    if not others:
        return f"{count} names are {common}"
    return f"{assignments(others)}, and {together}"


def replay_command(old: str, new: str, values: Mapping[str, Value]) -> str:
    """Return the `python3 -c` command that shows the difference, quoted for POSIX."""
    return "python3 -c " + shlex.quote(replay_program(old, new, values))


def replay_program(old: str, new: str, values: Mapping[str, Value]) -> str:
    """Return a program that prints the outcome of each condition on the witness."""
    defined = [FALSE_CLASS] if holds_false_object(values) else []
    taken = REPLAY_NAMES | {"F"} if defined else REPLAY_NAMES
    assigned, old_text = evaluation(old, values, taken)
    _, new_text = evaluation(new, values, taken)
    printed = [f"print(r(lambda: {text}))" for text in (old_text, new_text)]
    return "\n".join([_PRELUDE, *defined, *assigned, *printed])


def holds_false_object(values: Mapping[str, Value]) -> bool:
    """Tell whether a value is or contains an object that counts as false."""
    return any(_holds_false(value.py) for value in values.values())


def _holds_false(value: object) -> bool:
    if isinstance(value, FalseObject):
        return True
    if isinstance(value, SimpleNamespace):
        return any(_holds_false(child) for child in vars(value).values())
    if isinstance(value, dict):
        return any(_holds_false(child) for child in value.values())
    return False


def evaluation(
    condition: str, values: Mapping[str, Value], taken: frozenset[str]
) -> tuple[list[str], str]:
    """Return lines that assign the witness, and an expression for the condition.

    `taken` are names the surrounding program needs. If the witness has one of
    them, its values become parameters of a lambda instead of assignments.
    """
    if taken.isdisjoint(values):
        assigned = [f"{name} = {value.replay}" for name, value in values.items()]
        return assigned, _bracketed(condition)
    parameters = ", ".join(f"{name}={value.replay}" for name, value in values.items())
    return [], f"(lambda {parameters}: {_bracketed(condition)})()"


def _bracketed(condition: str) -> str:
    if "\n" in condition or "\r" in condition or "#" in condition:
        # A comment or a line break must not swallow the closing bracket.
        return f"(\n{condition}\n)"
    return f"({condition.strip()})"
