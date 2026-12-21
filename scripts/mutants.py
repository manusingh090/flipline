"""Make every small change to Flipline's code that fits, and count how many the tests notice.

Usage: python3 scripts/mutants.py [--jobs N] [--only FILE ...] [--sample N [--seed S]]
                                  [--most N] [--out FILE] [--retry] [--recheck]
                                  [--fresh] [--fuzz] [--list]

The whole run takes over an hour on an 8-core laptop, mostly in the tests that make
Git repositories. `--sample 100` runs 100 mutants picked at random, the same ones
each time for the same `--seed`; `--only evaluate.py` runs one module's. `--out`
writes one line for each mutant; docs/mutants.txt is the whole run's.

Unlike scripts/planted_bugs.py, nobody picks these changes. Every place in src/ where
one of the following fits gets one mutant, each in its own copy of src/:

    <  <=  >  >=   each swapped with its neighbour (< and <=, > and >=)
    ==  !=   is  is not   in  not in   each swapped with its opposite
    and  or   swapped, for the whole chain
    +  -   swapped
    not x   becomes x
    if x / while x / x if c else y   the condition becomes `not (x)`
    a whole number n   becomes n + 1
    True  False   swapped
    break  continue   swapped

Annotations, decorators such as `@dataclass(frozen=True)`, `zip`'s `strict=`,
f-strings and `if __name__ == "__main__"` are left alone.

The random runs, the test files with `fuzz` in their name, are left out unless
`--fuzz` is given. They take two thirds of the time of all tests that run a line,
and Hypothesis picks new inputs each run, so what they catch could change.

First the default tests run once under coverage, each test file in a pytest of its
own, to find which tests run each line. A mutant then runs at most 40 of the tests
that run its line (`--most`) and stops at the first failure: first the tests that
have caught other mutants of the same file, then the fastest. With `--recheck` a
mutant that gets through those 40 runs all the others too, which can take hours. A line outside any function runs only when its
module is imported, so a mutant there runs every test of its module. A mutant whose
test takes over a minute (scripts/mutants_limit.py) counts as caught: it loops. At
most half the workers run tests that make Git repositories at once.

Each result is kept in .mutants/results.jsonl as it comes. Started again, a run
skips every mutant it has a result for, as long as the file it changed is unchanged; `--retry`
runs the missed ones again, for a new test, and `--fresh` forgets every result.

A mutant the tests don't catch is printed with its line. One that can't change any
answer is listed in EQUIVALENT below, with the reason, and doesn't count as missed.
The exit code is 1 if any other mutant is missed. The map of lines to tests is kept
in .mutants/ until src/ or tests/ change. Needs coverage (`pip install -e ".[dev]"`).
"""

import argparse
import ast
import bisect
import functools
import hashlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
import tokenize
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from queue import Queue
from threading import Lock, Semaphore

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "src" / "flipline"
STORE = ROOT / ".mutants"
PYTEST = ["-m", "pytest", "-q", "-p", "no:cacheprovider"]

# Each mutant runs at most this many of the tests that run its line.
MOST = 40

# Words in the first error line of a test that failed only for being slow.
TIME_WORDS = ("took ", "perf_counter", "monotonic")

SWAPS = {
    ast.Lt: "<=",
    ast.LtE: "<",
    ast.Gt: ">=",
    ast.GtE: ">",
    ast.Eq: "!=",
    ast.NotEq: "==",
    ast.Is: "is not",
    ast.IsNot: "is",
    ast.In: "not in",
    ast.NotIn: "in",
}

