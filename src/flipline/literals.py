"""Parts of a condition whose value is known before anything is looked up (SPEC.md 3).

Arithmetic on number literals (`2**64`, `60 * 60`), `float("inf")` and
`float("nan")` stand for their value, so `x > 2**64` is a comparison with a literal,
and `set()` in `x in set()` is a set without elements. Text shown to the user keeps
the part as written.
"""

import ast
import copy
import math
import operator
import sys
from collections.abc import Callable
from typing import Any, Final

MAX_RESULT_SIZE: Final = 1_000_000

# Set on a replaced part: the part as written.
_WRITTEN: Final = "flipline_written"

_ARITHMETIC: Final[dict[type[ast.operator], Callable[[Any, Any], object]]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
    ast.BitAnd: operator.and_,
    ast.BitOr: operator.or_,
    ast.BitXor: operator.xor,
}

_SIGNS: Final[dict[type[ast.unaryop], Callable[[Any], object]]] = {
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
    ast.Invert: operator.invert,
}


def is_huge(op: ast.operator, left: object, right: object) -> bool:
    """Tell whether Python would hang or run out of memory instead of answering."""
    if isinstance(op, ast.Mult):
        if isinstance(left, int):
            left, right = right, left
        if isinstance(right, int) and isinstance(left, (str, bytes, list, tuple)):
            # Beyond sys.maxsize Python does raise an error, at once.
            return right <= sys.maxsize and len(left) * right > MAX_RESULT_SIZE
    if isinstance(left, int) and isinstance(right, int) and left != 0:
        if isinstance(op, ast.Pow) and abs(left) > 1:
            return left.bit_length() * right > MAX_RESULT_SIZE
        if isinstance(op, ast.LShift):
            return right > MAX_RESULT_SIZE
    return False


def fold(tree: ast.expr, float_is_a_name: bool) -> ast.expr:
    """Return the tree with each part made of number literals alone replaced by its value.

    With `float_is_a_name`, `float("inf")` is a call like any other.
    """
    folded = _Folder(float_is_a_name).visit(tree)
    assert isinstance(folded, ast.expr)
    return folded


def as_written(node: ast.expr) -> ast.expr:
    """Return the node, or a copy of it with each replaced part as written."""
    if not any(hasattr(part, _WRITTEN) for part in ast.walk(node)):
        return node
    restored = _Restorer().visit(copy.deepcopy(node))
    assert isinstance(restored, ast.expr)
    return restored


def is_empty_set_call(node: ast.AST) -> bool:
    match node:
        case ast.Call(func=ast.Name(id="set"), args=[], keywords=[]):
            return True
    return False


def uses_as_a_name(tree: ast.AST, name: str) -> bool:
    """Tell whether the name occurs other than as the callee of a call."""
    callees = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    return any(
        isinstance(node, ast.Name) and node.id == name and id(node) not in callees
        for node in ast.walk(tree)
    )


def _number(node: ast.expr) -> tuple[int | float] | None:
    match node:
        case ast.Constant(value=int() | float() as value) if not isinstance(
            value, bool
        ):
            return (value,)
        case ast.UnaryOp(op=ast.USub(), operand=operand):
            match _number(operand):
                case (value,) if isinstance(operand, ast.Constant):
                    return (-value,)
    return None


def _known(node: ast.expr, value: object) -> ast.expr:
    # Only numbers: `(-8) ** 0.5` is complex and stays as written.
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return node
    constant = ast.copy_location(ast.Constant(value), node)
    setattr(constant, _WRITTEN, node)
    return constant


class _Folder(ast.NodeTransformer):
    def __init__(self, float_is_a_name: bool) -> None:
        self.float_is_a_name = float_is_a_name

    def visit_BinOp(self, node: ast.BinOp) -> ast.expr:
        self.generic_visit(node)
        left, right = _number(node.left), _number(node.right)
        calculate = _ARITHMETIC.get(type(node.op))
        if left is None or right is None or calculate is None:
            return node
        if is_huge(node.op, left[0], right[0]):
            return node
        try:
            value = calculate(left[0], right[0])
        except (ArithmeticError, ValueError, TypeError):
            # `1 / 0` raises every time, which the part as written already shows.
            return node
        return _known(node, value)

    def visit_UnaryOp(self, node: ast.UnaryOp) -> ast.expr:
        self.generic_visit(node)
        sign = _SIGNS.get(type(node.op))
        operand = _number(node.operand)
        if sign is None or operand is None or _number(node) is not None:
            return node  # `-5` is a literal already
        try:
            value = sign(operand[0])
        except TypeError:
            return node  # `~1.5`
        return _known(node, value)

    def visit_Call(self, node: ast.Call) -> ast.expr:
        self.generic_visit(node)
        match node:
            case ast.Call(
                func=ast.Name(id="float"),
                args=[ast.Constant(value=str() as text)],
                keywords=[],
            ) if not self.float_is_a_name:
                try:
                    value = float(text)
                except ValueError:
                    return node
                if math.isinf(value) or math.isnan(value):
                    return _known(node, value)
        return node


class _Restorer(ast.NodeTransformer):
    def visit_Constant(self, node: ast.Constant) -> ast.expr:
        written = getattr(node, _WRITTEN, None)
        if written is None:
            return node
        restored = self.visit(written)
        assert isinstance(restored, ast.expr)
        return restored
