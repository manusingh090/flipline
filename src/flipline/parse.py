"""Read one condition: what it uses of each reference (SPEC.md section 3)."""

import ast
import operator
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any, Final, Literal

from flipline.limits import checked_tree, unsupported
from flipline.literals import as_written, fold, is_empty_set_call, uses_as_a_name

MAX_ELEMENTS: Final = 1_000
_ORDER: Final = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)
_EQUALITY: Final = (ast.Eq, ast.NotEq)

# `in` is missing on purpose: no operator means the same with its operands swapped.
_MIRRORED: Final[dict[type[ast.cmpop], type[ast.cmpop]]] = {
    ast.Lt: ast.Gt,
    ast.LtE: ast.GtE,
    ast.Gt: ast.Lt,
    ast.GtE: ast.LtE,
    ast.Eq: ast.Eq,
    ast.NotEq: ast.NotEq,
    ast.Is: ast.Is,
    ast.IsNot: ast.IsNot,
}

_CONFLICTS: Final = {
    ("attribute", "key"): "reached both by attribute and by key",
    ("len", "key"): "used both with len() and with a key",
    ("len", "attribute"): "used both with len() and with an attribute",
    ("set", "key"): "used with both a set and a key",
    ("set", "attribute"): "used with both a set and an attribute",
    ("value", "attribute"): "compared with a number or text and used with an attribute",
    ("value", "key"): "compared with a number or text and used with a key",
}

# Set on a comparison operand made of literals alone that raises: the error it raises.
_RAISES: Final = "flipline_raises"

# Python allows no assignment to this name or attribute, so no witness can set it.
_FIXED_NAME: Final = "__debug__"

# A stand-in object can't have its own value for these, so they can't be modelled.
_FIXED_ATTRIBUTES: Final = ("__class__", "__dict__", _FIXED_NAME)

LiteralValue = int | float | str | bool | None
UseKind = Literal["truth", "order", "equality", "identity", "membership"]


@dataclass(frozen=True)
class Attribute:
    """The step `.name`."""

    name: str


@dataclass(frozen=True)
class Key:
    """The step `["value"]` or `[0]`."""

    value: str | int


@dataclass(frozen=True)
class Reference:
    """A name followed by any attribute and key steps, such as `self.user["x"]`."""

    root: str
    steps: tuple[Attribute | Key, ...] = ()

    def __str__(self) -> str:
        return self.root + "".join(
            f".{step.name}"
            if isinstance(step, Attribute)
            else f"[{key_text(step.value)}]"
            for step in self.steps
        )


def key_text(key: object) -> str:
    """Return a text or int key as source code."""
    if isinstance(key, int) and key.bit_length() > 10_000:
        return hex(key)  # Python refuses to write ints of over 4,300 digits
    return repr(key)


@dataclass(frozen=True)
class Use:
    """One appearance of a reference or unknown call, with the literals next to it.

    `x == x` is an equality use with no literals. `with_len` means that `len(x)`
    is used, not `x` itself. Two uses may be equal although their literals are
    different candidates (`1`, `1.0` and `True`), so don't remove duplicates.
    A truth use is not `alone` where it only stands for an operand next to a
    literal that always raises, which is evaluated but never asked yes or no.
    """

    kind: UseKind
    node: ast.expr = field(
        repr=False,
        compare=False,
    )
    literals: tuple[LiteralValue, ...] = ()
    with_len: bool = False
    in_set: bool = False
    in_dict: bool = False
    alone: bool = True


@dataclass(frozen=True)
class Unknown:
    """An unknown call or opaque part (SPEC.md 3.1), with its text as first written."""

    text: str
    uses: tuple[Use, ...]


@dataclass(frozen=True)
class Condition:
    """One parsed condition and what it depends on, in order of appearance.

    `unknowns` is keyed by normalised text: equal keys always have the same answer.
    `unknown_nodes` gives the key of each node in `tree` that is an unknown.
    """

    source: str
    tree: ast.expr
    references: dict[Reference, tuple[Use, ...]]
    unknowns: dict[str, Unknown]
    unknown_nodes: dict[ast.expr, str]