# Mutants that give the same answers as the real code, so no test can catch them.
# The key is the file, the function, the line as written (stripped) and the change.
EQUIVALENT: dict[tuple[str, str, str, str], str] = {
    ("blame.py", "Blame.shown", "continue", "'continue' -> 'break'"): (
        "it is the loop's last pass"
    ),
    (
        "blame.py",
        "blame",
        "versions = repository.file_history(commit.full, path, MAX_COMMITS + 1)",
        "'1' -> '2'",
    ): "one commit past the limit is all the walk looks at",
    (
        "search.py",
        "",
        "NODE_BUDGET: Final = 2_000_000",
        "'2_000_000' -> '2000001'",
    ): (
        "2,000,001 is 3 x 666,667, so only a pair of 666,667 nodes would get "
        "another limit, far over the 10,000-character cap"
    ),
    (
        "search.py",
        "differences",
        "limit = max(1, min(TRIES, budget, NODE_BUDGET // nodes))",
        "'1' -> '2'",
    ): (
        "the search follows a MAYBE, which needs a budget of 2 (an unknown has two "
        "answers), and no pair under 10,000 characters has a million nodes"
    ),
    (
        "search.py",
        "_witness_values",
        "return {name: Value(value, _replay(value), 0) for name, value in values.items()}",
        "'0' -> '1'",
    ): "nothing reads the rank of a value found by trying",
    (
        "parse.py",
        "key_text",
        "if isinstance(key, int) and key.bit_length() > 10_000:",
        "'>' -> '>='",
    ): (
        "a key of 10,000 bits has under 4,300 digits, so repr and hex write the "
        "same key both ways"
    ),
    (
        "parse.py",
        "key_text",
        "if isinstance(key, int) and key.bit_length() > 10_000:",
        "'10_000' -> '10001'",
    ): (
        "a key of 10,001 bits has under 4,300 digits, so repr and hex write the "
        "same key both ways"
    ),
    ("parse.py", "Use", "with_len: bool = False", "'False' -> 'True'"): (
        "every Use is made by _use, which gives every field"
    ),
    ("parse.py", "Use", "in_set: bool = False", "'False' -> 'True'"): (
        "every Use is made by _use, which gives every field"
    ),
    ("parse.py", "Use", "in_dict: bool = False", "'False' -> 'True'"): (
        "every Use is made by _use, which gives every field"
    ),
    ("parse.py", "Use", "alone: bool = True", "'True' -> 'False'"): (
        "every Use is made by _use, which gives every field"
    ),
    (
        "parse.py",
        "",
        "source: str, node: ast.Compare, set_is_a_name: bool = False",
        "'False' -> 'True'",
    ): "both callers of _comparison_uses give set_is_a_name",
    (
        "parse.py",
        "",
        "node: ast.expr, set_is_a_name: bool = False",
        "'False' -> 'True'",
    ): "the one caller of _elements gives set_is_a_name",
    (
        "parse.py",
        "_step",
        'if hasattr(left, "lineno") and hasattr(right, "end_lineno"):',
        "'and' -> 'or'",
    ): "every node of a parsed tree has a place: fold copies it to what it makes",
    (
        "match.py",
        "read",
        "raise DoesNotParse(again.lineno or 1) from None",
        "'1' -> '2'",
    ): "only null bytes give a SyntaxError without a line, and the first parse reports them",
    (
        "match.py",
        "_form",
        'word = " and " if isinstance(node.op, ast.And) else " or "',
        "'isinstance(node.op, ast.And)' -> 'not (isinstance(node.op, ast.And))'",
    ): "and and or swap in every form alike, so equal parts still give equal forms",
    (
        "match.py",
        "_clear_best",
        "contested = first - second < MARGIN",
        "'-' -> '+'",
    ): (
        "contested is true less often; a shortcut that then stops the loop where the "
        "real one would not still ends with no clear best"
    ),
    (
        "match.py",
        "_clear_best",
        "if contested and limit < first + MARGIN:",
        "'<' -> '<='",
    ): "a limit is 2s/t + 1e-9, which is never exactly a ratio plus 1/10 for a text under 5 MB",
    (
        "match.py",
        "_clear_best",
        "if contested and limit < first + MARGIN:",
        "'+' -> '-'",
    ): "it gives up less often; the candidates it then looks at can't reach first + 1/10",
    (
        "match.py",
        "_clear_best",
        "if not contested and limit <= first - MARGIN:",
        "'not ' -> ''",
    ): "a contested best with such a limit has already returned on the line before",
    (
        "match.py",
        "_clear_best",
        "if not contested and limit <= first - MARGIN:",
        "'<=' -> '<'",
    ): "it stops later; a candidate at first - 1/10 or below leaves the best 1/10 ahead",
    (
        "match.py",
        "_clear_best",
        "break",
        "'break' -> 'continue'",
    ): "the limits come largest first, so every later candidate is skipped too",
    (
        "match.py",
        "_clear_best",
        "if value > first:",
        "'>' -> '>='",
    ): "on a tie the second best equals the best, so nothing is returned either way",
    (
        "values/ranking.py",
        "",
        "KIND_STEP: Final = 10**12",
        "'10' -> '11'",
    ): "a larger step still exceeds every sum of places, so the order is the same",
    (
        "values/ranking.py",
        "",
        "KIND_STEP: Final = 10**12",
        "'12' -> '13'",
    ): "a larger step still exceeds every sum of places, so the order is the same",
    (
        "values/ranking.py",
        "Built",
        "missing: int = 0  # how many children it lacks, at any depth",
        "'0' -> '1'",
    ): "both places that make a Built give every field",
    (
        "values/ranking.py",
        "Built",
        "has_false: bool = False  # whether it is or holds a FalseObject, at any depth",
        "'False' -> 'True'",
    ): "both places that make a Built give every field",
    (
        "values/ranking.py",
        "ranked_with_built",
        "if first <= value.rank < first + KIND_STEP:",
        "'<=' -> '<'",
    ): "no plain candidate of a node with steps is an object: the uses that add one conflict with steps (3.2)",
    (
        "values/ranking.py",
        "ranked_with_built",
        "if first <= value.rank < first + KIND_STEP:",
        "'<' -> '<='",
    ): "no plain candidate of a node with steps is a fraction: numbers conflict with steps (3.2)",
    (
        "values/ranking.py",
        "ranked_with_built",
        "if first <= value.rank < first + KIND_STEP:",
        "'+' -> '-'",
    ): "no plain candidate of a node with steps is an object: the uses that add one conflict with steps (3.2)",
    (
        "values/ranking.py",
        "ranked_with_built",
        "keys.append((value, (holds_false(value), 0, value.rank - first)))",
        "'0' -> '1'",
    ): "never runs: no plain candidate of a node with steps is an object (3.2)",
    (
        "values/ranking.py",
        "ranked_with_built",
        "keys.append((value, (holds_false(value), 0, value.rank - first)))",
        "'-' -> '+'",
    ): "never runs: no plain candidate of a node with steps is an object (3.2)",
    (
        "values/ranking.py",
        "replay",
        "if len(value) > _SHOWN_LENGTH and len(set(value)) == 1:",
        "'>' -> '>='",
    ): 'a text of 20 equal letters is then written as "a" * 20: the same value',
    (
        "values/ranking.py",
        "replay",
        "if isinstance(value, list) and len(value) > _SHOWN_LENGTH:",
        "'>' -> '>='",
    ): "the only lists are [0] * n, so [0] * 20 is the same value",
    (
        "values/ranking.py",
        "replay",
        "if isinstance(value, set) and len(value) > _SHOWN_LENGTH:",
        "'>' -> '>='",
    ): "the only sets are set(range(n)), so set(range(20)) is the same value",
    (
        "values/ranking.py",
        "replay",
        "if isinstance(value, int) and value.bit_length() > 10_000:",
        "'>' -> '>='",
    ): "an int of 10,000 bits has under 4,300 digits: repr and hex write the same value",
    (
        "values/ranking.py",
        "replay",
        "if isinstance(value, int) and value.bit_length() > 10_000:",
        "'10_000' -> '10001'",
    ): "an int of 10,001 bits has under 4,300 digits: repr and hex write the same value",
    (
        "values/ranking.py",
        "_size",
        "return 0",
        "'0' -> '1'",
    ): "NaN is alone in the last kind, so its size orders nothing",
    (
        "values/numbers.py",
        "_float",
        "return math.inf if number > 0 else -math.inf",
        "'>' -> '>='",
    ): "only an int too large for a float gets here, and it is never 0",
    (
        "values/numbers.py",
        "_float",
        "return math.inf if number > 0 else -math.inf",
        "'0' -> '1'",
    ): "only an int too large for a float gets here, and it is never 1",
    (
        "history.py",
        "Repository.first_parent",
        'header = self.run("cat-file", "commit", commit.full).split(b"\\n\\n", 1)[0]',
        "'1' -> '2'",
    ): "the first part is the same however many times the rest is split",
    (
        "history.py",
        "Repository.changed_files",
        "break",
        "'break' -> 'continue'",
    ): "the -z output has an empty field only at its end",
    (
        "history.py",
        "Repository.file_history",
        'gone = status[0] == "D" or set(blob) <= _NO_BLOB',
        "'or' -> 'and'",
    ): "Git lists a blob of zeros exactly for a deleted file",
    (
        "history.py",
        "Repository.file_history",
        'gone = status[0] == "D" or set(blob) <= _NO_BLOB',
        "'<=' -> '<'",
    ): "Git lists a blob of zeros exactly for a deleted file, and no blob is empty",
    (
        "history.py",
        "",
        '_KERNEL32: Final = ctypes.WinDLL("kernel32", use_last_error=True)',
        "'True' -> 'False'",
    ): "ctypes.get_last_error is never read",
    (
        "history.py",
        "",
        "_ACCESS: Final = 0x0100 | 0x0001 | 0x0800",
        "'0x0100' -> '257'",
    ): "257 is 0x0100 | 0x0001, and 0x0001 is in the mask already",
    (
        "history.py",
        "",
        "_ACCESS: Final = 0x0100 | 0x0001 | 0x0800",
        "'0x0800' -> '2049'",
    ): "2049 is 0x0800 | 0x0001, and 0x0001 is in the mask already",
    (
        "history.py",
        "_hold",
        "process = _KERNEL32.OpenProcess(_ACCESS, False, pid)",
        "'False' -> 'True'",
    ): "the handle is closed before Flipline starts another process",
    (
        "history.py",
        "_end_job",
        "_KERNEL32.TerminateJobObject(job, 1)",
        "'1' -> '2'",
    ): "the exit code of a Git that is ended is never read: the timeout is reported",
    (
        "history.py",
        "_close_job",
        "if job is not None:",
        "'job is not None' -> 'not (job is not None)'",
    ): "closing a job only frees a handle; nothing in it ends, so no answer changes",
    (
        "history.py",
        "_close_job",
        "if job is not None:",
        "'is not' -> 'is'",
    ): "closing a job only frees a handle; nothing in it ends, so no answer changes",
    (
        "limits.py",
        "_syntax_tree",
        "line = error.lineno or 1",
        "'1' -> '2'",
    ): "only null bytes give a SyntaxError without a line, and they are refused before parsing",
    (
        "limits.py",
        "_syntax_tree",
        "for line, column, text in long_numbers(source)[:1]:",
        "'1' -> '2'",
    ): "the loop raises on its first pass",
    (
        "literals.py",
        "_Folder.visit_UnaryOp",
        "if sign is None or operand is None or _number(node) is not None:",
        "'or operand is None or' -> 'and operand is None and'",
    ): "a missing sign or operand raises TypeError, which is caught, and -5 folded is read as the same number as -5",
    (
        "witness.py",
        "",
        "concrete: bool = False,",
        "'False' -> 'True'",
    ): "the only caller passes concrete",
    (
        "witness.py",
        "Findings.add",
        "if len(self.first) < self.wanted:",
        "'<' -> '<='",
    ): "shown() never reaches a witness past the first wanted ones",
    (
        "witness.py",
        "Findings.add",
        "self.count += 1",
        "'1' -> '2'",
    ): "count is only tested for zero and used to order witnesses",
    (
        "witness.py",
        "Findings.shown",
        "break",
        "'break' -> 'continue'",
    ): "with as many shown as wanted, every later turn of the loop adds nothing",
    (
        "witness.py",
        "shown_assignments",
        "common, count = Counter(value.replay for value in values.values()).most_common(1)[0]",
        "'1' -> '2'",
    ): "the first of the two most common is the most common",
    (
        "odd.py",
        "",
        "TRIES: Final = 4_000",
        "'4_000' -> '4001'",
    ): "4001 is prime, so 4001 and 4000 give the same share for 5 stand-ins times any number of names",
    (
        "odd.py",
        "odd_objects_differ",
        "limit = max(1, min(TRIES, search.NODE_BUDGET // nodes))",
        "'1' -> '2'",
    ): "two inputs of at most 10,000 characters have far fewer than 2,000,000 nodes",
    (
        "values/objects.py",
        "_patterns",
        "for size in range(len(steps) + 1):",
        "'1' -> '2'",
    ): "there are no combinations of more steps than there are",
    (
        "values/objects.py",
        "_filled_without_children",
        'names = ("other" + "_" * size for size in range(len(node.children) + 1))',
        "'1' -> '2'",
    ): "one of the first len + 1 names is always free, and the names are made one at a time",
    (
        "diff.py",
        "diff_lines",
        'if item.kind == "pair" and item.verdict is not None:',
        "'and' -> 'or'",
    ): "every pair has a verdict, and no other item has one",
    (
        "diff.py",
        "diff_lines",
        "assert item.old is not None and item.new is not None",
        "'and' -> 'or'",
    ): "every pair has both texts, so the assert never fails either way",
    (
        "enumerate.py",
        "cases",
        "waiting: list[tuple[int, int, tuple[int, ...], int]] = [(rank, tie, start, -1)]",
        "'1' -> '2'",
    ): "any negative place means none moved: it is only compared with 0 and raised to 0",
    (
        "enumerate.py",
        "_places_by_replay",
        "places = [0] * len(values)",
        "'0' -> '1'",
    ): "every entry is set in the loop that follows",
    (
        "evaluate.py",
        "_Values.comparison",
        "result: object = True",
        "'True' -> 'False'",
    ): "a comparison has at least one step, which sets result",
    (
        "compare.py",
        "_whole_number_notes",
        "_, findings = _search(pair, {**lists, key: whole}, 1)",
        "'1' -> '2'",
    ): "the note shows only the first witness, the simplest either way",
    (
        "parse.py",
        "Use",
        "repr=False,",
        "'False' -> 'True'",
    ): "a Use is never printed in an answer",
    (
        "parse.py",
        "Use",
        "compare=False,",
        "'False' -> 'True'",
    ): "Flipline never compares or hashes a Use or a Node that holds one",
    (
        "match.py",
        "_clear_best",
        "if limit < MIN_RATIO > first:  # both under it",
        "'<' -> '<='",
    ): "a limit is 2s/t + 1e-9, which is never exactly 0.6 for a text under 5 MB",
    (
        "history.py",
        "Repository.file_history",
        "continue",
        "'continue' -> 'break'",
    ): "the -z output has an empty field only at its end",
}


