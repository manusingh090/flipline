import pytest

from flipline.compare import NUMBER_NOTE, SHORT_SEARCH, check
from flipline.errors import InputError
from flipline.parse import Reference, parse_pair
from flipline.values import count_values
from flipline.verdicts import Err, Ok
from flipline.witness import assignments


def shown(old: str, new: str, wanted: int = 1) -> list[str]:
    return [
        assignments(w.values) for w in check(old, new, max_witnesses=wanted).witnesses
    ]


def test_same_checks_every_case() -> None:
    verdict = check("not (a and b)", "not a or not b")
    assert (verdict.kind, verdict.cases_checked, verdict.witness) == ("SAME", 4, None)
    assert verdict.witnesses == ()


def test_different_stops_at_the_first_ordinary_mismatch() -> None:
    verdict = check("x > 18", "x >= 18")
    assert verdict.kind == "DIFFERENT"
    assert verdict.witness is not None
    assert verdict.witness.label == "boundary"
    assert assignments(verdict.witness.values) == "x=18"
    assert verdict.cases_checked is not None and verdict.cases_checked < 8


def test_witness_variables_in_order_of_first_appearance() -> None:
    assert shown("zeta and not alpha", "zeta and alpha") == ["zeta=True, alpha=False"]


def test_budget_is_checked_before_enumerating() -> None:
    assert check("not (a and b)", "not a or not b", budget=4).kind == "SAME"
    over = check("not (a and b)", "not a or not b", budget=3)
    assert (over.kind, over.reason, over.cases_checked) == (
        "UNKNOWN",
        "over budget (4 cases)",
        None,
    )


WIDE = " or ".join(f"v{i}" for i in range(20))


def test_over_budget_the_simplest_cases_are_still_tried() -> None:
    verdict = check(WIDE, "v0")
    assert (verdict.kind, verdict.notes) == ("DIFFERENT", ())
    assert verdict.cases_checked is not None
    assert verdict.cases_checked <= SHORT_SEARCH


def test_over_budget_a_smaller_budget_tries_fewer_cases() -> None:
    # The only disagreeing case of four is the last one in order.
    assert check("a and b", "False", budget=4).kind == "DIFFERENT"
    over = check("a and b", "False", budget=3)
    assert (over.kind, over.reason, over.cases_checked) == (
        "UNKNOWN",
        "over budget (4 cases)",
        None,
    )


def test_over_budget_with_an_unknown_call_is_maybe_without_notes() -> None:
    verdict = check("callable(x) and a", "a", budget=3)
    assert (verdict.kind, verdict.notes) == ("MAYBE", ())
    assert verdict.cases_checked == 3


def test_over_budget_nothing_is_tried_if_one_list_is_too_long() -> None:
    assert check("x > 18", "x >= 18", budget=1000).kind == "DIFFERENT"
    over = check("x > 18 and a", "x >= 18 and a", budget=3)
    assert (over.kind, over.cases_checked) == ("UNKNOWN", None)


def test_over_budget_a_list_of_over_twenty_thousand_values_is_searched() -> None:
    four = " or ".join(f"v.{a} > 1 and v.{a} < 5" for a in "abcd")
    old, new = f"{four} or (w > 1 and w < 5)", f"{four} or (w >= 1 and w < 5)"
    verdict = check(old, new)
    # v alone has 20,737 values: more than 20,000, fewer than 50,000.
    assert verdict.kind == "DIFFERENT"
    assert verdict.witness is not None
    assert assignments(verdict.witness.values).endswith(", w=1")
    assert verdict.cases_checked is not None
    assert verdict.cases_checked <= SHORT_SEARCH


def test_over_budget_nothing_is_tried_for_a_very_long_list() -> None:
    # An object with 15 attributes has 278,529 forms: over 50,000.
    fifteen = " or ".join(f"v.a{i}" for i in range(15))
    verdict = check(fifteen, "v.a0")
    assert (verdict.kind, verdict.reason) == ("UNKNOWN", "over budget (278529 cases)")
    assert verdict.cases_checked is None


def test_the_same_condition_over_budget_is_same() -> None:
    verdict = check(WIDE, WIDE)
    assert (verdict.kind, verdict.cases_checked, verdict.assumptions) == (
        "SAME",
        None,
        (),
    )
    with_call = " or ".join(f"f(v{i})" for i in range(20))
    verdict = check(with_call, with_call)
    assert verdict.kind == "SAME"
    assert verdict.assumptions == tuple(
        f"assumes f(v{i}) gives a fixed yes/no without error" for i in range(20)
    )


def test_the_same_condition_within_budget_is_still_searched() -> None:
    within = check("x > 18 and y", "x > 18 and y")
    assert (within.kind, within.cases_checked) == ("SAME", 16)
    # Only equal trees count: another spelling is searched as before.
    assert check(WIDE, f"({WIDE})").kind == "SAME"
    other = " or ".join(f"v{i}" for i in reversed(range(20)))
    assert check(WIDE, other).kind == "UNKNOWN"