@dataclass(frozen=True)
class Pair:
    """Two conditions and everything either of them depends on."""

    old: Condition
    new: Condition
    references: dict[Reference, tuple[Use, ...]]
    unknowns: dict[str, Unknown]


def parse_pair(old: str, new: str) -> Pair:
    """Parse two conditions to compare; raise as `parse` does, or if they conflict."""
    conditions = parse(old), parse(new)
    # With a variable called len, `len(x)` no longer asks for a length, and with one
    # called set or float, `set()` or `float("inf")` has no known value. With one
    # called bool, `bool(x)` may not give the truth of x.
    len_name = any(
        ref.root == "len" for found in conditions for ref in found.references
    )
    set_name, float_name, bool_name = (
        any(uses_as_a_name(found.tree, name) for found in conditions)
        for name in ("set", "float", "bool")
    )
    if len_name or set_name or float_name or bool_name:
        conditions = (
            parse(old, len_name, set_name, float_name, bool_name),
            parse(new, len_name, set_name, float_name, bool_name),
        )
    _check_shapes(*conditions)
    references: dict[Reference, tuple[Use, ...]] = {}
    unknowns: dict[str, Unknown] = {}
    for condition in conditions:
        for reference, uses in condition.references.items():
            references[reference] = references.get(reference, ()) + uses
        for key, unknown in condition.unknowns.items():
            known = unknowns.get(key) or Unknown(unknown.text, ())
            unknowns[key] = Unknown(known.text, known.uses + unknown.uses)
    return Pair(*conditions, references, unknowns)


def _check_shapes(*conditions: Condition) -> None:
    # A candidate is a text (which has a length), an object or a dict, never two of them.
    # The stand-in objects and dicts can't be hashed to look them up in a set.
    seen: set[tuple[Reference, str]] = set()
    for condition in conditions:
        for reference, uses in condition.references.items():
            for use in uses:
                for node, shape in _shapes(reference, use):
                    seen.add((node, shape))
                    for (one, other), conflict in _CONFLICTS.items():
                        if {(node, one), (node, other)} <= seen:
                            kind = f"{node} {conflict}"
                            raise unsupported(kind, condition.source, use.node)


def _shapes(reference: Reference, use: Use) -> list[tuple[Reference, str]]:
    shapes = [
        (
            Reference(reference.root, reference.steps[:index]),
            "attribute" if isinstance(step, Attribute) else "key",
        )
        for index, step in enumerate(reference.steps)
    ]
    if use.with_len:
        shapes.append((reference, "len"))
    elif use.in_set:
        shapes.append((reference, "set"))
    elif any(type(literal) in (int, float, str) for literal in use.literals):
        # Numbers and text have attributes and keys (`.real`, `[0]`) that no
        # stand-in object or dict has; `None`, `True` and `False` don't count.
        shapes.append((reference, "value"))
    return shapes


def parse(
    source: str,
    len_is_a_name: bool = False,
    set_is_a_name: bool = False,
    float_is_a_name: bool = False,
    bool_is_a_name: bool = False,
) -> Condition:
    """Parse one condition; raise InputError or Unsupported if it can't be used.

    With `len_is_a_name`, `len(x)` is an unknown call like any other, and so are
    `set()` with `set_is_a_name`, `float("inf")` with `float_is_a_name` and
    `bool(x)` with `bool_is_a_name`.
    """
    tree = checked_tree(source)
    set_is_a_name = set_is_a_name or uses_as_a_name(tree, "set")
    float_is_a_name = float_is_a_name or uses_as_a_name(tree, "float")
    bool_is_a_name = bool_is_a_name or uses_as_a_name(tree, "bool")
    tree = fold(tree, float_is_a_name)
    if not bool_is_a_name:
        tree = _without_bool(tree)
    tree = _split_chains(source, tree, len_is_a_name, set_is_a_name)
    collector = _Collector(source, len_is_a_name, set_is_a_name)
    collector.visit(tree)
    return Condition(
        source,
        tree,
        collector.references,
        collector.unknowns,
        collector.unknown_nodes,
    )


