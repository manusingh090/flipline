"""`diff` and `check` on the real Celery and Django files of SPEC.md section 11.

The files are committed into a small repository in a temporary folder, one commit per
version, and `diff` runs on every commit after the first. What each commit changed is
worked out here with `ast`, independently of Flipline, and every changed condition
must be in the output: as a pair with a verdict, or as added or removed. Every shown
`DIFFERENT` input is run again in plain Python. No network is used.
"""

import ast
import contextlib
import io
import os
import re
import subprocess
import warnings
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from support import base_env, outcome, python_outcome

from flipline.cli import main
from flipline.compare import check

FIXTURES = Path(__file__).parent / "fixtures"
CELERY = "celery/app/amqp.py"
DJANGO = "django/db/models/query.py"
SENDER = "AMQP._create_task_sender.send_task_message"

# (path in the repository, fixture file), in commit order. Each commit changes one
# file; the first Django commit adds its file, so every condition in it is new.
VERSIONS = [
    (CELERY, "celery/37afd26c3.py"),
    (CELERY, "celery/6946fb74b.py"),
    (CELERY, "celery/791a39d87.py"),
    (CELERY, "celery/767e6b994.py"),
    (DJANGO, "django/before.py"),
    (DJANGO, "django/after.py"),
]

# The changes SPEC.md names: the Celery flips of section 8 and rows 13 and 14.
KNOWN = {
    "celery/6946fb74b.py": (
        SENDER,
        "not exchange and not routing_key",
        "not exchange and not routing_key and exchange_type == 'direct'",
    ),
    "celery/791a39d87.py": (
        SENDER,
        "not exchange and not routing_key and exchange_type == 'direct'",
        "not exchange or not routing_key and exchange_type == 'direct'",
    ),
    "celery/767e6b994.py": (
        SENDER,
        "not exchange or not routing_key and exchange_type == 'direct'",
        "(not exchange or not routing_key) and exchange_type == 'direct'",
    ),
    "django/after.py": (
        "QuerySet.bulk_update",
        "batch_size is not None and batch_size < 0",
        "batch_size is not None and batch_size <= 0",
    ),
}

VERDICTS = ("SAME", "DIFFERENT", "MAYBE", "UNKNOWN", "UNSUPPORTED")


@dataclass(frozen=True)
class Condition:
    function: str
    text: str
    line: int


def conditions(source: bytes) -> list[Condition]:
    """Every `if`, `elif` and `while` test, with its enclosing function (SPEC 7)."""
    found: list[Condition] = []

    def visit(node: ast.AST, names: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.If, ast.While)):
                function = ".".join(names) or "<module>"
                found.append(Condition(function, ast.unparse(child.test), child.lineno))
            inner = names
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                inner = (*names, child.name)
            visit(child, inner)

    with warnings.catch_warnings():
        # Old docstrings with escapes such as "\*" warn when parsed; that is fine.
        warnings.simplefilter("ignore")
        tree = ast.parse(source)
    visit(tree, ())
    return found


def norm(text: str) -> str:
    return ast.unparse(ast.parse(text, mode="eval").body)


def by_function(found: list[Condition]) -> dict[str, Counter[str]]:
    counts: dict[str, Counter[str]] = {}
    for condition in found:
        counts.setdefault(condition.function, Counter())[condition.text] += 1
    return counts


# --- reading the output of `diff` -------------------------------------------------


@dataclass
class Block:
    """One item of `diff` output: a line without indent and the indented lines below."""

    head: str
    lines: list[str] = field(default_factory=list)

    @property
    def file(self) -> str:
        return re.split(r"[:\s]", self.head, maxsplit=1)[0]

    @property
    def function(self) -> str:
        return self.head.split()[-1]

    @property
    def line(self) -> int | None:
        found = re.match(r"\S+?:(\d+)\s", self.head)
        return int(found[1]) if found else None

    def value(self, name: str) -> str | None:
        prefix = f"  {name}: "
        hits = [line[len(prefix) :] for line in self.lines if line.startswith(prefix)]
        assert len(hits) <= 1, self
        return hits[0] if hits else None


def blocks(out: str) -> list[Block]:
    found: list[Block] = []
    for line in out.splitlines():
        if not line.strip():
            continue
        if line.startswith(" "):
            assert found, out
            found[-1].lines.append(line)
        else:
            found.append(Block(line))
    return found


def verdict_of(block: Block) -> str:
    (line,) = [
        line for line in block.lines if re.match(rf"  ({'|'.join(VERDICTS)})\b", line)
    ]
    return line.split()[0].rstrip(":")


def witness_of(block: Block) -> tuple[dict[str, str], str, str]:
    """The witness line and both outcomes printed under a `DIFFERENT` verdict."""
    start = [i for i, line in enumerate(block.lines) if line.startswith("  DIFFERENT")]
    (at,) = start
    values, old, new = block.lines[at + 1 : at + 4]
    call = ast.parse(f"f({values.strip()})", mode="eval").body
    assert isinstance(call, ast.Call)
    names = {kw.arg: ast.unparse(kw.value) for kw in call.keywords if kw.arg}
    assert old.startswith("    old: ") and new.startswith("    new: "), block
    return names, outcome(old.split(": ", 1)[1]), outcome(new.split(": ", 1)[1])


