import random
import time
from collections import Counter
from difflib import SequenceMatcher
from fractions import Fraction

import pytest

from flipline.match import (
    MARGIN,
    MIN_RATIO,
    MODULE,
    DoesNotParse,
    Found,
    Pairing,
    Rewritten,
    _same_parts_pairs,
    _same_shape_pairs,
    _similar_pairs,
    by_function,
    follow,
    pair,
    pair_the_rest,
    ratio,
    read,
)

SOURCE = b"""\
if debug > 1:
    pass
class Order:
    LIMIT = 3
    if LIMIT:
        pass

    def send(self, count, total):
        if count:
            pass
        elif total > 2:
            pass
        while (
            count < 3
            and total
        ):
            count += 1

        def inner():
            if total:
                return 1

    async def wait(self):
        if self.done:
            return
"""


def where(source: bytes) -> list[tuple[str, int, str]]:
    return [(f.function, f.line, f.text) for f in read(source).conditions]


def test_every_condition_with_its_function_and_keyword_line() -> None:
    assert where(SOURCE) == [
        (MODULE, 1, "debug > 1"),
        ("Order", 5, "LIMIT"),
        ("Order.send", 9, "count"),
        ("Order.send", 11, "total > 2"),
        ("Order.send", 13, "count < 3 and total"),
        ("Order.send.inner", 20, "total"),
        ("Order.wait", 24, "self.done"),
    ]
    assert read(SOURCE).functions == {
        MODULE,
        "Order",
        "Order.send",
        "Order.send.inner",
        "Order.wait",
    }


def test_text_is_normalised() -> None:
    assert where(b"if (x>1  and\\\n  y == 'a'):\n    pass\n") == [
        (MODULE, 1, "x > 1 and y == 'a'")
    ]


def test_huge_ints_keep_their_source_text() -> None:
    # Python refuses decimal literals this long, but not hex ones; unparse fails.
    digits = "0x" + "f" * 5000
    ((_, _, text),) = where(f"if x > {digits}:\n    pass\n".encode())
    assert text == f"(x > {digits})"


def test_numbers_python_refuses_keep_their_place_and_text() -> None:
    big = "9" * 4301
    source = f"if x:\n    pass\nif (y >\n  {big} or z == {big}5):\n    pass\nif w:\n    pass\n"
    assert where(source.encode()) == [
        (MODULE, 1, "x"),
        (MODULE, 3, f"(y >\n  {big} or z == {big}5)"),
        (MODULE, 6, "w"),
    ]
    # Another error in the same file is still reported where it is.
    with pytest.raises(DoesNotParse) as raised:
        read(f"if x == {big}:\n    pass\nif y <:\n    pass\n".encode())
    assert raised.value.line == 3


def test_encodings() -> None:
    latin = b"# -*- coding: latin-1 -*-\nname = 'caf\xe9'\nif x:\n    pass\n"
    assert where(latin) == [(MODULE, 3, "x")]
    assert where(b"\xef\xbb\xbfif x:\n    pass\n") == [(MODULE, 1, "x")]
    with pytest.raises(DoesNotParse) as raised:
        read(b"y = 1\nname = 'caf\xe9'\nif x:\n    pass\n")
    assert raised.value.line == 2


@pytest.mark.parametrize(
    ("source", "line"),
    [
        (b"y = 1\nz = 2\ndef f(:\n", 3),
        (b"y = (\n", 1),
        (b"x = 1\0\n", 1),
        (b"# coding: nonsense\nx = 1\n", 1),
        (b"# coding: rot13\nx = 1\n", 1),
        (b"# coding: hex\nx = 1\n", 1),
        (b"# coding: undefined\nx = 1\n", 1),
    ],
)
def test_files_that_do_not_parse(source: bytes, line: int) -> None:
    with pytest.raises(DoesNotParse) as raised:
        read(source)
    assert raised.value.line == line


