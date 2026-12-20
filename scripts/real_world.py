"""Count what `flipline diff` says about recent commits of real projects.

Usage: python3 scripts/real_world.py [--commits N] [--jobs N] [--verify] CLONE...

Each CLONE is a local clone; make one with `git clone --no-checkout URL`. For the
last N commits of each that are not merges and touch a .py file, this runs
`flipline diff` and counts the verdicts of every changed condition. Nothing in the
clones is run or imported. With --verify, every DIFFERENT answer is also run in
plain Python, as `--verify` does, and counted as confirmed or failed.
"""

import argparse
import ast
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from itertools import repeat
from pathlib import Path

from flipline.diff import diff
from flipline.errors import Unsupported
from flipline.parse import parse_pair
from flipline.search import FOUND_NOTE
from flipline.verify import verify

VERDICTS = ("SAME", "DIFFERENT", "MAYBE", "UNKNOWN", "UNSUPPORTED")
MODELLED = "no unknown parts, so the answer is definite or over budget"
CALLS = "only unknown calls"
OPAQUE = "other parts treated as a fixed yes/no"
UNSUPPORTED = "unsupported"
PARTS = (MODELLED, CALLS, OPAQUE, UNSUPPORTED)


@dataclass
class Result:
    """What one or more commits gave."""

    commits: int = 0
    verdicts: Counter[str] = field(default_factory=Counter)
    parts: Counter[str] = field(default_factory=Counter)
    others: Counter[str] = field(default_factory=Counter)
    replayed: Counter[str] = field(default_factory=Counter)
    found: int = 0  # DIFFERENT answers found by trying values (SPEC.md 5.4)
    slowest: tuple[float, str] = (0.0, "")
    failures: list[str] = field(default_factory=list)

    def add(self, other: "Result") -> None:
        self.commits += other.commits
        self.verdicts += other.verdicts
        self.parts += other.parts
        self.others += other.others
        self.replayed += other.replayed
        self.found += other.found
        self.slowest = max(self.slowest, other.slowest)
        self.failures += other.failures


def git(clone: str, *args: str) -> str:
    done = subprocess.run(["git", "-C", clone, *args], capture_output=True, check=False)
    if done.returncode:
        sys.exit(f"{clone}: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout.decode().strip()


def part_of(old: str, new: str) -> str:
    """Tell how much of a changed condition the value model covers (SPEC.md 3)."""
    try:
        unknowns = parse_pair(old, new).unknowns.values()
    except Unsupported:
        return UNSUPPORTED
    nodes = [use.node for unknown in unknowns for use in unknown.uses]
    if not nodes:
        return MODELLED
    return CALLS if all(isinstance(node, ast.Call) for node in nodes) else OPAQUE


def measure(clone: str, commit: str, replay: bool = False) -> Result:
    started = time.perf_counter()
    result = Result(commits=1)
    try:
        items = diff(clone, commit).items
    except Exception as error:  # noqa: BLE001 - any failure is a finding
        result.failures.append(f"{clone} {commit}: {type(error).__name__}: {error}")
        return result
    result.slowest = (time.perf_counter() - started, f"{Path(clone).name} {commit}")
    for item in items:
        if item.verdict is None or item.old is None or item.new is None:
            reason = (item.reason or "").split(":")[0]
            result.others[reason if item.kind == "unknown" else item.kind] += 1
            continue
        result.verdicts[item.verdict.kind] += 1
        result.found += FOUND_NOTE in item.verdict.notes
        result.parts[part_of(item.old, item.new)] += 1
        if replay:
            for check in verify(item.verdict, item.old, item.new):
                result.replayed["confirmed" if check.ok else "failed"] += 1
                if not check.ok:
                    result.failures.append(f"{clone} {commit}: {check.detail}")
    return result


def table(title: str, columns: Iterable[str], rows: dict[str, Counter[str]]) -> str:
    columns = list(columns)
    width = max(len(name) for name in (title, *rows))
    lines = [title.ljust(width) + "".join(f"  {name:>11}" for name in columns)]
    for name, counts in rows.items():
        cells = "".join(f"  {counts[c]:>{max(11, len(c))}}" for c in columns)
        lines.append(name.ljust(width) + cells)
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("clones", nargs="+", metavar="CLONE")
    parser.add_argument("--commits", type=int, default=200, metavar="N")
    parser.add_argument("--jobs", type=int, default=4, metavar="N")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()

    total = Result()
    rows: dict[str, Counter[str]] = {}
    print(f"flipline diff on real commits, {date.today()}")
    with ProcessPoolExecutor(args.jobs) as pool:
        for clone in args.clones:
            found = git(
                *(clone, "log", "--no-merges", f"-n{args.commits}"),
                *("--format=%h %cs", "--", "*.py"),
            ).splitlines()
            commits = [line.split()[0] for line in found]
            project = Result()
            for result in pool.map(
                measure, repeat(clone), commits, repeat(args.verify), chunksize=4
            ):
                project.add(result)
            total.add(project)
            name = Path(clone).resolve().name
            rows[name] = project.verdicts
            first, last = found[-1].split(), found[0].split()
            print(
                f"  {name}: {project.commits} commits,"
                f" {first[0]} ({first[1]}) to {last[0]} ({last[1]})",
                flush=True,
            )
    rows["total"] = total.verdicts
    pairs = total.verdicts.total()
    print(f"\n{table('changed conditions', VERDICTS, rows)}\n")
    for part in PARTS:
        share = 100 * total.parts[part] / pairs if pairs else 0
        print(f"{part}: {total.parts[part]} of {pairs} ({share:.1f}%)")
    print(f"\nDIFFERENT answers found by trying values: {total.found}")
    if args.verify:
        confirmed, failed = total.replayed["confirmed"], total.replayed["failed"]
        print(
            f"\nplain Python confirmed {confirmed} DIFFERENT answers, {failed} failed"
        )
    print("\nnot compared, listed by diff on their own:")
    for reason, count in sorted(total.others.items()):
        print(f"  {reason}: {count}")
    seconds, commit = total.slowest
    print(f"\n{total.commits} commits, slowest {seconds:.1f} s ({commit})")
    for failure in total.failures:
        print(f"FAILED {failure}")
    return 1 if total.failures else 0


if __name__ == "__main__":
    sys.exit(main())
