"""Random condition pairs from the SPEC.md section 3 grammar, and checks of them.

A pair is usually one condition and an edited copy, because independent random
conditions are almost always different and would say little about `SAME`.
"""

import ast
import copy
import itertools
import math
from collections import Counter
from collections.abc import Callable, Iterator

import oracle
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_fuzz_reports import (
    LABELS,
    MISSING,
    contains,
    fixed_cases,
    is_false_object,
    possible_labels,
    report,
)

# Terms in one family share a root, so guards such as `user is not None and
# user.age > 18` come up often. Of the mixes that section 3.2 rejects, two can come
# from a family: a name followed by steps that is also looked up in a set, or also
# compared with a number or a text.
FAMILIES = (
    ("x",),
    ("x", "y"),
    ("s", "len(s)"),
    ("tags", "len(tags)"),
    ("user", "user.age", "user.active", "user.name", "len(user.name)"),
    ("user", "user.profile", "user.profile.age"),
    ("data", "data['event']", "data['n']", "data['a'].b"),
    ("self", "self.user", "self.user['x']", "len(self.user['y'])"),
    ("items", "items[0]", "items[-1]"),
    ("is_valid(x)", "is_valid(y)", "obj.count()", "x"),
    # `bool` as a variable: `bool(x)` is then an unknown call.
    ("bool", "x"),
    ("bool", "y", "len(y)"),
)
# Uses that section 3.2 rejects when one pair mixes them.
CONFLICTING = (
    ("len(x)", "x.a"),
    ("len(x)", "x[0]"),
    ("x.a", "x['a']"),
    ("len(user.tags)", "user.tags.a"),
    ("len(data['a'])", "data['a']['b']"),
    ("self.user.x", "self.user['x']"),
)
OPAQUE = (
    "a < b",
    "b > a",
    "x + y > 10",
    "s < 'b'",
    "x in 'abc'",
    "'.' in s",
    "x is SENTINEL",
    "x < None",
    "x is 5",
    "sys.version_info >= (3, 8)",
    "f'{x}' == 'a'",
    "(x if y else s) == 1",  # an `if`-expression where no yes/no is asked
    "x + 1",
    "x > 9 ** 9 ** 9",  # literal arithmetic too large to compute (section 13)
    "x == [9 ** 9 ** 9, 1 / 0]",  # too large before it raises
    "1 / 0",  # raises, but is no comparison
    "x + 1 == 1 / 0",  # no values for `x + 1`
    "1 / 0 == x + 1",  # after it as well
    "x == [1, 2]",  # a literal operand with a value, but no section 3 literal
    "x == [1, 2] == 1 / 0",  # a chain whose middle is no section 3 literal
    "x <= True + 1",
    "a < f(x) < 3",  # an unknown call in the middle of a chain
)
# Chains with a step outside the rules of section 3, which stand for their steps
# joined with `and`. They used to be opaque parts.
STEPPED = (
    "0 < x in (1, 2)",
    "a < b < c",
    "c > b > a",
    "0 <= i < len(a)",
    "a < b < 1 / 0",
    "1 / 0 == x in (1, 2)",  # raises at its first step
    "x < 1 < 'a'",  # a literal step that raises
    "x < None < 1",
    "x.a < y['k'] < -1.5 is None",
)
# `b if a else c` where a yes/no is asked: a condition on its three parts.
IF_EXPRESSIONS = (
    "x.a if x else y",  # `x.a` only where `x` is true
    "a if bool(x) else b",
    "x if (y if z else 1 / 0) else f(x)",
    "(x in (1, 2)) if y else (x == 1 / 0)",
    "(x < 1 < 'a') if x is not None else (a < b)",
)
CROWDED = (
    "cfg.a and cfg.b or cfg.c and cfg.d or cfg.e",
    "cfg is None or cfg.a or cfg.b or cfg.c or cfg.d or cfg.e",
    "cfg['a'] and cfg['b'] and cfg['c'] and cfg['d'] and not cfg['e']",
)
# Pairs that only an object that counts as false tells apart (SPEC.md 4.9): a node
# used alone and followed by steps. Random conditions almost never do this.
FALSE_OBJECTS = (
    ("x.a and x", "x.a"),
    ("x.a and not x", "x.a and not x.a"),
    ("cfg.a or cfg.b and cfg", "cfg.a or cfg.b"),
    ("data['a'].b and data['a']", "data['a'].b"),
    ("user.profile.age > 18 and user.profile", "user.profile.age > 18"),
    (
        "x is not None and not x and x.a and (x.b or True)",
        "x is not None and not x and x.a",
    ),
)
# Pairs whose every disagreement holds a fraction or a NaN, so that the notes of
# SPEC.md 5.5 come up. Random edits rarely give these, and section 3.2 now rejects
# numbers compared on a node that also has steps, so they are on leaves and names.
NOTED = (
    ("x < 5", "x <= 4"),
    ("x > 18", "x >= 19"),
    ("n < -5", "n <= -6"),
    ("user.age > 1", "user.age >= 2"),
    ("0 < x < 3", "1 <= x <= 2"),
    ("data['n'] >= 10", "data['n'] > 9"),
    ("x < 5", "not x >= 5"),
    ("user.age > 18", "not user.age <= 18"),
    ("x == x and y", "y"),
)
# Pairs whose simplest witness is labelled truthiness (SPEC.md 5.5 rule 6): every
# value is None, 0, "" or False, of a reference used alone. Rare by chance.
TRUTHY = (
    ("not x", "x is None"),
    ("x", "x is not None"),
    ("not a or b", "b"),
    ("not x and not y", "x is None and y is None"),
    ("not x", "x == 0"),
    ("x or y", "x is not None or y is not None"),
    ("not x or y", "x is None or y"),
)
# Pairs whose simplest witness is labelled membership (SPEC.md 5.5 rule 5): one
# lookup of a subject against another. Random edits seldom leave both sides a single
# lookup, so without these the label was 0 to 6 times in the normal run.
MEMBERSHIP = (
    ("x in (1, 2)", "x in (1, 3)"),
    ("x not in {1, 2}", "x not in {1}"),
    ("x in ('a', 'b')", "x in ['a']"),
    ("x in (None, 1)", "x in (1,)"),
    ("user.age in (18, 21)", "user.age in (18,)"),
    ("data['event'] in ('push', 'pull')", "data['event'] in ('push',)"),
    ("len(s) in (1, 2)", "len(s) in (2, 3)"),
)
# Pairs with a witness labelled missing key/attribute (rule 2) among several: `x.b`
# true, so that `x.a` is never looked up. Random pairs give it once or twice in 500.
MISSING_CHILDREN = (
    ("x.b or x.a", "x.b is None"),
    ("d['b'] or d['a']", "d['b'] is None"),
    ("u.p.b or u.p.a", "u.p.b is None"),
)
# Opaque parts that real values can settle (SPEC.md 5.4): references compared with
# each other, arithmetic, texts in order, lookups in a reference or a text, tuples
# in order.
TRIED_TERMS = ("a", "bool", "x", "u.a", "d['n']", "b")  # `bool` as a name (3)
TRIED_NUMBERS = ("0", "1", "10", "2.5", "-1", "float('nan')")
TRIED_TEXTS = ("''", "'a'", "'b'", "'ab'")
TRIED_TUPLES = ("()", "(3,)", "(3, 9)", "(3, 'a')")
# Pairs whose difference the values tried may miss: it is only at a fraction that
# they may not hold, or there is none where both conditions answer.
HARD_TO_TRY = (
    ("x // 2 > 1", "x > 3"),
    ("d['n'] * 2 > 7", "d['n'] > 3"),
    ("x + y > 10", "y + x > 10"),
    ("s < 'b' or s >= 'b'", "True"),
)
# Number literals written another way, and chains with a step between two literals
# (SPEC.md section 3). A NaN literal is a new object each time Python makes it, so
# no outside value is ever in `[float('nan')]`.
LITERAL_FORMS = (
    ("x > 2 ** 64", "x > 18446744073709551616"),
    ("x < float('inf')", "x <= 1.7976931348623157e308"),
    ("x > -float('inf')", "x > float('-inf')"),
    ("x >= 60 * 60", "x >= 3600"),
    ("x <= 7 // 2 + 0.5", "x <= 3.5"),
    ("x != 1 << 3", "x != 8"),
    ("x == -(2 ** 3)", "x == -8"),
    ("x < 1 < 2", "x < 1"),
    ("1 < 2 < x", "2 < x"),
    ("x < 1 < 0", "x < 1"),
    ("2 < 1 < x", "1 < x"),
    ("x == 1 == 1.0", "x == 1"),
    ("x == float('nan')", "False"),
    ("x != float('nan')", "True"),
    ("x < float('nan')", "False"),
    ("x in [float('nan')]", "False"),
    ("x in {float('nan'), 1}", "x in {1}"),
    ("x in (float('nan'), 1)", "x == 1"),
    ("data['n'] >= float('inf') - float('inf')", "False"),
)
CONSTRUCTS = (
    "bool()",
    "bool as a name",
    "raising literal",
    "chained comparison",
    "dict",
    "attribute chain",
    "unknown call",
    "opaque part",
    "membership",
    "empty set",
    "len",
    "literal operand",
    "arithmetic literal",
    "NaN literal",
    "literal step",
    "if-expression",
    "split chain",
    "two variables",
    "arithmetic",
    "text ordering",
    "in a variable or text",
    "tuple ordering",
    "tried values",
)
# Section 3 reads both as a set literal with no elements, though `{}` is a dict.
EMPTY_SETS = ("{}", "set()")
EMPTY_CONTAINERS = ("()", "[]", *EMPTY_SETS)
# Parts of operands without names or calls, which Python evaluates (SPEC.md 3.1).
CONSTANTS = ("0", "1", "-1", "0.0", "''", "'a'", "None", "True", "False")
NEGATED_CONSTANTS = ("-0.0", "-True", "-2", "-1.5", "-'a'")
WRITTEN_NUMBERS = ("2 ** 64", "7 // 2 + 0.5", "-float('inf')", "float('nan')")
NOT_CONTAINERS = {*CONSTANTS, *NEGATED_CONSTANTS, *WRITTEN_NUMBERS} - {"''", "'a'"}
# A comparison with one of these is evaluated and gives its error (SPEC.md 3), once
# the operands before it are evaluated.
RAISING_OPERANDS = (
    *("1 / 0", "1 % 0", "-(1 // 0)", "1 << -1", "10.0 ** 400", "'a' - 1"),
    *("{[]}", "[1 / 0]", "{[]: 1}", "(1, 1 / 0)", "(1 < 'a')"),
)
# Each raises TypeError while Python builds or compares it.
RAISING = (
    "1 < 'a'",
    "None < 0",
    "(1,) < ('a',)",
    "{1: 0} < {1: 0}",
    "[] in {1}",
    "{0} in {}",
    "[1, 2] == 1 / 0",
    "(1,) < 1 % 0",
    "'a' in 1",
    "1 in 'a'",
    "{[]}",
    "{[]: 1}",
    "{([],)}",
    "not {[]}",
    "-'a'",
    "(0, {[]})",
)
# Ordering across types raises, so equality and lookups come up more often.
LITERAL_OPS = ("<", "<=", ">", ">=", *("==", "!=", "in", "not in") * 2)

