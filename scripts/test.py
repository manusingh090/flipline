"""Run Flipline's tests from a clean checkout, with nothing set up beforehand.

    python3 scripts/test.py [--all] [pytest arguments]

Makes `.venv` in the checkout if it is missing and installs Flipline with its test
dependencies (`.[test]`) into it, then runs pytest with that Python, from the
checkout, and ends with pytest's exit code. It installs again only when
`pyproject.toml` has changed since, or when `.venv` lacks this checkout's Flipline.
Other arguments go to pytest as they are. `--all` also runs the slow random runs,
which pytest leaves out by default.

Only the standard library is used. The file also parses on older Pythons, so that
they get a clear message instead of a syntax error.
"""

import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV = ROOT / ".venv"
NEEDED = (3, 11)
ALL = ["-m", "slow or not slow"]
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
    arguments = [argument for argument in argv if argument != "--all"]
    if len(arguments) < len(argv):
        arguments = [*ALL, *arguments]
    python = environment()
    if python is None:
        return 1
    try:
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


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
