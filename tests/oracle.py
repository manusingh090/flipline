"""An independent judge for Flipline's verdicts (SPEC.md section 12).

It answers one question, "do these two conditions ever disagree?", with Python's
own `eval` on values it makes up itself. It shares no code with Flipline.

Values are grouped before they are combined: two values of one variable that give
the same outcome on every comparison and truth test made of it cannot be told
apart by the conditions, so one of each group is enough. Every disagreement
reported was seen by running both whole conditions, never inferred from groups.
"""

import ast
import itertools
import math
import operator
import random
import string
import struct
import sys
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from types import CodeType, SimpleNamespace

Step = tuple[str, str | int]  # ("attr", "age") or ("key", "event")
Path = tuple[str, tuple[Step, ...]]

LOCAL = "_value"
MAX_COMBINATIONS = 3_000
MAX_OBJECTS = 400
MAX_LENGTH = 10_000
MAX_FREELY_MISSING = 4
MAX_ELEMENTS = 1_000
# Arithmetic on number literals larger than this stays opaque (SPEC.md section 13,
# `9**9**9`). The spec names no limit, so the grammar stays far below it.
MAX_BITS = 1_000_000
# Characters or items that finding a literal's error may build in all (NOTES.md).
MAX_BUILT = 1_000_000
FLOAT_TEXTS = {"inf": math.inf, "-inf": -math.inf, "nan": math.nan}
UNARY: dict[type[ast.unaryop], Callable[[object], object]] = {
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
    ast.Invert: operator.invert,
}
COMPARE: dict[type[ast.cmpop], Callable[[object, object], object]] = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}
OTHER_COMPARE: dict[type[ast.cmpop], Callable[[object, object], object]] = {
    ast.In: lambda item, container: item in container,  # type: ignore[operator]
    ast.NotIn: lambda item, container: item not in container,  # type: ignore[operator]
    ast.Is: operator.is_,
    ast.IsNot: operator.is_not,
}
CHAIN = COMPARE | OTHER_COMPARE
BINARY: dict[type[ast.operator], Callable[[object, object], object]] = {
    ast.MatMult: operator.matmul,
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
    ast.BitOr: operator.or_,
    ast.BitXor: operator.xor,
    ast.BitAnd: operator.and_,
}

ORDERING = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)
EQUALITY = (ast.Eq, ast.NotEq)
MIRROR: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Lt: ast.Gt,
    ast.Gt: ast.Lt,
    ast.LtE: ast.GtE,
    ast.GtE: ast.LtE,
    ast.Eq: ast.Eq,
    ast.NotEq: ast.NotEq,
    ast.Is: ast.Is,
    ast.IsNot: ast.IsNot,
}


class F(SimpleNamespace):
    """An object that counts as false, as in SPEC.md 4.9 and its replay `F(...)`."""

    def __bool__(self) -> bool:
        return False


@dataclass(frozen=True)
class Outcome:
    """What a condition did: gave a truth value, or raised."""

    value: bool | None
    error: str | None = None


@dataclass(frozen=True)
class Disagreement:
    values: dict[str, object]
    old: Outcome
    new: Outcome


@dataclass
class Variable:
    """A name, a step below it, or an unknown part, and how it is tested."""

    tests: dict[str, CodeType] = field(default_factory=dict)
    numbers: list[int | float] = field(default_factory=list)
    texts: list[str] = field(default_factory=list)
    lengths: list[int | float] = field(default_factory=list)
    children: dict[Step, "Variable"] = field(default_factory=dict)
    yes_no_only: bool = False
    measured: bool = False  # used as `len(...)`
    in_set: bool = False  # looked up itself in a set literal, `{}` or `set()`
    sampled: bool = False  # `distinct_values` left out some of its objects


# --- running conditions ------------------------------------------------------


def run(code: CodeType, values: dict[str, object]) -> Outcome:
    try:
        names = {"__builtins__": {}, "len": len, "set": set, "float": float}
        names["bool"] = bool
        return Outcome(bool(eval(code, names, values)))
    except (
        TypeError,
        AttributeError,
        LookupError,
        ArithmeticError,
        ValueError,
    ) as error:
        return Outcome(None, type(error).__name__)


def real_outcome(text: str, values: dict[str, object]) -> Outcome:
    """Run an unmodified condition in real Python."""
    return run(compile(text.strip(), "<condition>", "eval"), values)


def rebuild(replay: str) -> object:
    """The value a replay text stands for (SPEC.md section 6.3)."""
    names = {"N": SimpleNamespace, "F": F, "float": float, "object": object}
    names |= {"set": set, "range": range}
    return eval(replay, {"__builtins__": {}, **names}, {})


# --- reading conditions ------------------------------------------------------


class NotANumber(Exception):
    """A part that is not made of number literals alone, or is too large."""


def literal(node: ast.expr) -> tuple[bool, object]:
    """Whether the node is a section 3 literal, and its value.

    `float("inf")`, `float("-inf")`, `float("nan")` and arithmetic on number
    literals stand for their value, unless they raise, are too large or complex
    (section 13). Python makes a new NaN for each `float("nan")` it runs, so the
    value is used for borders and chain steps, never for identity.
    """
    if isinstance(node, ast.Constant):
        known = isinstance(node.value, (bool, int, float, str, type(None)))
        return known, node.value
    try:
        value = number(node)
    except (NotANumber, ArithmeticError, TypeError, ValueError):
        return False, None
    return is_number(value), value


