"""Run Flipline's tests from a clean checkout, with nothing set up beforehand.

    python3 scripts/test.py [--all | --quick] [pytest arguments]

Makes `.venv` in the checkout if it is missing and installs Flipline with its test
dependencies (`.[test]`) into it. It installs again only when `pyproject.toml` has
changed since, or when `.venv` lacks this checkout's Flipline.

Without pytest arguments it runs every test file in a pytest of its own, as many
at a time as the computer has processors (at most 16), and `tests/unit` as one. The
slowest files are each spread over a few pytests, and the files with the longest
single tests start first. The tests that check how long something
takes run last, alone, so that a busy computer can't fail them. It prints a line
for each file as it finishes, the full output of a file that fails, and a total,
which must match what one `pytest --collect-only` finds. `--all` also runs the
slow random runs, which pytest leaves out by default, each in a pytest of its own.
`--quick` runs a few files that take seconds and catch the most, all side by side:
its tests that check time, all of `tests/test_hostile.py`, in five pytests that
start first.

With pytest arguments it runs one pytest with them, from the checkout, and ends
with its exit code; `--all` still takes in the slow runs.

Only the standard library is used. The file also parses on older Pythons, so that
they get a clear message instead of a syntax error.
"""

import ast
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV = ROOT / ".venv"
NEEDED = (3, 11)
ALL = ["-m", "slow or not slow"]
# Most of the time goes to starting Python and Git, which waits more than it
# computes, so every processor gets a pytest.
WORKERS = min(16, os.cpu_count() or 1)
# Started first, since the longest of them sets the total time: each of these
# holds a test of about a minute.
LONGEST_FIRST = [
    "tests/test_fuzz.py",
    "tests/test_judge_fuzz.py",
    "tests/test_cli.py",
    "tests/test_matrix.py",
    "tests/git/test_git_blame.py",
    "tests/git/test_git_diff.py",
    "tests/unit",
]
# One test runs on its own, as it takes half of the file's time.
SPLIT = {"tests/test_fuzz.py": ["test_reported_outcomes_are_pythons_own"]}
TIMED = "checks of time"
# Files spread over this many pytests: the Nth of them runs every Nth test.
PARTS = {
    "tests/test_cli.py": 6,
    "tests/test_matrix.py": 6,
    "tests/git/test_git_blame.py": 4,
    "tests/git/test_git_diff.py": 4,
    "tests/unit": 4,
    "tests/test_if_expressions_and_chains.py": 3,
    "tests/test_fuzz.py": 2,
    "tests/test_verify.py": 2,
    "tests/test_not_handled.py": 2,
    "tests/test_metamorphic.py": 2,
    "tests/git/test_git_history.py": 2,
    "tests/test_playground_bundle.py": 2,
    "tests/test_real_files.py": 2,
    TIMED: 5,
}
# Runs pytest with the arguments after the first two, keeping only the tests whose
# place among those collected, counted from 0, leaves the first argument as
# remainder when divided by the second.
PART = """import sys
import pytest
index, parts = int(sys.argv[1]), int(sys.argv[2])
class Part:
    @pytest.hookimpl(trylast=True)
    def pytest_collection_modifyitems(self, config, items):
        kept = [item for place, item in enumerate(items) if place % parts == index]
        left = [item for place, item in enumerate(items) if place % parts != index]
        items[:] = kept
        config.hook.pytest_deselected(items=left)
sys.exit(pytest.main(sys.argv[3:], plugins=[Part()]))
"""
QUICK = [
    "tests/test_hostile.py",
    "tests/test_hostile_objects.py",
    "tests/test_fuzz_oracle.py",
    "tests/test_same_brute_force.py",
    "tests/test_real_bugs.py",
    "tests/test_real_files.py",
    "tests/test_odd_objects_note.py",
]
UNIT = "tests/unit"
TIMERS = ("perf_counter", "monotonic", "time")
PYTEST = ["-m", "pytest", "-q", "-p", "no:cacheprovider"]
NO_VENV = (
    "Python's venv module or its ensurepip is missing, so .venv can't be made. "
    "On Debian or Ubuntu, install it with: sudo apt install python3-venv "
    "(or python3.X-venv for your version X). Then run this script again."
)


