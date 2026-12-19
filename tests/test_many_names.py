"""A witness with more than 12 names (SPEC.md section 6.2).

The text output shows the names whose value isn't the most common one, and puts the
others together, at most 12 names in all. The replay, the emitted test and `--json`
always hold every name.
"""

import re
from pathlib import Path

from support import check, outcome, run_cli, run_emitted_test

NAME = re.compile(r"\b([a-z]\d+)=")


def shown_names(out: str) -> list[str]:
    """The names the text output gives a value, leaving out the replay."""
    return [
        name
        for line in out.splitlines()
        if not line.lstrip().startswith("replay:")
        for name in NAME.findall(line)
    ]


V = [f"v{i}" for i in range(300)]
OLD, NEW = " or ".join(V), " or ".join(V[1:])


def test_most_common_value_is_put_together(tmp_path: Path) -> None:
    # Each name is used only for truth, so it is True or False (4.3): 2**300 cases.
    # Over the budget the first 20,000 in the order of 6.1 are tried (5.3), and they
    # hold every case with a single True. The pair disagrees only at v0 alone True.
    # `check` runs the replay, and it can only print False for the new condition if
    # it assigns all of v1 to v299; without one of them, Python raises NameError.
    result = check(
        OLD,
        NEW,
        cwd=tmp_path,
        verdict="DIFFERENT",
        witness={"v0": True, **dict.fromkeys(V[1:], False)},
    )
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "True",
        "False",
    )
    assert "v0=True" in result.text.out
    assert "and 299 more names are False" in result.text.out
    shown = shown_names(result.text.out)
    assert "v0" in shown
    assert len(shown) <= 12


def test_emitted_test_holds_every_name(tmp_path: Path) -> None:
    # The emitted test asserts False for the new condition, which raises NameError
    # unless all of v1 to v299 are set.
    emitted = tmp_path / "out.py"
    assert run_cli("check", OLD, NEW, "--emit-test", "out.py", cwd=tmp_path).code == 1
    done = run_emitted_test(emitted)
    assert done.returncode == 0, done.stdout
    assert "1 passed" in done.stdout


A = [f"a{i}" for i in range(13)]
B = [f"b{i}" for i in range(14)]


def test_at_most_12_names_are_shown(tmp_path: Path) -> None:
    # The a names are used only for truth: True and False (4.3), False the simplest.
    # The b names are used only in len(): texts, None and 1 (4.5, 4.9), and 1 is the
    # only int, so the simplest (6.1). The simplest case of all is a's False and b's
    # 1, and there `len(b0)` raises where the new condition is False. So 13 names
    # (False) differ from the most common value (1, 14 names).
    old = " or ".join(A + [f"len({b}) > 0" for b in B])
    new = " or ".join(A)
    result = check(
        old,
        new,
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={**dict.fromkeys(A, False), **dict.fromkeys(B, 1)},
    )
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "TypeError",
        "False",
    )
    shown = shown_names(result.text.out)
    assert 0 < len(shown) <= 12, result.text.out
    assert set(shown) <= set(A), result.text.out