def number(node: ast.expr) -> object:
    """The value of a part made only of number literals, or `NotANumber`."""
    if isinstance(node, ast.Constant) and is_number(node.value):
        return node.value
    if is_float_call(node):
        return FLOAT_TEXTS[node.args[0].value]  # type: ignore[attr-defined]
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY:
        return UNARY[type(node.op)](number(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in BINARY:
        left, right = number(node.left), number(node.right)
        if _too_large(node.op, left, right):
            raise NotANumber
        return BINARY[type(node.op)](left, right)
    raise NotANumber


def is_float_call(node: ast.expr) -> bool:
    """`float("inf")`, `float("-inf")` or `float("nan")`."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "float"
        and len(node.args) == 1
        and not node.keywords
        and isinstance(node.args[0], ast.Constant)
        and node.args[0].value in FLOAT_TEXTS
    )


def _too_large(op: ast.operator, left: object, right: object) -> bool:
    if isinstance(left, int) and isinstance(right, int):
        if isinstance(op, ast.Pow) and right > 0:
            return right * max(abs(left).bit_length() - 1, 0) > MAX_BITS
        if isinstance(op, ast.LShift):
            return right > MAX_BITS
    return False


class TooLarge(Exception):
    """A literal operand too large to compute, which stays opaque (section 13)."""


def literal_error(node: ast.expr) -> str | None:
    """The error that a literal operand always raises (section 3), or None.

    It is found in Python's own order, so `[1 / 0, 9 ** 9 ** 9]` raises before it
    gets too large. A part too large to compute never counts: `9 ** 9 ** 9`, or
    more than `MAX_BUILT` characters or items made by binary operators in all.
    """
    if not _is_literal_shape(node):
        return None
    try:
        _evaluate(node, [0])
    except TooLarge:
        return None
    except (ArithmeticError, TypeError, ValueError) as error:
        return type(error).__name__
    return None


def _is_literal_shape(node: ast.expr) -> bool:
    """Constants, unary and binary operators, collections and comparisons of these."""
    if isinstance(node, ast.Constant) or is_float_call(node):
        return True
    if isinstance(node, ast.UnaryOp):
        return _is_literal_shape(node.operand)
    if isinstance(node, ast.BinOp):
        return _is_literal_shape(node.left) and _is_literal_shape(node.right)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(map(_is_literal_shape, node.elts))
    if isinstance(node, ast.Dict):
        keys = [key for key in node.keys if key is not None]  # None: `**` unpacking
        return len(keys) == len(node.keys) and all(
            map(_is_literal_shape, (*keys, *node.values))
        )
    if isinstance(node, ast.Compare):
        return all(map(_is_literal_shape, (node.left, *node.comparators)))
    return False


def _evaluate(node: ast.expr, built: list[int]) -> object:
    """A literal operand's value, computed step by step in Python's order."""
    if isinstance(node, ast.Constant):
        return node.value
    if is_float_call(node):
        return FLOAT_TEXTS[node.args[0].value]  # type: ignore[attr-defined]
    if isinstance(node, ast.UnaryOp):
        operand = _evaluate(node.operand, built)
        if isinstance(node.op, ast.Not):
            return not operand
        return UNARY[type(node.op)](operand)
    if isinstance(node, ast.BinOp):
        left, right = _evaluate(node.left, built), _evaluate(node.right, built)
        if _too_large(node.op, left, right):
            raise TooLarge
        size = _made_size(node.op, left, right)  # counted before it is made
        _count(built, size or 0)
        result = BINARY[type(node.op)](left, right)
        if size is None and isinstance(result, SEQUENCES):
            _count(built, len(result))
        return result
    if isinstance(node, ast.Dict):
        pairs = [
            (_evaluate(key, built), _evaluate(value, built))  # type: ignore[arg-type]
            for key, value in zip(node.keys, node.values, strict=True)
        ]
        return dict(pairs)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        items = [_evaluate(element, built) for element in node.elts]
        return {ast.Tuple: tuple, ast.List: list, ast.Set: set}[type(node)](items)
    assert isinstance(node, ast.Compare)
    left = _evaluate(node.left, built)
    for op, comparator in zip(node.ops, node.comparators, strict=True):
        right = _evaluate(comparator, built)
        if not CHAIN[type(op)](left, right):
            return False
        left = right
    return True


SEQUENCES = (str, bytes, list, tuple)


def _made_size(op: ast.operator, left: object, right: object) -> int | None:
    """The length of the text, bytes, list or tuple that `+` or `*` would make."""
    if isinstance(op, ast.Mult):
        for sequence, times in ((left, right), (right, left)):
            if isinstance(sequence, SEQUENCES) and isinstance(times, int):
                return len(sequence) * max(times, 0)
    if (
        isinstance(op, ast.Add)
        and isinstance(left, SEQUENCES)
        and type(left) is type(right)
    ):
        return len(left) + len(right)  # type: ignore[arg-type]
    return None


def _count(built: list[int], size: int) -> None:
    built[0] += size
    if built[0] > MAX_BUILT:
        raise TooLarge


def is_literal_operand(node: ast.expr) -> bool:
    """Whether a part has no names, calls or arithmetic, so its value is known.

    SPEC.md 3.1: constants, unary minus, `not`, tuples, lists, sets, dicts and
    comparisons of these are evaluated exactly, errors included. "Constants" is
    read as the literals of section 3, which take in arithmetic on numbers and
    `float("inf")` or `float("nan")` when they have a value.
    """
    if literal(node)[0]:
        return True
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (bool, int, float, str, type(None)))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.Not)):
        return is_literal_operand(node.operand)
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return all(map(is_literal_operand, node.elts))
    if isinstance(node, ast.Dict):
        keys = [key for key in node.keys if key is not None]  # None: `**` unpacking
        return len(keys) == len(node.keys) and all(
            map(is_literal_operand, (*keys, *node.values))
        )
    if isinstance(node, ast.Compare):
        return all(map(is_literal_operand, (node.left, *node.comparators)))
    return False


def is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_nan(value: object) -> bool:
    return isinstance(value, float) and math.isnan(value)


def is_fraction(value: object) -> bool:
    return isinstance(value, float) and math.isfinite(value) and not value.is_integer()


def is_empty_set(node: ast.expr | None, calls: bool = True) -> bool:
    """`{}` or `set()`, which section 3 reads as a set literal with no elements.

    Python itself does not: `{}` is a dict, so a set is unhashable in it, while
    `set()` and set literals look a set up as a frozenset. Without `calls`,
    `set()` is left out: in a pair that also uses `set` as a name it calls that
    name, so it stays an unknown call (NOTES.md).
    """
    if isinstance(node, ast.Dict):
        return not node.keys
    return (
        calls
        and isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "set"
        and not node.args
        and not node.keywords
    )


def elements(node: ast.expr, calls: bool = True) -> list[ast.expr] | None:
    """What a container that `in` may look in holds, or None for anything else."""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return node.elts
    return [] if is_empty_set(node, calls) else None


def names_set(tree: ast.expr) -> bool:
    """Whether `set` is a name of the condition, other than a function called."""
    return is_variable(tree, "set")


def is_variable(tree: ast.expr, name: str) -> bool:
    """Whether the name occurs in the condition other than as a function called."""
    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    return any(
        isinstance(node, ast.Name) and node.id == name and id(node) not in called
        for node in ast.walk(tree)
    )


def is_bool_call(node: ast.expr) -> bool:
    """`bool(<operand>)`, which stands for the operand in a yes/no position (3)."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "bool"
        and len(node.args) == 1
        and not isinstance(node.args[0], ast.Starred)
        and not node.keywords
    )


def path(node: ast.expr) -> Path | None:
    """The root name and steps of a reference, or None for anything else."""
    if isinstance(node, ast.Name):
        return node.id, ()
    if isinstance(node, ast.Attribute):
        above = path(node.value)
        return above and (above[0], (*above[1], ("attr", node.attr)))
    if isinstance(node, ast.Subscript):
        key = literal(node.slice)[1]
        above = path(node.value)
        if above and isinstance(key, (str, int)) and not isinstance(key, bool):
            return above[0], (*above[1], ("key", key))
    return None


def measured(node: ast.expr) -> Path | None:
    """The reference inside `len(<reference>)`."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "len"
        and len(node.args) == 1
        and not node.keywords
    ):
        return path(node.args[0])
    return None


def unknown_key(node: ast.expr) -> str:
    """The text that decides whether two unknown parts are the same (3.1)."""
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        left, right = node.left, node.comparators[0]
        mirrored = MIRROR.get(type(node.ops[0]))
        both_literal = literal(left)[0] and literal(right)[0]
        if mirrored and not both_literal and ast.unparse(left) > ast.unparse(right):
            node = ast.Compare(left=right, ops=[mirrored()], comparators=[left])
    return ast.unparse(node)


class Pair:
    """Two conditions, their variables, and runnable forms of both.

    Unknown calls and opaque parts are replaced by plain names, because section
    4.8 assumes each gives one fixed answer and never raises. Operands made only
    of literals (3.1) are kept, so that real Python evaluates them, and so are
    `if`-expressions where a yes/no is asked. A chain that section 3 reads as its
    steps is written as them.
    """

    def __init__(self, old: str, new: str) -> None:
        self.variables: dict[str, Variable] = {}
        self.unknowns: dict[str, str] = {}
        self.spellings: dict[str, set[str]] = {}  # per unknown key
        self.uses: dict[str, dict[str, CodeType]] = {}  # per root name
        self.orders_a_name = False  # a reference ordered against a number (5.4)
        self.if_expressions: list[str] = []  # where a yes/no is asked (section 3)
        self.split_chains: list[str] = []  # read as their steps joined with `and`
        parsed = [ast.parse(text.strip(), mode="eval").body for text in (old, new)]
        self.empty_set_calls = not any(map(names_set, parsed))
        self.bool_calls = not any(is_variable(tree, "bool") for tree in parsed)
        self.trees = (self._condition(parsed[0]), self._condition(parsed[1]))
        self.old, self.new = map(compiled, self.trees)

    def _condition(self, node: ast.expr) -> ast.expr:
        if self.bool_calls and is_bool_call(node):
            # Run as written, so real Python gives the truth value and its error.
            inside = self._condition(node.args[0])  # type: ignore[attr-defined]
            return ast.Call(ast.Name("bool", ast.Load()), [inside], [])
        if isinstance(node, ast.BoolOp):
            parts = [self._condition(part) for part in node.values]
            return ast.BoolOp(op=node.op, values=parts)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            return ast.UnaryOp(op=node.op, operand=self._condition(node.operand))
        if isinstance(node, ast.IfExp):
            # Each part is a yes/no of its own; real Python takes only one branch.
            self.if_expressions.append(ast.unparse(node))
            parts = [self._condition(n) for n in (node.test, node.body, node.orelse)]
            return ast.IfExp(test=parts[0], body=parts[1], orelse=parts[2])
        if is_literal_operand(node):
            return node  # run as written: Python's own value, or its error
        if isinstance(node, ast.Compare) and _is_modelled(node, self.empty_set_calls):
            return self._comparison(node)
        if isinstance(node, ast.Compare):
            place = _raising_place(node)
            if place is not None:
                return self._raising(node, place)
            split = steps(node)
            if split is not None:
                self.split_chains.append(ast.unparse(node))
                return self._condition(ast.BoolOp(op=ast.And(), values=split))
        if path(node) or measured(node):
            self._test(node, lambda term: term)
            return node
        return self._unknown(node, yes_no_only=True)

    def _comparison(self, node: ast.Compare) -> ast.expr:
        terms = [node.left, *node.comparators]
        looked_in = [isinstance(op, (ast.In, ast.NotIn)) for op in node.ops]
        reached = len(terms)
        links = zip(terms, node.ops, terms[1:], looked_in, strict=False)
        for place, (left, op, right, membership) in enumerate(links):
            step = _literal_step(left, op, right)
            if step is not None:
                if not step:  # Python evaluates nothing after a false step
                    reached = place + 2
                    break
                continue
            if isinstance(op, ORDERING) and path(left if _is_term(left) else right):
                self.orders_a_name = True
            if _is_term(left) and _is_term(right) and not membership:
                self._test(left, lambda term, op=op: _compare(term, op, term))
            elif _is_term(left):
                self._test(
                    left,
                    lambda term, op=op, right=right: _compare(term, op, right),
                    right,
                )
            else:
                self._test(
                    right,
                    lambda term, op=op, left=left: _compare(left, op, term),
                    left,
                )
        # `set()` looked in is the empty set of section 3, not an unknown call.
        replaced = [
            self._unknown(term, yes_no_only=False)
            if _is_unknown_call(term) and not container and place < reached
            else term
            for place, (term, container) in enumerate(
                zip(terms, [False, *looked_in], strict=True)
            )
        ]
        return ast.Compare(left=replaced[0], ops=node.ops, comparators=replaced[1:])

    def _raising(self, node: ast.Compare, place: int) -> ast.expr:
        """A comparison that reaches a literal operand that raises (section 3).

        Python evaluates the operands before it, and the links between them, then
        raises. The references after it are never evaluated, but get candidates
        all the same, as every reference in the pair does (NOTES.md).
        """
        terms = [node.left, *node.comparators]
        raising = terms[place]
        if place > 1:
            head = ast.Compare(terms[0], node.ops[: place - 1], terms[1:place])
            done = self._comparison(head)
            terms[:place] = [done.left, *done.comparators]
        elif place == 1:
            op = node.ops[0]
            terms[0] = self._beside_error(
                terms[0], lambda term: _compare(term, op, raising)
            )
        for index in range(place + 1, len(terms)):
            terms[index] = self._beside_error(
                terms[index],
                lambda term, op=node.ops[index - 1]: _compare(raising, op, term),
            )
        return ast.Compare(terms[0], node.ops, terms[1:])

    def _beside_error(
        self, term: ast.expr, build: Callable[[ast.expr], ast.expr]
    ) -> ast.expr:
        """An operand next to a literal that raises, which only has to exist.

        Just before it, only whether it can be evaluated counts: a missing
        attribute or key, or `len()` of something without a length, raises first.
        """
        if _is_unknown_call(term):
            return self._unknown(term, yes_no_only=False)
        if measured(term):
            self._test(term, build)
        elif reference := path(term):
            self._find(reference)
            use = build(term)
            uses = self.uses.setdefault(reference[0], {})
            uses.setdefault(ast.unparse(use), compiled(use))
        return term

    def _unknown(self, node: ast.expr, yes_no_only: bool) -> ast.expr:
        key = unknown_key(node)
        self.spellings.setdefault(key, set()).add(ast.unparse(node))
        name = self.unknowns.setdefault(key, f"_unknown_{len(self.unknowns)}")
        if name not in self.variables:
            self.variables[name] = Variable(yes_no_only=yes_no_only)
        variable = self.variables[name]
        variable.yes_no_only = variable.yes_no_only and yes_no_only
        if yes_no_only:
            _add_test(variable, ast.Name(LOCAL, ast.Load()))
        return ast.Name(name, ast.Load())

    def _test(self, term: ast.expr, build, other: ast.expr | None = None) -> None:
        """Record one use of a term, rewritten as a test of that term alone."""
        local: ast.expr = ast.Name(LOCAL, ast.Load())
        inside = measured(term)
        if _is_unknown_call(term):
            self._unknown(term, yes_no_only=False)
            variable = self.variables[self.unknowns[unknown_key(term)]]
        else:
            reference = inside or path(term)
            variable = self._find(reference)
            use = build(term)
            uses = self.uses.setdefault(reference[0], {})
            uses.setdefault(ast.unparse(use), compiled(use))
        looked_in_set = isinstance(other, ast.Set) or is_empty_set(
            other, self.empty_set_calls
        )
        if looked_in_set and not inside:
            variable.in_set = True
        if inside:
            variable.measured = True
            local = ast.Call(ast.Name("len", ast.Load()), [local], [])
        _add_test(variable, build(local))
        for value in literals_of(other):
            if inside and isinstance(value, (int, float)):
                variable.lengths.append(value)
            elif is_number(value):
                variable.numbers.append(value)  # type: ignore[arg-type]
            elif isinstance(value, str):
                variable.texts.append(value)

    def _find(self, reference: Path | None) -> Variable:
        assert reference is not None
        root, steps = reference
        variable = self.variables.setdefault(root, Variable())
        for step in steps:
            variable = variable.children.setdefault(step, Variable())
        return variable


def _is_unknown_call(node: ast.expr) -> bool:
    return isinstance(node, ast.Call) and not measured(node) and not literal(node)[0]


def _is_term(node: ast.expr) -> bool:
    return path(node) is not None or (
        isinstance(node, ast.Call) and not literal(node)[0]
    )


def _literal_step(left: ast.expr, op: ast.cmpop, right: ast.expr) -> bool | None:
    """A chain's step between two literals, decided at once (section 3).

    None if it is no such step; raises if Python raises on it.
    """
    if not isinstance(op, (*ORDERING, *EQUALITY)):
        return None
    (left_known, one), (right_known, other) = literal(left), literal(right)
    if not (left_known and right_known):
        return None
    return bool(COMPARE[type(op)](one, other))


def _is_modelled(node: ast.Compare, empty_set_calls: bool) -> bool:
    terms = [node.left, *node.comparators]
    links = list(zip(terms, node.ops, terms[1:], strict=False))
    for place, link in enumerate(links):
        try:
            step = _literal_step(*link)
        except TypeError:
            return False  # not modelled whole, but maybe as its steps
        if step is False:
            links = links[:place]  # never evaluated after a false step
            break
    if len(links) == 1 and len(node.ops) == 1:
        left, op, right = links[0]
        if isinstance(op, (ast.In, ast.NotIn)):
            inside = elements(right, empty_set_calls)
            return (
                _is_term(left)
                and inside is not None
                and len(inside) <= MAX_ELEMENTS
                and all(literal(element)[0] for element in inside)
            )
        if isinstance(op, (ast.Is, ast.IsNot)):
            known, value = literal(right)
            return _is_term(left) and known and isinstance(value, (bool, type(None)))
    return all(
        _literal_step(*link) is not None or _is_modelled_link(*link) for link in links
    )


def _raising_place(node: ast.Compare) -> int | None:
    """Where a comparison reaches a literal operand that always raises (section 3).

    It counts only if every other operand is a reference, an unknown call or made
    of literals, and the links before it are modelled (NOTES.md): the value model
    has no values for `x + 1`, nor for `a < b`. A chain with `in` or `is` is no
    comparison of section 3, though its steps may be (`steps`). None if it does not
    count.
    """
    terms = [node.left, *node.comparators]
    place = next((i for i, term in enumerate(terms) if literal_error(term)), None)
    plain = all(isinstance(op, (*ORDERING, *EQUALITY)) for op in node.ops)
    if place is None or not (plain or len(node.ops) == 1):
        return None
    for index, term in enumerate(terms):
        known = path(term) or measured(term) or _is_unknown_call(term)
        if index > place and not (known or _is_literal_shape(term)):
            return None
        if index >= place:
            continue
        if not (known or is_literal_operand(term)):
            return None
        if index:
            link = (terms[index - 1], node.ops[index - 1], term)
            try:
                step = _literal_step(*link)
            except TypeError:
                return None  # raises there, before reaching it
            if step is False or (step is None and not _is_modelled_link(*link)):
                return None
    return place


def steps(node: ast.Compare) -> list[ast.expr] | None:
    """A chain that has a step outside the rules, as its steps (SPEC.md 3).

    Only where every middle operand is a reference, a literal or `len()` of a
    reference, which gives the same value each time: the chain evaluates it once,
    its steps once each. Asked only of chains that are neither modelled whole nor
    reach a literal operand that raises. None if the chain stays one opaque part.
    """
    middle = node.comparators[:-1]
    if not middle or not all(
        path(term) or measured(term) or literal(term)[0] for term in middle
    ):
        return None
    terms = [node.left, *node.comparators]
    return [
        _compare(left, op, right)
        for left, op, right in zip(terms, node.ops, terms[1:], strict=False)
    ]


def _is_modelled_link(left: ast.expr, op: ast.cmpop, right: ast.expr) -> bool:
    same = ast.dump(left) == ast.dump(right)
    if isinstance(op, EQUALITY) and _is_term(left) and same:
        return True
    for term, other in ((left, right), (right, left)):
        known, value = literal(other)
        if _is_term(term) and known:
            return isinstance(op, EQUALITY) or (
                isinstance(op, ORDERING) and is_number(value)
            )
    return False


def literals_of(node: ast.expr | None) -> Iterator[object]:
    if node is None:
        return
    inside = elements(node)
    for element in [node] if inside is None else inside:
        yield literal(element)[1]


def _compare(left: ast.expr, op: ast.cmpop, right: ast.expr) -> ast.expr:
    return ast.Compare(left=left, ops=[op], comparators=[right])


def _add_test(variable: Variable, node: ast.expr) -> None:
    variable.tests.setdefault(ast.unparse(node), compiled(node))


def compiled(node: ast.expr) -> CodeType:
    tree = ast.fix_missing_locations(ast.Expression(body=node))
    return compile(tree, "<condition>", "eval")


# --- making values -----------------------------------------------------------


def plain_values(variable: Variable, rng: random.Random) -> list[object]:
    """Values of every ordinary type, crowded around the variable's literals."""
    values: list[object] = [None, True, False, 0, 1, -1, 0.0, -0.0, 0.5, 2, 1.5]
    values += [math.inf, -math.inf, math.nan, object()]
    values += ["", "a", _text(rng, 1), _text(rng, rng.randint(2, 12))]
    values += [SimpleNamespace(), SimpleNamespace(**{_text(rng, 4): 1}), set(), {1}]
    values += [F(), F(**{_text(rng, 4): 1})]
    values += [{}, {_text(rng, 4): 0}, {rng.randint(2, 99): None}]
    values += _numbers(variable.numbers, rng)
    for text in variable.texts:
        values += [text, text + "b", text[:-1], text.upper(), _text(rng, len(text))]
    lengths = {0, 1, 2, rng.randint(3, 9)}
    for length in variable.lengths:
        if -1 <= length <= MAX_LENGTH:
            near = math.floor(length)
            lengths |= {near - 1, near, near + 1, near + 2}
    for size in sorted(size for size in lengths if size >= 0):
        values += ["a" * size, _text(rng, size), [0] * size, (0,) * size]
        values.append(dict.fromkeys(range(size), 0))
    return values


def _numbers(literals: list[int | float], rng: random.Random) -> list[object]:
    values: list[object] = [rng.randint(-20, 20), rng.uniform(-20, 20)]
    values += [rng.choice((-1, 1)) * rng.getrandbits(bits) for bits in (64, 1100, 2000)]
    values += struct.unpack("<d", rng.randbytes(8))
    for number in literals:
        values += [number, number - 1, number + 1]
        if isinstance(number, float) and math.isfinite(number):
            values += [math.floor(number), math.ceil(number)]
        if isinstance(number, float) and math.isinf(number):
            # Ints past the largest float lie between it and infinity.
            largest = int(sys.float_info.max) * (1 if number > 0 else -1)
            values += [largest, largest + 1, largest - 1, largest * 10**10]
        try:
            near = float(number)
        except OverflowError:
            continue
        values += [near, near - 0.5, near + 0.5]
        values += [math.nextafter(near, -math.inf), math.nextafter(near, math.inf)]
    borders = sorted({number for number in literals if not is_nan(number)})
    for low, high in itertools.pairwise(borders):
        if isinstance(low, int) and isinstance(high, int):
            values.append((low + high) // 2)
        try:
            values.append(low / 2 + high / 2)
        except OverflowError:
            continue
    return values


def _text(rng: random.Random, size: int) -> str:
    return "".join(rng.choices(string.ascii_lowercase, k=size))


def distinct_values(variable: Variable, rng: random.Random) -> list[object]:
    """One value for each way the variable can behave under its own tests."""
    if variable.yes_no_only:
        return [True, False]
    plain = plain_values(variable, rng)
    if not variable.children:
        return _one_per_behaviour(variable, plain)
    plain = [value for value in plain if _is_modelled_parent(variable, value)]
    return _one_per_behaviour(variable, plain) + _objects(variable, rng)


def _one_per_behaviour(variable: Variable, values: Iterable[object]) -> list[object]:
    tests = list(variable.tests.values())
    tests += [compiled(_step(step)) for step in variable.children]
    groups: dict[tuple[Outcome, ...], object] = {}
    # NaN or a fraction stands for a group only if every value tried in it is one.
    for value in sorted(values, key=lambda value: is_nan(value) or is_fraction(value)):
        behaviour = tuple(run(test, {LOCAL: value}) for test in tests)
        groups.setdefault(behaviour, value)
    return list(groups.values())


def _step(step: Step) -> ast.expr:
    kind, name = step
    local = ast.Name(LOCAL, ast.Load())
    if kind == "attr":
        return ast.Attribute(local, str(name), ast.Load())
    return ast.Subscript(local, ast.Constant(name), ast.Load())


def _is_modelled_parent(variable: Variable, value: object) -> bool:
    """Leave out what sections 4.6 and 4.7 say is not covered."""
    indexed = any(isinstance(name, int) for _, name in variable.children)
    if indexed and isinstance(value, (list, tuple, str)):
        return False  # IndexError is not modelled
    if len(variable.children) <= MAX_FREELY_MISSING:
        return True
    # Of the objects and dicts missing most children, only `{}` is a candidate.
    return not isinstance(value, SimpleNamespace) and not (
        isinstance(value, dict) and value
    )


def _objects(variable: Variable, rng: random.Random) -> list[object]:
    """Objects or dicts with the variable's children present or missing."""
    found: list[object] = []
    for kind in ("attr", "key"):
        steps = [step for step in variable.children if step[0] == kind]
        if not steps:
            continue
        made = len(found)
        choices = [
            [
                (step[1], value)
                for value in distinct_values(variable.children[step], rng)
            ]
            for step in steps
        ]
        variable.sampled |= len(steps) > MAX_FREELY_MISSING
        for missing in missing_patterns(len(steps)):
            kept = [c for i, c in enumerate(choices) if i not in missing]
            size = math.prod(len(options) for options in kept)
            variable.sampled |= size > MAX_OBJECTS // (len(missing) + 1)
            for items in _combinations(kept, MAX_OBJECTS // (len(missing) + 1), rng):
                found.append(_build(kind, dict(items)))
                if not kept:
                    found.append(_build(kind, {"unrelated": 1}))
        if kind == "attr" and _tells_truth(variable):
            found += [F(**vars(value)) for value in found[made:]]
    return found


def _tells_truth(variable: Variable) -> bool:
    """Whether some use of the variable itself tells a false object from a true one.

    If none does, an object that counts as false behaves like its plain twin.
    """
    tests = variable.tests.values()
    return any(
        run(test, {LOCAL: SimpleNamespace()}) != run(test, {LOCAL: F()})
        for test in tests
    )


def missing_patterns(count: int) -> Iterator[tuple[int, ...]]:
    most = count if count <= MAX_FREELY_MISSING else 1
    for size in range(most + 1):
        yield from itertools.combinations(range(count), size)


def _build(kind: str, items: dict[str | int, object]) -> object:
    if kind == "key":
        return items
    return SimpleNamespace(**{str(name): value for name, value in items.items()})


def _combinations(
    choices: list[list], limit: int, rng: random.Random
) -> Iterator[tuple]:
    """Every combination when there are few enough, otherwise a random sample."""
    if math.prod(len(options) for options in choices) <= limit:
        yield from itertools.product(*choices)
    else:
        for _ in range(limit):
            yield tuple(rng.choice(options) for options in choices)


# --- judging -----------------------------------------------------------------


class Search:
    """The disagreements between two conditions, one for each way to reach one."""

    def __init__(self, old: str, new: str, limit: int = MAX_COMBINATIONS) -> None:
        self.pair = pair = Pair(old, new)
        self.rng = random.Random(f"{old}\0{new}")
        self.limit = limit
        self.choices = [
            distinct_values(variable, self.rng) for variable in pair.variables.values()
        ]
        size = math.prod(len(options) for options in self.choices)
        sampled = any(v.sampled for root in pair.variables.values() for v in _all(root))
        self.complete = size <= limit and not sampled

    def __iter__(self) -> Iterator[Disagreement]:
        """Values are named by root name or by the text of the unknown part."""
        pair = self.pair
        labels = {name: key for key, name in pair.unknowns.items()}
        names = [labels.get(name, name) for name in pair.variables]
        for chosen in _combinations(self.choices, self.limit, self.rng):
            values = dict(zip(pair.variables, chosen, strict=True))
            before, after = run(pair.old, values), run(pair.new, values)
            if before != after:
                yield Disagreement(dict(zip(names, chosen, strict=True)), before, after)


def _all(variable: Variable) -> Iterator[Variable]:
    yield variable
    for child in variable.children.values():
        yield from _all(child)


def find_disagreement(old: str, new: str) -> Disagreement | None:
    """An input on which the two conditions differ, or None if none was found."""
    return next(iter(Search(old, new)), None)


def same_condition(old: str, new: str) -> bool:
    """Whether the two sides are one condition as section 3 reads them.

    Unknown parts already match by normalised text. On the values of section 4,
    `bool()` where a yes/no is asked gives what its operand gives, a chain whose
    middle operands are references, literals or `len()` of one gives what its
    steps joined with `and` give, `(a and b) and c` runs as `a and b and c`, and
    a literal stands for its value. A comparison is not read the other way
    round: 3.1 calls that an assumption.
    """
    pair = Pair(old, new)
    old_tree, new_tree = (_as_read(tree, pair.bool_calls) for tree in pair.trees)
    return ast.dump(old_tree) == ast.dump(new_tree)


def _as_read(node: ast.expr, bool_calls: bool) -> ast.expr:
    def read(node: ast.expr) -> ast.expr:
        return _as_read(node, bool_calls)

    if bool_calls and is_bool_call(node):
        return read(node.args[0])  # type: ignore[attr-defined]
    if isinstance(node, ast.BoolOp):
        parts: list[ast.expr] = []
        for part in map(read, node.values):
            nested = isinstance(part, ast.BoolOp) and type(part.op) is type(node.op)
            parts += part.values if nested else [part]  # type: ignore[attr-defined]
        return ast.BoolOp(op=node.op, values=parts)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return ast.UnaryOp(op=node.op, operand=read(node.operand))
    if isinstance(node, ast.IfExp):
        test, body, orelse = map(read, (node.test, node.body, node.orelse))
        return ast.IfExp(test=test, body=body, orelse=orelse)
    if isinstance(node, ast.Compare) and (split := steps(node)) is not None:
        return read(ast.BoolOp(op=ast.And(), values=split))
    return _as_values(node)


def _as_values(node: ast.expr) -> ast.expr:
    """Section 3 literals as the values they stand for: `60 * 60` is `3600`.

    `ast.dump` then tells values apart by `repr`, so NaN is NaN, and `0`, `0.0`,
    `-0.0` and `False` stay apart. Arithmetic that raises or is too large has no
    value and stays as written, inside too: `1 / (2 - 2)` is not `1 / 0`.
    """
    known, value = literal(node)
    if known:
        return ast.Constant(value=value)
    arithmetic = isinstance(node, ast.BinOp) or (
        isinstance(node, ast.UnaryOp) and not isinstance(node.op, ast.Not)
    )
    if arithmetic and _is_literal_shape(node):
        return node
    parts: dict[str, object] = {}
    for name, part in ast.iter_fields(node):
        if isinstance(part, ast.expr):
            part = _as_values(part)
        elif isinstance(part, list):
            part = [_as_values(p) if isinstance(p, ast.expr) else p for p in part]
        parts[name] = part
    return type(node)(**parts)


def unknown_calls(old: str, new: str) -> set[str]:
    """The unknown calls of a pair (section 4.8), also those inside opaque parts.

    Section 3 gives these a meaning, so they are no unknown calls: `len()` of a
    reference, `bool()` where a yes/no is asked, `float("inf")`, `float("-inf")`
    and `float("nan")`, and `set()` looked in. `bool` and `set` used as names of
    the pair make their calls unknown again.
    """
    trees = [ast.parse(text.strip(), mode="eval").body for text in (old, new)]
    bool_calls = not any(is_variable(tree, "bool") for tree in trees)
    set_calls = not any(map(names_set, trees))
    found = set()
    for tree in trees:
        known = {id(node) for node in _yes_no_bool_calls(tree)} if bool_calls else set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare):
                for op, right in zip(node.ops, node.comparators, strict=True):
                    if isinstance(op, (ast.In, ast.NotIn)):
                        known |= (
                            {id(right)} if is_empty_set(right, set_calls) else set()
                        )
        found |= {
            ast.unparse(node)
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and id(node) not in known
            and _is_unknown_call(node)
        }
    return found


def _yes_no_bool_calls(node: ast.expr) -> Iterator[ast.expr]:
    if is_bool_call(node):
        yield node
        yield from _yes_no_bool_calls(node.args[0])  # type: ignore[attr-defined]
    elif isinstance(node, ast.BoolOp):
        for part in node.values:
            yield from _yes_no_bool_calls(part)
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        yield from _yes_no_bool_calls(node.operand)
    elif isinstance(node, ast.IfExp):
        for part in (node.test, node.body, node.orelse):
            yield from _yes_no_bool_calls(part)


def loose_identities(old: str, new: str) -> set[str]:
    """Comparisons with `is` or `is not` and no `None`, `True` or `False` beside it.

    Whether two numbers or texts are one object depends on the Python that runs
    them, while the values tried before `MAYBE` give an answer that does not
    depend on the computer (SPEC.md 5.4), so they never settle these.
    """
    found = set()
    for text in (old, new):
        for node in ast.walk(ast.parse(text.strip(), mode="eval")):
            if not isinstance(node, ast.Compare):
                continue
            terms = [node.left, *node.comparators]
            for left, op, right in zip(terms, node.ops, terms[1:], strict=False):
                plain = not (_is_singleton(left) or _is_singleton(right))
                if isinstance(op, (ast.Is, ast.IsNot)) and plain:
                    found.add(ast.unparse(node))
    return found


def mixed_names(old: str, new: str) -> set[str]:
    """Names used on their own and with an attribute or key, or with both kinds of
    step: SPEC.md 5.4 tries no values for such a pair."""
    uses: dict[str, set[str]] = {}
    for text in (old, new):
        tree = ast.parse(text.strip(), mode="eval")
        called = {
            id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)
        }
        stepped = {
            id(node.value): "attr" if isinstance(node, ast.Attribute) else "key"
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute | ast.Subscript)
        }
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and id(node) not in called:
                uses.setdefault(node.id, set()).add(stepped.get(id(node), "alone"))
    return {name for name, kinds in uses.items() if len(kinds) > 1}