ORDER = ("<", "<=", ">", ">=")
EQUAL = ("==", "!=")
SAME_FAMILY: tuple[tuple[type[ast.cmpop], ...], ...] = (
    (ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq),
    (ast.In, ast.NotIn),
    (ast.Is, ast.IsNot),
)
NEGATED: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Lt: ast.GtE,
    ast.GtE: ast.Lt,
    ast.Gt: ast.LtE,
    ast.LtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}


def _number_text(value: float) -> str:
    return repr(value).replace("inf", "1e999")


NUMBERS = st.one_of(
    st.integers(-3, 20),
    st.sampled_from((0.5, 1.0, 1.0000000000000002, -0.0, 1e308, 2**53, 2**53 + 1)),
    st.sampled_from((math.inf, -math.inf, 10**400, -(10**400), 5e-324)),
    st.integers(),
    st.floats(allow_nan=False),
).map(_number_text)
# Number literals written as arithmetic or as `float(...)` stand for their value
# (SPEC.md section 3), and a comparison with one that raises gives its error.
# Operands are small, so nothing comes near "too large to compute".
SMALL = st.one_of(st.integers(-3, 20).map(str), st.sampled_from(("0.5", "1.5", "2.0")))
ARITHMETIC = st.one_of(
    st.sampled_from(
        (
            *("60 * 60", "2 ** 64", "2 ** 64 - 1", "7 // 2 + 0.5", "1 << 3"),
            *("-(2 ** 3)", "2 ** 53 + 1", "10 ** 400", "0.1 + 0.2", "1 / 3"),
            *("2 ** -1", "1e308 * 10", "-2 ** 1100", "float('inf') - float('inf')"),
        )
    ),
    st.builds(
        "{} {} {}".format,
        SMALL,
        st.sampled_from(("+", "-", "*", "/", "//", "%", "**", "<<")),
        SMALL,
    ),
)
FLOAT_CALLS = st.sampled_from(("float('inf')", "float('-inf')", "-float('inf')"))


