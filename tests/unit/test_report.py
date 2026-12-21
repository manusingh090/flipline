from flipline.compare import check
from flipline.report import verdict_json, verdict_lines
from flipline.verify import Verification

KEYS = [
    "verdict",
    "label",
    "witness",
    "old",
    "new",
    "assumptions",
    "reason",
    "replay",
    "cases_checked",
    "notes",
    "witnesses",
]


def lines(old: str, new: str, wanted: int = 1) -> list[str]:
    return verdict_lines(check(old, new, max_witnesses=wanted), old, new)


def test_different_as_in_the_example() -> None:
    old, new = "not (age < 18 or banned)", "age > 18 and not banned"
    shown = lines(old, new)
    assert shown[:4] == [
        "DIFFERENT (boundary)",
        "  age=18, banned=False",
        "  old: True",
        "  new: False",
    ]
    assert shown[4].startswith("  replay: python3 -c '")


def test_only_if_notes_go_on_the_verdict_line() -> None:
    assert lines("x < 5", "not x >= 5")[0] == "DIFFERENT (NaN), only if x is NaN"


def test_further_witnesses_have_their_own_label_line() -> None:
    shown = lines("0 < x < 1", "False", 2)
    assert "  witness 2 (fraction)" in shown
    assert sum(line.startswith("  replay: ") for line in shown) == 2


def test_same_unknown_and_unsupported() -> None:
    assert lines("not (a and b)", "not a or not b") == ["SAME", "  checked 4 cases"]
    assert lines("not (a and b)", "a")[0].startswith("DIFFERENT")
    assert lines("len(x) > 10001", "x")[0] == "UNKNOWN: length too large"
    assert lines("(n := 5) > 3", "True")[0].startswith("UNSUPPORTED: :=")


def test_maybe_shows_answers_notes_and_assumptions_without_replay() -> None:
    shown = lines("obj.count() > 3", "obj.count() >= 4")
    assert shown[1] == "  obj.count()=3.5"
    assert "  note: SAME if obj.count() returns whole numbers" in shown
    assert "  assumes obj.count() gives a fixed value without error" in shown
    assert not any("replay" in line for line in shown)


def test_json_keys_and_first_witness() -> None:
    for old, new in [("x > 18", "x >= 18"), ("x", "x"), ("f(x)", "g(x)")]:
        data = verdict_json(check(old, new), old, new)
        assert list(data) == KEYS
        shown = data["witnesses"]
        assert isinstance(shown, list)
        for key in ("label", "witness", "old", "new", "replay"):
            assert data[key] == (shown[0][key] if shown else None)


def test_json_replay_only_for_different() -> None:
    different = verdict_json(check("x > 18", "x >= 18"), "x > 18", "x >= 18")
    assert str(different["replay"]).startswith("python3 -c ")
    assert (different["old"], different["new"]) == ("False", "True")
    old, new = "callable(x)", "isinstance(x, A)"
    maybe = verdict_json(check(old, new), old, new)
    assert maybe["replay"] is None


def test_one_case_is_singular() -> None:
    assert lines("1 < 2", "True") == ["SAME", "  checked 1 case"]


def test_the_same_condition_over_budget_has_no_case_count() -> None:
    wide = " or ".join(f"v{i}" for i in range(20))
    assert lines(wide, wide) == ["SAME", "  same condition on both sides"]


def test_each_witness_shows_its_own_verify_result() -> None:
    verdict = check("0 < x < 1", "False", max_witnesses=2)
    assert len(verdict.witnesses) == 2
    checks = (Verification(True, "first", 0), Verification(True, "second", 0))
    verified = [
        line
        for line in verdict_lines(verdict, "0 < x < 1", "False", checks)
        if "verified" in line
    ]
    assert verified == ["  verified: OK, first", "  verified: OK, second"]