def test_very_long_chains() -> None:
    joined = " + ".join(["'a'"] * 2000)
    chain = "if x == 0:\n    pass\n"
    chain += "".join(f"elif x == {i}:\n    pass\n" for i in range(1, 1000))
    source = f"text = {joined}\n{chain}def f():\n    if {joined}:\n        pass\n"
    conditions = read(source.encode()).conditions
    assert [f.text for f in conditions[:1000]] == [f"x == {i}" for i in range(1000)]
    assert (conditions[1000].function, conditions[1000].line) == ("f", 2003)
    assert conditions[1000].text in (joined, f"({joined})")


def found(*texts: str, function: str = "f") -> list[Found]:
    return [Found(function, i + 1, text, i) for i, text in enumerate(texts)]


def pairs_of(old: list[Found], new: list[Found]) -> list[tuple[str, str]]:
    return [(a.text, b.text) for a, b in pair(old, new).pairs]


def similar_by_definition(old: list[Found], new: list[Found]) -> list[tuple[str, str]]:
    """Rule 3 of SPEC.md section 7 word for word, for texts that all differ."""
    ratios = {(a.text, b.text): ratio(a.text, b.text) for a in old for b in new}
    return sorted(
        (a, b)
        for (a, b), value in ratios.items()
        if value >= MIN_RATIO
        and all(
            value - rival >= MARGIN
            for (c, d), rival in ratios.items()
            if (c == a) != (d == b)
        )
    )


def test_similar_texts_pair_by_the_rule() -> None:
    chosen = random.Random(7)
    words = ("x", "y", "user.age", "count", "len(x)", " < ", " == ", " and ", "1", "18")
    accepted = 0
    for _ in range(400):
        texts = [
            "".join(chosen.choices(words, k=chosen.randint(1, 7))) for _ in "123456"
        ]
        changed = [
            text.replace(chosen.choice(words), chosen.choice(words)) for text in texts
        ]
        old = found(*dict.fromkeys(texts))
        new = found(*(t for t in dict.fromkeys(changed) if t not in texts))
        expected = similar_by_definition(old, new)
        assert sorted((a.text, b.text) for a, b in _similar_pairs(old, new)) == expected
        accepted += len(expected)
    assert accepted > 200


def pair_by_scanning(old: list[Found], new: list[Found]) -> Pairing:
    """The first version of `pair`: one scan of both lists for every text."""
    result = Pairing()
    old_counts = Counter(found.text for found in old)
    new_counts = Counter(found.text for found in new)
    for text in old_counts.keys() & new_counts.keys():
        if old_counts[text] != new_counts[text]:
            result.duplicated.add(text)
            continue
        same_old = [found for found in old if found.text == text]
        same_new = [found for found in new if found.text == text]
        result.pairs.extend(zip(same_old, same_new, strict=True))
    taken = {found for pair in result.pairs for found in pair}
    left = [f for f in old if f not in taken and f.text not in result.duplicated]
    right = [f for f in new if f not in taken and f.text not in result.duplicated]
    pair_the_rest(result, left, right)
    result.pairs.sort(key=lambda pair: pair[1].index)
    return result


def test_grouping_by_text_pairs_as_scanning_did() -> None:
    chosen = random.Random(11)
    texts = ["x > 18", "x >= 18", "y", "not y", "x > 18 and y", "z == 1", "z == 2"]
    for _ in range(500):
        old = found(*chosen.choices(texts, k=chosen.randint(0, 12)))
        new = found(*chosen.choices(texts, k=chosen.randint(0, 12)))
        assert pair(old, new) == pair_by_scanning(old, new)


def test_ten_thousand_conditions_pair_quickly() -> None:
    old = found(*(f"value_{i} > {i}" for i in range(10_000)))
    new = found(*(f"value_{i} > {i + (i == 5_000)}" for i in range(10_000)))
    started = time.perf_counter()
    result = pair(old, new)
    assert time.perf_counter() - started < 5
    assert len(result.pairs) == 10_000


def test_hundreds_of_renamed_conditions_pair_quickly() -> None:
    old = found(*(f"value_{i} > {i} and ready" for i in range(400)))
    new = found(*(f"amount_{i} > {i} and ready" for i in range(400)))
    started = time.perf_counter()
    assert pair(old, new).ambiguous
    assert time.perf_counter() - started < 10


