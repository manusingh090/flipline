import json
import os
import re
import subprocess
import sys
import sysconfig
import tomllib
from pathlib import Path

import pytest

from flipline import __main__

SCRIPT = Path(sysconfig.get_path("scripts")) / "flipline"
ROOT = Path(__file__).resolve().parent.parent.parent


@pytest.mark.parametrize(
    "command", [[sys.executable, "-m", "flipline"], [str(SCRIPT)]], ids=["-m", "script"]
)
def test_exit_codes_reach_the_shell(command: list[str]) -> None:
    for arguments, code in ((["--help"], 0), (["frobnicate"], 64)):
        result = subprocess.run(
            [*command, *arguments], capture_output=True, text=True, check=False
        )
        assert result.returncode == code
        assert "usage: flipline" in result.stdout + result.stderr
        assert "Traceback" not in result.stderr


def test_json_is_valid_whatever_the_encoding_of_the_pipe() -> None:
    old = "x == '\U0001f600é'"
    result = subprocess.run(
        [sys.executable, "-m", "flipline", "check", old, "x", "--json"],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        check=False,
    )
    assert result.returncode == 1
    replay = json.loads(result.stdout.decode("ascii"))["replay"]
    assert "\U0001f600é" in replay


@pytest.mark.parametrize("length", [1, 4_000], ids=["short", "long"])
def test_a_reader_that_stops_early_is_no_error(length: int) -> None:
    command = ["check", f"x > 1 and '{'a' * length}' == y", "x >= 1", "--json"]
    process = subprocess.Popen(
        [sys.executable, "-m", "flipline", *command],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert process.stdout is not None and process.stderr is not None
    process.stdout.close()
    errors = process.stderr.read()
    process.stderr.close()
    assert (process.wait(), errors) == (1, b"")


def test_ctrl_c_while_the_modules_load(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class Interrupted:
        def find_spec(self, name: str, *_: object) -> None:
            if name == "flipline.cli":
                raise KeyboardInterrupt

    monkeypatch.delitem(sys.modules, "flipline.cli", raising=False)
    monkeypatch.setattr(sys, "meta_path", [Interrupted(), *sys.meta_path])
    assert __main__.main() == 130
    assert capsys.readouterr() == ("", "")


def test_version_is_printed_and_ends_with_0(capsys: pytest.CaptureFixture[str]) -> None:
    from flipline import __version__
    from flipline.cli import main

    assert main(["--version"]) == 0
    assert capsys.readouterr().out == f"flipline {__version__}\n"
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)


def test_version_from_a_plain_checkout(tmp_path: Path) -> None:
    # -S leaves out site-packages, where an installed copy and its metadata live.
    from flipline import __version__

    result = subprocess.run(
        [sys.executable, "-S", "-m", "flipline", "--version"],
        capture_output=True,
        text=True,
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        check=False,
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        f"flipline {__version__}\n",
        "",
    )


def test_pyproject_reads_the_version_from_the_package() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "version" not in project["project"]
    assert project["project"]["dynamic"] == ["version"]
    dynamic = project["tool"]["setuptools"]["dynamic"]
    assert dynamic["version"] == {"attr": "flipline.__version__"}
