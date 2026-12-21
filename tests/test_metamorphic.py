"""Metamorphic tests: relations between verdicts that hold for any pair.

No expected verdict is needed. A seeded generator makes condition pairs, and each
test asks `check` about a pair and about a changed form of it:

- symmetry: `check(a, b)` and `check(b, a)` give the same verdict, and a witness
  found by enumeration is the same input with the two outcomes swapped;
- self: `check(a, a)` and `check(a, "(" + a + ")")` are `SAME`;
- renaming every variable the same way keeps the verdict;
- neutral parts: `a and True`, `True and a`, `a or False` and `not not a` in place
  of `a` keep the verdict;
- budget: a larger budget never turns `DIFFERENT` into something else, nor `SAME`
  into `DIFFERENT`.

Conditions come from the generator of `test_judge_fuzz.py`, with unknown calls,
opaque parts, stepped chains and `if`-expressions of `test_fuzz_grammar.py` mixed in.
"""

import ast
import functools
import random
import time
from collections.abc import Callable
from types import CodeType
from typing import Any

import pytest
from test_fuzz_grammar import IF_EXPRESSIONS, OPAQUE, STEPPED
from test_fuzz_reports import FOUND
from test_judge_fuzz import (
    compiled,
    condition,
    describe,
    from_replay,
    mutate,
    parses,
    shown,
)

from flipline.compare import check

SEED = 20261221
PAIRS = 2_000
SLOW_PAIRS = 20_000
# Every relation holds for any one budget. A small one keeps pairs over it quick,
# since over the budget as many combinations are tried as it allows (5.3).
BUDGET = 500
SMALL_BUDGET = 60
# Pairs with an unknown call or opaque part; their MAYBE tries values and is slow.
EXTRA_SHARE = 0.15

EXTRAS = (
    *OPAQUE,
    *STEPPED,
    *IF_EXPRESSIONS,
    "is_valid(x)",
    "obj.count() > 3",
    "bool(x)",
    "True",
    "False",
)
# Names with a meaning of their own in section 3; a renaming leaves them alone.
KEPT = frozenset({"len", "bool", "float", "set"})
NEUTRAL: tuple[Callable[[str], str], ...] = (
    lambda a: f"({a}) and True",
    lambda a: f"True and ({a})",
    lambda a: f"({a}) or False",
    lambda a: f"not not ({a})",
)


def make_pair(rng: random.Random) -> tuple[str, str]:
    names = [
        (name, rng.choice(["plain", "plain", "len", "attr", "key"]))
        for name in rng.choice([["x"], ["x"], ["x", "y"]])
    ]
    old = condition(rng, names)
    if rng.random() < EXTRA_SHARE:
        old = f"({old}) {rng.choice(['and', 'or'])} ({rng.choice(EXTRAS)})"
    new = mutate(rng, old)
    if new is None or new == old or not parses(new):
        new = condition(rng, names)
        if rng.random() < EXTRA_SHARE:
            new = f"({new}) {rng.choice(['and', 'or'])} ({rng.choice(EXTRAS)})"
    return old, new


@functools.cache
def pairs(count: int) -> tuple[tuple[str, str], ...]:
    rng = random.Random(SEED)
    return tuple(make_pair(rng) for _ in range(count))


@functools.cache
def ask(old: str, new: str, budget: int = BUDGET) -> Any:
    return check(old, new, budget=budget)


def run(code: CodeType, names: dict[str, object]) -> str:
    """What plain Python gives: `True`, `False` or the exception type name."""
    allowed = {"len": len, "bool": bool, "float": float, "set": set}
    try:
        return str(bool(eval(code, {"__builtins__": allowed}, names)))
    except Exception as error:  # noqa: BLE001 - any error is a valid outcome
        return type(error).__name__


def found_by_trying(verdict: Any) -> bool:
    return verdict.kind == "DIFFERENT" and FOUND in verdict.notes


