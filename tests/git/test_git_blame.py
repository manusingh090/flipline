import json
import re
from pathlib import Path

import pytest
from conftest import GitRepo

from flipline.cli import main


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str]:
    code = main(list(args))
    return code, capsys.readouterr().out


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
