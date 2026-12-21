"""`check`: do two conditions always agree? (SPEC.md sections 4 and 5)."""

import ast
from collections.abc import Mapping
from dataclasses import replace
from itertools import islice
from typing import Final, Literal

from flipline import search
from flipline.enumerate import cases, count_cases
from flipline.errors import Undecided, Unsupported
from flipline.evaluate import evaluate_model
from flipline.odd import ODD_NOTE, odd_objects_differ
from flipline.parse import Pair, Reference, Unknown, normalised_text, parse_pair
from flipline.values import count_values, values_for, values_for_uses
from flipline.values.objects import wide_paths
from flipline.verdicts import Value, Verdict, Witness
from flipline.witness import Findings, assignments

# How many of the simplest cases are tried when a pair is over budget (SPEC.md 5.3).
SHORT_SEARCH: Final = 20_000
# Building a list of 24,337 values takes about half a second.
LONGEST_LIST: Final = 50_000


NUMBER_NOTE: Final = (
    "holds for int, float and bool, not checked for complex, Decimal or Fraction"
)


def check(old: str, new: str, budget: int = 200_000, max_witnesses: int = 1) -> Verdict:
    """Compare two conditions on every case of the value model.

    Raises `InputError` for input that isn't a condition; unsupported syntax and
    undecided pairs come back as verdicts.
    """
    try:
        pair = parse_pair(old, new)
    except Unsupported as error:
        return Verdict("UNSUPPORTED", None, (), str(error))
    try:
        return _check_pair(pair, budget, max_witnesses)
    except Undecided as error:
        return Verdict("UNKNOWN", None, (), error.reason)


def _check_pair(pair: Pair, budget: int, max_witnesses: int) -> Verdict:
    roots = list(dict.fromkeys(reference.root for reference in pair.references))
    unknowns = {
        key: values_for_uses(unknown.uses) for key, unknown in pair.unknowns.items()
    }
    sizes = [count_values(Reference(root), pair.references) for root in roots]
    lengths = [*sizes, *(len(values) for values in unknowns.values())]
    total = count_cases(lengths)
    over_budget = Verdict("UNKNOWN", None, (), f"over budget ({total} cases)")
    limit = None
    if total > budget:
        # Both sides give the same answer for every input, whatever it is. Only here,
        # so that the real-file tests still run the evaluator on every condition.
        if ast.dump(pair.old.tree) == ast.dump(pair.new.tree):
            assumptions = _assumptions(pair, roots)
            return Verdict("SAME", None, assumptions, None, notes=_same_notes(pair))
        limit = min(SHORT_SEARCH, budget)
        if max(lengths) > min(LONGEST_LIST, budget):
            return over_budget
    lists = {root: values_for(Reference(root), pair.references) for root in roots}
    lists.update(unknowns)

    checked, findings = _search(pair, lists, max_witnesses, limit)
    assumptions = _assumptions(pair, roots)
    if not findings.count:
        if limit is not None:
            return over_budget
        return Verdict(
            "SAME",
            None,
            assumptions,
            None,
            cases_checked=checked,
            notes=_same_notes(pair),
        )
    shown = tuple(_as_written(pair, witness) for witness in findings.shown())
    notes: list[str] = []
    # The notes speak about every disagreeing case, which a short search never sees.
    if limit is None:
        notes = findings.notes()
        if pair.unknowns:
            notes += _whole_number_notes(pair, lists)
    # No replay can run the real call or opaque part, so the difference is unproven,
    # unless real values show one (SPEC.md 5.4).
    kind: Literal["DIFFERENT", "MAYBE"] = "MAYBE" if pair.unknowns else "DIFFERENT"
    if kind == "MAYBE":
        found = search.differences(pair, max_witnesses, budget)
        if found is not None:
            tried, real, stand_ins = found
            witnesses = real.shown()
            note = (search.FOUND_NOTE, *([stand_ins] if stand_ins else []))
            return Verdict("DIFFERENT", witnesses[0], (), None, witnesses, tried, note)
    return Verdict(kind, shown[0], assumptions, None, shown, checked, tuple(notes))


