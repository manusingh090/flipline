"""Follow the conditions that real bug fixes changed back to where the bug began.

Usage: python3 scripts/bugsinpy.py BUGSINPY CLONES [--jobs N] [--out FILE]

BUGSINPY is a clone of https://github.com/soarsmu/BugsInPy, whose
projects/<name>/bugs/<n>/bug.info names the buggy and the fixed commit of each bug.
Only those files are read; none of its scripts is run. CLONES holds one clone of each
project under the project's name, made with `git clone --no-checkout`.

For each bug, `flipline diff` compares the fixed commit with its parent. For every
changed condition it calls `DIFFERENT`, `flipline blame` follows the condition from the
fixed commit back, with the witness as the case. The fix is the newest flip; the
commit where the old answer began is where Flipline says the bug started. It is
compared with what plain `git blame` names for the condition's line in the version
before the fix, which is what the SZZ method takes as the commit that brought the bug
in. Agreement is not proof that either is right. Nothing in the clones is run or
imported.
"""

import argparse
import json
import subprocess
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from flipline.blame import blame
from flipline.diff import diff
from flipline.witness import assignments


@dataclass
class Found:
    """One changed condition of one bug, and where each method says it began."""

    bug: str
    file: str
    line: int
    old: str
    new: str
    case: str
    fix_flips: bool = False
    began: str | None = None  # the commit where the old answer began, per Flipline
    began_how: str = ""  # "flip", "introduced", or why the walk stopped
    szz: str | None = None  # plain git blame of the condition's line before the fix
    error: str = ""


@dataclass
class Bug:
    bug: str
    verdicts: Counter[str] = field(default_factory=Counter)
    found: list[Found] = field(default_factory=list)
    error: str = ""


def info(path: Path) -> dict[str, str]:
    fields = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        name, _, value = line.partition("=")
        fields[name.strip()] = value.strip().strip('"')
    return fields


def git(clone: str, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", clone, *args], capture_output=True, check=False, timeout=120
    )
    return done.stdout.decode(errors="replace").strip() if not done.returncode else ""


def follow(clone: str, bug: str, fixed: str) -> Bug:
    result = Bug(bug)
    try:
        items = diff(clone, fixed).items
    except Exception as error:  # noqa: BLE001 - any failure is a finding
        result.error = f"diff: {type(error).__name__}: {error}"
        return result
    for item in items:
        if item.verdict is None or item.old is None or item.new is None:
            result.verdicts[item.kind] += 1
            continue
        result.verdicts[item.verdict.kind] += 1
        if item.verdict.kind != "DIFFERENT" or not item.verdict.witnesses:
            continue
        witness = item.verdict.witnesses[0]
        case = assignments(witness.values)
        found = Found(bug, item.file, item.line or 0, item.old, item.new, case)
        result.found.append(found)
        try:
            walk = blame(clone, f"{item.file}:{item.line}", case, fixed)
        except Exception as error:  # noqa: BLE001
            found.error = f"blame: {type(error).__name__}: {error}"
            continue
        rows = walk.rows
        if len(rows) < 2 or rows[0].version.commit.full != git(
            clone, "rev-parse", fixed
        ):
            found.error = "the walk did not start with the fix and an older version"
            continue
        found.fix_flips = rows[0].outcome != rows[1].outcome
        before = rows[1]
        found.szz = (
            git(
                clone,
                "blame",
                "--porcelain",
                "-L",
                f"{before.line},{before.line}",
                before.version.commit.full,
                "--",
                before.version.path,
            ).split(" ")[0]
            or None
        )
        last = 1
        while last + 1 < len(rows) and rows[last + 1].outcome == before.outcome:
            last += 1
        found.began = rows[last].version.commit.full
        if last + 1 < len(rows):
            found.began_how = "flip"
        elif walk.stop.kind == "introduced":
            found.began_how = "introduced"
        else:
            found.began_how = f"{walk.stop.kind}: {walk.stop.reason}"
    return result


def jobs(bugsinpy: Path, clones: Path) -> list[tuple[str, str, str]]:
    found = []
    for bug_info in sorted(bugsinpy.glob("projects/*/bugs/*/bug.info")):
        project = bug_info.parents[2].name
        clone = clones / project
        fields = info(bug_info)
        if clone.is_dir() and fields.get("fixed_commit_id"):
            name = f"{project}-{bug_info.parent.name}"
            found.append((str(clone), name, fields["fixed_commit_id"]))
    return found


def run(job: tuple[str, str, str]) -> Bug:
    return follow(*job)


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("bugsinpy", type=Path)
    parser.add_argument("clones", type=Path)
    parser.add_argument("--jobs", type=int, default=4, metavar="N")
    parser.add_argument("--out", type=Path, metavar="FILE")
    args = parser.parse_args()

    todo = jobs(args.bugsinpy, args.clones)
    with ProcessPoolExecutor(args.jobs) as pool:
        bugs = list(pool.map(run, todo))
    if args.out:
        with args.out.open("w", encoding="utf-8") as out:
            for bug in bugs:
                record = {**asdict(bug), "verdicts": dict(bug.verdicts)}
                out.write(json.dumps(record, sort_keys=True) + "\n")

    verdicts: Counter[str] = Counter()
    for bug in bugs:
        verdicts += bug.verdicts
    found = [f for bug in bugs for f in bug.found]
    followed = [f for f in found if not f.error]
    how = Counter(f.began_how.split(":")[0] for f in followed)
    # A walk that stopped early (a name the witness lacks, an unsupported version)
    # names no beginning, so only walks that reached one are compared.
    reached = [f for f in followed if f.began_how in ("flip", "introduced") and f.szz]
    agree = sum(f.began == f.szz for f in reached)
    with_szz = len(reached)
    print(f"{len(todo)} bugs, {sum(1 for b in bugs if b.error)} where diff failed")
    print(
        f"{sum(1 for b in bugs if b.found)} bugs whose fix changed a condition to DIFFERENT"
    )
    print(
        "changed conditions: "
        + ", ".join(f"{k} {verdicts[k]}" for k in sorted(verdicts))
    )
    print(f"DIFFERENT conditions followed by blame: {len(followed)} of {len(found)}")
    print(f"  the fix is a flip for the witness: {sum(f.fix_flips for f in followed)}")
    print(
        "  where the old answer began: "
        + ", ".join(f"{k} {how[k]}" for k in sorted(how))
    )
    print(f"  same commit as plain git blame (SZZ): {agree} of {with_szz}")
    for bug in bugs:
        if bug.error:
            print(f"FAILED {bug.bug}: {bug.error}")
    for f in found:
        if f.error:
            print(f"NOT FOLLOWED {f.bug} {f.file}:{f.line}: {f.error}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
