"""Read one condition: allowed syntax, limits and input errors (SPEC.md section 3)."""

import ast
import re
import warnings
from dataclasses import dataclass
from typing import Final

from flipline.errors import InputError, Unsupported

MAX_LENGTH: Final = 10_000
MAX_DEPTH: Final = 200
TOO_DEEP: Final = "too deeply nested"


@dataclass(frozen=True)
class Condition:
    """One parsed condition."""

    source: str
    tree: ast.expr


def parse(source: str) -> Condition:
    """Parse one condition; raise InputError or Unsupported if it can't be used."""
    if len(source) > MAX_LENGTH:
        raise Unsupported("input too long", source, 1, 1)
    _check_characters(source)
    tree = _syntax_tree(source)
    _check_depth(source, tree)
    return Condition(source, tree)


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
    except SyntaxError as error:
        line = error.lineno or 1
        column = max(error.offset or 1, 1) + (indent if line == 1 else 0)
        if error.msg == "too many nested parentheses":
            raise Unsupported(TOO_DEEP, source, line, column) from None
        raise InputError(error.msg, line, column) from None
    _shift_first_line(tree, indent)
    return tree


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
            raise _unsupported(TOO_DEEP, source, node)
        for child in ast.iter_child_nodes(node):
            waiting.append((child, depth + isinstance(child, ast.expr)))


def _unsupported(kind: str, source: str, node: ast.expr) -> Unsupported:
    line = _lines(source)[node.lineno - 1]
    # Python counts columns in UTF-8 bytes, from 0.
    column = len(line.encode()[: node.col_offset].decode()) + 1
    text = ast.get_source_segment(source, node) or ""
    return Unsupported(kind, text, node.lineno, column)
