"""The browser playground in docs/ runs the same source as the command line."""

import ast
import importlib.util
import json
import re
import subprocess
import sys
import textwrap
import warnings
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from git_support import Repo, json_items
from git_support import timeline as blame_timeline
from support import Result, outcome, python_outcome, run_cli

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
SCRIPT = ROOT / "scripts" / "build_playground.py"


def load(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_bundle_holds_every_source_file_as_it_is_now() -> None:
    bundle = json.loads((DOCS / "flipline_bundle.json").read_text(encoding="utf-8"))
    source = ROOT / "src"
    assert bundle == {
        path.relative_to(source).as_posix(): path.read_text(encoding="utf-8")
        for path in source.rglob("*.py")
    }, "run python3 scripts/build_playground.py"


def test_the_script_notices_an_outdated_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    done = subprocess.run([sys.executable, SCRIPT, "--check"], check=False, timeout=60)
    assert done.returncode == 0
    script = load(SCRIPT)
    (tmp_path / "docs").mkdir()
    target = tmp_path / "docs" / "flipline_bundle.json"
    monkeypatch.setattr(script, "ROOT", tmp_path)
    monkeypatch.setattr(script, "BUNDLE", target)
    assert script.main(["--check"]) == 1
    assert not target.exists()
    assert script.main([]) == 0
    first = target.read_bytes()
    assert script.main([]) == 0
    assert target.read_bytes() == first
    assert script.main(["--check"]) == 0
    assert script.main(["--typo"]) == 2
    capsys.readouterr()


def test_every_file_the_page_loads_exists() -> None:
    page = (DOCS / "index.html").read_text(encoding="utf-8")
    script = (DOCS / "playground.js").read_text(encoding="utf-8")
    worker = (DOCS / "worker.js").read_text(encoding="utf-8")
    loaded = [
        *re.findall(r'<script src="([^"]+)"', page),
        *re.findall(r'new Worker\("([^"]+)"', script),
        *re.findall(r'load\("([^"]+)"', worker),
    ]
    assert sorted(loaded) == [
        "flipline_bundle.json",
        "playground.js",
        "playground.py",
        "timeline_examples.json",
        "worker.js",
    ]
    assert [name for name in loaded if not (DOCS / name).is_file()] == []
    ids = set(re.findall(r'\bid="([^"]+)"', page))
    assert set(re.findall(r'\bel\("([^"]+)"\)', script)) <= ids


def test_what_the_page_gets_for_each_kind_of_answer() -> None:
    answer = load(DOCS / "playground.py").answer
    found = json.loads(answer("x is not None and x.flag", "x.flag and x", 200_000))
    assert found["verdict"] == "DIFFERENT"
    assert found["program"].startswith("import types")
    assert "def test_witness_1() -> None:" in found["test"]
    for old, new, verdict in (
        ("a and b", "b and a", "SAME"),
        ("f(a)", "g(a)", "MAYBE"),
        ("[y for y in x]", "x", "UNSUPPORTED"),
    ):
        found = json.loads(answer(old, new, 200_000))
        assert found["verdict"] == verdict
        assert "program" not in found
    assert json.loads(answer("a and b", "b", 1))["verdict"] == "UNKNOWN"
    assert json.loads(answer("a and", "b", 1)) == {
        "error": "invalid syntax at line 1, column 6"
    }


# --- the timeline tab -------------------------------------------------------------

EXAMPLES = DOCS / "timeline_examples.json"
FIXTURES = ROOT / "tests" / "fixtures"
FILES = {"celery": "celery/app/amqp.py", "django": "django/db/models/query.py"}

# The default case of each example: the one in SPEC.md section 8 for Celery, the one
# in section 11 for Django, and a missing user for the made-up guard. Values are
# written as replay text, so plain Python can evaluate each version with them.
CASES = {
    "celery": (
        'exchange="", routing_key="xyz", exchange_type="fanout"',
        {"exchange": '""', "routing_key": '"xyz"', "exchange_type": '"fanout"'},
    ),
    "django": ("batch_size=0", {"batch_size": "0"}),
    "guard": ("user=None", {"user": "None"}),
}

# (date, answer, flipped), newest first. Each answer is what Python gives for that
# version's condition with the case, and the test checks that again below.
EXPECTED = {
    "celery": [
        ("2017-07-18", "False", True),
        ("2016-09-07", "True", True),
        ("2015-12-14", "False", False),
        ("2015-11-27", "False", False),
    ],
    "django": [("2022-06-13", "True", True), ("2022-06-09", "False", False)],
    "guard": [
        ("2024-03-05", "False", True),
        ("2024-02-10", "ERROR(AttributeError)", True),
        ("2024-01-15", "False", False),
    ],
}

# The line the page shows under a walk that reaches the oldest version. Celery's
# oldest bundled version is where its condition first appears. Django's is the
# commit just before the change, and the condition is already in it (with `< 0`),
# so saying it was introduced there would be false.
INTRODUCED = "The oldest version shown is where the condition was introduced."
OLDEST = {
    "celery": INTRODUCED,
    "django": "Only these two versions are included. The condition itself is older.",
    "guard": INTRODUCED,
}


@dataclass(frozen=True)
class History:
    """A Git repository with every version of one example, and the blame target."""

    repo: Path
    place: str
    by_date: dict[str, str]


def examples() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(EXAMPLES.read_text(encoding="utf-8"))
    return loaded


def fixture_files(project: str) -> list[tuple[str, str, Path]]:
    """(full commit, committed date, file) for each fixture version, oldest first."""
    folder = FIXTURES / project
    found = []
    for line in (folder / "versions.txt").read_text(encoding="utf-8").splitlines():
        name, full, _, committed = line.split()
        found.append((full, committed[:10], folder / f"{name}.py"))
    return found


def fixture_of(project: str, commit: str) -> Path:
    (path,) = [p for full, _, p in fixture_files(project) if full.startswith(commit)]
    return path


def function_start(source: str, snippet: str) -> int:
    """The first line of the one function in `source` that is `snippet`, dedented."""
    lines = source.splitlines()
    starts = []
    with warnings.catch_warnings():
        # Old Celery code has escapes like "\\*" that Python now warns about.
        warnings.simplefilter("ignore")
        tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            text = "\n".join(lines[first - 1 : node.end_lineno])
            if textwrap.dedent(text) == textwrap.dedent(snippet).rstrip("\n"):
                starts.append(first)
    (start,) = starts
    return start


def condition_at(source: str, line: int) -> str:
    """The condition of the one-line `if`, `elif` or `while` on that line."""
    found = re.fullmatch(r"\s*(?:if|elif|while) (.+):", source.splitlines()[line - 1])
    assert found, source.splitlines()[line - 1]
    return found[1]


def same_condition(first: str, second: str) -> bool:
    def tree(text: str) -> str:
        return ast.dump(ast.parse(text, mode="eval"))

    return tree(first) == tree(second)


def commit_on(repo: Repo, name: str, data: bytes, day: str) -> None:
    """Commit one file with `day` as its author and committer date."""
    target = repo.path / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    repo.git("add", "--all")
    repo.git("commit", "--quiet", "-m", f"version of {day}", day=day)


def build(name: str, folder: Path) -> History:
    example = examples()[name]
    newest = example["versions"][0]
    if name == "guard":
        repo = Repo.create(folder / "repo")
        for version in reversed(example["versions"]):
            commit_on(repo, "example.py", version["code"].encode(), version["date"])
        by_date = {v["date"]: v["code"] for v in example["versions"]}
        return History(repo.path, f"example.py:{example['line']}", by_date)
    if name == "celery":
        path = folder / "repo"
        path.mkdir()
        load(ROOT / "scripts" / "celery_history.py").build(path)
    else:
        repo = Repo.create(folder / "repo")
        for _, day, file in fixture_files(name):
            commit_on(repo, FILES[name], file.read_bytes(), day)
        path = repo.path
    by_date = {
        day: file.read_text(encoding="utf-8") for _, day, file in fixture_files(name)
    }
    source = fixture_of(name, newest["commit"]).read_text(encoding="utf-8")
    snippet = newest["code"].split("\n", 1)[1]
    line = function_start(source, snippet) + example["line"] - 2
    return History(path, f"{FILES[name]}:{line}", by_date)


@pytest.fixture(scope="module")
def timeline() -> Callable[[str, str], str]:
    found: Callable[[str, str], str] = load(DOCS / "playground.py").timeline
    return found


@pytest.fixture(scope="module")
def history(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str], History]:
    built: dict[str, History] = {}

    def get(name: str) -> History:
        if name not in built:
            built[name] = build(name, tmp_path_factory.mktemp(name))
        return built[name]

    return get


