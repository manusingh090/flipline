"""A random test in the style of the judges' own probe.

It imports only `check` from flipline, and nothing from the other test modules, so
it stands on its own. A fixed seed makes random condition pairs and small changes
of them, then:

- every `SAME` without an assumption is tried in plain Python on a fixed list of
  values, which includes values `check` never builds itself (a list or a set where
  a number is expected, objects that count as false, 10**30, -0.0). Both sides
  must give the same result, or raise the same exception type.
- every witness of a `DIFFERENT` is built from its replay text and run in plain
  Python, which must give the answers `check` shows.
"""

import ast
import itertools
import math
import random
import time
import warnings
from types import CodeType, SimpleNamespace
from typing import Any

import pytest

from flipline.compare import check

SEED = 20261219
PAIRS = 14000
WANTED = 200
TWO_NAME_SAMPLE = 400


class FalseObject(SimpleNamespace):
    """An object with attributes that counts as false, as `F(...)` in a replay."""

    def __bool__(self) -> bool:
        return False


# Complex numbers, Decimal and Fraction stay out: SPEC 5.4 notes that a SAME
# verdict for a name ordered against a number holds for int, float and bool, and is
# not checked for complex, Decimal or Fraction.
SCALARS: list[object] = [
    None,
    True,
    False,
    0,
    1,
    2,
    3,
    4,
    5,
    6,
    -1,
    -2,
    0.0,
    -0.0,
    0.5,
    1.5,
    2.5,
    3.0,
    4.5,
    5.5,
    math.nan,
    math.inf,
    -math.inf,
    2**53 + 1,
    10**30,
    "",
    "a",
    "b",
    "ab",
    "abc",
    [],
    [1],
    [1, 2],
    [1, 2, 3],
    (),
    (1,),
    {},
    set(),
    {1},
    object(),
]
LEAVES: list[object] = [None, 0, 1, 3, 5, math.nan, "", "a", [], True, False]
OBJECTS: list[object] = [
    SimpleNamespace(),
    FalseObject(),
    {"b": 1},
    *(SimpleNamespace(a=leaf) for leaf in LEAVES),
    *(FalseObject(a=leaf) for leaf in LEAVES),
    *({"a": leaf} for leaf in LEAVES),
]
VALUES = SCALARS + OBJECTS

NUMBERS = ["0", "1", "3", "5", "2.5", "-1"]
CONSTANTS = ["None", "True", "False"]
LITERALS = [*NUMBERS, *CONSTANTS, '"a"', '""', '"ab"', "1.0", "1e999"]
COLLECTIONS = ["(1, 3)", "[0, None]", "{1, 2}", '("a", "")', "(True,)", "{}", '{"a"}']
ORDER = ["<", "<=", ">", ">="]
EQUAL = ["==", "!="]


def plain_atom(rng: random.Random, ref: str, others: list[str]) -> str:
    roll = rng.random()
    if roll < 0.12:
        return ref
    if roll < 0.45:
        return f"{ref} {rng.choice(ORDER + EQUAL)} {rng.choice(NUMBERS)}"
    if roll < 0.55:
        return f"{ref} {rng.choice(['is', 'is not'])} {rng.choice(CONSTANTS)}"
    if roll < 0.65:
        return f"{ref} {rng.choice(EQUAL)} {rng.choice(LITERALS)}"
    if roll < 0.78:
        return f"{ref} {rng.choice(['in', 'not in'])} {rng.choice(COLLECTIONS)}"
    if roll < 0.88:
        low, high = rng.choice(["0", "1", "2.5"]), rng.choice(["3", "5"])
        return f"{low} {rng.choice(['<', '<='])} {ref} {rng.choice(['<', '<='])} {high}"
    # Two references: the same one (`x == x` is modelled) or another (opaque).
    other = rng.choice([ref, *others])
    return f"{ref} {rng.choice(['==', '!=', '<'])} {other}"


def atom(rng: random.Random, name: str, mode: str, others: list[str]) -> str:
    roll = rng.random()
    if mode == "plain":
        return plain_atom(rng, name, others)
    if roll < 0.2:
        return name
    if roll < 0.3:
        return f"{name} {rng.choice(['is', 'is not'])} None"
    if mode == "len":
        op = rng.choice(ORDER + EQUAL)
        return f"len({name}) {op} {rng.choice(['0', '1', '2', '3', '0.5', '-1'])}"
    step = f"{name}.a" if mode == "attr" else f'{name}["a"]'
    return plain_atom(rng, step, [])


def condition(rng: random.Random, names: list[tuple[str, str]], depth: int = 2) -> str:
    if depth == 0 or rng.random() < 0.25:
        name, mode = rng.choice(names)
        others = [other for other, _ in names if other != name]
        part = atom(rng, name, mode, others)
        return part if rng.random() < 0.75 else f"not ({part})"
    joiner = f" {rng.choice(['and', 'or'])} "
    both = joiner.join(f"({condition(rng, names, depth - 1)})" for _ in range(2))
    return both if rng.random() < 0.8 else f"not ({both})"


SWAPS = [
    ("<=", "<"),
    (">=", ">"),
    ("and", "or"),
    (" < ", " <= "),
    ("is not", "is"),
    ("==", "is"),
    ("not ", ""),
    ("True", "1"),
    ("0", "False"),
    ("None", "False"),
]


