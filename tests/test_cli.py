"""Exit codes, error handling, JSON shape and repeatability of the three commands."""

import json
import re
from pathlib import Path

import pytest
from git_support import (
    Repo,
    assert_skipped,
    assert_timeline,
    function,
    json_items,
    module,
    reported_pairs,
)
from support import (
    EXIT_CODES,
    JSON_KEYS,
    NUMBER_NOTE,
    WITNESS_KEYS,
    Result,
    check,
    run_cli,
    run_twice,
)

# One pair per verdict, as defined in SPEC.md section 5.4.
PAIRS = {
    "SAME": ("x in (1, 2)", "x in (2, 1)"),
    "DIFFERENT": ("x > 18", "x >= 18"),
    "MAYBE": ("is_valid(x)", "is_valid(y)"),
    "UNKNOWN": ("len(x) > 10000000000", "len(x) >= 10000000001"),
    "UNSUPPORTED": ("(n := 5) > 3", "(n := 5) > 4"),
}


def assert_error(result: Result, code: int) -> None:
    assert result.code == code, result.text
    assert re.search(r"^error: \S", result.text, re.MULTILINE), result.text


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo.create(tmp_path / "repo")


# --- check: exit codes (5.4) ------------------------------------------------------


@pytest.mark.parametrize("verdict", PAIRS)
def test_check_exit_code(tmp_path: Path, verdict: str) -> None:
    # The exit code as the shell sees it, so in a process of its own.
    for options in ([], ["--json"]):
        result = run_cli(
            "check", *PAIRS[verdict], *options, cwd=tmp_path, new_process=True
        )
        assert result.code == EXIT_CODES[verdict]
    assert result.json["verdict"] == verdict


def test_check_budget_is_a_limit_on_cases(tmp_path: Path) -> None:
    # Two names used only for truth have two candidates each (4.3).
    pair = ("not (a and b)", "not a or not b")
    enough = run_cli("check", *pair, "--budget", "4", cwd=tmp_path)
    assert enough.code == 0
    short = run_cli("check", *pair, "--budget", "3", cwd=tmp_path)
    assert short.code == 3
    assert short.first_line == "UNKNOWN: over budget (4 cases)"


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["frobnicate"],
        ["check"],
        ["check", "x"],
        ["check", "x", "y", "--nonsense"],
        ["diff"],
        ["blame", "a.py:1"],
        ["blame", "--case", "x=1"],
    ],
    ids=" ".join,
)
def test_bad_command_exits_64(tmp_path: Path, args: list[str]) -> None:
    result = run_cli(*args, cwd=tmp_path)
    assert result.code == 64
    assert "usage" in result.text.lower()


@pytest.mark.parametrize(
    ("condition", "line"),
    [("", 1), ("x <", 1), ("(x and\ny <)", 2), ("x\0", 1)],
    ids=["empty", "syntax_error", "second_line", "null_byte"],
)
def test_bad_condition_exits_64(tmp_path: Path, condition: str, line: int) -> None:
    result = run_cli("check", condition, "x", cwd=tmp_path, via_stdin=True)
    assert_error(result, 64)
    assert re.search(rf"at line {line}, column \d+", result.text)


