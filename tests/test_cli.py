"""Exit codes, error handling, JSON shape and repeatability of the three commands."""

import re
from pathlib import Path

import pytest
from git_support import (
    Repo,
)
from support import (
    EXIT_CODES,
    JSON_KEYS,
    WITNESS_KEYS,
    Result,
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
    for options in ([], ["--json"]):
        result = run_cli("check", *PAIRS[verdict], *options, cwd=tmp_path)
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
    import flipline.cli
    import flipline.compare

    def broken(*args: object, **kwargs: object) -> None:
        raise ZeroDivisionError("broken on purpose")

    monkeypatch.setattr(flipline.compare, "check", broken)
    for options in ([], ["--json"]):
        assert flipline.cli.main(["check", "x", "y", *options]) == 70
        printed = "".join(capsys.readouterr())
        assert "internal error, please report" in printed
        assert "Traceback" not in printed


def test_interrupt_exits_130(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Ctrl-C reaches Python as KeyboardInterrupt. Raising it here tests the handling
    # on every platform without racing a real signal against a short run.
    import flipline.cli
    import flipline.compare

    def interrupted(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(flipline.compare, "check", interrupted)
    assert flipline.cli.main(["check", "x", "y"]) == 130
    assert "".join(capsys.readouterr()) == ""


# --- check: output (6.2, 6.4) -----------------------------------------------------


def test_check_text_example(tmp_path: Path) -> None:
    old, new = "not (age < 18 or banned)", "age > 18 and not banned"
    result = run_cli("check", old, new, cwd=tmp_path)
    assert result.code == 1
    lines = result.out.splitlines()
    assert lines[0].startswith("DIFFERENT (")
    assert lines[1:4] == ["  age=18, banned=False", "  old: True", "  new: False"]
    assert lines[4].startswith("  replay: python -c '")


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


@pytest.mark.parametrize("condition", HOSTILE, ids=range(len(HOSTILE)))
def test_hostile_condition_never_crashes(tmp_path: Path, condition: str) -> None:
    # run_cli also fails on any "Traceback" when --debug is absent.
    for pair in ((condition, "x"), ("x", condition)):
        result = run_cli("check", *pair, cwd=tmp_path, via_stdin=True)
        assert result.code in (0, 1, 2, 3, 4, 64), result.text


@pytest.mark.parametrize("options", [[], ["--json"]], ids=["text", "json"])
@pytest.mark.parametrize(
    "pair",
    [
        *PAIRS.values(),
        ("x in {3, 1, 2} and a.p and a.q", "a.q and a.p and x in {1, 2, 3}"),
        ("f(x) and g(y) and a < b", "g(y) and h(z)"),
    ],
    ids=[*PAIRS, "sets_and_attributes", "several_calls"],
)
def test_check_is_repeatable(
    tmp_path: Path, pair: tuple[str, str], options: list[str]
) -> None:
    run_twice("check", *pair, "--witnesses", "20", *options, cwd=tmp_path)
