"""One test per row of the edge-case matrix in SPEC.md section 10."""

import math
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace as N
from typing import Any

import pytest
from git_support import (
    Repo,
    assert_skipped,
    assert_timeline,
    json_items,
    module,
    reported_pairs,
)
from support import (
    FALSE_OBJECT,
    JSON_KEYS,
    Checked,
    F,
    assert_found_by_trying,
    check,
    is_nan,
    json_program,
    outcome,
    python_outcome,
    run_cli,
    run_emitted_test,
    run_replay,
    run_twice,
    same_value,
)

NAN = float("nan")


def assert_assumes(result: Checked, *parts: str) -> None:
    for part in parts:
        sentence = f"assumes {part} gives a fixed yes/no without error"
        assert any(sentence in text for text in result.data["assumptions"]), part
        assert sentence in result.text.out


def assert_mirrored(result: Checked, mirrored: str, normalised: str) -> None:
    """Section 3.1: a part written both ways also assumes both ways agree."""
    sentence = f"assumes {mirrored} gives the same answer as {normalised}"
    assert any(sentence in text for text in result.data["assumptions"]), sentence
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


def test_case_4_text_before_fraction(tmp_path: Path) -> None:
    result = check(
        "0 < x < 1",
        "False",
        "--witnesses",
        "2",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": "a"},
    )
    second = result.data["witnesses"][1]
    assert second["label"] == "fraction"
    assert same_value(second["witness"]["x"], 0.5)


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
        witness={"batch_size": False},
    )


def test_case_15_same_unknown_call(tmp_path: Path) -> None:
    result = check(
        "is_valid(x) and y", "y and is_valid(x)", cwd=tmp_path, verdict="SAME"
    )
    assert_assumes(result, "is_valid(x)")


STAND_IN_NOTE = "stand-in functions for {}, each returning the value shown"


def test_case_16_other_unknown_call(tmp_path: Path) -> None:
    # 5.4: each call is on one side only, so no function gets a stand-in.
    result = check("is_valid(x)", "is_ok(x)", cwd=tmp_path, verdict="MAYBE")
    assert_assumes(result, "is_valid(x)", "is_ok(x)")


def test_case_17_mirrored_opaque_part(tmp_path: Path) -> None:
    result = check("a < b", "b > a", cwd=tmp_path, verdict="SAME")
    assert_assumes(result, "a < b")
    assert_mirrored(result, "b > a", "a < b")
    assert len(result.data["assumptions"]) == 2


# Rows 18, 28, 30 and the `x < True` pair of 94: an opaque part and no unknown call,
# so 5.4 tries real values before MAYBE. SPEC.md does not list them, so the input is
# not named here; check() replays it and runs it in plain Python.
def test_case_18_arithmetic_found_by_trying(tmp_path: Path) -> None:
    result = check("x + y > 10", "x > 10", cwd=tmp_path, verdict="DIFFERENT")
    assert_found_by_trying(result)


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
    # 5,000 is also over the length limit (3.2), so either reason is right there.
    check("not " * 5000 + "x", "x", cwd=tmp_path, verdict="UNSUPPORTED")
    result = check("not " * 2000 + "x", "x", cwd=tmp_path, verdict="UNSUPPORTED")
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


def test_case_28_text_ordering_found_by_trying(tmp_path: Path) -> None:
    result = check('s < "b"', 's <= "a"', cwd=tmp_path, verdict="DIFFERENT")
    assert_found_by_trying(result)


def test_case_29_lengths_are_whole(tmp_path: Path) -> None:
    check("len(x) > 3", "len(x) >= 4", cwd=tmp_path, verdict="SAME")


def test_case_30_substring_found_by_trying(tmp_path: Path) -> None:
    result = check('x in "abc"', 'x == "a"', cwd=tmp_path, verdict="DIFFERENT")
    assert_found_by_trying(result)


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


def test_case_33_length_too_large(tmp_path: Path) -> None:
    started = time.monotonic()
    result = run_cli(
        "check", "len(x) > 10000000000", "len(x) >= 10000000001", cwd=tmp_path
    )
    assert time.monotonic() - started < 5
    assert result.code == 3
    assert result.first_line == "UNKNOWN: length too large"


def test_case_34_huge_float(tmp_path: Path) -> None:
    check("x > 1e308", "False", cwd=tmp_path, verdict="DIFFERENT")


def test_case_35_infinity(tmp_path: Path) -> None:
    check(
        "x > 100",
        "x > 100 and x < 1e400",
        cwd=tmp_path,
        verdict="DIFFERENT",
        witness={"x": math.inf},
    )


def test_case_36_two_attributes(tmp_path: Path) -> None:
    check(
        "user.age > 18 and user.active",
        "user.active and user.age >= 18",
        cwd=tmp_path,
        verdict="DIFFERENT",
        witness={"user": N(age=18, active=True)},
    )


def test_case_38_truthy_int(tmp_path: Path) -> None:
    check(
        "x < 5",
        "x or x < 5",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="boundary",
        witness={"x": 5},
    )


def test_case_39_identity_or_equality(tmp_path: Path) -> None:
    check("x is True", "x == True", cwd=tmp_path, verdict="DIFFERENT", witness={"x": 1})


def test_case_40_missing_key(tmp_path: Path) -> None:
    result = check(
        'data["a"] and data["b"]',
        'data["b"] and data["a"]',
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
    )
    outcomes = {str(result.data["old"]), str(result.data["new"])}
    assert "False" in outcomes
    assert any("KeyError" in text for text in outcomes)


def test_case_41_unhashable_in_set(tmp_path: Path) -> None:
    check(
        "x in {1, 2}",
        "x == 1 or x == 2",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": []},
    )


def test_case_42_call_with_other_argument(tmp_path: Path) -> None:
    result = check("is_valid(x)", "is_valid(y)", cwd=tmp_path, verdict="MAYBE")
    assert_assumes(result, "is_valid(x)", "is_valid(y)")


def test_case_44_neighbouring_floats(tmp_path: Path) -> None:
    check("x > 1.0", "x >= 1.0000000000000002", cwd=tmp_path, verdict="SAME")