def test_internal_error_exits_70(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from flipline import cli, compare

    def broken(*args: object, **kwargs: object) -> None:
        raise ZeroDivisionError("broken on purpose")

    monkeypatch.setattr(compare, "check", broken)
    for options in ([], ["--json"]):
        assert cli.main(["check", "x", "y", *options]) == 70
        printed = "".join(capsys.readouterr())
        assert "internal error, please report" in printed
        assert "Traceback" not in printed


def test_interrupt_exits_130(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Ctrl-C reaches Python as KeyboardInterrupt. Raising it here tests the handling
    # on every platform without racing a real signal against a short run.
    from flipline import cli, compare

    def interrupted(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(compare, "check", interrupted)
    assert cli.main(["check", "x", "y"]) == 130
    assert "".join(capsys.readouterr()) == ""


# --- check: output (6.2, 6.4) -----------------------------------------------------


def test_check_text_example(tmp_path: Path) -> None:
    old, new = "not (age < 18 or banned)", "age > 18 and not banned"
    result = run_cli("check", old, new, cwd=tmp_path)
    assert result.code == 1
    lines = result.out.splitlines()
    assert lines[0].startswith("DIFFERENT (")
    assert lines[1:4] == ["  age=18, banned=False", "  old: True", "  new: False"]
    assert lines[4].startswith("  replay: python3 -c '")


@pytest.mark.parametrize("verdict", PAIRS)
def test_check_json_keys(tmp_path: Path, verdict: str) -> None:
    data = run_cli("check", *PAIRS[verdict], "--json", cwd=tmp_path).json
    assert list(data) == JSON_KEYS
    assert isinstance(data["assumptions"], list)
    assert isinstance(data["witnesses"], list)
    if verdict in ("DIFFERENT", "MAYBE"):
        assert len(data["witnesses"]) == 1
        for item in data["witnesses"]:
            assert list(item) == WITNESS_KEYS
        assert {key: data[key] for key in WITNESS_KEYS} == data["witnesses"][0]
        assert data["witness"]
    else:
        assert data["witnesses"] == []
        assert [data[key] for key in WITNESS_KEYS] == [None] * len(WITNESS_KEYS)
    # MAYBE has no replay, because the unknown call cannot be run (5.4).
    assert (data["replay"] is not None) == (verdict == "DIFFERENT")
    if verdict in ("UNKNOWN", "UNSUPPORTED"):
        assert data["reason"]
    # Nothing is enumerated for UNKNOWN and UNSUPPORTED.
    counted = isinstance(data["cases_checked"], int)
    assert counted == (verdict in ("SAME", "DIFFERENT", "MAYBE"))


# SPEC 5.4: only a SAME verdict for a pair that orders a name against a number has
# the note. `len(x) > 1` orders a length, not the name.
@pytest.mark.parametrize(
    ("old", "new", "verdict", "noted"),
    [
        ("x == 1 or x > 1", "x >= 1", "SAME", True),
        ("0 < x < 1", "x > 0 and x < 1", "SAME", True),
        ("not (a or b)", "not a and not b", "SAME", False),
        ("x == 1", "x in (1,)", "SAME", False),
        ("len(x) > 1", "len(x) >= 2", "SAME", False),
        ("x > 18", "x >= 18", "DIFFERENT", False),
        ("is_valid(x) and x > 1", "x > 1", "MAYBE", False),
    ],
    ids=[
        "ordered",
        "chain",
        "truth_only",
        "equal_only",
        "length",
        "different",
        "maybe",
    ],
)
def test_check_note_for_a_name_ordered_against_a_number(
    tmp_path: Path, old: str, new: str, verdict: str, noted: bool
) -> None:
    result = check(old, new, cwd=tmp_path, verdict=verdict)
    assert (NUMBER_NOTE in result.data["notes"]) == noted, result.data["notes"]
    assert (f"note: {NUMBER_NOTE}" in result.text.out) == noted, result.text.out
    assert (NUMBER_NOTE in result.text.out) == noted


# --- no raw traceback, repeatable output ------------------------------------------

HOSTILE = [
    "(" * 300 + "x" + ")" * 300,
    "x" + ".a" * 4000,
    "-" * 4000 + "1 < x",
    "x < " + "9" * 5000,
    "lambda: x",
    "await x",
    "[y for y in x]",
    "x[1:2]",
    "f'{x}' == 'a'",
    "1 / 0",
    "x ==",
    "if x:",
    "x; y",
    "'",
    "\\",
    "\ufeffx",
    "\U0001f600",
    "x in (1, *y)",
]


# Deep nesting, a long number and text outside ASCII also run in a process of their
# own, where the stack and the console encoding are those of a real run, so no
# traceback reaches a real process's standard error.
IN_A_PROCESS = {HOSTILE[0], HOSTILE[3], "\ufeffx", "\U0001f600"}


@pytest.mark.parametrize("condition", HOSTILE, ids=range(len(HOSTILE)))
def test_hostile_condition_never_crashes(tmp_path: Path, condition: str) -> None:
    # run_cli also fails on any "Traceback" when --debug is absent.
    new_process = condition in IN_A_PROCESS
    for pair in ((condition, "x"), ("x", condition)):
        result = run_cli(
            "check", *pair, cwd=tmp_path, via_stdin=True, new_process=new_process
        )
        assert result.code in (0, 1, 2, 3, 4, 64), result.text


# SPEC 3.2: a number of more than 4,300 digits is UNSUPPORTED; at 100,000 digits the
# 10,000-character limit comes first. A Windows command line holds at most 32,767
# characters, so that one reaches cli.main through stdin.
@pytest.mark.parametrize(
    ("digits", "verdict", "reason"),
    [
        (4_300, "DIFFERENT", None),
        (4_301, "UNSUPPORTED", "number too long (over 4,300 digits)"),
        (100_000, "UNSUPPORTED", "input too long"),
    ],
)
def test_check_number_of_many_digits(
    tmp_path: Path, digits: int, verdict: str, reason: str | None
) -> None:
    number = "1" + "0" * (digits - 1)
    # Row 113 with the longest number Python turns into text by default. SPEC 6.3
    # doesn't say how the replay spells it, so the witness is compared by value.
    expected = {"x": 10 ** (digits - 1)} if reason is None else None
    result = check(
        f"x < {number}",
        f"x <= {number}",
        cwd=tmp_path,
        verdict=verdict,
        label="boundary" if reason is None else None,
        witness=expected,
        via_stdin=digits > 10_000,
    )
    if reason is not None:
        assert reason in result.data["reason"]
        assert reason in result.text.out


@pytest.mark.parametrize("options", [[], ["--json"]], ids=["text", "json"])
@pytest.mark.parametrize(
    ("pair", "verdict"),
    [
        *((pair, verdict) for verdict, pair in PAIRS.items()),
        (
            ("x in {3, 1, 2} and a.p and a.q", "a.q and a.p and x in {1, 2, 3}"),
            "DIFFERENT",
        ),
        (("f(x) and g(y) and a < b", "g(y) and h(z)"), "MAYBE"),
    ],
    ids=[*PAIRS, "sets_and_attributes", "several_calls"],
)
def test_check_is_repeatable(
    tmp_path: Path, pair: tuple[str, str], verdict: str, options: list[str]
) -> None:
    command = ["check", *pair, "--witnesses", "20", *options]
    assert run_twice(*command, cwd=tmp_path).code == EXIT_CODES[verdict]


# --- diff: exit rules and report (7) ----------------------------------------------


def commit_pairs(repo: Repo, *verdicts: str) -> None:
    """Commit one function per verdict, changed so that `check` gives that verdict."""
    for side in (0, 1):
        conditions = {v.lower(): PAIRS[v][side] for v in verdicts}
        source = module(**conditions) + f"VERSION = {side}\n"
        repo.commit({"a.py": source})


@pytest.mark.parametrize(
    ("verdicts", "code"),
    [
        (["DIFFERENT", "MAYBE", "UNKNOWN", "UNSUPPORTED", "SAME"], 1),
        (["MAYBE", "UNKNOWN", "UNSUPPORTED", "SAME"], 2),
        (["UNKNOWN", "UNSUPPORTED", "SAME"], 3),
        (["UNSUPPORTED", "SAME"], 4),
        (["SAME"], 0),
        ([], 0),
    ],
    ids=["different", "maybe", "unknown", "unsupported", "same", "no_conditions"],
)
def test_diff_exit_code(repo: Repo, verdicts: list[str], code: int) -> None:
    commit_pairs(repo, *verdicts)
    result = repo.diff("HEAD")
    assert result.code == code
    assert sorted(p.verdict for p in reported_pairs(result.out)) == sorted(verdicts)
    assert repo.diff("HEAD", "--json").code == code


def test_diff_skipped_file_exit_code(repo: Repo) -> None:
    good, broken = "y = 1\n", "y = (\n"
    for verdict, code in (("UNSUPPORTED", 3), ("MAYBE", 2)):
        old, new = PAIRS[verdict]
        repo.commit({"a.py": module(f=old), "b.py": good})
        repo.commit({"a.py": module(f=new), "b.py": broken})
        result = repo.diff("HEAD")
        assert result.code == code
        assert_skipped(result, "b.py", "does not parse at line")


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        ("y = (\n", "does not parse at line"),
        ("#" + "x" * (5 * 1024 * 1024 + 1) + "\n", "file too large"),
    ],
    ids=["does-not-parse", "over-5-MB"],
)
def test_diff_skipped_file_alone_exits_3(repo: Repo, content: str, reason: str) -> None:
    # Without the skipped file the commit changes no condition and would exit 0.
    repo.commit({"a.py": module(f="x > 18"), "b.py": "y = 1\n"})
    repo.commit({"a.py": module(f="x > 18"), "b.py": content})
    result = repo.diff("HEAD")
    assert result.code == 3, result.text
    assert_skipped(result, "b.py", reason)
    assert repo.diff("HEAD", "--json").code == 3


@pytest.mark.parametrize(
    ("old", "line"),
    [
        (["user.is_admin"], "UNKNOWN: possibly rewritten, not compared"),
        (["user.is_admin", "retries"], "UNKNOWN: ambiguous condition match"),
    ],
    ids=["one_each_side", "two_removed_one_added"],
)
def test_diff_unmatched_conditions_exit_code(
    repo: Repo, old: list[str], line: str
) -> None:
    # Section 7 rule 6. Both lines are UNKNOWN, which outranks the UNSUPPORTED of g.
    unsupported = PAIRS["UNSUPPORTED"]
    repo.commit({"a.py": function(*old) + module(g=unsupported[0])})
    repo.commit({"a.py": module(f="len(queue) > 40", g=unsupported[1])})
    result = repo.diff("HEAD")
    assert result.code == 3, result.text
    assert line in result.out
    assert result.out.count("UNKNOWN: ") == 1
    assert result.out.count("removed: ") == len(old)


# `x > 18` is paired by its text (section 7 rule 1). No other rule pairs the rest:
# they share no part or shape, and their difflib ratios are all below 0.2. The
# removed conditions are on lines 2 and 6, the added ones on lines 4 and 6.
@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        (
            function("user.is_admin", "x > 18"),
            function("x > 18", "len(queue) > 40"),
            "possibly rewritten, not compared",
        ),
        (
            function("user.is_admin", "x > 18", "retries"),
            function("x > 18", "len(queue) > 40", "count == 7"),
            "ambiguous condition match",
        ),
    ],
    ids=["possibly_rewritten", "ambiguous"],
)
def test_diff_unmatched_line_is_the_first_added_condition(
    repo: Repo, old: str, new: str, reason: str
) -> None:
    # Section 7 rule 6: the line carries the line number of the first added condition.
    first_added = 4
    repo.commit({"a.py": old})
    repo.commit({"a.py": new})

    result = repo.diff("HEAD")
    assert result.code == 3, result.text
    lines = result.out.splitlines()
    (at,) = [i for i, line in enumerate(lines) if f"UNKNOWN: {reason}" in line]
    places = [re.match(r"a\.py:(\d+)\b", line) for line in lines[: at + 1]]
    numbers = [int(place[1]) for place in places if place]
    assert numbers, result.out
    assert numbers[-1] == first_added, result.out

    items = json_items(repo.diff("HEAD", "--json").json)
    (item,) = [item for item in items if reason in (item["reason"] or "")]
    assert (item["file"], item["line"]) == ("a.py", first_added)


