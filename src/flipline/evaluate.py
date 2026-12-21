"""Evaluate a parsed condition exactly as Python would (SPEC.md 5.1)."""

import ast
import operator
from collections.abc import Callable, Iterator, Mapping
from typing import Any, Final

from flipline.errors import Undecided
from flipline.literals import MAX_RESULT_SIZE, is_huge
from flipline.parse import Condition, is_unknown_call, normalised_text, raised_by
from flipline.values.ranking import StandIn
from flipline.verdicts import Err, Ok, Outcome

_COMPARE: Final[dict[type[ast.cmpop], Callable[[Any, Any], object]]] = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
    ast.In: lambda item, container: item in container,
    ast.NotIn: lambda item, container: item not in container,
}

_UNARY: Final[dict[type[ast.unaryop], Callable[[Any], object]]] = {
    ast.Not: operator.not_,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
    ast.Invert: operator.invert,
}

_BINARY: Final[dict[type[ast.operator], Callable[[Any, Any], object]]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.MatMult: operator.matmul,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
    ast.BitAnd: operator.and_,
    ast.BitOr: operator.or_,
    ast.BitXor: operator.xor,
}

_CONVERSIONS: Final[dict[int, Callable[[object], object]]] = {
    -1: lambda value: value,
    ord("s"): str,
    ord("r"): repr,
    ord("a"): ascii,
}


# How many values the Python compiler lets one display keep on the stack.
_STACK_LIMIT: Final = 30


class MissingValue(Exception):
    """The condition needs a name or the answer of a call that was not given."""

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.text = text


def evaluate_model(
    condition: Condition, values: Mapping[str, object], answers: Mapping[str, object]
) -> Outcome:
    """Evaluate for `check`: unknown calls and opaque parts take the given answer.

    `values` is keyed by root name, `answers` by the keys of `condition.unknowns`.
    """
    return _outcome(condition.tree, _Values(values, answers, condition.unknown_nodes))


def evaluate_concrete(
    condition: Condition, values: Mapping[str, object], answers: Mapping[str, object]
) -> Outcome:
    """Evaluate for `blame`: everything runs for real except unknown calls.

    `values` is keyed by name, `answers` by the normalised text of each call.
    """
    calls = {
        call: normalised_text(condition.source, call)
        for call in unknown_calls(condition.tree)
    }
    return _outcome(condition.tree, _Values(values, answers, calls))


def evaluate_trial(condition: Condition, values: Mapping[str, object]) -> Outcome:
    """Evaluate on tried values: everything runs for real, calls included.

    A call runs only a stand-in function from `values`; Python's order is kept, so
    the function and its arguments are evaluated before it is called.
    """
    return _outcome(condition.tree, _Trial(values, {}, {}))


def literal_error(node: ast.expr) -> Exception | None:
    """Return the error that a part made of literals alone raises, or None.

    None also when its value is too large to compute.
    """
    try:
        _Literals().of(node)
    except (MissingValue, Undecided):
        return None
    except Exception as error:  # noqa: BLE001 - whatever Python raises is the answer
        return error
    return None


def unknown_calls(tree: ast.AST) -> Iterator[ast.expr]:
    """Yield the calls that concrete mode needs an answer for, in source order."""
    if isinstance(tree, ast.expr) and is_unknown_call(tree):
        yield tree
        return
    for child in ast.iter_child_nodes(tree):
        yield from unknown_calls(child)


def _outcome(tree: ast.expr, values: "_Values") -> Outcome:
    try:
        return Ok(bool(values.of(tree)))
    except (MissingValue, Undecided):
        # Not Python's answer: an input is missing or too large to compute, which
        # the caller reports instead of an outcome (SPEC.md 5.4, 8).
        raise
    except Exception as error:  # noqa: BLE001 - whatever Python raises is the outcome
        return Err(type(error).__name__)


