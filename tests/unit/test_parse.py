import time
import warnings

import pytest

from flipline.errors import InputError, Unsupported, exit_code
from flipline.parse import parse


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
        ("9" * 5_000, 1, 1),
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
