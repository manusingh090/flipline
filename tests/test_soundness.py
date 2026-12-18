"""Property (e): the value model misses no behaviour (SPEC.md section 12).

For one root name and the uses a random condition makes of it, take a value the
oracle made up and record what each use does with it: a truth value or an error.
Some candidate must behave the same way wherever two conditions could notice.

This is asked through `check`, with pairs built so that a candidate of that
behaviour is the only thing that can tell them apart. `SAME` therefore means no
candidate has it, although the value shows that real Python does. With S for
"every use that does not raise gives this value's answer", the pairs are:

- S alone:          `S`               against `S and False`
- S, then an error: `S and e and False`  against `S and False`
- S, two errors:    both evaluated in one order against the other order, which
                    differs only when they raise different types

Any two conditions made of these uses that disagree on the value end in one of
those three ways, so passing all of them rules out a wrong `SAME` caused by it.
"""

import itertools
import random
from collections.abc import Iterator

import oracle
import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_fuzz import searching
from test_fuzz_grammar import conditions, vocabularies

BUDGET = 20_000
VALUES_PER_ROOT = 12


def probes(uses: list[str], outcomes: list[oracle.Outcome]) -> Iterator[tuple]:
    settled = ["True"]
    raising = []
    for use, outcome in zip(uses, outcomes, strict=True):
        if outcome.error:
            raising.append((use, outcome.error))
        else:
            settled.append(f"({use})" if outcome.value else f"not ({use})")
    agreed = " and ".join(settled[1:] or settled)
    yield agreed, f"{agreed} and False"
    for use, _ in raising:
        yield f"{agreed} and ({use}) and False", f"{agreed} and False"
    for (one, first), (two, second) in itertools.combinations(raising, 2):
        if first != second:
            yield (
                f"{agreed} and (({one}) and False or ({two})) and False",
                f"{agreed} and (({two}) and False or ({one})) and False",
            )


def behaviours(text: str) -> Iterator[tuple[str, object, list, list]]:
    """Each root of the condition with values that its uses can tell apart."""
    pair = oracle.Pair(text, "True")
    rng = random.Random(text)
    for root, uses in pair.uses.items():
        seen: dict[tuple[oracle.Outcome, ...], object] = {}
        for value in oracle.distinct_values(pair.variables[root], rng):
            outcomes = [oracle.run(code, {root: value}) for code in uses.values()]
            seen.setdefault(tuple(outcomes), value)
        chosen = rng.sample(list(seen.items()), min(VALUES_PER_ROOT, len(seen)))
        for outcomes, value in chosen:
            yield root, value, list(uses), list(outcomes)


def assert_sound(text: str) -> int:
    """Check every probe for a condition; returns how many were decided."""
    from flipline.compare import check

    decided = 0
    for root, value, uses, outcomes in behaviours(text):
        for old, new in probes(uses, outcomes):
            verdict = check(old, new, budget=BUDGET)
            decided += verdict.kind == "DIFFERENT"
            if verdict.kind != "DIFFERENT":
                assert verdict.kind == "UNKNOWN", (
                    f"{verdict.kind}, but {root}={value!r} gives "
                    f"{oracle.real_outcome(old, {root: value})} for {old!r} and "
                    f"{oracle.real_outcome(new, {root: value})} for {new!r}"
                )
                assert "over budget" in verdict.reason
    return decided


@searching(300)
@given(st.data())
def test_candidates_cover_every_behaviour(data: st.DataObject) -> None:
    assert_sound(data.draw(conditions(data.draw(vocabularies())), label="condition"))


@pytest.mark.parametrize(
    "text",
    [
        "x in ()",
        "x in (None,)",
        "x in (None, 1) and x in (1,)",
        "x in (True, 'a') or x in ('a',)",
        "x in (True,) or not x",
        "x in (None, '') or x or x > 0.5",
        "data and data['n'] and 0.5 > data",
        "len(x) == 0 and x not in {''}",
        "x and x in {1}",
        "len(x) == 2 and x in {1}",
        "len(x)",
        "len(x) > 2.5",
        "len(x) == True",
        *(f"len(x) == 3 and x == {char * 3!r}" for char in "abx 0"),
        "x == 1 and x is not True",
        "x['a'] and x",
        "-1e999 < x < " + "1" + "0" * 400,
    ],
)
def test_candidates_cover_rare_uses(text: str) -> None:
    """Uses a short random run can miss, written down so that it never does."""
    assert_sound(text)


def test_the_search_reaches_decisions() -> None:
    assert assert_sound("x is not None and 0 < x < 1 and user.age in (1, 2)") >= 10


@searching(300)
@given(st.data())
def test_probes_tell_the_value_apart(data: st.DataObject) -> None:
    """Needs no Flipline: real Python must disagree on every pair that is asked."""
    text = data.draw(conditions(data.draw(vocabularies())))
    for root, value, uses, outcomes in behaviours(text):
        for old, new in probes(uses, outcomes):
            before = oracle.real_outcome(old, {root: value})
            assert before != oracle.real_outcome(new, {root: value}), (old, new)


@pytest.mark.slow
@pytest.mark.parametrize("shard", range(4))
def test_candidates_cover_every_behaviour_at_length(shard: int) -> None:
    @searching(2_500, shard)
    @given(st.data())
    def search(data: st.DataObject) -> None:
        assert_sound(data.draw(conditions(data.draw(vocabularies()))))

    search()