def test_identical_text_pairs_first_in_order() -> None:
    old = found("x > 18", "y", "x > 18")
    new = found("x > 18", "x > 18", "z")
    result = pair(old, new)
    assert [(a.index, b.index) for a, b in result.pairs] == [(0, 0), (2, 1)]
    assert result.removed == [old[1]]
    assert result.added == [new[2]]
    assert result.ambiguous


def test_duplicates_with_another_count_are_not_paired() -> None:
    result = pair(found("x > 18", "x > 18"), found("x > 18", "x >= 18"))
    assert result.pairs == []
    assert result.duplicated == {"x > 18"}
    assert [f.text for f in result.added] == ["x >= 18"]
    assert result.removed == []


def test_similar_text_pairs_with_a_margin() -> None:
    assert pairs_of(found("total < 5"), found("total <= 5")) == [
        ("total < 5", "total <= 5")
    ]
    # Too far apart: nothing pairs, and both sides are left over.
    result = pair(found("user.is_admin"), found("len(queue) > 40"))
    assert result.pairs == [] and result.ambiguous
    # Two candidates within 0.1 of each other: neither is taken.
    assert pairs_of(found("count < 10"), found("count < 11", "count < 12")) == []


def test_the_margin_is_exact() -> None:
    # 0.7 - 0.6 is just below 0.1 in floating point; the rule must still accept it.
    old, near, far = "abcdefghij", "abcdefgXYZ", "abcdefXYZW"
    assert ratio(old, near) == Fraction(7, 10)
    assert ratio(old, far) == Fraction(6, 10)
    assert pairs_of(found(old), found(near, far)) == [(old, near)]


@pytest.mark.parametrize(
    ("a", "b"), [("x > 18", "x >= 18"), ("", ""), ("abc", ""), ("a and b", "b or c")]
)
def test_ratio_is_the_difflib_ratio(a: str, b: str) -> None:
    assert float(ratio(a, b)) == SequenceMatcher(None, a, b).ratio()


def test_by_function() -> None:
    conditions = read(SOURCE).conditions
    groups = by_function(conditions)
    assert [f.text for f in groups["Order.send"]] == [
        "count",
        "total > 2",
        "count < 3 and total",
    ]
    assert sum(len(group) for group in groups.values()) == len(conditions)


def test_follow() -> None:
    newer = found("exchange_type is None", "not a and not b and t == 'direct'")
    older = found("not a and not b", "other(x)")
    assert follow(newer[1], newer, older) == older[0]
    assert follow(newer[0], newer, older) == Rewritten(("other(x)",))
    assert follow(newer[0], newer, []) == "introduced"
    assert follow(newer[0], newer, found("exchange_type is None")) == Found(
        "f", 1, "exchange_type is None", 0
    )


def test_follow_reports_an_unclear_match() -> None:
    newer = found("count < 10")
    assert follow(newer[0], newer, found("count < 11", "count < 12")) == "ambiguous"
    twice = found("x", "x")
    assert follow(twice[0], twice, found("x")) == "ambiguous"


def test_the_same_parts_in_another_order_pair() -> None:
    # 0.54 alike as text, below the 0.6 of the similarity rule.
    old, new = "x is not None and x.flag", "x.flag and x is not None"
    assert ratio(old, new) < MIN_RATIO
    assert pairs_of(found(old, "other"), found(new, "different")) == [(old, new)]
    assert pairs_of(found("a > 1 and b", "c"), found("b and a > 1", "d")) == [
        ("a > 1 and b", "b and a > 1")
    ]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("a and (b and c)", "(c and a) and b"),
        ("a or b and c", "c and b or a"),
        ("not (a and b)", "not (b and a)"),
        ("x and (y or z)", "(z or y) and x"),
    ],
)
def test_the_same_parts_form_flattens_and_sorts(old: str, new: str) -> None:
    assert pairs_of(found(old, "p"), found(new, "q")) == [(old, new)]


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("a and b or c", "a and (b or c)"),
        ("not a and b", "not (a and b)"),
        ("a and b", "a or b"),
    ],
)
def test_other_structures_are_not_the_same_parts(old: str, new: str) -> None:
    assert _same_parts_pairs(found(old), found(new)) == []


