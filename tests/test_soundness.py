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

The candidate lists are also looked at directly, without `check`, as section 12
asks. This is the only place that calls `flipline.values`, and only as the thing
under test: what each use does is always decided by `eval`.
"""

import itertools
import random
from collections.abc import Iterator
from types import SimpleNamespace

import oracle
import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_fuzz import judge, searching
from test_fuzz_grammar import conditions, supported_conditions, vocabularies

BUDGET = 20_000
VALUES_PER_ROOT = 12
FALSE_COPIES = 8


class FalseObject(SimpleNamespace):
    """An object with attributes that counts as false, which section 12 (e) asks for."""

    def __bool__(self) -> bool:
        return False


def turned_false(value: object) -> list[object]:
    """The value with each choice of its objects, at any depth, counting as false."""
    if isinstance(value, dict):
        keys = list(value)
        children = itertools.product(*(turned_false(value[key]) for key in keys))
        return [dict(zip(keys, chosen, strict=True)) for chosen in children]
    if not isinstance(value, SimpleNamespace):
        return [value]
    names = list(vars(value))
    found: list[object] = []
    for chosen in itertools.product(*(turned_false(vars(value)[n]) for n in names)):
        items = dict(zip(names, chosen, strict=True))
        found += [SimpleNamespace(**items), FalseObject(**items)]
    return found


def drawn(variable: oracle.Variable, rng: random.Random) -> list[object]:
    """The oracle's made-up values, and some copies with objects that count as false."""
    values = oracle.distinct_values(variable, rng)
    for value in list(values):
        copies = turned_false(value)[1:]
        values += rng.sample(copies, min(FALSE_COPIES, len(copies)))
    return values


def candidates(text: str) -> dict[str, list[object]]:
    """Flipline's own candidate values for each root name of a condition."""
    from flipline.parse import Reference, parse_pair
    from flipline.values import values_for

    references = parse_pair(text, "True").references
    return {
        root: [value.py for value in values_for(Reference(root), references)]
        for root in sorted({reference.root for reference in references})
    }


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
        for value in drawn(pair.variables[root], rng):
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


def acts_like(value: list[oracle.Outcome], candidate: list[oracle.Outcome]) -> bool:
    """Whether the candidate gives every truth value that the value gives."""
    return all(
        wanted.error or wanted == got
        for wanted, got in zip(value, candidate, strict=True)
    )


def assert_no_value_is_missed(text: str) -> None:
    """Each value the oracle made up must act like the candidates do.

    A condition stops at its first error, so a pair of conditions can notice at
    most two errors of one value, and two of the same type look the same. So the
    value needs a candidate with the same truth values and each single error, and
    one with each two errors of different types.
    """
    found = candidates(text)
    pair = oracle.Pair(text, "True")
    rng = random.Random(text)
    assert set(found) == set(pair.uses)
    for root, uses in pair.uses.items():

        def outcomes(value: object, root=root, uses=uses) -> tuple[oracle.Outcome, ...]:
            return tuple(oracle.run(use, {root: value}) for use in uses.values())

        covered = {outcomes(value) for value in found[root]}
        made_up = drawn(pair.variables[root], rng)
        for behaviour, value in {outcomes(value): value for value in made_up}.items():
            alike = [other for other in covered if acts_like(behaviour, other)]
            errors = [i for i, outcome in enumerate(behaviour) if outcome.error]
            needed = [(i,) for i in errors] or [()]
            needed += [
                (i, j)
                for i, j in itertools.combinations(errors, 2)
                if behaviour[i] != behaviour[j]
            ]
            for places in needed:
                assert any(
                    all(behaviour[i] == other[i] for i in places) for other in alike
                ), (
                    f"no candidate acts like {root}={value!r}: "
                    f"{dict(zip(uses, behaviour, strict=True))}"
                )


@searching(500)
@given(st.data())
def test_no_value_is_missed_by_the_candidates(data: st.DataObject) -> None:
    text = data.draw(supported_conditions(data.draw(vocabularies())), label="condition")
    assert_no_value_is_missed(text)


