from itertools import combinations
from types import SimpleNamespace as N

import pytest

from flipline.compare import check
from flipline.parse import Reference, parse, parse_pair
from flipline.values import count_values, values_for
from flipline.verdicts import Value


def candidates(root: str, *sources: str) -> list[Value]:
    references = parse(" or ".join(f"({source})" for source in sources)).references
    values = values_for(Reference(root), references)
    assert count_values(Reference(root), references) == len(values)
    return values


def texts(root: str, *sources: str) -> list[str]:
    return [value.replay for value in candidates(root, *sources)]


def test_one_attribute() -> None:
    assert texts("x", "x.flag") == [*("None", "N(flag=False)", "N(flag=True)", "N()")]


def test_one_key_also_gives_an_empty_dict() -> None:
    assert texts("x", "x['a']") == [*("None", '{"a": False}', '{"a": True}', "{}")]


def test_every_pattern_of_three_keys() -> None:
    found = texts("d", "d['a']", "d['b']", "d[0]")
    assert len(found) == 1 + 3**3
    names = {frozenset(key for key in ('"a"', '"b"', "0:") if key in t) for t in found}
    assert len(names) == 8
    assert '{"a": True, "b": False, 0: True}' in found


def test_four_children_still_give_every_pattern() -> None:
    assert len(texts("x", "x.a", "x.b", "x.c", "x.d")) == 1 + 3**4
    # Only more than 4 children are an assumption (SPEC.md 4.6).
    verdict = check(
        "not (x.a and x.b and x.c and x.d)", "not x.a or not (x.b and x.c and x.d)"
    )
    assert (verdict.kind, verdict.assumptions) == ("SAME", ())


def test_five_children_give_all_present_and_each_one_missing() -> None:
    attributes = texts("x", *(f"x.{name}" for name in "abcde"))
    assert len(attributes) == 1 + 2**5 + 5 * 2**4
    assert "N()" not in attributes
    keys = texts("x", *(f"x['{name}']" for name in "abcde"))
    assert len(keys) == 1 + 2**5 + 5 * 2**4 + 1
    assert "{}" in keys


@pytest.mark.parametrize(
    ("root", "source", "replay"),
    [
        ("self", "self.user.age > 18", "N(user=N(age=18))"),
        ("user", "user.age > 18 and user.active", "N(age=18, active=True)"),
        ("user", "user.profile.age > 18", "N(profile=None)"),
        ("items", "1 < items[0] < 2", "{0: 1.5}"),
        ("self", "1 < self.user['x'] < 2", 'N(user={"x": 1.5})'),
        ("data", "data['a'].b", '{"a": N(b=True)}'),
        ("data", "data['it\"s'] == ''", '{"it\\"s": ""}'),
        ("x", "x[-1]", "{-1: True}"),
    ],
)
def test_replay_of_nested_candidates(root: str, source: str, replay: str) -> None:
    (value,) = [v for v in candidates(root, source) if v.replay == replay]
    assert eval(replay, {"N": N}) == value.py


def test_uses_of_the_object_itself_add_their_candidates() -> None:
    found = texts("x", "x is not None and x.flag", "x")
    assert {"None", "True", "False", "0", '""', "N(flag=True)"} <= set(found)


def test_a_dict_used_alone_can_be_true_without_the_keys() -> None:
    assert '{"other": 0}' in texts("x", "x and x['a']")
    assert '{"other_": 0}' in texts("x", "x and x['other']")


@pytest.mark.parametrize("size", range(1, 7))
def test_a_true_dict_without_the_keys_exists_at_every_size(size: int) -> None:
    keys = [f"d['{name}']" for name in "abcdef"[:size]]
    for root, start in (("d", ""), ("x", "x.")):
        sources = [start + source for source in ["d", *keys]]
        found = texts(root, *sources)
        for needed in ('{"other": 0}', "{}"):
            assert (needed if root == "d" else f"N(d={needed})") in found


def test_only_paths_below_the_reference_count() -> None:
    uses = parse_pair("x.a.b > 1 and x.c", "y.a.b").references
    (a,) = [name for name in uses if str(name) == "x.a.b"]
    assert all(
        value.replay == "None" or value.replay.startswith("N(b=")
        for value in values_for(Reference("x", a.steps[:1]), uses)
        if value.replay != "N()"
    )


def test_huge_trees_are_counted_without_building_them() -> None:
    source = " and ".join(f"x.a{i} > {i}" for i in range(30))
    assert count_values(Reference("x"), parse(source).references) > 10**20


def test_fewer_missing_children_come_first() -> None:
    found = texts("x", "x.a == 1", "x.b == 1", "x.c.d")
    missing = [
        (0 if "a=" in t else 1) + (0 if "b=" in t else 1) + (0 if "c=" in t else 1)
        for t in found
        if t.startswith("N(") and "c=N()" not in t
    ]
    assert missing == sorted(missing)


def test_missing_parts_rank_after_present_ones() -> None:
    found = texts("user", "user.age > 18 and user.active")
    assert found.index("N(age=18, active=True)") < found.index("N(active=False)")


