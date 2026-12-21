"""The conditions of a Python file, and how they pair up between versions (SPEC.md 7)."""

import ast
import io
import tokenize
import warnings
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from fractions import Fraction
from functools import cache, partial
from typing import Final, Literal

from flipline.limits import MAX_DIGITS, without_long_numbers

MODULE: Final = "<module>"
MIN_RATIO: Final = Fraction(6, 10)
MARGIN: Final = Fraction(1, 10)
MAX_COMPARISONS: Final = 250_000
# Keeps an upper limit above the exact ratio although floats are rounded.
_ROUNDING: Final = 1e-9
# What `read` puts in place of a number Python refuses.
_LONG_NUMBER: Final = "_" * (MAX_DIGITS + 1)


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
        tree = _module(text)
    except SyntaxError as error:
        if not error.msg.startswith("Exceeds the limit"):
            raise DoesNotParse(error.lineno or 1) from None
        # Python refuses whole numbers of over 4,300 digits. A name of the same length
        # keeps every position, so each condition still shows its own text, which
        # `check` then reports as UNSUPPORTED (SPEC.md 3.2).
        try:
            tree = _module(without_long_numbers(text, "_"))
        except SyntaxError as again:
            raise DoesNotParse(again.lineno or 1) from None
    return _collect(text, tree)


def _module(text: str) -> ast.Module:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(text)
    except (ValueError, MemoryError, RecursionError):
        raise DoesNotParse(1) from None


def _decode(data: bytes) -> str:
    # The coding cookie or BOM decides, as when Python itself reads the file.
    # Python 3.14 already decodes the first lines while it looks for the encoding.
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(data).readline)
        return data.decode(encoding)
    except SyntaxError as error:
        # A bad byte in the first two lines, where the encoding is looked for, comes
        # without a line; Python names the line of the byte (SPEC.md 7).
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as bad:
            raise DoesNotParse(data.count(b"\n", 0, bad.start) + 1) from None
        raise DoesNotParse(error.lineno or 1) from None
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
        text = ast.unparse(test)
    except (ValueError, RecursionError):
        # unparse can't write ints of over 4,300 digits; the source is just as exact.
        text = _LONG_NUMBER
    if _LONG_NUMBER in text:
        segment = ast.get_source_segment(source, test)
        assert segment is not None
        return f"({segment})"
    return text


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
    old_groups = _by_text(old)
    new_groups = _by_text(new)
    for text in old_groups.keys() & new_groups.keys():
        same_old, same_new = old_groups[text], new_groups[text]
        # With as many copies on each side they pair by order; with a different number
        # nothing says which copy changed (SPEC.md 7, rule 1, row 46).
        if len(same_old) != len(same_new):
            result.duplicated.add(text)
            continue
        result.pairs.extend(zip(same_old, same_new, strict=True))
    taken = {found for pair in result.pairs for found in pair}
    left = [f for f in old if f not in taken and f.text not in result.duplicated]
    right = [f for f in new if f not in taken and f.text not in result.duplicated]
    pair_the_rest(result, left, right)
    result.pairs.sort(key=lambda pair: pair[1].index)
    return result


def pair_the_rest(result: Pairing, left: list[Found], right: list[Found]) -> None:
    """Rules 2 to 6 of SPEC.md section 7, for conditions whose texts all differ."""
    for rule in (_same_parts_pairs, _same_shape_pairs, _similar_pairs, _last_pair):
        found_pairs = rule(left, right)
        result.pairs.extend(found_pairs)
        taken = {found for pair in found_pairs for found in pair}
        left = [found for found in left if found not in taken]
        right = [found for found in right if found not in taken]
    result.removed = left
    result.added = right


def _by_text(conditions: list[Found]) -> dict[str, list[Found]]:
    groups: dict[str, list[Found]] = defaultdict(list)
    for found in conditions:
        groups[found.text].append(found)
    return groups