def test_the_same_parts_twice_on_one_side_are_not_paired() -> None:
    old = found("a and b and c", "c and b and a")
    new = found("b and c and a")
    assert _same_parts_pairs(old, new) == []
    assert _same_parts_pairs(new, old) == []
    assert _same_parts_pairs(old[:1], new) == [(old[0], new[0])]


def test_the_only_one_left_pairs_with_a_part_in_common() -> None:
    assert pairs_of(found("conn"), found("conn and not conn.closing")) == [
        ("conn", "conn and not conn.closing")
    ]
    assert pairs_of(found("not ready"), found("ready or forced")) == [
        ("not ready", "ready or forced")
    ]


def test_the_only_one_left_without_a_part_in_common_is_not_paired() -> None:
    result = pair(found("not explanation"), found("left == right"))
    assert result.pairs == [] and result.ambiguous
    assert pair(found("x > 1"), found("y.flag")).pairs == []
    # A shared name alone is not a shared part.
    assert ratio("user.active", "user is None") < MIN_RATIO
    result = pair(found("user.active"), found("user is None"))
    assert result.pairs == [] and result.ambiguous


def test_the_only_one_left_needs_one_on_each_side() -> None:
    result = pair(found("conn", "x"), found("conn and not conn.closing"))
    assert result.pairs == []
    assert [f.text for f in result.removed] == ["conn", "x"]


def test_pair_the_rest_lists_what_is_left() -> None:
    result = Pairing()
    pair_the_rest(result, found("a and b", "q"), found("b and a", "z"))
    assert [(a.text, b.text) for a, b in result.pairs] == [("a and b", "b and a")]
    assert [f.text for f in result.removed] == ["q"]
    assert [f.text for f in result.added] == ["z"]


def test_follow_takes_the_reordered_condition() -> None:
    newer = found("x.flag and x is not None")
    older = found("x is not None and x.flag")
    assert follow(newer[0], newer, older) == older[0]


def test_ninety_conditions_of_one_shape_each_pair() -> None:
    old = found(*(f"x{i} < 1" for i in range(90)))
    new = found(*(f"x{i} <= 1" for i in range(90)))
    # By similarity alone, x1 <= 1 is too close to x11 <= 1 for the margin.
    assert ratio("x1 < 1", "x11 <= 1") > ratio("x1 < 1", "x1 <= 1") - MARGIN
    result = pair(old, new)
    assert [(a.text, b.text) for a, b in result.pairs] == [
        (f"x{i} < 1", f"x{i} <= 1") for i in range(90)
    ]
    assert not result.ambiguous


def test_the_same_shape_ignores_operators_and_literals_only() -> None:
    assert _same_shape_pairs(found("x < 1 and y == 'a'"), found("x >= 7 and y != 'b'"))
    assert _same_shape_pairs(found("x < 1"), found("y < 1")) == []
    assert _same_shape_pairs(found("x < 1"), found("x < -1")) == []
    assert _same_shape_pairs(found("x < 1 and y"), found("y and x < 1")) == []


def test_two_conditions_of_one_shape_go_to_the_next_rule() -> None:
    old = found("x > 1", "x > 5")
    new = found("x >= 1", "x >= 6")
    assert _same_shape_pairs(old, new) == []
    # The similarity rule still finds the one with a clear margin.
    result = pair(old, new)
    assert [(a.text, b.text) for a, b in result.pairs] == [("x > 1", "x >= 1")]
    assert [f.text for f in result.removed + result.added] == ["x > 5", "x >= 6"]


def test_follow_names_what_a_condition_may_be_rewritten_from() -> None:
    newer = found("left == right")
    assert follow(newer[0], newer, found("not explanation")) == Rewritten(
        ("not explanation",)
    )
    assert follow(newer[0], newer, found("p", "q")) == Rewritten(("p", "q"))