def same_without_cases(verdict: Any) -> bool:
    """SPEC.md 5.3: over the budget, one condition on both sides is `SAME` unchecked."""
    return verdict.kind == "SAME" and verdict.cases_checked is None


def over_budget(verdict: Any) -> bool:
    return verdict.kind == "UNKNOWN" and "over budget" in (verdict.reason or "")


def tried_values_differ(one: Any, other: Any) -> bool:
    """`MAYBE` against a `DIFFERENT` found by trying values (SPEC.md 5.4).

    The values tried start with the literals of the two conditions and stop after
    at most 4,000 combinations, ordered by the sum of their places. The spec fixes
    neither the order of those literals nor how ties among combinations go, so a
    changed form of a pair may try other combinations before the limit.
    """
    kinds = {one.kind, other.kind}
    return kinds == {"MAYBE", "DIFFERENT"} and (
        found_by_trying(one) or found_by_trying(other)
    )


def replays(old: str, new: str, verdict: Any) -> str | None:
    """None if every witness gives in plain Python the outcomes `check` shows."""
    codes = compiled(old), compiled(new)
    for witness in verdict.witnesses:
        scope = {
            name: from_replay(value.replay) for name, value in witness.values.items()
        }
        expected = shown(witness.old), shown(witness.new)
        answers = run(codes[0], scope), run(codes[1], scope)
        if answers != expected or expected[0] == expected[1]:
            return f"{describe(scope)}: shown {expected}, Python gives {answers}"
    return None


def witness_texts(verdict: Any) -> list[tuple[dict[str, str], str, str]]:
    return [
        (
            {name: value.replay for name, value in witness.values.items()},
            shown(witness.old),
            shown(witness.new),
        )
        for witness in verdict.witnesses
    ]


def renamed(text: str, mapping: dict[str, str]) -> str:
    tree = ast.parse(text, mode="eval")
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in mapping:
            node.id = mapping[node.id]
    return ast.unparse(tree)


def renaming(rng: random.Random, old: str, new: str) -> dict[str, str]:
    used = sorted(
        {
            node.id
            for text in (old, new)
            for node in ast.walk(ast.parse(text, mode="eval"))
            if isinstance(node, ast.Name)
        }
    )
    fresh = [f"{rng.choice('pqrvw')}{index}_n" for index in range(len(used))]
    # Shuffled so that the sorted order of the names changes too.
    rng.shuffle(fresh)
    return {name: fresh[index] for index, name in enumerate(used) if name not in KEPT}


def kinds(one: Any, other: Any) -> str:
    return f"{one.kind} ({one.reason or ', '.join(one.notes)}) and {other.kind} " + (
        f"({other.reason or ', '.join(other.notes)})"
    )


def report(name: str, bad: list[str], count: int, started: float, skipped: int) -> None:
    seconds = time.perf_counter() - started
    print(f"\n{name}: {count} pairs, {skipped} left out, {seconds:.1f} s")
    assert not bad, f"{len(bad)} failures:\n" + "\n".join(bad[:10])


def symmetry(count: int) -> None:
    bad: list[str] = []
    skipped = 0
    started = time.perf_counter()
    for old, new in pairs(count):
        forward, backward = ask(old, new), ask(new, old)
        if forward.kind != backward.kind:
            if tried_values_differ(forward, backward):
                skipped += 1
                continue
            bad.append(f"{old!r} / {new!r}: {kinds(forward, backward)}")
            continue
        if forward.kind != "DIFFERENT":
            continue
        for one, two, verdict in ((old, new, forward), (new, old, backward)):
            found = replays(one, two, verdict)
            if found is not None:
                bad.append(f"{one!r} / {two!r}: {found}")
        if found_by_trying(forward) or found_by_trying(backward):
            continue
        # Enumeration follows the order of 6.1, which depends only on the candidate
        # lists, and those come from the uses in both conditions together.
        swapped = [(values, b, a) for values, a, b in witness_texts(backward)]
        if witness_texts(forward) != swapped:
            bad.append(
                f"{old!r} / {new!r}: witnesses {witness_texts(forward)} "
                f"and, swapped back, {swapped}"
            )
    report("symmetry", bad, count, started, skipped)


