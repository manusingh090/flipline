import json
import os
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

from flipline import __main__

SCRIPT = Path(sysconfig.get_path("scripts")) / "flipline"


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