def test_a_ratio_below_0_6_does_not_pair() -> None:
    old, new = "abcdefghijklmnopqrst", "abcdefghijkXXXXXXXXX"
    assert ratio(old, new) == Fraction(11, 20)
    assert _similar_pairs(found(old), found(new)) == []


def test_a_ratio_of_exactly_0_6_pairs_against_a_far_rival() -> None:
    old, near, far = "abcdefghij", "abcdefXYZW", "zzzzzzzzzz"
    assert ratio(old, near) == Fraction(6, 10)
    assert pairs_of(found(old), found(near, far)) == [(old, near)]


def test_a_lead_just_under_0_1_does_not_pair() -> None:
    old, near, far = "abcdefghij", "abcdefgXYZ", "abcdefgXYZWVU"
    assert ratio(old, near) == Fraction(7, 10)
    assert ratio(old, far) == Fraction(14, 23)  # 0.0913 behind
    assert pairs_of(found(old), found(near, far)) == []


def test_follow_calls_a_rival_of_exactly_0_6_unclear() -> None:
    newer = found("abcdefghij")
    older = found("abcdefXYZW", "abcdefXYZV")
    assert [ratio(old.text, newer[0].text) for old in older] == [Fraction(6, 10)] * 2
    assert follow(newer[0], newer, older) == "ambiguous"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        # Only operands of the same `and` or `or` are flattened.
        ("a and (b or c)", "a and b and c"),
        ("a or (b and c)", "a or b or c"),
    ],
)
def test_operands_of_the_other_word_are_not_flattened(old: str, new: str) -> None:
    assert _same_parts_pairs(found(old), found(new)) == []


def test_nested_operands_of_the_same_word_are_flattened() -> None:
    old, new = found("a and (b and c)"), found("(c and a) and b")
    assert _same_parts_pairs(old, new) == [(old[0], new[0])]


def many(prefix: str, count: int, last: str) -> list[Found]:
    # Names that are less than 0.6 alike, then one condition that has a clear pair.
    return found(*(f"{prefix}_{i}_{prefix}" for i in range(count - 1)), last)


def test_the_similarity_rule_runs_for_250000_comparisons() -> None:
    old, new = many("old", 500, "total < 5"), many("new", 500, "total <= 5")
    assert len(old) * len(new) == 250_000
    assert [(a.text, b.text) for a, b in _similar_pairs(old, new)] == [
        ("total < 5", "total <= 5")
    ]


def test_the_similarity_rule_is_skipped_over_250000_comparisons() -> None:
    old, new = many("old", 89, "total < 5"), many("new", 2809, "total <= 5")
    assert len(old) * len(new) == 250_001
    assert _similar_pairs(old, new) == []


def test_a_name_of_underscores_is_a_condition_like_any_other() -> None:
    # The name is as long as a number Python refuses, but it is a name.
    name = "_" * 4300
    assert where(f"if {name}:\n    pass\n".encode()) == [(MODULE, 1, name)]


def test_a_file_too_deep_for_the_parser_does_not_parse_at_line_1() -> None:
    with pytest.raises(DoesNotParse) as raised:
        read(b"x = " + b"-" * 200_000 + b"1\n")
    assert raised.value.line == 1


def test_a_bad_byte_after_two_empty_lines_is_on_line_3() -> None:
    with pytest.raises(DoesNotParse) as raised:
        read(b"\n\nname = 'caf\xe9'\n")
    assert raised.value.line == 3


@pytest.mark.parametrize(("data", "line"), [(b"\xff = 1\n", 1), (b"\n\xff = 1\n", 2)])
def test_a_bad_byte_where_the_encoding_is_looked_for_is_on_its_line(
    data: bytes, line: int
) -> None:
    # Python itself says "Non-UTF-8 code starting with '\xff' ... on line 2".
    with pytest.raises(DoesNotParse) as raised:
        read(data)
    assert raised.value.line == line
