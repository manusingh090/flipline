import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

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
