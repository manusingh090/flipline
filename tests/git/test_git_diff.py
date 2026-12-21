import hashlib
import json
import time
from collections import Counter
from pathlib import Path

import pytest
from repos import GitRepo

from flipline.cli import main
from flipline.diff import parse_revisions
from flipline.errors import InputError


def run(
    capsys: pytest.CaptureFixture[str], repo: GitRepo, *args: str
) -> tuple[int, str]:
    code = main(["diff", *args, "--repo", str(repo.path)])
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def module(**conditions: str) -> str:
    return "\n".join(
        f"def {name}(x):\n    if {condition}:\n        return 1\n    return 0\n"
        for name, condition in conditions.items()
    )


def test_a_real_change(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.commit({"pkg/a.py": module(f="x > 18", g="x == 1")})
    repo.commit({"pkg/a.py": module(f="x >= 18", g="x == 1")})
    code, out = run(capsys, repo, "HEAD")
    assert code == 1
    assert out == (
        "pkg/a.py:2  f\n"
        "  old: x > 18\n"
        "  new: x >= 18\n"
        "  DIFFERENT (boundary)\n"
        "    x=18\n"
        "    old: False\n"
        "    new: True\n"
    )


def test_a_pure_rename_reports_nothing(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"old.py": module(f="x > 18")})
    repo.git("mv", "old.py", "new.py")
    repo.commit({})
    assert run(capsys, repo, "HEAD") == (0, "no if, elif or while condition changed\n")


