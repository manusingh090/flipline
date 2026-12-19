"""`diff`: what a commit, or a range of commits, changed in its conditions (SPEC.md 7)."""

from dataclasses import dataclass, replace
from typing import Final, Literal

from flipline import compare
from flipline.errors import EXIT_INTERNAL, InputError
from flipline.history import Change, Commit, Repository
from flipline.match import DoesNotParse, Found, Source, by_function, pair, read
from flipline.report import verdict_json, verdict_lines, verified_json
from flipline.verdicts import Verdict
from flipline.verify import Verification, verify
from flipline.witness import outcome_text, shown_assignments

MAX_FILE_SIZE: Final = 5 * 1024 * 1024
_NOTHING: Final = Source((), frozenset())

ItemKind = Literal["pair", "removed", "added", "unknown", "skipped"]


@dataclass(frozen=True)
class Item:
    """One reported change; `line` is in the new version, or the old for `removed`."""

    kind: ItemKind
    file: str
    function: str | None = None
    line: int | None = None
    old: str | None = None
    new: str | None = None
    verdict: Verdict | None = None
    reason: str | None = None
    checks: tuple[Verification, ...] | None = None  # one per witness with `--verify`


@dataclass(frozen=True)
class Diff:
    commit: Commit
    items: list[Item]

    @property
    def exit_code(self) -> int:
        if not all(check.ok for item in self.items for check in item.checks or ()):
            return EXIT_INTERNAL  # a wrong witness is a bug in Flipline
        kinds = {item.verdict.kind for item in self.items if item.verdict}
        if any(item.kind in ("unknown", "skipped") for item in self.items):
            kinds.add("UNKNOWN")
        for kind, code in (("DIFFERENT", 1), ("MAYBE", 2), ("UNKNOWN", 3)):
            if kind in kinds:
                return code
        return 4 if "UNSUPPORTED" in kinds else 0


def parse_revisions(text: str) -> tuple[str | None, str]:
    """`COMMIT` gives (None, COMMIT); `REV1..REV2` gives both; anything else exits 64."""
    parts = text.split("..")
    if "..." in text or len(parts) > 2 or not all(parts):
        raise InputError(f"expected COMMIT or REV1..REV2, got {text!r}")
    if len(parts) == 1:
        return None, text
    return parts[0], parts[1]


def diff(repo: str, revisions: str) -> Diff:
    """Compare the conditions of two revisions, file by file."""
    first, second = parse_revisions(revisions)
    repository = Repository(repo)
    new = repository.commit(second)
    if first is None:
        parent = repository.first_parent(new)
        old = parent.full if parent else repository.empty_tree()
    else:
        old = repository.commit(first).full
    items: list[Item] = []
    for change in repository.changed_files(old, new.full):
        if (change.new_path or change.old_path or "").endswith(".py"):
            items += _file_items(repository, change)
    return Diff(new, items)


def verified(result: Diff) -> Diff:
    """Check every shown witness in plain Python, for `--verify`."""
    items = []
    for item in result.items:
        checks: tuple[Verification, ...] = ()
        if item.verdict is not None and item.old is not None and item.new is not None:
            checks = verify(item.verdict, item.old, item.new)
        items.append(replace(item, checks=checks))
    return replace(result, items=items)


def _file_items(repository: Repository, change: Change) -> list[Item]:
    path = change.new_path or change.old_path or ""
    sides = [
        repository.show(blob) if blob else b""
        for blob in (change.new_blob, change.old_blob)
    ]
    if any(len(data) > MAX_FILE_SIZE for data in sides):
        return [Item("skipped", path, reason="file too large")]
    sources = []
    for data, name in zip(sides, (change.new_path, change.old_path), strict=True):
        try:
            sources.append(read(data) if name else _NOTHING)
        except DoesNotParse as error:
            return [
                Item("skipped", path, reason=f"does not parse at line {error.line}")
            ]
    new_source, old_source = sources
    old_groups = by_function(old_source.conditions)
    new_groups = by_function(new_source.conditions)
    items: list[Item] = []
    for function in [*new_groups, *(f for f in old_groups if f not in new_groups)]:
        items += _function_items(
            path, function, old_groups.get(function, []), new_groups.get(function, [])
        )
    return items


def _function_items(
    path: str, function: str, old: list[Found], new: list[Found]
) -> list[Item]:
    pairing = pair(old, new)
    items = [
        _compared(path, function, before, after)
        for before, after in pairing.pairs
        if before.text != after.text
    ]
    items += [
        Item("unknown", path, function, reason=f"duplicate conditions: {text}")
        for text in sorted(pairing.duplicated)
    ]
    items += [
        Item("removed", path, function, f.line, old=f.text, reason=f"removed: {f.text}")
        for f in pairing.removed
    ]
    items += [
        Item("added", path, function, f.line, new=f.text, reason=f"added: {f.text}")
        for f in pairing.added
    ]
    if pairing.ambiguous:
        # One on each side is no choice between conditions, only an unclear edit.
        one_each = len(pairing.removed) == len(pairing.added) == 1
        reason = (
            "possibly rewritten, not compared"
            if one_each
            else "ambiguous condition match"
        )
        first = min((found.line for found in pairing.added), default=None)
        items.append(Item("unknown", path, function, first, reason=reason))
    return items


