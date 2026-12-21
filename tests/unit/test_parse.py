import ast
import math
import sys
import time
import tracemalloc
import warnings
from random import Random
from types import CodeType
from types import SimpleNamespace as N

import pytest

from flipline.compare import check
from flipline.errors import FliplineError, InputError, Unsupported, exit_code
from flipline.evaluate import unknown_calls
from flipline.limits import TOO_LONG_NUMBER
from flipline.parse import Attribute, Key, Reference, Use, parse, parse_pair
from flipline.values import values_for


@pytest.mark.parametrize(
    ("source", "line", "column"),
    [
        ("", 1, 1),
        (" \t\n", 1, 1),
        ("x <", 1, 4),
        ("  x <", 1, 6),
        ("x\0", 1, 2),
        ("(x\nand \0)", 2, 5),
        ("(x and\n é <)", 2, 5),
        ("é == 1 y", 1, 8),
        ("(x < 1", 1, 1),
        ("x = 5", 1, 3),
        ("x < 1\ny < 2", 2, 1),
        ("# only a comment", 1, 1),
        ("x == '\ud800'", 1, 7),
    ],
)
def test_input_errors_give_a_position(source: str, line: int, column: int) -> None:
    with pytest.raises(InputError) as caught:
        parse(source)
    assert (caught.value.line, caught.value.column) == (line, column)
    assert exit_code(caught.value) == 64


def test_spaces_around_a_condition_are_allowed() -> None:
    tree = parse("  x < 5 ").tree
    assert (tree.lineno, tree.col_offset, tree.end_col_offset) == (1, 2, 7)


def test_python_warnings_stay_silent() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        parse(r"x == '\d'")
    assert caught == []


def test_length_limit() -> None:
    assert parse("x".ljust(10_000))
    with pytest.raises(Unsupported, match="^input too long: x"):
        parse("x".ljust(10_001))


def test_case_50_a_million_characters_is_rejected_instantly() -> None:
    start = time.perf_counter()
    with pytest.raises(Unsupported) as caught:
        parse("x" * 1_000_000)
    assert time.perf_counter() - start < 0.5
    assert caught.value.kind == "input too long"


@pytest.mark.parametrize(
    "source",
    [
        "not " * 200 + "x",
        "x" + ".a" * 200,
        "x" + " + 1" * 199 + " > 0",
        " or ".join(["x"] * 1_000),
        "(" * 150 + "x" + ")" * 150,
    ],
)
def test_nesting_up_to_the_limit_is_allowed(source: str) -> None:
    assert parse(source)


@pytest.mark.parametrize(
    "source",
    [
        "not " * 201 + "x",
        "not " * 2_000 + "x",
        "-" * 9_000 + "x",
        "(" * 201 + "x" + ")" * 201,
        "(" * 9_000,
        "x" + ".a" * 4_900,
        "x" + "[0]" * 3_000,
        "x" + " + x" * 2_400,
        "f(" * 201 + "x" + ")" * 201,
    ],
)
def test_case_22_deep_nesting_is_rejected_without_a_crash(source: str) -> None:
    with pytest.raises(Unsupported) as caught:
        parse(source)
    assert caught.value.kind == "too deeply nested"


def test_case_22_exact_text_is_rejected_without_a_crash() -> None:
    # 20,001 characters, so the length limit rejects it before its nesting is seen.
    with pytest.raises(Unsupported):
        parse("not " * 5_000 + "x")


def test_deep_nesting_names_the_first_part_past_the_limit() -> None:
    with pytest.raises(Unsupported) as caught:
        parse("é or (\n" + "not " * 201 + "x)")
    error = caught.value
    assert (error.text, error.line, error.column) == ("not x", 2, 801)


@pytest.mark.parametrize(
    ("source", "kind", "text", "line", "column"),
    [
        ("(n := 5) > 3", ":=", "n := 5", 1, 2),
        ("x or (lambda: 1)", "lambda", "lambda: 1", 1, 7),
        ("x and (await y)", "await", "await y", 1, 8),
        ("(yield x)", "yield", "yield x", 1, 2),
        ("(yield from x)", "yield from", "yield from x", 1, 2),
        ("[i for i in x]", "list comprehension", "[i for i in x]", 1, 1),
        ("x in {i for i in y}", "set comprehension", "{i for i in y}", 1, 6),
        ("{i: 1 for i in x}", "dict comprehension", "{i: 1 for i in x}", 1, 1),
        ("any(i for i in x)", "generator expression", "(i for i in x)", 1, 4),
        ("f(*x)", "starred expression", "*x", 1, 3),
        ("x == 'é' and (\n  é in [*y])", "starred expression", "*y", 2, 9),
        ("f'{(n := 5)}'", ":=", "n := 5", 1, 5),
    ],
)
def test_unsupported_syntax_is_named_and_located(
    source: str, kind: str, text: str, line: int, column: int
) -> None:
    with pytest.raises(Unsupported) as caught:
        parse(source)
    error = caught.value
    assert (error.kind, error.text) == (kind, text)
    assert (error.line, error.column) == (line, column)