@st.composite
def number_literals(draw: st.DrawFn) -> str:
    """Mostly plain numbers; now and then arithmetic, infinity or NaN."""
    shape = draw(st.integers(0, 23))
    if shape == 0:
        return draw(ARITHMETIC)
    if shape == 1:
        return draw(FLOAT_CALLS)
    if shape == 2:
        return "float('nan')"
    if shape == 3:
        return draw(st.sampled_from(RAISING_OPERANDS))
    return draw(NUMBERS)


LENGTHS = st.one_of(st.integers(-1, 6), st.sampled_from((2.5, 3.0, 40, True))).map(repr)


@st.composite
def length_literals(draw: st.DrawFn) -> str:
    if draw(st.integers(0, 23)) == 0:
        return draw(st.sampled_from(RAISING_OPERANDS))
    return draw(LENGTHS)


TEXTS = st.one_of(
    st.sampled_from(("", "a", "push", "é", "'")),
    # A text chosen only for its length must not turn out to be one of these.
    st.builds(str.__mul__, st.sampled_from("ax 0"), st.integers(1, 4)),
    st.text(max_size=4),
).map(ascii)
SINGLETONS = st.sampled_from(("None", "True", "False"))


@st.composite
def literal_values(draw: st.DrawFn, depth: int = 2) -> str:
    """Constants, collections of them, `not` of those, and comparisons inside.

    Every part is put in brackets; `ast.unparse` removes those not needed.
    """
    shape = draw(st.integers(0, 10 if depth else 4))
    if shape <= 3:
        return draw(st.sampled_from(CONSTANTS))
    if shape == 4:
        return draw(st.sampled_from((*NEGATED_CONSTANTS, *WRITTEN_NUMBERS)))
    if shape == 5:
        return f"({draw(literal_comparisons(depth - 1))})"
    inner = draw(st.lists(literal_values(depth - 1), max_size=3))
    items = ", ".join(f"({item})" for item in inner)
    if shape == 6:
        return f"({items},)" if inner else "()"
    if shape == 7:
        return f"[{items}]"
    if shape == 8:
        return f"{{{items}}}" if inner else "{0}"
    if shape == 9:
        keys = draw(st.lists(literal_values(depth - 1), max_size=2))
        pairs = zip(keys, inner, strict=False)
        return "{" + ", ".join(f"({key}): ({value})" for key, value in pairs) + "}"
    return f"not ({draw(literal_values(depth - 1))})"


@st.composite
def literal_containers(draw: st.DrawFn, depth: int) -> str:
    """Something to look a value up in; mostly a collection or a text."""
    found = draw(literal_values(depth))
    while draw(st.integers(0, 3)) and found in NOT_CONTAINERS:
        found = draw(literal_values(depth))
    return found


@st.composite
def literal_comparisons(draw: st.DrawFn, depth: int = 1) -> str:
    terms = [draw(literal_values(depth))]
    for _ in range(draw(st.sampled_from((1, 1, 1, 2)))):
        op = draw(st.sampled_from(LITERAL_OPS))
        in_ = op.endswith("in")
        right = literal_containers(depth) if in_ else literal_values(depth)
        terms += [op, f"({draw(right)})"]
    terms[0] = f"({terms[0]})"
    return " ".join(terms)


