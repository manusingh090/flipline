"""Command line: argument parsing and the one place errors become exit codes."""

import argparse
import contextlib
import errno
import io
import json
import os
import sys
import traceback
from pathlib import Path
from typing import NoReturn

from flipline import __version__, blame, compare, diff
from flipline.emit import regression_tests
from flipline.errors import (
    EXIT_INTERNAL,
    EXIT_INTERRUPTED,
    VERDICT_EXIT_CODES,
    InputError,
    OutputError,
    error_message,
    exit_code,
)
from flipline.report import verdict_json, verdict_lines
from flipline.verdicts import Verdict
from flipline.verify import verify

DEFAULT_BUDGET = 200_000
MAX_WITNESSES = 20


class _Parser(argparse.ArgumentParser):
    # argparse exits with 2 on bad usage, which would read as a MAYBE verdict.
    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        raise InputError(message)


def _whole_number(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number: {text!r}") from None


def _budget(text: str) -> int:
    number = _whole_number(text)
    if number < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return number


def _witness_count(text: str) -> int:
    number = _whole_number(text)
    if not 1 <= number <= MAX_WITNESSES:
        raise argparse.ArgumentTypeError(f"must be from 1 to {MAX_WITNESSES}")
    return number


def _run_check(args: argparse.Namespace) -> int:
    if args.emit_test == "":
        raise InputError("--emit-test needs the path of a new file")
    emit_to = Path(args.emit_test) if args.emit_test else None
    if emit_to is not None and emit_to.exists():
        raise InputError(f"{emit_to} already exists")
    # Looked up on the module at each call, so tests can replace it.
    verdict = compare.check(args.old, args.new, args.budget, args.witnesses)
    checks = verify(verdict, args.old, args.new) if args.verify else None
    # A wrong witness is a bug, and no test is written for it.
    verified = all(check.ok for check in checks or ())
    # Written before anything is printed: with --json, a file that can't be
    # written leaves one JSON object on stdout, the error (SPEC.md 6.4).
    emitted = None
    if emit_to is not None and verified:
        emitted = _emit(emit_to, verdict, args.old, args.new)
    if args.json:
        print_json(verdict_json(verdict, args.old, args.new, checks))
    else:
        print_text("\n".join(verdict_lines(verdict, args.old, args.new, checks)))
    if not verified:
        return EXIT_INTERNAL
    if emitted is not None:
        print(emitted, file=sys.stderr)
    return VERDICT_EXIT_CODES[verdict.kind]


def _emit(path: Path, verdict: Verdict, old: str, new: str) -> str:
    """Write the test file and return the line that says so."""
    if verdict.kind != "DIFFERENT":
        return f"no test written: the verdict is {verdict.kind}"
    content = regression_tests(old, new, verdict.witnesses)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as file:
            file.write(content)
    except FileExistsError:
        raise InputError(f"{path} already exists") from None
    except OSError as error:
        raise OutputError(f"cannot write {path}: {error.strerror}") from None
    count = len(verdict.witnesses)
    return f"wrote {count} test{'s' * (count > 1)} to {path}"


def _run_diff(args: argparse.Namespace) -> int:
    if args.json and args.format == "github":
        raise InputError("--format github can't be combined with --json")
    result = diff.diff(args.repo, args.revisions)
    if args.verify:
        result = diff.verified(result)
    if args.json:
        print_json(diff.diff_json(result))
    elif args.format == "github":
        lines = diff.github_lines(result)
        if lines:
            print_text("\n".join(lines))
    else:
        print_text("\n".join(diff.diff_lines(result)))
    return result.exit_code


def _run_blame(args: argparse.Namespace) -> int:
    result = blame.blame(args.repo, args.location, args.case, args.rev)
    if args.json:
        print_json(blame.blame_json(result))
    else:
        print_text("\n".join(blame.blame_lines(result)))
    return result.exit_code


def print_json(data: object) -> None:
    """Print JSON the same way for every command."""
    # Plain ASCII is valid JSON whatever the encoding of the console or pipe.
    print_text(json.dumps(data, indent=2))


def print_text(text: str) -> None:
    """Print to stdout; a reader that has seen enough, like `head`, is no error."""
    try:
        print(text, flush=True)
    except OSError as error:
        # Python would try again to write the rest when it exits, and fail.
        with open(os.devnull, "wb") as nowhere:
            os.dup2(nowhere.fileno(), sys.stdout.fileno())
        # Windows reports a closed pipe as an invalid argument.
        if error.errno not in (errno.EPIPE, errno.EINVAL):
            raise OutputError(f"cannot write the output: {error.strerror}") from None


def _common_options() -> _Parser:
    common = _Parser(add_help=False)
    common.add_argument("--json", action="store_true", help="print JSON")
    common.add_argument(
        "--debug", action="store_true", help="show the traceback of an internal error"
    )
    return common


def _add_repo_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--repo",
        default=".",
        metavar="PATH",
        help="the Git repository (default: the current folder)",
    )