@searching(300)
@given(st.data())
def test_candidates_cover_every_behaviour(data: st.DataObject) -> None:
    assert_sound(
        data.draw(supported_conditions(data.draw(vocabularies())), label="condition")
    )


@pytest.mark.parametrize(
    "text",
    [
        "x in ()",
        "x in (None,)",
        "x in (None, 1) and x in (1,)",
        "x in (True, 'a') or x in ('a',)",
        "x in (True,) or not x",
        "x in (None, '') or x or x > 0.5",
        "len(x) == 0 and x not in {''}",
        "x and x in {1}",
        "len(x) == 2 and x in {1}",
        "len(x)",
        "len(x) > 2.5",
        "len(x) == True",
        *(f"len(x) == 3 and x == {char * 3!r}" for char in "abx 0"),
        "x == 1 and x is not True",
        "x['a'] and x",
        "x.a and x",
        "x is not None and not x and x.a and (x.b or True)",
        "not user.profile and user.profile.age > 18",
        "data['a'].b and data['a'] and data",
        "-1e999 < x < " + "1" + "0" * 400,
    ],
)
def test_candidates_cover_rare_uses(text: str) -> None:
    """Uses a short random run can miss, written down so that it never does."""
    assert_sound(text)
    assert_no_value_is_missed(text)


GUARDED = "x in (None, '') or x"
EMPTY = "len(x) == 0 and x not in {''}"


@pytest.mark.parametrize(
    ("old", "new", "value"),
    [
        ("x in (None, 1)", "x in (1,)", None),
        ("x in ()", "True", 1),
        ("x in (True,) or not x", "True", 5),
        ("x and x in {1}", "x and x == 1", [0]),
        ("len(x) == 2 and x in {1}", "len(x) == 2 and x in (1,)", [0, 0]),
        ("len(x)", "len(x) and False", "a"),
        (f"{GUARDED} or x > 0.5", GUARDED, []),
        (EMPTY, f"{EMPTY} and False", ()),
        ("len(x) == 3 and x == 'aaa'", "len(x) == 3", "bbb"),
        ("len(x)", "len(x) < -1", "a"),
        ("x.a and x", "x.a", FalseObject(a=True)),
        ("not x.a and x.a.b", "False", SimpleNamespace(a=FalseObject(b=True))),
    ],
)
def test_pairs_that_the_values_once_missed(old: str, new: str, value: object) -> None:
    """Each pair differs on the value, so `SAME` would be wrong."""
    values = {"x": value}
    assert oracle.real_outcome(old, values) != oracle.real_outcome(new, values)
    assert judge(old, new).kind == "DIFFERENT"


@pytest.mark.parametrize(
    ("old", "new", "name", "value"),
    [
        (
            "data and data['n'] and 0.5 > data",
            "data and data['n'] and False",
            "data",
            {"n": 1},
        ),
        (
            "x and (0.5 > x and False or x['n']) and False",
            "x and (x['n'] and False or 0.5 > x) and False",
            "x",
            {"k": 0},
        ),
    ],
)
def test_numbers_compared_with_keyed_values_are_unsupported(
    old: str, new: str, name: str, value: object
) -> None:
    """Section 3.2 rejects these, which the candidates once had to cover."""
    from flipline.compare import check

    values = {name: value}
    assert oracle.real_outcome(old, values) != oracle.real_outcome(new, values)
    verdict = check(old, new, budget=BUDGET)
    assert verdict.kind == "UNSUPPORTED"
    assert name in verdict.reason


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("abs(obj) in (None,)", "False"),
        ("abs(x) not in {True} and abs(y)", "abs(x) not in {True} or abs(y)"),
    ],
)
def test_calls_get_the_extra_candidates_too(old: str, new: str) -> None:
    """Section 4.9 counts for unknown calls, or these would be a wrong `SAME`."""
    assert oracle.find_disagreement(old, new) is not None
    assert judge(old, new).kind == "MAYBE"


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
        assert_sound(data.draw(supported_conditions(data.draw(vocabularies()))))

    search()