def test_case_45_ints_past_2_to_53(tmp_path: Path) -> None:
    check(
        "x > 9007199254740993",
        "x >= 9007199254740994",
        cwd=tmp_path,
        verdict="SAME",
    )


def test_case_50_huge_condition(tmp_path: Path) -> None:
    started = time.monotonic()
    result = run_cli("check", "x" * 1_000_000, "x", cwd=tmp_path, via_stdin=True)
    assert time.monotonic() - started < 5
    assert result.code == 4
    assert result.first_line.startswith("UNSUPPORTED")
    assert "input too long" in result.out


def test_case_51_not_in_tuple(tmp_path: Path) -> None:
    check("x not in (1, 2)", "x != 1 and x != 2", cwd=tmp_path, verdict="SAME")


def test_case_52_not_in_set(tmp_path: Path) -> None:
    check("x not in {1, 2}", "not (x in {1, 2})", cwd=tmp_path, verdict="SAME")


@pytest.mark.parametrize(
    "new",
    ["x >= 18", "18 < x", "ready(x)", "(x := 1) > 18"],
    ids=["different", "same", "maybe", "unsupported"],
)
def test_case_53_check_json(tmp_path: Path, new: str) -> None:
    result = run_twice("check", "x > 18", new, "--json", cwd=tmp_path)
    assert list(result.json) == JSON_KEYS


def lacks(*names: str) -> Callable[[Any], bool]:
    def missing(value: Any) -> bool:
        present = value if isinstance(value, dict) else vars(value)
        return any(name not in present for name in names)

    return missing


@pytest.mark.parametrize(
    ("old", "new", "name", "expected"),
    [
        ("x < 5", "not x >= 5", "x", is_nan),
        ("x > 100", "x > 100 and x < 1e400", "x", lambda v: v == math.inf),
        ("x < 5", "x < 5 and x > -1e400", "x", lambda v: v == -math.inf),
        ("a.b > 1", "a.b >= 1", "a", lambda v: v == N(b=1)),
        ('d["k"] > 1', 'd["k"] >= 1', "d", lambda v: v == {"k": 1}),
        ("a.p and a.q", "a.q and a.p", "a", lacks("p", "q")),
        ('d["p"] and d["q"]', 'd["q"] and d["p"]', "d", lacks("p", "q")),
    ],
    ids=["nan", "inf", "minus_inf", "object", "dict", "no_attribute", "no_key"],
)
def test_case_55_replay(
    tmp_path: Path, old: str, new: str, name: str, expected: Callable[[Any], bool]
) -> None:
    # check() itself runs every printed replay with the current interpreter.
    result = check(old, new, cwd=tmp_path, verdict="DIFFERENT")
    assert expected(result.witness[name])


def test_case_56_internal_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from flipline import cli, compare

    def broken(*args: object, **kwargs: object) -> None:
        raise RuntimeError("broken on purpose")

    monkeypatch.setattr(compare, "check", broken)

    assert cli.main(["check", "x > 1", "x > 2"]) == 70
    quiet = "".join(capsys.readouterr())
    assert "internal error, please report" in quiet
    assert "Traceback" not in quiet

    assert cli.main(["check", "x > 1", "x > 2", "--debug"]) == 70
    debug = "".join(capsys.readouterr())
    assert "internal error, please report" in debug
    assert "Traceback" in debug
    assert "RuntimeError: broken on purpose" in debug


@pytest.mark.parametrize(
    "args",
    [
        ["frobnicate"],
        ["check", "x"],
        ["check", "x", "y", "--budget", "0"],
        ["check", "x", "y", "--budget", "-5"],
        ["check", "x", "y", "--budget", "abc"],
    ],
    ids=" ".join,
)
def test_case_57_bad_command(tmp_path: Path, args: list[str]) -> None:
    # The usage message and exit code of `python -m flipline` itself.
    result = run_cli(*args, cwd=tmp_path, new_process=True)
    assert result.code == 64
    assert "usage" in result.text.lower()


def test_case_69_two_labels(tmp_path: Path) -> None:
    result = check(
        "x < 5",
        "x <= 4 or x != x",
        "--witnesses",
        "5",
        cwd=tmp_path,
        verdict="DIFFERENT",
    )
    shown = result.data["witnesses"]
    assert [item["label"] for item in shown] == ["fraction", "NaN"]


@pytest.mark.parametrize("count", ["0", "21", "abc"])
def test_case_70_bad_witness_count(tmp_path: Path, count: str) -> None:
    result = run_cli("check", "x", "y", "--witnesses", count, cwd=tmp_path)
    assert result.code == 64


def test_case_71_every_witness_is_nan(tmp_path: Path) -> None:
    result = check(
        "x > 18",
        "not x <= 18",
        "--witnesses",
        "5",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="NaN",
    )
    shown = result.data["witnesses"]
    assert {item["label"] for item in shown} == {"NaN"}
    assert all("nan" in item["witness"]["x"] for item in shown)
    assert len({item["witness"]["x"] for item in shown}) == len(shown)


def test_case_72_witnesses_in_simplicity_order(tmp_path: Path) -> None:
    args = ["check", "x > 18", "x >= 18 or x == 0", "--witnesses", "3", "--json"]
    result = run_twice(*args, cwd=tmp_path)
    assert result.code == 1
    data = result.json
    # `==` adds False to the candidates (4.3), and False == 0. All three witnesses
    # are `boundary`, so 5.6 orders them by simplicity alone: bool, 0, then 18.
    assert [item["witness"]["x"] for item in data["witnesses"]] == ["False", "0", "18"]
    for key, value in data["witnesses"][0].items():
        assert data[key] == value