def test_unsupported_and_undecided_are_verdicts() -> None:
    walrus = check("(n := 5) > 3", "True")
    assert walrus.kind == "UNSUPPORTED"
    assert walrus.reason is not None and ":=" in walrus.reason
    too_long = check("len(x) > 10000000000", "len(x) >= 10000000001")
    assert (too_long.kind, too_long.reason) == ("UNKNOWN", "length too large")


def test_input_errors_are_raised() -> None:
    with pytest.raises(InputError):
        check("x <", "x")


def test_maybe_names_calls_and_opaque_parts_as_written() -> None:
    # A built-in keeps it MAYBE: it gets no stand-in, so no values are tried.
    verdict = check("abs(x) + y > 10", "x > 10")
    assert verdict.kind == "MAYBE"
    assert verdict.witness is not None
    assert list(verdict.witness.values) == ["x", "abs(x) + y > 10"]
    assert verdict.assumptions == (
        "assumes abs(x) + y > 10 gives a fixed yes/no without error",
    )


def test_same_with_unknown_call_lists_the_assumption() -> None:
    verdict = check("is_valid(x) and y", "y and is_valid(x)")
    assert verdict.kind == "SAME"
    assert verdict.assumptions == (
        "assumes is_valid(x) gives a fixed yes/no without error",
    )


def test_whole_number_note_for_calls_compared_with_ints() -> None:
    same = check("obj.count() > 3", "obj.count() >= 4")
    assert same.kind == "MAYBE"
    assert "SAME if obj.count() returns whole numbers" in same.notes
    # A built-in gets no stand-in (5.4), so 4 is not tried for real.
    other = check("abs(n) > 3", "abs(n) >= 5")
    assert "DIFFERENT if abs(n) returns whole numbers: abs(n)=4" in other.notes
    fraction = check("obj.count() > 3.5", "obj.count() >= 4")
    assert not any("whole numbers" in note for note in fraction.notes)


def test_nodes_with_more_than_four_children_are_assumptions() -> None:
    attributes = " and ".join(f"x.{name}" for name in "abcde")
    verdict = check(attributes, attributes)
    assert verdict.assumptions == ("assumes x lacks at most one of its 5 attributes",)
    keys = " and ".join(f"d['{name}'].v" for name in "abcde")
    verdict = check(keys, keys, budget=10**9)
    assert verdict.assumptions == (
        "assumes d has all its 5 keys, none of them, or all but one",
    )


def test_notes_need_every_mismatch() -> None:
    assert check("x < 5", "not x >= 5").notes == ("only if x is NaN",)
    assert check("x > 18 or x != x", "x >= 19").notes == ()


def test_several_witnesses_one_per_label_first() -> None:
    assert shown("0 < x < 1", "False", 2) == ['x="a"', "x=0.5"]
    assert shown("x > 18", "x >= 18 or x == 0", 3) == ["x=False", "x=0", "x=18"]
    assert shown("x < 5", "x <= 4 or x != x", 5) == ["x=4.5", 'x=float("nan")']


def test_the_nan_note_names_the_part_that_is_nan() -> None:
    for text in ("user.age", "d['a'].b", "d[0]"):
        assert check(f"{text} < 5", f"not {text} >= 5").notes == (
            f"only if {text} is NaN",
        )


def test_a_variable_called_len() -> None:
    # len(x) then calls the variable, so nothing is known about its answer.
    old, new = "x == 'a' and len is True and len(x) == 1", "x == 'a' and len is True"
    verdict = check(old, new)
    assert verdict.kind == "MAYBE"
    assert verdict.assumptions == ("assumes len(x) gives a fixed value without error",)
    assert check("len and len(x) > 3", "len and len(x) > 2").kind == "MAYBE"
    assert check("len and len(x)", "len(x) and len").kind == "SAME"


@pytest.mark.parametrize("text", ["__debug__", "x.__debug__", "__debug__ == 1"])
def test_names_python_never_lets_a_witness_set(text: str) -> None:
    verdict = check(f"{text} and x", "x")
    assert verdict.kind == "MAYBE"
    assert verdict.assumptions == (
        f"assumes {text} gives a fixed yes/no without error",
    )


def test_texts_that_python_cannot_write_back() -> None:
    key = "0x" + "f" * 3_600
    verdict = check(f"x[{key}] in (1, 2)", f"x[{key}] in (1,)")
    assert verdict.witness is not None
    assert verdict.witness.values["x"].replay == f"{{{key}: 2}}"
    assert check(f"x[{key}] < 5", f"not x[{key}] >= 5").notes == (
        f"only if x[{key}] is NaN",
    )
    nested = "f(" + "{1: " * 165 + "x" + "}" * 165 + ")"
    assert check(nested, f"not {nested}").kind == "MAYBE"


def test_a_number_and_an_object_in_one_reference_is_unsupported() -> None:
    # This pair once showed an object before a fraction; SPEC.md 3.2 now refuses it.
    # The ranking itself is checked in test_values_objects.py.
    verdict = check("x == 1.5 or x.a or x.b or True", "x.a or True")
    assert verdict.kind == "UNSUPPORTED"
    assert verdict.reason is not None
    assert "x compared with a number or text" in verdict.reason


