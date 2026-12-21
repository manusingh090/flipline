"""Random searches for a wrong answer (SPEC.md section 12).

The oracle judges every verdict with real `eval`. Flipline is reached only
through its public entry points, and is imported inside the tests so that a
missing or broken module fails them instead of stopping collection.
"""

import ast
import io
import json
import random
import re
import shlex
import subprocess
import sys
import warnings
from collections import Counter
from collections.abc import Callable
from unittest import mock

import oracle
import pytest
from hypothesis import HealthCheck, given, seed, settings
from hypothesis import strategies as st
from test_fuzz_grammar import (
    CONSTRUCTS,
    LITERAL_FORMS,
    conditions,
    constructs,
    literal_conditions,
    pairs,
    supported_conditions,
    vocabularies,
)
from test_fuzz_reports import (
    FOUND,
    HOLDS_FOR_NUMBERS,
    LABELS,
    MAX_TRIED,
    ONLY_FRACTIONS,
    check_report,
    check_tried,
)

# Small enough that a pair with no mismatch is searched in milliseconds.
BUDGET = 3_000
NORMAL_EXAMPLES = 500
LITERAL_EXAMPLES = 200
SLOW_SHARDS = 16
SLOW_EXAMPLES_PER_SHARD = 7_500
VALUES_PER_CONDITION = 20
# What section 8 lists for concrete mode, between operands of any type.
CONCRETE = (
    *("a < b", "a == b", "not b >= a", "a != b < x", "a", "not x"),
    *("a + b > x", "a - 1 < b", "a * 2 == b", "a / b > 1", "a // b", "a % b != 0"),
    *("x ** 2 > a", "-a < b", "a in b", "a not in (b, x)", "'a' in x", "x in [a, 1]"),
    *("a is b", "a is not None", "(a if x else b) == 1", "0 < a in (1, 2)"),
    *("x[0] == a", "x['a']", "x.a > b", "len(x) > 1", "0 < x < 1", "x in {1, 2}"),
    *("1 < 'a'", "[] in {1}", "not (0, None)", "{'a': [1]} == {'a': [1]}", "{[]}"),
    "a in {}",
    *("x < 2 ** 64", "a < float('inf')", "x < 1 < 0", "2 < 1 < b"),
    *("b == float('nan')", "a in [float('nan')]", "x <= float('inf') - 1"),
    *("bool(a)", "not bool(x and b)", "a == 1 / 0", "x in [1 / 0]", "1 % 0 < a"),
    *("0 < a < 1 // 0", "x.a == {[]}", "a == (1, 1 << -1)", "len(x) != 10.0 ** 400"),
    *("b if a else x", "x.a if x else not b", "a < b <= x", "0 <= a < len(x)"),
    *("a < 1 < 'a'", "a is not None < b"),
)
# SPEC.md section 3 reads `{}` and `set()` as set literals with no elements.
EMPTY_SETS = [
    ("x in {}", "x in ()"),
    ("x not in set()", "True"),
    ("x in set()", "x in {1} and False"),
    ("x in {} or x", "x"),
    ("len(s) in set()", "False"),
    ("user.name in {} or user.age > 1", "user.age > 1"),
    ("x in {} and x.a", "False"),
]
# Only a set tells these apart: it can't be hashed for `{}`, but a set looks it up
# as a frozenset (SPEC.md 4.4).
SET_WITNESSES = [
    ("x in {}", "x in set()"),
    ("x in {} or x", "x in {1} and False or x"),  # `set()` and `{0}`
    ("len(x) == 30 and x in {}", "len(x) == 30 and x in {1}"),  # 30 elements
    ("set or x in {}", "set or x in {1} and False"),  # `set` is a name too
]
ANSWERED = ("SAME", "DIFFERENT", "MAYBE")
SAID = (
    *(f"label {label}" for label in LABELS),
    *("only if NaN", ONLY_FRACTIONS, "holds for numbers", FOUND),
)
# Where real values are tried, some pairs must show a difference and some not.
TRIED_KINDS = ("tried values DIFFERENT", "tried values MAYBE")
# `SAME` pairs that stand-in objects were checked on, with and without the note.
ODD = ("SAME, odd note", "SAME, no odd note")


def searching(examples: int, shard: int | None = None) -> Callable:
    """Fixed examples for the normal run; another fixed set for each shard.

    Fixed only up to the constants that Hypothesis also draws from every local
    module already imported (here Flipline's), so the examples change with what
    earlier tests imported. The minimums in `assert_covered` need a margin.
    """
    chosen = settings(
        max_examples=examples,
        derandomize=shard is None,
        database=None,
        deadline=None,
        suppress_health_check=list(HealthCheck),
    )
    return chosen if shard is None else lambda test: seed(shard)(chosen(test))


def same_outcome(real: oracle.Outcome, reported: object) -> bool:
    """Compare with flipline's `Ok` or `Err` without importing either."""
    if real.error is None:
        return getattr(reported, "value", None) is real.value
    return getattr(reported, "type_name", None) == real.error