def test_case_75_emit_test(tmp_path: Path) -> None:
    emitted = tmp_path / "out.py"
    args = ["check", "x > 18", "x >= 18", "--emit-test", "out.py"]
    assert run_cli(*args, cwd=tmp_path).code == 1
    content = emitted.read_bytes()
    done = run_emitted_test(emitted)
    assert done.returncode == 0, done.stdout
    assert "1 passed" in done.stdout

    assert run_cli(*args, cwd=tmp_path).code == 64
    assert emitted.read_bytes() == content

    same = ["check", "not (a and b)", "not a or not b"]
    plain = run_cli(*same, cwd=tmp_path)
    result = run_cli(*same, "--emit-test", "out2.py", cwd=tmp_path)
    assert result.code == 0
    assert not (tmp_path / "out2.py").exists()
    # One extra line says why nothing was written.
    extra = len(result.text.splitlines()) - len(plain.text.splitlines())
    assert extra == 1


def test_case_77_split_chain(tmp_path: Path) -> None:
    check("0 < x < 1", "x > 0 and x < 1", cwd=tmp_path, verdict="SAME")


def test_case_78_length_of_bool(tmp_path: Path) -> None:
    check(
        "len(x) > 0",
        "x",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": False},
    )


def test_case_79_long_text_is_truthy(tmp_path: Path) -> None:
    check("len(x) > 3", "len(x) > 3 and x", cwd=tmp_path, verdict="SAME")


def test_case_80_tautology(tmp_path: Path) -> None:
    check("True", "x or not x", cwd=tmp_path, verdict="SAME")


def test_case_81_call_compared_with_ints(tmp_path: Path) -> None:
    result = check("obj.count() > 3", "obj.count() >= 4", cwd=tmp_path, verdict="MAYBE")
    note = "SAME if obj.count() returns whole numbers"
    assert any(note in text for text in result.data["notes"])
    assert note in result.text.out


def test_case_82_identity_with_int_is_opaque(tmp_path: Path) -> None:
    result = check("x is 5", "x == 5", cwd=tmp_path, verdict="MAYBE")
    assert_assumes(result, "x is 5")


def test_case_83_int_key(tmp_path: Path) -> None:
    check(
        "items[0] > 1",
        "items[0] >= 2",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="fraction",
        witness={"items": {0: 1.5}},
    )


def test_case_87_none_check_after_use(tmp_path: Path) -> None:
    check(
        "x is None or x < 5",
        "x < 5 or x is None",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": None},
    )


def test_case_88_length_or_truthiness(tmp_path: Path) -> None:
    result = check("len(x) > 0", "x", cwd=tmp_path, verdict="DIFFERENT", label="crash")
    assert "TypeError" in result.text.out


def test_case_91_negative_literals(tmp_path: Path) -> None:
    check(
        "x < -5",
        "x <= -6",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="fraction",
        witness={"x": -5.5},
    )


def test_case_92_attribute_then_key(tmp_path: Path) -> None:
    check(
        'self.user["x"] > 1',
        'self.user["x"] >= 2',
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="fraction",
        witness={"self": N(user={"x": 1.5})},
    )


def test_case_93_truthy_without_length(tmp_path: Path) -> None:
    check(
        "not x or len(x) > 0",
        "True",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": True},
    )


# Values of every kind: `x < None` raises TypeError for each in plain Python.
EVERY_KIND = [
    "False",
    "True",
    "0",
    "-1",
    "1.5",
    'float("nan")',
    'float("inf")',
    '""',
    '"a"',
    "None",
    "()",
    "(0,)",
    "[]",
    "[0]",
    "{}",
    '{"a": 1}',
    "N()",
    "N(a=1)",
]


def test_case_94_ordering_against_none_is_opaque(tmp_path: Path) -> None:
    # A tried value can only make the old side raise, and 5.4 counts only answers
    # that are both True or False, so the part stays a fixed yes/no.
    assert {python_outcome("x < None", {"x": text}) for text in EVERY_KIND} == {
        "TypeError"
    }
    result = check("x < None", "x == 1", cwd=tmp_path, verdict="MAYBE")
    assert_assumes(result, "x < None")
    assert len(result.data["assumptions"]) == 1


def test_case_94_ordering_against_true_found_by_trying(tmp_path: Path) -> None:
    result = check("x < True", "x == 1", cwd=tmp_path, verdict="DIFFERENT")
    assert_found_by_trying(result)


def test_case_95_mixed_chain(tmp_path: Path) -> None:
    # Section 3: `in` is outside the chain rule, and the middle operand `x` is a
    # reference, so the chain stands for `0 < x and x in (1, 2)`, with no part left
    # to assume. Ints rank before text and fractions (6.1), and 2 is the int of
    # smallest size on which the sides differ: 0 and below fail `0 < x`, 1 is in both.
    result = check(
        "0 < x in (1, 2)",
        "x == 1",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="membership",
        witness={"x": 2},
    )
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "True",
        "False",
    )
    assert result.data["assumptions"] == []


def test_case_96_none_inside_path(tmp_path: Path) -> None:
    result = check(
        "user.profile.age > 18",
        "user.profile is not None and user.profile.age > 18",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"user": N(profile=None)},
    )
    assert "AttributeError" in result.text.out


def test_case_97_zero_and_false(tmp_path: Path) -> None:
    check(
        "x == 0",
        "x == 0 and x is not False",
        cwd=tmp_path,
        verdict="DIFFERENT",
        witness={"x": False},
    )


def test_case_98_attribute_and_key(tmp_path: Path) -> None:
    result = check("x.a > 1", 'x["a"] > 1', cwd=tmp_path, verdict="UNSUPPORTED")
    assert re.search(r"\bx\b", result.data["reason"])


def test_case_100_json_without_witness(tmp_path: Path) -> None:
    unsupported = run_cli("check", "(n := 5) > 3", "True", "--json", cwd=tmp_path)
    same = run_cli(
        "check", "is_valid(x) and y", "y and is_valid(x)", "--json", cwd=tmp_path
    )
    assert (unsupported.code, same.code) == (4, 0)
    for data in (unsupported.json, same.json):
        assert list(data) == JSON_KEYS
        assert data["witnesses"] == []
        for key in ("witness", "old", "new", "label", "replay"):
            assert data[key] is None
    assert unsupported.json["assumptions"] == []
    assert unsupported.json["reason"]
    assert unsupported.json["cases_checked"] is None
    assert len(same.json["assumptions"]) == 1