def _same_notes(pair: Pair) -> tuple[str, ...]:
    # Ordering is where complex numbers raise and Decimal("NaN") differs from
    # float NaN; equality and truth agree for them (SPEC.md 5.4, 13).
    ordered = any(
        use.kind == "order" and not use.with_len
        for uses in pair.references.values()
        for use in uses
    )
    notes = [NUMBER_NOTE] if ordered else []
    # The same text can't answer differently, however odd the objects.
    if ast.dump(pair.old.tree) != ast.dump(pair.new.tree) and odd_objects_differ(pair):
        notes.append(ODD_NOTE)
    return tuple(notes)


def _as_written(pair: Pair, witness: Witness) -> Witness:
    """Name each unknown call or opaque part by its text as first written."""
    values = {
        pair.unknowns[name].text if name in pair.unknowns else name: value
        for name, value in witness.values.items()
    }
    return replace(witness, values=values)


def _search(
    pair: Pair, lists: Mapping[str, list[Value]], wanted: int, limit: int | None = None
) -> tuple[int, Findings]:
    """Evaluate both conditions on each case, simplest first, until nothing can change.

    Only the first `limit` cases are tried when it is given. Returns the number of
    cases checked and what was found.
    """
    names = sorted(lists)
    findings = Findings(pair, wanted)
    checked = 0
    for combination in islice(cases([lists[name] for name in names]), limit):
        checked += 1
        values = dict(zip(names, [value.py for value in combination]))
        old = evaluate_model(pair.old, values, values)
        new = evaluate_model(pair.new, values, values)
        if old != new:
            chosen = dict(zip(names, combination))
            findings.add({name: chosen[name] for name in lists}, old, new)
            if findings.complete:
                break
    return checked, findings


def _assumptions(pair: Pair, roots: list[str]) -> tuple[str, ...]:
    spellings = _spellings(pair)
    found = []
    for key, unknown in pair.unknowns.items():
        found.append(_assumption(unknown))
        written = spellings.get(key, set())
        if key in written:
            # `a < b` and `b > a` share one answer, which a class whose `__lt__`
            # and `__gt__` disagree can break (SPEC.md 3.1).
            found += [
                f"assumes {other} gives the same answer as {key}"
                for other in sorted(written - {key})
            ]
    for root in roots:
        for path, count, keys in wide_paths(Reference(root), pair.references):
            if keys:
                found.append(
                    f"assumes {path} has all its {count} keys, none of them,"
                    " or all but one"
                )
            else:
                found.append(
                    f"assumes {path} lacks at most one of its {count} attributes"
                )
    return tuple(found)


def _spellings(pair: Pair) -> dict[str, set[str]]:
    """Return how each unknown is written in the pair, by its normalised key."""
    found: dict[str, set[str]] = {}
    for condition in (pair.old, pair.new):
        for node, key in condition.unknown_nodes.items():
            found.setdefault(key, set()).add(normalised_text(condition.source, node))
    return found


def _assumption(unknown: Unknown) -> str:
    if all(use.kind == "truth" for use in unknown.uses):
        return f"assumes {unknown.text} gives a fixed yes/no without error"
    return f"assumes {unknown.text} gives a fixed value without error"


def _whole_number_notes(pair: Pair, lists: Mapping[str, list[Value]]) -> list[str]:
    """Check again with whole numbers only, for each call compared only with ints."""
    notes = []
    for key, unknown in pair.unknowns.items():
        if not _compared_only_with_ints(unknown):
            continue
        whole = [value for value in lists[key] if type(value.py) is int]
        _, findings = _search(pair, {**lists, key: whole}, 1)
        condition = f"if {unknown.text} returns whole numbers"
        if not findings.count:
            notes.append(f"SAME {condition}")
        else:
            notes.append(
                f"DIFFERENT {condition}: {assignments(findings.shown()[0].values)}"
            )
    return notes


def _compared_only_with_ints(unknown: Unknown) -> bool:
    return all(
        use.kind in ("order", "equality")
        and use.literals
        and all(type(literal) is int for literal in use.literals)
        for use in unknown.uses
    )
