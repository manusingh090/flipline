"""Pairs that SPEC.md makes `SAME`, checked by Flipline and then by brute force.

Each pair is first run through `check`, which must say `SAME`. Then, without any of
Flipline's code, both conditions are evaluated with real Python on every combination
of a fixed list of awkward values for each variable (NaN, both zeros, infinities,
`None`, booleans, ints and fractions next to the literals, text, empty containers,
objects that count as false, and objects or dicts with and without the attributes
and keys the pair uses). The outcomes must agree as in SPEC.md 5.2: the same boolean,
or an error of the same type.
"""

import ast
import itertools
import math
from collections.abc import Iterator
from types import CodeType, SimpleNamespace

import pytest

from flipline.cli import main


class FalseObject(SimpleNamespace):
    def __bool__(self) -> bool:
        return False


NAN = float("nan")
INF = float("inf")

TRICKY: list[object] = [
    NAN,
    0.0,
    -0.0,
    INF,
    -INF,
    None,
    True,
    False,
    0,
    1,
    -1,
    2,
    0.5,
    -0.5,
    "",
    "a",
    "0",
    [],
    [0],
    {},
    (),
    FalseObject(),
    SimpleNamespace(),
]

MISSING = object()

SAME_PAIRS = [
    # Logic on names used only for their truth.
    ("not (a and b)", "not a or not b"),
    ("not (a or b)", "not a and not b"),
    ("not not x", "x"),
    ("a and b", "b and a"),
    ("a or b", "b or a"),
    ("a and b and c", "c and (b and a)"),
    ("a and (b or c)", "a and b or a and c"),
    ("a or b and c", "(a or b) and (a or c)"),
    ("a or a and b", "a"),
    ("a and (a or b)", "a"),
    ("a and a", "a"),
    ("x or not x", "True"),
    ("x and not x", "False"),
    ("not (a and not b)", "not a or b"),
    ("(a or b) and not (a and b)", "a and not b or b and not a"),
    # Literal operands (3.1, second paragraph).
    ("0", "False"),
    ("x and 0", "False"),
    ("x or 1", "True"),
    ("x or True", "True"),
    ("not 0", "True"),
    ("1 < 2", "True"),
    ("x and 1 < 2", "x"),
    ("x and (1, 2) == (1, 2)", "x"),
    # Comparisons written another way.
    ("1 < x", "x > 1"),
    ("x < 5", "5 > x"),
    ("-5 < x", "x > -5"),
    ("x == 1", "1 == x"),
    ("x == 1", "x == 1.0"),
    ("x == 1", "x == True"),
    ("x == 0", "x == False"),
    ("x == 0", "x == -0.0"),
    ("x != 1", "not x == 1"),
    ("x != x", "not x == x"),
    ("x == x", "not x != x"),
    ("x <= 5", "x < 5 or x == 5"),
    ("x >= 18", "x > 18 or x == 18"),
    ("x < 5", "x < 5.0"),
    ("x < 5", "x < 5 and x == x"),
    ("x > 1.0", "x >= 1.0000000000000002"),
    ("x > 9007199254740993", "x >= 9007199254740994"),
    ("x < -0.0", "x < 0"),
    ("x == 1e400", "x == 2e400"),
    ("x > 0.5", "not x <= 0.5 and x == x"),
    # Chains.
    ("0 < x < 1", "0 < x and x < 1"),
    ("0 < x < 1", "x > 0 and x < 1"),
    ("0 <= x <= 10", "x >= 0 and x <= 10"),
    ("1 < x < 5 < y", "1 < x and x < 5 and 5 < y"),
    # Membership.
    ("x in (1, 2)", "x == 1 or x == 2"),
    ("x not in (1, 2)", "x != 1 and x != 2"),
    ("x not in {1, 2}", "not (x in {1, 2})"),
    ("x in (1, 2)", "x in (2, 1)"),
    ("x in {1, 2}", "x in {2, 1}"),
    ("x in [1, 2]", "x in (1, 2)"),
    ("x in (1, 1, 2)", "x in (1, 2)"),
    ("x in (0, 1)", "x in (False, True)"),
    ('x == "a"', 'x in ("a",)'),
    ('x in ("a", "b")', 'x == "a" or x == "b"'),
    ('x not in ("a",)', 'x != "a"'),
    ("x in [None]", "x is None"),
    ("x in ()", "False"),
    ("x in (True,)", "x == 1"),
    ('x in ("",)', 'x == ""'),
    ("not x in (1, 2)", "x not in (1, 2)"),
    # Identity.
    ("x is None", "x == None"),
    ("x is not None", "not x is None"),
    ("x is None or not x", "not x"),
    ("x is not None and x", "x"),
    ("x is True", "x is True and x == 1"),
    ("x is False", "x is False and not x"),
    # Attributes and keys.
    ("x.a and x.b", "not (not x.a or not x.b)"),
    ("x is not None and x.a > 1", "x is not None and 1 < x.a"),
    ("x.a is None or x.a == 0", "x.a is None or x.a == 0.0"),
    ("self.user.age > 18", "18 < self.user.age"),
    ('d["k"] == "a"', 'd["k"] in ("a",)'),
    ("d[0] > 1 and d[1]", "not (not d[0] > 1 or not d[1])"),
    # len().
    ("len(x) > 3", "len(x) >= 4"),
    ("len(x) > 0", "len(x) != 0"),
    ("len(x) == 0", "not len(x)"),
    ("len(x) > 3", "len(x) > 3 and x"),
    ("len(x) > 0.5", "len(x) >= 1"),
    ("len(x) > 2.5", "len(x) >= 3"),
]