def _same_parts_pairs(old: list[Found], new: list[Found]) -> list[tuple[Found, Found]]:
    # Only a form that is unique on both sides, so that no choice is ever guessed.
    old_forms = _unique_by(old, _parts_form)
    new_forms = _unique_by(new, _parts_form)
    common = old_forms.keys() & new_forms.keys()
    return [(old_forms[form], new_forms[form]) for form in sorted(common)]


def _same_shape_pairs(old: list[Found], new: list[Found]) -> list[tuple[Found, Found]]:
    # A run of conditions such as `x1 < 1` to `x89 < 1`, all changed to `<=`, has
    # no pair a clear 0.1 ahead by similarity, but each shape occurs only once.
    old_shapes = _unique_by(old, _shape)
    new_shapes = _unique_by(new, _shape)
    common = old_shapes.keys() & new_shapes.keys()
    return [(old_shapes[shape], new_shapes[shape]) for shape in sorted(common)]


def _shape(text: str) -> str | None:
    """The condition's tree with every comparison operator and literal masked."""
    tree = _tree(text)
    if tree is None:
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            node.ops = [ast.Eq() for _ in node.ops]
        elif isinstance(node, ast.Constant):
            node.value = ...
    try:
        return ast.dump(tree)
    except RecursionError:
        return None


def _unique_by(
    conditions: list[Found], key: Callable[[str], str | None]
) -> dict[str, Found]:
    groups: defaultdict[str, list[Found]] = defaultdict(list)
    for found in conditions:
        form = key(found.text)
        if form is not None:
            groups[form].append(found)
    return {form: group[0] for form, group in groups.items() if len(group) == 1}


def _last_pair(old: list[Found], new: list[Found]) -> list[tuple[Found, Found]]:
    # Measured on real commits, the last two conditions without a part in common
    # were mostly different conditions; a wrong pair gives a false DIFFERENT.
    if (
        len(old) == 1
        and len(new) == 1
        and _whole_parts(old[0].text) & _whole_parts(new[0].text)
    ):
        return [(old[0], new[0])]
    return []


def _tree(text: str) -> ast.expr | None:
    try:
        return ast.parse(text, mode="eval").body
    except SyntaxError as error:
        if not error.msg.startswith("Exceeds the limit"):
            return None
        # A row of zeros of any length is a number Python reads: still a literal
        # for the shape rule, and every other part stays as written.
        readable = without_long_numbers(text, "0")
        return None if readable == text else _tree(readable)
    except (ValueError, MemoryError, RecursionError):
        return None


def _parts_form(text: str) -> str | None:
    """The condition with every `and` and `or` flattened and its operands sorted."""
    tree = _tree(text)
    try:
        return None if tree is None else _form(tree)
    except (ValueError, RecursionError):
        # unparse can't write ints of over 4,300 digits.
        return None


def _form(node: ast.expr) -> str:
    if isinstance(node, ast.BoolOp):
        word = " and " if isinstance(node.op, ast.And) else " or "
        operands = sorted(_form(operand) for operand in _flat(node))
        return f"({word.join(operands)})"
    # `not` stays where it is written: `not (a or b)` and `not a or not b` have
    # different parts, and whether they agree is for `check` to say (SPEC.md 7, rule 2).
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return f"(not {_form(node.operand)})"
    return ast.unparse(node)


def _flat(node: ast.BoolOp) -> list[ast.expr]:
    operands = []
    for operand in node.values:
        if isinstance(operand, ast.BoolOp) and type(operand.op) is type(node.op):
            operands += _flat(operand)
        else:
            operands.append(operand)
    return operands


def _whole_parts(text: str) -> set[str]:
    """The comparisons and single operands of a condition, also those under `not`."""
    tree = _tree(text)
    parts: set[str] = set()
    waiting = [] if tree is None else [tree]
    while waiting:
        node = waiting.pop()
        if isinstance(node, ast.BoolOp):
            waiting += node.values
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            waiting.append(node.operand)
        else:
            try:
                parts.add(ast.unparse(node))
            except (ValueError, RecursionError):
                return set()
    return parts


