"""One test per row of the edge-case matrix in SPEC.md section 10."""

import re
import time
from pathlib import Path
from types import SimpleNamespace as N

import pytest
from support import (
    Checked,
    check,
    run_cli,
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


def test_case_17_mirrored_opaque_part(tmp_path: Path) -> None:
    result = check("a < b", "b > a", cwd=tmp_path, verdict="SAME")
    assert_assumes(result, "a < b")


def test_case_18_arithmetic_is_opaque(tmp_path: Path) -> None:
    result = check("x + y > 10", "x > 10", cwd=tmp_path, verdict="MAYBE")
    assert_assumes(result, "x + y > 10")


def test_case_19_walrus(tmp_path: Path) -> None:
    result = check("(n := 5) > 3", "True", cwd=tmp_path, verdict="UNSUPPORTED")
    assert ":=" in result.data["reason"]
    assert ":=" in result.text.out
    assert re.search(r"line 1, column \d+", result.text.out)


def test_case_20_over_budget(tmp_path: Path) -> None:
    names = [f"a{i}" for i in range(25)]
    old, new = " and ".join(names), " and ".join(reversed(names))
    started = time.monotonic()
    result = run_cli("check", old, new, cwd=tmp_path)
    assert time.monotonic() - started < 5
    assert result.code == 3
    assert result.first_line == f"UNKNOWN: over budget ({2**25} cases)"


def test_case_21_identical_text(tmp_path: Path) -> None:
    condition = "x > 18 and not data['banned']"
    check(condition, condition, cwd=tmp_path, verdict="SAME")


def test_case_22_deep_nesting(tmp_path: Path) -> None:
    result = check("not " * 5000 + "x", "x", cwd=tmp_path, verdict="UNSUPPORTED")
    assert "too deeply nested" in result.data["reason"]


@pytest.mark.parametrize(
    "condition",
    ["", "x <", "x\0 > 1"],
    ids=["empty", "syntax_error", "null_byte"],
)
def test_case_23_bad_input(tmp_path: Path, condition: str) -> None:
    for pair in ((condition, "x"), ("x", condition)):
        result = run_cli("check", *pair, cwd=tmp_path, via_stdin=True)
        assert result.code == 64
        assert re.search(r"error: .+ at line \d+, column \d+", result.text)


def test_case_24_int_steps(tmp_path: Path) -> None:
    check(
        "x < 5",
        "x <= 4",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="fraction",
        witness={"x": 4.5},
    )


def test_case_25_text_membership(tmp_path: Path) -> None:
    check('x == "a"', 'x in ("a",)', cwd=tmp_path, verdict="SAME")


def test_case_26_mirrored_comparison(tmp_path: Path) -> None:
    check("1 < x", "x > 1", cwd=tmp_path, verdict="SAME")


def test_case_27_int_and_float_literal(tmp_path: Path) -> None:
    check("x == 1", "x == 1.0", cwd=tmp_path, verdict="SAME")


def test_case_28_text_ordering_is_opaque(tmp_path: Path) -> None:
    result = check('s < "b"', 's <= "a"', cwd=tmp_path, verdict="MAYBE")
    assert len(result.data["assumptions"]) == 2


def test_case_29_lengths_are_whole(tmp_path: Path) -> None:
    check("len(x) > 3", "len(x) >= 4", cwd=tmp_path, verdict="SAME")


def test_case_30_substring_is_opaque(tmp_path: Path) -> None:
    result = check('x in "abc"', 'x == "a"', cwd=tmp_path, verdict="MAYBE")
    assert_assumes(result, "x in 'abc'")


def test_case_31_dict_key(tmp_path: Path) -> None:
    check(
        'data["event"] == "push"',
        'data["event"] != "pull"',
        cwd=tmp_path,
        verdict="DIFFERENT",
    )


def test_case_32_attribute_path(tmp_path: Path) -> None:
    check(
        "self.user.age > 18",
        "self.user.age >= 18",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="boundary",
        witness={"self": N(user=N(age=18))},
    )