def stand_in_functions(old: str, new: str) -> tuple[set[str], set[str]]:
    """The functions SPEC.md 5.4 gives a stand-in, and the unknown calls it can't.

    A stand-in goes to a function that is a name or a path of attribute and
    constant-key steps, whose first name is no built-in, called without `**`, and
    neither used as a value nor given steps of its own anywhere in the pair, and
    only if each condition makes the same calls as the other, by their text.
    """
    import builtins

    unknown = unknown_calls(old, new)
    trees = [ast.parse(text.strip(), mode="eval").body for text in (old, new)]
    functions: set[str] = set()
    refused: set[str] = set()
    values: set[str] = set()
    for tree in trees:
        called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        for node in ast.walk(tree):
            reference = path(node) if isinstance(node, ast.expr) else None
            if reference and id(node) not in called:
                values.add(ast.unparse(node))
            if not isinstance(node, ast.Call) or ast.unparse(node) not in unknown:
                continue
            reference = path(node.func)
            plain = reference is not None and reference[0] not in dir(builtins)
            if plain and all(keyword.arg is not None for keyword in node.keywords):
                functions.add(ast.unparse(node.func))
            else:
                refused.add(ast.unparse(node))
    texts = [
        {ast.unparse(n) for n in ast.walk(tree) if ast.unparse(n) in unknown}
        for tree in trees
    ]
    if texts[0] != texts[1]:
        return set(), refused | texts[0] | texts[1]
    for function in sorted(functions):
        longer = (f"{function}.", f"{function}[")
        if function in values or any(
            text.startswith(longer) for text in values | functions
        ):
            functions.discard(function)
            refused.add(function)
    return functions, refused