def _compared(path: str, function: str, before: Found, after: Found) -> Item:
    try:
        # Looked up on the module at each call, as `cli` does, so tests can replace it.
        verdict = compare.check(before.text, after.text)
    except InputError as error:
        verdict = Verdict("UNSUPPORTED", None, (), str(error))
    return Item("pair", path, function, after.line, before.text, after.text, verdict)


def diff_lines(result: Diff) -> list[str]:
    """The report of SPEC.md section 7, one block per item."""
    if not result.items:
        return ["no if, elif or while condition changed"]
    lines = []
    for item in result.items:
        file = _printable(item.file)
        if item.kind == "skipped":
            lines.append(f"{file}  skipped: {item.reason}")
            continue
        place = file if item.line is None else f"{file}:{item.line}"
        if item.kind == "removed":
            place = f"{file}  (old line {item.line})"
        lines.append(f"{place}  {item.function}")
        if item.kind == "pair" and item.verdict is not None:
            assert item.old is not None and item.new is not None
            shown = verdict_lines(item.verdict, item.old, item.new, item.checks)
            lines += [f"  old: {item.old}", f"  new: {item.new}"]
            # The replay is a whole program; the JSON form carries it.
            lines += [
                f"  {line}" for line in shown if not line.startswith("  replay: ")
            ]
        elif item.kind == "unknown":
            lines.append(f"  UNKNOWN: {item.reason}")
        else:
            lines.append(f"  {item.reason}")
    return lines


def github_lines(result: Diff) -> list[str]:
    """One GitHub workflow command for each condition to look at (SPEC.md 7)."""
    lines = []
    for item in result.items:
        found = _finding(item)
        if found is None:
            continue
        kind, message = found
        command = "warning" if kind == "DIFFERENT" else "notice"
        place = f"file={_property(item.file)}"
        if item.line is not None and item.kind != "skipped":
            place += f",line={item.line}"
        title = _property(f"Flipline: {kind}")
        lines.append(f"::{command} {place},title={title}::{_data(message)}")
    return lines


def _finding(item: Item) -> tuple[str, str] | None:
    """The verdict and message of an item worth a look; a SAME pair is none."""
    if item.kind == "skipped":
        return "UNKNOWN", f"skipped: {item.reason}"
    if item.kind == "unknown":
        return "UNKNOWN", f"{item.function}: {item.reason}"
    verdict = item.verdict
    if item.kind != "pair" or verdict is None or verdict.kind == "SAME":
        return None
    change = f"{item.old} -> {item.new}"
    witness = verdict.witness
    if witness is None:
        return verdict.kind, f"{change}: {verdict.reason}"
    differs = "differs" if verdict.kind == "DIFFERENT" else "may differ"
    outcomes = f"{outcome_text(witness.old)} -> {outcome_text(witness.new)}"
    values = shown_assignments(witness.values)
    return verdict.kind, f"{change} {differs} for {values} ({outcomes})"


def _data(text: str) -> str:
    # A line break would end the command, and the next line could be a command of
    # its own, written by whoever named the file or wrote the condition.
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _property(text: str) -> str:
    # In a property, `:` would end the list and `,` would start a new property.
    return _data(text).replace(":", "%3A").replace(",", "%2C")


def _printable(name: str) -> str:
    # A file name may hold line breaks and terminal codes, which could fake a report.
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in name)


def diff_json(result: Diff) -> list[dict[str, object]]:
    """One object per item: the keys of SPEC.md 6.4, then file, line, commit, date."""
    items = []
    for item in result.items:
        if item.verdict is not None and item.old is not None and item.new is not None:
            keys = verdict_json(item.verdict, item.old, item.new, item.checks)
        else:
            verdict = "UNKNOWN" if item.kind in ("unknown", "skipped") else None
            keys = _no_verdict(verdict, item.reason)
            if item.checks is not None:
                keys |= verified_json(None)
        line = None if item.kind in ("removed", "skipped") else item.line
        items.append(
            {
                **keys,
                "file": item.file,
                "line": line,
                "commit": result.commit.full,
                "date": result.commit.date,
            }
        )
    return items


def _no_verdict(verdict: str | None, reason: str | None) -> dict[str, object]:
    return {
        "verdict": verdict,
        "label": None,
        "witness": None,
        "old": None,
        "new": None,
        "assumptions": [],
        "reason": reason,
        "replay": None,
        "cases_checked": None,
        "notes": [],
        "witnesses": [],
    }