def main(argv: "list[str]") -> int:
    message = too_old(tuple(sys.version_info[:3]), sys.executable)
    if message:
        print(message, file=sys.stderr)
        return 1
    quick = "--quick" in argv
    arguments = [argument for argument in argv if argument not in ("--all", "--quick")]
    slow = "--all" in argv
    if quick and (slow or arguments):
        print("--quick takes no other arguments.", file=sys.stderr)
        return 2
    if slow:
        arguments = [*ALL, *arguments]
    python = environment()
    if python is None:
        return 1
    try:
        if quick or arguments == [] or arguments == ALL:
            return run_files(python, quick=quick, slow=slow)
        return subprocess.call([str(python), "-m", "pytest", *arguments], cwd=ROOT)
    except KeyboardInterrupt:
        return 130


def too_old(version: "tuple[int, ...]", executable: str) -> "str | None":
    """Return what to tell someone whose Python is older than Flipline needs."""
    if version >= NEEDED:
        return None
    found = ".".join(str(part) for part in version)
    return (
        f"Flipline needs Python 3.11 or newer, and this is Python {found} "
        f"({executable}). Run this script with a newer Python, for example "
        "python3.12 scripts/test.py."
    )


def environment() -> "Path | None":
    """Return the Python of `.venv`, after making and installing it if needed."""
    python = venv_python()
    if python is None:
        if VENV.exists():
            print(
                f"{VENV} has no Python in it. Remove that folder, "
                "then run this script again.",
                file=sys.stderr,
            )
            return None
        python = create()
        if python is None:
            return None
    if not installed(python) and not install(python):
        return None
    return python


def venv_python() -> "Path | None":
    for python in (VENV / "Scripts" / "python.exe", VENV / "bin" / "python"):
        if python.is_file():
            return python
    return None


def venv_is_complete() -> bool:
    # Debian and Ubuntu ship ensurepip, which venv needs for pip, as a package of
    # its own.
    try:
        import ensurepip  # noqa: F401
        import venv  # noqa: F401
    except ImportError:
        return False
    return True


def create() -> "Path | None":
    if not venv_is_complete():
        print(NO_VENV, file=sys.stderr)
        return None
    print(f"Making {VENV}", flush=True)
    made = subprocess.run(
        [sys.executable, "-m", "venv", str(VENV)],
        capture_output=True,
        text=True,
        check=False,
    )
    python = venv_python()
    if made.returncode != 0 or python is None:
        # Half made, it would be taken for ready next time.
        shutil.rmtree(VENV, ignore_errors=True)
        print(made.stdout + made.stderr, end="", file=sys.stderr)
        print(f"python -m venv {VENV} failed; see the lines above.", file=sys.stderr)
        return None
    return python


def stamp() -> Path:
    return VENV / "flipline-test-install"


def wanted() -> str:
    return hashlib.sha256((ROOT / "pyproject.toml").read_bytes()).hexdigest()


def installed(python: Path) -> bool:
    """Tell whether `.venv` holds this checkout's Flipline and its test tools."""
    try:
        if stamp().read_text(encoding="utf-8") != wanted():
            return False
    except OSError:
        return False
    found = subprocess.run(
        [
            str(python),
            "-c",
            "import flipline, pytest, hypothesis; print(flipline.__file__)",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if found.returncode != 0:
        return False
    return Path(found.stdout.strip()).resolve().is_relative_to((ROOT / "src").resolve())


def install(python: Path) -> bool:
    print(
        "Installing Flipline and its test dependencies (.[test]) into .venv", flush=True
    )
    command = ["-m", "pip", "install", "--disable-pip-version-check", "--quiet"]
    code = subprocess.call([str(python), *command, "--editable", ".[test]"], cwd=ROOT)
    if code != 0:
        print(f"pip install failed with exit code {code}; see above.", file=sys.stderr)
        return False
    stamp().write_text(wanted(), encoding="utf-8")
    return True


class Job:
    """One pytest run: what it is called, the arguments it gets, and which part of
    the tests these select it runs: (index, parts), or all of them if None."""

    def __init__(
        self,
        label: str,
        arguments: "list[str]",
        part: "tuple[int, int] | None" = None,
    ) -> None:
        self.label = label
        self.arguments = arguments
        self.part = part


def pytest_command(python: Path, job: Job, extra: "list[str]") -> "list[str]":
    """The command line that runs `job` with `python`, `extra` before its arguments."""
    if job.part is None:
        return [str(python), *PYTEST, *extra, *job.arguments]
    index, parts = job.part
    command = [str(python), "-c", PART, str(index), str(parts), *PYTEST[2:]]
    return [*command, *extra, *job.arguments]


def in_parts(label: str, arguments: "list[str]") -> "list[Job]":
    parts = PARTS.get(label, 1)
    if parts == 1:
        return [Job(label, arguments)]
    return [
        Job(f"{label} ({index + 1}/{parts})", arguments, (index, parts))
        for index in range(parts)
    ]


def test_files() -> "list[str]":
    """Return every test file under tests/, as pytest finds them."""
    found = [
        path.relative_to(ROOT).as_posix()
        for pattern in ("test_*.py", "*_test.py")
        for path in (ROOT / "tests").rglob(pattern)
    ]
    return sorted(set(found))


def calls_a_timer(node: "ast.AST") -> bool:
    for part in ast.walk(node):
        if isinstance(part, ast.Call):
            called = part.func
            name = called.attr if isinstance(called, ast.Attribute) else None
            if isinstance(called, ast.Name):
                name = called.id
            if name in TIMERS:
                return True
    return False


def checks_time(function: "ast.AST") -> bool:
    """Tell whether a function asserts on how long something took."""
    timed = set()
    for node in ast.walk(function):
        assigned = isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign))
        if assigned and node.value is not None and calls_a_timer(node.value):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            timed.update(t.id for t in targets if isinstance(t, ast.Name))
    for node in ast.walk(function):
        if isinstance(node, ast.Assert):
            names = {n.id for n in ast.walk(node.test) if isinstance(n, ast.Name)}
            if calls_a_timer(node.test) or names & timed:
                return True
    return False


