import subprocess
import sys
from pathlib import Path

import pytest

from flipline.compare import check
from flipline.emit import regression_tests
from flipline.values.ranking import ranked
from flipline.verdicts import Err, Ok, Witness


def run_pytest(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(path)],
        capture_output=True,
        text=True,
        cwd=path.parent,
        check=False,
    )


@pytest.mark.parametrize(
    ("old", "new", "wanted"),
    [
        ("x > 18", "x >= 18", 1),
        ("0 < x < 1", "False", 2),
        ('d["a"] and d["b"]', '(d["b"] and\n d["a"])  # swapped', 1),
        ("pytest and not bool", "pytest", 1),
        ("x.a.b > 1", "x.a.b >= 1", 3),
        ("x == x", "True", 1),
        ("x.a and x", "x.a", 1),
        ("not x.u and x.u.v and (x.u.w or True)", "not x.u and x.u.v", 1),
        ("F.a and F", "F.a", 1),
    ],
)
def test_emitted_file_passes(tmp_path: Path, old: str, new: str, wanted: int) -> None:
    verdict = check(old, new, max_witnesses=wanted)
    assert verdict.kind == "DIFFERENT"
    path = tmp_path / "test_emitted.py"
    path.write_text(regression_tests(old, new, verdict.witnesses), encoding="utf-8")
    done = run_pytest(path)
    assert done.returncode == 0, done.stdout
    assert f"{len(verdict.witnesses)} passed" in done.stdout


def test_an_error_that_is_not_builtin_is_checked_by_name(tmp_path: Path) -> None:
    (value,) = ranked([1])
    witness = Witness({"x": value}, Err("JSONDecodeError"), Ok(True), "crash")
    content = regression_tests("x", "x", [witness])
    assert "caught.type.__name__ == 'JSONDecodeError'" in content


def test_a_variable_named_like_the_error_is_a_parameter() -> None:
    (value,) = ranked([None])
    witness = Witness({"TypeError": value}, Err("TypeError"), Ok(True), "crash")
    content = regression_tests("TypeError < 1", "True", [witness])
    assert "(lambda TypeError=None: (TypeError < 1))()" in content


def test_the_false_class_is_defined_only_when_used() -> None:
    for old, new, defined in (("x.a and x", "x.a", True), ("x > 1", "x >= 1", False)):
        verdict = check(old, new)
        text = regression_tests(old, new, verdict.witnesses)
        assert ('F = type("F", (N,), {"__bool__": lambda s: False})' in text) is defined


def test_the_line_about_the_file_comes_after_the_verdict(tmp_path: Path) -> None:
    # docs/NOTES.md: "wrote 1 test" goes to stderr, after the verdict. With both
    # streams in one pipe, the order shows that the verdict was written first.
    path = tmp_path / "test_x.py"
    done = subprocess.run(
        [sys.executable, "-m", "flipline", "check", "x > 18", "x >= 18"]
        + ["--emit-test", str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    assert done.returncode == 1
    lines = done.stdout.splitlines()
    assert lines[0] == "DIFFERENT (boundary)"
    assert lines[-1] == f"wrote 1 test to {path}"
    assert lines.count(f"wrote 1 test to {path}") == 1


def test_without_emit_test_stderr_stays_empty() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "flipline", "check", "x > 18", "x >= 18"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert (done.returncode, done.stderr) == (1, "")