def names_with_both_steps(old: str, new: str) -> set[str]:
    """Names reached both by attribute and by key: SPEC.md 5.4 tries no values."""
    return {
        name
        for name in mixed_names(old, new)
        if _steps_of(old, new, name) == {"attr", "key"}
    }


def _steps_of(old: str, new: str, name: str) -> set[str]:
    kinds = set()
    for text in (old, new):
        for node in ast.walk(ast.parse(text.strip(), mode="eval")):
            stepped = isinstance(node, ast.Attribute | ast.Subscript)
            if stepped and isinstance(node.value, ast.Name) and node.value.id == name:
                kinds.add("attr" if isinstance(node, ast.Attribute) else "key")
    return kinds


# Tried after the pair's own literals, each once (SPEC.md 5.4).
FIXED_TRIES = (
    *("", "a", None, False, True, 1.5, math.nan, "b", "ab"),
    *((), (0,), ("a",), [], [0], ["a"], {}, {"a": 1}, {0: 1}),
)


def tried_values(old: str, new: str) -> list[object]:
    """The values that SPEC.md 5.4 tries for names, attributes and keys.

    "Each literal" is read broadly: every literal of section 3 in the pair, and
    every tuple or list made of them.
    """
    found: list[object] = [0, 1, -1, 2]
    for text in (old, new):
        for node in ast.walk(ast.parse(text.strip(), mode="eval")):
            value = _tried_literal(node)
            if value is None and not _is_singleton(node):
                continue
            found.append(value)
            if is_number(value):
                found += [value - 1, value + 1]  # type: ignore[operator]
            elif isinstance(value, tuple | list) and value and is_number(value[-1]):
                for step in (-1, 1):
                    found.append(type(value)([*value[:-1], value[-1] + step]))
            found.append([value])
    return found + list(FIXED_TRIES)