@st.composite
def literal_operands(draw: st.DrawFn) -> str:
    """An operand that is not opaque although it is no reference (SPEC.md 3.1)."""
    shape = draw(st.integers(0, 9))
    if shape <= 3:
        text = draw(literal_values())
    elif shape == 4:
        text = draw(st.sampled_from(RAISING))
    else:
        text = draw(literal_comparisons())
    return ast.unparse(ast.parse(text, mode="eval"))


@st.composite
def literal_conditions(draw: st.DrawFn) -> str:
    """A whole condition of literal operands joined by `and`, `or` and `not`."""
    text = draw(literal_operands())
    for _ in range(draw(st.integers(0, 2))):
        joined = f"({text}) {draw(st.sampled_from(('and', 'or')))} "
        text = joined + f"({draw(literal_operands())})"
        if draw(st.integers(0, 3)) == 0:
            text = f"not ({text})"
    return ast.unparse(ast.parse(text, mode="eval"))


@st.composite
def atoms(draw: st.DrawFn, terms: tuple[str, ...]) -> str:
    term = draw(st.sampled_from(terms))
    numbers = length_literals() if term.startswith("len(") else number_literals()
    if draw(st.integers(0, 79)) == 0:
        term = f"bool({term})"  # compared, it is an unknown call; alone, the term
    anything = st.one_of(numbers, numbers, TEXTS, SINGLETONS)
    shape = draw(st.integers(0, 17))
    if shape == 17:
        return draw(stepped_chains(terms))
    if shape == 16:
        return draw(literal_operands())
    if shape <= 4:
        op, number = draw(st.sampled_from(ORDER)), draw(numbers)
        return f"{term} {op} {number}" if shape else f"{number} {op} {term}"
    if shape <= 6:
        return f"{term} {draw(st.sampled_from(EQUAL))} {draw(anything)}"
    if shape <= 8:
        left, right = (draw(st.sampled_from(ORDER + EQUAL)) for _ in range(2))
        one, two = draw(numbers), draw(numbers)
        if draw(st.integers(0, 3)) == 0:  # a step between two literals
            two = one if draw(st.booleans()) else two
            if draw(st.booleans()):
                return f"{term} {left} {one} {right} {two}"
            return f"{one} {left} {two} {right} {term}"
        return f"{one} {left} {term} {right} {two}"
    if shape <= 10:
        op = draw(st.sampled_from(("in", "not in")))
        if draw(st.integers(0, 3)) == 0:
            return f"{term} {op} {draw(st.sampled_from(EMPTY_SETS))}"
        plain = draw(st.integers(0, 3)) == 0
        items = draw(
            st.lists(SINGLETONS if plain else anything, min_size=1, max_size=4)
        )
        inside = ", ".join(items)
        opening = draw(st.sampled_from(("({},)", "[{}]", "{{{}}}")))
        return f"{term} {op} {opening.format(inside)}"
    if shape == 11:
        return f"{term} {draw(st.sampled_from(('is', 'is not')))} {draw(SINGLETONS)}"
    if shape == 12:
        return f"{term} {draw(st.sampled_from(EQUAL))} {term}"
    if shape == 13:
        rare = (*OPAQUE, "True", "False", f"{term} in ()")
        return draw(st.sampled_from(rare))
    return term


# Beside `len()`, a length over 10,000 would make the pair `UNKNOWN` (SPEC.md 4.5).
CHAIN_LENGTHS = ("0", "1", "3", "-1", "1.5")
CHAIN_NUMBERS = (*CHAIN_LENGTHS, "2 ** 64", "float('inf')", "float('nan')")
CHAIN_CONTAINERS = st.sampled_from(("(1, 2)", "[0, 'a']", "{None, 1}", "()", "{}"))
NOT_NUMBERS = st.sampled_from(("'a'", "''", "None"))
CALLS = st.sampled_from(("f(x)", "obj.count()", "is_valid(y)"))


@st.composite
def stepped_chains(draw: st.DrawFn, terms: tuple[str, ...]) -> str:
    """A chain with a step outside the rules: two references compared, `len()` in
    the middle, `in` or `is` beside ordering, a literal step that raises, or an
    unknown call in the middle, which keeps it one opaque part (SPEC.md 3)."""
    shape = draw(st.integers(0, 11))
    term, other = draw(st.sampled_from(terms)), draw(st.sampled_from(terms))
    measured = shape == 3 or any(t.startswith("len(") for t in (term, other))
    number = draw(st.sampled_from(CHAIN_LENGTHS if measured else CHAIN_NUMBERS))
    op, then = (draw(st.sampled_from(ORDER + EQUAL)) for _ in range(2))
    order = draw(st.sampled_from(ORDER))
    lookup = draw(st.sampled_from(("in", "not in")))
    if shape == 0:
        return draw(st.sampled_from(STEPPED))
    if shape == 1:
        return f"{term} {op} {other} {then} {number}"
    if shape == 2:
        return f"{number} {op} {term} {then} {other}"
    if shape == 3:
        length = term if term.startswith("len(") else f"len({term})"
        return f"{number} {op} {length} {then} {other}"
    if shape == 4:
        return f"{number} {order} {term} {lookup} {draw(CHAIN_CONTAINERS)}"
    if shape == 5:
        identity = draw(st.sampled_from(("is", "is not")))
        return f"{term} {identity} {draw(SINGLETONS)} {op} {number}"
    if shape == 6:
        return f"{term} {op} {number} {lookup} {draw(CHAIN_CONTAINERS)}"
    if shape == 7:
        return f"{term} {op} {number} {order} {draw(NOT_NUMBERS)}"
    if shape == 8:
        equal = draw(st.sampled_from(EQUAL))
        return f"{term} {equal} {draw(NOT_NUMBERS)} {op} {number}"
    if shape == 9:
        return f"{number} {order} {draw(NOT_NUMBERS)} {op} {term}"
    end = other if shape == 10 else number
    return f"{term} {op} {draw(CALLS)} {then} {end}"