def tests_in(path: str) -> "tuple[list[str], list[str], bool]":
    """Return a file's tests, those that check time, and whether all of them do.

    A test is named as its node id without parameters, `file::name` or
    `file::Class::name`. All of them check time when a fixture or helper does.
    """
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    tests, timed = [], []
    helper_checks_time = False
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    for node in tree.body:
        found = []
        if isinstance(node, functions):
            found = [(node.name, node)]
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            found = [
                (node.name + "::" + method.name, method)
                for method in node.body
                if isinstance(method, functions)
            ]
        for name, function in found:
            if name.split("::")[-1].startswith("test"):
                tests.append(path + "::" + name)
                if checks_time(function):
                    timed.append(path + "::" + name)
            elif checks_time(function):
                helper_checks_time = True
    return tests, timed, helper_checks_time


def with_longer_names(chosen: "list[str]", tests: "list[str]") -> "list[str]":
    # --deselect takes a prefix: leaving out `test_a` leaves out `test_ab` too, so
    # that one must go where `test_a` goes.
    return [test for test in tests if any(test.startswith(name) for name in chosen)]


def plan(files: "list[str]", quick: bool = False) -> "tuple[list[Job], list[str]]":
    """Return the pytest runs that go side by side, and the tests that run alone.

    With `quick`, none run alone: the tests that check time go side by side too,
    first.
    """
    jobs, alone, unit = [], [], []
    for path in files:
        tests, timed, all_timed = tests_in(path)
        if all_timed:
            alone.append(path)
            continue
        timed = with_longer_names(timed, tests)
        alone += timed
        if path.startswith(UNIT + "/"):
            unit += timed
            continue
        part = [path + "::" + name for name in SPLIT.get(path, [])]
        part = [test for test in with_longer_names(part, tests) if test not in timed]
        if part:
            jobs.append(Job(path + " (part)", part))
        jobs += in_parts(path, [path, *deselect([*timed, *part])])
    if any(path.startswith(UNIT + "/") for path in files):
        jobs += in_parts(UNIT, [UNIT, *deselect(unit)])
    order = {label: place for place, label in enumerate(LONGEST_FIRST)}
    jobs.sort(key=lambda job: order.get(job.label.split(" ")[0], len(order)))
    if quick and alone:
        return [*in_parts(TIMED, alone), *jobs], []
    return jobs, alone


def deselect(tests: "list[str]") -> "list[str]":
    return [part for test in tests for part in ("--deselect", test)]


COUNT = re.compile(r"(\d+) (passed|failed|skipped|errors?|xfailed|xpassed)")
COLLECTED = re.compile(r"(\d+)(?:/\d+)? tests? collected")


def counts(output: str) -> "dict[str, int]":
    """Read pytest's last summary line: how many passed, failed and so on."""
    found = {}  # type: dict[str, int]
    for line in reversed(output.strip().splitlines()):
        if " in " in line and COUNT.search(line):
            for number, kind in COUNT.findall(line):
                kind = "errors" if kind.startswith("error") else kind
                found[kind] = found.get(kind, 0) + int(number)
            break
    return found


