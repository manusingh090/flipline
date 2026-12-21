import math
from types import SimpleNamespace

import pytest

from flipline.case import check_needed, check_used, names_in, parse_case
from flipline.errors import InputError


def test_values_of_every_allowed_form() -> None:
    case = parse_case(
        'a=1, b=-2.5, c="x, y=z", d=None, e=True, f=float("nan"),'
        ' g=float("-inf"), h=N(age=19, user=N(name="b")), i={"event": "push", 1: [2]},'
        " j=[1, 'two'], k=+3, l=b'raw'"
    )
    values = case.values
    assert values["a"] == 1 and values["b"] == -2.5 and values["c"] == "x, y=z"
    assert values["d"] is None and values["e"] is True
    f = values["f"]
    assert isinstance(f, float) and math.isnan(f)
    assert values["g"] == -math.inf
    assert values["h"] == SimpleNamespace(age=19, user=SimpleNamespace(name="b"))
    assert values["i"] == {"event": "push", 1: [2]}
    assert values["j"] == [1, "two"] and values["k"] == 3 and values["l"] == b"raw"
    assert case.answers == {}
    assert list(case.texts) == list("abcdefghijkl")
    assert case.texts["h"] == 'N(age=19, user=N(name="b"))'


def test_call_answers_are_keyed_by_normalised_text() -> None:
    case = parse_case("x=1, is_valid( x )=True, obj.count(a=1)=False")
    assert case.values == {"x": 1}
    assert case.answers == {"is_valid(x)": True, "obj.count(a=1)": False}
    assert case.texts["is_valid(x)"] == "True"


def test_equals_signs_inside_values_and_comparisons() -> None:
    assert parse_case('s="a=b"').values == {"s": "a=b"}
    assert parse_case("s='it\\'s, \"fine\"'").values == {"s": 'it\'s, "fine"'}
    with pytest.raises(InputError):
        parse_case("x==1")


@pytest.mark.parametrize(
    ("case", "named"),
    [
        ("", "empty"),
        ("   ", "empty"),
        ("x", "not name=value: x"),
        ("x=1,", "empty part"),
        (",x=1", "empty part"),
        ("x=1, , y=2", "empty part"),
        ("x=", "no value for x"),
        ("x=1 y=2", "x is not valid: 1 y=2"),
        ("x=[1", "not valid: [1"),
        ("x=y", "not allowed: y"),
        ("x=1+1", "not allowed: 1+1"),
        ('x=open("f")', 'not allowed: open("f")'),
        ("x=lambda: 1", "not allowed: lambda: 1"),
        ("x=N(1)", "not allowed: N(1)"),
        ("x=N(a=f(1))", "not allowed: f(1)"),
        ("x=N(**d)", "not allowed"),
        ('x=float("1.5")', "not allowed"),
        ("x=(1, 2)", "not allowed: (1, 2)"),
        ("x={1, 2}", "not allowed"),
        ("x={[1]: 2}", "not allowed: [1]"),
        ("x={**d}", "not allowed"),
        ("x=...", "not allowed"),
        ("x=-True", "not allowed"),
        ("x=1, x=2", "x twice"),
        ("f(x)=1", "must be True or False"),
        ("1=2", "a name or a call"),
        ("x.a=1", "a name or a call"),
        ("if=1", "a name or a call"),
    ],
)
def test_bad_cases_name_the_bad_part(case: str, named: str) -> None:
    with pytest.raises(InputError, match="--case") as raised:
        parse_case(case)
    assert named in str(raised.value)


START = "--case needs a name or a call before '=': "


@pytest.mark.parametrize(
    ("case", "message"),
    [
        ("user.age=18", START + "user.age (for an attribute, write user=N(age=...))"),
        ("a.b.c=1", START + "a.b.c (for an attribute, write a=N(b=N(c=...)))"),
        ("x + 1=2", START + "x + 1"),
        ("<img src=x>", START + "<img src"),
        ("f().a=1", START + "f().a"),
        ("a.b[0]=1", START + "a.b[0]"),
        ("True.x=1", START + "True.x"),
    ],
)
def test_an_attribute_before_the_sign_gets_a_hint(case: str, message: str) -> None:
    with pytest.raises(InputError) as raised:
        parse_case(case)
    assert str(raised.value) == message


def names(condition: str, case: str) -> None:
    check_needed(parse_case(case), condition)
    check_used(parse_case(case), names_in(condition))


def test_names_must_match_the_condition() -> None:
    names("x > 18 and y", "x=1, y=2")
    names("len(x) > 0", "x=[1]")
    names("x > 0 and is_valid(z)", "x=1")
    names("x > 0 and is_valid(z)", "x=1, z=2")
    names("x > 0", "x=1, is_valid(x)=True")
    with pytest.raises(InputError, match="zz, which no visited version"):
        names("x > 18", "x=1, zz=2")
    with pytest.raises(InputError, match="names len, which no visited version"):
        names("len(x) > 0", "x=[1], len=2")
    with pytest.raises(InputError, match="needs a value for y, z"):
        names("x and y or z", "x=1")
    with pytest.raises(InputError, match="value for x; the condition does not use zz"):
        names("x > 18", "zz=1")


def test_bool_of_a_name_needs_the_name_itself() -> None:
    with pytest.raises(InputError, match="needs a value for x"):
        check_needed(parse_case("y=1"), "bool(x) or y")
    with pytest.raises(InputError, match="needs a value for x"):
        check_needed(parse_case("bool(x)=True, y=1"), "bool(x) or y")
    check_needed(parse_case("x=0, y=1"), "bool(x) or y")
    check_needed(parse_case("y=1, bool(x)=True"), "bool(x) == y")


def test_parts_without_spaces_after_commas() -> None:
    assert parse_case("x=1,y=2").values == {"x": 1, "y": 2}


@pytest.mark.parametrize("case", ["x==1", "x<=1", "x>=1", "x!=1", "x == 1"])
def test_a_comparison_is_not_name_value(case: str) -> None:
    # Only a lone `=` splits a part; one next to `=`, `<`, `>` or `!` is a comparison.
    with pytest.raises(InputError) as raised:
        parse_case(case)
    assert str(raised.value) == f"--case part is not name=value: {case}"


def test_quotes_inside_strings_do_not_end_them() -> None:
    assert parse_case("s='\\'', t=1").values == {"s": "'", "t": 1}
    assert parse_case("s='''a', b''', t=1").values == {"s": "a', b", "t": 1}
    assert parse_case('s="""a" = "b""", t=1').values == {"s": 'a" = "b', "t": 1}


def test_names_beside_an_unknown_call_are_still_needed() -> None:
    # The call's answer stands for its arguments, not for the rest of the condition.
    with pytest.raises(InputError, match=r"needs a value for y, z$"):
        check_needed(parse_case("is_valid(x)=True"), "y and is_valid(x) and z")
