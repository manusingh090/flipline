"""The limits and refusals of SPEC.md section 3: length, characters, syntax, depth."""

import ast
import io
import re
import tokenize
import warnings
from typing import Final

from flipline.errors import InputError, Unsupported

MAX_LENGTH: Final = 10_000
MAX_DEPTH: Final = 200
TOO_DEEP: Final = "too deeply nested"
MAX_DIGITS: Final = 4_300
TOO_LONG_NUMBER: Final = "number too long (over 4,300 digits)"
# The number Python refuses is a whole decimal one; hex and floats have no limit.
_DECIMAL: Final = re.compile(r"[1-9](?:_?[0-9])*")
_DIGIT_RUN: Final = re.compile(rf"[0-9][0-9_]{{{MAX_DIGITS},}}")

_ALLOWED_NODES: Final = (
    *(ast.BoolOp, ast.UnaryOp, ast.BinOp, ast.Compare, ast.IfExp),
    *(ast.Name, ast.Attribute, ast.Subscript, ast.Slice, ast.Call, ast.keyword),
    *(ast.Constant, ast.JoinedStr, ast.FormattedValue),
    *(ast.List, ast.Tuple, ast.Set, ast.Dict),
    *(ast.boolop, ast.unaryop, ast.operator, ast.cmpop, ast.expr_context),
)

_NODE_KINDS: Final[dict[type[ast.AST], str]] = {
    ast.NamedExpr: ":=",
    ast.Lambda: "lambda",
    ast.Await: "await",
    ast.Yield: "yield",
    ast.YieldFrom: "yield from",
    ast.ListComp: "list comprehension",
    ast.SetComp: "set comprehension",
    ast.DictComp: "dict comprehension",
    ast.GeneratorExp: "generator expression",
    ast.Starred: "starred expression",
}


def checked_tree(source: str) -> ast.expr:
    """Return the syntax tree; raise InputError or Unsupported if it can't be used."""
    if len(source) > MAX_LENGTH:
        raise Unsupported("input too long", source, 1, 1)
    _check_characters(source)
    tree = _syntax_tree(source)
    _check_depth(source, tree)
    _check_nodes(source, tree)
    return tree


def _check_characters(source: str) -> None:
    if "\0" in source:
        raise InputError("null byte", *_line_and_column(source, source.index("\0")))
    try:
        source.encode()
    except UnicodeEncodeError as error:
        position = _line_and_column(source, error.start)
        raise InputError("invalid character", *position) from None
    if not source.strip():
        raise InputError("empty condition", 1, 1)


def _line_and_column(source: str, index: int) -> tuple[int, int]:
    lines = _lines(source[:index])
    return len(lines), len(lines[-1]) + 1


def _lines(source: str) -> list[str]:
    # str.splitlines also splits on characters that don't end a line in Python.
    return re.split(r"\r\n|\r|\n", source)


def _syntax_tree(source: str) -> ast.expr:
    stripped = source.lstrip(" \t")
    indent = len(source) - len(stripped)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            # Without the newline, "x <" is reported at column 0.
            tree = ast.parse(stripped + "\n", mode="eval").body
    except (MemoryError, RecursionError):
        # Python's own parser gives up on very deep input, without a position.
        raise Unsupported(TOO_DEEP, source, 1, 1) from None
    except SystemError:
        # Python 3.11 fails to report some syntax errors in multi-line f-strings.
        raise InputError("invalid syntax", 1, 1) from None
    except SyntaxError as error:
        line = error.lineno or 1
        column = max(error.offset or 1, 1) + (indent if line == 1 else 0)
        if error.msg == "too many nested parentheses":
            raise Unsupported(TOO_DEEP, source, line, column) from None
        if error.msg.startswith("Exceeds the limit"):
            # Python names neither the number nor its column.
            for line, column, text in long_numbers(source)[:1]:
                raise Unsupported(TOO_LONG_NUMBER, text, line, column + 1) from None
            raise Unsupported(TOO_LONG_NUMBER, source, line, 1) from None
        raise InputError(error.msg, line, column) from None
    _shift_first_line(tree, indent)
    return tree


def long_numbers(source: str) -> list[tuple[int, int, str]]:
    """Find the whole numbers of more than 4,300 digits: line, column from 0, text."""
    if not _DIGIT_RUN.search(source):
        return []
    found = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(source).readline):
            text = token.string
            long = len(text.replace("_", "")) > MAX_DIGITS
            if token.type == tokenize.NUMBER and long and _DECIMAL.fullmatch(text):
                found.append((*token.start, text))
    except (tokenize.TokenError, SyntaxError):
        pass  # Python's own error is shown instead
    return found


def without_long_numbers(source: str, fill: str) -> str:
    """Put `fill` characters in place of each number of over 4,300 digits.

    The text keeps its length and every position, so a tree read from it points
    into `source`.
    """
    lines = io.StringIO(source).readlines()  # split as tokenize splits them
    for line, column, number in long_numbers(source):
        old = lines[line - 1]
        end = column + len(number)
        lines[line - 1] = old[:column] + fill * len(number) + old[end:]
    return "".join(lines)


def _shift_first_line(tree: ast.expr, indent: int) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.expr) and node.lineno == 1:
            node.col_offset += indent
            if node.end_lineno == 1 and node.end_col_offset is not None:
                node.end_col_offset += indent


def _check_depth(source: str, tree: ast.expr) -> None:
    # A loop, not recursion: the input that must be rejected is the deep one.
    waiting: list[tuple[ast.AST, int]] = [(tree, 0)]
    while waiting:
        node, depth = waiting.pop()
        if depth > MAX_DEPTH and isinstance(node, ast.expr):
            raise unsupported(TOO_DEEP, source, node)
        for child in ast.iter_child_nodes(node):
            waiting.append((child, depth + isinstance(child, ast.expr)))


def _check_nodes(source: str, tree: ast.expr) -> None:
    # ast.walk visits parents first, so the node reported is always an expression
    # and never a part of one, such as the arguments of a lambda.
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            assert isinstance(node, ast.expr)
            kind = _NODE_KINDS.get(type(node), type(node).__name__)
            raise unsupported(kind, source, node)


def unsupported(kind: str, source: str, node: ast.expr) -> Unsupported:
    line = _lines(source)[node.lineno - 1]
    # Python counts columns in UTF-8 bytes, from 0.
    column = len(line.encode()[: node.col_offset].decode()) + 1
    text = ast.get_source_segment(source, node) or ""
    return Unsupported(kind, text, node.lineno, column)