# --- the repository ---------------------------------------------------------------


@dataclass(frozen=True)
class Commit:
    sha: str
    path: str
    before: bytes | None
    after: bytes
    code: int
    out: str


def git(repo: Path, *args: str, data: bytes = b"") -> str:
    done = subprocess.run(
        ["git", *args],
        check=False,
        input=data,
        capture_output=True,
        cwd=repo,
        env=base_env(repo),
        timeout=60,
    )
    assert done.returncode == 0, done.stderr.decode()
    return done.stdout.decode()


def build(repo: Path) -> list[str]:
    """All versions committed at once with `git fast-import`: Git is slow to start."""
    repo.mkdir()
    git(repo, "init", "--quiet", "--initial-branch=main")
    stream = b""
    for day, (path, fixture) in enumerate(VERSIONS, start=1):
        data = (FIXTURES / fixture).read_bytes()
        stamp = f"Test <test@example.com> {1_700_000_000 + day * 86_400} +0000"
        message = fixture.encode()
        stream += b"commit refs/heads/main\n"
        stream += f"committer {stamp}\n".encode()
        stream += b"data %d\n%s\n" % (len(message), message)
        stream += b"M 100644 inline %s\n" % path.encode()
        stream += b"data %d\n%s\n" % (len(data), data)
    git(repo, "fast-import", "--quiet", data=stream)
    return git(repo, "rev-list", "--reverse", "main").split()


def run_diff(repo: Path, sha: str) -> tuple[int, str]:
    """`diff` in this process, with output captured and the machine's Git settings off."""
    out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    err = io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
        patch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["diff", sha, "--repo", str(repo)])
    shown = []
    for stream in (out, err):
        stream.flush()
        assert isinstance(stream.buffer, io.BytesIO)
        shown.append(stream.buffer.getvalue().decode("utf-8").replace("\r\n", "\n"))
    assert "Traceback" not in shown[0] + shown[1]
    assert code in range(5), shown
    return code, shown[0]


@pytest.fixture(scope="module")
def commits(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Commit]:
    repo = tmp_path_factory.mktemp("real") / "repo"
    made: dict[str, Commit] = {}
    latest: dict[str, bytes] = {}
    for sha, (path, fixture) in zip(build(repo), VERSIONS, strict=True):
        data = (FIXTURES / fixture).read_bytes()
        if fixture != VERSIONS[0][1]:  # the first commit has no parent to compare
            code, out = run_diff(repo, sha)
            made[fixture] = Commit(sha, path, latest.get(path), data, code, out)
        latest[path] = data
    return made


@pytest.mark.parametrize("fixture", [fixture for _, fixture in VERSIONS[1:]])
def test_diff_of_every_real_commit(commits: dict[str, Commit], fixture: str) -> None:
    commit = commits[fixture]
    code, out = commit.code, commit.out

    before = conditions(commit.before) if commit.before is not None else []
    after = conditions(commit.after)
    old, new = by_function(before), by_function(after)
    places = {(c.function, c.text, c.line) for c in after}

    items = blocks(out)
    assert items, "the commit changes conditions, so something is reported"
    duplicates = {b.function for b in items if "duplicate conditions" in str(b.lines)}
    ambiguous = {
        b.function for b in items if "ambiguous condition match" in str(b.lines)
    }
    rewritten = {
        b.function for b in items if "possibly rewritten, not compared" in str(b.lines)
    }
    unpaired: dict[str, Counter[str]] = {}
    reported_old: dict[str, Counter[str]] = {}
    reported_new: dict[str, Counter[str]] = {}
    for block in items:
        assert block.file == commit.path, block
        was, now = block.value("old"), block.value("new")
        removed, added = block.value("removed"), block.value("added")
        if was is not None or now is not None:
            assert was is not None and now is not None, block
            was, now = norm(was), norm(now)
            assert was != now, block  # identical pairs are not reported
            verdict = verdict_of(block)
            assert (block.function, now, block.line) in places, block
            if verdict == "DIFFERENT":
                witness, old_outcome, new_outcome = witness_of(block)
                assert old_outcome != new_outcome
                assert python_outcome(was, witness) == old_outcome, block
                assert python_outcome(now, witness) == new_outcome, block
        if added is not None:
            added = norm(added)
            assert (block.function, added, block.line) in places, block
        for side, text in (("removed", removed), ("added", added)):
            if text is not None:
                unpaired.setdefault(block.function, Counter())[side] += 1
        for text, seen in ((was, reported_old), (removed, reported_old)):
            if text is not None:
                seen.setdefault(block.function, Counter())[norm(text)] += 1
        for text, seen in ((now, reported_new), (added, reported_new)):
            if text is not None:
                seen.setdefault(block.function, Counter())[text] += 1

    # Every condition this commit changed, and nothing else, is in the output.
    for function in sorted(set(old) | set(new)):
        if function in duplicates:
            continue
        gone = old.get(function, Counter()) - new.get(function, Counter())
        came = new.get(function, Counter()) - old.get(function, Counter())
        assert reported_old.get(function, Counter()) == gone, function
        assert reported_new.get(function, Counter()) == came, function

    # SPEC 7, pairing step 6: unpaired conditions on both sides of a function are an
    # ambiguous match, except exactly one on each side, which is a possible rewrite.
    both = {f for f, sides in unpaired.items() if sides["removed"] and sides["added"]}
    one_each = {f for f in both if unpaired[f] == Counter(removed=1, added=1)}
    assert rewritten == one_each
    assert ambiguous == both - one_each

    if fixture in KNOWN:
        function, was_text, now_text = KNOWN[fixture]
        (line,) = [
            c.line for c in after if (c.function, c.text) == (function, norm(now_text))
        ]
        (pair,) = [
            b
            for b in items
            if b.value("old") is not None
            and (norm(b.value("old") or ""), norm(b.value("new") or ""))
            == (norm(was_text), norm(now_text))
        ]
        assert (pair.function, pair.line) == (function, line)
        assert verdict_of(pair) == "DIFFERENT"
        assert code == 1