def test_case_19_names_the_walrus() -> None:
    with pytest.raises(Unsupported) as caught:
        parse("(n := 5) > 3")
    assert str(caught.value) == ":=: n := 5 at line 1, column 2"


@pytest.mark.parametrize(
    "source",
    [
        "x + y * 2 > ~z",
        "x if y else z",
        "f'{x!r:>{width}}' == y",
        "x[1:2] == [1, (2, 3), {4}, {'a': 5, **y}]",
        "f(x, key=1, **options)",
        "sys.version_info >= (3, 8)",
        "x == b'a' or x is ... or x == 1j",
    ],
)
def test_other_expressions_are_allowed(source: str) -> None:
    assert parse(source)


def described(use: Use) -> str:
    # As text, because 1, 1.0 and True are equal but are different literals.
    subject = "len " if use.with_len else ""
    container = " in set" if use.in_set else ""
    return f"{subject}{use.kind} {list(use.literals)}{container}"


def uses(source: str) -> dict[str, list[str]]:
    references = parse(source).references
    return {
        str(name): [described(u) for u in found] for name, found in references.items()
    }


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("age", {"age": ["truth []"]}),
        ("not age", {"age": ["truth []"]}),
        (
            "a and (b or not c)",
            {"a": ["truth []"], "b": ["truth []"], "c": ["truth []"]},
        ),
        ("True or False", {}),
        ("x > 18", {"x": ["order [18]"]}),
        ("18 < x", {"x": ["order [18]"]}),
        ("x < -5", {"x": ["order [-5]"]}),
        ("x >= -1.5", {"x": ["order [-1.5]"]}),
        ("0 < x < 1", {"x": ["order [0]", "order [1]"]}),
        ("0 < x == 1.0", {"x": ["order [0]", "equality [1.0]"]}),
        ("x == 'a'", {"x": ["equality ['a']"]}),
        ("None != x", {"x": ["equality [None]"]}),
        ("x == x", {"x": ["equality []"]}),
        ("d['a'] != d[\"a\"]", {"d['a']": ["equality []"]}),
        ("len(x) == len(x)", {"x": ["len equality []"]}),
        ("x is None", {"x": ["identity [None]"]}),
        ("x is not True", {"x": ["identity [True]"]}),
        ("x in (1, -2, 'a', None)", {"x": ["membership [1, -2, 'a', None]"]}),
        ("x not in [1]", {"x": ["membership [1]"]}),
        ("x in {1, 2}", {"x": ["membership [1, 2] in set"]}),
        ("x in ()", {"x": ["membership []"]}),
        ("len(x) > 3", {"x": ["len order [3]"]}),
        ("len(x) and x", {"x": ["len truth []", "truth []"]}),
        ("len(x.a) in (1, 2)", {"x.a": ["len membership [1, 2]"]}),
        (
            "x == 1 or x == 1.0 or x == True",
            {"x": ["equality [1]", "equality [1.0]", "equality [True]"]},
        ),
    ],
)
def test_uses_and_literals_of_each_reference(
    source: str, expected: dict[str, list[str]]
) -> None:
    assert uses(source) == expected


@pytest.mark.parametrize(
    ("source", "reference"),
    [
        ("age", Reference("age")),
        ("self.user.age", Reference("self", (Attribute("user"), Attribute("age")))),
        ("data['event']", Reference("data", (Key("event"),))),
        ("items[0]", Reference("items", (Key(0),))),
        ("items[-1]", Reference("items", (Key(-1),))),
        ("data['a'].b[2]", Reference("data", (Key("a"), Attribute("b"), Key(2)))),
    ],
)
def test_reference_steps(source: str, reference: Reference) -> None:
    assert list(parse(source).references) == [reference]
    assert str(reference) == source


def test_membership_is_modelled_up_to_1000_elements() -> None:
    assert "x" in uses(f"x in ({'1,' * 1_000})")
    assert uses(f"x in ({'1,' * 1_001})") == {}


def unknowns(source: str) -> dict[str, list[str]]:
    found = parse(source).unknowns
    return {key: [described(use) for use in found[key].uses] for key in found}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("is_valid(x)", {"is_valid(x)": ["truth []"]}),
        ("not is_valid( x )", {"is_valid(x)": ["truth []"]}),
        ("f(x) and f(y)", {"f(x)": ["truth []"], "f(y)": ["truth []"]}),
        ("f(\"a\") or f('a')", {"f('a')": ["truth []", "truth []"]}),
        ("obj.count() > 3", {"obj.count()": ["order [3]"]}),
        ("3 < f() < 5 or f()", {"f()": ["order [3]", "order [5]", "truth []"]}),
        ("f() in {1, 2}", {"f()": ["membership [1, 2] in set"]}),
        ("f() is None", {"f()": ["identity [None]"]}),
        ("f() == f()", {"f()": ["equality []"]}),
        ("a.b().c()", {"a.b().c()": ["truth []"]}),
        ("len(f(x)) > 3", {"len(f(x))": ["order [3]"]}),
        ("len(x, y)", {"len(x, y)": ["truth []"]}),
        ("len(len(x))", {"len(len(x))": ["truth []"]}),
    ],
)
def test_unknown_calls_and_their_uses(
    source: str, expected: dict[str, list[str]]
) -> None:
    assert unknowns(source) == expected


