import ast
import functools
import importlib.util
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent.parent


@functools.cache
def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "mutants", ROOT / "scripts" / "mutants.py"
    )
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


def changes(text: str) -> list[str]:
    script = load()
    return [script.apply(text, m) for m in script.mutants_of("x.py", text)]


def test_each_kind_of_change() -> None:
    text = (
        "def f(a: int = 1) -> bool:\n"
        "    while not (a < 2 and a is not None or a in b):\n"
        "        break\n"
        "    return a + 3 == True if a else f'{a > 1}'\n"
    )
    found = changes(text)
    for wanted in [
        "while (a < 2",
        "a <= 2",
        "a is None",
        "a not in b",
        "a < 2 or a is not None or a in b",
        "a < 2 and a is not None and a in b",
        "while not (not (a < 2",
        "        continue",
        "a - 3",
        "a + 4",
        "!= True",
        "== False",
        "not (a)",
        "a: int = 2",
    ]:
        assert any(wanted in mutant for mutant in found), wanted
    # The annotation and the f-string are left alone.
    assert all("a: int" in mutant and "-> bool" in mutant for mutant in found)
    assert all("f'{a > 1}'" in mutant for mutant in found)


@functools.cache
def every_mutant() -> list[object]:
    return list(load().all_mutants([]))


def test_every_mutant_of_flipline_is_python() -> None:
    # all_mutants parses each mutant and stops on one that isn't Python.
    assert len(every_mutant()) > 1000


def test_every_equivalent_mutant_still_fits_the_source() -> None:
    # A stale entry would hide a mutant that no longer gives the same answers.
    # Each entry must name exactly one mutant, or it could stand for one it wasn't
    # written for.
    script = load()
    keys = []
    for mutant in every_mutant():
        source = (script.PACKAGE / mutant.file).read_text(encoding="utf-8")
        keys.append(mutant.key(source))
    for key in script.EQUIVALENT:
        assert keys.count(key) == 1, key


def test_mutants_do_not_change_the_rest_of_the_line() -> None:
    text = "x = (a) <= (b) + 'a < b'\n"
    found = changes(text)
    assert "x = (a) < (b) + 'a < b'\n" in found
    assert "x = (a) <= (b) - 'a < b'\n" in found
    for mutant in found:
        ast.parse(mutant)


def test_tests_that_caught_others_go_first_and_the_rest_are_cut() -> None:
    script = load()
    killers = script.Counter({"b": 1, "d": 3})
    assert script.pick(["a", "b", "c", "d"], killers, 3) == ["d", "b", "a"]
    assert script.pick(["a", "c"], killers, 5) == ["a", "c"]