def _tried_literal(node: ast.expr) -> object:
    if isinstance(node, ast.Tuple | ast.List):
        items = [_tried_literal(element) for element in node.elts]
        singles = [_is_singleton(element) for element in node.elts]
        if all(item is not None or single for item, single in zip(items, singles)):
            return tuple(items) if isinstance(node, ast.Tuple) else items
        return None
    known, value = literal(node)
    return value if known else None


def _is_singleton(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and any(
        node.value is singleton for singleton in (None, True, False)
    )


def unknown_parts(old: str, new: str) -> set[str]:
    """The unknown calls and opaque parts of a pair, by normalised text."""
    return set(Pair(old, new).unknowns)


def orders_a_name(old: str, new: str) -> bool | None:
    """Whether a `SAME` for the pair carries the note on numbers of SPEC.md 5.4.

    It is due where a name, attribute or key is ordered against a number in a
    comparison that is modelled, up to a false step between literals, after which
    Python evaluates nothing (as for the uses of 3.2). None where the spec leaves
    it open: an unknown call ordered against a number, or a reference ordered
    inside an opaque part.
    """
    if Pair(old, new).orders_a_name:
        return True
    trees = [ast.parse(text.strip(), mode="eval") for text in (old, new)]
    compares = (
        n for tree in trees for n in ast.walk(tree) if isinstance(n, ast.Compare)
    )
    return None if any(map(_may_order, compares)) else False


def _may_order(node: ast.Compare) -> bool:
    terms = [node.left, *node.comparators]
    for left, op, right in zip(terms, node.ops, terms[1:], strict=False):
        try:
            step = _literal_step(left, op, right)
        except TypeError:
            step = False  # Python stops there too, with the error
        if step is False:
            return False
        if isinstance(op, ORDERING) and (
            _ordered(left, right) or _ordered(right, left)
        ):
            return True
    return False


def _ordered(term: ast.expr, other: ast.expr) -> bool:
    """A name, step or call against a number as written, even one that section 3
    can't compute (`True + 1`, `1j`, `9 ** 9 ** 9`). Not a bare `True`, nor one
    that raises, since the term is never compared with it."""
    named = isinstance(term, (ast.Name, ast.Attribute, ast.Subscript, ast.Call))
    bare_bool = isinstance(other, ast.Constant) and isinstance(other.value, bool)
    return (
        named
        and not measured(term)
        and not literal(term)[0]
        and not bare_bool
        and _arithmetic(other)
        and not literal_error(other)
    )


def _arithmetic(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (int, float, complex))
    if isinstance(node, ast.UnaryOp):
        return not isinstance(node.op, ast.Not) and _arithmetic(node.operand)
    if isinstance(node, ast.BinOp):
        return _arithmetic(node.left) and _arithmetic(node.right)
    return is_float_call(node)


def mirrored_parts(old: str, new: str) -> set[str]:
    """What section 3.1 assumes for each opaque part written both ways."""
    return {
        f"{spelling} gives the same answer as {key}"
        for key, spellings in Pair(old, new).spellings.items()
        if key in spellings
        for spelling in spellings - {key}
    }


def conflicts(old: str, new: str) -> set[str]:
    """Pairs of uses that section 3.2 rejects when one pair mixes them."""
    found = set()
    waiting = list(Pair(old, new).variables.values())
    while waiting:
        variable = waiting.pop()
        waiting += variable.children.values()
        kinds = {kind for kind, _ in variable.children}
        if variable.measured:
            found |= {f"len and {kind}" for kind in kinds}
        if variable.in_set:
            found |= {f"set and {kind}" for kind in kinds}
        if variable.numbers:
            found |= {f"number and {kind}" for kind in kinds}
        if variable.texts:
            found |= {f"text and {kind}" for kind in kinds}
        if len(kinds) > 1:
            found.add("attr and key")
    return found


# --- objects with their own == or truth value (SPEC.md 5.4) --------------------

ODD_NOTE = (
    "holds for built-in values, not for objects with their own == or truth value,"
    " such as NumPy arrays"
)
# Kept far below Flipline's 4,000, so a pair this small is tried whole and the
# normal run stays quick.
MAX_ODD_TRIES = 200


# SPEC.md 5.4 does not say which exception a stand-in raises, nor whether it can
# be hashed, so each kind is tried in every such form.
_ERRORS = (TypeError, ValueError)


def _no_truth(error: type[Exception]) -> type:
    def refuse(self: object) -> bool:
        raise error("the truth value is ambiguous")

    return type("NoTruth", (), {"__bool__": refuse})


def _equals_all() -> Iterator[dict[str, object]]:
    yield {"__eq__": lambda self, other: True}


def _equal_raises() -> Iterator[dict[str, object]]:
    for error in _ERRORS:

        def refuse(self: object, other: object, error: type = error) -> bool:
            raise error("cannot compare")

        yield {"__eq__": refuse}


def _equal_and_unequal() -> Iterator[dict[str, object]]:
    yield {"__eq__": lambda self, other: True, "__ne__": lambda self, other: True}


def _array_like() -> Iterator[dict[str, object]]:
    """Like a NumPy array: comparisons give a value with no truth value."""
    for error in _ERRORS:
        result = _no_truth(error)
        compare = lambda self, other, result=result: result()
        yield {
            name: compare
            for name in ("__eq__", "__ne__", "__lt__", "__le__", "__gt__", "__ge__")
        }


def _truth_raises() -> Iterator[dict[str, object]]:
    for error in _ERRORS:
        yield {"__bool__": _no_truth(error).__bool__}


ODD_KINDS = {
    "== always true": _equals_all,
    "== raises": _equal_raises,
    "!= true as well as ==": _equal_and_unequal,
    "comparisons without a truth value": _array_like,
    "truth value raises": _truth_raises,
}
STAND_INS = {
    kind: tuple(
        type("StandIn", (), {**methods, "__hash__": hashing})
        for methods in forms()
        for hashing in (None, object.__hash__)
    )
    for kind, forms in ODD_KINDS.items()
}


def odd_leaves(old: str, new: str) -> list[Path] | None:
    """The references that a stand-in can replace, or None where none is tried.

    Nothing is tried for the same text on both sides, nor where a node is used
    alone and with steps, or with attributes and keys. Pairs with an unknown call
    are left out here: each call would need an answer.
    """
    if old.strip() == new.strip() or unknown_calls(old, new) or mixed_names(old, new):
        return None
    if _runs_too_long(old) or _runs_too_long(new):
        return None
    paths: set[Path] = set()
    for text in (old, new):
        tree = ast.parse(text.strip(), mode="eval")
        called = {
            id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)
        }
        inside = {
            id(node.value)
            for node in ast.walk(tree)
            if isinstance(node, ast.Attribute | ast.Subscript) and path(node)
        }
        for node in ast.walk(tree):
            reference = path(node)
            if reference and id(node) not in called | inside:
                paths.add(reference)
    kinds: dict = {}
    for root, steps in paths:
        for index, (kind, _) in enumerate(steps):
            kinds.setdefault((root, steps[:index]), set()).add(kind)
    if any(len(found) > 1 for found in kinds.values()):
        return None
    if any((root, steps) in kinds for root, steps in paths):
        return None  # one value cannot be both a stand-in and hold steps
    return sorted(paths)


