"""Build a small repository from the real Celery file versions in tests/fixtures.

Usage: python3 scripts/celery_history.py NEW_FOLDER

Each version of `celery/app/amqp.py` is committed with the date of the original
commit, so `flipline blame` shows the real timeline without any network. The commit
hashes differ from Celery's own, because the repository holds only this one file.
"""

import os
import subprocess
import sys
from pathlib import Path

FIXTURES = Path(__file__).parent.parent / "tests" / "fixtures" / "celery"
FILE = "celery/app/amqp.py"


def git(folder: Path, *args: str, date: str = "") -> None:
    env = {**os.environ, "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
    identity = ("-c", "user.name=Fixture", "-c", "user.email=fixture@example.com")
    plain = ("-c", "core.autocrlf=false", "-c", "commit.gpgsign=false")
    subprocess.run(["git", *identity, *plain, *args], cwd=folder, env=env, check=True)


def build(folder: Path) -> None:
    """Commit every version, oldest first, in a repository made in a new folder."""
    target = folder / FILE
    target.parent.mkdir(parents=True)
    git(folder, "init", "--quiet")
    versions = (FIXTURES / "versions.txt").read_text(encoding="utf-8")
    for line in versions.splitlines():
        name, _, _, committed = line.split()
        target.write_bytes((FIXTURES / f"{name}.py").read_bytes())
        git(folder, "add", FILE)
        git(folder, "commit", "--quiet", "-m", f"Celery {name}", date=committed)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 scripts/celery_history.py NEW_FOLDER")
    build(Path(sys.argv[1]))
