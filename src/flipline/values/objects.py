"""Candidates for references followed by attributes or keys (SPEC.md 4.6 and 4.7)."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations, product
from math import prod
from types import SimpleNamespace
from typing import Final

from flipline.parse import Attribute, Key, Reference, Use
from flipline.types import Value
from flipline.values.ranking import (
    KIND_STEP,
    MISSING_STEP,
    OBJECT,
    in_order,
    ranked,
    replay,
)
from flipline.values.uses import values_for_uses

Step = Attribute | Key

# Up to this many children, every pattern of present and missing ones is tried.
MAX_FULL_CHILDREN: Final = 4


@dataclass
class Node:
    """A reference, its own uses, and the attributes or keys that follow it."""

    uses: list[Use] = field(default_factory=list)
    children: dict[Step, "Node"] = field(default_factory=dict)


def tree(reference: Reference, uses: Mapping[Reference, Sequence[Use]]) -> Node:
    """Return the reference with every longer path that starts with it."""
    top = Node()
    depth = len(reference.steps)
    for other, found in uses.items():
        if (other.root, other.steps[:depth]) != (reference.root, reference.steps):
            continue
        node = top
        for step in other.steps[depth:]:
            node = node.children.setdefault(step, Node())
        node.uses += found
    return top


def wide_paths(
    reference: Reference, uses: Mapping[Reference, Sequence[Use]]
) -> list[tuple[Reference, int, bool]]:
    """Return each node with more than 4 children: its path, how many, and if keys.

    Not every pattern of missing children is tried on these (SPEC.md 4.6).
    """
    found = []
    waiting = [(reference, tree(reference, uses))]
    while waiting:
        path, node = waiting.pop()
        if len(node.children) > MAX_FULL_CHILDREN:
            found.append((path, len(node.children), _has_keys(node)))
        for step, child in node.children.items():
            waiting.append((Reference(path.root, (*path.steps, step)), child))
    return sorted(found, key=lambda item: str(item[0]))


def node_values(node: Node) -> list[Value]:
    """Return every candidate for the node, in order of rank."""
    if not node.children:
        return values_for_uses(node.uses)
    children = {step: node_values(child) for step, child in node.children.items()}
    values = _other_values(node)
    for present in _patterns(node):
        missing = len(children) - len(present)
        for chosen in product(*(children[step] for step in present)):
            values.append(_built(dict(zip(present, chosen)), missing, _has_keys(node)))
    return in_order(values)


def count_node_values(node: Node) -> int:
    """Return `len(node_values(node))` without building the values."""
    if not node.children:
        return len(values_for_uses(node.uses))
    counts = {step: count_node_values(child) for step, child in node.children.items()}
    patterns = (prod(counts[step] for step in present) for present in _patterns(node))
    return len(_other_values(node)) + sum(patterns)


def _has_keys(node: Node) -> bool:
    return isinstance(next(iter(node.children)), Key)


def _patterns(node: Node) -> Iterator[tuple[Step, ...]]:
    """Yield the children present in each version of the object or dict."""
    steps = tuple(node.children)
    if len(steps) <= MAX_FULL_CHILDREN:
        for size in range(len(steps) + 1):
            yield from combinations(steps, size)
        return
    yield steps
    for left_out in steps:
        yield tuple(step for step in steps if step != left_out)
    if _has_keys(node):
        yield ()


def _other_values(node: Node) -> list[Value]:
    """Return the candidates that are not an object or dict with its children."""
    own = values_for_uses(node.uses, has_steps=True) if node.uses else []
    values = ranked([None, *(value.py for value in own)])
    if _has_keys(node) and any(use.kind == "truth" for use in node.uses):
        values.append(_filled_without_children(node))
    return values


def _filled_without_children(node: Node) -> Value:
    # {} is false, so on its own it never shows a true dict that lacks every key.
    names = ("other" + "_" * size for size in range(len(node.children) + 1))
    name = next(name for name in names if Key(name) not in node.children)
    (zero,) = ranked([0])
    return _built({Key(name): zero}, missing=len(node.children), has_keys=True)


def _built(children: Mapping[Step, Value], missing: int, has_keys: bool) -> Value:
    rank = OBJECT * KIND_STEP + missing * MISSING_STEP
    rank += sum(child.rank for child in children.values())
    if has_keys:
        keys = {s.value: v for s, v in children.items() if isinstance(s, Key)}
        items = ", ".join(f"{replay(key)}: {v.replay}" for key, v in keys.items())
        return Value({key: v.py for key, v in keys.items()}, f"{{{items}}}", rank)
    names = {s.name: v for s, v in children.items() if isinstance(s, Attribute)}
    items = ", ".join(f"{name}={v.replay}" for name, v in names.items())
    stand_in = SimpleNamespace(**{name: v.py for name, v in names.items()})
    return Value(stand_in, f"N({items})", rank)