def _similar_pairs(old: list[Found], new: list[Found]) -> list[tuple[Found, Found]]:
    # Thousands of conditions on one name, all edited, take minutes to compare
    # and still pair nothing: so many look alike that none is 0.1 ahead (SPEC.md 7).
    if len(old) * len(new) > MAX_COMPARISONS:
        return []
    # Comparing two texts is slow, so most pairs are ruled out by a cheap upper limit.
    old_letters = [Counter(found.text) for found in old]
    new_letters = [Counter(found.text) for found in new]
    limits = [[_limit(a, b) for b in new_letters] for a in old_letters]

    @cache
    def exact(i: int, j: int) -> Fraction:
        return ratio(old[i].text, new[j].text)

    def exact_in_column(j: int, i: int) -> Fraction:
        return exact(i, j)

    accepted = []
    for i, row in enumerate(limits):
        j = _clear_best(row, partial(exact, i))
        if j is None:
            continue
        column = [limits[other][j] for other in range(len(old))]
        if _clear_best(column, partial(exact_in_column, j)) == i:
            accepted.append((old[i], new[j]))
    return accepted


def _limit(a: Counter[str], b: Counter[str]) -> float:
    """Return a number no smaller than the ratio: the share of letters in common."""
    total = a.total() + b.total()
    shared = sum(min(count, b[letter]) for letter, count in a.items())
    return 2 * shared / total + _ROUNDING if total else 1.0


def _clear_best(limits: list[float], exact: Callable[[int], Fraction]) -> int | None:
    """Return the candidate that beats every other one by the margin, if there is one.

    Candidates are compared in order of their limits, and only until the others can
    neither win nor come close enough to the best one to matter.
    """
    best: int | None = None
    first = second = Fraction(0)
    for index in sorted(range(len(limits)), key=lambda index: -limits[index]):
        limit = limits[index]
        # A best ratio less than 0.1 ahead is no evidence of which condition was edited,
        # so it pairs nothing (SPEC.md 7, rule 4).
        contested = first - second < MARGIN
        if limit < MIN_RATIO > first:  # both under it
            return None
        if contested and limit < first + MARGIN:
            return None
        if not contested and limit <= first - MARGIN:
            break
        value = exact(index)
        if value > first:
            best, first, second = index, value, first
        else:
            second = max(second, value)
    return best if first >= MIN_RATIO and first - second >= MARGIN else None


def ratio(a: str, b: str) -> Fraction:
    """`difflib.SequenceMatcher(None, a, b).ratio()`, as an exact fraction."""
    if not a and not b:
        return Fraction(1)
    matcher = SequenceMatcher(None, a, b)
    matches = sum(block.size for block in matcher.get_matching_blocks())
    return Fraction(2 * matches, len(a) + len(b))


@dataclass(frozen=True)
class Rewritten:
    """The older version has conditions left unpaired, so this one may come from them."""

    unpaired: tuple[str, ...]


Followed = Found | Rewritten | Literal["introduced", "ambiguous"]


def follow(tracked: Found, newer: list[Found], older: list[Found]) -> Followed:
    """Find a condition in the older version of its function (SPEC.md 8, step 3).

    It was introduced if the older version has no unpaired condition at all.
    """
    pairing = pair(older, newer)
    for old, new in pairing.pairs:
        if new == tracked:
            return old
    if tracked.text in pairing.duplicated:
        return "ambiguous"
    if any(ratio(old.text, tracked.text) >= MIN_RATIO for old in pairing.removed):
        return "ambiguous"
    # An unpaired older condition may be this one rewritten beyond pairing, so
    # `introduced` would claim more than is known (SPEC.md 8, step 6).
    if pairing.removed:
        return Rewritten(tuple(old.text for old in pairing.removed))
    return "introduced"