def test_case_101_length_and_key(tmp_path: Path) -> None:
    result = check(
        "len(items) > 0 and items[0] > 1",
        "items[0] > 1",
        cwd=tmp_path,
        verdict="UNSUPPORTED",
    )
    assert "items" in result.data["reason"]


def test_case_102_cases_checked(tmp_path: Path) -> None:
    result = check("not (a and b)", "not a or not b", cwd=tmp_path, verdict="SAME")
    assert "checked 4 cases" in result.text.out
    assert result.data["cases_checked"] == 4


def test_case_103_notes_use_every_mismatch(tmp_path: Path) -> None:
    result = check(
        "x > 18 or x != x",
        "x >= 19",
        "--witnesses",
        "1",
        cwd=tmp_path,
        verdict="DIFFERENT",
    )
    assert len(result.data["witnesses"]) == 1
    assert result.data["notes"] == []
    assert "only for fractions" not in result.text.out
    assert "only if" not in result.text.out


def test_case_104_nan_note_with_one_witness(tmp_path: Path) -> None:
    result = check(
        "x < 5", "not x >= 5", "--witnesses", "1", cwd=tmp_path, verdict="DIFFERENT"
    )
    assert len(result.data["witnesses"]) == 1
    assert "only if x is NaN" in result.text.first_line
    assert any("only if x is NaN" in note for note in result.data["notes"])


def test_case_105_length_and_set(tmp_path: Path) -> None:
    check(
        "len(x) >= 0 and x in {1, 2}",
        "len(x) >= 0 and x in (1, 2)",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"x": []},
    )


def test_case_106_opaque_part_never_raises(tmp_path: Path) -> None:
    result = check("a < b and x", "x and b > a", cwd=tmp_path, verdict="SAME")
    assert_assumes(result, "a < b")
    assert_mirrored(result, "b > a", "a < b")
    assert len(result.data["assumptions"]) == 2


def test_case_108_speed(tmp_path: Path) -> None:
    # `is None` gives 5 candidates (4.3) and a bare name 2: 5**5 * 2**6 == 200,000.
    parts = [f"p{i} is None" for i in range(5)] + [f"a{i}" for i in range(6)]
    old, new = " and ".join(parts), " and ".join(reversed(parts))
    started = time.monotonic()
    full = run_cli("check", old, new, "--json", cwd=tmp_path)
    assert time.monotonic() - started < 20
    assert full.code == 0
    assert full.json["cases_checked"] == 200_000

    started = time.monotonic()
    early = run_cli("check", "x > 18", "x >= 18", cwd=tmp_path)
    assert time.monotonic() - started < 1
    assert early.code == 1


def test_case_109_stops_early(tmp_path: Path) -> None:
    result = check(
        "x > 18", "x >= 18", "--witnesses", "1", cwd=tmp_path, verdict="DIFFERENT"
    )
    # 17, 18, 19, -inf, inf, 0, NaN and "a" (4.1, 4.4).
    assert result.data["cases_checked"] < 8


def test_case_110_length_and_attribute(tmp_path: Path) -> None:
    result = check(
        "len(x) > 0 and x.a > 1",
        "len(x) > 0 and x.a > 2",
        cwd=tmp_path,
        verdict="UNSUPPORTED",
    )
    assert re.search(r"\bx\b", result.data["reason"])


def test_case_111_set_and_key(tmp_path: Path) -> None:
    result = check(
        'x[0] == "#" and x in {"b"}',
        'x[0] == "#" and x not in {"b"}',
        cwd=tmp_path,
        verdict="UNSUPPORTED",
    )
    assert re.search(r"\bx\b", result.data["reason"])


def test_case_113_int_past_every_float(tmp_path: Path) -> None:
    huge = 10**400
    check(
        f"x < {huge}",
        f"x <= {huge}",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="boundary",
        witness={"x": huge},
    )


@pytest.mark.parametrize(
    ("old", "new", "label", "outcomes"),
    [
        ("x.a and x", "x.a", "boundary", ("False", "True")),
        (
            "x is not None and not x and x.a and (x.b or True)",
            "x is not None and not x and x.a",
            "crash",
            ("AttributeError", "True"),
        ),
    ],
    ids=["alone", "missing_b"],
)
def test_case_114_object_that_counts_as_false(
    tmp_path: Path, old: str, new: str, label: str, outcomes: tuple[str, str]
) -> None:
    result = check(
        old,
        new,
        cwd=tmp_path,
        verdict="DIFFERENT",
        label=label,
        witness={"x": F(a=True)},
    )
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == outcomes
    assert FALSE_OBJECT in json_program(result.data["replay"])


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("x > 0 and x.real == 5", "x > 0 and False"),
        ('x == "ab" and x[0] == "a"', 'x == "ab" and False'),
    ],
    ids=["number", "text"],
)
def test_case_115_number_or_text_with_steps(tmp_path: Path, old: str, new: str) -> None:
    result = check(old, new, cwd=tmp_path, verdict="UNSUPPORTED")
    assert re.search(r"\bx\b", result.data["reason"])


def assert_exact(result: Checked) -> None:
    """Section 3.1: an operand of constants only is not opaque, so nothing is assumed."""
    assert result.data["assumptions"] == []
    assert "assumes" not in result.text.out


@pytest.mark.parametrize(
    ("old", "new"),
    [("0", "False"), ("-1", "True"), ("''", "False"), ("[]", "False")],
    ids=["zero", "minus_one", "empty_text", "empty_list"],
)
def test_case_116_constant(tmp_path: Path, old: str, new: str) -> None:
    assert_exact(check(old, new, cwd=tmp_path, verdict="SAME"))


def test_case_117_constant_operand(tmp_path: Path) -> None:
    assert_exact(check("x and 0", "False", cwd=tmp_path, verdict="SAME"))


@pytest.mark.parametrize(
    ("old", "new"),
    [("1 < 2", "True"), ("None is None", "True"), ("(1, 2) < (1, 3)", "True")],
    ids=["ints", "identity", "tuples"],
)
def test_case_118_comparison_of_constants(tmp_path: Path, old: str, new: str) -> None:
    assert_exact(check(old, new, cwd=tmp_path, verdict="SAME"))


