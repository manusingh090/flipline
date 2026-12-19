"""The conditions of a Python file, and how they pair up between versions (SPEC.md 7)."""

import ast
import io
import tokenize
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from fractions import Fraction
from typing import Final, Literal

MODULE: Final = "<module>"
MIN_RATIO: Final = Fraction(6, 10)
MARGIN: Final = Fraction(1, 10)


@dataclass(frozen=True)
class Found:
    """One `if`, `elif` or `while` test, in the function that encloses it."""

    function: str
    line: int
    text: str
    index: int


@dataclass(frozen=True)
class Source:
    conditions: tuple[Found, ...]
    functions: frozenset[str]


class DoesNotParse(Exception):
    def __init__(self, line: int) -> None:
        super().__init__(line)
        self.line = line


def read(data: bytes) -> Source:
    """Collect every condition of a file; raise DoesNotParse if Python can't read it."""
    text = _decode(data)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(text)
    except SyntaxError as error:
        raise DoesNotParse(error.lineno or 1) from None
    except (ValueError, MemoryError, RecursionError):
        raise DoesNotParse(1) from None
    return _collect(text, tree)


def _decode(data: bytes) -> str:
    # The coding cookie or BOM decides, as when Python itself reads the file.
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
    except SyntaxError as error:
        raise DoesNotParse(error.lineno or 1) from None
    try:
        return data.decode(encoding)
    except UnicodeDecodeError as error:
        raise DoesNotParse(data.count(b"\n", 0, error.start) + 1) from None
    except (LookupError, UnicodeError):
        # A codec Python knows but refuses for source code, such as rot13.
        raise DoesNotParse(1) from None


def _collect(source: str, tree: ast.AST) -> Source:
    # A loop, not recursion: every `elif` is nested in the one before, and some
    # files join hundreds of texts with `+`.
    found: list[Found] = []
    functions = {MODULE}
    waiting: list[tuple[ast.AST, tuple[str, ...]]] = [(tree, ())]
    while waiting:
        node, scope = waiting.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = (*scope, node.name)
            functions.add(".".join(scope))
        elif isinstance(node, (ast.If, ast.While)):
            function = ".".join(scope) or MODULE
            text = condition_text(source, node.test)
            found.append(Found(function, node.lineno, text, len(found)))
        children = [(child, scope) for child in ast.iter_child_nodes(node)]
        waiting.extend(reversed(children))
    return Source(tuple(found), frozenset(functions))


def condition_text(source: str, test: ast.expr) -> str:
    """The normalised text of a condition, which `check` can read on its own."""
    try:
        return ast.unparse(test)
    except (ValueError, RecursionError):
        # unparse can't write ints of over 4,300 digits; the source is just as exact.
        segment = ast.get_source_segment(source, test)
        assert segment is not None
        return f"({segment})"


def by_function(conditions: tuple[Found, ...]) -> dict[str, list[Found]]:
    groups: defaultdict[str, list[Found]] = defaultdict(list)
    for found in conditions:
        groups[found.function].append(found)
    return dict(groups)


@dataclass
class Pairing:
    """The result of pairing the conditions of one function in two versions."""

    pairs: list[tuple[Found, Found]] = field(default_factory=list)
    removed: list[Found] = field(default_factory=list)
    added: list[Found] = field(default_factory=list)
    duplicated: set[str] = field(default_factory=set)

    @property
    def ambiguous(self) -> bool:
        return bool(self.removed and self.added)


def pair(old: list[Found], new: list[Found]) -> Pairing:
    """Pair conditions by the rules of SPEC.md section 7."""
    result = Pairing()
    old_counts = Counter(found.text for found in old)
    new_counts = Counter(found.text for found in new)
    for text in old_counts.keys() & new_counts.keys():
        if old_counts[text] != new_counts[text]:
            result.duplicated.add(text)
            continue
        same_old = [found for found in old if found.text == text]
        same_new = [found for found in new if found.text == text]
        result.pairs.extend(zip(same_old, same_new, strict=True))
    taken = {found for pair in result.pairs for found in pair}
    left = [f for f in old if f not in taken and f.text not in result.duplicated]
    right = [f for f in new if f not in taken and f.text not in result.duplicated]
    similar = _similar_pairs(left, right)
    result.pairs.extend(similar)
    taken.update(found for pair in similar for found in pair)
    result.removed = [found for found in left if found not in taken]
    result.added = [found for found in right if found not in taken]
    result.pairs.sort(key=lambda pair: pair[1].index)
    return result


def _similar_pairs(old: list[Found], new: list[Found]) -> list[tuple[Found, Found]]:
    ratios = {(a, b): ratio(a.text, b.text) for a in old for b in new}
    accepted = []
    for (a, b), value in ratios.items():
        if value < MIN_RATIO:
            continue
        rivals = [ratios[a, other] for other in new if other != b]
        rivals += [ratios[other, b] for other in old if other != a]
        if all(value - rival >= MARGIN for rival in rivals):
            accepted.append((a, b))
    return accepted


def ratio(a: str, b: str) -> Fraction:
    """`difflib.SequenceMatcher(None, a, b).ratio()`, as an exact fraction."""
    if not a and not b:
        return Fraction(1)
    matcher = SequenceMatcher(None, a, b)
    matches = sum(block.size for block in matcher.get_matching_blocks())
    return Fraction(2 * matches, len(a) + len(b))


Followed = Found | Literal["introduced", "ambiguous"]


def follow(tracked: Found, newer: list[Found], older: list[Found]) -> Followed:
    """Find a condition in the older version of its function (SPEC.md 8, step 3).

    It was introduced if nothing in the older version is even similar to it.
    """
    pairing = pair(older, newer)
    for old, new in pairing.pairs:
        if new == tracked:
            return old
    if tracked.text in pairing.duplicated:
        return "ambiguous"
    if any(ratio(old.text, tracked.text) >= MIN_RATIO for old in pairing.removed):
        return "ambiguous"
    return "introduced"