def test_names_inside_an_unknown_call_are_not_references() -> None:
    assert uses("is_valid(x) and y") == {"y": ["truth []"]}


def test_every_unknown_node_leads_to_its_key() -> None:
    condition = parse("f( x ) > 1 and f(x)")
    nodes = [use.node for use in condition.unknowns["f(x)"].uses]
    assert condition.unknown_nodes == dict.fromkeys(nodes, "f(x)")
    assert [node.col_offset for node in nodes] == [0, 15]


def test_both_sides_of_a_call_compared_with_itself_have_a_key() -> None:
    condition = parse("f() == f() or len(x) == len(x)")
    assert list(condition.unknown_nodes.values()) == ["f()", "f()"]


@pytest.mark.parametrize(
    ("one", "other"),
    [
        ("0x" + "f" * 4_000, "0x" + "e" * 4_000),
        ("f'{\"\u200b\"}'", "f'{\"\u200c\"}'"),
    ],
)
def test_calls_python_cannot_write_back_are_told_apart(one: str, other: str) -> None:
    assert len(parse(f"f({one}) or f({one})").unknowns) == 1
    assert len(parse(f"f({one}) or f({other})").unknowns) == 2


@pytest.mark.parametrize(
    "source",
    [
        "a < b",
        "'.' in name",
        "x in 'abc'",
        "x in [y]",
        "x in {1: 2}",
        "a < f(x) < 3",
        "x < [1] < y",
        "x < x",
        "-x",
        "x + y",
        "x[i]",
        "x[1:2]",
        "x[True]",
        "x[1.5]",
        "f(x).name",
        "x.__class__.__name__",
        "x.__dict__",
        "1 == (x if y else z)",
        "f'{x}'",
        "[x]",
        "1 / 0",
        "[1 / 0]",
        "9 ** 9 ** 9",
        "(-8) ** 0.5",
        "1 + True",
        "'a' * 3",
        "{**{}}",
        "f'a'",
    ],
)
def test_what_cannot_be_modelled_is_one_opaque_part(source: str) -> None:
    condition = parse(source)
    assert condition.references == {}
    assert unknowns(source) == {source: ["truth []"]}
    assert condition.unknown_nodes == {condition.tree: source}


@pytest.mark.parametrize(
    ("source", "key"),
    [
        ("b > a", "a < b"),
        ("b>=a", "a <= b"),
        ("b < a", "a > b"),
        ("b <= a", "a >= b"),
        ("b == a", "a == b"),
        ("b != a", "a != b"),
        ("b is a", "a is b"),
        ("b is not a", "a is not b"),
        ("b in a", "b in a"),
        ("b not in a", "b not in a"),
        ("c > f(b) > a", "c > f(b) > a"),
        ("x + y > 10", "10 < x + y"),
        ("x < None", "None > x"),
        ("x < True", "True > x"),
        ("x is 5", "5 is x"),
        ('s < "b"', "'b' > s"),
        ("sys.version_info >= (3, 8)", "(3, 8) <= sys.version_info"),
        ("y > (a if c else d)", "(a if c else d) < y"),
    ],
)
def test_opaque_comparisons_are_normalised(source: str, key: str) -> None:
    (found,) = parse(source).unknowns
    assert found == key


@pytest.mark.parametrize(
    "source",
    [
        "1 < 2",
        "3 > 2",
        "None",
        "5",
        "-1",
        "-1.5 < 0",
        "''",
        "...",
        "(1, 2)",
        "[]",
        "{}",
        "{1: (2, [None])}",
        "{[]}",
        "1 < 'a'",
        "[] in {1}",
        "not 0",
        "-(-1)",
        "None is None",
        "(1, 2) < (1, 3) == (1, 3)",
        "0 and x",
        "not (x or 1 < 2)",
        "1 + 2",
        "-(1 + 2) < 0",
        "[1 + 2]",
        "float('inf')",
        "2 ** 64 > 1e19",
    ],
)
def test_case_116_operands_of_literals_alone_are_not_opaque(source: str) -> None:
    assert parse(source).unknowns == {}


def test_a_literal_beside_a_reference_is_still_a_comparison() -> None:
    assert uses("x == (1, 2)") == {}
    assert uses("x < -1") == {"x": ["order [-1]"]}


def test_opaque_parts_keep_the_text_as_written() -> None:
    (part,) = parse("x+y > 10").unknowns.values()
    assert part.text == "x + y > 10"


def test_same_opaque_part_written_twice_is_found_once() -> None:
    assert unknowns("a < b and x or b > a") == {"a < b": ["truth []", "truth []"]}
    assert uses("a < b and x or b > a") == {"x": ["truth []"]}


def test_not_is_outside_the_opaque_part() -> None:
    assert list(parse("not b > a").unknowns) == ["a < b"]


ATTRIBUTE_AND_KEY = "x reached both by attribute and by key"
LEN_AND_KEY = "items used both with len() and with a key"
LEN_AND_ATTRIBUTE = "x used both with len() and with an attribute"
SET_AND_KEY = "x used with both a set and a key"
SET_AND_ATTRIBUTE = "x used with both a set and an attribute"