@st.composite
def if_expressions(draw: st.DrawFn, terms: tuple[str, ...], depth: int) -> str:
    """`b if a else c` of yes/no atoms; the parts may be `if`-expressions too."""
    test, body, orelse = (draw(yes_no_atoms(terms, depth, 8)) for _ in range(3))
    shape = draw(st.integers(0, 4))
    if shape == 0:
        body = test  # `x if x else y` is `x or y`
    elif shape == 1:
        orelse = test  # `y if x else x` is `x and y`
    elif shape == 2:
        return draw(st.sampled_from(IF_EXPRESSIONS))
    return f"({body}) if ({test}) else ({orelse})"


@st.composite
def vocabularies(draw: st.DrawFn) -> tuple[str, ...]:
    """A few terms for both conditions, so that they talk about the same things."""
    families = draw(st.lists(st.sampled_from(FAMILIES), min_size=1, max_size=2))
    choices = sorted({term for family in families for term in family})
    return tuple(draw(st.lists(st.sampled_from(choices), min_size=1, max_size=3)))


@st.composite
def conditions(draw: st.DrawFn, terms: tuple[str, ...]) -> str:
    text = draw(yes_no_atoms(terms))
    for _ in range(draw(st.integers(0, 3))):
        joined = f"({text}) {draw(st.sampled_from(('and', 'or')))} "
        text = joined + f"({draw(yes_no_atoms(terms))})"
        if draw(st.integers(0, 3)) == 0:
            text = f"not ({text})"
        elif draw(st.integers(0, 63)) == 0:
            text = f"bool({text})"
    return ast.unparse(ast.parse(text, mode="eval"))


@st.composite
def yes_no_atoms(
    draw: st.DrawFn, terms: tuple[str, ...], depth: int = 2, rarity: int = 20
) -> str:
    """An atom, now and then as `bool(...)`, which stands for it (SPEC.md 3), or
    one in `rarity` an `if`-expression, nested up to `depth` deep."""
    if depth and draw(st.integers(1, rarity)) == 1:
        return draw(if_expressions(terms, depth - 1))
    text = draw(atoms(terms))
    while draw(st.integers(0, 63)) == 0:
        text = f"bool({text})"
    return text


def supported_conditions(terms: tuple[str, ...]) -> st.SearchStrategy[str]:
    """Conditions that Flipline has to answer, so without mixed uses."""
    return conditions(terms).filter(lambda text: not oracle.conflicts(text, "True"))


# --- edits -------------------------------------------------------------------


def _operands(tree: ast.Expression) -> Iterator[tuple[ast.AST, str, int | None]]:
    """Every place that holds a truth value."""
    places: list[tuple[ast.AST, str, int | None]] = [(tree, "body", None)]
    while places:
        place = places.pop()
        yield place
        node = _at(place)
        if isinstance(node, ast.BoolOp):
            places += [(node, "values", index) for index in range(len(node.values))]
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            places.append((node, "operand", None))
        elif isinstance(node, ast.IfExp):
            places += [(node, name, None) for name in ("test", "body", "orelse")]


def _at(place: tuple[ast.AST, str, int | None]) -> ast.expr:
    parent, name, index = place
    held = getattr(parent, name)
    return held if index is None else held[index]


def _put(place: tuple[ast.AST, str, int | None], node: ast.expr) -> None:
    parent, name, index = place
    if index is None:
        setattr(parent, name, node)
    else:
        getattr(parent, name)[index] = node


def _not(node: ast.expr) -> ast.expr:
    return ast.UnaryOp(ast.Not(), node)


def _compare(left: ast.expr, op: ast.cmpop, right: ast.expr) -> ast.expr:
    return ast.Compare(left, [op], [right])


def _is_written_out(node: ast.expr) -> bool:
    """A number literal written as arithmetic or as `float(...)`."""
    plain = isinstance(node, ast.Constant) or (
        isinstance(node, ast.UnaryOp) and isinstance(node.operand, ast.Constant)
    )
    return not plain and oracle.literal(node)[0]


