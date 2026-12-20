"""Helpers shared by the matrix and CLI tests.

Only `run_cli` imports flipline, and only when it runs a command in this process.
"""

import contextlib
import io
import json
import math
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

EXIT_CODES = {
    "SAME": 0,
    "DIFFERENT": 1,
    "MAYBE": 2,
    "UNKNOWN": 3,
    "UNSUPPORTED": 4,
}

JSON_KEYS = [
    "verdict",
    "label",
    "witness",
    "old",
    "new",
    "assumptions",
    "reason",
    "replay",
    "cases_checked",
    "notes",
    "witnesses",
]

WITNESS_KEYS = ["label", "witness", "old", "new", "replay"]

# SPEC 5.4: the note of a SAME verdict for a pair that orders a name against a number.
NUMBER_NOTE = (
    "holds for int, float and bool, not checked for complex, Decimal or Fraction"
)

# SPEC 5.4: the note of a SAME verdict that one of Flipline's five stand-in objects,
# with their own == or truth value, would make the two conditions answer apart.
ODD_NOTE = (
    "holds for built-in values, not for objects with their own == or truth value,"
    " such as NumPy arrays"
)

# SPEC 5.4: a DIFFERENT found by trying real values before MAYBE says so, in the words
# of matrix rows 18, 28, 30 and 94.
TRIED_NOTE = "found by trying values"

# A command line cannot carry a null byte, nor 1,000,000 characters on Windows or
# Linux, so such arguments reach cli.main through stdin instead.
STDIN_DRIVER = (
    "import json, sys\n"
    "from flipline.cli import main\n"
    "sys.exit(main(json.loads(sys.stdin.buffer.read())))\n"
)