def test_diff_removed_or_added_alone_exits_0(repo: Repo) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    repo.commit({"a.py": "def f(x):\n    return 0\n"})
    repo.commit({"a.py": module(f="x > 18")})
    removed, added = repo.diff("HEAD~1"), repo.diff("HEAD")
    assert (removed.code, added.code) == (0, 0)
    for result, word in ((removed, "removed"), (added, "added")):
        assert word in result.out
        assert "x > 18" in result.out
        assert "UNKNOWN" not in result.out


def test_diff_ignores_files_that_are_not_python(repo: Repo) -> None:
    repo.commit({"a.txt": module(f="x > 18")})
    repo.commit({"a.txt": module(f="x >= 18")})
    result = repo.diff("HEAD")
    assert result.code == 0
    assert reported_pairs(result.out) == []


def test_diff_finds_every_kind_of_condition(repo: Repo) -> None:
    source = (
        "if debug {} 1:\n"
        "    pass\n"
        "class Order:\n"
        "    def send(self, count, total):\n"
        "        if count:\n"
        "            pass\n"
        "        elif total {} 2:\n"
        "            pass\n"
        "        while count {} 3:\n"
        "            count += 1\n"
    )
    repo.commit({"pkg/shop.py": source.format(">", ">", "<")})
    repo.commit({"pkg/shop.py": source.format(">=", ">=", "<=")})
    result = repo.diff("HEAD")
    assert result.code == 1
    found = {
        (p.file, p.line, p.function, p.old, p.new) for p in reported_pairs(result.out)
    }
    assert found == {
        ("pkg/shop.py", 1, "<module>", "debug > 1", "debug >= 1"),
        ("pkg/shop.py", 7, "Order.send", "total > 2", "total >= 2"),
        ("pkg/shop.py", 9, "Order.send", "count < 3", "count <= 3"),
    }


