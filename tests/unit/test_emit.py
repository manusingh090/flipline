import subprocess
import sys
from pathlib import Path

import pytest

from flipline.compare import check
from flipline.emit import regression_tests
from flipline.types import Err, Ok, Witness
from flipline.values.ranking import ranked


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
