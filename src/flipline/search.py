"""Look for a real input before answering `MAYBE` (SPEC.md 5.4).

Where the model can't evaluate a part, such as `a < b` or `is_valid(x)`, real values
can still show a difference: both conditions are evaluated for real on a fixed list
of values, simplest first, with a stand-in function for each function called.
"""

import ast
import builtins
import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from itertools import islice
from types import SimpleNamespace
from typing import Final, Literal

from flipline.enumerate import cases
from flipline.errors import Undecided
from flipline.evaluate import MissingValue, evaluate_trial
from flipline.parse import Condition, Pair, is_unknown_call, key_text, normalised_text
from flipline.values.ranking import FalseObject, StandIn, fresh
from flipline.values.ranking import replay as plain_replay
from flipline.verdicts import Ok, Value
from flipline.witness import Findings

# The same number of tries on every computer; a time limit would make the answer
# depend on the machine.
TRIES: Final = 4_000
# Evaluations of single nodes, so that a huge pair gets fewer tries.
NODE_BUDGET: Final = 2_000_000
FOUND_NOTE: Final = "found by trying values"
# A replay with its own `isinstance` or `len` would show nothing about the real one.
_BUILTINS: Final = frozenset(dir(builtins))

_FIRST: Final[tuple[object, ...]] = (0, 1, -1, 2)
_LATER: Final[tuple[object, ...]] = (
    *("", "a", None, False, True, 1.5, math.nan, "b", "ab"),
    *((), (0,), ("a",), [], [0], ["a"], {}, {"a": 1}, {0: 1}),
)
# Only these can be compared with `is` the same way in every Python build.
_SINGLETONS: Final = (None, True, False)
# A stand-in object can't have its own value for these.
_FIXED: Final = frozenset({"__class__", "__dict__", "__debug__"})

Step = tuple[str, str | int]  # ("attribute", name) or ("key", value)
# A plain value, a function that is called, or a value that also holds the
# attributes or keys of longer paths.
Role = Literal["value", "function", "object", "dict"]


class _Holder:
    """Stands for the object or dict holding a leaf's own steps, in a pool."""

    def __init__(self, counts_as_false: bool = False) -> None:
        self.counts_as_false = counts_as_false


_HOLDER: Final = _Holder()
_FALSE_HOLDER: Final = _Holder(counts_as_false=True)


@dataclass(frozen=True)
class Leaf:
    root: str
    steps: tuple[Step, ...]
    role: Role = "value"

    @property
    def text(self) -> str:
        parts = [self.root]
        for kind, step in self.steps:
            parts.append(f".{step}" if kind == "attribute" else f"[{key_text(step)}]")
        return "".join(parts)


