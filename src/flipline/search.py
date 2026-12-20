"""Look for a real input before answering `MAYBE` (SPEC.md 5.4).

When the only parts the model can't evaluate are opaque ones, such as `a < b`, real
values can still show a difference: both conditions are evaluated in concrete mode
on a fixed list of values, simplest first.
"""

import ast
import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import islice
from types import SimpleNamespace
from typing import Final

from flipline.enumerate import cases
from flipline.errors import Undecided
from flipline.evaluate import MissingValue, evaluate_concrete, unknown_calls
from flipline.parse import Pair, key_text
from flipline.values.ranking import replay as plain_replay
from flipline.verdicts import Ok, Value
from flipline.witness import Findings

# The same number of tries on every computer; a time limit would make the answer
# depend on the machine.
TRIES: Final = 4_000
# Evaluations of single nodes, so that a huge pair gets fewer tries.
NODE_BUDGET: Final = 2_000_000
FOUND_NOTE: Final = "found by trying values"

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


@dataclass(frozen=True)
class Leaf:
    root: str
    steps: tuple[Step, ...]

    @property
    def text(self) -> str:
        parts = [self.root]
        for kind, step in self.steps:
            parts.append(f".{step}" if kind == "attribute" else f"[{key_text(step)}]")
        return "".join(parts)


def differences(pair: Pair, wanted: int, budget: int) -> tuple[int, Findings] | None:
    """Return the inputs tried and the differences found by trying real values.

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
    for combination in islice(cases([pool] * len(leaves)), limit):
        tried += 1
        values = build(leaves, [value.py for value in combination])
        try:
            old = evaluate_concrete(pair.old, values, {})
            new = evaluate_concrete(pair.new, values, {})
        except Undecided:
            continue  # a result too large to compute is no answer
        except MissingValue:
            return None
        if isinstance(old, Ok) and isinstance(new, Ok) and old != new:
            findings.add(_witness_values(values), old, new)
            if len(findings.by_label) >= wanted:
                break  # later inputs are less simple and add no new label
    if not findings.count:
        return None
    return tried, findings


def _searchable(pair: Pair) -> list[Leaf] | None:
    """Return the names and paths to give values to, or None if not searchable."""
    for condition in (pair.old, pair.new):
        tree = condition.tree
        if next(unknown_calls(tree), None) is not None or not _plain_identity(tree):
            return None
    return leaves_of(pair)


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


def _leaves(node: ast.AST) -> Iterator[Leaf | None]:
    """Yield each name or path of constant steps, or None for one that can't be built."""
    chain = _chain(node)
    if chain is not None:
        root, steps = chain
        if root in _FIXED or any(step in _FIXED for _, step in steps):
            yield None
        else:
            yield Leaf(root, steps)
        return
    if isinstance(node, ast.Call):
        children: list[ast.AST] = [*node.args, *node.keywords]
    else:
        children = list(ast.iter_child_nodes(node))
    for child in children:
        yield from _leaves(child)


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
    """Return the value of each root, with each leaf set to its own fresh copy."""
    roots: dict[str, object] = {}
    for leaf, value in zip(leaves, chosen, strict=True):
        if not leaf.steps:
            roots[leaf.root] = _fresh(value)
            continue
        parent = roots.setdefault(leaf.root, _container(leaf.steps[0][0]))
        for (_, step), (next_kind, _) in zip(leaf.steps, leaf.steps[1:]):
            parent = _child(parent, step, next_kind)
        _set(parent, leaf.steps[-1][1], _fresh(value))
    return roots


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


def _fresh(value: object) -> object:
    # Two names never share one object: `[nan] == [nan]` is true for one list and
    # false for two, and a replay always builds two.
    if isinstance(value, float) and math.isnan(value):
        return float("nan")
    if isinstance(value, list):
        return [_fresh(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_fresh(item) for item in value)
    if isinstance(value, dict):
        return {key: _fresh(item) for key, item in value.items()}
    return value


def _witness_values(values: dict[str, object]) -> dict[str, Value]:
    return {name: Value(value, _replay(value), 0) for name, value in values.items()}


def _replay(value: object) -> str:
    """Return source that builds the value, as the replay writes it (6.3)."""
    if isinstance(value, SimpleNamespace):
        inner = ", ".join(
            f"{name}={_replay(item)}" for name, item in vars(value).items()
        )
        return f"N({inner})"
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
