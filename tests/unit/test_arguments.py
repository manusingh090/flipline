from pathlib import Path

import pytest

from flipline import blame, cli, compare, diff
from flipline.case import parse_case
from flipline.history import Commit
from flipline.verdicts import Verdict


def test_help_lists_every_command(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--help"]) == 0
    out = capsys.readouterr().out
    for command in ("check", "diff", "blame"):
        assert f"\n    {command} " in out


@pytest.mark.parametrize("command", ["check", "diff", "blame"])
def test_command_help(command: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main([command, "--help"]) == 0
    assert capsys.readouterr().out.startswith(f"usage: flipline {command} ")


def test_blame_help_and_error_say_how_to_give_an_attribute(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["blame", "--help"]) == 0
    assert "N(age=18) is an object with that attribute" in capsys.readouterr().out
    assert cli.main(["blame", "app.py:1", "--case", "user.age=18"]) == 64
    assert "write user=N(age=...)" in capsys.readouterr().err


def _same(old: str, new: str, budget: int, max_witnesses: int) -> Verdict:
    return Verdict("SAME", None, (), None, cases_checked=budget * max_witnesses)


@pytest.mark.parametrize(
    ("argv", "cases"),
    [
        (["check", "x", "y"], 200_000),
        (["check", "x", "y", "--debug"], 200_000),
        (["check", "x", "y", "--budget", "1", "--witnesses", "20"], 20),
        (["check", "-5 < x", "x > -5"], 200_000),
        (["check", "x", "y", "--emit-test", "never-written.py"], 200_000),
    ],
)
def test_check_arguments(
    argv: list[str],
    cases: int,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(compare, "check", _same)
    assert cli.main(argv) == 0
    assert capsys.readouterr().out == f"SAME\n  checked {cases} cases\n"


@pytest.mark.parametrize(
    ("argv", "passed"),
    [
        (["blame", "a.py:1", "--case", "x=1"], (".", "a.py:1", "x=1", "HEAD")),
        (
            [
                "blame",
                "a.py:1",
                "--case",
                "x=1",
                "--repo",
                "r",
                "--rev",
                "v1",
                "--json",
            ],
            ("r", "a.py:1", "x=1", "v1"),
        ),
    ],
)
def test_blame_arguments(
    argv: list[str], passed: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = []

    def truncated(*args: str) -> blame.Blame:
        seen.append(args)
        return blame.Blame("a.py", 1, parse_case("x=1"), blame.Stop("UNKNOWN", "cut"))

    monkeypatch.setattr(blame, "blame", truncated)
    assert cli.main(argv) == 3
    assert seen == [passed]


@pytest.mark.parametrize(
    ("argv", "passed"),
    [
        (["diff", "767e6b994"], (".", "767e6b994")),
        (
            ["diff", "main..feature", "--repo", "celery", "--json", "--debug"],
            ("celery", "main..feature"),
        ),
    ],
)
def test_diff_arguments(
    argv: list[str], passed: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = []

    def nothing_changed(*args: str) -> diff.Diff:
        seen.append(args)
        return diff.Diff(Commit("f" * 40, "f" * 9, "2024-01-01"), [])

    monkeypatch.setattr(diff, "diff", nothing_changed)
    assert cli.main(argv) == 0
    assert seen == [passed]


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["frobnicate"],
        ["check", "x"],
        ["check", "x", "y", "z"],
        ["check", "x", "y", "--budget", "0"],
        ["check", "x", "y", "--budget", "-5"],
        ["check", "x", "y", "--budget", "abc"],
        ["check", "x", "y", "--witnesses", "0"],
        ["check", "x", "y", "--witnesses", "21"],
        ["check", "x", "y", "--witnesses", "abc"],
        ["check", "x", "y", "--budg", "5"],
        ["diff"],
        ["diff", "a", "b"],
        ["blame", "--case", "x=1"],
        ["blame", "a.py:1"],
        # NOTES.md: option names can't be shortened.
        ["--vers"],
        ["diff", "HEAD", "--rep", "."],
        ["blame", "a.py:1", "--cas", "x=1"],
    ],
)
def test_bad_usage(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(argv) == 64
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("usage: flipline")
    assert "\nerror: " in captured.err


def _crash(*args: object) -> Verdict:
    raise RuntimeError("a bug")


def test_internal_error_hides_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(compare, "check", _crash)
    assert cli.main(["check", "x", "y"]) == 70
    assert capsys.readouterr().err == "error: internal error, please report\n"


def test_internal_error_while_reading_arguments_hides_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # SPEC.md: a traceback only with --debug, which is not read yet here.
    monkeypatch.setattr(cli, "_build_parser", _crash)
    assert cli.main(["check", "x", "y"]) == 70
    assert capsys.readouterr().err == "error: internal error, please report\n"


def _interrupt(*args: object) -> Verdict:
    raise KeyboardInterrupt


def test_ctrl_c_exits_quietly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(compare, "check", _interrupt)
    assert cli.main(["check", "x", "y"]) == 130
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""


def test_internal_error_with_debug_shows_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(compare, "check", _crash)
    assert cli.main(["check", "x", "y", "--debug"]) == 70
    err = capsys.readouterr().err
    assert "Traceback" in err
    assert "RuntimeError: a bug" in err
    assert err.endswith("error: internal error, please report\n")


def test_an_empty_path_for_the_emitted_test(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["check", "x > 1", "x >= 1", "--emit-test", ""]) == 64
    assert "--emit-test needs the path of a new file" in capsys.readouterr().err


@pytest.mark.parametrize("line", ["²", "٣", "0", "-1", "9" * 5000])
def test_line_numbers_that_are_not_plain_digits(
    line: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["blame", f"a.py:{line}", "--case", "x=1", "--repo", str(tmp_path)]
    assert cli.main(argv) == 64
    assert "expected FILE:LINE" in capsys.readouterr().err


def test_a_test_file_that_cannot_be_written_exits_73(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    target = tmp_path / "missing" / "test_x.py"
    argv = ["check", "x > 18", "x >= 18", "--emit-test", str(target)]
    assert cli.main(argv) == 73
    err = capsys.readouterr().err
    assert err.startswith(f"error: cannot write {target}: ")


def test_json_before_the_command_gives_a_json_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Without arguments main reads sys.argv, whose first item is the program.
    monkeypatch.setattr("sys.argv", ["flipline", "--json", "nonsense"])
    assert cli.main() == 64
    assert '"verdict": "ERROR"' in capsys.readouterr().out


def test_json_is_indented_by_two_spaces(capsys: pytest.CaptureFixture[str]) -> None:
    from flipline.cli import print_json

    print_json({"verdict": "SAME", "notes": []})
    assert capsys.readouterr().out == '{\n  "verdict": "SAME",\n  "notes": []\n}\n'