# Section 3: arithmetic on number literals stands for its value, so `1 + 1 == 2` is a
# comparison of constants like `1 < 2`. Arithmetic that raises stays opaque; the
# not-handled tests show that.
@pytest.mark.parametrize(
    ("old", "new"),
    [("1 + 1 == 2", "True"), ("1 + 1 == 2 and x", "x and 1 + 1 == 2")],
    ids=["against_true", "reordered"],
)
def test_case_118_arithmetic_on_literals(tmp_path: Path, old: str, new: str) -> None:
    assert_exact(check(old, new, cwd=tmp_path, verdict="SAME"))


@pytest.mark.parametrize(
    "old",
    ['1 < "a"', "[] in {1}"],
    ids=["int_and_text", "unhashable_list"],
)
def test_case_119_constant_comparison_raises(tmp_path: Path, old: str) -> None:
    result = check(
        old, "False", cwd=tmp_path, verdict="DIFFERENT", label="crash", witness={}
    )
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "TypeError",
        "False",
    )


def test_case_120_short_search_over_budget(tmp_path: Path) -> None:
    # Two candidates per name (4.3, truth only): 2**20 is over the budget of 200,000.
    names = [f"v{i}" for i in range(20)]
    result = check(" or ".join(names), "v0", cwd=tmp_path, verdict="DIFFERENT")
    assert result.data["cases_checked"] <= 20_000
    assert not any("only" in note for note in result.data["notes"])
    assert "only if" not in result.text.out
    assert "only for fractions" not in result.text.out


def test_case_121_false_object_without_length(tmp_path: Path) -> None:
    # F() is neither 0 nor None and counts as false, so only len() is left to run,
    # and an object with no __len__ raises TypeError (4.9, len() with truthiness).
    result = check(
        "s not in (0, None) and not s and len(s) == 0",
        "s not in (0, None) and not s",
        cwd=tmp_path,
        verdict="DIFFERENT",
        label="crash",
        witness={"s": F()},
    )
    assert (outcome(result.data["old"]), outcome(result.data["new"])) == (
        "TypeError",
        "True",
    )
    assert FALSE_OBJECT in json_program(result.data["replay"])


def test_case_124_stand_in_method(tmp_path: Path) -> None:
    # A stand-in returning 0 makes `not self.is_in_memory_db()` true, and 1 is the
    # simplest true `is_uri` (5.4, values 0 and 1 first).
    result = check(
        "not self.is_in_memory_db()",
        "not is_uri and not self.is_in_memory_db()",
        cwd=tmp_path,
        verdict="DIFFERENT",
    )
    assert_found_by_trying(result)
    assert result.data["witness"] == {
        "self": "N(is_in_memory_db=(lambda *a, **k: 0))",
        "is_uri": "1",
    }
    assert STAND_IN_NOTE.format("self.is_in_memory_db") in result.data["notes"]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("isinstance(x, A)", "isinstance(x, B)"),
        ("callback and callback()", "callback()"),
        ("width(x) > n", "str_width(x) > n"),
    ],
    ids=["built-in", "function-used-as-value", "call-on-one-side"],
)
def test_case_125_no_stand_in(tmp_path: Path, old: str, new: str) -> None:
    result = check(old, new, cwd=tmp_path, verdict="MAYBE")
    assert not any("stand-in" in note for note in result.data["notes"])


@pytest.mark.parametrize(
    ("old", "new", "x"),
    [
        ("x and x.a < y", "x and x.a <= y", N(a=0)),
        (
            "x is not None and not x and x.a < y",
            "x is not None and not x and x.a <= y",
            F(a=0),
        ),
    ],
    ids=["object", "false-object"],
)
def test_case_126_name_alone_and_with_attribute(
    tmp_path: Path, old: str, new: str, x: object
) -> None:
    result = check(
        old, new, cwd=tmp_path, verdict="DIFFERENT", witness={"x": x, "y": 0}
    )
    assert_found_by_trying(result)


# --- diff (section 7)-------------------------------------------------------------

BOUNDARY = ("x > 18", "x >= 18")


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo.create(tmp_path / "repo")


def test_case_37_unrelated_conditions(repo: Repo) -> None:
    # Exactly one unpaired condition on each side: section 7 rule 6 gives "possibly
    # rewritten, not compared" in place of the row's "ambiguous condition match".
    repo.commit({"a.py": module(f="user.is_admin")})
    repo.commit({"a.py": module(f="len(queue) > 40")})
    result = repo.diff("HEAD")
    assert result.code == 3
    assert "removed" in result.out
    assert "user.is_admin" in result.out
    assert "added" in result.out
    assert "len(queue) > 40" in result.out
    assert "UNKNOWN: possibly rewritten, not compared" in result.out
    assert "ambiguous condition match" not in result.out
    assert reported_pairs(result.out) == []


def two_or_three_ifs(*conditions: str) -> str:
    body = "".join(f"    if {c}:\n        return 1\n" for c in conditions)
    return f"def f(x, y):\n{body}    return 0\n"


def test_case_46_duplicates_with_other_count(repo: Repo) -> None:
    repo.commit({"a.py": two_or_three_ifs("x > 18", "x > 18")})
    repo.commit({"a.py": two_or_three_ifs("x > 18", "x >= 18")})
    result = repo.diff("HEAD")
    assert result.code == 3
    assert "UNKNOWN: duplicate conditions" in result.out


def test_case_46_duplicates_with_same_count(repo: Repo) -> None:
    repo.commit({"a.py": two_or_three_ifs("x > 18", "x > 18", "total < 5")})
    repo.commit({"a.py": two_or_three_ifs("x > 18", "x > 18", "total <= 5")})
    result = repo.diff("HEAD")
    assert result.code == 1
    (pair,) = reported_pairs(result.out)
    assert (pair.old, pair.new, pair.line) == ("total < 5", "total <= 5", 6)
    assert "UNKNOWN" not in result.out


def test_case_48_diff_without_repository_or_commit(tmp_path: Path, repo: Repo) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    repo.commit({"a.py": module(f="x > 18")})
    outside = run_cli("diff", "HEAD", "--repo", str(plain), cwd=plain)
    unknown = repo.diff("0123456789")
    for result in (outside, unknown):
        assert result.code == 66
        assert re.search(r"^error: \S", result.text, re.MULTILINE)