@pytest.mark.parametrize(
    ("old", "new", "kind", "text", "column"),
    [
        ("x.a > 1", 'x["a"] > 1', ATTRIBUTE_AND_KEY, 'x["a"]', 1),
        ('x["a"] > 1', "y and x.b", ATTRIBUTE_AND_KEY, "x.b", 7),
        ('x.a and x["b"].c', "x", ATTRIBUTE_AND_KEY, 'x["b"].c', 9),
        ("x", "x.a.b in (1, 2) or x[0]", ATTRIBUTE_AND_KEY, "x[0]", 20),
        ("x.y.a", "x.y[0]", "x.y reached both by attribute and by key", "x.y[0]", 1),
        (
            "len(items) > 0 and items[0] > 1",
            "items[0] > 1",
            LEN_AND_KEY,
            "items[0]",
            20,
        ),
        ("len(x) > 0 and x.a > 1", "x", LEN_AND_ATTRIBUTE, "x.a", 16),
        ("x.a.b", "len(x) > 2", LEN_AND_ATTRIBUTE, "len(x)", 1),
        (
            "len(x.y) or x.y.z",
            "x",
            "x.y used both with len() and with an attribute",
            "x.y.z",
            13,
        ),
        ("items[0]", "len(items) > 1", LEN_AND_KEY, "len(items)", 1),
        (
            "a[0][1]",
            "len(a[0])",
            "a[0] used both with len() and with a key",
            "len(a[0])",
            1,
        ),
        ('x[0] == "#" and x in {"b"}', "x", SET_AND_KEY, "x", 17),
        ("x in {1, 2}", "x.a", SET_AND_ATTRIBUTE, "x.a", 1),
        ("x.a and x not in {1}", "x", SET_AND_ATTRIBUTE, "x", 9),
        (
            "x.a.b and x.a in {1}",
            "x",
            "x.a used with both a set and an attribute",
            "x.a",
            11,
        ),
    ],
)
def test_cases_98_101_110_and_111_conflicting_shapes(
    old: str, new: str, kind: str, text: str, column: int
) -> None:
    with pytest.raises(Unsupported) as caught:
        parse_pair(old, new)
    error = caught.value
    assert (error.kind, error.text) == (kind, text)
    assert (error.line, error.column) == (1, column)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ('self.user["x"] > 1', "self.name"),
        ("x.a in {1, 2}", "x.b"),
        ("x.a and x in (None, True)", "x.a and y in {1, 2}"),
        ("len(x) in {1, 2}", "x in {1, 2}"),
        ('data["a"].b', 'data["b"]["c"]'),
        ("len(items[0]) > 1", "items[1]"),
        ("len(x.a) > 1", "x.b"),
        ("len(x) > 1", "f(x.a)"),
        ("len(x) > 1", "x.a > y"),
        ("x.a > 1", 'f(x["a"])'),
        ("x.a > 1", 'x["a"] > y'),
        ("len(x) > 1", "x"),
    ],
)
def test_shapes_that_do_not_conflict(old: str, new: str) -> None:
    assert parse_pair(old, new)


@pytest.mark.parametrize(
    ("old", "new", "kind", "text", "column"),
    [
        ("x > 0 and x.real == 5", "x > 0 and False", "x", "x.real", 11),
        ('x == "ab" and x[0] == "a"', 'x == "ab" and False', "x", "x[0]", 15),
        ("x.a == 1.5", "x.a.b", "x.a", "x.a.b", 1),
        ("x.b", "x in (None, 2)", "x", "x", 1),
        ('x["k"] > 1', 'x["k"]["n"] and x["k"] < 1', "x['k']", 'x["k"]["n"]', 1),
    ],
)
def test_case_115_number_or_text_with_steps(
    old: str, new: str, kind: str, text: str, column: int
) -> None:
    with pytest.raises(Unsupported) as caught:
        parse_pair(old, new)
    error = caught.value
    assert error.text == text
    assert error.kind.startswith(f"{kind} compared with a number or text and used")
    assert error.column == column


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("x is not None and x.a > 1", "x.a > 1"),
        ("x == None or x.a", "x != True and x.b"),
        ("x is True and x.a", "x is False"),
        ("x == x and x.a", "x"),
        ("x.a == 1", 'x.b == "a"'),
        ("x in (None, True) and x.a", "x"),
        ("len(x) > 1", 'len(x) == 2 and y.a == "b"'),
        ("x > 1 and f(x.a)", "x"),
    ],
)
def test_comparisons_without_a_number_or_text_keep_steps_supported(
    old: str, new: str
) -> None:
    assert parse_pair(old, new)


def test_a_pair_combines_the_uses_of_both_conditions() -> None:
    pair = parse_pair("x > 1 and a < b", "b > a or x == 2 or f(x)")
    found = {str(name): pair.references[name] for name in pair.references}
    assert {name: [described(use) for use in found[name]] for name in found} == {
        "x": ["order [1]", "equality [2]"]
    }
    assert {key: len(pair.unknowns[key].uses) for key in pair.unknowns} == {
        "a < b": 2,
        "f(x)": 1,
    }