def mutate(rng: random.Random, text: str) -> str | None:
    """A small change of a condition, or None when the chosen change doesn't apply."""
    roll = rng.random()
    if roll < 0.45:
        old, new = rng.choice(SWAPS)
        return text.replace(old, new, 1)
    if roll < 0.6:
        return f"not (not ({text}))"
    if roll < 0.8:
        tree = ast.parse(text, mode="eval").body
        if isinstance(tree, ast.BoolOp):
            joiner = " and " if isinstance(tree.op, ast.And) else " or "
            return joiner.join(f"({ast.unparse(part)})" for part in tree.values[::-1])
    return None


def parses(text: str) -> bool:
    try:
        ast.parse(text, mode="eval")
    except SyntaxError:
        return False
    return True


def compiled(text: str) -> CodeType:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return compile(text, "<condition>", "eval")


def run(code: CodeType, names: dict[str, object]) -> str:
    """What plain Python gives: `True`, `False` or the exception type name."""
    try:
        return str(bool(eval(code, {"__builtins__": {"len": len}}, names)))
    except Exception as error:  # noqa: BLE001 - any error is a valid outcome
        return type(error).__name__


def shown(outcome: Any) -> str:
    """An outcome of `check` (SPEC 9: `Ok(value)` or `Err(type_name)`) as `run` gives it."""
    type_name = getattr(outcome, "type_name", None)
    return type_name if type_name is not None else str(outcome.value)


def from_replay(text: str) -> object:
    """A witness value built from its replay text, as the replay program does (6.3)."""
    return eval(text, {"N": SimpleNamespace, "F": FalseObject, "float": float})


def describe(names: dict[str, object]) -> str:
    return ", ".join(f"{name}={value!r}" for name, value in sorted(names.items()))


def make_pair(rng: random.Random) -> tuple[list[tuple[str, str]], str, str]:
    modes = ["plain", "plain", "len", "attr", "key"]
    names = [
        (name, rng.choice(modes)) for name in rng.choice([["x"], ["x"], ["x", "y"]])
    ]
    old = condition(rng, names)
    new = mutate(rng, old)
    if new is None or new == old or not parses(new):
        new = condition(rng, names)
    return names, old, new


def has_other_calls(text: str) -> bool:
    tree = ast.parse(text, mode="eval")
    return any(
        isinstance(node, ast.Call)
        and not (isinstance(node.func, ast.Name) and node.func.id == "len")
        for node in ast.walk(tree)
    )


def same_holds(names: list[str], old: str, new: str) -> str | None:
    """None if plain Python agrees on every value tried, else the first disagreement."""
    codes = compiled(old), compiled(new)
    if len(names) == 1:
        combinations = [(value,) for value in VALUES]
    else:
        # Seeded by the pair, so the sample doesn't move the pairs that come after.
        every = list(itertools.product(VALUES, repeat=len(names)))
        combinations = random.Random(f"{old}|{new}").sample(every, TWO_NAME_SAMPLE)
    for combination in combinations:
        scope = dict(zip(names, combination, strict=True))
        answers = run(codes[0], scope), run(codes[1], scope)
        if answers[0] != answers[1]:
            return f"{describe(scope)}: Python gives {answers[0]} and {answers[1]}"
    return None


def witnesses_hold(old: str, new: str, verdict: Any) -> str | None:
    """None if every shown witness gives the shown answers in plain Python."""
    codes = compiled(old), compiled(new)
    for witness in verdict.witnesses:
        scope = {
            name: from_replay(value.replay) for name, value in witness.values.items()
        }
        expected = shown(witness.old), shown(witness.new)
        answers = run(codes[0], scope), run(codes[1], scope)
        if answers != expected or expected[0] == expected[1]:
            return (
                f"{describe(scope)}: shown {expected[0]} and {expected[1]}, "
                f"Python gives {answers[0]} and {answers[1]}"
            )
    return None


def test_judge_fuzz(capsys: pytest.CaptureFixture[str]) -> None:
    rng = random.Random(SEED)
    counts = {"SAME": 0, "DIFFERENT": 0}
    bad: list[str] = []
    started = time.perf_counter()
    for _ in range(PAIRS):
        names, old, new = make_pair(rng)
        try:
            verdict = check(old, new)
        except Exception as error:  # noqa: BLE001 - check must not raise (SPEC 5.3)
            bad.append(f"check({old!r}, {new!r}) raised {error!r}")
            continue
        if has_other_calls(old) or has_other_calls(new):
            continue
        if verdict.kind == "SAME" and not verdict.assumptions:
            counts["SAME"] += 1
            found = same_holds([name for name, _ in names], old, new)
        elif verdict.kind == "DIFFERENT":
            counts["DIFFERENT"] += 1
            found = witnesses_hold(old, new, verdict)
        else:
            continue
        if found is not None:
            bad.append(f"{verdict.kind} for {old!r} against {new!r}, but {found}")
    seconds = time.perf_counter() - started
    with capsys.disabled():
        print(
            f"\njudge fuzz: {PAIRS} pairs, {counts['SAME']} SAME and "
            f"{counts['DIFFERENT']} DIFFERENT checked in {seconds:.1f} s"
        )
    assert not bad, "\n".join(bad[:10])
    assert counts["SAME"] >= WANTED, counts
    assert counts["DIFFERENT"] >= WANTED, counts
