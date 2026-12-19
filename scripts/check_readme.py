"""Run every `$ ` example in the README and compare its output with the one shown.

Usage: python3 scripts/check_readme.py [README]

Each fenced block that starts with `$ ` is one example: its commands run one after
another, and their output together must equal the lines shown after them. A line
`...` stands for any number of lines. `flipline`, `python3` and `cat` are the only
commands; `flipline` runs the source of this checkout. A block that clones a project
from the network is left out. Everything runs in a new temporary folder, so the
examples' `../celery-demo` and `test_guard.py` are made there.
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
BLOCK = re.compile(r"^```\n(\$ .*?)^```", re.DOTALL | re.MULTILINE)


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


def main() -> int:
    readme = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "README.md"
    failed = 0
    found = examples(readme.read_text(encoding="utf-8"))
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
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