def blame(history: History, case: str, *options: str) -> Result:
    return run_cli(
        *("blame", history.place, "--case", case, "--repo", str(history.repo)),
        *options,
        cwd=history.repo.parent,
    )


@pytest.mark.parametrize("name", ["celery", "django", "guard"])
def test_timeline_is_the_one_blame_shows(
    name: str,
    timeline: Callable[[str, str], str],
    history: Callable[[str], History],
) -> None:
    example = examples()[name]
    case, names = CASES[name]
    assert example["case"] == case
    text = timeline(name, case)
    found = json.loads(text)
    made = history(name)
    shown = blame(made, case)
    items = json_items(blame(made, case, "--json").json)
    expected = EXPECTED[name]
    assert shown.code == 1
    rows = found["rows"]
    lines = blame_timeline(shown.out)
    together = zip(rows, lines, items, example["versions"], expected, strict=True)
    for row, line, item, version, (day, answer, flipped) in together:
        assert (row["date"], row["answer"], row["flipped"]) == (day, answer, flipped)
        assert (line.date, line.outcome, line.flipped) == (
            day,
            outcome(answer),
            flipped,
        )
        assert row["commit"] == version["commit"]
        assert version["date"] == item["date"] == day
        condition = condition_at(made.by_date[day], item["line"])
        assert same_condition(row["condition"], condition)
        assert python_outcome(condition, names) == outcome(answer)
    flips = sum(flipped for _, _, flipped in expected)
    assert found["flips"] == flips == sum(line.flipped for line in lines)
    # Each walk goes back to the version where the condition first appears, which
    # is not a stop: blame marks that row `introduced`.
    assert lines[-1].introduced
    assert found["stopped"] is None
    # blame's `introduced` is about the repository it walks; the page's line is
    # about the real project, so it depends on the example.
    assert found["oldest"] == example["oldest"] == OLDEST[name]
    said = re.search(r"\bintroduced\b", text) is not None
    assert said == (name != "django")