class _Values:
    """The value of every node, given the names and the outside answers."""

    def __init__(
        self,
        names: Mapping[str, object],
        answers: Mapping[str, object],
        answered: Mapping[ast.expr, str],
    ) -> None:
        self.names = names
        self.answers = answers
        self.answered = answered

    def of(self, node: ast.expr) -> Any:
        # Unknown calls and opaque parts take the answer of the case being tried,
        # never their own evaluation (SPEC.md 3.1, 4.8).
        key = self.answered.get(node)
        if key is not None:
            return _given(self.answers, key)
        match node:
            case ast.Name(id=name):
                return _given(self.names, name)
            case ast.Constant(value=value):
                return value
            case ast.Compare():
                return self.comparison(node)
            case ast.BoolOp(op=op, values=operands):
                return self.boolean(isinstance(op, ast.Or), operands)
            case ast.UnaryOp(op=unary, operand=operand):
                return _UNARY[type(unary)](self.of(operand))
            case ast.Attribute(value=owner, attr=name):
                return getattr(self.of(owner), name)
            case ast.Subscript(value=owner, slice=index):
                return operator.getitem(self.of(owner), self.of(index))
            case ast.Call(args=[argument]):
                return len(self.of(argument))  # every other call is answered
            case ast.IfExp(test=test, body=body, orelse=orelse):
                return self.of(body) if self.of(test) else self.of(orelse)
            case ast.BinOp(left=left, op=binary, right=right):
                return _binary(binary, self.of(left), self.of(right))
            case _:
                return self.display(node)

    def comparison(self, node: ast.Compare) -> object:
        # `a < b < c` evaluates `b` once and stops at the first false step, so a
        # later operand that would raise is never reached (SPEC.md 5.1).
        left = self.operand(node.left)
        result: object = True
        for op, operand in zip(node.ops, node.comparators):
            right = self.operand(operand)
            result = _COMPARE[type(op)](left, right)
            if not result:
                break
            left = right
        return result

    def operand(self, node: ast.expr) -> Any:
        error = raised_by(node)
        if error is not None:
            # Found once when parsed: made of literals alone, it raises this every
            # time, and building it again for each case could take long.
            raise error.with_traceback(None)
        return self.of(node)

    def boolean(self, stops_at: bool, operands: list[ast.expr]) -> object:
        # Like Python, `and` and `or` give back an operand, not a bool, so
        # `(x or y) == 0` compares the operand itself.
        value: object = None
        for operand in operands:
            value = self.of(operand)
            if bool(value) is stops_at:
                break
        return value

    def display(self, node: ast.expr) -> object:
        """Return the value of a collection, slice or f-string."""
        match node:
            case ast.Tuple(elts=elements):
                return tuple([self.of(element) for element in elements])
            case ast.List(elts=elements):
                return [self.of(element) for element in elements]
            case ast.Set(elts=elements):
                return self.set_of(elements)
            case ast.Dict(keys=keys, values=values):
                return self.dictionary(keys, values)
            case ast.Slice(lower=lower, upper=upper, step=step):
                return slice(*(part and self.of(part) for part in (lower, upper, step)))
            case ast.JoinedStr(values=parts):
                return "".join([self.of(part) for part in parts])
            case ast.FormattedValue(
                value=part, conversion=conversion, format_spec=spec
            ):
                value = _CONVERSIONS[conversion](self.of(part))
                return format(value, self.of(spec) if spec else "")
        raise AssertionError(f"not an allowed node: {type(node).__name__}")

    # Python evaluates all elements of a small set or dict before it hashes any, but
    # adds those of a large one as it goes. That decides which of two errors comes
    # first.

    def set_of(self, elements: list[ast.expr]) -> set[object]:
        if len(elements) <= _STACK_LIMIT:
            found = [self.of(element) for element in elements]
            return set(found)
        return {self.of(element) for element in elements}

    def dictionary(
        self, keys: list[ast.expr | None], values: list[ast.expr]
    ) -> dict[object, object]:
        result: dict[object, object] = {}
        waiting: list[tuple[ast.expr, ast.expr]] = []
        for key, value in zip(keys, values):
            if key is None:
                self.add_items(result, waiting)
                waiting = []
                result = {**result, **self.of(value)}
                continue
            waiting.append((key, value))
            if 2 * (len(waiting) - 1) > _STACK_LIMIT:
                self.add_items(result, waiting)
                waiting = []
        self.add_items(result, waiting)
        return result

    def add_items(
        self, result: dict[object, object], items: list[tuple[ast.expr, ast.expr]]
    ) -> None:
        pairs = ((self.of(key), self.of(value)) for key, value in items)
        result.update(pairs if 2 * len(items) > _STACK_LIMIT else list(pairs))


class _Trial(_Values):
    def of(self, node: ast.expr) -> Any:
        if not (isinstance(node, ast.Call) and is_unknown_call(node)):
            return super().of(node)
        function = self.of(node.func)
        arguments = [self.of(argument) for argument in node.args]
        keywords = {}
        for keyword in node.keywords:
            if keyword.arg is None:
                raise MissingValue("**")  # the search never gives such a call a value
            keywords[keyword.arg] = self.of(keyword.value)
        if isinstance(function, StandIn):
            return function(*arguments, **keywords)
        if callable(function):
            raise MissingValue(type(function).__name__)  # only stand-ins ever run
        raise TypeError(f"'{type(function).__name__}' object is not callable")


class _Literals(_Values):
    """Values of literals alone, with a limit on all the text and items they build.

    Each operation has a limit already, but many of them in one part don't, and
    without this one `check` would build them where it used to answer yes or no.
    """

    def __init__(self) -> None:
        super().__init__({}, {}, {})
        self.size = 0

    def of(self, node: ast.expr) -> Any:
        value = super().of(node)
        if isinstance(node, ast.BinOp) and isinstance(value, (str, bytes, list, tuple)):
            self.size += len(value)
            if self.size > MAX_RESULT_SIZE:
                raise Undecided("a result is too large to compute")
        return value


def _given(values: Mapping[str, object], name: str) -> object:
    try:
        return values[name]
    except KeyError:
        raise MissingValue(name) from None


def _binary(op: ast.operator, left: Any, right: Any) -> object:
    if is_huge(op, left, right):
        raise Undecided("a result is too large to compute")
    return _BINARY[type(op)](left, right)
