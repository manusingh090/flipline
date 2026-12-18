import argparse

import pytest

from flipline import cli


def test_help_lists_check(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--help"]) == 0
    assert "check" in capsys.readouterr().out


@pytest.mark.parametrize(
    "argv",
    [
        ["check", "x", "y"],
        ["check", "x", "y", "--json", "--debug"],
        ["check", "x", "y", "--budget", "1", "--witnesses", "20"],
        ["check", "x", "y", "--emit-test", "out.py"],
        ["check", "-5 < x", "x > -5"],
    ],
)
def test_accepted_arguments(
    argv: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(argv) == 70
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "not implemented\n"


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
    ],
)
def test_bad_usage(argv: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(argv) == 64
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("usage: flipline")
    assert "\nerror: " in captured.err


def _crash(args: argparse.Namespace) -> int:
    raise RuntimeError("a bug")


def test_internal_error_hides_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "_not_implemented", _crash)
    assert cli.main(["check", "x", "y"]) == 70
    assert capsys.readouterr().err == "error: internal error, please report\n"


def test_internal_error_with_debug_shows_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli, "_not_implemented", _crash)
    assert cli.main(["check", "x", "y", "--debug"]) == 70
    err = capsys.readouterr().err
    assert "Traceback" in err
    assert "RuntimeError: a bug" in err
    assert err.endswith("error: internal error, please report\n")
