"""Pack Flipline's source and the timeline examples for the playground in docs/.

Usage: python3 scripts/build_playground.py [--check]

Writes docs/flipline_bundle.json, a map from each file under src/ to its text, which
docs/worker.js unpacks in the browser, and docs/timeline_examples.json, the versions
of a condition that the timeline tab walks through. Run it after every change in
src/. With `--check` nothing is written; the exit code is 1 if a file is out of date.
"""

import ast
import json
import sys
import textwrap
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "src"
BUNDLE = ROOT / "docs" / "flipline_bundle.json"
FIXTURES = ROOT / "tests" / "fixtures"

# What the page says under a walk that ends where the condition first appears.
INTRODUCED = "The oldest version shown is where the condition was introduced."
# Only the commit before the Django change and the change itself are in the fixtures.
OLDER = "Only these two versions are included. The condition itself is older."

# A made-up history, so that one example shows an error as an answer.
GUARD = [
    ("0000003", "2024-03-05", "user is not None and user.is_admin"),
    ("0000002", "2024-02-10", "user.is_admin and user is not None"),
    ("0000001", "2024-01-15", "user is not None and user.is_admin"),
]
GUARD_CODE = """\
# A made-up example, not taken from any project: made-up commit {commit}.
def can_edit(user, page):
    if {condition}:
        return True
    return page.public
"""


def bundle() -> str:
    """Return the bundle as JSON, the same on every machine."""
    files = {
        path.relative_to(SOURCE).as_posix(): path.read_text(encoding="utf-8")
        for path in (SOURCE / "flipline").rglob("*.py")
    }
    return json.dumps(files, indent=1, sort_keys=True) + "\n"


def examples() -> str:
    """Return the timeline examples as JSON, newest version first in each.

    Only the function that holds the condition is kept, under a line that names
    the project, the file, the commit and the licence.
    """
    celery = [line.split() for line in _lines(FIXTURES / "celery" / "versions.txt")]
    django = [line.split() for line in _lines(FIXTURES / "django" / "versions.txt")]
    found = {
        "celery": {
            "case": 'exchange="", routing_key="xyz", exchange_type="fanout"',
            "versions": [
                _version(
                    FIXTURES / "celery" / f"{name}.py",
                    "AMQP._create_task_sender.send_task_message",
                    f"Celery, celery/app/amqp.py at {name}, BSD licence"
                    " (tests/fixtures/celery/LICENSE)",
                    name,
                    committed,
                )
                for name, _, _, committed in reversed(celery)
            ],
            "condition": "(not exchange or not routing_key) and exchange_type == 'direct'",
            "oldest": INTRODUCED,
        },
        "django": {
            "case": "batch_size=0",
            "versions": [
                _version(
                    FIXTURES / "django" / f"{name}.py",
                    "QuerySet.bulk_update",
                    f"Django, django/db/models/query.py at {full[:10]}, BSD licence"
                    " (tests/fixtures/django/LICENSE)",
                    full[:10],
                    committed,
                )
                for name, full, _, committed in reversed(django)
            ],
            "condition": "batch_size is not None and batch_size <= 0",
            "oldest": OLDER,
        },
        "guard": {
            "case": "user=None",
            "versions": [
                {
                    "commit": commit,
                    "date": date,
                    "code": GUARD_CODE.format(commit=commit, condition=condition),
                }
                for commit, date, condition in GUARD
            ],
            "condition": GUARD[0][2],
            "oldest": INTRODUCED,
        },
    }
    for example in found.values():
        newest = example["versions"][0]["code"]
        example["line"] = _line_of(newest, example.pop("condition"))
    return json.dumps(found, indent=1, sort_keys=True) + "\n"


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def _version(
    path: Path, function: str, origin: str, commit: str, committed: str
) -> dict[str, str]:
    source = path.read_text(encoding="utf-8")
    node = _function(_parsed(source), function.split("."))
    first = min([node.lineno, *(item.lineno for item in node.decorator_list)])
    lines = source.splitlines(keepends=True)[first - 1 : node.end_lineno]
    code = f"# {origin}.\n" + textwrap.dedent("".join(lines))
    _parsed(code)  # a dedent that left the function unreadable would fail here
    return {"commit": commit, "date": committed[:10], "code": code}


def _parsed(source: str) -> ast.Module:
    # Real code has old string escapes such as "\*", which Python warns about.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return ast.parse(source)


def _function(tree: ast.AST, names: list[str]) -> ast.FunctionDef | ast.ClassDef:
    for child in ast.iter_child_nodes(tree):
        named = isinstance(child, (ast.FunctionDef, ast.ClassDef))
        if named and child.name == names[0]:
            return child if len(names) == 1 else _function(child, names[1:])
    raise LookupError(f"no {names[0]} in the fixture")


def _line_of(code: str, condition: str) -> int:
    for node in ast.walk(_parsed(code)):
        if (
            isinstance(node, (ast.If, ast.While))
            and ast.unparse(node.test) == condition
        ):
            return node.lineno
    raise LookupError(f"no condition {condition} in the newest version")


def main(arguments: list[str]) -> int:
    if arguments not in ([], ["--check"]):
        print("usage: python3 scripts/build_playground.py [--check]", file=sys.stderr)
        return 2
    outputs = [
        (BUNDLE, bundle()),
        (BUNDLE.with_name("timeline_examples.json"), examples()),
    ]
    if arguments:
        current = True
        for path, wanted in outputs:
            fresh = path.exists() and path.read_text(encoding="utf-8") == wanted
            print(f"{path.name} is {'up to date' if fresh else 'out of date'}")
            current = current and fresh
        return 0 if current else 1
    for path, wanted in outputs:
        path.write_text(wanted, encoding="utf-8", newline="\n")
    print(f"wrote {len(json.loads(outputs[0][1]))} files to {BUNDLE.relative_to(ROOT)}")
    print(f"wrote the timeline examples to {outputs[1][0].relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