@pytest.mark.parametrize(("old", "new"), SAME_PAIRS)
def test_same_holds_on_every_tricky_value(
    capsys: pytest.CaptureFixture[str], old: str, new: str
) -> None:
    code = main(["check", old, new])
    shown = capsys.readouterr()
    assert code == 0, shown.out + shown.err
    assert shown.out.split()[0] == "SAME", shown.out

    old_code, new_code = compiled(old), compiled(new)
    tried = 0
    for scope in combinations(old, new):
        tried += 1
        assert run(old_code, scope) == run(new_code, scope), {
            name: shown_value(value) for name, value in scope.items()
        }
    assert tried > 0


# Rows of SPEC.md section 10 that are DIFFERENT. The values above must find each one,
# or a passing SAME above would mean nothing.
DIFFERENT_PAIRS = [
    ("x < 5", "not x >= 5"),
    ("x < 5", "x <= 4"),
    ("x == 1", "x is True"),
    ("x in {1, 2}", "x == 1 or x == 2"),
    ("x == 0", "x == 0 and x is not False"),
    ("x is not None and x.flag", "x.flag and x is not None"),
    ("x.a and x", "x.a"),
    ('data["a"] and data["b"]', 'data["b"] and data["a"]'),
    ("self.user.age > 18", "self.user.age >= 18"),
    ("x > 9007199254740993", "x > 9007199254740994"),
    ("len(x) > 0", "x"),
    ("a and b or c", "a and (b or c)"),
]


@pytest.mark.parametrize(("old", "new"), DIFFERENT_PAIRS)
def test_the_values_find_known_differences(old: str, new: str) -> None:
    old_code, new_code = compiled(old), compiled(new)
    assert any(
        run(old_code, scope) != run(new_code, scope) for scope in combinations(old, new)
    )


# --- plain Python, without Flipline ----------------------------------------------


_CODE: dict[str, CodeType] = {}


def compiled(condition: str) -> CodeType:
    if condition not in _CODE:
        _CODE[condition] = compile(condition, "<condition>", "eval")
    return _CODE[condition]


def run(code: CodeType, scope: dict[str, object]) -> str:
    try:
        return str(bool(eval(code, {"len": len}, scope)))
    except Exception as error:  # noqa: BLE001 - any error is a valid outcome
        return type(error).__name__


def shown_value(value: object) -> str:
    return f"{type(value).__name__}:{value!r}"


class Tree:
    """Every attribute and key step taken from one name, in either condition."""

    def __init__(self) -> None:
        self.attributes: dict[str, Tree] = {}
        self.keys: dict[object, Tree] = {}


def roots(old: str, new: str) -> dict[str, Tree]:
    found: dict[str, Tree] = {}
    for condition in (old, new):
        for node in ast.walk(ast.parse(condition, mode="eval")):
            if not isinstance(node, ast.Name) or node.id == "len":
                continue
            found.setdefault(node.id, Tree())
        for node in ast.walk(ast.parse(condition, mode="eval")):
            if isinstance(node, (ast.Attribute, ast.Subscript)):
                steps = path(node)
                if steps is not None:
                    tree = found[steps[0]]
                    for kind, step in steps[1:]:
                        branch = tree.attributes if kind == "attr" else tree.keys
                        tree = branch.setdefault(step, Tree())
    return found


def path(node: ast.expr) -> list | None:
    steps: list = []
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        if isinstance(node, ast.Attribute):
            steps.append(("attr", node.attr))
        else:
            assert isinstance(node.slice, ast.Constant)
            steps.append(("key", node.slice.value))
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    return [node.id, *reversed(steps)]


def near_literals(old: str, new: str) -> list[object]:
    """Values next to every literal of the pair, and texts of every needed length."""
    near: list[object] = []
    uses_len = "len(" in old + new
    for condition in (old, new):
        for node in ast.walk(ast.parse(condition, mode="eval")):
            if not isinstance(node, ast.Constant):
                continue
            value = node.value
            if isinstance(value, bool) or value is None:
                continue
            for sign in (1, -1):
                if isinstance(value, int):
                    number = sign * value
                    near += [number - 1, number, number + 1]
                    if abs(number) < 2**52:
                        near += [number - 0.5, number + 0.5, float(number)]
                    if uses_len and 0 <= number <= 50:
                        for size in (number - 1, number, number + 1):
                            if size >= 0:
                                near += ["a" * size, [0] * size]
                elif isinstance(value, float):
                    number = sign * value
                    near += [
                        number,
                        math.nextafter(number, -INF),
                        math.nextafter(number, INF),
                    ]
            if isinstance(value, str):
                near += [value, value + "x"]
    return near


def candidates(tree: Tree, leaves: list[object]) -> list[object]:
    if not tree.attributes and not tree.keys:
        return leaves
    built: list[object] = list(TRICKY)
    if tree.attributes:
        names = sorted(tree.attributes)
        options = [candidates(tree.attributes[n], leaves) + [MISSING] for n in names]
        for chosen in itertools.product(*options):
            present = {
                n: v for n, v in zip(names, chosen, strict=True) if v is not MISSING
            }
            built += [SimpleNamespace(**present), FalseObject(**present)]
    if tree.keys:
        keys = sorted(tree.keys, key=repr)
        options = [candidates(tree.keys[k], leaves) + [MISSING] for k in keys]
        for chosen in itertools.product(*options):
            built.append(
                {k: v for k, v in zip(keys, chosen, strict=True) if v is not MISSING}
            )
    return built


def combinations(old: str, new: str) -> Iterator[dict[str, object]]:
    leaves = TRICKY + near_literals(old, new)
    trees = roots(old, new)
    names = sorted(trees)
    lists = [candidates(trees[name], leaves) for name in names]
    for chosen in itertools.product(*lists):
        yield dict(zip(names, chosen, strict=True))