class _Collector:
    def __init__(self, source: str, len_is_a_name: bool, set_is_a_name: bool) -> None:
        self.source = source
        self.len_is_a_name = len_is_a_name
        self.set_is_a_name = set_is_a_name
        self.references: dict[Reference, tuple[Use, ...]] = {}
        self.unknowns: dict[str, Unknown] = {}
        self.unknown_nodes: dict[ast.expr, str] = {}

    def visit(self, node: ast.expr) -> None:
        """Collect from a boolean operand: the whole condition or a part of it."""
        match node:
            case ast.BoolOp(values=operands):
                for operand in operands:
                    self.visit(operand)
            case ast.UnaryOp(op=ast.Not(), operand=operand):
                self.visit(operand)
            case ast.IfExp(test=test, body=body, orelse=orelse):
                for part in (test, body, orelse):
                    self.visit(part)
            case _ if _is_fixed_literal(node):
                pass
            case ast.Compare():
                uses = _comparison_uses(self.source, node, self.set_is_a_name)
                if uses is None:
                    self.add_opaque_part(node)
                    return
                for use in uses:
                    self.add(use)
                for index, operand in enumerate(node.comparators):
                    if not self.set_is_a_name and is_empty_set_call(operand):
                        # So the evaluator, which knows no calls but `len()`, takes
                        # it for the empty set it is.
                        empty = ast.Set(elts=[])
                        node.comparators[index] = ast.copy_location(empty, operand)
                for operand in (node.left, *node.comparators):
                    if is_unknown_call(operand) or (
                        self.len_is_a_name and isinstance(operand, ast.Call)
                    ):
                        self.unknown_nodes[operand] = normalised_text(
                            self.source, operand
                        )
            case _ if _is_subject(node):
                self.add(_use("truth", node))
            case _:
                self.add_opaque_part(node)

    def add(self, use: Use) -> None:
        if self.len_is_a_name and use.with_len:
            use = replace(use, with_len=False)
            self.add_unknown(normalised_text(self.source, use.node), use)
            return
        reference = _reference(use.node) or _len_argument(use.node)
        if reference is not None:
            self.references[reference] = (*self.references.get(reference, ()), use)
        else:
            self.add_unknown(normalised_text(self.source, use.node), use)

    def add_opaque_part(self, node: ast.expr) -> None:
        self.add_unknown(_opaque_key(self.source, node), _use("truth", node))

    def add_unknown(self, key: str, use: Use) -> None:
        known = self.unknowns.get(key) or Unknown(
            normalised_text(self.source, use.node), ()
        )
        self.unknowns[key] = Unknown(known.text, (*known.uses, use))
        self.unknown_nodes[use.node] = key


def _use(
    kind: UseKind,
    node: ast.expr,
    literals: tuple[LiteralValue, ...] = (),
    in_set: bool = False,
    in_dict: bool = False,
    alone: bool = True,
) -> Use:
    with_len = _len_argument(node) is not None
    return Use(kind, node, literals, with_len, in_set, in_dict, alone)


_COMPARED: Final[dict[type[ast.cmpop], Callable[[Any, Any], bool]]] = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}


