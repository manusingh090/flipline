"""Candidates for references followed by attributes or keys (SPEC.md 4.6 and 4.7)."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations, product
from math import prod
from types import SimpleNamespace
from typing import Final

from flipline.parse import Attribute, Key, Reference, Use
from flipline.values.ranking import (
    Built,
    FalseObject,
    holds_false,
    ranked,
    ranked_with_built,
    replay,
)
from flipline.values.uses import values_for_uses
from flipline.verdicts import Value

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
    built = _filled_without_children(node)
    falsy = (False, True) if _needs_false_twins(node) else (False,)
    for present in _patterns(node):
        missing = len(children) - len(present)
        for chosen in product(*(children[step] for step in present)):
            found = dict(zip(present, chosen))
            for false in falsy:
                built.append(_built(found, missing, _has_keys(node), false))
    return ranked_with_built(_plain_values(node), built)


def count_node_values(node: Node) -> int:
    """Return `len(node_values(node))` without building the values."""
    if not node.children:
        return len(values_for_uses(node.uses))
    counts = {step: count_node_values(child) for step, child in node.children.items()}
    patterns = (prod(counts[step] for step in present) for present in _patterns(node))
    others = len(_plain_values(node)) + len(_filled_without_children(node))
    twins = 2 if _needs_false_twins(node) else 1
    return others + twins * sum(patterns)


def _needs_false_twins(node: Node) -> bool:
    # An object used alone can be false while it has attributes (`x.a and x`), and
    # with one missing too (SPEC.md 4.9). A dict with keys is always true.
    return not _has_keys(node) and any(
        use.kind == "truth" and not use.with_len for use in node.uses
    )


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


def _plain_values(node: Node) -> list[Value]:
    """Return the candidates that are not an object or dict made for the steps."""
    own = values_for_uses(node.uses, has_steps=True) if node.uses else []
    return ranked([None, *(value.py for value in own)])


def _filled_without_children(node: Node) -> list[Built]:
    """Return a true dict that lacks every key, if one is needed."""
    if not (_has_keys(node) and any(use.kind == "truth" for use in node.uses)):
        return []  # {} is enough, although it is false
    names = ("other" + "_" * size for size in range(len(node.children) + 1))
    name = next(name for name in names if Key(name) not in node.children)
    (zero,) = ranked([0])
    return [_built({Key(name): zero}, len(node.children), has_keys=True)]


def _built(
    children: Mapping[Step, Value], missing: int, has_keys: bool, false: bool = False
) -> Built:
    rank = sum(child.rank for child in children.values())
    inner = [child for child in children.values() if isinstance(child, Built)]
    missing += sum(child.missing for child in inner)
    # A plain F() child counts too: SPEC.md 6.1 says "anywhere in them".
    has_false = false or any(holds_false(child) for child in children.values())
    if has_keys:
        keys = {s.value: v for s, v in children.items() if isinstance(s, Key)}
        items = ", ".join(f"{replay(key)}: {v.replay}" for key, v in keys.items())
        content = {key: v.py for key, v in keys.items()}
        return Built(content, f"{{{items}}}", rank, missing, has_false)
    names = {s.name: v for s, v in children.items() if isinstance(s, Attribute)}
    items = ", ".join(f"{name}={v.replay}" for name, v in names.items())
    kind, letter = (FalseObject, "F") if false else (SimpleNamespace, "N")
    stand_in = kind(**{name: v.py for name, v in names.items()})
    return Built(stand_in, f"{letter}({items})", rank, missing, has_false)