@dataclass(frozen=True)
class Mutant:
    file: str
    line: int
    start: int
    end: int
    before: str
    after: str
    scope: str  # the function or class it is in, such as `Blame.shown`
    in_function: bool

    @property
    def change(self) -> str:
        return f"{self.before!r} -> {self.after!r}"

    def key(self, source: str) -> tuple[str, str, str, str]:
        line = source.splitlines()[self.line - 1].strip()
        return (self.file, self.scope, line, self.change)


class Places:
    """Turns ast's (line, byte column) and tokenize's (line, column) into offsets."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.lines = text.splitlines(keepends=True)
        self.starts = [0]
        for line in self.lines:
            self.starts.append(self.starts[-1] + len(line))
        reader = io.StringIO(text).readline
        self.tokens = [
            (self.char(*token.start), self.char(*token.end), token)
            for token in tokenize.generate_tokens(reader)
            if token.type in (tokenize.OP, tokenize.NAME, tokenize.NUMBER)
        ]
        self.token_starts = [start for start, _, _ in self.tokens]

    def char(self, line: int, column: int) -> int:
        return self.starts[line - 1] + column

    def node_start(self, node: ast.AST) -> int:
        line = self.lines[node.lineno - 1]  # type: ignore[attr-defined]
        column = len(line.encode()[: node.col_offset].decode())  # type: ignore[attr-defined]
        return self.char(node.lineno, column)  # type: ignore[attr-defined]

    def node_end(self, node: ast.AST) -> int:
        line = self.lines[node.end_lineno - 1]  # type: ignore[attr-defined]
        column = len(line.encode()[: node.end_col_offset].decode())  # type: ignore[attr-defined]
        return self.char(node.end_lineno, column)  # type: ignore[attr-defined]

    def between(self, low: int, high: int) -> list[tokenize.TokenInfo]:
        """The tokens from low to high that aren't brackets."""
        first = bisect.bisect_left(self.token_starts, low)
        found = []
        for start, end, token in self.tokens[first:]:
            if end > high:
                break
            if token.string not in "()":
                found.append(token)
        return found

    def span(self, tokens: list[tokenize.TokenInfo]) -> tuple[int, int]:
        return self.char(*tokens[0].start), self.char(*tokens[-1].end)

    def line_of(self, offset: int) -> int:
        return bisect.bisect_right(self.starts, offset)