def differences(
    pair: Pair, wanted: int, budget: int
) -> tuple[int, Findings, str | None] | None:
    """Return the inputs tried, the differences found and the stand-in note.

    None if the pair can't be searched or no difference was found.
    """
    leaves = _searchable(pair)
    if leaves is None:
        return None
    pool = _pool(pair)
    nodes = sum(
        1 for condition in (pair.old, pair.new) for _ in ast.walk(condition.tree)
    )
    limit = max(1, min(TRIES, budget, NODE_BUDGET // nodes))
    findings = Findings(pair, wanted, concrete=True)
    tried = 0
    pools = [_pool_of(leaf, pool) for leaf in leaves]
    seen: set[tuple[str, ...]] = set()
    for combination in islice(cases(pools), limit):
        tried += 1
        values = build(leaves, [value.py for value in combination])
        shown = _witness_values(values)
        # Leaves below a plain value are left out, so two tries can be one input.
        built = tuple(f"{name}={value.replay}" for name, value in shown.items())
        if built in seen:
            continue
        seen.add(built)
        try:
            old = evaluate_trial(pair.old, values)
            new = evaluate_trial(pair.new, values)
        except Undecided:
            continue  # a result too large to compute is no answer
        except MissingValue:
            return None
        if isinstance(old, Ok) and isinstance(new, Ok) and old != new:
            findings.add(shown, old, new)
            if len(findings.by_label) >= wanted:
                break  # later inputs are less simple and add no new label
    if not findings.count:
        return None
    return tried, findings, stand_ins(leaves)


def stand_ins(leaves: Sequence[Leaf]) -> str | None:
    """Return the note naming the functions given a stand-in, or None if none."""
    names = sorted({leaf.text for leaf in leaves if leaf.role == "function"})
    if not names:
        return None
    return f"stand-in functions for {', '.join(names)}, each returning the value shown"


def _searchable(pair: Pair) -> list[Leaf] | None:
    """Return the names and paths to give values to, or None if not searchable."""
    for condition in (pair.old, pair.new):
        if not _plain_identity(condition.tree):
            return None
    # A call on one side only, as when a function is renamed, could well answer
    # like the code it replaced, so a stand-in's difference would mislead.
    if _calls(pair.old) != _calls(pair.new):
        return None
    found: dict[tuple[object, ...], Leaf] = {}
    for condition in (pair.old, pair.new):
        for leaf in _leaves(condition.tree, calls=True):
            if leaf is None:
                return None
            path = (leaf.root, *leaf.steps)
            if found.setdefault(path, leaf).role != leaf.role:
                return None  # `f` both called and used as a value
    kinds: dict[tuple[object, ...], str] = {}
    for leaf in found.values():
        for end, (kind, _) in enumerate(leaf.steps):
            if kinds.setdefault((leaf.root, *leaf.steps[:end]), kind) != kind:
                return None  # an object can't have both attributes and keys
    leaves = []
    for where, leaf in found.items():
        if where in kinds:
            if leaf.role == "function":
                return None
            # `x and x.a`: `x` can be the object holding `x.a`, or a plain value.
            leaf = replace(
                leaf, role="object" if kinds[where] == "attribute" else "dict"
            )
        leaves.append(leaf)
    return leaves


def _calls(condition: Condition) -> set[str]:
    return {
        normalised_text(condition.source, node)
        for node in ast.walk(condition.tree)
        if isinstance(node, ast.Call) and is_unknown_call(node)
    }


def _pool_of(leaf: Leaf, pool: list[Value]) -> list[Value]:
    if leaf.role == "function":
        return [Value(StandIn(v.py), _replay(StandIn(v.py)), v.rank) for v in pool]
    if leaf.role == "value":
        return pool
    holders = [_HOLDER, _FALSE_HOLDER] if leaf.role == "object" else [_HOLDER]
    first = [Value(h, f"<holder {i}>", i) for i, h in enumerate(holders)]
    return first + [replace(v, rank=v.rank + len(first)) for v in pool]


def leaves_of(pair: Pair) -> list[Leaf] | None:
    """Return each name and path of constant steps that gets a value of its own.

    None if one value would have to be both a leaf and an object, or an object
    would need both attributes and keys.
    """
    leaves: dict[str, Leaf] = {}
    for condition in (pair.old, pair.new):
        for leaf in _leaves(condition.tree):
            if leaf is None:
                return None
            leaves[leaf.text] = leaf
    found = list(leaves.values())  # in order of appearance, as in the model
    paths = {(leaf.root, *leaf.steps) for leaf in found}
    for root, *steps in paths:
        for end in range(len(steps)):
            # `x` together with `x.a`, or `x.a` with `x.a.b`: one value can't be
            # both a leaf and an object, so this stays `MAYBE`.
            if (root, *steps[:end]) in paths:
                return None
    kinds: dict[tuple[object, ...], str] = {}
    for leaf in found:
        for end, (kind, _) in enumerate(leaf.steps):
            if kinds.setdefault((leaf.root, *leaf.steps[:end]), kind) != kind:
                return None  # an object can't have both attributes and keys
    return found


def _plain_identity(tree: ast.expr) -> bool:
    # `x is 5` depends on the Python build, and `x is y` on whether two names hold
    # one object, which a replay can't show (SPEC.md 5.4).
    for node in ast.walk(tree):
        if not isinstance(node, ast.Compare):
            continue
        operands = [node.left, *node.comparators]
        for place, op in enumerate(node.ops):
            if isinstance(op, (ast.Is, ast.IsNot)) and not any(
                _is_singleton(operand) for operand in operands[place : place + 2]
            ):
                return False
    return True


def _is_singleton(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and any(
        node.value is singleton for singleton in _SINGLETONS
    )


def _leaves(node: ast.AST, calls: bool = False) -> Iterator[Leaf | None]:
    """Yield each name or path of constant steps, or None for one that can't be built.

    With `calls`, the function of each call other than `len()` of a reference is a
    leaf too, if it is a name or path that isn't a built-in.
    """
    chain = _chain(node)
    if chain is not None:
        root, steps = chain
        if root in _FIXED or any(step in _FIXED for _, step in steps):
            yield None
        else:
            yield Leaf(root, steps)
        return
    if isinstance(node, ast.Call):
        if calls and is_unknown_call(node):
            yield _function(node)
        children: list[ast.AST] = [*node.args, *node.keywords]
    else:
        children = list(ast.iter_child_nodes(node))
    for child in children:
        yield from _leaves(child, calls)


def _function(call: ast.Call) -> Leaf | None:
    chain = _chain(call.func)
    if chain is None or any(keyword.arg is None for keyword in call.keywords):
        return None
    root, steps = chain
    if root in _BUILTINS or root in _FIXED or any(step in _FIXED for _, step in steps):
        return None
    return Leaf(root, steps, "function")


def _chain(node: ast.AST) -> tuple[str, tuple[Step, ...]] | None:
    steps: list[Step] = []
    while not isinstance(node, ast.Name):
        if isinstance(node, ast.Attribute):
            steps.append(("attribute", node.attr))
        elif isinstance(node, ast.Subscript) and _constant_key(node.slice) is not None:
            key = _constant_key(node.slice)
            assert key is not None
            steps.append(("key", key))
        else:
            return None
        node = node.value
    return node.id, tuple(reversed(steps))


def _constant_key(node: ast.expr) -> str | int | None:
    # `d[-1]` is a key in the model too (parse.py), so `d` with `d[-1]` is a name
    # used on its own and with a key, which stays `MAYBE` (SPEC.md 5.4).
    sign = 1
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        sign, node = -1, node.operand
    value = node.value if isinstance(node, ast.Constant) else None
    if isinstance(value, int) and not isinstance(value, bool):
        return sign * value
    if isinstance(value, str) and sign == 1:
        return value
    return None


def _pool(pair: Pair) -> list[Value]:
    """Return the values to try, simplest first, each with its place as its rank."""
    values = [*_FIRST]
    for condition in (pair.old, pair.new):
        for node in ast.walk(condition.tree):
            values += _from_literal(node)
    values += _LATER
    unique: dict[tuple[type, str], object] = {}
    for value in values:
        unique.setdefault((type(value), _replay(value)), value)
    return [
        Value(value, text, rank)
        for rank, ((_, text), value) in enumerate(unique.items())
    ]


def _from_literal(node: ast.AST) -> list[object]:
    """Return a literal of the condition, its neighbours and a list holding it."""
    if not isinstance(node, (ast.Constant, ast.Tuple, ast.List, ast.UnaryOp)):
        return []
    try:
        literal = ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return []
    if not _small(literal):
        return []
    found: list[object] = [literal]
    if isinstance(literal, (int, float)) and not isinstance(literal, bool):
        found += [literal - 1, literal + 1]
    if isinstance(literal, (tuple, list)) and literal:
        last = literal[-1]
        if isinstance(last, int) and not isinstance(last, bool):
            found += [type(literal)([*literal[:-1], last + step]) for step in (-1, 1)]
    found.append([literal])
    return found


def _small(value: object) -> bool:
    if isinstance(value, (tuple, list)):
        return len(value) <= 20 and all(_small(item) for item in value)
    if isinstance(value, str):
        return len(value) <= 100
    if isinstance(value, int):
        return value.bit_length() <= 64
    return value is None or isinstance(value, (bool, float))


def build(leaves: Sequence[Leaf], chosen: Sequence[object]) -> dict[str, object]:
    """Return the value of each root, with each leaf set to its own fresh copy.

    A leaf below one given a plain value is left out: Python can't reach it.
    """
    plain = {
        (leaf.root, *leaf.steps)
        for leaf, value in zip(leaves, chosen, strict=True)
        if not isinstance(value, _Holder)
    }
    reached = [
        (leaf, value)
        for leaf, value in zip(leaves, chosen, strict=True)
        if not any(
            (leaf.root, *leaf.steps[:end]) in plain for end in range(len(leaf.steps))
        )
    ]
    roots: dict[str, object] = {}
    # Holders first, outermost first, so that the leaves below them go inside.
    holders = sorted(
        ((leaf, value) for leaf, value in reached if isinstance(value, _Holder)),
        key=lambda item: len(item[0].steps),
    )
    for leaf, marker in holders:
        assert isinstance(marker, _Holder)
        if leaf.role == "dict":
            holder: object = {}
        else:
            holder = FalseObject() if marker.counts_as_false else SimpleNamespace()
        _place(roots, leaf, holder)
    for leaf, value in reached:
        if not isinstance(value, _Holder):
            _place(roots, leaf, fresh(value))
    order = dict.fromkeys(leaf.root for leaf in leaves)
    return {root: roots[root] for root in order if root in roots}


def _place(roots: dict[str, object], leaf: Leaf, value: object) -> None:
    if not leaf.steps:
        roots[leaf.root] = value
        return
    parent = roots.setdefault(leaf.root, _container(leaf.steps[0][0]))
    for (_, step), (next_kind, _) in zip(leaf.steps, leaf.steps[1:]):
        parent = _child(parent, step, next_kind)
    _set(parent, leaf.steps[-1][1], value)


def _container(kind: str) -> object:
    return SimpleNamespace() if kind == "attribute" else {}


def _child(parent: object, step: str | int, kind: str) -> object:
    if isinstance(parent, dict):
        return parent.setdefault(step, _container(kind))
    assert isinstance(step, str)
    if not hasattr(parent, step):
        setattr(parent, step, _container(kind))
    return getattr(parent, step)


def _set(parent: object, step: str | int, value: object) -> None:
    if isinstance(parent, dict):
        parent[step] = value
    else:
        assert isinstance(step, str)
        setattr(parent, step, value)


def _witness_values(values: dict[str, object]) -> dict[str, Value]:
    return {name: Value(value, _replay(value), 0) for name, value in values.items()}


def _replay(value: object) -> str:
    """Return source that builds the value, as the replay writes it (6.3)."""
    if isinstance(value, StandIn):
        return f"(lambda *a, **k: {_replay(value.answer)})"
    if isinstance(value, SimpleNamespace):
        inner = ", ".join(
            f"{name}={_replay(item)}" for name, item in vars(value).items()
        )
        return f"{'F' if isinstance(value, FalseObject) else 'N'}({inner})"
    if isinstance(value, dict):
        inner = ", ".join(
            f"{_replay(key)}: {_replay(item)}" for key, item in value.items()
        )
        return f"{{{inner}}}"
    if isinstance(value, list):
        return f"[{', '.join(_replay(item) for item in value)}]"
    if isinstance(value, tuple):
        if len(value) == 1:
            return f"({_replay(value[0])},)"
        return f"({', '.join(_replay(item) for item in value)})"
    return plain_replay(value)
