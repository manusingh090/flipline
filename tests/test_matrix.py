"""One test per row of the edge-case matrix in SPEC.md section 10."""

from pathlib import Path

from support import (
    Checked,
    check,
)

NAN = float("nan")


def assert_assumes(result: Checked, *parts: str) -> None:
    for part in parts:
        sentence = f"assumes {part} gives a fixed yes/no without error"
        assert any(sentence in text for text in result.data["assumptions"]), part
        assert sentence in result.text.out


def test_case_1_boundary(tmp_path: Path) -> None:
    check(
        "x > 18",
        "x >= 18",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="boundary",
        witness={"x": 18},
    )


def test_case_2_only_nan(tmp_path: Path) -> None:
    result = check(
        "not (age < 18 or banned)",
        "age >= 18 and not banned",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="NaN",
        witness={"age": NAN, "banned": False},
    )
    assert "only if age is NaN" in result.text.first_line


def test_case_3_de_morgan(tmp_path: Path) -> None:
    check("not (a and b)", "not a or not b", cwd=tmp_path, verdict="SAME")


def test_case_4_fraction_between_ints(tmp_path: Path) -> None:
    check(
        "0 < x < 1",
        "False",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="fraction",
        witness={"x": 0.5},
    )


def test_case_5_negated_comparison(tmp_path: Path) -> None:
    check(
        "x < 5",
        "not x >= 5",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="NaN",
        witness={"x": NAN},
    )


def test_case_6_self_equality(tmp_path: Path) -> None:
    check(
        "x == x",
        "True",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="NaN",
        witness={"x": NAN},
    )


def test_case_7_truthiness_or_none(tmp_path: Path) -> None:
    check("not x", "x is None", cwd=tmp_path, verdict="DIFFERENT", label="truthiness")


def test_case_8_truthiness_or_positive(tmp_path: Path) -> None:
    check("x", "x > 0", cwd=tmp_path, verdict="DIFFERENT")


def test_case_9_equality_or_identity(tmp_path: Path) -> None:
    check("x == 1", "x is True", cwd=tmp_path, verdict="DIFFERENT", witness={"x": 1})


def test_case_10_tuple_membership(tmp_path: Path) -> None:
    check("x in (1, 2)", "x == 1 or x == 2", cwd=tmp_path, verdict="SAME")


def test_case_11_guard_after_use(tmp_path: Path) -> None:
    result = check(
        "x is not None and x.flag",
        "x.flag and x is not None",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": None},
    )
    assert "AttributeError" in result.text.out


def test_case_12_regrouped_or(tmp_path: Path) -> None:
    check(
        "a and b or c",
        "a and (b or c)",
        cwd=tmp_path,
        verdict="DIFFERENT",
        witness={"a": False, "b": False, "c": True},
    )


def test_case_13_celery_brackets(tmp_path: Path) -> None:
    check(
        "not exchange or not routing_key and exchange_type == 'direct'",
        "(not exchange or not routing_key) and exchange_type == 'direct'",
        cwd=tmp_path,
        verdict="DIFFERENT",
    )


def test_case_14_django_batch_size(tmp_path: Path) -> None:
    check(
        "batch_size is not None and batch_size < 0",
        "batch_size is not None and batch_size <= 0",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="boundary",
        witness={"batch_size": 0},
    )


def test_case_15_same_unknown_call(tmp_path: Path) -> None:
    result = check(
        "is_valid(x) and y", "y and is_valid(x)", cwd=tmp_path, verdict="SAME"
    )
    assert_assumes(result, "is_valid(x)")


def test_case_16_other_unknown_call(tmp_path: Path) -> None:
    result = check("is_valid(x)", "is_ok(x)", cwd=tmp_path, verdict="MAYBE")
    assert_assumes(result, "is_valid(x)", "is_ok(x)")