def skipped_nodes(tree: ast.AST) -> set[int]:
    """Ids of the nodes in annotations, decorators, f-strings, `strict=` and the
    `__main__` guard."""
    roots: list[ast.AST] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.arg | ast.AnnAssign) and node.annotation:
            roots.append(node.annotation)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.returns:
            roots.append(node.returns)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            roots.extend(node.decorator_list)
        # zip's strict= only checks that the lengths match, which they always do.
        if isinstance(node, ast.keyword) and node.arg == "strict":
            roots.append(node.value)
        elif isinstance(node, ast.JoinedStr) or (
            isinstance(node, ast.If) and "__main__" in ast.unparse(node.test)
        ):
            roots.append(node)
    return {id(inner) for root in roots for inner in ast.walk(root)}


def mutants_of(file: str, text: str) -> Iterator[Mutant]:
    tree = ast.parse(text)
    places = Places(text)
    skip = skipped_nodes(tree)

    scopes = sorted(_scopes(tree, places), key=lambda s: s[1] - s[0])

    def make(start: int, end: int, after: str) -> Mutant:
        scope, in_function = next(
            ((name, f) for low, high, name, f in scopes if low <= start < high),
            ("", False),
        )
        line = places.line_of(start)
        return Mutant(
            file, line, start, end, text[start:end], after, scope, in_function
        )

    for node in ast.walk(tree):
        if id(node) in skip:
            continue
        if isinstance(node, ast.Compare):
            left = node.left
            for op, right in zip(node.ops, node.comparators, strict=True):
                tokens = places.between(places.node_end(left), places.node_start(right))
                yield make(*places.span(tokens), SWAPS[type(op)])
                left = right
        elif isinstance(node, ast.BoolOp):
            other = "or" if isinstance(node.op, ast.And) else "and"
            spans = [
                places.span(
                    places.between(places.node_end(left), places.node_start(right))
                )
                for left, right in zip(node.values, node.values[1:], strict=False)
            ]
            yield make(spans[0][0], spans[-1][1], _swap_all(text, spans, other))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Sub):
            tokens = places.between(
                places.node_end(node.left), places.node_start(node.right)
            )
            yield make(*places.span(tokens), "-" if tokens[0].string == "+" else "+")
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            start = places.node_start(node)
            after = bisect.bisect_right(places.token_starts, start)
            yield make(start, places.token_starts[after], "")
        elif isinstance(node, ast.If | ast.While | ast.IfExp):
            start, end = places.node_start(node.test), places.node_end(node.test)
            yield make(start, end, f"not ({text[start:end]})")
        elif isinstance(node, ast.Constant) and type(node.value) is int:
            start, end = places.node_start(node), places.node_end(node)
            yield make(start, end, str(node.value + 1))
        elif isinstance(node, ast.Constant) and type(node.value) is bool:
            start, end = places.node_start(node), places.node_end(node)
            yield make(start, end, str(not node.value))
        elif isinstance(node, ast.Break | ast.Continue):
            start, end = places.node_start(node), places.node_end(node)
            yield make(
                start, end, "continue" if isinstance(node, ast.Break) else "break"
            )


