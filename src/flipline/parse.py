"""Read one condition: allowed syntax, limits and input errors (SPEC.md section 3)."""

import ast
import re
import warnings
from dataclasses import dataclass
from typing import Final

from flipline.errors import InputError, Unsupported

MAX_LENGTH: Final = 10_000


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
    return Condition(source, _syntax_tree(source))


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
    except SyntaxError as error:
        line = error.lineno or 1
        column = max(error.offset or 1, 1) + (indent if line == 1 else 0)
        raise InputError(error.msg, line, column) from None
    _shift_first_line(tree, indent)
    return tree


def _shift_first_line(tree: ast.expr, indent: int) -> None:
    for node in ast.walk(tree):
        if isinstance(node, ast.expr) and node.lineno == 1:
            node.col_offset += indent
            if node.end_lineno == 1 and node.end_col_offset is not None:
                node.end_col_offset += indent