def test_a_multi_line_condition(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    source = "def f(age, member):\n    while (\n        age {} 18\n        and member\n    ):\n        age -= 1\n"
    repo.commit({"a.py": source.format(">")})
    repo.commit({"a.py": source.format(">=")})
    code, out = run(capsys, repo, "HEAD")
    assert code == 1
    assert out.startswith(
        "a.py:2  f\n  old: age > 18 and member\n  new: age >= 18 and member\n"
    )


def test_duplicates(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    ifs = "def f(x):\n" + "    if {}:\n        x += 1\n" * 3
    repo.commit({"a.py": ifs.format("x > 18", "x > 18", "x < 5")})
    repo.commit({"a.py": ifs.format("x > 18", "x > 18", "x <= 5")})
    code, out = run(capsys, repo, "HEAD")
    assert code == 1
    assert out.startswith("a.py:6  f\n  old: x < 5\n  new: x <= 5\n")
    repo.commit({"a.py": ifs.format("x > 18", "x >= 18", "x <= 5")})
    code, out = run(capsys, repo, "HEAD")
    assert code == 3
    assert out == (
        "a.py  f\n"
        "  UNKNOWN: duplicate conditions: x > 18\n"
        "a.py:4  f\n"
        "  added: x >= 18\n"
    )


def test_delete_and_add(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.commit({"a.py": module(f="user.is_admin")})
    repo.commit({"a.py": module(f="len(queue) > 40")})
    code, out = run(capsys, repo, "HEAD")
    assert code == 3
    assert out == (
        "a.py  (old line 2)  f\n"
        "  removed: user.is_admin\n"
        "a.py:2  f\n"
        "  added: len(queue) > 40\n"
        "a.py:2  f\n"
        "  UNKNOWN: possibly rewritten, not compared\n"
    )


def test_a_first_commit_adds_everything(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"a.py": module(f="x > 18"), "b.txt": "if x:\n"})
    assert run(capsys, repo, "HEAD") == (0, "a.py:2  f\n  added: x > 18\n")


def test_a_deleted_file_removes_everything(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    repo.commit({"a.py": None})
    assert run(capsys, repo, "HEAD") == (
        0,
        "a.py  (old line 2)  f\n  removed: x > 18\n",
    )


def test_ranges_compare_the_two_ends(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    start = repo.commit({"a.py": module(f="x > 18")})
    repo.commit({"a.py": module(f="x > 21")})
    end = repo.commit({"a.py": module(f="x > 18")})
    assert run(capsys, repo, f"{start}..{end}") == (
        0,
        "no if, elif or while condition changed\n",
    )
    code, _ = run(capsys, repo, f"{start}..HEAD~1")
    assert code == 1


def test_errors(
    repo: GitRepo, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    assert run(capsys, repo, "nosuchrev") == (66, "error: unknown revision nosuchrev\n")
    plain = tmp_path / "plain"
    plain.mkdir()
    assert main(["diff", "HEAD", "--repo", str(plain)]) == 66
    assert "not a Git repository" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("text", "parsed"),
    [("HEAD", (None, "HEAD")), ("v1..v2", ("v1", "v2")), ("a/b..c-d", ("a/b", "c-d"))],
)
def test_revisions(text: str, parsed: tuple[str | None, str]) -> None:
    assert parse_revisions(text) == parsed


@pytest.mark.parametrize("text", ["", "a..b..c", "a...b", "..b", "a..", ".."])
def test_malformed_revisions(text: str) -> None:
    with pytest.raises(InputError):
        parse_revisions(text)


def test_odd_files_do_not_stop_the_others(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    joined = " + ".join(["'a'"] * 1200)
    repo.commit({"a.py": module(f="x > 18"), "codec.py": "x = 1\n"})
    head = repo.commit(
        {
            "a.py": module(f="x >= 18"),
            "codec.py": "# coding: rot13\nx = 1\n",
            "joined.py": f"text = {joined}\n",
        }
    )
    # A submodule may be in a folder called web.py.
    repo.git("update-index", "--add", "--cacheinfo", f"160000,{head},web.py")
    repo.git("commit", "--quiet", "--amend", "--no-edit")
    code, out = run(capsys, repo, "HEAD")
    assert code == 1
    assert "a.py:2  f\n" in out
    assert "codec.py  skipped: does not parse at line 1\n" in out
    assert "web.py" not in out


def test_file_names_that_are_not_plain_text(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    # Made through Git itself, since Windows can't store such names.
    blob = repo.git("hash-object", "-w", str(write(repo, "if x > 18:\n    pass\n")))
    names = (b"caf\xe9.py", b"a\x1b[2J.py", b"b\nSAME.py")
    entries = b"".join(b"100644 blob %s\t%s\0" % (blob.encode(), n) for n in names)
    tree = repo.git_with_input(entries, "mktree", "-z")
    commit = repo.git("commit-tree", tree, "-m", "names")
    code, out = run(capsys, repo, commit)
    assert code == 0
    assert out.splitlines()[::2] == [
        "a\\x1b[2J.py:1  <module>",
        "b\\nSAME.py:1  <module>",
        "caf\\udce9.py:1  <module>",
    ]
    code, out = run(capsys, repo, commit, "--json")
    files = [item["file"] for item in json.loads(out)]
    assert files == ["a\x1b[2J.py", "b\nSAME.py", "caf\udce9.py"]


def write(repo: GitRepo, text: str) -> Path:
    path = repo.path.parent / "content"
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def test_json_items(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    repo.commit({"a.py": module(f="x > 18", g="user.is_admin"), "b.py": "y = 1\n"})
    commit = repo.commit(
        {"a.py": module(f="x >= 18", h="len(queue) > 40"), "b.py": "y = (\n"}
    )
    code, out = run(capsys, repo, "HEAD", "--json")
    assert code == 1
    items = json.loads(out)
    assert [(i["verdict"], i["reason"], i["line"]) for i in items] == [
        ("DIFFERENT", None, 2),
        (None, "added: len(queue) > 40", 7),
        (None, "removed: user.is_admin", None),
        ("UNKNOWN", "does not parse at line 1", None),
    ]
    assert [i["file"] for i in items] == ["a.py", "a.py", "a.py", "b.py"]
    assert {(i["commit"], i["date"]) for i in items} == {(commit, "2024-01-02")}
    assert items[0]["witness"] == {"x": "18"}
    assert items[0]["replay"].startswith("python3 -c ")
    assert all(list(i)[-4:] == ["file", "line", "commit", "date"] for i in items)


def test_ten_thousand_conditions_in_one_file(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    lines = [f"    if x == {i} and y:\n        return {i}" for i in range(10_000)]
    source = "def f(x, y):\n" + "\n".join(lines) + "\n"
    repo.commit({"big.py": source})
    repo.commit({"big.py": source.replace("if x == 5000 and", "if x >= 5000 and")})
    started = time.perf_counter()
    code, out = run(capsys, repo, "HEAD")
    took = time.perf_counter() - started
    assert code == 1
    assert out.startswith("big.py:10002  f\n  old: x == 5000 and y\n")
    started = time.perf_counter()
    code = main(
        ["blame", "big.py:10002", "--repo", str(repo.path), "--case", "x=5000, y=1"]
    )
    took += time.perf_counter() - started
    assert code == 0, capsys.readouterr()
    assert took < 20


def test_a_reordered_guard_is_paired(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"a.py": module(f="x is not None and x.flag")})
    repo.commit({"a.py": module(f="x.flag and x is not None")})
    code, out = run(capsys, repo, "HEAD")
    assert code == 1
    assert out.startswith(
        "a.py:2  f\n"
        "  old: x is not None and x.flag\n"
        "  new: x.flag and x is not None\n"
        "  DIFFERENT (crash)\n"
        "    x=None\n"
    )
    assert "added" not in out and "removed" not in out


def test_an_added_guard_pairs_with_the_only_condition_left(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"a.py": module(f="conn")})
    repo.commit({"a.py": module(f="conn and not conn.closing")})
    code, out = run(capsys, repo, "HEAD")
    assert code == 1
    assert out.startswith(
        "a.py:2  f\n  old: conn\n  new: conn and (not conn.closing)\n  DIFFERENT"
    )


def test_the_only_conditions_left_without_a_shared_part_stay_apart(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    repo.commit({"a.py": module(f="not explanation")})
    repo.commit({"a.py": module(f="left == right")})
    code, out = run(capsys, repo, "HEAD")
    assert code == 3
    assert "removed" in out and "added" in out
    assert "UNKNOWN: possibly rewritten, not compared" in out
    assert "ambiguous" not in out


def test_more_than_one_left_on_a_side_is_ambiguous(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    two = "def f(x, y):\n    if x:\n        return 1\n    if y:\n        return 2\n"
    repo.commit({"a.py": two})
    repo.commit({"a.py": "def f(p):\n    if p == 3:\n        return 1\n"})
    code, out = run(capsys, repo, "HEAD")
    assert code == 3
    assert "a.py:2  f\n  UNKNOWN: ambiguous condition match" in out
    assert "possibly rewritten" not in out


def test_unpaired_lines_carry_the_first_added_line(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    old = "def f(x):\n    if x:\n        return 1\n"
    new = "def f(x, y):\n    y = 1\n    if y > 2:\n        return 1\n    if x[0]:\n        return 2\n"
    repo.commit({"a.py": old})
    repo.commit({"a.py": new})
    code, out = run(capsys, repo, "HEAD")
    assert code == 3
    assert "a.py:3  f\n  UNKNOWN: ambiguous condition match" in out
    assert main(["diff", "HEAD", "--repo", str(repo.path), "--json"]) == 3
    items = json.loads(capsys.readouterr().out)
    (unknown,) = [item for item in items if item["verdict"] == "UNKNOWN"]
    assert unknown["line"] == 3


@pytest.mark.parametrize(
    ("old", "new", "name"),
    [
        ("not (age < 18 or banned)", "age >= 18 and not banned", "age"),
        ("not (x < 18 or y)", "x >= 18 and not y", "x"),
    ],
)
def test_de_morgan_with_nan_in_a_real_commit(
    repo: GitRepo, capsys: pytest.CaptureFixture[str], old: str, new: str, name: str
) -> None:
    source = "def f(age, banned, x, y):\n    if {}:\n        return 1\n"
    repo.commit({"a.py": source.format(old)})
    repo.commit({"a.py": source.format(new)})
    code, out = run(capsys, repo, "HEAD")
    assert code == 1
    assert f"  DIFFERENT (NaN), only if {name} is NaN\n" in out


def test_a_number_python_refuses_makes_its_condition_unsupported(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    big = "9" * 4301
    repo.commit({"a.py": module(f="x > 1", g="x == 1", h="x < 0")})
    repo.commit({"a.py": module(f=f"x > 1 and x != {big}", g="x == 1", h=f"x < {big}")})
    code, out = run(capsys, repo, "HEAD", "--json")
    assert code == 4
    items = json.loads(out)
    assert [item["line"] for item in items] == [2, 12]
    for item, column in zip(items, (17, 6), strict=True):
        assert item["verdict"] == "UNSUPPORTED"
        assert item["reason"].startswith("number too long (over 4,300 digits): 999")
        assert item["reason"].endswith(f"... at line 1, column {column}")
    _, out = run(capsys, repo, "HEAD")
    assert f"  new: (x > 1 and x != {big})\n" in out
    assert f"  new: (x < {big})\n" in out


def test_hex_and_zero_numbers_of_any_length_stay_readable(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    long_hex, zeros = "0x" + "f" * 5000, "0" * 5000
    repo.commit({"a.py": module(f="x > 1", g=f"x == {zeros}")})
    repo.commit({"a.py": module(f=f"x > {long_hex}", g=f"x == {zeros} + 1")})
    code, out = run(capsys, repo, "HEAD", "--json")
    assert [item["verdict"] for item in json.loads(out)] == ["DIFFERENT", "DIFFERENT"]
    assert code == 1


def test_thousands_of_edited_conditions_on_one_name_are_listed_at_once(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    body = "".join(f"    if x > {i}:\n        return {i}\n" for i in range(2000))
    repo.commit({"a.py": "def f(x):\n" + body})
    repo.commit({"a.py": "def f(x):\n" + body.replace("if x > ", "if x >= ")})
    start = time.perf_counter()
    code, out = run(capsys, repo, "HEAD", "--json")
    seconds = time.perf_counter() - start
    reasons = [item["reason"].split(":")[0] for item in json.loads(out)]
    assert code == 3
    assert reasons == ["removed"] * 2000 + ["added"] * 2000 + [
        "ambiguous condition match"
    ]
    # Comparing them all by similarity took minutes for 10,000 (SPEC.md 7).
    assert seconds < 30


@pytest.mark.parametrize(("count", "paired"), [(500, True), (501, False)])
def test_similarity_pairs_up_to_250000_comparisons(
    repo: GitRepo, capsys: pytest.CaptureFixture[str], count: int, paired: bool
) -> None:
    # Unrelated names, and another attribute in each: only rule 4 can pair them.
    names = [
        f"n{hashlib.sha256(str(i).encode()).hexdigest()[:10]}" for i in range(count)
    ]
    old = "".join(f"    if {name}.u > 1:\n        pass\n" for name in names)
    new = "".join(f"    if {name}.v > 1:\n        pass\n" for name in names)
    repo.commit({"a.py": "def f():\n" + old})
    repo.commit({"a.py": "def f():\n" + new})
    code, out = run(capsys, repo, "HEAD", "--json")
    verdicts = Counter(str(item["verdict"]) for item in json.loads(out))
    if paired:
        assert (code, verdicts) == (1, {"DIFFERENT": count})
    else:
        assert (code, verdicts) == (3, {"None": 2 * count, "UNKNOWN": 1})


def test_format_github_writes_a_command_for_each_condition_to_look_at(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    # g is SAME, so it gets no line.
    repo.commit(
        {"a.py": module(f="x > 5", g="x > 1", h="callable(x) and y", k="x < 0")}
    )
    repo.commit(
        {
            "a.py": module(
                f="x >= 5",
                g="x > 1 or x > 2",
                h="callable(x) or y",
                k="x < 0 and (y := 1)",
            )
        }
    )
    code, out = run(capsys, repo, "HEAD", "--format", "github")
    assert code == 1
    assert out.splitlines() == [
        "::warning file=a.py,line=2,title=Flipline%3A DIFFERENT::"
        + "x > 5 -> x >= 5 differs for x=5 (False -> True)",
        "::notice file=a.py,line=12,title=Flipline%3A MAYBE::"
        + "callable(x) and y -> callable(x) or y may differ for y=True, callable(x)=False"
        + " (False -> True)",
        "::notice file=a.py,line=17,title=Flipline%3A UNSUPPORTED::"
        + "x < 0 -> x < 0 and (y := 1): :=: y := 1 at line 1, column 12",
    ]


def test_format_github_cannot_be_written_into_by_the_analysed_code(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    # A file name and a condition that try to end the command and start their own.
    name = "a\n::error::x,line=1.py"
    big = "9" * 4301
    sources = [
        module(f='x == "::error::y"'),
        module(f=f'x == "::error::y" or (x ==\n        {big})'),
    ]
    for source in sources:
        blob = repo.git_with_input(source.encode(), "hash-object", "-w", "--stdin")
        entry = f"100644,{blob},{name}"
        repo.git(
            "-c",
            "core.protectNTFS=false",
            "update-index",
            "--add",
            "--cacheinfo",
            entry,
        )
        # Not `repo.commit`: its `git add --all` would remove the file again.
        repo.git("commit", "--quiet", "-m", "change")
    code, out = run(capsys, repo, "HEAD", "--format", "github")
    assert code == 4
    (line,) = out.splitlines()
    assert line.startswith(
        "::notice file=a%0A%3A%3Aerror%3A%3Ax%2Cline=1.py,line=2,"
        "title=Flipline%3A UNSUPPORTED::"
    )
    assert "%0A        999" in line and "\n" not in line


@pytest.mark.parametrize("options", [["--json"], ["--format", "github", "--json"]])
def test_format_github_and_json_together_are_refused(
    repo: GitRepo, capsys: pytest.CaptureFixture[str], options: list[str]
) -> None:
    repo.commit({"a.py": module(f="x > 5")})
    if options == ["--json"]:
        options = ["--json", "--format", "github"]
    code, out = run(capsys, repo, "HEAD", *options)
    assert code == 64
    assert "--format github can't be combined with --json" in out


@pytest.mark.parametrize("verify", [True, False])
def test_verify_with_added_and_removed_conditions(
    repo: GitRepo, capsys: pytest.CaptureFixture[str], verify: bool
) -> None:
    # Only a pair has a witness to check; the others say nothing was verified.
    repo.commit({"a.py": module(f="x > 1", h="x == 3")})
    repo.commit({"a.py": module(f="x >= 1", g="x < 0")})
    options = ["--json", "--verify"] if verify else ["--json"]
    code, out = run(capsys, repo, "HEAD", *options)
    assert code == 1
    items = json.loads(out)
    assert [item["reason"] for item in items] == [
        None,
        "added: x < 0",
        "removed: x == 3",
    ]
    if verify:
        assert [item["verified"] for item in items] == [True, None, None]
        assert [item["verify_detail"] for item in items[1:]] == [None, None]
    else:
        assert all("verified" not in item for item in items)


def test_format_github_gives_no_line_where_the_item_has_none(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    ifs = "def f(x):\n" + "    if {}:\n        x += 1\n" * 3
    repo.commit({"a.py": ifs.format("x > 18", "x > 18", "x < 5")})
    repo.commit({"a.py": ifs.format("x > 18", "x >= 18", "x < 5")})
    code, out = run(capsys, repo, "HEAD", "--format", "github")
    assert code == 3
    duplicate = next(line for line in out.splitlines() if "duplicate" in line)
    # Duplicate conditions have no one line (the text form prints `a.py  f`).
    assert duplicate.startswith("::notice file=a.py,title=")


def test_a_file_of_exactly_5_mib_is_read(
    repo: GitRepo, capsys: pytest.CaptureFixture[str]
) -> None:
    # docs/NOTES.md: a file over 5 MiB is skipped.
    repo.commit({"a.py": module(f="x > 18")})
    body = module(f="x >= 18")
    size = 5 * 1024 * 1024
    repo.commit({"a.py": "#" + "x" * (size - len(body) - 2) + "\n" + body})
    assert len((repo.path / "a.py").read_bytes()) == size
    code, out = run(capsys, repo, "HEAD")
    assert code == 1
    assert out.startswith("a.py:3  f\n  old: x > 18\n  new: x >= 18\n")