def test_diff_bad_input(tmp_path: Path, repo: Repo) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    repo.commit({"a.py": module(f="x >= 18")})
    assert_error(repo.diff("nosuchrev"), 66)
    assert_error(repo.diff("HEAD~1..nosuchrev"), 66)
    for malformed in ("HEAD~1...HEAD", "a..b..c", "..HEAD", "HEAD.."):
        assert_error(repo.diff(malformed), 64)
    missing = str(tmp_path / "missing")
    assert_error(run_cli("diff", "HEAD", "--repo", missing, cwd=tmp_path), 66)


# --- blame: exit rules and report (8) ---------------------------------------------

PLAIN = "x > 0 and x < 100"


def test_blame_exit_0_without_flip(repo: Repo) -> None:
    first = repo.commit({"a.py": module(f="x > 18")})
    second = repo.commit({"a.py": module(f="x >= 18")})
    result = repo.blame("a.py:2", "x=19")
    assert result.code == 0
    assert_timeline(repo, result, [(second, "True"), (first, "True")])


def test_blame_exit_1_with_two_flips(repo: Repo) -> None:
    first = repo.commit({"a.py": module(f="x > 18")})
    second = repo.commit({"a.py": module(f="x >= 18")})
    third = repo.commit({"a.py": module(f="x >= 19")})
    result = repo.blame("a.py:2", "x=18")
    assert result.code == 1
    versions = [(third, "False"), (second, "True"), (first, "False")]
    assert_timeline(repo, result, versions)