def _swap_all(text: str, spans: list[tuple[int, int]], other: str) -> str:
    """The text from the first operator to the last, with each operator swapped.

    One mutant for the whole chain: `a and b and c` becomes `a or b or c`.
    """
    out, at = [], spans[0][0]
    for low, high in spans:
        out += [text[at:low], other]
        at = high
    return "".join(out)


def _scopes(tree: ast.AST, places: Places) -> Iterator[tuple[int, int, str, bool]]:
    """The span and dotted name of every function and class, and if it's a function."""
    kinds = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef

    def walk(node: ast.AST, prefix: str) -> Iterator[tuple[int, int, str, bool]]:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, kinds):
                name = prefix + child.name
                function = not isinstance(child, ast.ClassDef)
                # A function's span is its body: default values run at import.
                first = child.body[0] if function else child
                start, end = places.node_start(first), places.node_end(child)
                yield start, end, name, function
                yield from walk(child, name + ".")
            else:
                yield from walk(child, prefix)

    return walk(tree, "")


def apply(text: str, mutant: Mutant) -> str:
    return text[: mutant.start] + mutant.after + text[mutant.end :]


def all_mutants(only: list[str]) -> list[Mutant]:
    found = []
    for path in sorted(PACKAGE.rglob("*.py")):
        file = path.relative_to(PACKAGE).as_posix()
        if only and file not in only:
            continue
        text = path.read_text(encoding="utf-8")
        for mutant in mutants_of(file, text):
            changed = apply(text, mutant)
            ast.parse(changed)  # a mutant that isn't Python is a bug in this script
            found.append(mutant)
    return sorted(found, key=lambda m: (m.file, m.start, m.after))


# ---- which tests run which line ----


