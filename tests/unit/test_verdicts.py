from dataclasses import FrozenInstanceError

import pytest

from flipline.verdicts import Err, Ok, Value, Verdict, Witness


def test_outcomes_compare_by_content() -> None:
    assert Ok(True) == Ok(True)
    assert Ok(True) != Ok(False)
    assert Err("KeyError") == Err("KeyError")
    assert Err("KeyError") != Err("TypeError")


@pytest.mark.parametrize(
    ("instance", "field"),
    [
        (Value(18, "18", 1), "py"),
        (Ok(True), "value"),
        (Err("KeyError"), "type_name"),
        (Witness({}, Ok(True), Ok(False), "boundary"), "label"),
        (Verdict("SAME", None, (), None), "kind"),
    ],
)
def test_types_are_frozen(instance: object, field: str) -> None:
    with pytest.raises(FrozenInstanceError):
        setattr(instance, field, None)


def test_verdict_defaults() -> None:
    verdict = Verdict("SAME", None, (), None)
    assert verdict.witnesses == ()
    assert verdict.cases_checked is None
    assert verdict.notes == ()
