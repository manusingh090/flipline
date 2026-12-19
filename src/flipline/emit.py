"""A pytest file with one test per shown witness (SPEC.md 5.7)."""

import builtins
from collections.abc import Sequence
from typing import Final

from flipline.verdicts import Err, Outcome, Witness
from flipline.witness import FALSE_CLASS, evaluation, holds_false_object

_TAKEN: Final = frozenset(
    {"types", "N", "pytest", "bool", "float", "object", "set", "range"}
)

_HEADER: Final = '''"""Regression tests written by `flipline check`, one per witness it showed."""

import types

import pytest

N = types.SimpleNamespace
'''


def regression_tests(old: str, new: str, witnesses: Sequence[Witness]) -> str:
    """Return a pytest file asserting both outcomes on each witness, as found."""
    uses_false = any(holds_false_object(witness.values) for witness in witnesses)
    tests = [_HEADER + FALSE_CLASS + "\n" if uses_false else _HEADER]
    for number, witness in enumerate(witnesses, start=1):
        error_names = {
            outcome.type_name
            for outcome in (witness.old, witness.new)
            if isinstance(outcome, Err)
        }
        taken = _TAKEN | error_names | ({"F"} if uses_false else set())
        assigned, old_text = evaluation(old, witness.values, taken)
        _, new_text = evaluation(new, witness.values, taken)
        statements = [
            *assigned,
            *_asserted(old_text, witness.old),
            *_asserted(new_text, witness.new),
        ]
        body = "".join(f"    {statement}\n" for statement in statements)
        tests.append(f"\ndef test_witness_{number}() -> None:\n{body}")
    return "\n".join(tests)


def _asserted(expression: str, outcome: Outcome) -> list[str]:
    # Only the first line of a statement is indented: the rest is inside brackets,
    # where indentation means nothing but would change a multi-line text literal.
    if not isinstance(outcome, Err):
        return [f"assert bool({expression}) is {outcome.value}"]
    if _is_builtin_error(outcome.type_name):
        return [f"with pytest.raises({outcome.type_name}):\n        bool({expression})"]
    return [
        f"with pytest.raises(Exception) as caught:\n        bool({expression})",
        f"assert caught.type.__name__ == {outcome.type_name!r}",
    ]


def _is_builtin_error(name: str) -> bool:
    found = getattr(builtins, name, None)
    return isinstance(found, type) and issubclass(found, BaseException)