@pytest.mark.parametrize("source", ["", "x <", "x\0"])
def test_case_23_input_errors_on_either_side(source: str) -> None:
    for pair in ((source, "x"), ("x", source)):
        with pytest.raises(InputError, match="at line 1, column"):
            parse_pair(*pair)


def test_broken_multi_line_f_string_is_an_input_error() -> None:
    with pytest.raises(InputError, match=r"at line \d+, column \d+$"):
        parse(" f'''{(\n (% b\"q\"\n)\n)!r:>{(x)}}é\n{(1)}'''")


@pytest.mark.parametrize("source", ["x in {}", "x not in {}", "x in set()"])
def test_an_empty_dict_or_set_call_is_a_set_without_elements(source: str) -> None:
    condition = parse(source)
    (use,) = condition.references[Reference("x")]
    assert (use.kind, use.literals, use.in_set) == ("membership", (), True)
    assert condition.unknowns == {}


def test_set_is_an_unknown_call_where_set_is_a_name() -> None:
    for source in (
        "set and x in set()",
        "x in set() or set.ready",
        "set > 1 and x in set()",
    ):
        assert "x in set()" in parse(source).unknowns
    pair = parse_pair("x in set()", "set")
    assert "x in set()" in pair.unknowns
    assert Reference("x") not in pair.references


def test_set_with_arguments_is_a_call_as_before() -> None:
    assert "x in set(y)" in parse("x in set(y)").unknowns
    assert "x in set(())" in parse("x in set(())").unknowns


def test_the_evaluated_tree_holds_an_empty_set_and_the_text_stays() -> None:
    condition = parse("x in set()")
    assert condition.source == "x in set()"
    assert "Call" not in ast.dump(condition.tree)
    assert list(unknown_calls(condition.tree)) == []


@pytest.mark.parametrize(
    ("source", "literals"),
    [
        ("x > 2**64", [2**64]),
        ("x < 60 * 60", [3600]),
        ("x <= -(2 ** 3)", [-8]),
        ("x >= 7 // 2 + 0.5", [3.5]),
        ("x > 1 << 3", [8]),
        ("x == ~0", [-1]),
        ("x == +5", [5]),
        ("x > float('inf')", [math.inf]),
        ("x > float('-inf')", [-math.inf]),
        ("x > -float('Infinity')", [-math.inf]),
        ("x > 1e308 * 10", [math.inf]),
    ],
)
def test_arithmetic_on_number_literals_stands_for_its_value(
    source: str, literals: list[object]
) -> None:
    (use,) = parse(source).references[Reference("x")]
    assert list(use.literals) == literals


@pytest.mark.parametrize(
    "source",
    [
        "x > 9 ** 9 ** 9",
        "x > (-8) ** 0.5",
        "x > float('1')",
    ],
)
def test_parts_without_a_number_value_stay_as_written(source: str) -> None:
    assert Reference("x") not in parse(source).references


def test_the_text_shown_keeps_the_part_as_written() -> None:
    condition = parse("f(x) > 2**64 or x + 1 > 60 * 60 or g(float('inf'))")
    assert sorted(unknown.text for unknown in condition.unknowns.values()) == [
        "f(x)",
        "g(float('inf'))",
        "x + 1 > 60 * 60",
    ]


def test_float_is_a_call_where_float_is_a_name() -> None:
    assert Reference("x") not in parse("float or x > float('inf')").references
    pair = parse_pair("x > float('inf')", "float")
    assert "x > float('inf')" in [unknown.text for unknown in pair.unknowns.values()]
    assert Reference("x") in parse_pair("x > float('inf')", "float(y) > 1").references


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("x < 1 < 2", {"x": ["order [1]"]}),
        ("1 < 2 < x", {"x": ["order [2]"]}),
        ("x < 1 < 0", {"x": ["order [1]"]}),
        ("2 < 1 < x", {}),
        ("x < 1 < 0 < y", {"x": ["order [1]"]}),
        ("x < 1 < 2 < y", {"x": ["order [1]"], "y": ["order [2]"]}),
        ("x == 1 == 1.0", {"x": ["equality [1]"]}),
        ("x < 2**64 < 2**65", {"x": ["order [18446744073709551616]"]}),
    ],
)
def test_a_step_between_two_literals_is_decided_at_once(
    source: str, found: dict[str, list[str]]
) -> None:
    condition = parse(source)
    assert condition.unknowns == {}
    assert uses(source) == found


@pytest.mark.parametrize(
    ("source", "found", "parts"),
    [
        # `1 < "a"` and `None < 1` raise: a step of literals alone, evaluated.
        ("x < 1 < 'a'", {"x": ["order [1]"]}, {}),
        ("x < None < 1", {}, {"None > x": ["truth []"]}),
        ("x < 1 < 2 in y", {"x": ["order [1]"]}, {"2 in y": ["truth []"]}),
    ],
)
def test_a_chain_with_a_literal_step_that_raises_is_split(
    source: str, found: dict[str, list[str]], parts: dict[str, list[str]]
) -> None:
    assert uses(source) == found
    assert unknowns(source) == parts