def _comparison_uses(
    source: str, node: ast.Compare, set_is_a_name: bool = False
) -> list[Use] | None:
    """Return the use in each step of a comparison, or None if one can't be modelled."""
    if len(node.ops) > 1 and not all(
        isinstance(op, _ORDER + _EQUALITY) for op in node.ops
    ):
        return None
    uses: list[Use] = []
    operands = [node.left, *node.comparators]
    if _raises(node.left):
        return _unreached(operands[1:])
    for index, (left, op, right) in enumerate(zip(operands, node.ops, operands[1:])):
        if _raises(right):
            # Python evaluates the left side first, so `x.a == 1 / 0` for `x=None` is
            # an AttributeError; a later step's left side was evaluated before.
            if index == 0 and not _is_fixed_literal(left):
                if not _is_subject(left):
                    return None
                uses.append(_use("truth", left, alone=False))
            rest = _unreached(operands[index + 2 :])
            return None if rest is None else uses + rest
        match _literal(left), _literal(right):
            case (known,), (other,):
                try:
                    answer = _COMPARED[type(op)](known, other)
                except TypeError:
                    return None  # `1 < "a"` raises every time: opaque, as written
                if not answer:
                    break  # the steps after a false one are never evaluated
                continue
        use = _step_use(source, left, op, right, set_is_a_name)
        if use is None:
            return None
        uses.append(use)
    return uses


def _unreached(operands: list[ast.expr]) -> list[Use] | None:
    """Return the uses of the operands after one that always raises.

    Python never evaluates them, but each reference still gets its candidates
    (SPEC.md 4), so a witness names it and its replay assigns it.
    """
    uses = []
    for operand in operands:
        if _is_subject(operand):
            uses.append(_use("truth", operand, alone=False))
        elif not _made_of_literals(operand):
            return None
    return uses


def _step_use(
    source: str,
    left: ast.expr,
    op: ast.cmpop,
    right: ast.expr,
    set_is_a_name: bool,
) -> Use | None:
    if isinstance(op, _ORDER + _EQUALITY) and _literal(left):
        left, right = right, left
    if not _is_subject(left):
        return None
    literal = _literal(right)
    if isinstance(op, _ORDER):
        # Text order and `x < None` are opaque parts: the model has numbers only on
        # the number line (SPEC.md 3, 3.1).
        return _use("order", left, literal) if _is_number(literal) else None
    if isinstance(op, _EQUALITY):
        same = _is_subject(right) and normalised_text(source, left) == normalised_text(
            source, right
        )
        return _use("equality", left, literal) if literal or same else None
    if isinstance(op, (ast.Is, ast.IsNot)):
        singleton = literal and (literal[0] is None or isinstance(literal[0], bool))
        return _use("identity", left, literal) if singleton else None
    elements = _elements(right, set_is_a_name)
    if elements is None:
        return None
    hashed = isinstance(right, (ast.Set, ast.Dict, ast.Call))
    in_dict = isinstance(right, ast.Dict)
    return _use("membership", left, elements, in_set=hashed, in_dict=in_dict)


def _opaque_key(source: str, node: ast.expr) -> str:
    """Return the normalised text, with `b > a` written as `a < b`."""
    match node:
        case ast.Compare(left=left, ops=[op], comparators=[right]) if (
            type(op) in _MIRRORED
            and not (_literal(left) and _literal(right))
            and normalised_text(source, right) < normalised_text(source, left)
        ):
            mirrored = ast.Compare(right, [_MIRRORED[type(op)]()], [left])
            return normalised_text(source, ast.copy_location(mirrored, node))
    return normalised_text(source, node)


def normalised_text(source: str, node: ast.expr) -> str:
    """Return the node's normalised text."""
    try:
        return ast.unparse(as_written(node))
    except (ValueError, RecursionError):
        # unparse can't write ints of over 4,300 digits, some deep nesting or, before
        # Python 3.12, some f-strings. The source text is less normalised but just as
        # exact.
        text = ast.get_source_segment(source, node)
        assert text is not None
        return text


def is_unknown_call(node: ast.expr) -> bool:
    """Tell whether the node is a call other than `len()` of a reference."""
    return isinstance(node, ast.Call) and _len_argument(node) is None


def _is_subject(node: ast.expr) -> bool:
    return isinstance(node, ast.Call) or _reference(node) is not None


