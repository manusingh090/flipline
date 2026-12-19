"""Run every check of this repository and say which ones fail.

Usage: python scripts/check_all.py

Plain Python, so it works the same on Windows, Linux and macOS. The quick checks run
at the same time; then the tests, alone, because some of them have a time limit; then
the planted bugs, which run the tests again on changed copies of the code.
"""

import importlib.util
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON = sys.executable

# name, command, the module it needs (None: always there)
QUICK = [
    ("ruff check", [PYTHON, "-m", "ruff", "check", "."], "ruff"),
    ("ruff format", [PYTHON, "-m", "ruff", "format", "--check", "."], "ruff"),
    ("mypy", [PYTHON, "-m", "mypy", "--strict", "src"], "mypy"),
    ("README examples", [PYTHON, "scripts/check_readme.py"], "flipline"),
    ("playground bundle", [PYTHON, "scripts/build_playground.py", "--check"], None),
]
ALONE = [
    ("tests", [PYTHON, "-m", "pytest", "-q", "-p", "no:cacheprovider"], "pytest"),
    ("planted bugs", [PYTHON, "scripts/planted_bugs.py"], "pytest"),
]


def run(command: list[str], needs: str | None) -> tuple[str, str, float]:
    """Run one check and return its result, `OK`, `FAILED` or `skipped`, and output."""
    if needs is not None and importlib.util.find_spec(needs) is None:
        return "skipped", "", 0.0
    start = time.perf_counter()
    done = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    seconds = time.perf_counter() - start
    result = "OK" if done.returncode == 0 else "FAILED"
    return result, done.stdout + done.stderr, seconds


def show(name: str, result: str, output: str, seconds: float) -> None:
    if result == "skipped":
        print(f'{name:<18} skipped, needs pip install -e ".[dev]"', flush=True)
        return
    print(f"{name:<18} {result:<6} {seconds:6.1f} s", flush=True)
    if result == "FAILED":
        print(output.rstrip() + "\n", flush=True)


def main() -> int:
    results = []
    with ThreadPoolExecutor(max_workers=len(QUICK)) as pool:
        quick = [pool.submit(run, command, needs) for _, command, needs in QUICK]
        for (name, _, _), future in zip(QUICK, quick, strict=True):
            results.append(future.result())
            show(name, *results[-1])
    for name, command, needs in ALONE:
        results.append(run(command, needs))
        show(name, *results[-1])
    return 1 if any(result == "FAILED" for result, _, _ in results) else 0


if __name__ == "__main__":
    sys.exit(main())