def _rewrites(node: ast.expr) -> Iterator[ast.expr]:
    """Other ways to write a condition; most of them mean the same."""
    yield _not(_not(node))
    yield ast.BoolOp(ast.And(), [node, node])
    if oracle.is_bool_call(node):
        yield node.args[0]  # type: ignore[attr-defined]
    if isinstance(node, ast.BoolOp):
        swapped = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        yield _not(ast.BoolOp(swapped, [_not(value) for value in node.values]))
        yield ast.BoolOp(node.op, node.values[::-1])
        first, rest = node.values[0], node.values[1:]
        others = rest[0] if len(rest) == 1 else ast.BoolOp(node.op, rest)
        if isinstance(node.op, ast.Or):
            yield ast.IfExp(first, first, others)  # `x or y` as `x if x else y`
        else:
            yield ast.IfExp(first, others, first)
    if isinstance(node, ast.IfExp):
        test, body, orelse = node.test, node.body, node.orelse
        yield ast.IfExp(_not(test), orelse, body)
        yield _not(ast.IfExp(test, _not(body), _not(orelse)))
        either = ast.BoolOp(ast.And(), [_not(test), orelse])
        yield ast.BoolOp(ast.Or(), [ast.BoolOp(ast.And(), [test, body]), either])
        if ast.dump(test) == ast.dump(body):
            yield ast.BoolOp(ast.Or(), [test, orelse])
        if ast.dump(test) == ast.dump(orelse):
            yield ast.BoolOp(ast.And(), [test, body])
    if not isinstance(node, ast.Compare):
        return
    terms = [node.left, *node.comparators]
    for place, term in enumerate(terms):
        if _is_written_out(term):  # `2 ** 64` becomes `18446744073709551616`
            value = oracle.literal(term)[1]
            if not oracle.is_nan(value):
                folded = [*terms[:place], ast.Constant(value), *terms[place + 1 :]]
                yield ast.Compare(folded[0], node.ops, folded[1:])
    if len(node.ops) > 1:
        links = list(zip(terms, node.ops, terms[1:], strict=False))
        yield ast.BoolOp(ast.And(), [_compare(*link) for link in links])
        for end, kept in ((0, slice(1, None)), (-1, slice(None, -1))):
            left, _, right = links[end]
            if oracle.literal(left)[0] and oracle.literal(right)[0]:
                rest = terms[kept]  # the chain without its step between literals
                yield ast.Compare(rest[0], node.ops[kept], rest[1:])
        return
    op, (left, right) = node.ops[0], terms
    yield _not(_compare(left, NEGATED[type(op)](), right))
    if type(op) in oracle.MIRROR and not isinstance(op, (ast.Is, ast.IsNot)):
        yield _compare(right, oracle.MIRROR[type(op)](), left)
    if isinstance(right, (ast.Tuple, ast.List, ast.Set)) and len(right.elts) > 1:
        inside = isinstance(op, ast.In)
        link, join = (ast.Eq(), ast.Or()) if inside else (ast.NotEq(), ast.And())
        yield ast.BoolOp(join, [_compare(left, link, item) for item in right.elts])
        yield _compare(left, op, ast.Tuple(right.elts, ast.Load()))
    empty_lookup = isinstance(op, (ast.In, ast.NotIn)) and oracle.elements(right) == []
    if empty_lookup and not oracle.is_literal_operand(left):  # `[] in set()` is opaque
        for text in EMPTY_CONTAINERS:
            empty = ast.parse(text, mode="eval").body
            if ast.dump(empty) != ast.dump(right):
                yield _compare(left, type(op)(), empty)


def _changes(tree: ast.Expression) -> Iterator[Callable[[], None]]:
    """Small edits that usually change what the condition decides."""
    fixed = {
        id(part)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Subscript, ast.JoinedStr, ast.Call))
        for part in ast.walk(node)
    }
    negative = {
        id(node.operand) for node in ast.walk(tree) if isinstance(node, ast.UnaryOp)
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.BoolOp):
            swapped = ast.Or() if isinstance(node.op, ast.And) else ast.And()
            yield lambda node=node, op=swapped: setattr(node, "op", op)
            yield lambda node=node: node.values.reverse()
        elif isinstance(node, ast.Compare):
            for index, old in enumerate(node.ops):
                family = next(f for f in SAME_FAMILY if type(old) in f)
                for op in family:
                    if not isinstance(old, op):
                        yield (
                            lambda node=node, index=index, op=op: node.ops.__setitem__(
                                index, op()
                            )
                        )
        elif isinstance(node, ast.IfExp):
            yield lambda node=node: _swap_branches(node)
        elif isinstance(node, ast.Constant) and id(node) not in fixed:
            for value in _neighbours(node.value, id(node) in negative):
                yield lambda node=node, value=value: setattr(node, "value", value)


def _swap_branches(node: ast.IfExp) -> None:
    node.body, node.orelse = node.orelse, node.body


def _neighbours(value: object, negative: bool) -> Iterator[object]:
    if isinstance(value, bool):
        yield not value
    elif isinstance(value, str):
        yield value + "a"
    elif isinstance(value, (int, float)):
        yield value + 1
        if not negative and value >= 1:
            yield value - 1
        if isinstance(value, float):
            yield math.nextafter(value, math.inf)
        elif value < 2**53:
            yield value + 0.5


def edited(draw: st.DrawFn, text: str, meaning: bool) -> str:
    tree = copy.deepcopy(ast.parse(text, mode="eval"))
    if meaning:
        changes = list(_changes(tree))
        if changes:
            changes[draw(st.integers(0, len(changes) - 1))]()
    else:
        places = list(_operands(tree))
        place = places[draw(st.integers(0, len(places) - 1))]
        options = list(_rewrites(_at(place)))
        _put(place, options[draw(st.integers(0, len(options) - 1))])
    return ast.unparse(tree)