@pytest.mark.parametrize(
    ("source", "found", "parts"),
    [
        ("0 < x in (1, 2)", {"x": ["order [0]", "membership [1, 2]"]}, {}),
        ("a < b < 3", {"b": ["order [3]"]}, {"a < b": ["truth []"]}),
        ("c > b > a", {}, {"b < c": ["truth []"], "a < b": ["truth []"]}),
        (
            "0 <= i < len(a)",
            {"i": ["order [0]"]},
            {"i < len(a)": ["truth []"]},
        ),
        (
            "x.a < y['k'] < -1.5 is None",
            {"y['k']": ["order [-1.5]"]},
            {"x.a < y['k']": ["truth []"]},
        ),
    ],
)
def test_a_chain_with_a_step_outside_the_rules_is_its_steps(
    source: str, found: dict[str, list[str]], parts: dict[str, list[str]]
) -> None:
    assert uses(source) == found
    assert unknowns(source) == parts


def test_a_chain_whose_middle_may_change_stays_one_part() -> None:
    # With a variable called len, `len(y)` is an unknown call like any other.
    condition = parse("x < len(y) < z", len_is_a_name=True)
    assert list(condition.unknowns) == ["x < len(y) < z"]
    assert list(parse("x < len(y) < z").unknowns) == ["len(y) > x", "len(y) < z"]


def test_a_step_keeps_the_place_of_its_own_operands() -> None:
    source = "a  <  b  <=  c"
    first, second = parse(source).unknowns
    nodes = {key: node for node, key in parse(source).unknown_nodes.items()}
    assert [ast.get_source_segment(source, nodes[key]) for key in (first, second)] == [
        "a  <  b",
        "b  <=  c",
    ]


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("x if y else z", {"y": ["truth []"], "x": ["truth []"], "z": ["truth []"]}),
        ("not (x if x else y)", {"x": ["truth []", "truth []"], "y": ["truth []"]}),
        (
            "bool(x) if y > 1 else z is None",
            {"y": ["order [1]"], "x": ["truth []"], "z": ["identity [None]"]},
        ),
        (
            "a if (b if c else d) else 0 < e < 1",
            {
                "c": ["truth []"],
                "b": ["truth []"],
                "d": ["truth []"],
                "a": ["truth []"],
                "e": ["order [0]", "order [1]"],
            },
        ),
    ],
)
def test_an_if_expression_is_a_condition_on_its_three_parts(
    source: str, found: dict[str, list[str]]
) -> None:
    assert uses(source) == found
    assert parse(source).unknowns == {}


def test_a_rewritten_chain_gives_what_python_gives() -> None:
    # The steps joined with `and` evaluate a middle operand once per step; for the
    # operands allowed in the middle that gives the same answer or the same error.
    random = Random(8)
    operands = ["x", "y", "x.a", "y[0]", "len(x)", "0", "1", "-1.5", "'a'", "None"]
    sides = [*operands, "x + 1", "f(x)", "[1]", "(1, 2)", "{}"]
    ops = ["<", "<=", ">", ">=", "==", "!=", "in", "not in", "is", "is not"]
    values: list[object] = [
        *(None, True, False, 0, 1, -1, 1.5, math.nan, math.inf, "", "a"),
        *([], [1], (), (1, 2), {}, {0: 1}, {"a": 1}, N(), N(a=1), N(a="a")),
    ]
    rewritten = 0
    for _ in range(3_000):
        middle = random.sample(operands, random.randrange(1, 3))
        chain = [random.choice(sides), *middle, random.choice(sides)]
        source = chain[0] + "".join(
            f" {random.choice(ops)} {operand}" for operand in chain[1:]
        )
        try:
            written = ast.unparse(parse(source).tree)
        except FliplineError:
            continue
        if written == ast.unparse(ast.parse(source, mode="eval")):
            continue
        rewritten += 1
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # `x is 0` warns
            programs = compile(source, "", "eval"), compile(written, "", "eval")
        for _ in range(20):
            names = {
                "x": random.choice(values),
                "y": random.choice(values),
                "f": lambda value: value,
            }
            one, other = (run(program, names) for program in programs)
            assert one == other, (source, written, names)
    assert rewritten > 1_000


def run(program: CodeType, names: dict[str, object]) -> object:
    try:
        return bool(eval(program, {"len": len}, names))
    except Exception as error:  # noqa: BLE001 - the error is the answer
        return type(error).__name__


@pytest.mark.parametrize(
    "source",
    ["x > float('nan')", "x == float('NaN')", "x > float('inf') - float('inf')"],
)
def test_nan_stands_for_its_value(source: str) -> None:
    (use,) = parse(source).references[Reference("x")]
    (literal,) = use.literals
    assert isinstance(literal, float)
    assert math.isnan(literal)


