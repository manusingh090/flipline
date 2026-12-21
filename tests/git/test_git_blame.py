import json
import re
from pathlib import Path

import pytest
from repos import GitRepo

from flipline import blame as blame_module
from flipline.blame import parse_location
from flipline.cli import main
from flipline.errors import InputError
from flipline.match import read

FIXTURES = Path(__file__).parent.parent / "fixtures"


def commit_fixtures(repo: GitRepo, project: str, path: str) -> dict[str, str]:
    """Commit each fixture version with its real date; map our hashes to theirs."""
    names = {}
    for line in (FIXTURES / project / "versions.txt").read_text().splitlines():
        name, _, _, committed = line.split()
        data = (FIXTURES / project / f"{name}.py").read_bytes()
        names[repo.commit({path: data}, date=committed)] = name
    return names


def line_of(data: bytes, text: str) -> int:
    (line,) = [f.line for f in read(data).conditions if f.text == text]
    return line


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str]:
    code = main(list(args))
    return code, capsys.readouterr().out


def with_names(out: str, names: dict[str, str]) -> str:
    def name(found: re.Match[str]) -> str:
        (full,) = [full for full in names if full.startswith(found[0])]
        return names[full]

    return re.sub(r"(?<=  )[0-9a-f]{9,40}(?=  )", name, out)