def collected(output: str) -> "int | None":
    match = COLLECTED.search(output)
    return int(match.group(1)) if match else None


def duration(seconds: float) -> str:
    whole = round(seconds)
    if whole < 60:
        return str(whole) + " s"
    return f"{whole // 60} min {whole % 60} s"


def total(found: "dict[str, int]", seconds: float) -> str:
    kinds = ("passed", "failed", "errors", "skipped", "xfailed", "xpassed")
    parts = [f"{found[kind]:,} {kind}" for kind in kinds if found.get(kind)]
    return ", ".join(parts or ["no tests"]) + " in " + duration(seconds)


class Running:
    def __init__(self, job: Job, python: Path, marker: "list[str]") -> None:
        self.job = job
        # Open while pytest runs; text() closes it.
        self.output = tempfile.TemporaryFile()  # noqa: SIM115
        self.started = time.monotonic()
        self.process = subprocess.Popen(
            pytest_command(python, job, marker),
            cwd=ROOT,
            stdout=self.output,
            stderr=subprocess.STDOUT,
        )

    def text(self) -> str:
        self.output.seek(0)
        text = self.output.read().decode("utf-8", errors="replace")
        self.output.close()
        return text


def run_side_by_side(
    jobs: "list[Job]", python: Path, workers: int, report: "dict[str, int]"
) -> "tuple[bool, dict[str, str]]":
    """Run the jobs, `workers` at a time; return whether all passed, and the
    output of each counting job, by its label."""
    waiting, running = list(jobs), []  # type: list[Job], list[Running]
    passed, collect_output = True, {}  # type: bool, dict[str, str]
    try:
        while waiting or running:
            while waiting and len(running) < workers:
                job = waiting.pop(0)
                counting = job.label.startswith("collect")
                marker = ["--collect-only"] if counting else []
                running.append(Running(job, python, marker))
            time.sleep(0.05)
            for run in [run for run in running if run.process.poll() is not None]:
                running.remove(run)
                output = run.text()
                if run.job.label.startswith("collect"):
                    collect_output[run.job.label] = output
                    continue
                found = counts(output)
                code = run.process.returncode
                # 5: every test of the file was left out here, as the slow ones are.
                ok = code == 0 or (code == 5 and not found.get("failed"))
                passed = passed and ok
                for kind, number in found.items():
                    report[kind] = report.get(kind, 0) + number
                seconds = time.monotonic() - run.started
                print(
                    "{:7} {:52} {:>5} {:>7.1f} s".format(
                        "passed" if ok else "FAILED",
                        run.job.label,
                        found.get("passed", 0),
                        seconds,
                    ),
                    flush=True,
                )
                if not ok:
                    print(output, flush=True)
    except KeyboardInterrupt:
        for run in running:
            run.process.terminate()
        for run in running:
            run.process.wait()
            run.output.close()
        raise
    return passed, collect_output


def run_files(python: Path, quick: bool = False, slow: bool = False) -> int:
    """Run the test files side by side, then the tests that check time, alone."""
    started = time.monotonic()
    files = QUICK if quick else test_files()
    jobs, alone = plan(files, quick)
    marker = ALL if slow else []
    count = [Job("collect", [*marker, *files])]
    if quick:
        count.append(Job("collect all", []))
    if slow:
        listed = subprocess.run(
            [str(python), *PYTEST, "--collect-only", "-m", "slow"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        nodes = [line for line in listed.stdout.splitlines() if "::" in line]
        jobs = [Job(node, ["-m", "slow", node]) for node in nodes] + jobs
    report = {}  # type: dict[str, int]
    passed, collect_output = run_side_by_side([*count, *jobs], python, WORKERS, report)
    if alone:
        last = Job("checks of time, alone", alone)
        passed = run_side_by_side([last], python, 1, report)[0] and passed
    expected = collected(collect_output.get("collect", ""))
    ran = sum(
        report.get(kind, 0)
        for kind in ("passed", "failed", "skipped", "xfailed", "xpassed")
    )
    print(total(report, time.monotonic() - started))
    if expected != ran:
        print(
            f"pytest --collect-only finds {expected} tests, but {ran} ran: a test was left out "
            "or ran twice.",
            file=sys.stderr,
        )
        passed = False
    if quick:
        whole = collected(collect_output.get("collect all", ""))
        print(
            f"That was a part: {ran:,} of the {whole:,} tests. "
            "Run them all with: python3 scripts/test.py"
        )
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
