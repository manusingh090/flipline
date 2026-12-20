"""Run every `$ ` example in the README, docs/COMMANDS.md and docs/TESTS.md and compare
the output.

Usage: python3 scripts/check_readme.py [FILE...]

Each fenced block that starts with `$ ` is one example: its commands run one after
another, and their output together must equal the lines shown after them. A line
`...` stands for any number of lines. `flipline`, `python3` and `cat` are the only
commands; `flipline` runs the source of this checkout. A block that clones a project
from the network is left out. Everything runs in a new temporary folder, so the
examples' `../celery-demo` and `test_guard.py` are made there. The files are read in
order, in one folder, so a later example can use what an earlier one made.

It also checks that every test named in backticks exists in `tests/`, and that every
link to a file or a heading points somewhere.
"""

import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = [ROOT / "README.md", ROOT / "docs" / "COMMANDS.md", ROOT / "docs" / "TESTS.md"]
BLOCK = re.compile(r"^```\n(\$ .*?)^```", re.DOTALL | re.MULTILINE)
TEST_NAME = re.compile(r"`(test_\w+)`")
LINK = re.compile(r"\]\(([^)\s]+)\)")


def examples(readme: str) -> list[tuple[list[str], str]]:
    """Return the commands and the expected output of each example."""
    found = []
    for block in BLOCK.findall(readme):
        lines = block.splitlines()
        commands = [line[2:] for line in lines if line.startswith("$ ")]
        if any(command.startswith("git clone") for command in commands):
            continue
        shown = "\n".join(line for line in lines if not line.startswith("$ "))
        found.append((commands, shown.strip()))
    return found


def run(command: str, folder: Path) -> str:
    words = shlex.split(command)
    if words[0] == "cat":
        return "".join(
            (folder / name).read_text(encoding="utf-8") for name in words[1:]
        )
    program = {
        "flipline": [sys.executable, "-m", "flipline"],
        "python3": [sys.executable],
    }
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONUTF8": "1"}
    done = subprocess.run(
        [*program[words[0]], *words[1:]],
        cwd=folder,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    return done.stdout.decode("utf-8").replace("\r\n", "\n")


def matches(shown: str, printed: str) -> bool:
    parts = re.split(r"^ *\.\.\.$", shown, flags=re.MULTILINE)
    pattern = ".*".join(re.escape(part) for part in parts)
    return re.fullmatch(pattern, printed.strip(), re.DOTALL) is not None


def missing_tests(text: str) -> list[str]:
    """Test names in backticks that no file in `tests/` defines or mentions."""
    sources = " ".join(
        path.read_text(encoding="utf-8") for path in (ROOT / "tests").rglob("*.py")
    )
    names = sorted(set(TEST_NAME.findall(text)))
    return [name for name in names if not re.search(rf"\b{name}\b", sources)]


def anchor(heading: str) -> str:
    """The id GitHub gives a heading."""
    text = heading.strip().lower().replace("`", "")
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def broken_links(path: Path) -> list[str]:
    broken = []
    for target in LINK.findall(path.read_text(encoding="utf-8")):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        name, _, part = target.partition("#")
        linked = (path.parent / name).resolve() if name else path
        if not linked.exists():
            broken.append(target)
        elif part and linked.suffix == ".md":
            headings = re.findall(
                r"^#+ (.+)$", linked.read_text(encoding="utf-8"), re.MULTILINE
            )
            if part not in {anchor(heading) for heading in headings}:
                broken.append(target)
    return broken


def main() -> int:
    files = [Path(name) for name in sys.argv[1:]] or FILES
    failed = 0
    found = [example for file in files for example in examples(file.read_text("utf-8"))]
    with tempfile.TemporaryDirectory() as temporary:
        # The examples run in a copy of what they use, inside the temporary folder.
        folder = Path(temporary) / "flipline"
        shutil.copytree(ROOT / "scripts", folder / "scripts")
        shutil.copytree(ROOT / "tests" / "fixtures", folder / "tests" / "fixtures")
        for commands, shown in found:
            printed = "".join(run(command, folder) for command in commands)
            same = matches(shown, printed)
            failed += not same
            print("same output " if same else "DIFFERENT   ", commands[-1][:80])
            if not same:
                print(printed)
    print(f"{len(found)} examples, {failed} with different output")
    for file in files:
        for name in missing_tests(file.read_text(encoding="utf-8")):
            print(f"{file.name}: no test is called {name}")
            failed += 1
        for target in broken_links(file):
            print(f"{file.name}: the link {target} leads nowhere")
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