@pytest.mark.parametrize(
    ("old", "new", "mirrored"),
    [
        ("a < b", "b > a", ["assumes b > a gives the same answer as a < b"]),
        ("b > a", "a < b", ["assumes b > a gives the same answer as a < b"]),
        ("a<b and x", "x and b>a", ["assumes b > a gives the same answer as a < b"]),
        (
            "x + y > 10",
            "10 < x + y",
            ["assumes x + y > 10 gives the same answer as 10 < x + y"],
        ),
        ("b == a", "a == b", ["assumes b == a gives the same answer as a == b"]),
        ("b > a", "b > a or False", []),
        ("a < b", "a < b and True", []),
        ("f(x)", "f(x) or False", []),
    ],
)
def test_a_comparison_written_both_ways_is_an_assumption(
    old: str, new: str, mirrored: list[str]
) -> None:
    verdict = check(old, new)
    assert verdict.kind == "SAME"
    found = [text for text in verdict.assumptions if "gives the same answer" in text]
    assert found == mirrored


@pytest.mark.parametrize(
    ("old", "new"),
    [("0", "False"), ("x and 0", "False"), ("1 < 2", "True"), ("-1", "True")],
)
def test_literals_are_answered_exactly(old: str, new: str) -> None:
    verdict = check(old, new)
    assert (verdict.kind, verdict.assumptions) == ("SAME", ())


@pytest.mark.parametrize("old", ["1 < 'a'", "[] in {1}", "{[]}"])
def test_a_literal_that_raises_is_a_crash(old: str) -> None:
    verdict = check(old, "False")
    assert verdict.kind == "DIFFERENT"
    assert verdict.witness is not None
    assert (verdict.witness.old, verdict.witness.new) == (
        Err("TypeError"),
        Ok(False),
    )
    assert verdict.witness.label == "crash"


@pytest.mark.parametrize(
    ("old", "new", "noted"),
    [
        ("x == 1 or x > 1", "x >= 1", True),
        ("0 < self.age < 18", "self.age > 0 and self.age < 18", True),
        ("x > 1", "x > 1", True),
        ("not (a or b)", "not a and not b", False),
        ("x == 1", "x == 1.0", False),
        ("len(x) > 1", "len(x) >= 2", False),
        ("x > 1", "x >= 2", False),  # DIFFERENT: no note
    ],
)
def test_same_with_an_ordered_number_notes_the_other_number_types(
    old: str, new: str, noted: bool
) -> None:
    verdict = check(old, new)
    assert (NUMBER_NOTE in verdict.notes) is noted
    assert verdict.kind == "SAME" or not noted


def test_the_note_holds_over_budget_for_the_same_condition() -> None:
    condition = " or ".join(f"v{i} > {i}" for i in range(20))
    verdict = check(condition, condition, budget=10)
    assert (verdict.kind, verdict.cases_checked, verdict.notes) == (
        "SAME",
        None,
        (NUMBER_NOTE,),
    )


def test_a_list_as_long_as_a_smaller_budget_is_still_tried() -> None:
    # 4 cases over a budget of 2: the first 2 are tried, since no reference has more
    # candidates than the budget; the second already disagrees (SPEC.md 5.3).
    verdict = check("a and b", "a or b", budget=2)
    assert verdict.kind == "DIFFERENT"


def test_each_call_compared_only_with_ints_gets_its_note() -> None:
    # callable(x) comes first and is not compared with ints; abs(n) still gets its
    # note (4.8). Built-ins, so no stand-ins are tried (5.4).
    verdict = check("callable(x) and abs(n) > 3", "callable(x) and abs(n) >= 3")
    assert verdict.kind == "MAYBE"
    assert [note.split(":")[0] for note in verdict.notes] == [
        "DIFFERENT if abs(n) returns whole numbers"
    ]


def test_over_budget_nothing_is_tried_for_50001_candidates() -> None:
    # v has four children with 4, 9, 19 and 49 forms: 1 + 5 * 10 * 20 * 50 = 50,001
    # candidates (SPEC.md 4.6), one more than 50,000, so nothing is tried (5.3).
    v = (
        'v.a.p or v.b == "a" or v.b == "b" or v.c.p or v.c.q is None'
        " or v.d.p is None or v.d.q > 1"
    )
    old, new = f"(w > 1 and w < 5) or {v}", f"(w >= 1 and w < 5) or {v}"
    pair = parse_pair(old, new)
    assert count_values(Reference("v"), pair.references) == 50_001
    verdict = check(old, new)
    assert (verdict.kind, verdict.cases_checked) == ("UNKNOWN", None)


def test_200001_cases_are_over_the_default_budget() -> None:
    # 3 * 163 * 409 = 200,001 cases (SPEC.md 4.6), one more than the default budget.
    old = (
        'x in ("a",) and y.a is None and y.b and y.c == "a"'
        " and z.a > 1 and z.b and z.c.p and z.c.q.r"
    )
    verdict = check(old, f"({old}) and True")
    assert (verdict.kind, verdict.reason) == ("UNKNOWN", "over budget (200001 cases)")