@pytest.mark.parametrize(
    ("source", "text", "column"),
    [
        ("9" * 4301, "9" * 4301, 1),
        (f"x > 1 and (y ==\n  {'1_' * 4300}1)", f"{'1_' * 4300}1", 3),
        (f"  x == {'9' * 5000} + {'8' * 4400}", "9" * 5000, 8),
    ],
)
def test_numbers_of_over_4300_digits_are_unsupported(
    source: str, text: str, column: int
) -> None:
    with pytest.raises(Unsupported) as caught:
        parse(source)
    error = caught.value
    assert (error.kind, error.text, error.column) == (TOO_LONG_NUMBER, text, column)
    assert error.line == source.count("\n", 0, source.index(text)) + 1


@pytest.mark.parametrize(
    "source", ["9" * 4300, "0" * 5000, "0x" + "f" * 5000, "9" * 5000 + ".0"]
)
def test_numbers_python_reads_are_not_too_long(source: str) -> None:
    parse(f"x == {source}")


@pytest.mark.parametrize(
    ("source", "plain"),
    [
        ("bool(x)", "x"),
        ("not bool(x.a)", "not x.a"),
        ("bool(x) and bool(y > 1)", "x and y > 1"),
        ("bool(bool(x))", "x"),
        ("bool(x or y)", "x or y"),
        ("not (bool(x) or bool(f(y)))", "not (x or f(y))"),
    ],
)
def test_bool_of_an_operand_as_a_yes_no_is_the_operand(source: str, plain: str) -> None:
    condition = parse(source)
    assert ast.dump(condition.tree) == ast.dump(parse(plain).tree)
    assert list(condition.unknowns) == list(parse(plain).unknowns)
    assert uses(source) == uses(plain)


@pytest.mark.parametrize(
    "source", ["bool(x) == True", "(bool(x) or y) == 1", "bool()", "bool(x, y)"]
)
def test_bool_compared_or_not_of_one_operand_stays_a_call(source: str) -> None:
    assert any("bool(" in key for key in parse(source).unknowns)


def test_bool_stays_a_call_where_bool_is_a_name() -> None:
    pair = parse_pair("bool(x)", "bool == 1 or x")
    assert list(pair.old.unknowns) == ["bool(x)"]
    assert "bool(x)" in parse("bool(x) or bool").unknowns


@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("x == 1/0", {"x": ["truth []"]}),
        ("x in {[]}", {"x": ["truth []"]}),
        ("x.a == [1, 1/0]", {"x.a": ["truth []"]}),
        ("len(x) < 1 % 0", {"x": ["len truth []"]}),
        ("x > 1 / 0", {"x": ["truth []"]}),
        ("-(1 // 0) < 0", {}),
        ("1/0 == x", {"x": ["truth []"]}),
        ("1/0 == x.b < y.a", {"x.b": ["truth []"], "y.a": ["truth []"]}),
        ("x < 5 < 1/0 < y", {"x": ["order [5]"], "y": ["truth []"]}),
        ("1/0 == 2/0", {}),
        ("[1] == 1/0", {}),
        ("0 < x < 1/0", {"x": ["order [0]"]}),
        ("1 < 2 < 1/0 < x", {"x": ["truth []"]}),
        ("x is {1: 2, []: 3}", {"x": ["truth []"]}),
    ],
)
def test_a_comparison_with_a_literal_that_always_raises_is_evaluated(
    source: str, found: dict[str, list[str]]
) -> None:
    condition = parse(source)
    assert condition.unknowns == {}
    assert uses(source) == found


@pytest.mark.parametrize(
    "source",
    [
        *("x == 9**9**9", "x == [1, 2]", "x + 1 == 1/0", "x == [9**9**9, 1/0]"),
        *("x < 'a'", "1/0 == x + 1", "x < 1/0 < y + 1"),
    ],
)
def test_literals_that_have_a_value_or_cant_be_computed_stay_opaque(
    source: str,
) -> None:
    assert parse(source).unknowns


def test_many_large_literals_are_not_built_to_find_an_error() -> None:
    # Each one is within the limit of one result; 700 of them would take 700 MB.
    items = ", ".join(f'"{chr(97 + i % 26)}" * 999999' for i in range(700))
    tracemalloc.start()
    try:
        condition = parse(f"x in ({items}, 1/0)")
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert condition.unknowns
    assert peak < 50_000_000


@pytest.mark.parametrize(
    ("source", "evaluated"),
    [
        ('x == ("a" * 999999, 1/0)', True),
        ('x == ("a" * 999999, "b" * 2, 1/0)', False),
        ('x == ["a" * 600000 + "b" * 600000, 1/0]', False),
    ],
)
def test_literals_build_at_most_a_million_items_in_all(
    source: str, evaluated: bool
) -> None:
    assert (not parse(source).unknowns) is evaluated


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # A name in one condition of the pair makes the call in the other an unknown.
        ("x in set()", "set"),
        ('x < float("inf")', "float"),
        ("bool(x)", "bool"),
    ],
)
def test_a_name_in_the_other_condition_makes_the_call_unknown(
    old: str, new: str
) -> None:
    verdict = check(old, new)
    assert verdict.kind == "MAYBE"
    assert f"assumes {normalised(old)} gives a fixed yes/no without error" in (
        verdict.assumptions
    )


