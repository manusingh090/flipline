"""`blame`: follow one condition back through history with one case (SPEC.md 8)."""

import re
from dataclasses import dataclass, field
from typing import Final, Literal

from flipline.case import (
    Case,
    check_needed,
    check_used,
    missing_names,
    names_in,
    parse_case,
)
from flipline.errors import FliplineError, GitError, InputError, Undecided, Unsupported
from flipline.evaluate import MissingValue, evaluate_concrete, unknown_calls
from flipline.history import Commit, Repository, Version
from flipline.match import (
    DoesNotParse,
    Found,
    Rewritten,
    Source,
    by_function,
    follow,
    read,
)
from flipline.parse import normalised_text, parse
from flipline.verdicts import Outcome
from flipline.witness import outcome_text

MAX_COMMITS: Final = 2000
TRUNCATED: Final = "history truncated, run git fetch --unshallow"

# "introduced" is any start of the condition; its reason may be `possibly rewritten`.
StopKind = Literal["introduced", "UNKNOWN", "UNSUPPORTED", "end"]


@dataclass(frozen=True)
class Row:
    """The tracked condition in one version of the file, and its answer."""

    version: Version
    line: int
    text: str
    outcome: Outcome


@dataclass(frozen=True)
class Stop:
    """Why the walk ended; `commit` is where it ended, if it got that far."""

    kind: StopKind
    reason: str
    commit: Commit | None = None


@dataclass(frozen=True)
class Shown:
    row: Row
    flipped: bool
    introduced: bool


@dataclass
class Blame:
    path: str
    line: int
    case: Case
    stop: Stop
    rows: list[Row] = field(default_factory=list)

    @property
    def flips(self) -> int:
        return sum(
            newer.outcome != older.outcome
            for newer, older in zip(self.rows, self.rows[1:])
        )

    def shown(self) -> list[Shown]:
        """Rows where the text or the answer changed, and the oldest row."""
        shown = []
        for index, row in enumerate(self.rows):
            if index + 1 == len(self.rows):
                introduced = self.stop.kind == "introduced"
                shown.append(Shown(row, False, introduced))
                continue
            older = self.rows[index + 1]
            flipped = row.outcome != older.outcome
            if flipped or row.text != older.text:
                shown.append(Shown(row, flipped, False))
        return shown

    @property
    def exit_code(self) -> int:
        if self.flips:
            return 1
        return {"UNSUPPORTED": 4, "UNKNOWN": 3}.get(self.stop.kind, 0)


def _line_count(data: bytes) -> int:
    # Python ends a line at \r\n, \r or \n; a last line needs no end.
    ends = len(re.findall(rb"\r\n|\r|\n", data))
    return ends + (1 if data and not data.endswith((b"\n", b"\r")) else 0)


def blame(repo: str, location: str, case_text: str, rev: str) -> Blame:
    """Run the walk of SPEC.md section 8 for the condition at FILE:LINE."""
    path, line = parse_location(location)
    case = parse_case(case_text)
    repository = Repository(repo)
    commit = repository.commit(rev)
    blob = repository.blob(commit.full, path)
    if blob is None:
        raise GitError(f"{path} is not in {rev}{_path_hint(repository, commit, path)}")
    if repository.is_folder(blob):
        raise GitError(f"{path} is a folder in {rev}, not a file")
    data = repository.show(blob)
    try:
        source = read(data)
    except DoesNotParse as error:
        raise InputError(
            f"{path} does not parse at line {error.line}, so line {line} has no condition"
        ) from None
    target = [found for found in source.conditions if found.line == line]
    if not target:
        lines = _line_count(data)
        if line > lines:
            raise InputError(f"line {line} is past the end of {path} ({lines} lines)")
        raise InputError(f"no if, elif or while keyword at line {line} of {path}")
    check_needed(case, target[0].text)
    if repository.is_shallow():
        check_used(case, names_in(target[0].text))
        return Blame(path, line, case, Stop("UNKNOWN", TRUNCATED))
    versions = repository.file_history(commit.full, path, MAX_COMMITS + 1)
    walk = _Walk(repository, case)
    stop = walk.run(target[0], source, versions)
    # Only now is it known which names the older versions use.
    check_used(case, names_in(target[0].text) | walk.names)
    return Blame(path, line, case, stop, walk.rows)


def parse_location(location: str) -> tuple[str, int]:
    path, colon, number = location.rpartition(":")
    whole = number.isascii() and number.isdigit() and len(number) <= 18
    if not (colon and path and whole and int(number) >= 1):
        raise InputError(f"expected FILE:LINE with a line from 1, got {location}")
    path = path.replace("\\", "/").removeprefix("./")
    return path, int(number)


