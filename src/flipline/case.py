"""The `--case` of `blame`, read with Python's parser and never run (SPEC.md 8)."""

import ast
import keyword
import math
import warnings
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Final

from flipline.errors import FliplineError, InputError
from flipline.parse import is_unknown_call, parse

_FLOATS: Final = ("nan", "inf", "-inf")
_NUMBERS: Final = (int, float, complex)


@dataclass(frozen=True)
class Case:
    """Values by name, answers by the normalised text of each call.

    `texts` holds every part as written, names and calls alike, in their order.
    """

    values: dict[str, object]
    answers: dict[str, bool]
    texts: dict[str, str]


class _BadValue(Exception):
    def __init__(self, node: ast.AST) -> None:
        super().__init__(node)
        self.node = node


def parse_case(text: str) -> Case:
    """Read `name=value, call(x)=True, ...`; anything else is an input error."""
    if not text.strip():
        raise InputError("--case is empty")
    case = Case({}, {}, {})
    start = 0
    for end in [*_top_level(text, ","), len(text)]:
        _add(case, text[start:end].strip())
        start = end + 1
    return case


def _add(case: Case, part: str) -> None:
    if not part:
        raise InputError("--case has an empty part")
    signs = [i for i in _top_level(part, "=") if _is_assignment(part, i)]
    if not signs:
        raise InputError(f"--case part is not name=value: {part}")
    left, right = part[: signs[0]].strip(), part[signs[0] + 1 :].strip()
    key, is_name = _key(left)
    if key in case.texts:
        raise InputError(f"--case gives {key} twice")
    if not right:
        raise InputError(f"--case has no value for {left}")
    value = _value_of(left, right)
    if is_name:
        case.values[key] = value
    elif isinstance(value, bool):
        case.answers[key] = value
    else:
        raise InputError(f"--case answer for {left} must be True or False: {right}")
    case.texts[key] = right


def _is_assignment(part: str, index: int) -> bool:
    after = part[index + 1 : index + 2]
    before = part[index - 1 : index]
    return after != "=" and before not in ("=", "<", ">", "!")


def _top_level(text: str, wanted: str) -> list[int]:
    """Where `wanted` occurs outside brackets and string literals."""
    found: list[int] = []
    depth = 0
    quote = ""
    index = 0
    while index < len(text):
        char = text[index]
        if quote:
            if char == "\\":
                index += 2
                continue
            if text.startswith(quote, index):
                index += len(quote)
                quote = ""
                continue
        elif char in "'\"":
            quote = (
                text[index : index + 3]
                if text[index : index + 3] in ('"""', "'''")
                else char
            )
            index += len(quote)
            continue
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif char == wanted and depth == 0:
            found.append(index)
        index += 1
    return found


def _key(left: str) -> tuple[str, bool]:
    if left.isidentifier() and not keyword.iskeyword(left):
        return left, True
    tree = _parse(left)
    if isinstance(tree, ast.Call):
        return ast.unparse(tree), False
    message = f"--case needs a name or a call before '=': {left}"
    hint = _object_hint(tree)
    if hint:
        message += f" (for an attribute, write {hint})"
    raise InputError(message)


def _object_hint(tree: ast.expr | None) -> str | None:
    """`user=N(age=...)` for `user.age`, the way to give a name attributes."""
    attributes = []
    while isinstance(tree, ast.Attribute):
        attributes.append(tree.attr)
        tree = tree.value
    if not attributes or not isinstance(tree, ast.Name):
        return None
    # Built with join, so a long chain costs time in proportion to its length.
    opening = "".join(f"N({attribute}=" for attribute in reversed(attributes))
    return f"{tree.id}={opening}...{')' * len(attributes)}"


def _value_of(left: str, right: str) -> object:
    tree = _parse(right)
    if tree is None:
        raise InputError(f"--case value for {left} is not valid: {right}")
    try:
        return _value(tree)
    except _BadValue as bad:
        shown = ast.get_source_segment(right, bad.node) or right
        raise InputError(f"--case value for {left} is not allowed: {shown}") from None


def _parse(text: str) -> ast.expr | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(text, mode="eval").body
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        return None


def _value(node: ast.expr) -> object:
    match node:
        case ast.Constant(value=value) if value is not Ellipsis:
            return value
        case ast.UnaryOp(
            op=ast.USub() | ast.UAdd() as sign, operand=ast.Constant(value=number)
        ):
            if isinstance(number, _NUMBERS) and not isinstance(number, bool):
                return -number if isinstance(sign, ast.USub) else number
        case ast.Call(
            func=ast.Name(id="float"), args=[ast.Constant(value=str(name))], keywords=[]
        ):
            if name in _FLOATS:
                return float(name) if name != "nan" else math.nan
        case ast.Call(func=ast.Name(id="N"), args=[], keywords=keywords):
            if all(item.arg is not None for item in keywords):
                return SimpleNamespace(
                    **{str(k.arg): _value(k.value) for k in keywords}
                )
        case ast.List(elts=elements):
            return [_value(element) for element in elements]
        case ast.Dict(keys=keys, values=values):
            return _dictionary(node, keys, values)
    raise _BadValue(node)


def _dictionary(
    node: ast.expr, keys: list[ast.expr | None], values: list[ast.expr]
) -> dict[object, object]:
    result: dict[object, object] = {}
    for key, value in zip(keys, values, strict=True):
        if key is None:
            raise _BadValue(node)
        name = _value(key)
        try:
            result[name] = _value(value)
        except TypeError:
            raise _BadValue(key) from None
    return result


def names_in(text: str) -> set[str]:
    """Names a condition uses, also inside unknown calls, but not the called names."""
    tree = _parse(text)
    if tree is None:  # nested too deeply for Python's parser
        return set()
    calls = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    return {
        node.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Name) and id(node) not in calls
    }


def check_needed(case: Case, text: str) -> None:
    """Every name the condition at `--rev` needs is given."""
    try:
        # As evaluated: `bool(x)` as a yes/no needs x itself, not an answer.
        tree = parse(text).tree
    except FliplineError:  # the walk reports it at that commit
        tree = ast.parse(text, mode="eval").body
    missing = missing_names(case, tree)
    if missing:
        message = f"--case needs a value for {', '.join(missing)}"
        unused = [name for name in case.values if name not in names_in(text)]
        if unused:  # most likely a misspelling of a missing name
            message += f"; the condition does not use {', '.join(unused)}"
        raise InputError(message)


def check_used(case: Case, used: set[str]) -> None:
    """Every given name is in some version of the condition that the walk visited."""
    for name in case.values:
        if name not in used:
            raise InputError(
                f"--case names {name}, which no visited version of the condition uses"
            )


def missing_names(case: Case, tree: ast.expr) -> list[str]:
    """Names evaluated for real that the case lacks, in order of appearance.

    A name inside an unknown call is not evaluated: the call's answer is used.
    """
    needed: list[str] = []
    waiting: list[ast.AST] = [tree]
    while waiting:
        node = waiting.pop()
        if isinstance(node, ast.expr) and is_unknown_call(node):
            continue
        if isinstance(node, ast.Name) and node.id not in needed:
            needed.append(node.id)
        children = list(ast.iter_child_nodes(node))
        if isinstance(node, ast.Call):
            children.remove(node.func)
        waiting.extend(reversed(children))
    return [name for name in needed if name not in case.values]