def test_objects_rank_between_none_and_fractions() -> None:
    # SPEC.md 6.1: the kind of value counts first, missing children only after it.
    plain = {value.replay: value.rank for value in candidates("x", "x == 1.5")}
    none, *objects = candidates("x", "x.a", "x.b.c == 1.5")
    assert none.replay == "None"
    assert none.rank < objects[0].rank
    assert objects[-1].rank < plain["1.5"]


def behaviour(parts: tuple[str, ...], value: object) -> tuple[object, ...]:
    outcomes: list[object] = []
    for part in parts:
        try:
            outcomes.append(bool(eval(part, {"x": value})))
        except (TypeError, AttributeError, LookupError) as error:
            outcomes.append(type(error))
    return tuple(outcomes)


OTHERS = [None, 0, 2, 0.5, True, "", "text", (), object()]
OBJECTS = [
    *(N(), N(z=1), N(a=None), N(a=0), N(a=7), N(a="q"), N(a=N()), N(a=N(b=None))),
    *(N(a=N(b=9)), N(a=N(b="q")), N(a=N(b=0.5), c=1), N(c=0), N(c=[]), N(a=3, c=2.5)),
]
DICTS = [
    *({}, {"z": 1}, {"a": None}, {"a": 0}, {"a": 7}, {"a": "q"}, {"a": {}}),
    *({"a": {"b": None}}, {"a": {"b": 9}}, {"a": {"z": 1}}, {"a": {"b": 0.5}, 0: 1}),
    *({0: 0}, {0: []}, {"a": 3, 0: 2.5}),
]
ATTRIBUTE_PARTS = [
    *("x", "x is None", "x is True", "x == 2", "x < 5", "x in {1, 2}"),
    *("x.a", "x.a is None", "x.a > 1", "x.a in {3}", "x.a.b", "x.a.b > 1", "x.c == 1"),
]
KEY_PARTS = [
    part.replace(".a", "['a']").replace(".b", "['b']").replace(".c", "[0]")
    for part in ATTRIBUTE_PARTS
]


@pytest.mark.parametrize(
    ("parts", "values"),
    [(ATTRIBUTE_PARTS, OBJECTS + OTHERS), (KEY_PARTS, DICTS + [None, 0, 2, 0.5, True])],
    ids=["attributes", "keys"],
)
def test_every_object_behaves_like_a_candidate(
    parts: list[str], values: list[object]
) -> None:
    for chosen in combinations(parts, 2):
        covered = {behaviour(chosen, v.py) for v in candidates("x", *chosen)}
        for value in values:
            assert behaviour(chosen, value) in covered, (chosen, value)


def test_an_object_used_alone_also_counts_as_false() -> None:
    # SPEC.md 4.9: `x.a and x` against `x.a` differs only for a false object.
    assert texts("x", "x.a and x") == [
        *("False", "True", "0", '""', "None"),
        *("N(a=False)", "N(a=True)", "N()"),
        *("F(a=False)", "F(a=True)", "F()"),
    ]
    assert not bool(candidates("x", "x.a and x")[-2].py)


def test_a_node_below_the_root_gets_false_twins_too() -> None:
    found = texts("x", "x.u.v and x.u")
    assert {"N(u=F(v=False))", "N(u=F(v=True))", "N(u=F())"} <= set(found)
    assert not [text for text in found if text.startswith("F(")]


@pytest.mark.parametrize("source", ["x.a", "x.a > 1 or x is None", "x['a'] and x"])
def test_no_false_twin_without_an_object_used_alone(source: str) -> None:
    assert not [text for text in texts("x", source) if "F(" in text]


def test_false_objects_rank_after_every_other_object() -> None:
    found = candidates("x", "x.a and x.b.c and x and x.b")
    objects = [value for value in found if value.replay[:2] in ("N(", "F(")]
    holds_false = ["F(" in value.replay for value in objects]
    assert holds_false == sorted(holds_false)
    assert any(holds_false)
    ranks = [value.rank for value in objects]
    assert ranks == sorted(ranks)


def test_a_plain_false_child_ranks_its_object_after_the_others() -> None:
    # F() here is a candidate of `user.name` itself, not an object built for its
    # children; it is still "an object that counts as false anywhere in" user.
    found = texts("user", "len(user.name) > 0 or user.name", "user.name > 1")
    assert found[-1] == "N(name=F())"
    assert found.index('N(name=float("nan"))') < found.index("N()")


def test_wide_objects_are_listed_in_order_of_their_paths() -> None:
    from flipline.values.objects import wide_paths

    a = " and ".join(f"x.a.{name}" for name in "pqrstu")  # 6 attributes
    b = " and ".join(f"x.b.{name}" for name in "pqrst")  # 5 attributes
    pair = parse_pair(f"{a} and {b}", f"{b} and {a}")
    found = wide_paths(Reference("x", ()), pair.references)
    assert [(str(path), count) for path, count, _ in found] == [("x.a", 6), ("x.b", 5)]