class _Walk:
    def __init__(self, repository: Repository, case: Case) -> None:
        self.repository = repository
        self.case = case
        self.rows: list[Row] = []
        self.names: set[str] = set()
        self.sources: dict[str, Source | DoesNotParse] = {}

    def run(self, tracked: Found, newer: Source, versions: list[Version]) -> Stop:
        for version in versions[:MAX_COMMITS]:
            older = self._source(version)
            if isinstance(older, Stop):
                return older
            short = version.commit.short
            if tracked.function not in older.functions:
                return Stop("UNKNOWN", f"condition moved at {short}", version.commit)
            found = follow(
                tracked,
                by_function(newer.conditions).get(tracked.function, []),
                by_function(older.conditions).get(tracked.function, []),
            )
            if found == "introduced":
                return Stop("introduced", "introduced", version.commit)
            if isinstance(found, Rewritten):
                reason = "possibly rewritten"
                if len(found.unpaired) == 1:
                    reason += f" from: {found.unpaired[0]}"
                return Stop("introduced", reason, version.commit)
            if found == "ambiguous":
                reason = f"ambiguous condition match at {short}"
                return Stop("UNKNOWN", reason, version.commit)
            if found.text != tracked.text:
                self.names |= names_in(found.text)
            outcome = self._evaluate(found.text, version.commit)
            if isinstance(outcome, Stop):
                return outcome
            self.rows.append(Row(version, found.line, found.text, outcome))
            tracked, newer = found, older
        if len(versions) > MAX_COMMITS:
            return Stop("end", f"stopped after {MAX_COMMITS} commits")
        return Stop("introduced", "introduced")

    def _source(self, version: Version) -> Source | Stop:
        short = version.commit.short
        if version.blob is None:
            return Stop("end", f"file not present at {short}", version.commit)
        if version.blob not in self.sources:
            try:
                self.sources[version.blob] = read(self.repository.show(version.blob))
            except DoesNotParse as error:
                self.sources[version.blob] = error
        found = self.sources[version.blob]
        if isinstance(found, DoesNotParse):
            reason = f"file does not parse at line {found.line} at {short}"
            return Stop("UNKNOWN", reason, version.commit)
        return found

    def _evaluate(self, text: str, commit: Commit) -> Outcome | Stop:
        try:
            condition = parse(text)
        except (Unsupported, FliplineError) as error:
            return Stop(
                "UNSUPPORTED", f"unsupported at {commit.short}: {error}", commit
            )
        calls = dict.fromkeys(
            normalised_text(condition.source, call)
            for call in unknown_calls(condition.tree)
        )
        unanswered = [call for call in calls if call not in self.case.answers]
        if unanswered:
            reason = f"needs an answer for {', '.join(unanswered)} at {commit.short}"
            return Stop("UNKNOWN", reason, commit)
        missing = missing_names(self.case, condition.tree)
        if missing:
            reason = f"needs a value for {', '.join(missing)} at {commit.short}"
            return Stop("UNKNOWN", reason, commit)
        try:
            return evaluate_concrete(condition, self.case.values, self.case.answers)
        except MissingValue as error:
            return Stop("UNKNOWN", f"needs {error.text} at {commit.short}", commit)
        except Undecided as error:
            return Stop("UNKNOWN", f"{error.reason} at {commit.short}", commit)


def blame_lines(result: Blame) -> list[str]:
    """The timeline as printed in SPEC.md section 8, then the reason it stopped."""
    shown = result.shown()
    width = max([5, *(len(outcome_text(item.row.outcome)) for item in shown)])
    lines = []
    for item in shown:
        remark = "<- answer flipped" if item.flipped else ""
        remark = result.stop.reason if item.introduced else remark
        commit = item.row.version.commit
        answer = outcome_text(item.row.outcome).ljust(width)
        lines.append(f"{commit.date}  {commit.short}  {answer}   {remark}".rstrip())
    stop = result.stop
    if stop.kind == "UNKNOWN":
        lines.append(f"UNKNOWN: {stop.reason}")
    elif stop.kind != "introduced":
        lines.append(stop.reason)
    return lines


def blame_json(result: Blame) -> list[dict[str, object]]:
    """One item per shown row, then one for the reason the walk stopped."""
    shown = result.shown()
    witness = dict(result.case.texts)
    items = []
    for index, item in enumerate(shown):
        new = outcome_text(item.row.outcome)
        old = (
            outcome_text(shown[index + 1].row.outcome)
            if index + 1 < len(shown)
            else None
        )
        verdict = None if old is None else ("DIFFERENT" if item.flipped else "SAME")
        entry: dict[str, object] = {
            "label": None,
            "witness": witness,
            "old": old,
            "new": new,
            "replay": None,
        }
        items.append(
            _item(
                verdict,
                entry,
                result.stop.reason if item.introduced else None,
                item.row.version.path,
                item.row.line,
                item.row.version.commit,
            )
        )
    stop = result.stop
    if stop.kind != "introduced":
        verdict = stop.kind if stop.kind != "end" else None
        commit = stop.commit
        items.append(_item(verdict, None, stop.reason, result.path, None, commit))
    return items


def _item(
    verdict: str | None,
    entry: dict[str, object] | None,
    reason: str | None,
    path: str,
    line: int | None,
    commit: Commit | None,
) -> dict[str, object]:
    shown = entry or {}
    return {
        "verdict": verdict,
        "label": None,
        "witness": shown.get("witness"),
        "old": shown.get("old"),
        "new": shown.get("new"),
        "assumptions": [],
        "reason": reason,
        "replay": None,
        "cases_checked": None,
        "notes": [],
        "witnesses": [entry] if entry else [],
        "file": path,
        "line": line,
        "commit": commit.full if commit else None,
        "date": commit.date if commit else None,
    }


def _path_hint(repository: Repository, commit: Commit, path: str) -> str:
    # Paths start at the top of the repository, unlike `git blame` in a subfolder.
    prefix = repository.prefix()
    if prefix and repository.blob(commit.full, prefix + path) is not None:
        return f" (paths start at the top of the repository: {prefix}{path})"
    return ""
