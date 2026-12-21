"""Hostile input: empty, malformed, huge, deep, ambiguous, and broken repositories.

Run it on its own with `python3 -m pytest tests/test_hostile.py -v`. Every case goes
through the command line, so the exit code, the message and the absence of a traceback
are checked together. The exit codes are those of `SPEC.md` 5.4.
"""

import ast
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from git_support import Repo, reported_pairs

from flipline.cli import main

SAME, DIFFERENT, MAYBE, UNKNOWN, UNSUPPORTED = range(5)
BAD_INPUT, GIT_ERROR = 64, 66


@dataclass(frozen=True)
class Answer:
    code: int
    out: str
    err: str


Run = Callable[..., Answer]


@pytest.fixture
def run(capsys: pytest.CaptureFixture[str]) -> Run:
    """Run one command; whatever the input, it may never show a traceback."""

    def command(*args: str) -> Answer:
        started = time.perf_counter()
        code = main(list(args))
        took = time.perf_counter() - started
        shown = capsys.readouterr()
        assert "Traceback" not in shown.out + shown.err
        assert "internal error" not in shown.err
        assert took < 5, f"took {took:.1f} s"
        return Answer(code, shown.out, shown.err)

    return command


class TestMalformedAndEmptyInputs:
    @pytest.mark.parametrize(
        ("condition", "what"),
        [
            ("", "empty condition"),
            ("   \n\t", "empty condition"),
            ("# only a comment", "invalid syntax"),
            ("a and", "invalid syntax"),
            ("if x:", "invalid syntax"),
            ("a === b", "invalid syntax"),
            ("a = 1", "invalid syntax"),
            ("x; y", "invalid syntax"),
            ("((a", "was never closed"),
            ("a)", "unmatched"),
            ("'open", "unterminated string"),
            ("a\x00", "null byte"),
            ("\ufeffx", "U+FEFF"),
            ("\ud800", ""),
        ],
        ids=ascii,
    )
    def test_not_a_condition(self, run: Run, condition: str, what: str) -> None:
        for pair in ((condition, "x"), ("x", condition)):
            answer = run("check", *pair)
            assert (answer.code, answer.out) == (BAD_INPUT, "")
            assert re.fullmatch(r"error: .* at line \d+, column \d+\n", answer.err)
            assert what in answer.err

    def test_windows_line_endings(self, run: Run) -> None:
        assert run("check", "(a\r\n and b)\r\n", "a and b").code == SAME

    def test_names_that_look_alike_are_different_names(self, run: Run) -> None:
        # The second one has a Cyrillic letter that looks like a Latin "a".
        answer = run("check", "admin", "\u0430dmin")
        assert answer.code == DIFFERENT
        assert "admin=True, \u0430dmin=False" in answer.out or (
            "admin=False, \u0430dmin=True" in answer.out
        )

    def test_names_python_treats_as_equal(self, run: Run) -> None:
        # Python reads both spellings as the same name (Unicode form NFKC).
        assert run("check", "\ufb01le == 1", "file == 1").code == SAME

    def test_emoji_in_text(self, run: Run) -> None:
        assert run("check", 'x == "\U0001f389"', "x == '\U0001f389'").code == SAME
        answer = run("check", 'x == "\U0001f389"', 'x == "\U0001f38a"', "--verify")
        assert answer.code == DIFFERENT
        assert "verified: OK" in answer.out


class TestScale:
    @pytest.mark.parametrize(
        ("condition", "reason"),
        [
            ("(" * 500 + "x" + ")" * 500, "too deeply nested"),
            ("not " * 2_000 + "x", "too deeply nested"),
            ("x" + ".a" * 2_000, "too deeply nested"),
            ("(" * 1_000_000 + "x", "input too long"),
            (" or ".join(f"v{i}" for i in range(20_000)), "input too long"),
            ("x == " + "9" * 100_000, "input too long"),
            ('x == "' + "a" * 1_000_000 + '"', "input too long"),
        ],
        ids=["brackets", "nots", "dots", "million", "20000-ors", "digits", "text"],
    )
    def test_too_big_is_refused(self, run: Run, condition: str, reason: str) -> None:
        answer = run("check", condition, "x")
        assert answer.code == UNSUPPORTED
        assert answer.out.startswith(f"UNSUPPORTED: {reason}")
        assert len(answer.out) < 300  # the huge condition is not printed back

    def test_too_many_cases_is_unknown_at_once(self, run: Run) -> None:
        names = [f"v{i}" for i in range(35)]
        started = time.perf_counter()
        answer = run("check", " and ".join(names), " and ".join(reversed(names)))
        assert time.perf_counter() - started < 1
        assert answer.code == UNKNOWN
        assert answer.out == f"UNKNOWN: over budget ({2**35} cases)\n"

    def test_a_length_no_computer_can_build(self, run: Run) -> None:
        answer = run("check", "len(x) > 10000000000", "len(x) >= 10000000000")
        assert answer.code == UNKNOWN
        assert "length" in answer.out

    def test_numbers_past_every_float_are_exact(self, run: Run) -> None:
        big = 10**3_000
        # No float is this large, so no fraction lies between two whole numbers.
        assert run("check", f"x > {big}", f"x >= {big + 1}").code == SAME
        assert run("check", f"x > {big}", f"x > {big + 1}").code == DIFFERENT