def _reference(node: ast.expr) -> Reference | None:
    steps: list[Attribute | Key] = []
    while not isinstance(node, ast.Name):
        if isinstance(node, ast.Attribute) and node.attr not in _FIXED_ATTRIBUTES:
            steps.append(Attribute(node.attr))
        elif isinstance(node, ast.Subscript):
            key = _key(node.slice)
            if key is None:
                return None
            steps.append(key)
        else:
            return None
        node = node.value
    if node.id == _FIXED_NAME:
        return None
    return Reference(node.id, tuple(reversed(steps)))


def _key(node: ast.expr) -> Key | None:
    match _literal(node):
        # `d[True]` is `d[1]`, so a bool key would be one key with two names (SPEC.md 4.7).
        case (bool(),):
            return None
        case (str() | int() as value,):
            return Key(value)
    return None


def _len_argument(node: ast.expr) -> Reference | None:
    match node:
        case ast.Call(func=ast.Name(id="len"), args=[argument], keywords=[]):
            return _reference(argument)
    return None


def _literal(node: ast.expr) -> tuple[LiteralValue, ...]:
    """Return the literal's value in a 1-tuple, or () if the node isn't a literal."""
    match node:
        case ast.Constant(value=None | str() | int() | float() as value):
            return (value,)
        case ast.UnaryOp(
            op=ast.USub(), operand=ast.Constant(value=int() | float() as number)
        ) if not isinstance(number, bool):
            return (-number,)
    return ()


def _is_fixed_literal(node: ast.expr) -> bool:
    """Return whether Python gives the operand one value, or one error, every time.

    Arithmetic stays out: `2 ** 10**9` would hang instead of answering (SPEC.md 3.1).
    """
    match node:
        case ast.Constant():
            return True
        case ast.UnaryOp(op=ast.USub() | ast.Not(), operand=operand):
            return _is_fixed_literal(operand)
        case (
            ast.Tuple(elts=elements) | ast.List(elts=elements) | ast.Set(elts=elements)
        ):
            return all(_is_fixed_literal(element) for element in elements)
        case ast.Dict(keys=keys, values=values):
            return all(
                key is not None and _is_fixed_literal(key) for key in keys
            ) and all(_is_fixed_literal(value) for value in values)
        case ast.Compare(left=left, comparators=rights):
            return all(_is_fixed_literal(part) for part in (left, *rights))
    return False


def _without_bool(node: ast.expr) -> ast.expr:
    """Return the yes/no operand with `bool(<operand>)` in each yes/no position
    replaced by the operand, which has the same truth and raises the same errors.
    """
    match node:
        case ast.Call(func=ast.Name(id="bool"), args=[operand], keywords=[]):
            return _without_bool(operand)
        case ast.BoolOp(values=operands):
            node.values = [_without_bool(operand) for operand in operands]
        case ast.UnaryOp(op=ast.Not(), operand=operand):
            node.operand = _without_bool(operand)
        case ast.IfExp(test=test, body=body, orelse=orelse):
            node.test = _without_bool(test)
            node.body = _without_bool(body)
            node.orelse = _without_bool(orelse)
    return node