def test_case_58_file_too_large(repo: Repo) -> None:
    padding = "#" + "x" * (6 * 1024 * 1024) + "\n"
    repo.commit({"a.py": module(f="x in (1, 2)"), "big.py": padding})
    repo.commit({"a.py": module(f="x in (2, 1)"), "big.py": padding + "y = 1\n"})
    result = repo.diff("HEAD")
    assert result.code == 3
    assert_skipped(result, "big.py", "file too large")
    (pair,) = reported_pairs(result.out)
    assert (pair.file, pair.verdict) == ("a.py", "SAME")


def test_case_59_file_does_not_parse(repo: Repo) -> None:
    old, new = BOUNDARY
    repo.commit({"a.py": module(f=old), "broken.py": "y = 1\n"})
    repo.commit({"a.py": module(f=new), "broken.py": "y = 1\nz = 2\ndef f(:\n"})
    result = repo.diff("HEAD")
    assert result.code == 1
    assert_skipped(result, "broken.py", "does not parse at line 3")
    (pair,) = reported_pairs(result.out)
    assert (pair.file, pair.verdict) == ("a.py", "DIFFERENT")


def test_case_73_change_and_change_back(repo: Repo) -> None:
    start = repo.commit({"a.py": module(f="x > 18", g="y > 18")})
    repo.commit({"a.py": module(f="x > 21", g="y > 18")})
    repo.commit({"a.py": module(f="x > 21", g="y >= 18")})
    end = repo.commit({"a.py": module(f="x > 18", g="y >= 18")})
    result = repo.diff(f"{start}..{end}")
    assert result.code == 1
    (pair,) = reported_pairs(result.out)
    assert (pair.function, pair.old, pair.new) == ("g", "y > 18", "y >= 18")


@pytest.fixture
def named_revisions(repo: Repo) -> Repo:
    old, new = BOUNDARY
    repo.commit({"a.py": module(f=old)})
    repo.git("tag", "v1")
    repo.git("switch", "--quiet", "--create", "feature")
    repo.commit({"a.py": module(f=new)})
    repo.git("tag", "v2")
    return repo


@pytest.mark.parametrize("revisions", ["main..feature", "v1..v2"])
def test_case_74_branch_and_tag_names(named_revisions: Repo, revisions: str) -> None:
    result = named_revisions.diff(revisions)
    assert result.code == 1
    (pair,) = reported_pairs(result.out)
    assert (pair.old, pair.new) == BOUNDARY


@pytest.mark.parametrize(
    ("revisions", "code"),
    [
        ("v1..nosuchrev", 66),
        ("nosuchrev..v1", 66),
        ("v1..v2..main", 64),
        ("v1...v2", 64),
        ("..v2", 64),
        ("v1..", 64),
    ],
)
def test_case_74_bad_revisions(
    named_revisions: Repo, revisions: str, code: int
) -> None:
    assert named_revisions.diff(revisions).code == code


def test_case_76_renamed_file(repo: Repo) -> None:
    old, new = BOUNDARY
    filler = "".join(f"NAME_{i} = {i}\n" for i in range(40))
    start = repo.commit({"before.py": module(f=old) + filler})
    repo.git("mv", "before.py", "after.py")
    end = repo.commit({"after.py": module(f=new) + filler})
    result = repo.diff(f"{start}..{end}")
    assert result.code == 1
    (pair,) = reported_pairs(result.out)
    assert (pair.file, pair.line, pair.function) == ("after.py", 2, "f")
    assert (pair.old, pair.new) == BOUNDARY


def test_case_84_git_not_on_path(tmp_path: Path, repo: Repo) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    empty = tmp_path / "empty"
    empty.mkdir()
    result = run_cli(
        *("diff", "HEAD", "--repo", str(repo.path)),
        cwd=tmp_path,
        env={"PATH": str(empty)},
    )
    assert result.code == 66
    assert "git not found" in result.text


def test_case_85_diff_in_shallow_clone(tmp_path: Path, repo: Repo) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    repo.commit({"a.py": module(f="x >= 18")})
    result = repo.shallow_clone(tmp_path / "shallow").diff("HEAD")
    assert result.code == 66
    assert "git fetch --unshallow" in result.text


def test_case_86_source_encodings(repo: Repo) -> None:
    old, new = BOUNDARY
    cookie, text = b"# -*- coding: latin-1 -*-\n", b"name = 'caf\xe9'\n"
    for condition in (old, new):
        source = module(f=condition).encode()
        repo.commit({"good.py": cookie + text + source, "bad.py": text + source})
    result = repo.diff("HEAD")
    assert result.code == 1
    assert_skipped(result, "bad.py", "does not parse")
    (pair,) = reported_pairs(result.out)
    assert (pair.file, pair.line) == ("good.py", 4)
    assert (pair.old, pair.new, pair.verdict) == (old, new, "DIFFERENT")


def test_case_99_unsupported_pair(repo: Repo) -> None:
    old, new = "(n := 5) > 3", "(n := 5) > 4"
    repo.commit({"a.py": module(f=old)})
    repo.commit({"a.py": module(f=new)})
    result = repo.diff("HEAD")
    assert result.code == 4
    (pair,) = reported_pairs(result.out)
    assert (pair.file, pair.line, pair.function) == ("a.py", 2, "f")
    assert (pair.old, pair.new, pair.verdict) == (old, new, "UNSUPPORTED")
    assert ":=" in pair.verdict_line


GUARD_FIRST = "x is not None and x.flag"
GUARD_LAST = "x.flag and x is not None"


