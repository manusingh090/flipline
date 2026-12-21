"""`--verify` when the replay cannot run at all (SPEC.md 5.8)."""

import subprocess

import pytest

from flipline import verify
from flipline.compare import check


def test_a_python_that_cannot_start_verifies_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    witness = check("x > 18", "x >= 18").witness
    assert witness is not None

    def refuse(*args: object, **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        raise FileNotFoundError(2, "No such file or directory")

    monkeypatch.setattr(subprocess, "run", refuse)
    found = verify.verify_witness("x > 18", "x >= 18", witness)
    assert not found.ok
    assert found.detail == "cannot start Python: No such file or directory"