def _runs_too_long(text: str) -> bool:
    """Arithmetic on number literals that real Python can't finish quickly."""
    for node in ast.walk(ast.parse(text.strip(), mode="eval")):
        if (
            isinstance(node, ast.BinOp)
            and not any(isinstance(part, ast.Name) for part in ast.walk(node))
            and not literal(node)[0]
        ):
            return True
    return False


def _odd_roots(leaves: list[Path], values: list[object]) -> dict[str, object]:
    """Roots holding each leaf's value: objects for attributes, dicts for keys."""
    roots: dict = {}
    for (root, steps), value in zip(leaves, values, strict=True):
        holder: object = roots
        name: object = root
        for kind, step in steps:
            items = holder if isinstance(holder, dict) else vars(holder)
            if name not in items:
                _odd_put(holder, name, {} if kind == "key" else SimpleNamespace())
                items = holder if isinstance(holder, dict) else vars(holder)
            holder, name = items[name], step
        _odd_put(holder, name, value)
    return roots


def _odd_put(holder: object, name: object, value: object) -> None:
    if isinstance(holder, dict):
        holder[name] = value
    else:
        setattr(holder, str(name), value)


def odd_tries(leaves: list[Path], stand_in: type) -> Iterator[dict[str, object]]:
    """One reference as the stand-in, the others `True` or `False`."""
    for place in range(len(leaves)):
        for others in itertools.product((True, False), repeat=len(leaves) - 1):
            values = [*others[:place], stand_in(), *others[place:]]
            yield _odd_roots(leaves, values)


def odd_difference(
    old: str, new: str, leaves: list[Path], stand_in: type
) -> dict | None:
    """Values with the stand-in on which the two texts answer differently."""
    codes = [compile(text.strip(), "<condition>", "eval") for text in (old, new)]
    for values in odd_tries(leaves, stand_in):
        if run(codes[0], values) != run(codes[1], values):
            return values
    return None


def odd_tries_count(leaves: list[Path]) -> int:
    """Flipline's tries: each reference with each of the five kinds."""
    return len(leaves) * len(ODD_KINDS) * 2 ** max(len(leaves) - 1, 0)