class TestPythonTraps:
    @pytest.mark.parametrize(
        ("old", "new", "shown"),
        [
            pytest.param("x == x", "True", "only if x is NaN", id="NaN-itself"),
            pytest.param("x < 5", "not x >= 5", "only if x is NaN", id="NaN-negated"),
            pytest.param("x == 1", "x is True", "x=1\n", id="one-is-not-True"),
            pytest.param("x is None", "not x", "truthiness", id="None-or-false"),
            pytest.param(
                "x is not None and x.flag",
                "x.flag and x is not None",
                "ERROR(AttributeError)",
                id="guard-after-use",
            ),
            pytest.param(
                "a or b and c", "(a or b) and c", "a=True", id="and-before-or"
            ),
            pytest.param("x in {1}", "x in (1,)", "TypeError", id="unhashable"),
        ],
    )
    def test_the_trap_is_found(self, run: Run, old: str, new: str, shown: str) -> None:
        answer = run("check", old, new, "--verify")
        assert answer.code == DIFFERENT
        assert shown in answer.out
        assert "verified: OK" in answer.out

    @pytest.mark.parametrize(
        ("old", "new"),
        [
            pytest.param("x in (0, 1)", "x in (False, True)", id="bool-is-an-int"),
            pytest.param("x == 0.0", "x == -0.0", id="minus-zero"),
            pytest.param("x is None", "x == None", id="None-without-custom-eq"),
            pytest.param("1 < x < 5", "1 < x and x < 5", id="chained"),
            pytest.param("x not in (1, 2)", "not (x in (1, 2))", id="not-in"),
            pytest.param("not x == 1", "not (x == 1)", id="not-binds-last"),
        ],
    )
    def test_equal_spellings_are_the_same(self, run: Run, old: str, new: str) -> None:
        answer = run("check", old, new)
        assert answer.code == SAME
        assert "assumes" not in answer.out


class TestHonestAnswers:
    @pytest.mark.parametrize(
        "condition",
        [
            "(n := x) > 0",
            "await x",
            "(yield x)",
            "lambda: x",
            "[y for y in x]",
            "{y for y in x}",
            "{y: 1 for y in x}",
            "any(y for y in x)",
        ],
    )
    def test_unsupported_syntax_is_named(self, run: Run, condition: str) -> None:
        for pair in ((condition, "x"), (condition, condition)):
            answer = run("check", *pair)
            assert answer.code == UNSUPPORTED
            assert re.match(r"UNSUPPORTED: .+ at line 1, column \d+\n", answer.out)

    @pytest.mark.parametrize(
        ("old", "new"),
        [
            ("isinstance(x, A)", "isinstance(x, B)"),
            ("eval(x)", "not eval(x)"),
            ("callable(x) and y", "callable(x) or y"),
            ("eval(x)", "x"),
            ("getattr(x, 'a')", "x.a"),
            # A call in the middle keeps the chain one opaque part (SPEC.md 3), and
            # the two steps on the new side are two other parts with their own
            # answers (4.8), so a combination disagrees.
            ("a < f(x) < c", "a < f(x) and f(x) < c"),
        ],
    )
    def test_an_unknown_part_gives_maybe(self, run: Run, old: str, new: str) -> None:
        answer = run("check", old, new)
        assert answer.code == MAYBE
        assert "replay" not in answer.out

    def test_a_method_gets_a_stand_in_and_never_runs(self, run: Run) -> None:
        # SPEC.md 5.4: the replay calls Flipline's own stand-in, never a real `pop`.
        answer = run("check", "x.pop()", "not x.pop()", "--verify")
        assert answer.code == 1
        assert "  x=N(pop=(lambda *a, **k: 0))" in answer.out.splitlines()
        assert "verified: OK, Python gives False and True" in answer.out

    def test_same_with_a_call_always_prints_its_assumption(self, run: Run) -> None:
        answer = run("check", "is_valid(x) and y", "y and is_valid(x)")
        assert answer.code == SAME
        assumption = "  assumes is_valid(x) gives a fixed yes/no without error"
        assert assumption in answer.out.splitlines()