def test_section_7_example(commits: dict[str, Commit]) -> None:
    out = commits["celery/767e6b994.py"].out
    head = "celery/app/amqp.py:524  AMQP._create_task_sender.send_task_message"
    (block,) = [b for b in blocks(out) if b.head == head]
    old, new = KNOWN["celery/767e6b994.py"][1:]
    assert norm(block.value("old") or "") == norm(old)
    assert norm(block.value("new") or "") == norm(new)
    assert block.lines[2:] == [
        "  DIFFERENT (boundary)",
        "    exchange=False, routing_key=False, exchange_type=False",
        "    old: True",
        "    new: False",
    ]


def test_django_batch_size_witness(commits: dict[str, Commit]) -> None:
    # Row 14: False is a 0 that ranks first (6.1), and False < 0 is False.
    out = commits["django/after.py"].out
    (pair,) = [b for b in blocks(out) if b.value("old") is not None]
    assert pair.lines[2] == "  DIFFERENT (boundary)"
    assert witness_of(pair) == ({"batch_size": "False"}, "False", "True")


# --- every condition agrees with itself -------------------------------------------


UNSUPPORTED_NODES = (
    ast.NamedExpr,
    ast.Lambda,
    ast.Await,
    ast.Yield,
    ast.YieldFrom,
    ast.ListComp,
    ast.SetComp,
    ast.DictComp,
    ast.GeneratorExp,
    ast.Starred,
)


def is_number_or_text(node: ast.expr) -> bool:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        node = node.operand
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return any(is_number_or_text(item) for item in node.elts)
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float, str))
        and not isinstance(node.value, bool)
    )


def has_reference_conflict(text: str) -> bool:
    """One name used in two of the ways that SPEC.md 3.2 cannot model together."""
    tree = ast.parse(text, mode="eval")
    uses: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Attribute, ast.Subscript)):
            if isinstance(node.value, ast.Name):
                kind = "attribute" if isinstance(node, ast.Attribute) else "key"
                uses.setdefault(node.value.id, set()).add(kind)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "len" and node.args:
                inner = node.args[0]
                while isinstance(inner, (ast.Attribute, ast.Subscript)):
                    inner = inner.value
                if isinstance(inner, ast.Name):
                    uses.setdefault(inner.id, set()).add("len")
        elif isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            if any(is_number_or_text(operand) for operand in operands):
                for operand in operands:
                    if isinstance(operand, ast.Name):
                        uses.setdefault(operand.id, set()).add("compared")
    return any(
        len(kinds & {"attribute", "key", "len"}) >= 2
        or bool(kinds & {"attribute", "key"} and "compared" in kinds)
        for kinds in uses.values()
    )


def test_every_real_condition_agrees_with_itself() -> None:
    texts = sorted(
        {
            condition.text
            for _, fixture in VERSIONS
            for condition in conditions((FIXTURES / fixture).read_bytes())
        }
    )
    assert len(texts) > 150
    for text in texts:
        verdict = check(text, text)
        assert verdict.witness is None and verdict.witnesses == (), text
        if verdict.kind == "UNSUPPORTED":
            tree = ast.parse(text, mode="eval")
            assert any(
                isinstance(node, UNSUPPORTED_NODES) for node in ast.walk(tree)
            ) or has_reference_conflict(text), (text, verdict.reason)
        elif verdict.kind == "UNKNOWN":
            assert (verdict.reason or "").startswith("over budget"), text
        else:
            assert verdict.kind == "SAME", (text, verdict)
