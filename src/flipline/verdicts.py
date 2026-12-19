"""Core types shared by every module, as fixed in SPEC.md section 9."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class Value:
    py: object
    replay: str
    rank: int


@dataclass(frozen=True)
class Ok:
    value: bool


@dataclass(frozen=True)
class Err:
    type_name: str


Outcome = Ok | Err


@dataclass(frozen=True)
class Witness:
    values: dict[str, Value]
    old: Outcome
    new: Outcome
    label: Literal[
        "crash",
        "missing key/attribute",
        "NaN",
        "fraction",
        "membership",
        "truthiness",
        "boundary",
    ]


@dataclass(frozen=True)
class Verdict:
    kind: Literal["SAME", "DIFFERENT", "MAYBE", "UNKNOWN", "UNSUPPORTED"]
    witness: Witness | None
    assumptions: tuple[str, ...]
    reason: str | None
    witnesses: tuple[Witness, ...] = ()
    cases_checked: int | None = None
    notes: tuple[str, ...] = ()