class TestBrokenRepositoriesAndFiles:
    @pytest.fixture
    def repo(self, tmp_path: Path) -> Repo:
        return Repo.create(tmp_path / "repo")

    def test_places_that_are_no_repository(self, run: Run, tmp_path: Path) -> None:
        (tmp_path / "file.py").write_text("if x:\n    pass\n", encoding="utf-8")
        for place in (tmp_path / "missing", tmp_path / "file.py", tmp_path):
            for command in (["diff", "HEAD"], ["blame", "file.py:1", "--case", "x=1"]):
                answer = run(*command, "--repo", str(place))
                assert (answer.code, answer.out) == (GIT_ERROR, "")
                assert answer.err.startswith("error: ")

    def test_a_repository_without_commits(self, run: Run, repo: Repo) -> None:
        for command in (["diff", "HEAD"], ["blame", "a.py:1", "--case", "x=1"]):
            answer = run(*command, "--repo", str(repo.path))
            assert (answer.code, answer.out) == (GIT_ERROR, "")

    def test_bad_revisions_and_places(self, run: Run, repo: Repo) -> None:
        repo.commit({"a.py": "if x:\n    pass\n", "folder/b.py": ""})
        at = ("--repo", str(repo.path))
        for revision in ("HEAD~999", "no-such-branch", "--output=x", "-p"):
            assert run("diff", *at, "--", revision).code == GIT_ERROR
        for place in ("missing.py:1", "folder:1", "../a.py:1"):
            assert run("blame", place, "--case", "x=1", *at).code == GIT_ERROR
        answer = run("blame", "folder:1", "--case", "x=1", *at)
        assert answer.err == "error: folder is a folder in HEAD, not a file\n"
        for place in ("a.py", "a.py:0", "a.py:-1", "a.py:2", "a.py:99", ":1"):
            assert run("blame", place, "--case", "x=1", *at).code == BAD_INPUT

    def test_files_that_are_not_python_text(self, run: Run, repo: Repo) -> None:
        good = b"\xef\xbb\xbfif x > 1:\r\n    pass\r\n"  # a byte order mark and CRLF
        repo.commit({"bad.py": b"\x00\xff\xfe\x80", "good.py": good})
        changed = good.replace(b"> 1", b">= 1")
        repo.commit({"bad.py": b"\xff\x00binary\x81", "good.py": changed})
        answer = run("diff", "HEAD", "--repo", str(repo.path))
        assert answer.code == DIFFERENT
        assert "bad.py  skipped: does not parse at line 1" in answer.out
        assert "good.py:1  <module>" in answer.out  # the bad file hides nothing
        place = ("--case", "x=1", "--repo", str(repo.path))
        assert run("blame", "bad.py:1", *place).code == BAD_INPUT
        answer = run("blame", "good.py:1", *place)
        assert answer.code == DIFFERENT
        assert answer.out.count("answer flipped") == 1

    def test_match_statement_in_a_file(self, run: Run, repo: Repo) -> None:
        # Patterns are not conditions. SPEC.md 7 collects `if`, `elif` and `while`
        # tests, so the `if` inside a case is compared; whether a guard counts is not
        # said, so the changed guard may be reported or not, but never as anything
        # other than what it is: `flag` against `not flag` is DIFFERENT.
        source = (
            "def handle(command, x, flag, Point):\n"
            "    match command:\n"
            '        case "go" if {guard}:\n'
            "            if {condition}:\n"
            "                return 1\n"
            '        case {{"kind": "stop", **rest}}:\n'
            "            while rest and x:\n"
            "                rest.popitem()\n"
            "        case Point(x=0, y=[1, 2, *others]) | None:\n"
            "            return 2\n"
            "        case [_, (1 | 2) as second, *_] if second:\n"
            "            return second\n"
            "        case _:\n"
            "            pass\n"
            "    return 0\n"
        )
        repo.commit({"a.py": source.format(guard="flag", condition="x > 18")})
        repo.commit({"a.py": source.format(guard="not flag", condition="x >= 18")})
        answer = run("diff", "HEAD", "--repo", str(repo.path))
        assert answer.code == DIFFERENT
        pairs = reported_pairs(answer.out)
        assert ("a.py", 4, "handle", "x > 18", "x >= 18", "DIFFERENT") in [
            (p.file, p.line, p.function, p.old, p.new, p.verdict) for p in pairs
        ]
        assert {p.verdict for p in pairs} == {"DIFFERENT"}
        assert "while" not in answer.out and "rest and x" not in answer.out

    @pytest.mark.parametrize(
        "make",
        [
            lambda end: 'x == "' + "a" * 199_992 + end + '"',
            lambda end: " or ".join(f"x == {i}" for i in range(15_500)) + f" or {end}",
        ],
        ids=["text", "or-chain"],
    )
    def test_huge_condition_in_a_file(
        self, run: Run, repo: Repo, make: Callable[[str], str]
    ) -> None:
        old, new = make("a"), make("b")
        assert len(old) >= 200_000 and len(new) >= 200_000
        for condition in (old, new):
            repo.commit(
                {"a.py": f"def f(x, a, b):\n    if {condition}:\n        return 1\n"}
            )
        answer = run("diff", "HEAD", "--repo", str(repo.path))
        # SPEC.md 3.2: over 10,000 characters is UNSUPPORTED, and 7 gives it exit 4.
        assert answer.code == UNSUPPORTED, answer.out[:500]
        assert "UNSUPPORTED: input too long" in answer.out
        # SPEC.md 7 reports a pair with its old and new text, written as `ast.unparse`
        # gives them; the output may hold those two, but nothing else that long.
        shown = sum(len(ast.unparse(ast.parse(c, mode="eval"))) for c in (old, new))
        assert len(answer.out) < shown + 1_000