def judge(old: str, new: str, max_witnesses: int = 1):
    """Ask Flipline about a pair and hold its verdict against real Python."""
    from flipline.compare import check

    verdict = check(old, new, budget=BUDGET, max_witnesses=max_witnesses)
    unknown = oracle.unknown_parts(old, new)
    conflicting = oracle.conflicts(old, new)
    if not oracle.Pair(old, new).variables:
        # Only literal operands (3.1): one combination, evaluated exactly.
        assert verdict.kind in ("SAME", "DIFFERENT"), f"{verdict.kind} without names"
        assert verdict.cases_checked == 1, verdict.cases_checked  # empty product
        assert not verdict.assumptions, verdict.assumptions
    if verdict.kind != "DIFFERENT" or not unknown:
        assert FOUND not in verdict.notes, f"{verdict.kind}, {unknown}: {FOUND!r}"
    if verdict.kind != "SAME":
        assert oracle.ODD_NOTE not in verdict.notes, verdict.kind
    noted = HOLDS_FOR_NUMBERS in verdict.notes
    if verdict.kind == "SAME":
        due = oracle.orders_a_name(old, new)
        assert due is None or noted == due, f"note on numbers: {noted}, due: {due}"
    else:
        assert not noted, f"{verdict.kind} with the note {HOLDS_FOR_NUMBERS!r}"
    if verdict.kind == "UNSUPPORTED" or conflicting:
        assert conflicting, f"UNSUPPORTED without cause: {verdict.reason}"
        assert verdict.kind == "UNSUPPORTED", f"{verdict.kind} despite {conflicting}"
        assert verdict.reason
        assert verdict.witness is None
        assert verdict.cases_checked is None
    elif verdict.kind == "SAME":
        if verdict.cases_checked is None:
            # SPEC.md 5.3: over the budget, one condition on both sides is `SAME`
            # without a count. Under a larger budget it is still over this one.
            assert oracle.same_condition(old, new), "SAME without checking any case"
            wider = check(old, new, budget=MAX_TRIED)
            assert wider.kind == "SAME", wider.kind
            assert wider.cases_checked is None or wider.cases_checked > BUDGET, wider
        else:
            assert verdict.cases_checked > 0
        assert bool(verdict.assumptions) or not unknown
        assert mirrored(verdict) == oracle.mirrored_parts(old, new), verdict
        found = oracle.find_disagreement(old, new)
        assert found is None, f"SAME, but real Python disagrees: {found}"
        check_odd(old, new, verdict)
    elif verdict.kind == "DIFFERENT":
        for witness in verdict.witnesses:
            check_witness(old, new, witness)
        if unknown:  # only real values can show it (SPEC.md 5.4)
            check_tried(old, new, verdict, max_witnesses)
        else:
            check_report(old, new, verdict, max_witnesses, BUDGET)
    elif verdict.kind == "MAYBE":
        assert unknown, "MAYBE although nothing in the pair is unknown"
        assert mirrored(verdict) <= oracle.mirrored_parts(old, new), verdict
        check_report(old, new, verdict, max_witnesses, BUDGET)
    else:
        assert verdict.kind == "UNKNOWN", f"{verdict.kind}: {verdict.reason}"
        assert "over budget" in verdict.reason
    return verdict


def check_odd(old: str, new: str, verdict) -> bool | None:
    """SPEC.md 5.4: the note on objects with their own == or truth value.

    Checked with stand-ins made here, each kind in every form the spec leaves
    open. Without the note, no kind may differ in all its forms; with it, one form
    of one kind must differ. None where it is left open.
    """
    noted = oracle.ODD_NOTE in verdict.notes
    leaves = oracle.odd_leaves(old, new)
    if leaves is None:
        if old.strip() == new.strip() or oracle.mixed_names(old, new):
            assert not noted, "the note, though nothing is tried"
        return None
    if oracle.odd_tries_count(leaves) > oracle.MAX_ODD_TRIES:
        return None  # Flipline may not try them all
    found = {
        kind: [oracle.odd_difference(old, new, leaves, form) for form in forms]
        for kind, forms in oracle.STAND_INS.items()
    }
    if noted:
        assert any(any(each) for each in found.values()), (
            "the note, but no stand-in differs"
        )
    else:
        always = sorted(kind for kind, each in found.items() if all(each))
        assert not always, f"no note, but these always differ: {always}"
    return noted


def mirrored(verdict) -> set[str]:
    """The assumptions of section 3.1 for parts written both ways.

    Whether a verdict that is `MAYBE` depends on such a part is left open, so it
    may leave one out, but it may not print one that does not exist.
    """
    return {
        re.sub("^assumes ", "", assumption)
        for assumption in verdict.assumptions
        if " gives the same answer as " in assumption
    }


def check_witness(old: str, new: str, witness) -> None:
    """Both the value and the replay text must show what was reported."""
    stored = {name: value.py for name, value in witness.values.items()}
    replayed = {
        name: oracle.rebuild(value.replay) for name, value in witness.values.items()
    }
    for values in (stored, replayed):
        before = oracle.real_outcome(old, values)
        after = oracle.real_outcome(new, values)
        assert before != after, f"the witness shows no difference: {values}"
        assert same_outcome(before, witness.old), (before, witness.old, values)
        assert same_outcome(after, witness.new), (after, witness.new, values)