def test_celery_timeline_is_exactly_the_one_in_the_spec(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    path = "celery/app/amqp.py"
    names = commit_fixtures(repo, "celery", path)
    newest = (FIXTURES / "celery" / "767e6b994.py").read_bytes()
    line = line_of(
        newest, "(not exchange or not routing_key) and exchange_type == 'direct'"
    )
    case = 'exchange="", routing_key="xyz", exchange_type="fanout"'
    code, out = run(
        capsys, "blame", f"{path}:{line}", "--repo", str(repo.path), "--case", case
    )
    assert code == 1
    assert with_names(out, names) == (
        "2017-07-18  767e6b994  False   <- answer flipped\n"
        "2016-09-07  791a39d87  True    <- answer flipped\n"
        "2015-12-14  6946fb74b  False\n"
        "2015-11-27  37afd26c3  False   introduced\n"
    )


def test_django_batch_size_flips_once(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    path = "django/db/models/query.py"
    names = commit_fixtures(repo, "django", path)
    after = (FIXTURES / "django" / "after.py").read_bytes()
    conditions = read(after).conditions
    (line,) = [
        f.line
        for f in conditions
        if f.function == "QuerySet.bulk_update"
        and f.text == "batch_size is not None and batch_size <= 0"
    ]
    code, out = run(
        capsys,
        "blame",
        f"{path}:{line}",
        "--repo",
        str(repo.path),
        "--case",
        "batch_size=0",
    )
    assert code == 1
    assert with_names(out, names) == (
        "2022-06-13  after  True    <- answer flipped\n"
        "2022-06-09  before  False   introduced\n"
    )


def module(**conditions: str) -> str:
    """One function per condition; the first `if` is on line 2, the next on line 7."""
    return "\n".join(
        f"def {name}(x):\n    if {condition}:\n        return 1\n    return 0\n"
        for name, condition in conditions.items()
    )


def blame(
    capsys: pytest.CaptureFixture[str], repo: GitRepo, place: str, case: str
) -> tuple[int, list[tuple[str, str, str]], str]:
    """Exit code, (commit, outcome, remark) of each row, and the whole output."""
    code, out = run(capsys, "blame", place, "--repo", str(repo.path), "--case", case)
    rows = re.findall(r"^\S+  ([0-9a-f]+)  (\S+) *(.*)$", out, re.MULTILINE)
    return code, rows, out


def short(commit: str) -> str:
    return commit[:9]


def test_two_flips(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    first = repo.commit({"a.py": module(f="x > 18")})
    repo.commit({"a.py": module(f="x > 18") + "# unrelated\n"})
    second = repo.commit({"a.py": module(f="x >= 18") + "# unrelated\n"})
    third = repo.commit({"a.py": module(f="x >= 19") + "# unrelated\n"})
    code, rows, _ = blame(capsys, repo, "a.py:2", "x=18")
    assert code == 1
    assert rows == [
        (short(third), "False", "<- answer flipped"),
        (short(second), "True", "<- answer flipped"),
        (short(first), "False", "introduced"),
    ]


def test_a_text_change_without_a_flip_is_shown(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    first = repo.commit({"a.py": module(f="x > 18 and x != 5")})
    second = repo.commit({"a.py": module(f="x > 18 and x != 6")})
    code, rows, _ = blame(capsys, repo, "a.py:2", "x=19")
    assert code == 0
    assert rows == [(short(second), "True", ""), (short(first), "True", "introduced")]


def test_a_deleted_and_restored_condition_is_introduced_again(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    repo.commit({"a.py": "def f(x):\n    return 0\n"})
    back = repo.commit({"a.py": module(f="x >= 18")})
    code, rows, _ = blame(capsys, repo, "a.py:2", "x=18")
    assert code == 0
    assert rows == [(short(back), "True", "introduced")]


def test_a_deleted_file_stops_the_walk(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    gone = repo.commit({"a.py": None})
    back = repo.commit({"a.py": module(f="x >= 18")})
    code, rows, out = blame(capsys, repo, "a.py:2", "x=18")
    assert code == 0
    assert rows == [(short(back), "True", "")]
    assert out.endswith(f"file not present at {short(gone)}\n")


def test_duplicated_conditions_are_followed_by_order(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    twice = "def f(x):\n    if x > {}:\n        x = 1\n    if x > {}:\n        x = 2\n"
    first = repo.commit({"a.py": twice.format(5, 18)})
    second = repo.commit({"a.py": twice.format(5, 19)})
    code, rows, _ = blame(capsys, repo, "a.py:4", "x=19")
    assert code == 1
    assert rows == [
        (short(second), "False", "<- answer flipped"),
        (short(first), "True", "introduced"),
    ]
    # Now both lines read x > 18, and neither is clearly the old x > 19.
    repo.commit({"a.py": twice.format(18, 18)})
    code, rows, out = blame(capsys, repo, "a.py:4", "x=19")
    assert code == 3
    assert "UNKNOWN: ambiguous condition match" in out


def test_a_condition_moved_to_another_function(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"a.py": module(first="x > 18")})
    moved = repo.commit({"a.py": module(first="True", second="x > 18")})
    code, rows, out = blame(capsys, repo, "a.py:7", "x=19")
    assert code == 3
    assert rows == [(short(moved), "True", "")]
    assert "UNKNOWN: condition moved at" in out


def test_a_multi_line_condition_and_a_renamed_file(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    source = "def f(age, member):\n    while (\n        age {} 18\n        and member\n    ):\n        age -= 1\n"
    first = repo.commit({"old.py": source.format(">")})
    repo.git("mv", "old.py", "new.py")
    repo.commit({})
    last = repo.commit({"new.py": source.format(">=")})
    code, rows, _ = blame(capsys, repo, "new.py:2", "age=18, member=True")
    assert code == 1
    assert rows == [
        (short(last), "True", "<- answer flipped"),
        (short(first), "False", "introduced"),
    ]


def test_a_flip_on_a_merged_branch_shows_at_the_merge(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    first = repo.commit({"a.py": module(f="x > 18")})
    repo.git("switch", "--quiet", "--create", "feature")
    repo.commit({"a.py": module(f="x >= 18")})
    repo.git("switch", "--quiet", "main")
    repo.commit({"b.py": "y = 1\n"})
    merged = repo.merge("feature")
    code, rows, _ = blame(capsys, repo, "a.py:2", "x=18")
    assert code == 1
    assert rows == [
        (short(merged), "True", "<- answer flipped"),
        (short(first), "False", "introduced"),
    ]


def test_stops_on_a_missing_call_answer_or_name(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    first = repo.commit(
        {"a.py": module(f="x > 0 and x < 99 and ok(x) and is_valid(x)")}
    )
    repo.commit({"a.py": module(f="x > 0 and x < 99 and is_valid(x)")})
    repo.commit({"a.py": module(f="x > 0 and x < 99")})
    code, _, out = blame(capsys, repo, "a.py:2", "x=1, is_valid(x)=True")
    assert code == 3
    assert f"UNKNOWN: needs an answer for ok(x) at {short(first)}" in out

    older = repo.commit({"a.py": module(f="x > 0 and y < 99")})
    repo.commit({"a.py": module(f="x > 0 and x < 99")})
    code, _, out = blame(capsys, repo, "a.py:2", "x=1")
    assert code == 3
    assert f"UNKNOWN: needs a value for y at {short(older)}" in out


def test_case_112_a_name_only_an_older_version_uses(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    older = repo.commit({"a.py": module(f="x > 0 and x < limit")})
    newer = repo.commit({"a.py": module(f="x > 0 and x < 99")})
    code, _, out = blame(capsys, repo, "a.py:2", "x=1")
    assert code == 3
    assert f"UNKNOWN: needs a value for limit at {short(older)}" in out
    code, rows, _ = blame(capsys, repo, "a.py:2", "x=1, limit=1")
    assert code == 1
    assert rows == [
        (short(newer), "True", "<- answer flipped"),
        (short(older), "False", "introduced"),
    ]


def test_a_name_only_an_unsupported_version_uses(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"a.py": module(f="x > 0 and (y := limit)")})
    repo.commit({"a.py": module(f="x > 0 and (y > 99)")})
    code, _, out = blame(capsys, repo, "a.py:2", "x=1, y=1, limit=1")
    assert code == 4
    assert "unsupported at" in out


def test_a_name_no_visited_version_uses(
    repo: GitRepo, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # `limit` is in another condition, and in a version before this one was introduced.
    repo.commit({"a.py": module(f="limit", g="limit")})
    repo.commit({"a.py": module(g="limit")})
    repo.commit({"a.py": module(f="x > 18", g="limit")})
    shallow = tmp_path / "shallow"
    repo.git("clone", "--quiet", "--depth=1", repo.path.as_uri(), str(shallow))
    for folder in (repo.path, shallow):
        case = ("--repo", str(folder), "--case", "x=18, limit=1")
        assert main(["blame", "a.py:2", *case]) == 64
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "limit, which no visited version" in captured.err


def test_json_items(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    first = repo.commit({"a.py": module(f="(n := x) > 18 or x > 50")})
    second = repo.commit({"a.py": module(f="x > 18 or x > 50")})
    third = repo.commit({"a.py": module(f="x >= 18 or x > 50")})
    code, out = run(
        capsys, "blame", "a.py:2", "--repo", str(repo.path), "--case", "x=18", "--json"
    )
    assert code == 1
    items = json.loads(out)
    assert [item["verdict"] for item in items] == ["DIFFERENT", None, "UNSUPPORTED"]
    assert [item["commit"] for item in items] == [third, second, first]
    assert [item["line"] for item in items] == [2, 2, None]
    assert [(item["old"], item["new"]) for item in items] == [
        ("False", "True"),
        (None, "False"),
        (None, None),
    ]
    assert items[0]["witness"] == {"x": "18"}
    assert items[0]["witnesses"] == [
        {
            "label": None,
            "witness": {"x": "18"},
            "old": "False",
            "new": "True",
            "replay": None,
        }
    ]
    assert items[2]["witnesses"] == []
    assert items[2]["reason"].startswith(f"unsupported at {short(first)}: :=")
    assert items[0]["date"] == "2024-01-03"


def test_shallow_clone(
    repo: GitRepo, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    repo.commit({"a.py": module(f="x >= 18")})
    shallow = tmp_path / "shallow"
    repo.git("clone", "--quiet", "--depth=1", repo.path.as_uri(), str(shallow))
    code, out = run(capsys, "blame", "a.py:2", "--repo", str(shallow), "--case", "x=18")
    assert (code, out) == (3, "UNKNOWN: history truncated, run git fetch --unshallow\n")


def test_a_reordered_guard_is_followed(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    first = repo.commit({"a.py": module(f="x is not None and x.flag")})
    second = repo.commit({"a.py": module(f="x.flag and x is not None")})
    code, rows, _ = blame(capsys, repo, "a.py:2", "x=None")
    assert code == 1
    assert rows == [
        (short(second), "ERROR(AttributeError)", "<- answer flipped"),
        (short(first), "False", "introduced"),
    ]


def test_an_added_guard_is_followed_to_the_condition_before_it(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    first = repo.commit({"a.py": module(f="conn")})
    second = repo.commit({"a.py": module(f="conn and not conn.closing")})
    code, rows, _ = blame(capsys, repo, "a.py:2", "conn=N(closing=True)")
    assert code == 1
    assert rows == [
        (short(second), "False", "<- answer flipped"),
        (short(first), "True", "introduced"),
    ]


def test_a_path_from_a_subfolder_gets_a_hint(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"sub/m.py": module(f="x > 18")})
    folder = str(repo.path / "sub")
    code = main(["blame", "m.py:2", "--repo", folder, "--case", "x=1"])
    assert code == 66
    assert capsys.readouterr().err == (
        "error: m.py is not in HEAD"
        " (paths start at the top of the repository: sub/m.py)\n"
    )
    # From the top, or for a file that is nowhere, there is nothing to add.
    assert main(["blame", "nowhere.py:2", "--repo", folder, "--case", "x=1"]) == 66
    assert capsys.readouterr().err == "error: nowhere.py is not in HEAD\n"
    assert main(["blame", "sub/m.py:2", "--repo", folder, "--case", "x=1"]) == 0


def test_a_rewritten_condition_names_what_it_may_come_from(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"a.py": module(f="not explanation")})
    second = repo.commit({"a.py": module(f="left == right")})
    code, rows, _ = blame(capsys, repo, "a.py:2", "left=1, right=1")
    assert code == 0
    assert rows == [(short(second), "True", "possibly rewritten from: not explanation")]


@pytest.mark.parametrize(
    ("old", "new", "case"),
    [
        (
            "not (age < 18 or banned)",
            "age >= 18 and not banned",
            'age=float("nan"), banned=False',
        ),
        ("not (x < 18 or y)", "x >= 18 and not y", 'x=float("nan"), y=False'),
    ],
)
def test_de_morgan_with_nan_flips_in_blame(
    repo: GitRepo, capsys: pytest.CaptureFixture[str], old: str, new: str, case: str
) -> None:
    source = "def f(age, banned, x, y):\n    if {}:\n        return 1\n"
    first = repo.commit({"a.py": source.format(old)})
    second = repo.commit({"a.py": source.format(new)})
    code, rows, _ = blame(capsys, repo, "a.py:2", case)
    assert code == 1
    assert rows == [
        (short(second), "False", "<- answer flipped"),
        (short(first), "True", "introduced"),
    ]


@pytest.mark.parametrize(
    ("ending", "place", "message"),
    [
        ("\n", "a.py:99", "line 99 is past the end of a.py (4 lines)"),
        ("\n", "a.py:5", "line 5 is past the end of a.py (4 lines)"),
        ("", "a.py:5", "line 5 is past the end of a.py (4 lines)"),
        ("\n", "a.py:4", "no if, elif or while keyword at line 4 of a.py"),
    ],
)
def test_a_line_past_the_end_of_the_file_says_so(
    repo: GitRepo,
    capfd: pytest.CaptureFixture[str],
    ending: str,
    place: str,
    message: str,
) -> None:
    repo.commit({"a.py": module(f="x > 18").rstrip("\n") + ending})
    code = main(["blame", place, "--repo", str(repo.path), "--case", "x=1"])
    assert code == 64
    assert capfd.readouterr().err == f"error: {message}\n"


def test_json_items_of_two_flips(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    # Three shown rows, so each item's `old` must be the next older row's answer.
    first = repo.commit({"a.py": module(f="x > 18")})
    second = repo.commit({"a.py": module(f="x >= 18")})
    third = repo.commit({"a.py": module(f="x >= 19")})
    code, out = run(
        capsys, "blame", "a.py:2", "--repo", str(repo.path), "--case", "x=18", "--json"
    )
    assert code == 1
    items = json.loads(out)
    assert [item["commit"] for item in items] == [third, second, first]
    assert [(item["old"], item["new"]) for item in items] == [
        ("True", "False"),
        ("False", "True"),
        (None, "False"),
    ]
    assert [item["reason"] for item in items] == [None, None, "introduced"]


@pytest.mark.parametrize(("commits", "last"), [(2, "introduced"), (3, "stopped")])
def test_the_walk_stops_after_the_most_commits(
    repo: GitRepo,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    commits: int,
    last: str,
) -> None:
    # SPEC 8, walk step 2: at most 2,000 commits. Two stand for them here, so a
    # history of exactly the most is walked to its start and one more is not.
    assert blame_module.MAX_COMMITS == 2000
    monkeypatch.setattr(blame_module, "MAX_COMMITS", 2)
    for number in range(commits):
        repo.commit({"a.py": module(f="x > 18") + f"# {number}\n"})
    code, rows, out = blame(capsys, repo, "a.py:2", "x=18")
    assert code == 0
    assert len(rows) == 1
    if last == "introduced":
        assert rows[0][2] == "introduced"
    else:
        assert out.endswith("stopped after 2 commits\n")


def test_a_line_number_has_at_most_18_digits() -> None:
    # Longer numbers are refused before int() sees them; no file has that many lines.
    assert parse_location("a.py:" + "9" * 18) == ("a.py", 10**18 - 1)
    with pytest.raises(InputError, match="expected FILE:LINE"):
        parse_location("a.py:1" + "0" * 18)