@st.composite
def pairs(draw: st.DrawFn) -> tuple[str, str]:
    """An old and a new condition, usually near-equal."""
    terms = draw(vocabularies())
    special = draw(st.integers(0, 43))
    if special == 0:
        old = draw(st.sampled_from(CROWDED))
    elif special == 1:
        both = draw(st.sampled_from(CONFLICTING))
        old = " and ".join(f"({draw(atoms((term,)))})" for term in both)
    elif special == 2:
        old, new = draw(st.sampled_from(FALSE_OBJECTS))
        return old, edited(draw, new, meaning=False)
    elif special <= 5:
        old, new = draw(st.sampled_from(NOTED))
        return old, edited(draw, new, meaning=False)
    elif special <= 7:
        old, new = draw(st.sampled_from(TRUTHY))
        return old, edited(draw, new, meaning=False)
    elif special <= 9:
        old = draw(literal_conditions())
        other = draw(st.integers(0, 2))  # edits of literals seldom change an answer
        if other == 0:
            return old, f"not ({old})"  # differs, unless it raises
        if other == 1:
            return old, draw(st.one_of(literal_conditions(), SINGLETONS))
    elif special <= 11:
        old, new = draw(st.sampled_from(LITERAL_FORMS))
        return old, edited(draw, new, meaning=draw(st.integers(0, 2)) == 0)
    elif special <= 13:
        old, new = draw(st.sampled_from(MEMBERSHIP))
        if draw(st.booleans()):  # most rewrites leave no single lookup
            new = edited(draw, new, meaning=False)
        return old, new
    elif special <= 15:
        old, new = draw(st.sampled_from(MISSING_CHILDREN))
        return old, edited(draw, new, meaning=False)
    elif special <= 21:
        return draw(tried_pairs(special - 16))
    else:
        old = draw(conditions(terms))
        if draw(st.integers(0, 9)) == 0:
            return old, draw(conditions(terms))
    changes_meaning = draw(st.booleans())
    new = old
    for _ in range(draw(st.integers(0 if changes_meaning else 1, 3))):
        new = edited(draw, new, meaning=False)
    if changes_meaning:
        new = edited(draw, new, meaning=True)
    return old, new


@st.composite
def tried_parts(draw: st.DrawFn, shape: int) -> str:
    """An opaque part of a kind that real values can settle (SPEC.md 5.4)."""
    one, two = draw(
        st.lists(st.sampled_from(TRIED_TERMS), min_size=2, max_size=2, unique=True)
    )
    if shape == 0:
        if draw(st.integers(0, 2)) == 0:  # a chain that stands for its steps (3)
            first, then = (draw(st.sampled_from(ORDER)) for _ in range(2))
            return f"{one} {first} {two} {then} {draw(st.sampled_from(TRIED_NUMBERS))}"
        return f"{one} {draw(st.sampled_from(ORDER + EQUAL))} {two}"
    if shape == 1:
        sign = draw(st.sampled_from(("+", "-", "*", "//", "%")))
        operand = draw(st.sampled_from((two, "1", "2")))
        op, number = (
            draw(st.sampled_from(ORDER + EQUAL)),
            draw(st.sampled_from(TRIED_NUMBERS)),
        )
        return f"{one} {sign} {operand} {op} {number}"
    if shape == 2:
        op, text = draw(st.sampled_from(ORDER)), draw(st.sampled_from(TRIED_TEXTS))
        return f"{one} {op} {text}" if draw(st.booleans()) else f"{text} {op} {one}"
    if shape == 3:
        op = draw(st.sampled_from(("in", "not in")))
        lookup = draw(st.integers(0, 3))
        if lookup == 0:
            return f"{one} {op} {two}"
        if lookup == 1:
            return f"{one} {op} 'abc'"
        if lookup == 2:  # beside them, the empty set that the model reads
            return f"{one} {op} {draw(st.sampled_from(EMPTY_SETS))}"
        return f"{draw(st.sampled_from(TRIED_TEXTS))} {op} {one}"
    return f"{one} {draw(st.sampled_from(ORDER))} {draw(st.sampled_from(TRIED_TUPLES))}"


@st.composite
def tried_pairs(draw: st.DrawFn, first: int) -> tuple[str, str]:
    """A pair that only real values tried before `MAYBE` may tell apart.

    Its first part is of the kind `first` of `tried_parts`, as Hypothesis picks
    the earlier kinds of a permutation far more often; the others are of other
    kinds. Beyond the five kinds, a pair that the values may not tell apart.
    """
    if first >= 5:
        return draw(st.sampled_from(HARD_TO_TRY))
    others = draw(st.permutations([shape for shape in range(5) if shape != first]))
    shapes = [first, *others[: draw(st.integers(1, 2))]]
    parts = [draw(tried_parts(shape)) for shape in shapes]
    if draw(st.integers(0, 2)) == 0:  # beside a part that the model reads
        parts.append(draw(atoms(("x", "u.a", "d['n']"))))
    old = parts[0]
    for part in parts[1:]:
        old = f"({old}) {draw(st.sampled_from(('and', 'or')))} ({part})"
    old = ast.unparse(ast.parse(old, mode="eval"))
    return old, edited(draw, old, meaning=draw(st.integers(0, 3)) > 0)


def constructs(*texts: str) -> set[str]:
    """Which of the constructs named in SPEC.md section 12 a pair contains."""
    found = set()
    for text in texts:
        tree = ast.parse(text, mode="eval")
        inside_literals = set()
        for place in _operands(tree):
            operand = _at(place)
            if oracle.is_literal_operand(operand):
                inside_literals |= {id(node) for node in ast.walk(operand)}
                bare = isinstance(operand, ast.Constant)
                if not (bare and isinstance(operand.value, bool)):
                    found.add("literal operand")  # `True` and `False` were before
        if oracle.is_variable(tree.body, "bool"):
            found.add("bool as a name")
        for node in ast.walk(tree):
            if oracle.is_bool_call(node):
                found.add("bool()")
            if id(node) in inside_literals:
                continue  # counted as a literal operand, not as what it holds
            if isinstance(node, (ast.BinOp, ast.Call)) and oracle.literal(node)[0]:
                nan = oracle.is_nan(oracle.literal(node)[1])
                found.add("NaN literal" if nan else "arithmetic literal")
            if isinstance(node, ast.Compare):
                terms = [node.left, *node.comparators]
                if any(map(oracle.literal_error, terms)):
                    found.add("raising literal")
                if len(node.ops) > 1:
                    found.add("chained comparison")
                    if any(
                        oracle.literal(left)[0] and oracle.literal(right)[0]
                        for left, right in itertools.pairwise(terms)
                    ):
                        found.add("literal step")
                if isinstance(node.ops[0], (ast.In, ast.NotIn)):
                    found.add("membership")
                    if oracle.is_empty_set(node.comparators[0]):
                        found.add("empty set")
                found |= _opaque_kinds(node)
            elif isinstance(node, ast.Subscript):
                found.add("dict")
            elif isinstance(node, ast.Attribute) and oracle.path(node):
                found.add("attribute chain")
            elif isinstance(node, ast.Call) and oracle.measured(node):
                found.add("len")
    pair = oracle.Pair(*texts)
    if pair.if_expressions:
        found.add("if-expression")  # only where a yes/no is asked
    if pair.split_chains:
        found.add("split chain")
    for key in pair.unknowns:
        is_call = isinstance(ast.parse(key, mode="eval").body, ast.Call)
        found.add("unknown call" if is_call else "opaque part")
    plain = not (oracle.unknown_calls(*texts) or oracle.loose_identities(*texts))
    if pair.unknowns and plain:
        found.add("tried values")  # before `MAYBE`, real values are (SPEC.md 5.4)
    return found