def has_nan(verdict) -> bool:
    return verdict.witness is not None and any(
        "nan" in value.replay for value in verdict.witness.values.values()
    )


def judge_many(counts: Counter[str], examples: int, shard: int | None = None) -> None:
    """Properties (a) and (b) on many pairs, counting what was covered.

    Half of the pairs ask for one witness, the others for a few or for all.
    """

    @searching(examples, shard)
    @given(pairs())
    def search(pair: tuple[str, str]) -> None:
        most = random.Random("".join(pair)).choice((1, 1, 3, 20))
        verdict = judge(*pair, max_witnesses=most)
        if verdict.kind == "UNSUPPORTED":
            counts["UNSUPPORTED"] += 1
            return
        names = {"pairs", *constructs(*pair)}
        if not oracle.Pair(*pair).variables:
            names.add("literals only")
        if has_nan(verdict):
            names.add("NaN")
        said = {f"label {witness.label}" for witness in verdict.witnesses}
        said |= {re.sub("if .* NaN", "if NaN", note) for note in verdict.notes}
        if HOLDS_FOR_NUMBERS in verdict.notes:
            said.add("holds for numbers")
        if FOUND in verdict.notes:
            counts["witnesses tried"] += len(verdict.witnesses)
        if verdict.kind == "SAME" and oracle.odd_leaves(*pair):
            odd = oracle.ODD_NOTE in verdict.notes
            counts[ODD[0] if odd else ODD[1]] += 1
        counts.update(said & set(SAID))
        for name in names:
            counts[name] += 1
            counts[f"{name} {verdict.kind}"] += 1

    search()


def table(counts: Counter[str]) -> str:
    """Pairs per construct, their share of all pairs, and the verdicts they got."""
    kinds = (*ANSWERED, "UNKNOWN")
    head = f"{'construct':<20}{'pairs':>9}{'share':>8}"
    lines = [head + "".join(f"{k:>11}" for k in kinds)]
    for name in (*CONSTRUCTS, "literals only", "NaN", "pairs"):
        cells = "".join(f"{counts[f'{name} {kind}']:>11}" for kind in kinds)
        share = f"{counts[name] / max(counts['pairs'], 1):>8.1%}"
        lines.append(f"{name:<20}{counts[name]:>9}{share}{cells}")
    extra = ("witnesses tried", *ODD)
    lines += [f"{name:<30}{counts[name]:>9}" for name in (*SAID, *extra)]
    lines.append(f"also {counts['UNSUPPORTED']} pairs expected to be UNSUPPORTED")
    return "\n".join(lines)