def base_env(cwd: Path) -> dict[str, str]:
    """The environment without any Git settings of the machine running the tests."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.pop("FLIPLINE_GIT_TIMEOUT", None)
    env["GIT_CONFIG_GLOBAL"] = os.devnull
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_CEILING_DIRECTORIES"] = str(cwd.parent)
    env["PYTHONIOENCODING"] = "utf-8"
    return env


@dataclass(frozen=True)
class Result:
    code: int
    raw_out: bytes
    raw_err: bytes

    @property
    def out(self) -> str:
        return self.raw_out.decode("utf-8").replace("\r\n", "\n")

    @property
    def err(self) -> str:
        return self.raw_err.decode("utf-8").replace("\r\n", "\n")

    @property
    def text(self) -> str:
        return self.out + self.err

    @property
    def first_line(self) -> str:
        return self.out.partition("\n")[0]

    @property
    def json(self) -> Any:
        return json.loads(self.out)


def run_cli(
    *args: str,
    cwd: Path,
    env: Mapping[str, str] | None = None,
    via_stdin: bool = False,
    new_process: bool = False,
) -> Result:
    """Run the command line, in this process unless the process itself is tested.

    A new Python process costs about 350 ms on Windows, against a few ms for `check`
    itself. Settings that change Python itself (`PYTHONHASHSEED` and the like) only
    work in a new process, so they always get one.
    """
    changes_python = any(key.upper().startswith("PYTHON") for key in env or {})
    if new_process or changes_python:
        result = run_process(args, cwd, env, via_stdin)
    else:
        result = run_here(args, cwd, env)
    if "--debug" not in args:
        assert "Traceback" not in result.text
    return result


def run_process(
    args: Sequence[str], cwd: Path, env: Mapping[str, str] | None, via_stdin: bool
) -> Result:
    command = [sys.executable, "-m", "flipline", *args]
    stdin = b""
    if via_stdin:
        command = [sys.executable, "-c", STDIN_DRIVER]
        stdin = json.dumps(list(args)).encode()
    done = subprocess.run(
        command,
        check=False,
        input=stdin,
        capture_output=True,
        cwd=cwd,
        env={**base_env(cwd), **(env or {})},
        timeout=60,
    )
    return Result(done.returncode, done.stdout, done.stderr)


def run_here(args: Sequence[str], cwd: Path, env: Mapping[str, str] | None) -> Result:
    """`cli.main` with the folder, environment, arguments and streams of a new process.

    Flipline reads its environment, including PATH for Git, at each call, so the
    environment is swapped for the call and put back afterwards, even on an error.
    An argument may be of any length here, so `via_stdin` needs nothing more.
    """
    import flipline
    from flipline.cli import main

    wanted = {**base_env(cwd), **(env or {})}
    out, err = io.StringIO(), io.StringIO()
    with pytest.MonkeyPatch.context() as patch:
        for key in list(os.environ):
            if key not in wanted:
                patch.delenv(key)
        for key, value in wanted.items():
            patch.setenv(key, value)
        # What `python -m flipline` gives argparse for the program's name.
        entry = str(Path(flipline.__file__).with_name("__main__.py"))
        patch.setattr(sys, "argv", [entry, *args])
        patch.setattr(sys, "stdin", io.StringIO())
        with (
            contextlib.chdir(cwd),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            try:
                code = main(list(args))
            except SystemExit as stop:
                code = exit_code(stop, err)
    # A real process writes with errors="backslashreplace" (cli.main sets it).
    return Result(
        code,
        out.getvalue().encode("utf-8", "backslashreplace"),
        err.getvalue().encode("utf-8", "backslashreplace"),
    )


def exit_code(stop: SystemExit, err: io.StringIO) -> int:
    """The exit code Python gives a process that ends with this SystemExit."""
    if stop.code is None:
        return 0
    if isinstance(stop.code, int):
        return stop.code
    print(stop.code, file=err)
    return 1


def run_emitted_test(path: Path) -> subprocess.CompletedProcess[str]:
    """Run a file written by `--emit-test` with pytest, as SPEC 5.7 requires."""
    # Importing flipline fails here, as it would on a machine without it.
    blocker = "import sys\n\nsys.modules['flipline'] = None\n"
    (path.parent / "conftest.py").write_text(blocker, encoding="utf-8")
    env = base_env(path.parent)
    env.pop("PYTEST_ADDOPTS", None)
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", str(path)],
        check=False,
        capture_output=True,
        text=True,
        cwd=path.parent,
        env=env,
        timeout=60,
    )


def run_twice(*args: str, cwd: Path) -> Result:
    """Run a command under two hash seeds, so an unsorted set or dict shows up.

    A hash seed only takes effect in a new process.
    """
    first = run_cli(*args, cwd=cwd, env={"PYTHONHASHSEED": "1"}, new_process=True)
    second = run_cli(*args, cwd=cwd, env={"PYTHONHASHSEED": "2"}, new_process=True)
    assert first == second
    assert first.out.strip()
    return first


# --- values and outcomes ----------------------------------------------------------


class F(SimpleNamespace):
    """An object with attributes that counts as false, as `F(...)` in a replay."""

    def __bool__(self) -> bool:
        return False


# SPEC 6.3 spells the definition out; a replay has it only when a witness needs it.
FALSE_OBJECT = 'F = type("F", (N,), {"__bool__": lambda s: False})'


def value_of(replay_text: str) -> object:
    return eval(replay_text, {"N": SimpleNamespace, "F": F, "float": float})


def canonical(value: object) -> object:
    """Comparable form that keeps 1, 1.0 and True apart and makes NaN equal itself."""
    if isinstance(value, SimpleNamespace):
        kind = "F" if isinstance(value, F) else "N"
        return (kind, sorted((k, canonical(v)) for k, v in vars(value).items()))
    if isinstance(value, dict):
        return ("dict", sorted((repr(k), canonical(v)) for k, v in value.items()))
    return (type(value).__name__, repr(value))


def same_value(replay_text: str, expected: object) -> bool:
    return canonical(value_of(replay_text)) == canonical(expected)


def contains(value: object, wanted: Callable[[object], bool]) -> bool:
    if isinstance(value, SimpleNamespace):
        return any(contains(v, wanted) for v in vars(value).values())
    if isinstance(value, dict):
        return any(contains(v, wanted) for v in value.values())
    return wanted(value)


def has_false_object(value: object) -> bool:
    if isinstance(value, F):
        return True
    if isinstance(value, SimpleNamespace):
        return any(has_false_object(v) for v in vars(value).values())
    if isinstance(value, dict):
        return any(has_false_object(v) for v in value.values())
    return False


def is_nan(value: object) -> bool:
    return isinstance(value, float) and math.isnan(value)


def is_fraction(value: object) -> bool:
    return isinstance(value, float) and math.isfinite(value) and not value.is_integer()


def outcome(reported: object) -> str:
    """`True`, `False` or the exception type name, however the outcome is written."""
    text = str(reported)
    error = re.search(r"\b\w*(?:Error|Exception)\b(?=\)?$)", text)
    if error:
        return error.group()
    assert text in ("True", "False"), f"not an outcome: {text!r}"
    return text


def python_outcome(condition: str, names: Mapping[str, str]) -> str:
    """What real Python gives for a condition, with each name set from replay text."""
    scope = {name: value_of(text) for name, text in names.items()}
    try:
        return str(bool(eval(condition, {}, scope)))
    except Exception as error:  # noqa: BLE001 - any error is a valid outcome
        return type(error).__name__


# --- replay -----------------------------------------------------------------------


# SPEC 6.3 always spells the command `python3`, so the output is the same everywhere.
REPLAY_PREFIX = "python3 -c "


def json_program(replay: str) -> str:
    """SPEC 6.4 leaves open whether `replay` holds the whole command or the program."""
    return replay_program(replay) if replay.startswith(REPLAY_PREFIX) else replay


def replay_program(command: str) -> str:
    """The program inside `python3 -c '<program>'`, which may span several lines."""
    assert command.startswith(REPLAY_PREFIX), command
    lexer = shlex.shlex(command[len(REPLAY_PREFIX) :], posix=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    program = lexer.get_token()
    assert program
    return program


def printed_replays(out: str) -> list[str]:
    return [
        replay_program(out[found.end() :])
        for found in re.finditer(r"^ *replay: (?=python3 -c )", out, re.MULTILINE)
    ]


def run_replay(program: str, cwd: Path) -> tuple[str, str]:
    # The current interpreter, not `python3`: on Windows that name can be a stub.
    done = subprocess.run(
        [sys.executable, "-I", "-c", program],
        check=False,
        capture_output=True,
        cwd=cwd,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr.decode()
    lines = done.stdout.decode("utf-8").splitlines()
    assert len(lines) == 2, lines
    return outcome(lines[0]), outcome(lines[1])


# --- check ------------------------------------------------------------------------


@dataclass(frozen=True)
class Checked:
    """One `check`, run once for text and once for JSON, with both in agreement."""

    text: Result
    data: dict[str, Any]

    @property
    def witness(self) -> dict[str, object]:
        return {name: value_of(text) for name, text in self.data["witness"].items()}


def check(
    old: str,
    new: str,
    *options: str,
    cwd: Path,
    verdict: str,
    label: str | None = None,
    witness: Mapping[str, object] | None = None,
    via_stdin: bool = False,
) -> Checked:
    """Run `check` and compare it with what the specification says about the pair."""
    text = run_cli("check", old, new, *options, cwd=cwd, via_stdin=via_stdin)
    as_json = run_cli(
        "check", old, new, *options, "--json", cwd=cwd, via_stdin=via_stdin
    )
    assert text.code == EXIT_CODES[verdict], text.text
    assert as_json.code == EXIT_CODES[verdict], as_json.text
    assert re.match(rf"{verdict}\b", text.first_line), text.first_line

    data = as_json.json
    assert list(data) == JSON_KEYS
    assert data["verdict"] == verdict
    if verdict == "SAME":
        count = data["cases_checked"]
        noun = "case" if count == 1 else "cases"
        assert re.search(rf"\bchecked {count} {noun}\b", text.out), text.out
    if verdict == "DIFFERENT":
        assert text.first_line.startswith(f"DIFFERENT ({data['label']})")
        check_witnesses(old, new, text, data, cwd)
    if label is not None:
        assert data["label"] == label
    if witness is not None:
        assert set(data["witness"]) == set(witness)
        for name, expected in witness.items():
            assert same_value(data["witness"][name], expected), data["witness"]
    return Checked(text, data)


def check_witnesses(
    old: str, new: str, text: Result, data: dict[str, Any], cwd: Path
) -> None:
    """Every shown witness must replay, and must be true in real Python."""
    shown: Sequence[dict[str, Any]] = data["witnesses"]
    assert shown
    assert {key: data[key] for key in WITNESS_KEYS} == shown[0]
    printed = printed_replays(text.out)
    assert len(printed) == len(shown)
    for item, program in zip(shown, printed, strict=True):
        assert list(item) == WITNESS_KEYS
        reported = outcome(item["old"]), outcome(item["new"])
        assert reported[0] != reported[1]
        assert json_program(item["replay"]) == program
        values = [value_of(text) for text in item["witness"].values()]
        needs_f = any(has_false_object(value) for value in values)
        assert ("F = type(" in program) == needs_f, program
        assert (FALSE_OBJECT in program) == needs_f, program
        assert run_replay(program, cwd) == reported
        assert python_outcome(old, item["witness"]) == reported[0]
        assert python_outcome(new, item["witness"]) == reported[1]


def assert_found_by_trying(result: Checked) -> None:
    """SPEC 5.4: a DIFFERENT found by trying real values before MAYBE.

    `check()` has already replayed every witness and run it in plain Python. Here
    both sides must also answer True or False, since 5.4 counts no error, the note
    must say how the input was found, and no assumption is left, because the input
    was evaluated for real (4.8 prints an assumption only where a verdict rests on it).
    """
    assert result.data["verdict"] == "DIFFERENT"
    assert TRIED_NOTE in result.data["notes"], result.data["notes"]
    assert f"  note: {TRIED_NOTE}" in result.text.out.splitlines(), result.text.out
    assert result.data["assumptions"] == []
    assert "assumes" not in result.text.out
    for item in result.data["witnesses"]:
        assert {outcome(item["old"]), outcome(item["new"])} == {"True", "False"}, item