def _opaque_kinds(node: ast.Compare) -> set[str]:
    """The kinds of opaque part in a comparison that real values can settle."""
    found = set()
    if oracle.is_literal_operand(node):
        return found
    terms = [node.left, *node.comparators]
    for left, op, right in zip(terms, node.ops, terms[1:], strict=False):
        both = (left, right)
        if isinstance(op, (ast.In, ast.NotIn)):
            text = isinstance(right, ast.Constant) and isinstance(right.value, str)
            if oracle.path(right) or text:
                found.add("in a variable or text")
            continue
        named = [oracle.path(term) or oracle.measured(term) for term in both]
        if all(named) and ast.dump(left) != ast.dump(right):
            found.add("two variables")
        if any(_is_arithmetic(term) for term in both):
            found.add("arithmetic")
        if isinstance(op, oracle.ORDERING):
            if any(
                isinstance(t, ast.Constant) and isinstance(t.value, str) for t in both
            ):
                found.add("text ordering")
            if any(isinstance(term, ast.Tuple) for term in both):
                found.add("tuple ordering")
    return found


def _is_arithmetic(term: ast.expr) -> bool:
    """Arithmetic on a name, which only real values can settle."""
    if not isinstance(term, ast.BinOp) or oracle.literal(term)[0]:
        return False
    return any(oracle.path(node) for node in ast.walk(term))


# --- checks of the generator -------------------------------------------------


def test_noted_pairs_disagree_only_on_fractions_or_nan() -> None:
    for old, new in NOTED:
        search = oracle.Search(old, new)
        found = list(search)
        assert search.complete
        assert found, (old, new)
        fractions = [contains(d.values, oracle.is_fraction) for d in found]
        nans = [contains(d.values, oracle.is_nan) for d in found]
        assert all(fractions) or all(nans), (old, new, found)


def accepted_labels(old: str, new: str) -> list[str]:
    """Of the witnesses and labels that the spec fixes, those that pass the checks.

    An object's replay is `N(...)`, which `repr` writes as `namespace(...)`.
    """
    accepted = []
    for case in fixed_cases(oracle.Pair(old, new)):
        replays = {
            name: repr(value).replace("namespace(", "N(")
            for name, value in case.values.items()
        }
        for label in LABELS:
            try:
                report(old, new, (label, replays))
            except AssertionError:
                continue
            accepted.append(label)
    return accepted


@pytest.mark.parametrize(("old", "new"), TRUTHY)
def test_truthy_pairs_can_only_be_labelled_truthiness(old: str, new: str) -> None:
    """Of the simplest witnesses and labels the spec fixes, only one passes."""
    assert accepted_labels(old, new) == ["truthiness"]


@pytest.mark.parametrize(("old", "new"), MEMBERSHIP)
def test_membership_pairs_can_only_be_labelled_membership(old: str, new: str) -> None:
    assert accepted_labels(old, new) == ["membership"]


@pytest.mark.parametrize(("old", "new"), MISSING_CHILDREN)
def test_some_witness_of_these_pairs_is_labelled_missing(old: str, new: str) -> None:
    pair = oracle.Pair(old, new)
    labels = [possible_labels(pair, case) for case in fixed_cases(pair)]
    assert {MISSING} in labels, labels


def test_false_object_pairs_need_one() -> None:
    for old, new in FALSE_OBJECTS:
        search = oracle.Search(old, new)
        found = list(search)
        assert search.complete
        assert found, (old, new)
        for disagreement in found:
            assert contains(disagreement.values, is_false_object), disagreement


def test_pairs_cover_the_grammar_and_both_answers() -> None:
    seen: Counter[str] = Counter()

    @settings(
        max_examples=400,
        derandomize=True,
        deadline=None,
        suppress_health_check=list(HealthCheck),
    )
    @given(pairs())
    def collect(pair: tuple[str, str]) -> None:
        if oracle.conflicts(*pair):
            seen["conflicting"] += 1
            return
        seen.update(constructs(*pair))
        seen["pairs"] += 1
        if oracle.find_disagreement(*pair) is None:
            seen["agree"] += 1

    collect()
    assert seen["pairs"] >= 300
    assert all(seen[name] >= 5 for name in CONSTRUCTS), seen
    # About one in ten: a family's root compared with a number or a text and also
    # followed by steps is enough (section 3.2).
    assert 3 <= seen["conflicting"] <= 60, seen
    assert 0.15 <= seen["agree"] / seen["pairs"] <= 0.85, seen