def normalised(source: str) -> str:
    return ast.unparse(ast.parse(source, mode="eval").body)


def test_bool_of_an_operand_is_the_operand() -> None:
    verdict = check("bool(x)", "x")
    assert verdict.kind == "SAME"
    assert verdict.assumptions == ()


def test_a_chain_around_one_call_is_modelled_whole() -> None:
    # Every step is `<`, so the chain is modelled and `f()` is one unknown with
    # numbers as candidates (SPEC 3, 4.8).
    verdict = check("0 < f() < 1", "f() > 0 and f() < 1")
    assert verdict.kind == "SAME"
    assert verdict.assumptions == ("assumes f() gives a fixed value without error",)


def test_a_chain_with_in_around_a_call_is_one_opaque_part() -> None:
    # A built-in, so no stand-in shows the difference (5.4).
    verdict = check("0 < abs(n) in (1, 2)", "abs(n) == 1")
    assert verdict.kind == "MAYBE"
    assert "assumes 0 < abs(n) in (1, 2) gives a fixed yes/no without error" in (
        verdict.assumptions
    )


def test_a_chain_of_opaque_steps_is_its_steps() -> None:
    verdict = check("a < b < c", "a < b and b < c")
    assert verdict.kind == "SAME"
    assert verdict.assumptions == (
        "assumes a < b gives a fixed yes/no without error",
        "assumes b < c gives a fixed yes/no without error",
    )


def test_an_operand_after_one_that_raises_is_not_used_alone() -> None:
    # `x` is never asked yes or no, so a witness of false values is not truthiness.
    verdict = check("(1 / 0 < x) if z else y", "(1 / 0 < x) if z else not y")
    assert verdict.witness is not None
    assert {k: v.replay for k, v in verdict.witness.values.items()} == {
        "z": "False",
        "x": "False",
        "y": "False",
    }
    assert verdict.witness.label == "boundary"


@pytest.mark.parametrize("operand", ["{a: 1}", "{1: a}"])
def test_a_dict_with_a_name_in_it_is_an_opaque_part(operand: str) -> None:
    verdict = check(operand, "True")
    assert verdict.kind == "MAYBE"
    assert verdict.assumptions == (
        f"assumes {operand} gives a fixed yes/no without error",
    )


def test_a_collection_of_exactly_1000_literals_is_modelled() -> None:
    every = ", ".join(str(number) for number in range(1000))
    fewer = ", ".join(str(number) for number in range(999))
    verdict = check(f"x in ({every})", f"x in ({fewer})")
    assert verdict.kind == "DIFFERENT"
    assert verdict.notes == ()  # not found by trying values
    assert verdict.witness is not None
    assert verdict.witness.values["x"].replay == "999"
    assert verdict.witness.label == "membership"


def test_no_set_is_a_candidate_without_an_empty_dict() -> None:
    # SPEC 4.4 adds sets only for membership in `{}` together with a set.
    pair = parse_pair("x in {1} or x", "x")
    values = values_for(Reference("x"), pair.references)
    assert not [value for value in values if isinstance(value.py, (set, frozenset))]


@pytest.mark.parametrize("operand", ["{1 / 0: a}", "{1 / 0: 1, a: 1}"])
def test_a_dict_with_a_name_is_opaque_even_where_it_raises(operand: str) -> None:
    # It holds a name, so it is not made of literals alone (SPEC 3, 3.1).
    verdict = check(f"x == {operand}", "False")
    assert verdict.kind == "MAYBE"
    assert verdict.assumptions == (
        f"assumes x == {operand} gives a fixed yes/no without error",
    )


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        ("x" * 10_001, "input too long"),
        # Python's parser gives up on this without saying where.
        ("-" * 9_998 + "x", "too deeply nested"),
    ],
)
def test_a_refusal_of_the_whole_input_is_placed_at_its_start(
    source: str, kind: str
) -> None:
    verdict = check(source, "x")
    assert verdict.kind == "UNSUPPORTED"
    assert verdict.reason is not None
    assert verdict.reason.startswith(f"{kind}: ")
    assert verdict.reason.endswith(" at line 1, column 1")


@pytest.mark.skipif(
    sys.version_info[:2] != (3, 11), reason="only Python 3.11 gives no position"
)
def test_a_syntax_error_python_cannot_place_is_at_the_start() -> None:
    with pytest.raises(InputError) as raised:
        parse(" f'''{(\n (% b\"q\"\n)\n)!r:>{(x)}}é\n{(1)}'''")
    assert (raised.value.line, raised.value.column) == (1, 1)


def test_a_number_of_4300_digits_is_not_too_long() -> None:
    allowed, refused = "1" * 4300, "1" * 4301
    verdict = check(f"x == {allowed} or y == {refused}", "x")
    assert verdict.reason is not None
    column = len(f"x == {allowed} or y == ") + 1
    assert verdict.reason.endswith(f" at line 1, column {column}")


def test_a_part_over_two_lines_keeps_its_text_after_an_indent() -> None:
    verdict = check("  (lambda:\nx) == 1", "x")
    assert verdict.reason == "lambda: lambda: x at line 1, column 4"