def _split_chains(
    source: str, node: ast.expr, len_is_a_name: bool, set_is_a_name: bool
) -> ast.expr:
    """Return the yes/no operand with each chain that can't be modelled as a whole
    replaced by its steps joined with `and` (SPEC.md 3), where that is the same.

    `a < b < c` evaluates `b` once, `a < b and b < c` twice. That gives the same
    answer only if `b` gives the same value each time it is evaluated: a reference,
    a literal or `len()` of a reference does, an unknown call need not.
    """
    match node:
        case ast.BoolOp(values=operands):
            node.values = [
                _split_chains(source, operand, len_is_a_name, set_is_a_name)
                for operand in operands
            ]
        case ast.UnaryOp(op=ast.Not(), operand=operand):
            node.operand = _split_chains(source, operand, len_is_a_name, set_is_a_name)
        case ast.IfExp(test=test, body=body, orelse=orelse):
            node.test, node.body, node.orelse = (
                _split_chains(source, part, len_is_a_name, set_is_a_name)
                for part in (test, body, orelse)
            )
        case ast.Compare(left=left, ops=ops, comparators=rights) if (
            len(ops) > 1
            and not _is_fixed_literal(node)
            and all(_evaluated_alike(middle, len_is_a_name) for middle in rights[:-1])
            and _comparison_uses(source, node, set_is_a_name) is None
        ):
            operands = [left, *rights]
            steps: list[ast.expr] = [
                _step(node, one, op, other)
                for one, op, other in zip(operands, ops, operands[1:])
            ]
            return ast.copy_location(ast.BoolOp(ast.And(), steps), node)
    return node


def _evaluated_alike(node: ast.expr, len_is_a_name: bool) -> bool:
    """Tell whether the operand gives the same value each time it is evaluated."""
    if _len_argument(node) is not None:
        return not len_is_a_name
    return _reference(node) is not None or bool(_literal(node))


def _step(
    chain: ast.Compare, left: ast.expr, op: ast.cmpop, right: ast.expr
) -> ast.Compare:
    """Return one step of a chain, placed from its left operand to its right one."""
    step = ast.copy_location(ast.Compare(left, [op], [right]), chain)
    if hasattr(left, "lineno") and hasattr(right, "end_lineno"):
        step.lineno, step.col_offset = left.lineno, left.col_offset
        step.end_lineno, step.end_col_offset = right.end_lineno, right.end_col_offset
    return step


def raised_by(node: ast.expr) -> Exception | None:
    """Return the error a comparison operand made of literals alone always raises."""
    error: Exception | None = getattr(node, _RAISES, None)
    return error


def _raises(node: ast.expr) -> bool:
    if _literal(node) or not _made_of_literals(node):
        return False
    from flipline.evaluate import literal_error  # evaluate imports this module

    error = literal_error(node)
    if error is None:  # a value, or one too large to compute (`9 ** 9 ** 9`)
        return False
    setattr(node, _RAISES, error)
    return True


def _made_of_literals(node: ast.expr) -> bool:
    match node:
        case ast.Constant():
            return True
        case ast.UnaryOp(operand=operand):
            return _made_of_literals(operand)
        case ast.BinOp(left=left, right=right):
            return _made_of_literals(left) and _made_of_literals(right)
        case (
            ast.Tuple(elts=elements) | ast.List(elts=elements) | ast.Set(elts=elements)
        ):
            return all(_made_of_literals(element) for element in elements)
        case ast.Dict(keys=keys, values=values):
            return all(
                key is not None and _made_of_literals(key) for key in keys
            ) and all(_made_of_literals(value) for value in values)
        case ast.Compare(left=left, comparators=rights):
            return all(_made_of_literals(part) for part in (left, *rights))
    return False


def _is_number(literal: tuple[object, ...]) -> bool:
    return (
        bool(literal)
        and isinstance(literal[0], (int, float))
        and not isinstance(literal[0], bool)
    )


def _elements(
    node: ast.expr, set_is_a_name: bool = False
) -> tuple[LiteralValue, ...] | None:
    """Return the values in a collection of literals, or None if it isn't one.

    `{}` and `set()` are a set without elements (SPEC.md 3).
    """
    if isinstance(node, ast.Dict) and not node.keys:
        return ()
    if not set_is_a_name and is_empty_set_call(node):
        return ()
    if not isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return None
    literals = [_literal(element) for element in node.elts]
    # Over 1,000 elements would make too many candidates, and an element that isn't
    # a literal has no value to compare with: either is an opaque part (SPEC.md 3, 3.1).
    if len(literals) > MAX_ELEMENTS or () in literals:
        return None
    return tuple(literal[0] for literal in literals)
