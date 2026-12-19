"""Plant known bugs in a copy of Flipline and see whether the tests notice each one.

Usage: python3 scripts/planted_bugs.py [--jobs N]

Each bug is one small change to a temporary copy of src/; the real files are never
touched. The tests that should notice it then run against that copy. First the same
tests run against an unchanged copy, so a test that fails anyway can't count. The
exit code is 1 if any bug is missed. A change here that no longer fits the source
stops the script, so it can't quietly test nothing.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOSTILE, VERIFY = "tests/test_hostile.py", "tests/test_verify.py"
REAL_BUGS = "tests/test_real_bugs.py"
NUMBERS = "tests/unit/test_values_numbers.py"
MATRIX = "tests/test_matrix.py::test_case_"


@dataclass(frozen=True)
class Bug:
    name: str
    file: str
    before: str
    after: str
    tests: tuple[str, ...]


BUGS = [
    Bug(
        "`>=` is evaluated as `>`",
        "evaluate.py",
        "ast.GtE: operator.ge",
        "ast.GtE: operator.gt",
        (REAL_BUGS,),
    ),
    Bug(
        "`and` does not stop at the first false part",
        "evaluate.py",
        "if bool(value) is stops_at:",
        "if bool(value) is stops_at and stops_at:",
        (REAL_BUGS,),
    ),
    Bug(
        "a chained comparison ignores its first half",
        "evaluate.py",
        "            if not result:\n                break\n            left = right",
        "            left = right",
        (HOSTILE,),
    ),
    Bug(
        "`NaN` is never tried",
        "values/numbers.py",
        "values: list[object] = [-math.inf, math.inf, 0, math.nan]",
        "values: list[object] = [-math.inf, math.inf, 0]",
        (HOSTILE,),
    ),
    Bug(
        "no fraction is tried between two whole numbers",
        "values/numbers.py",
        "return [*_int_inside(low, high), *_float_inside(low, high)]",
        "return [*_int_inside(low, high)]",
        (
            NUMBERS,
            f"{MATRIX}4_text_before_fraction",
        ),
    ),
    Bug(
        "text is never tried where a number is expected",
        "values/probes.py",
        'values.append("a")',
        "pass",
        (f"{MATRIX}4_text_before_fraction",),
    ),
    Bug(
        "no unhashable value is tried on a set",
        "values/probes.py",
        "if any(use.in_set for use in uses):",
        "if False:",
        (HOSTILE,),
    ),
    Bug(
        "every attribute and key is always present",
        "values/objects.py",
        "for size in range(len(steps) + 1):",
        "for size in [len(steps)]:",
        (f"{MATRIX}40_missing_key",),
    ),
    Bug(
        "every object counts as true",
        "values/objects.py",
        "falsy = (False, True) if _needs_false_twins(node) else (False,)",
        "falsy = (False,)",
        (f"{MATRIX}114_object_that_counts_as_false",),
    ),
    Bug(
        "a pair over the budget counts as the same",
        "compare.py",
        'over_budget = Verdict("UNKNOWN", None, (), f"over budget ({total} cases)")',
        'over_budget = Verdict("SAME", None, (), None, cases_checked=0)',
        (HOSTILE,),
    ),
    Bug(
        "a pair over the budget is not searched at all",
        "compare.py",
        "        if max(lengths) > min(LONGEST_LIST, budget):\n            return over_budget",
        "        return over_budget",
        (f"{MATRIX}120_short_search_over_budget",),
    ),
    Bug(
        "an operand made only of literals is treated as unknown",
        "parse.py",
        "            case _ if _is_fixed_literal(node):",
        "            case ast.Constant(value=bool()):",
        (f"{MATRIX}116_constant", f"{MATRIX}119_constant_comparison_raises"),
    ),
    Bug(
        "the assumption about an unknown call is not printed",
        "compare.py",
        "found.append(_assumption(unknown))",
        "pass",
        (HOSTILE,),
    ),
    Bug(
        "a difference that needs an unknown answer counts as proven",
        "compare.py",
        '"MAYBE" if pair.unknowns else "DIFFERENT"',
        '"DIFFERENT"',
        (HOSTILE,),
    ),
    Bug(
        "an unchanged `in` can be named as the difference",
        "witness.py",
        "if text not in skipped:",
        "if True:",
        (REAL_BUGS,),
    ),
    Bug(
        "`--verify` accepts whatever Python prints",
        "verify.py",
        "if printed != expected:",
        "if False:",
        (VERIFY,),
    ),
    Bug(
        "`diff` pairs conditions without a clear margin",
        "match.py",
        "first - second >= MARGIN else None",
        "first >= second else None",
        ("tests/unit/test_match.py",),
    ),
    Bug(
        "the only conditions left pair without a part in common",
        "match.py",
        "and _whole_parts(old[0].text) & _whole_parts(new[0].text)",
        "and True",
        ("tests/unit/test_match.py",),
    ),
    Bug(
        "`blame` follows merged branches too",
        "history.py",
        'walk = ("log", "--first-parent", "--follow"',
        'walk = ("log", "--follow"',
        ("tests/git/test_git_blame.py",),
    ),
]


def run_tests(source: Path, tests: tuple[str, ...]) -> int:
    """Return pytest's exit code: 0 all pass, 1 a test failed, others are trouble."""
    env = {**os.environ, "PYTHONPATH": str(source), "PYTHONDONTWRITEBYTECODE": "1"}
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"]
    done = subprocess.run(
        [*command, *tests], cwd=ROOT, env=env, capture_output=True, check=False
    )
    return done.returncode


def plant(bug: Bug, folder: Path) -> Path:
    """Copy src/ into the folder with this one bug in it."""
    source = folder / "src"
    shutil.copytree(
        ROOT / "src", source, ignore=shutil.ignore_patterns("__pycache__", "*.egg-info")
    )
    file = source / "flipline" / bug.file
    text = file.read_text(encoding="utf-8")
    if text.count(bug.before) != 1:
        sys.exit(f"{bug.file} has changed, update the bug: {bug.name}")
    file.write_text(text.replace(bug.before, bug.after), encoding="utf-8")
    return source


def is_caught(bug: Bug) -> bool:
    with tempfile.TemporaryDirectory() as folder:
        code = run_tests(plant(bug, Path(folder)), bug.tests)
    if code not in (0, 1):
        sys.exit(f"pytest stopped with exit code {code}: {bug.name}")
    return code == 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Do the tests notice planted bugs?")
    parser.add_argument("--jobs", type=int, default=4, help="runs at the same time")
    jobs = parser.parse_args().jobs
    started = time.perf_counter()
    files = sorted({test for bug in BUGS for test in bug.tests})
    with ThreadPoolExecutor(jobs) as pool:
        healthy = list(pool.map(lambda test: run_tests(ROOT / "src", (test,)), files))
        if any(healthy):
            broken = [test for test, code in zip(files, healthy, strict=True) if code]
            sys.exit(f"these tests fail without any planted bug: {', '.join(broken)}")
        results = list(pool.map(is_caught, BUGS))
    for bug, caught in zip(BUGS, results, strict=True):
        print(f"{'caught' if caught else 'MISSED'}  {bug.name}")
    took = time.perf_counter() - started
    print(f"{sum(results)} of {len(BUGS)} planted bugs caught in {took:.0f} s")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