# A made-up history in which only the middle version uses `limit`, as in row 112.
STOPPING = [
    ("0000003", "2024-03-05", "x > 0 and x < 100"),
    ("0000002", "2024-02-10", "x > 0 and x < limit"),
    ("0000001", "2024-01-15", "x > 0 and x < 100"),
]


def made_up_timeline(folder: Path, oldest: str) -> Callable[[str], dict[str, Any]]:
    """The page's timeline() for one made-up example with STOPPING as its history."""
    versions = [
        {
            "commit": commit,
            "date": date,
            "code": f"def allowed(x):\n    if {condition}:\n        return True\n",
        }
        for commit, date, condition in STOPPING
    ]
    example = {"case": "x=1", "line": 2, "oldest": oldest, "versions": versions}
    path = folder / "timeline_examples.json"
    path.write_text(json.dumps({"made-up": example}), encoding="utf-8")
    page = load(DOCS / "playground.py")
    # A fresh copy of the module has not read its examples yet, so it reads these.
    page.EXAMPLES = path
    return lambda case: json.loads(page.timeline("made-up", case))


def test_timeline_that_stops_early_has_no_oldest_line(tmp_path: Path) -> None:
    oldest = "The made-up history starts here."
    timeline = made_up_timeline(tmp_path, oldest)
    # SPEC.md section 8, step 5: without `limit` the walk stops at the version that
    # needs it, before the oldest version.
    found = timeline("x=1")
    assert "needs a value for limit at 0000002" in found["stopped"]
    assert found["oldest"] is None
    assert [row["commit"] for row in found["rows"]] == ["0000003"]
    # With `limit` the same walk reaches the oldest version and shows its line.
    found = timeline("x=1, limit=1")
    assert found["stopped"] is None
    assert found["oldest"] == oldest
    names = {"x": "1", "limit": "1"}
    expected = [(commit, python_outcome(text, names)) for commit, _, text in STOPPING]
    assert [(row["commit"], row["answer"]) for row in found["rows"]] == expected
    assert [answer for _, answer in expected] == ["True", "False", "True"]


@pytest.mark.parametrize("case", ["user=", "x=1", "user=None, x=1"])
def test_timeline_wrong_input_gives_the_error_blame_prints(
    case: str,
    timeline: Callable[[str, str], str],
    history: Callable[[str], History],
) -> None:
    found = json.loads(timeline("guard", case))
    shown = blame(history("guard"), case)
    assert shown.code == 64
    assert found == {"error": shown.err.strip()}
    assert found["error"].startswith("error: ")
    assert "Traceback" not in found["error"]


def test_timeline_names_what_is_wrong_with_the_case(
    timeline: Callable[[str, str], str],
) -> None:
    assert json.loads(timeline("guard", "user=")) == {
        "error": "error: --case has no value for user"
    }
    # No version of the guard uses x (SPEC.md section 8).
    assert re.search(r"\bx\b", json.loads(timeline("guard", "user=None, x=1"))["error"])


@pytest.mark.parametrize("name", ["celery", "django"])
def test_timeline_code_is_the_real_code(name: str) -> None:
    project = name.capitalize()
    for version in examples()[name]["versions"]:
        first, rest = version["code"].split("\n", 1)
        assert first.startswith("# ")
        for part in (project, FILES[name], version["commit"], "licence"):
            assert part in first
        assert (FIXTURES / name / "LICENSE").is_file()
        assert f"tests/fixtures/{name}/LICENSE" in first
        source = fixture_of(name, version["commit"]).read_text(encoding="utf-8")
        function_start(source, rest)


def test_timeline_guard_says_it_is_made_up() -> None:
    for version in examples()["guard"]["versions"]:
        first = version["code"].split("\n", 1)[0]
        assert first.startswith("# ")
        assert "made-up" in first
        assert version["commit"] in first