def test_case_122_same_parts_in_another_order(repo: Repo) -> None:
    # Section 7, rule 2: the `and` operands sorted by text are equal, so the two
    # conditions pair up. With x=None the guard now runs after `x.flag`.
    repo.commit({"a.py": module(f=GUARD_FIRST)})
    repo.commit({"a.py": module(f=GUARD_LAST)})
    result = repo.diff("HEAD")
    assert result.code == 1, result.text
    (pair,) = reported_pairs(result.out)
    assert (pair.file, pair.line, pair.function) == ("a.py", 2, "f")
    assert (pair.old, pair.new) == (GUARD_FIRST, GUARD_LAST)
    assert pair.verdict_line.startswith("DIFFERENT (crash)")
    assert "ambiguous" not in result.out

    as_json = repo.diff("HEAD", "--json")
    assert as_json.code == 1
    (item,) = json_items(as_json.json)
    assert (item["verdict"], item["label"]) == ("DIFFERENT", "crash")
    assert set(item["witness"]) == {"x"}
    assert same_value(item["witness"]["x"], None)
    reported = outcome(item["old"]), outcome(item["new"])
    assert reported == ("False", "AttributeError")
    assert run_replay(json_program(item["replay"]), repo.path.parent) == reported
    assert python_outcome(GUARD_FIRST, item["witness"]) == reported[0]
    assert python_outcome(GUARD_LAST, item["witness"]) == reported[1]


# --- blame (section 8) ------------------------------------------------------------


def test_case_43_nan_case(repo: Repo) -> None:
    first = repo.commit({"a.py": module(f="price > 18")})
    second = repo.commit({"a.py": module(f="not price <= 18")})
    result = repo.blame("a.py:2", 'price=float("nan")')
    assert result.code == 1
    assert_timeline(repo, result, [(second, "True"), (first, "False")])


def test_case_43_unknown_name(repo: Repo) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    result = repo.blame("a.py:2", "zz=1")
    assert result.code == 64
    assert "zz" in result.text


def test_case_47_shallow_clone(tmp_path: Path, repo: Repo) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    repo.commit({"a.py": module(f="x >= 18")})
    result = repo.shallow_clone(tmp_path / "shallow").blame("a.py:2", "x=18")
    assert result.code == 3
    wanted = "UNKNOWN: history truncated, run git fetch --unshallow"
    assert wanted in result.out


def test_case_49_moved_condition(repo: Repo) -> None:
    repo.commit({"a.py": module(first="x > 18")})
    moved = "def first(x):\n    return 0\n\n\n" + module(second="x > 18")
    repo.commit({"a.py": moved})
    result = repo.blame("a.py:6", "x=18")
    assert result.code == 3
    assert "UNKNOWN: condition moved" in result.out


def test_case_54_diff_and_blame_json(repo: Repo) -> None:
    repo.commit({"a.py": module(f="x > 18", g="price > 18")})
    repo.commit({"a.py": module(f="x >= 18", g="not price <= 18")})
    commands = [
        ["diff", "HEAD"],
        ["blame", "a.py:2", "--case", "x=18"],
    ]
    for command in commands:
        result = run_twice(
            *command, "--repo", str(repo.path), "--json", cwd=repo.path.parent
        )
        assert result.code == 1
        items = json_items(result.json)
        assert len(items) >= 2
        for item in items:
            assert [key for key in item if key in JSON_KEYS] == JSON_KEYS
            extra = [key for key in item if key not in JSON_KEYS]
            assert extra == ["file", "line", "commit", "date"]
        assert len({tuple(item) for item in items}) == 1


MULTI_LINE = """\
def f(age, member):
    if (
        age {} 18
        and member
    ):
        return 1
    return 0
"""


@pytest.mark.parametrize(
    ("source", "line"),
    [("x = 1\n", 1), (MULTI_LINE.format(">"), 3), (MULTI_LINE.format(">"), 99)],
    ids=["plain_statement", "middle_of_condition", "past_the_end"],
)
def test_case_60_line_without_condition(repo: Repo, source: str, line: int) -> None:
    repo.commit({"a.py": source})
    result = repo.blame(f"a.py:{line}", "age=19, member=True")
    assert result.code == 64
    assert re.search(rf"\bline {line}\b", result.text)


def test_case_61_unknown_revision(repo: Repo) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    assert repo.blame("a.py:2", "x=18", "--rev", "nosuchrev").code == 66


def test_case_62_object_dict_and_list(repo: Repo) -> None:
    rest = 'data["event"] == "push" and tags'
    first = repo.commit({"a.py": module(f=f"user.age >= 18 and {rest}")})
    second = repo.commit({"a.py": module(f=f"user.age > 18 and {rest}")})
    case = 'user=N(age=19, active=True), data={"event": "push"}, tags=[1]'
    result = repo.blame("a.py:2", case)
    assert result.code == 0
    assert_timeline(repo, result, [(second, "True"), (first, "True")])


@pytest.mark.parametrize(
    ("case", "bad_part"),
    [
        ('x=open("f"), y=1', r'open\("f"\)'),
        ("x=1+1, y=1", r"1\+1"),
        ("x=, y=1", r"\bx\b"),
        ("x=1", r"\by\b"),
    ],
    ids=["call", "arithmetic", "empty", "missing_name"],
)
def test_case_63_bad_case(repo: Repo, case: str, bad_part: str) -> None:
    repo.commit({"a.py": module(f="x > 18 and y")})
    result = repo.blame("a.py:2", case)
    assert result.code == 64
    assert re.search(bad_part, result.text)


def test_case_64_merge_commit(repo: Repo) -> None:
    first = repo.commit({"a.py": module(f="x > 18")})
    repo.git("switch", "--quiet", "--create", "feature")
    on_branch = repo.commit({"a.py": module(f="x >= 18")})
    repo.git("switch", "--quiet", "main")
    repo.commit({"other.py": "y = 1\n"})
    merged = repo.merge("feature")
    result = repo.blame("a.py:2", "x=18")
    assert result.code == 1
    assert_timeline(repo, result, [(merged, "True"), (first, "False")])
    assert on_branch[:7] not in result.out


def test_case_65_multi_line_condition(repo: Repo) -> None:
    first = repo.commit({"a.py": MULTI_LINE.format(">")})
    second = repo.commit({"a.py": MULTI_LINE.format(">=")})
    result = repo.blame("a.py:2", "age=18, member=True")
    assert result.code == 1
    assert_timeline(repo, result, [(second, "True"), (first, "False")])