def fingerprint(folders: tuple[str, ...] = ("src", "tests")) -> str:
    digest = hashlib.sha256()
    for folder in (ROOT / name for name in folders):
        for path in sorted(folder.rglob("*.py")):
            digest.update(path.relative_to(ROOT).as_posix().encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()


def test_files() -> list[str]:
    return sorted(
        p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("test_*.py")
    )


def map_one(test_file: str, folder: Path) -> Path:
    data = folder / (test_file.replace("/", "_") + ".coverage")
    env = {
        **os.environ,
        # The folder first: its sitecustomize.py maps the Pythons a test starts.
        "PYTHONPATH": os.pathsep.join(
            [str(folder), str(ROOT / "src"), str(ROOT / "scripts")]
        ),
        "PYTHONDONTWRITEBYTECODE": "1",
        "MUTANTS_DATA": str(data),
    }
    done = subprocess.run(
        [sys.executable, *PYTEST, "-p", "mutants_map", test_file],
        cwd=ROOT,
        env=env,
        capture_output=True,
        check=False,
    )
    # 1 is allowed: under coverage, on a busy computer, the tests that check how
    # long Flipline takes can fail. Only the lines they run matter here.
    if done.returncode not in (0, 1, 5):
        sys.exit(
            f"{test_file} fails without any mutant:\n{done.stdout.decode()[-3000:]}"
        )
    return data


def line_map(jobs: int) -> tuple[dict[str, dict[int, list[str]]], dict[str, float]]:
    """For each file of src/flipline, the tests that run each line, and each test's time.

    Lines run only while a module is imported get "" as their test.
    """
    import coverage

    key = fingerprint()
    cached = STORE / "map.json"
    if cached.exists():
        saved = json.loads(cached.read_text(encoding="utf-8"))
        if saved["fingerprint"] == key:
            lines = {
                file: {int(n): tests for n, tests in by_line.items()}
                for file, by_line in saved["lines"].items()
            }
            return lines, saved["times"]
    started = time.perf_counter()
    lines: dict[str, dict[int, set[str]]] = {}
    times: dict[str, float] = {}
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(jobs) as pool:
        from mutants_map import CHILD

        (Path(folder) / "sitecustomize.py").write_text(CHILD, encoding="utf-8")
        files = test_files()
        for data in pool.map(lambda f: map_one(f, Path(folder)), files):
            if not data.exists():
                continue
            times.update(json.loads(Path(str(data) + ".times").read_text("utf-8")))
            # The file of the test process, then one for each Python a test started.
            for found in [data, *Path(folder).glob(f"{data.name}.child.*")]:
                measured = coverage.CoverageData(basename=str(found))
                measured.read()
                for name in measured.measured_files():
                    path = Path(name).resolve()
                    if not path.is_relative_to(PACKAGE):
                        continue  # a copy of Flipline that a test made
                    file = path.relative_to(PACKAGE).as_posix()
                    by_line = lines.setdefault(file, {})
                    for number, tests in measured.contexts_by_lineno(name).items():
                        by_line.setdefault(number, set()).update(tests)
    print(f"mapped lines to tests in {time.perf_counter() - started:.0f} s", flush=True)
    result = {
        file: {n: sorted(tests) for n, tests in by_line.items()}
        for file, by_line in lines.items()
    }
    STORE.mkdir(exist_ok=True)
    cached.write_text(
        json.dumps({"fingerprint": key, "lines": result, "times": times}),
        encoding="utf-8",
    )
    return result, times


def tests_for(
    mutant: Mutant,
    lines: dict[str, dict[int, list[str]]],
    times: dict[str, float],
    fuzz: bool = False,
) -> list[str]:
    """Every test that runs the mutant's line, fastest first."""
    by_line = lines.get(mutant.file, {})
    found = {test for test in by_line.get(mutant.line, []) if test}
    # A line outside any function runs once, at import, under whichever test
    # imported the module first; every test that runs the module may need it.
    if mutant.line in by_line and (not found or not mutant.in_function):
        found = {test for tests in by_line.values() for test in tests if test}
    if not fuzz:
        found = {test for test in found if "fuzz" not in test.split("::")[0]}
    return sorted(found, key=lambda test: (times.get(test, 0.0), test))


# ---- running the mutants ----


def pick(tests: list[str], killers: Counter[str], most: int) -> list[str]:
    """At most `most` tests: first those that caught other mutants of the same file,
    the most often first, then the fastest."""
    first = sorted((t for t in tests if t in killers), key=lambda t: -killers[t])
    rest = [t for t in tests if t not in killers]
    return [*first, *rest][:most]


@dataclass(frozen=True)
class Outcome:
    mutant: Mutant
    tests: int
    result: str  # caught, timeout, missed, not run, error
    killer: str = ""  # the test that failed


def run_mutant(
    mutant: Mutant, tests: list[str], copies: "Queue[Path]", seconds: float
) -> Outcome:
    if not tests:
        return Outcome(mutant, 0, "not run")
    source = copies.get()
    try:
        file = source / "flipline" / mutant.file
        original = file.read_text(encoding="utf-8")
        file.write_text(apply(original, mutant), encoding="utf-8")
        arguments = source.parent / "tests.txt"
        # Absolute paths, as pytest runs in the copy's folder: a mutant may write
        # files there, such as `--emit-test` output, and none must land in the checkout.
        absolute = [f"{ROOT.as_posix()}/{test}" for test in tests]
        arguments.write_text("\n".join(absolute), encoding="utf-8")
        env = {
            **os.environ,
            "PYTHONPATH": os.pathsep.join([str(source), str(ROOT / "scripts")]),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        try:
            code, slow, output = run_tests(arguments, env, seconds)
            if slow:
                # A test failed only for taking too long, which a busy computer can
                # cause too: the mutant counts as caught only if that happens twice.
                code, slow, output = run_tests(arguments, env, seconds)
        finally:
            file.write_text(original, encoding="utf-8")
    finally:
        copies.put(source)
    # 2: a test module could not even be imported with the mutant in place; with -x,
    # pytest says so with 4.
    results = {-1: "timeout", 124: "timeout", 0: "missed", 1: "caught", 2: "caught"}
    result = results.get(code, "error")
    if code == 4 and "ERROR collecting" in output:
        result = "caught"
    if result == "error":
        STORE.mkdir(exist_ok=True)
        with (STORE / "errors.log").open("a", encoding="utf-8") as log:
            log.write(f"{mutant.file}:{mutant.line} {mutant.change}: exit {code}\n")
            log.write(output[-3000:] + "\n")
    found = re.search(r"^FAILED (\S+)", output, re.MULTILINE)
    killer = found[1] if found and result == "caught" else ""
    return Outcome(mutant, len(tests), result, killer)


def run_tests(
    arguments: Path, env: dict[str, str], seconds: float
) -> tuple[int, bool, str]:
    """Pytest's exit code, -1 for a timeout, whether a time limit failed the run, and
    pytest's output."""
    try:
        done = subprocess.run(
            [
                *(sys.executable, *PYTEST, "-p", "mutants_limit"),
                *("--rootdir", str(ROOT), "-x", f"@{arguments}"),
            ],
            cwd=arguments.parent,
            env=env,
            capture_output=True,
            check=False,
            timeout=seconds,
        )
    except subprocess.TimeoutExpired:
        return -1, False, ""
    output = done.stdout.decode(errors="replace")
    errors = [line for line in output.splitlines() if line.startswith("E ")]
    slow = bool(errors) and all(
        any(word in line for word in TIME_WORDS) for line in errors[:1]
    )
    return done.returncode, slow, output


class Saved:
    """Each mutant's result, kept in .mutants/ as it comes, so a stopped run can go on.

    A result counts while the file it changed is as it was, so a change to one file
    runs only that file's mutants again; `--fresh` runs all again.
    """

    def __init__(self, settings: str, fresh: bool, retry: bool) -> None:
        self.path = STORE / "results.jsonl"
        self.settings = settings
        self.results: dict[tuple[str, int, str], tuple[int, str]] = {}
        if fresh:
            self.path.unlink(missing_ok=True)
        if self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                kept = (
                    ("caught", "timeout") if retry else ("caught", "timeout", "missed")
                )
                same = row["fingerprint"] == self.key(row["file"])
                if same and row["result"] in kept:
                    where = (row["file"], row["start"], row["after"])
                    self.results[where] = (row["tests"], row["result"])
        else:
            STORE.mkdir(exist_ok=True)

    @functools.cache  # noqa: B019 - one Saved for each run
    def key(self, file: str) -> str:
        path = PACKAGE / file
        text = path.read_bytes() if path.is_file() else b""
        return hashlib.sha256(text).hexdigest() + self.settings

    def get(self, mutant: Mutant) -> Outcome | None:
        found = self.results.get((mutant.file, mutant.start, mutant.after))
        return Outcome(mutant, *found) if found else None

    def put(self, outcome: Outcome) -> None:
        m = outcome.mutant
        row = {
            "fingerprint": self.key(m.file),
            "file": m.file,
            "start": m.start,
            "after": m.after,
            "tests": outcome.tests,
            "result": outcome.result,
        }
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(row) + "\n")


def make_copies(folder: Path, jobs: int) -> "Queue[Path]":
    copies: Queue[Path] = Queue()
    for number in range(jobs):
        source = folder / str(number) / "src"
        shutil.copytree(
            ROOT / "src",
            source,
            ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"),
        )
        copies.put(source)
    return copies


def main() -> int:
    parser = argparse.ArgumentParser(description="Do the tests notice small changes?")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    parser.add_argument(
        "--most",
        type=int,
        default=MOST,
        metavar="N",
        help=f"run at most N tests for each mutant (default {MOST}, 0: all)",
    )
    parser.add_argument("--only", nargs="*", default=[], help="files in src/flipline")
    parser.add_argument("--list", action="store_true", help="list mutants, run nothing")
    parser.add_argument(
        "--sample", type=int, metavar="N", help="run N mutants picked at random"
    )
    parser.add_argument("--seed", type=int, default=0, help="seed for --sample")
    parser.add_argument("--out", type=Path, help="write every mutant's result here")
    parser.add_argument("--fresh", action="store_true", help="forget earlier results")
    parser.add_argument(
        "--retry", action="store_true", help="run the missed mutants again"
    )
    parser.add_argument(
        "--recheck",
        action="store_true",
        help="run a mutant the first tests miss with all its tests",
    )
    parser.add_argument(
        "--fuzz", action="store_true", help="also run the tests/test_*fuzz*.py files"
    )
    options = parser.parse_args()
    mutants = all_mutants(options.only)
    whole = not options.only and not options.sample
    if options.sample and options.sample < len(mutants):
        picked = random.Random(options.seed).sample(mutants, options.sample)
        mutants = sorted(picked, key=lambda m: (m.file, m.start, m.after))
    texts = {m.file: (PACKAGE / m.file).read_text(encoding="utf-8") for m in mutants}
    if options.list:
        for mutant in mutants:
            print(f"{mutant.file}:{mutant.line}  {mutant.change}")
        print(f"{len(mutants)} mutants")
        return 0
    started = time.perf_counter()
    lines, times = line_map(options.jobs)
    with (
        tempfile.TemporaryDirectory() as folder,
        # More threads than copies of src/: a thread waiting for its turn at Git
        # leaves its copy to a mutant that doesn't need Git.
        ThreadPoolExecutor(options.jobs * 2) as pool,
    ):
        copies = make_copies(Path(folder), options.jobs)

        killers: dict[str, Counter[str]] = {}
        lock = Lock()
        # Tests that make Git repositories mostly wait on git; many at once only
        # slow each other down.
        git = Semaphore(max(1, options.jobs // 2))

        def one(mutant: Mutant) -> Outcome:
            every = tests_for(mutant, lines, times, options.fuzz)
            with lock:
                found = killers.get(mutant.file, Counter())
                # The few mutants outside functions run all their module's tests,
                # since any of them may be the one that reads a constant.
                most = options.most if mutant.in_function else 0
                tests = pick(every, found, most or len(every))
            outcome = run_some(mutant, tests)
            if (
                options.recheck
                and outcome.result == "missed"
                and len(tests) < len(every)
            ):
                # Missed means that no test that runs the line catches it.
                outcome = run_some(mutant, every)
            return outcome

        def run_some(mutant: Mutant, tests: list[str]) -> Outcome:
            # A backstop: mutants_limit ends a run as soon as one test loops.
            seconds = min(1800, 60 + 3 * sum(times.get(test, 0.0) for test in tests))
            if not any(test.startswith("tests/git/") for test in tests):
                return run_mutant(mutant, tests, copies, seconds)
            with git:
                return run_mutant(mutant, tests, copies, seconds)

        settings = f" most {options.most}" * bool(options.most) + " fuzz" * options.fuzz
        saved = Saved(settings, fresh=options.fresh, retry=options.retry)
        known = {m: saved.get(m) for m in mutants}
        for m, outcome in known.items():
            # A mutant missed by only some of its tests still needs the rest.
            every = len(tests_for(m, lines, times, options.fuzz))
            short = outcome and outcome.result == "missed" and outcome.tests < every
            if options.recheck and short:
                known[m] = None
        waiting = [pool.submit(one, m) for m in mutants if known[m] is None]
        if len(waiting) < len(mutants):
            print(f"{len(mutants) - len(waiting)} mutants already run", flush=True)
        for done, future in enumerate(as_completed(waiting), 1):
            outcome = future.result()
            saved.put(outcome)
            if outcome.killer:
                with lock:
                    killers.setdefault(outcome.mutant.file, Counter())[
                        outcome.killer
                    ] += 1
            known[outcome.mutant] = outcome
            if done % 100 == 0:
                took = time.perf_counter() - started
                print(f"{done} of {len(waiting)} mutants run, {took:.0f} s", flush=True)
        outcomes = [known[m] for m in mutants]
    missed, equivalent = [], []
    for outcome in outcomes:
        if outcome.result not in ("missed", "not run", "error"):
            continue
        key = outcome.mutant.key(texts[outcome.mutant.file])
        (equivalent if key in EQUIVALENT else missed).append((outcome, key))
    caught = sum(o.result in ("caught", "timeout") for o in outcomes)
    for outcome, key in missed:
        m = outcome.mutant
        why = (
            "no test runs this line"
            if outcome.result == "not run"
            else "pytest failed to run, see .mutants/errors.log"
            if outcome.result == "error"
            else f"{outcome.tests} tests run this line"
        )
        print(
            f"MISSED  {m.file}:{m.line}  {m.change}  in  {key[1] or 'module'}: {key[2]}  ({why})"
        )
    for outcome, key in equivalent:
        m = outcome.mutant
        print(f"same    {m.file}:{m.line}  {m.change}: {EQUIVALENT[key]}")
    stale = set(EQUIVALENT) - {key for _, key in equivalent}
    if whole:
        for key in sorted(stale):
            print(f"stale   EQUIVALENT entry no longer missed: {key}")
    took = time.perf_counter() - started
    summary = (
        f"{caught} of {len(mutants)} mutants caught, {len(equivalent)} give the same "
        f"answers, {len(missed)} missed"
    )
    print(f"{summary}, in {took:.0f} s")
    if options.out:
        write_results(options.out, outcomes, texts, summary)
    return 1 if missed or (stale and whole) else 0


def write_results(
    path: Path, outcomes: list[Outcome], texts: dict[str, str], summary: str
) -> None:
    """One line for each mutant: what became of it, where, the change and the line."""
    words = {"caught": "caught", "timeout": "loops", "missed": "MISSED"}
    rows = []
    for outcome in outcomes:
        m = outcome.mutant
        key = m.key(texts[m.file])
        word = words.get(outcome.result, "MISSED")
        if key in EQUIVALENT and word == "MISSED":
            word = "same"
        row = f"{word:<7} {m.file}:{m.line}  {m.change}  in  {key[1] or 'module'}: {key[2]}"
        if word == "same":
            row += f"  ({EQUIVALENT[key]})"
        rows.append(row)
    head = [
        "# Every mutant of src/flipline and whether the tests caught it.",
        "# Made by: python3 scripts/mutants.py --out docs/mutants.txt",
        "# Each mutant ran up to 40 of the tests that run its line, the fuzz tests left",
        "# out; one outside any function ran every test of its module.",
        "# caught: a test failed. loops: a test ran over a minute.",
        "# MISSED: every test it ran passed.",
        "# same: gives the same answers as the real code (reason in brackets).",
        f"# {summary}.",
    ]
    path.write_text("\n".join([*head, *rows]) + "\n", encoding="utf-8")


def logged_main() -> int:
    """main, with how the run ended written to .mutants/run.log."""
    STORE.mkdir(exist_ok=True)
    with (STORE / "run.log").open("a", encoding="utf-8") as log:
        log.write(f"{time.ctime()} started {sys.argv[1:]}\n")
    ended = "ended with an error"
    try:
        code = main()
        ended = f"ended with exit code {code}"
        return code
    except BaseException as error:
        ended = f"stopped by {error!r}"
        raise
    finally:
        with (STORE / "run.log").open("a", encoding="utf-8") as log:
            log.write(f"{time.ctime()} {ended}\n")


if __name__ == "__main__":
    sys.exit(logged_main())
