"""What the playground page asks of Flipline. Runs inside the browser."""

import json
from functools import cache
from pathlib import Path
from typing import Any

from flipline.blame import Blame, _Walk
from flipline.case import check_needed, check_used, names_in, parse_case
from flipline.compare import check
from flipline.emit import regression_tests
from flipline.errors import FliplineError, InputError, error_message
from flipline.history import Commit, Version
from flipline.match import read
from flipline.report import verdict_json, verdict_lines
from flipline.witness import outcome_text, replay_program

EXAMPLES = Path(__file__).with_name("timeline_examples.json")


def answer(old: str, new: str, budget: int) -> str:
    """Return everything the page shows for one pair, as JSON."""
    try:
        verdict = check(old, new, budget)
    except InputError as error:
        return json.dumps({"error": str(error)})
    shown = verdict_json(verdict, old, new)
    shown["text"] = "\n".join(verdict_lines(verdict, old, new))
    if verdict.kind == "DIFFERENT" and verdict.witness is not None:
        shown["program"] = replay_program(old, new, verdict.witness.values)
        shown["test"] = regression_tests(old, new, verdict.witnesses)
    return json.dumps(shown)


class _Bundled:
    """Stands in for the repository: each version is read by its commit name."""

    def __init__(self, versions: list[dict[str, str]]) -> None:
        self.code = {version["commit"]: version["code"] for version in versions}

    def show(self, blob: str) -> bytes:
        return self.code[blob].encode()


@cache
def _examples() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(EXAMPLES.read_text(encoding="utf-8"))
    return loaded


def timeline(name: str, case_text: str) -> str:
    """Walk back through the versions of one example, as `blame` walks a repository.

    Returns JSON: each version with its answer for the case, newest first, and why
    the walk stopped or what the oldest version shown is, or the error that `blame`
    would print.
    """
    example = _examples()[name]
    versions = example["versions"]
    repository = _Bundled(versions)
    history = [
        Version(Commit(v["commit"], v["commit"], v["date"]), "example.py", v["commit"])
        for v in versions
    ]
    try:
        case = parse_case(case_text)
        newest = read(repository.show(versions[0]["commit"]))
        (target,) = [
            found for found in newest.conditions if found.line == example["line"]
        ]
        check_needed(case, target.text)
        # The same walk as `blame`, on the bundled versions instead of Git.
        walk = _Walk(repository, case)  # type: ignore[arg-type]  # only show() is used
        stop = walk.run(target, newest, history)
        check_used(case, names_in(target.text) | walk.names)
    except FliplineError as error:
        return json.dumps({"error": error_message(error)})
    result = Blame("example.py", example["line"], case, stop, walk.rows)
    rows = []
    for index, row in enumerate(result.rows):
        older = result.rows[index + 1] if index + 1 < len(result.rows) else None
        rows.append(
            {
                "date": row.version.commit.date,
                "commit": row.version.commit.short,
                "condition": row.text,
                "answer": outcome_text(row.outcome),
                "flipped": older is not None and row.outcome != older.outcome,
            }
        )
    introduced = stop.reason == "introduced"
    return json.dumps(
        {
            "rows": rows,
            "stopped": None if introduced else stop.reason,
            "oldest": example["oldest"] if introduced else None,
            "flips": result.flips,
        }
    )