def test_blame_at_an_older_revision(repo: Repo) -> None:
    first = repo.commit({"a.py": module(f="x > 18")})
    second = repo.commit({"a.py": module(f="x >= 18")})
    repo.commit({"a.py": "\n\n" + module(f="x >= 19")})
    result = repo.blame("a.py:2", "x=18", "--rev", second)
    assert result.code == 1
    assert_timeline(repo, result, [(second, "True"), (first, "False")])


@pytest.mark.parametrize(
    ("oldest", "code"),
    [(f"{PLAIN} and is_valid(x)", 3), ("(n := x) > 0 and x < 100", 4)],
    ids=["unknown", "unsupported"],
)
def test_blame_stop_reason_sets_the_exit_code(
    repo: Repo, oldest: str, code: int
) -> None:
    repo.commit({"a.py": module(f=oldest)})
    repo.commit({"a.py": module(f=PLAIN)})
    assert repo.blame("a.py:2", "x=100").code == code
    # A flip before the walk stops wins over the reason for stopping.
    repo.commit({"a.py": module(f="x > 0 and x <= 100")})
    result = repo.blame("a.py:2", "x=100")
    assert result.code == 1
    assert result.out.count("<- answer flipped") == 1
    assert "introduced" not in result.out


def test_blame_call_answer_is_used(repo: Repo) -> None:
    first = repo.commit({"a.py": module(f=f"{PLAIN} and is_valid(x)")})
    second = repo.commit({"a.py": module(f=PLAIN)})
    result = repo.blame("a.py:2", "x=1, is_valid(x)=False")
    assert result.code == 1
    assert_timeline(repo, result, [(second, "True"), (first, "False")])


def test_blame_outcome_can_be_an_error(repo: Repo) -> None:
    first = repo.commit({"a.py": module(f="x is not None and x > 18")})
    second = repo.commit({"a.py": module(f="x is None or x > 18")})
    result = repo.blame("a.py:2", 'x="a"')
    # Both versions raise TypeError, which counts as the same outcome (5.2).
    assert result.code == 0
    versions = [(second, "TypeError"), (first, "TypeError")]
    assert_timeline(repo, result, versions)


@pytest.mark.parametrize(
    "older",
    [[], ["x > 1"]],
    ids=["no_condition_before", "other_condition_kept"],
)
def test_blame_introduced_when_nothing_older_is_unpaired(
    repo: Repo, older: list[str]
) -> None:
    # Section 8, walk step 6: the older `f` exists, but none of its conditions is left
    # unpaired (section 7 rule 1 pairs the kept `x > 1`), so `diff` removes nothing
    # and the reason stays `introduced`, not `possibly rewritten`.
    repo.commit({"a.py": function(*older)})
    second = repo.commit({"a.py": function(*older, "not minor")})
    diff = repo.diff("HEAD")
    assert diff.code == 0, diff.text
    assert "removed" not in diff.out
    result = repo.blame(f"a.py:{2 + 2 * len(older)}", "minor=False")
    assert result.code == 0, result.text
    assert_timeline(repo, result, [(second, "True")])
    assert "possibly rewritten" not in result.out