def assert_covered(counts: Counter[str], each: int) -> None:
    """A search that never reached an answer would prove nothing."""
    answered = sum(counts[f"pairs {kind}"] for kind in ANSWERED)
    assert answered >= 0.8 * counts["pairs"], table(counts)
    assert counts["NaN"] >= max(1, each // 5), table(counts)
    assert counts["UNSUPPORTED"] >= max(1, each // 5), table(counts)
    for name in (*SAID, "literals only SAME", "literals only DIFFERENT", *ODD):
        assert counts[name] >= max(1, each // 5), f"{name}\n{table(counts)}"
    for name in (*CONSTRUCTS, *(f"pairs {kind}" for kind in ANSWERED), *TRIED_KINDS):
        assert counts[name] >= each, f"{name}\n{table(counts)}"


def test_verdicts_hold_in_real_python() -> None:
    counts: Counter[str] = Counter()
    judge_many(counts, NORMAL_EXAMPLES)
    assert_covered(counts, each=3)


@pytest.mark.slow
@pytest.mark.parametrize("shard", range(SLOW_SHARDS))
def test_verdicts_hold_in_real_python_at_length(
    shard: int, capsys: pytest.CaptureFixture[str]
) -> None:
    counts: Counter[str] = Counter()
    try:
        judge_many(counts, SLOW_EXAMPLES_PER_SHARD, shard)
    finally:
        with capsys.disabled():
            print(f"\nshard {shard + 1} of {SLOW_SHARDS}\n{table(counts)}")
    assert counts["pairs"] >= 0.9 * SLOW_EXAMPLES_PER_SHARD  # 108,000 in all
    assert_covered(counts, each=100)


@searching(NORMAL_EXAMPLES)
@given(st.data())
def test_reported_outcomes_are_pythons_own(data: st.DataObject) -> None:
    """Property (c), seen from outside: up to 20 evaluated inputs per condition.

    Against its own negation every input that does not raise is a witness, and
    against `True` every input that raises is one.
    """
    text = data.draw(supported_conditions(data.draw(vocabularies())), label="condition")
    judge(text, f"not ({text})", max_witnesses=20)
    judge(text, "True", max_witnesses=20)


def evaluated(
    text: str, values: dict[str, object], answers: dict[str, object], concrete: bool
) -> object:
    """Flipline's own evaluation of one condition: an `Ok` or an `Err`."""
    from flipline.evaluate import evaluate_concrete, evaluate_model
    from flipline.parse import parse_pair

    evaluate = evaluate_concrete if concrete else evaluate_model
    return evaluate(parse_pair(text, "True").old, values, answers)


@searching(NORMAL_EXAMPLES)
@given(st.data())
def test_model_mode_agrees_with_eval(data: st.DataObject) -> None:
    """Property (c), directly. Unknown parts take a given answer on both sides."""
    text = data.draw(supported_conditions(data.draw(vocabularies())), label="condition")
    pair = oracle.Pair(text, "True")
    rng = random.Random(text)
    choices = {
        name: oracle.distinct_values(variable, rng)
        for name, variable in pair.variables.items()
    }
    for _ in range(VALUES_PER_CONDITION):
        chosen = {name: rng.choice(options) for name, options in choices.items()}
        answers = {key: chosen[name] for key, name in pair.unknowns.items()}
        roots = {name: chosen[name] for name in pair.uses}
        real = oracle.run(pair.old, chosen)
        reported = evaluated(text, roots, answers, concrete=False)
        assert same_outcome(real, reported), (real, reported, roots, answers)


@searching(NORMAL_EXAMPLES)
@given(st.sampled_from(CONCRETE), st.sampled_from(CONCRETE), st.booleans())
def test_concrete_mode_agrees_with_eval(left: str, right: str, both: bool) -> None:
    """Property (c) for `blame`, where opaque parts are evaluated for real."""
    text = f"{left} {'and' if both else 'or'} {right}"
    if oracle.conflicts(text, "True"):
        return  # blame stops at what section 3.2 rejects, as check does
    rng = random.Random(text)
    for _ in range(VALUES_PER_CONDITION):
        values = {
            name: rng.choice(oracle.plain_values(oracle.Variable(), rng))
            for name in ("a", "b", "x")
        }
        real = oracle.real_outcome(text, values)
        reported = evaluated(text, values, {}, concrete=True)
        assert same_outcome(real, reported), (real, reported, values)


@pytest.mark.parametrize(("old", "new"), EMPTY_SETS + SET_WITNESSES)
def test_empty_sets_are_judged_by_python(old: str, new: str) -> None:
    judge(old, new, max_witnesses=3)


@pytest.mark.parametrize(("old", "new"), LITERAL_FORMS)
def test_numbers_written_out_and_literal_steps_are_judged_by_python(
    old: str, new: str
) -> None:
    judge(old, new, max_witnesses=3)


# SPEC.md 3: `bool(<operand>)` as a yes/no stands for the operand, unless `bool` is
# a variable in the pair, and a comparison with a literal operand that always raises
# is evaluated: Python evaluates the operands before it, then raises.
BOOL_AND_RAISING = [
    ("bool(x)", "not not x"),
    ("x in {[]}", "False"),  # building the set raises TypeError
    ("x == 1 / 0", "False"),
    ("not bool(x.a)", "not x.a"),
    ("bool(bool(x)) and bool(x or y)", "x and (x or y)"),
    ("bool(x) == True", "x"),  # compared, `bool(x)` is an unknown call
    ("bool or bool(x)", "bool or x"),  # `bool` is a variable
    ("bool or x", "x"),
    ("x.a == 1 / 0", "1 / 0 == x.a"),  # `x.a` is evaluated first, and may raise
    ("0 < x < 1 / 0", "0 < x and x < 1 % 0"),
    ("len(x) == 1 / 0", "x == 1 / 0"),
    ("x == 1 / 0", "x == 1 << -1"),  # ZeroDivisionError against ValueError
    ("[1, 2] == 1 / 0", "False"),
    ("x == [1 / 0, 9 ** 9 ** 9]", "x == 1 % 0"),  # raises before it gets too large
    ("x == ('a' * 999999, 1 / 0)", "x != 1 / 0"),
    ("x == [9 ** 9 ** 9, 1 / 0]", "False"),  # too large, so opaque
    ("x == ('a' * 999999, 'b' * 2, 1 / 0)", "False"),  # over 1,000,000 made
    ("x + 1 == 1 / 0", "False"),  # no values for `x + 1`
    ("x < 1 / 0 < y + 1", "x < 1 / 0"),  # nor after it
    ("1 / 0 == x", "False"),  # `x` is never evaluated, but has candidates
    ("1 / 0 < a < b", "1 / 0 < a"),
    ("1 / 0 == f(x)", "False"),  # an unknown call all the same
    ("x or 1 / 0", "x or False"),  # no comparison
]


@pytest.mark.parametrize(("old", "new"), BOOL_AND_RAISING)
def test_bool_calls_and_raising_literals_are_judged_by_python(
    old: str, new: str
) -> None:
    judge(old, new, max_witnesses=3)


@pytest.mark.parametrize(
    ("old", "new", "kind", "label"),
    [
        ("bool(x)", "not not x", "SAME", None),
        ("x in {[]}", "False", "DIFFERENT", "crash"),
        ("x == 1 / 0", "False", "DIFFERENT", "crash"),
        ("bool(x) == True", "x", "MAYBE", None),
        ("x == [9 ** 9 ** 9, 1 / 0]", "False", "MAYBE", None),
        ("1 / 0 == x", "False", "DIFFERENT", "crash"),
        ("1 / 0 == f(x)", "False", "MAYBE", None),
        ("1 / 0 == x + 1", "False", "MAYBE", None),
    ],
)
def test_bool_calls_and_raising_literals_give_these_verdicts(
    old: str, new: str, kind: str, label: str | None
) -> None:
    verdict = judge(old, new)
    assert verdict.kind == kind, verdict
    if label:
        assert verdict.witness.label == label, verdict


# SPEC.md 3: `b if a else c` where a yes/no is asked is a condition on its three
# parts, and a chain with a step outside the rules is its steps joined with `and`
# if every middle operand is a reference, a literal or `len()` of a reference.
IF_EXPRESSIONS_AND_CHAINS = [
    ("x if x else y", "x or y", "SAME"),
    ("0 <= i < len(a)", "0 <= i and i < len(a)", "SAME"),
    ("a < b < c", "a < b and b < c", "SAME"),
    ("c > b > a", "a < b < c", "SAME"),  # mirrored steps
    ("a if (b if c else d) else e", "a if (c and b or not c and d) else e", "SAME"),
    ("x if y else z", "y and x or z", "DIFFERENT"),
    ("x.a if x else y", "x.a", "DIFFERENT"),  # `x.a` raises where `x` is false
    ("(x.a if x else y) if 1 < 'a' else z", "z", "DIFFERENT"),  # raises first
    ("0 < x in (1, 2)", "x == 1", "DIFFERENT"),
    ("x < 1 < 'a'", "x < 1 and False", "DIFFERENT"),  # `1 < 'a'` raises
    ("a < b < c", "a < b and b <= c", "DIFFERENT"),  # by trying values (5.4)
    ("a < f(x) < c", "a < f(x) and f(x) < c", "MAYBE"),  # one opaque part
]


@pytest.mark.parametrize(("old", "new", "kind"), IF_EXPRESSIONS_AND_CHAINS)
def test_if_expressions_and_chains_are_judged_by_python(
    old: str, new: str, kind: str
) -> None:
    assert judge(old, new, max_witnesses=3).kind == kind


# SPEC.md 5.4: before `MAYBE`, real values are tried, with stand-in functions.
# Rows 18, 28, 30 and 94 of section 12 say what they show. The others can only
# stay what they were: only errors differ, or nothing is tried.
TRIED = [
    ("x + y > 10", "x > 10", "DIFFERENT"),
    ("s < 'b'", "s <= 'a'", "DIFFERENT"),
    ("x in 'abc'", "x == 'a'", "DIFFERENT"),
    ("x < True", "x == 1", "DIFFERENT"),
    ("x < None", "x == 1", "MAYBE"),  # it raises for every value
    ("a < b or True", "True", "SAME"),  # an opaque part never raises (3.1)
    ("s < 'b' or s >= 'b'", "True", "MAYBE"),
    ("x + y > 10", "y + x > 10", "MAYBE"),  # both raise, or both answer alike
    ("abs(x) < y", "y > 2", "MAYBE"),  # a built-in gets no stand-in function
    ("f(x) < y", "y > 2", "MAYBE"),  # the call is on one side only
    ("f(x) < y", "f(x) < y and y > 2", "DIFFERENT"),  # `f` returning 0, `y=1`
    ("x is SENTINEL", "x == SENTINEL", "MAYBE"),  # `is` without a singleton
]


@pytest.mark.parametrize(("old", "new", "kind"), TRIED)
def test_real_values_are_tried_before_maybe(old: str, new: str, kind: str) -> None:
    assert judge(old, new, max_witnesses=3).kind == kind


# Found with the seed of slow shard 1: over the budget, 20 witnesses were asked for
# and the first 3,000 combinations held none labelled missing key/attribute, which
# one further on, `x=N()`, would be. SPEC.md 5.3 allows that.
CUT_BY_THE_BUDGET = (
    (
        "not (len(self.user['y']) == self.user['x'] < 1.5"
        " and len(self.user['y']) >= 6) and self.user['x'] or 6 < len(tags) <= 1 / 0"
    ),
    (
        "(-1 <= 2 <= bool(len(tags)) and (x.a if x else y))"
        " and bool(bool(bool(bool(60 * 60 < self.user['x']))))"
    ),
)


def test_a_report_cut_by_the_budget_may_miss_a_label() -> None:
    assert judge(*CUT_BY_THE_BUDGET, max_witnesses=20).cases_checked == BUDGET


# Like parts 11 and 5 of the slow run: over the budget, and one condition on both
# sides once `bool()` and the chains are read by SPEC.md section 3.
TWICE = (
    "not (not (bool(data['a'].b > 9007199254740992 or (x < 1 < 'a' if x is not None"
    " else a < b)) or bool(bool(data['a'].b) is False)) and x + y > 10)"
)
STEPS = "x.a < y['k'] < -1.5 is None and data['b'] > 2"
SAME_OVER_THE_BUDGET = [
    (TWICE, TWICE),
    (
        f"({STEPS}) and z.c in (1, 2) or w.d < 0.5",
        f"bool(bool(bool({STEPS}) and z.c in (1, 2)) or w.d < 0.5)",
    ),
]


@pytest.mark.parametrize(("old", "new"), SAME_OVER_THE_BUDGET)
def test_one_condition_on_both_sides_is_same_over_the_budget(
    old: str, new: str
) -> None:
    assert judge(old, new).cases_checked is None


# Pairs equal for every input. SPEC.md 5.4: only those that order a name against
# a number say that `SAME` was not checked for complex, Decimal or Fraction.
NUMBER_NOTES = [
    ("x > 1", "1 < x", True),
    ("user.age >= 18", "18 <= user.age", True),
    ("d['n'] < 2 ** 3", "8 > d['n']", True),
    ("0 < x < float('inf')", "x > 0 and x < float('inf')", True),
    ("x < 1 < 0", "x < 1 and False", True),  # `x < 1` runs before the false step
    ("len(x) > 1", "1 < len(x)", False),  # a length, not a name
    ("x == 1", "1 == x", False),
    ("a and b", "b and a", False),
    ("x + 1 > 3", "x + 1 > 3", False),  # an opaque part
    ("2 < 1 < x", "False", False),  # Python never compares `x`
    ("0 < x in (1, 2)", "0 < x and x in (1, 2)", True),  # a chain read as its steps
    ("x > 1 if y else z", "y and x > 1 or not y and z", True),
    ("a < b < c", "b > a and c > b", False),  # only opaque steps
]


def cli(*args: str) -> tuple[int, str]:
    """`flipline` run in this process: its exit code and standard output."""
    from flipline.cli import main

    out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    with mock.patch.object(sys, "stdout", out):
        code = main(list(args))
        out.flush()
    return code, out.buffer.getvalue().decode("utf-8")  # type: ignore[attr-defined]


@pytest.mark.parametrize(("old", "new", "due"), NUMBER_NOTES)
def test_the_note_on_numbers_is_printed_and_in_json(
    old: str, new: str, due: bool
) -> None:
    assert oracle.orders_a_name(old, new) is due
    assert judge(old, new).kind == "SAME"
    code, printed = cli("check", "--", old, new)
    assert code == 0, printed
    lines = [line.strip() for line in printed.splitlines()]
    assert (f"note: {HOLDS_FOR_NUMBERS}" in lines) is due, printed
    code, printed = cli("check", "--json", "--", old, new)
    assert code == 0, printed
    assert (HOLDS_FOR_NUMBERS in json.loads(printed)["notes"]) is due, printed


# Whether a stand-in from SPEC.md 5.4 tells the two apart, reasoned in Python.
ODD_NOTES = [
    ("x != 1", "not x == 1", True),  # `!=` true as well as `==`
    ("a and b", "b and a", True),  # `a` without a truth value, `b` false
    ("x == 1 and y", "y and x == 1", True),
    ("x == 1", "1 == x", False),  # Python asks `x` either way
    ("u.a > 1", "1 < u.a", False),
    ("x > 1 and x", "x > 1 and x", False),  # the same text: nothing is tried
]


@pytest.mark.parametrize(("old", "new", "due"), ODD_NOTES)
def test_the_note_on_odd_objects(old: str, new: str, due: bool) -> None:
    from flipline.compare import check

    verdict = check(old, new, budget=BUDGET)
    assert verdict.kind == "SAME"
    assert (oracle.ODD_NOTE in verdict.notes) is due, verdict.notes
    assert bool(check_odd(old, new, verdict)) is due
    code, printed = cli("check", "--json", "--", old, new)
    assert code == 0, printed
    assert (oracle.ODD_NOTE in json.loads(printed)["notes"]) is due, printed


@pytest.mark.parametrize("due", [True, False])
def test_identical_conditions_over_budget_keep_the_note_on_numbers(due: bool) -> None:
    """Over the budget, a pair of the same condition is `SAME` with no cases checked."""
    from flipline.compare import check

    text = " and ".join(f"a{n}" for n in range(25)) + (" and x > 1" if due else "")
    assert oracle.orders_a_name(text, text) is due
    verdict = check(text, text)
    assert verdict.kind == "SAME", verdict
    assert verdict.cases_checked is None, verdict.cases_checked
    assert (HOLDS_FOR_NUMBERS in verdict.notes) is due, verdict.notes
    code, printed = cli("check", "--json", "--", text, text)
    shown = json.loads(printed)
    assert (code, shown["verdict"], shown["cases_checked"]) == (0, "SAME", None)
    assert (HOLDS_FOR_NUMBERS in shown["notes"]) is due, printed


@searching(LITERAL_EXAMPLES)
@given(literal_conditions(), st.sampled_from(("True", "False", "x", "not x")))
def test_literal_operands_are_pythons_own(text: str, other: str) -> None:
    """SPEC.md 3.1: an operand made only of literals has the value Python gives,
    errors included, in both modes; and a pair of them is never `MAYBE`."""
    real = oracle.real_outcome(text, {})
    for concrete in (False, True):
        reported = evaluated(text, {}, {}, concrete)
        assert same_outcome(real, reported), (real, reported, concrete)
    judge(text, other, max_witnesses=3)
    judge(f"x and ({text})", f"({text}) and x")


# --- replays (6.3) -----------------------------------------------------------

REPLAYED = [
    ("x.a and x", "x.a"),
    ("x.user.a and x.user", "x.user.a"),
    (
        "x is not None and not x and x.a and (x.b or True)",
        "x is not None and not x and x.a",
    ),
    ("x.a and x", "x.a and not x.b"),
    ("self.user.age > 18", "self.user.age >= 18"),
    ("data['a'] and data['b']", "data['b'] and data['a']"),
    ("x < 5", "not x >= 5"),
    ("x > 18", "x >= 18"),
    *SET_WITNESSES,
    ("bool or x", "x"),  # `bool` is bound by lambda parameters, as `set` is
    ("x.a == 1 / 0", "1 / 0 == x.a"),
    ("x == 1 << -1", "x == 10.0 ** 400"),
]
# Only the last name True with every other one False tells these apart. The text
# line shortens a witness of more than 12 names (SPEC.md 6.2); `--json` and the
# replay hold them all, so every name is checked there.
MANY_NAMES = [f"x{i}" for i in range(40)]
MANY = (" or ".join(MANY_NAMES), " or ".join(MANY_NAMES[:-1]))
DEFINES_F = re.compile(r"\bF = type\(")


def check_json(old: str, new: str) -> dict:
    """`flipline check --json` with a few witnesses, run in this process."""
    code, printed = cli("check", "--json", "--witnesses", "3", "--", old, new)
    assert code == 1, printed
    return json.loads(printed)


def printed_line(text: str, values: dict[str, object]) -> str:
    """The outcome a replay prints: `True`, `False` or `ERROR(<TypeName>)`.

    A result that is not a bool is converted with `bool()` (SPEC.md 5.1).
    """
    outcome = oracle.real_outcome(text, values)
    return f"ERROR({outcome.error})" if outcome.error else str(outcome.value)


def check_replay(old: str, new: str, shown: dict) -> None:
    """A replay is `python3 -c '<program>'`; it is run here with this Python,
    because `python3` may not be a working command on every machine."""
    command = shown["replay"]
    words = shlex.split(command)
    assert command.startswith("python3 -c '"), command
    assert words[:2] == ["python3", "-c"] and len(words) == 3, command
    program = words[2]
    values = {name: oracle.rebuild(text) for name, text in shown["witness"].items()}
    uses_f = any("F(" in text for text in shown["witness"].values())
    assert bool(DEFINES_F.search(program)) == uses_f, f"F defined wrongly: {program}"
    ran = subprocess.run(
        [sys.executable, "-I", "-c", program],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert ran.returncode == 0, ran.stderr
    lines = ran.stdout.splitlines()
    assert len(lines) == 2, ran.stdout
    assert lines == [printed_line(old, values), printed_line(new, values)], program
    assert lines[0] != lines[1], f"the replay shows no difference: {lines}"


@pytest.mark.parametrize(("old", "new"), REPLAYED)
def test_replays_run_with_python3_c(old: str, new: str) -> None:
    report = check_json(old, new)
    assert report["witnesses"]
    for shown in report["witnesses"]:
        check_replay(old, new, shown)


def test_a_witness_of_many_names_keeps_every_name() -> None:
    """The report checks, the JSON and the replay see every name."""
    verdict = judge(*MANY, max_witnesses=3)
    assert verdict.kind == "DIFFERENT"
    assert set(verdict.witness.values) == set(MANY_NAMES)
    (shown,) = check_json(*MANY)["witnesses"]
    expected = dict.fromkeys(MANY_NAMES, "False") | {MANY_NAMES[-1]: "True"}
    assert shown["witness"] == expected
    check_replay(*MANY, shown)


HEADER = (
    "import types\nN = types.SimpleNamespace\n"
    "def r(f):\n    try:\n        return bool(f())\n"
    "    except Exception as e:\n        return f'ERROR({type(e).__name__})'\n"
)
FALSE_CLASS = 'F = type("F", (N,), {"__bool__": lambda s: False})\n'


def made_replay(old: str, new: str, witness: dict[str, str], header: str) -> dict:
    assigned = "".join(f"{name} = {text}\n" for name, text in witness.items())
    tail = f"print(r(lambda: {old}))\nprint(r(lambda: {new}))\n"
    command = f"python3 -c {shlex.quote(header + assigned + tail)}"
    return {"replay": command, "witness": witness}


@pytest.mark.parametrize(
    ("old", "new", "witness", "header", "error"),
    [
        ("x.a and x", "x.a", {"x": "F(a=True)"}, HEADER + FALSE_CLASS, None),
        ("x > 18", "x >= 18", {"x": "18"}, HEADER, None),
        ("x.a and x", "x.a", {"x": "F(a=True)"}, HEADER, "F defined"),
        ("x > 18", "x >= 18", {"x": "18"}, HEADER + FALSE_CLASS, "F defined"),
        ("x > 18", "x >= 18", {"x": "19"}, HEADER, "no difference"),
        # Prints the value itself, `F(a=True)`, instead of the outcome `False`.
        (
            "x.a and x",
            "x.a",
            {"x": "F(a=True)"},
            HEADER.replace("bool(f())", "f()") + FALSE_CLASS,
            r"print\(r\(",
        ),
    ],
)
def test_a_wrong_replay_is_caught(
    old: str, new: str, witness: dict[str, str], header: str, error: str | None
) -> None:
    """Replays written by hand as section 6.3 describes them, right and wrong."""
    shown = made_replay(old, new, witness, header)
    if error is None:
        check_replay(old, new, shown)
    else:
        with pytest.raises(AssertionError, match=error):
            check_replay(old, new, shown)


@pytest.mark.parametrize(("bound", "error"), [(True, None), (False, "not callable")])
def test_a_variable_called_set_is_bound_by_lambda_parameters(
    bound: bool, error: str | None
) -> None:
    """Assigned in turn, `set = False` would come before `x = set()` (NOTES.md)."""
    old, new = SET_WITNESSES[-1]
    witness = {"set": "False", "x": "set()"}
    shown = made_replay(old, new, witness, HEADER)
    if bound:
        params = ", ".join(f"{name}={text}" for name, text in witness.items())
        body = f"(print(r(lambda: {old})), print(r(lambda: {new})))"
        program = f"{HEADER}(lambda {params}: {body})()\n"
        shown["replay"] = f"python3 -c {shlex.quote(program)}"
    if error is None:
        check_replay(old, new, shown)
    else:
        with pytest.raises(AssertionError, match=error):
            check_replay(old, new, shown)


# --- property (d): nothing typed by a user may crash the parser ---------------

TOKENS = (
    *("x", "y.a", "d['k']", "len(x)", "f(x)", "1", "2.5", "'s'", "None", "True"),
    *("and", "or", "not", "in", "is", "if", "else", "for", "lambda", "await"),
    *("<", "<=", "==", "!=", ">", "+", "-", "*", "**", "/", "%", "@", "~", "|"),
    *("(", ")", "[", "]", "{", "}", ",", ":", ":=", "=", ".", "...", ";", "\\"),
    *("yield", "f'{x}'", "b'x'", "1j", "0x", "1_0", "'", '"""', "#", "\n", "\t"),
)
RANDOM_TEXT = st.one_of(
    st.text(),
    st.binary().map(lambda raw: raw.decode("utf-8", "surrogateescape")),
    st.binary().map(lambda raw: raw.decode("latin-1")),
)
TOKEN_SOUP = st.lists(st.sampled_from(TOKENS), min_size=1, max_size=9).map(" ".join)


def run_check(old: str, new: str) -> tuple[int, str]:
    """Run `flipline check` in this process, with streams as strict as real ones."""
    from flipline.cli import main

    out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    err = io.TextIOWrapper(io.BytesIO(), "utf-8", errors="backslashreplace")
    with mock.patch.object(sys, "stdout", out), mock.patch.object(sys, "stderr", err):
        code = main(["check", "--budget", str(BUDGET), "--", old, new])
        out.flush()
        err.flush()
    printed = out.buffer.getvalue() + err.buffer.getvalue()  # type: ignore[attr-defined]
    return code, printed.decode("utf-8")


def is_valid_python(text: str) -> bool:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            ast.parse(text, mode="eval")
        except (SyntaxError, ValueError):
            return False
    return True


def assert_clean(old: str, new: str) -> int:
    code, printed = run_check(old, new)
    assert code in (0, 1, 2, 3, 4, 64), printed
    assert "Traceback" not in printed
    return code


@searching(NORMAL_EXAMPLES)
@given(RANDOM_TEXT)
def test_random_text_never_crashes(text: str) -> None:
    assert_clean(text, "x")
    assert_clean("x", text)


@searching(2 * NORMAL_EXAMPLES)
@given(TOKEN_SOUP)
def test_only_invalid_python_is_an_input_error(text: str) -> None:
    text = text.strip()
    assert (assert_clean(text, "x") == 64) == (not is_valid_python(text))


@searching(NORMAL_EXAMPLES)
@given(st.data())
def test_damaged_conditions_never_crash(data: st.DataObject) -> None:
    text = data.draw(conditions(data.draw(vocabularies())))
    start, end = sorted(data.draw(st.tuples(*[st.integers(0, len(text))] * 2)))
    assert_clean(text[:start] + text[end:], text)