def self_agreement(count: int) -> None:
    bad: list[str] = []
    skipped = 0
    started = time.perf_counter()
    conditions = sorted({old for old, _ in pairs(count)})
    for index, text in enumerate(conditions):
        # Every other condition gets brackets, which keep its tree (5.3 "same").
        other = f"({text})" if index % 2 else text
        verdict = ask(text, other)
        if verdict.kind == "UNSUPPORTED" or (
            verdict.kind == "UNKNOWN" and not over_budget(verdict)
        ):
            # Section 3.2 and 4.5 reject the condition itself, on both sides.
            skipped += 1
            continue
        if verdict.kind != "SAME":
            bad.append(f"{text!r} / {other!r}: {kinds(verdict, verdict)}")
    report("self", bad, len(conditions), started, skipped)


def renaming_keeps(count: int) -> None:
    rng = random.Random(SEED + 1)
    bad: list[str] = []
    skipped = 0
    started = time.perf_counter()
    for old, new in pairs(count):
        mapping = renaming(rng, old, new)
        before = ask(old, new)
        after = ask(renamed(old, mapping), renamed(new, mapping))
        if before.kind == after.kind:
            continue
        # Over the budget only the first combinations are tried, and ties in 6.1
        # are broken in sorted name order, which a renaming changes.
        if (
            tried_values_differ(before, after)
            or over_budget(before)
            or over_budget(after)
        ):
            skipped += 1
            continue
        bad.append(f"{old!r} / {new!r} renamed by {mapping}: {kinds(before, after)}")
    report("renaming", bad, count, started, skipped)


def neutral_parts_keep(count: int) -> None:
    bad: list[str] = []
    skipped = 0
    started = time.perf_counter()
    for index, (old, new) in enumerate(pairs(count)):
        wrap = NEUTRAL[index % len(NEUTRAL)]
        wrapped = (wrap(old), new) if index % 8 < 4 else (old, wrap(new))
        before, after = ask(old, new), ask(*wrapped)
        if before.kind == after.kind:
            continue
        # A wrapped side is never the same tree as the other side, so the rule for
        # one condition on both sides over the budget (5.3) can come or go.
        if same_without_cases(before) or same_without_cases(after):
            skipped += 1
            continue
        if tried_values_differ(before, after):
            skipped += 1
            continue
        bad.append(f"{old!r} / {new!r} as {wrapped!r}: {kinds(before, after)}")
    report("neutral parts", bad, count, started, skipped)


def budget_keeps(count: int) -> None:
    bad: list[str] = []
    started = time.perf_counter()
    for old, new in pairs(count):
        small, large = ask(old, new, SMALL_BUDGET), ask(old, new)
        if small.kind == "DIFFERENT" and large.kind != "DIFFERENT":
            bad.append(f"{old!r} / {new!r}: {kinds(small, large)}")
        if small.kind == "SAME" and large.kind == "DIFFERENT":
            bad.append(f"{old!r} / {new!r}: {kinds(small, large)}")
    report("budget", bad, count, started, 0)


RELATIONS = {
    "symmetry": symmetry,
    "self": self_agreement,
    "renaming": renaming_keeps,
    "neutral": neutral_parts_keep,
    "budget": budget_keeps,
}


@pytest.mark.parametrize("relation", sorted(RELATIONS))
def test_relation(relation: str, capsys: pytest.CaptureFixture[str]) -> None:
    with capsys.disabled():
        RELATIONS[relation](PAIRS)


@pytest.mark.slow
@pytest.mark.parametrize("relation", sorted(RELATIONS))
def test_relation_slow(relation: str, capsys: pytest.CaptureFixture[str]) -> None:
    with capsys.disabled():
        RELATIONS[relation](SLOW_PAIRS)