def test_case_66_file_rename(repo: Repo) -> None:
    first = repo.commit({"before.py": module(f="x > 18")})
    repo.git("mv", "before.py", "after.py")
    renamed = repo.commit({})
    last = repo.commit({"after.py": module(f="x >= 18")})
    result = repo.blame("after.py:2", "x=18")
    assert result.code == 1
    assert_timeline(
        repo,
        result,
        [(last, "True"), (first, "False")],
        unchanged={renamed: "False"},
    )


def put_sleeping_git_in(folder: Path) -> None:
    """Create a `git` that waits 10 s, in one process so that killing it is enough."""
    if sys.platform != "win32":
        script = folder / "git"
        script.write_text("#!/bin/sh\nexec sleep 10\n", encoding="ascii")
        script.chmod(0o755)
        return
    # Windows starts only a real .exe by bare name; its own C# compiler makes one.
    source = folder / "git.cs"
    sleep = "System.Threading.Thread.Sleep(10000);"
    source.write_text(f"class P {{ static void Main() {{ {sleep} }} }}", "ascii")
    framework = Path(os.environ["SystemRoot"]) / "Microsoft.NET" / "Framework64"
    compiler = framework / "v4.0.30319" / "csc.exe"
    subprocess.run(
        [compiler, "/nologo", f"/out:{folder / 'git.exe'}", source],
        check=True,
        capture_output=True,
        timeout=60,
    )


def test_case_67_git_timeout(tmp_path: Path, repo: Repo) -> None:
    repo.commit({"a.py": module(f="x > 18")})
    fake = tmp_path / "fake"
    fake.mkdir()
    put_sleeping_git_in(fake)
    path = os.pathsep.join([str(fake), os.environ["PATH"]])
    started = time.monotonic()
    result = run_cli(
        *("diff", "HEAD", "--repo", str(repo.path)),
        cwd=tmp_path,
        env={"PATH": path, "FLIPLINE_GIT_TIMEOUT": "1"},
    )
    assert time.monotonic() - started < 5
    assert result.code == 66
    assert "git timed out after 1 s" in result.text


def test_case_68_exit_codes(repo: Repo) -> None:
    same, before, after = "x > 1", "x > 18", "x >= 18"
    repo.commit({"a.py": module(steady=same, changed=before, stale="x > 5")})
    repo.commit({"a.py": module(steady=same, changed=after, stale="x > 5")})
    repo.commit({"a.py": module(steady=same, changed=after, fresh="x > 5")})
    repo.commit({"a.py": module(steady=same, changed=after, fresh="x > 5") + "#\n"})
    repo.commit({"a.py": "def f(:\n"})

    # The exit codes as the shell sees them, so each command runs in its own process.
    assert repo.diff("HEAD~1", new_process=True).code == 0
    assert repo.diff("HEAD~3", new_process=True).code == 1
    assert repo.diff("HEAD", new_process=True).code == 3

    at = ("--rev", "HEAD~1")
    assert repo.blame("a.py:2", "x=18", *at, new_process=True).code == 0
    assert repo.blame("a.py:7", "x=18", *at, new_process=True).code == 1
    assert repo.blame("a.py:12", "x=18", *at, new_process=True).code == 3


WITH_CALL = "x > 0 and x < 100 and is_valid(x)"
WITHOUT_CALL = "x > 0 and x < 100"


def test_case_89_call_answer(repo: Repo) -> None:
    first = repo.commit({"a.py": module(f=WITH_CALL)})
    second = repo.commit({"a.py": module(f=WITHOUT_CALL)})

    answered = repo.blame("a.py:2", "x=1, is_valid(x)=True")
    assert answered.code == 0
    assert_timeline(repo, answered, [(second, "True"), (first, "True")])

    missing = repo.blame("a.py:2", "x=1")
    assert missing.code == 3
    found = re.search(
        r"UNKNOWN: needs an answer for is_valid\(x\) at ([0-9a-f]{7,})", missing.out
    )
    assert found
    assert first.startswith(found[1])


def test_case_90_unsupported_version(repo: Repo) -> None:
    first = repo.commit({"a.py": module(f="(n := x) > 0 and x < 100")})
    repo.commit({"a.py": module(f=WITHOUT_CALL)})
    result = repo.blame("a.py:2", "x=1")
    assert result.code == 4
    found = re.search(r"unsupported at ([0-9a-f]{7,})", result.out)
    assert found
    assert first.startswith(found[1])


@pytest.mark.parametrize(
    ("condition", "case"),
    [
        ("count < limit", "count=5, limit=10"),
        ("total + tax > 100", "total=90, tax=20"),
    ],
)
def test_case_107_opaque_parts_are_evaluated(
    repo: Repo, condition: str, case: str
) -> None:
    only = repo.commit({"a.py": module(f=condition)})
    result = repo.blame("a.py:2", case)
    assert result.code == 0
    assert_timeline(repo, result, [(only, "True")])


def test_case_112_name_only_in_older_version(repo: Repo) -> None:
    first = repo.commit({"a.py": module(f="x > 0 and x < limit")})
    second = repo.commit({"a.py": module(f="x > 0 and x < 100")})

    missing = repo.blame("a.py:2", "x=1")
    assert missing.code == 3
    found = re.search(
        r"UNKNOWN: needs a value for limit at ([0-9a-f]{7,})", missing.out
    )
    assert found
    assert first.startswith(found[1])
    assert_timeline(repo, missing, [(second, "True")], introduced=False)

    given = repo.blame("a.py:2", "x=1, limit=1")
    assert given.code == 1
    assert_timeline(repo, given, [(second, "True"), (first, "False")])


def test_case_123_blame_across_same_parts(repo: Repo) -> None:
    # The walk pairs the versions by the same rules as row 122. With x=None the old
    # guard gives False and the new order raises on `None.flag`.
    first = repo.commit({"a.py": module(f=GUARD_FIRST)})
    second = repo.commit({"a.py": module(f=GUARD_LAST)})
    result = repo.blame("a.py:2", "x=None")
    assert result.code == 1, result.text
    assert_timeline(repo, result, [(second, "AttributeError"), (first, "False")])
