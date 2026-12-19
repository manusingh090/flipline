"""`--verify`: check each shown witness in a separate, plain Python (SPEC.md 5.8)."""

import subprocess
import sys
from dataclasses import dataclass
from typing import Final

from flipline.verdicts import Verdict, Witness
from flipline.witness import outcome_text, replay_program

# Only a Python that never finishes should reach this, not a slow, busy computer.
TIMEOUT: Final = 20.0


@dataclass(frozen=True)
class Verification:
    """Whether plain Python confirmed a witness, and if not, what went wrong."""

    ok: bool
    detail: str
    returncode: int | None


def verify(verdict: Verdict, old: str, new: str) -> tuple[Verification, ...]:
    """Check every shown witness of a `DIFFERENT` verdict; others have no replay."""
    if verdict.kind != "DIFFERENT":
        return ()
    return tuple(verify_witness(old, new, witness) for witness in verdict.witnesses)


def verify_witness(
    old: str, new: str, witness: Witness, timeout: float = TIMEOUT
) -> Verification:
    """Run the replay program of a witness and compare what it prints."""
    program = replay_program(old, new, witness.values)
    try:
        # -I ignores the current folder, PYTHON* variables and the user's packages,
        # so nothing of the analysed project can load. The program goes in through
        # stdin, because a long one is over the limit for a command line on Windows.
        done = subprocess.run(
            [sys.executable, "-I", "-X", "utf8", "-"],
            input=program.encode("utf-8"),
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return Verification(False, f"no answer after {timeout:g} s", None)
    except OSError as error:
        return Verification(False, f"cannot start Python: {error.strerror}", None)
    if done.returncode != 0:
        error_lines = done.stderr.decode("utf-8", "replace").split("\n")
        last = next((line.strip() for line in error_lines[::-1] if line.strip()), "")
        return Verification(False, f"Python failed: {last}", done.returncode)
    printed = done.stdout.decode("utf-8", "replace").split()
    found = " and ".join(printed)
    expected = [outcome_text(witness.old), outcome_text(witness.new)]
    if printed != expected:
        detail = f"Python gives {found}, not {' and '.join(expected)}"
        return Verification(False, detail, done.returncode)
    if printed[0] == printed[1]:
        return Verification(False, f"both give {printed[0]}", done.returncode)
    return Verification(True, f"Python gives {found}", done.returncode)