def _add_verify_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--verify",
        action="store_true",
        help="run each shown input in a separate, isolated Python",
    )


def _add_check(
    commands: "argparse._SubParsersAction[_Parser]", common: _Parser
) -> None:
    check = commands.add_parser(
        "check",
        parents=[common],
        allow_abbrev=False,
        help="do two conditions always agree?",
        description="Check whether two conditions always agree.",
    )
    check.add_argument("old", metavar="OLD", help="the old condition")
    check.add_argument("new", metavar="NEW", help="the new condition")
    check.add_argument(
        "--budget",
        type=_budget,
        default=DEFAULT_BUDGET,
        metavar="N",
        help="most cases to check (default: %(default)s)",
    )
    check.add_argument(
        "--witnesses",
        type=_witness_count,
        default=1,
        metavar="N",
        help=f"differing inputs to show, 1 to {MAX_WITNESSES} (default: %(default)s)",
    )
    check.add_argument(
        "--emit-test",
        metavar="PATH",
        help="write the shown inputs to PATH as a pytest file",
    )
    _add_verify_option(check)
    check.set_defaults(run=_run_check)


def _add_diff(commands: "argparse._SubParsersAction[_Parser]", common: _Parser) -> None:
    diff_command = commands.add_parser(
        "diff",
        parents=[common],
        allow_abbrev=False,
        help="what did a commit change in its conditions?",
        description="Show how conditions changed in a commit or between two revisions.",
    )
    diff_command.add_argument(
        "revisions",
        metavar="COMMIT|REV1..REV2",
        help="a commit, compared with its first parent, or two revisions",
    )
    _add_repo_option(diff_command)
    _add_verify_option(diff_command)
    diff_command.add_argument(
        "--format",
        choices=("text", "github"),
        default="text",
        help="github: one GitHub workflow command for each condition to look at",
    )
    diff_command.set_defaults(run=_run_diff)


def _add_blame(
    commands: "argparse._SubParsersAction[_Parser]", common: _Parser
) -> None:
    blame_command = commands.add_parser(
        "blame",
        parents=[common],
        allow_abbrev=False,
        help="at which commits did the answer for one case flip?",
        description="Show the commits where a condition's answer for one case flipped.",
    )
    blame_command.add_argument(
        "location",
        metavar="FILE:LINE",
        help="the line of an if, elif or while keyword",
    )
    blame_command.add_argument(
        "--case",
        required=True,
        metavar="ASSIGNMENTS",
        help=(
            "the case to follow, as comma-separated name=value;"
            " N(age=18) is an object with that attribute"
        ),
    )
    _add_repo_option(blame_command)
    blame_command.add_argument(
        "--rev",
        default="HEAD",
        help="revision FILE:LINE refers to (default: %(default)s)",
    )
    blame_command.set_defaults(run=_run_blame)


def _build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="flipline",
        description="Show which commit changed what an if condition decides.",
        allow_abbrev=False,
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {__version__}"
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)
    common = _common_options()
    _add_check(commands, common)
    _add_diff(commands, common)
    _add_blame(commands, common)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one command and return its exit code."""
    debug = False
    # Also when the arguments themselves are wrong (SPEC.md 6.4).
    as_json = "--json" in (sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        # A condition may hold characters the console can't show; never fail on them.
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    try:
        try:
            args = _build_parser().parse_args(argv)
        except SystemExit:
            return 0  # only --help and --version exit; _Parser.error raises
        debug, as_json = args.debug, args.json
        status: int = args.run(args)
        return status
    except KeyboardInterrupt:
        return EXIT_INTERRUPTED
    except Exception as error:  # noqa: BLE001 - every bug must end as exit 70
        code = exit_code(error)
        if debug and code == EXIT_INTERNAL:
            traceback.print_exc()
        message = error_message(error)
        print(message, file=sys.stderr)
        if as_json:
            _print_error_json(message.removeprefix("error: "), code)
        return code


def _print_error_json(message: str, code: int) -> None:
    error = {"verdict": "ERROR", "error": message, "exit_code": code}
    with contextlib.suppress(OutputError):
        print_json(error)  # stdout may be the very thing that can't be written