@pytest.mark.parametrize(
    "case",
    ["", "x", "x=1 y=2", "x=y", "x=1, zz=2", "x=lambda: 1", "x=[1", "x=f(1)"],
)
def test_blame_bad_case_exits_64(repo: Repo, case: str) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    assert_error(repo.blame("a.py:2", case), 64)


def test_blame_name_in_no_version_exits_64(repo: Repo) -> None:
    repo.commit({"a.py": module(f="x > 0 and x < limit")})
    repo.commit({"a.py": module(f=PLAIN)})
    result = repo.blame("a.py:2", "x=1, limit=1, zz=1")
    assert_error(result, 64)
    assert re.search(r"\bzz\b", result.text)


@pytest.mark.parametrize("place", ["a.py", "a.py:", "a.py:two", "a.py:0", "a.py:-2"])
def test_blame_bad_place_exits_64(repo: Repo, place: str) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    assert_error(repo.blame(place, "x=1"), 64)


def test_blame_git_errors_exit_66(tmp_path: Path, repo: Repo) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "a.py").write_text(module(f="x > 18"), encoding="utf-8")
    assert_error(repo.blame("missing.py:2", "x=1"), 66)
    assert_error(repo.blame("a.py:2", "x=1", "--rev", "nosuchrev"), 66)
    outside = run_cli(
        *("blame", "a.py:2", "--case", "x=1", "--repo", str(plain)), cwd=plain
    )
    assert_error(outside, 66)


@pytest.mark.parametrize("options", [[], ["--json"]], ids=["text", "json"])
def test_diff_and_blame_are_repeatable(repo: Repo, options: list[str]) -> None:
    commit_pairs(repo, *PAIRS)
    commands = [["diff", "HEAD"], ["blame", "a.py:7", "--case", "x=18"]]
    for command in commands:
        where = ["--repo", str(repo.path)]
        result = run_twice(*command, *where, *options, cwd=repo.path.parent)
        assert result.code == 1


# --- errors with --json (6.4) -----------------------------------------------------


def assert_error_object(out: str, err: str, code: int) -> None:
    data = json.loads(out)
    assert set(data) == {"verdict", "error", "exit_code"}, data
    assert data["verdict"] == "ERROR"
    assert data["exit_code"] == code
    assert isinstance(data["error"], str)
    assert data["error"]
    # The same message as on standard error, which for a bad argument also holds
    # the usage line.
    assert data["error"] in err, (data["error"], err)


def test_errors_with_json(tmp_path: Path, repo: Repo) -> None:
    # Line 1 of a.py is `def f(x):`, which holds no condition (section 8).
    repo.commit({"a.py": module(f="x > 18")})
    where = ["--repo", str(repo.path)]
    errors = [
        (["check", "x <", "x"], 64),
        (["check", "x", "y", "--budget", "abc"], 64),
        (["check", "x > 18", "x >= 18", "--emit-test", "missing/out.py"], 73),
        (["diff", "a..b..c", *where], 64),
        (["diff", "HEAD", "--repo", str(tmp_path / "missing")], 66),
        (["blame", "a.py:1", "--case", "x=1", *where], 64),
        (["blame", "a.py:2", "--case", "x=1", *where, "--rev", "nosuchrev"], 66),
    ]
    for args, code in errors:
        plain = run_cli(*args, cwd=tmp_path)
        as_json = run_cli(*args, "--json", cwd=tmp_path)
        assert (plain.code, as_json.code) == (code, code), (args, as_json.text)
        # The message on standard error doesn't change.
        assert as_json.err == plain.err, args
        assert_error_object(as_json.out, as_json.err, code)


def test_internal_error_with_json(
    repo: Repo, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Exit 70 can't be caused from outside, so check is replaced, as in row 56.
    from flipline import cli, compare

    def broken(*args: object, **kwargs: object) -> None:
        raise ZeroDivisionError("broken on purpose")

    repo.commit({"a.py": module(f="x > 18")})
    repo.commit({"a.py": module(f="x >= 18")})
    monkeypatch.setattr(compare, "check", broken)
    for command in (["check", "x", "y"], ["diff", "HEAD", "--repo", str(repo.path)]):
        assert cli.main(command) == 70
        plain = capsys.readouterr()
        assert cli.main([*command, "--json"]) == 70
        as_json = capsys.readouterr()
        assert as_json.err == plain.err, command
        assert_error_object(as_json.out, as_json.err, 70)
