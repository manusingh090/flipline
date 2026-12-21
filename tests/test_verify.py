"""`--verify` (SPEC.md 5.8): a witness is run in a separate, plain Python.

The checker must confirm what is true and, above all, refuse what is not, so most
of these tests hand it a witness that was tampered with.
"""

import json
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from git_support import Repo
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from flipline import compare
from flipline.cli import main
from flipline.compare import check
from flipline.verdicts import Err, Ok, Outcome, Value, Verdict
from flipline.verify import verify, verify_witness


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo.create(tmp_path / "repo")


GUARD = ("x is not None and x.flag", "x.flag and x is not None")

EMPTY = " ".join(['""'] * 3_300)

DIFFERENT = [
    pytest.param("age > 18", "age >= 18", id="boundary"),
    pytest.param(*GUARD, id="crash"),
    pytest.param("x == x", "True", id="NaN"),
    pytest.param("x > 1 and x < 2", "x > 2 and x < 1", id="fraction"),
    pytest.param("u.age > 18", "u.age >= 18", id="object"),
    pytest.param("x.a and x", "x.a", id="object-that-counts-as-false"),
    pytest.param('d["a"] and d["b"]', 'd["b"] and d["a"]', id="dict"),
    pytest.param("x in {1, 2}", "x in (1, 2)", id="set"),
    pytest.param('x == "\U0001f389é"', 'x != "\U0001f389é"', id="not-ascii"),
    pytest.param("r and N", "r or N", id="names-the-replay-uses"),
    pytest.param("(a  # why\n or b)", "a and b", id="comment-and-line-break"),
    pytest.param("not True", "True", id="no-variables"),
    # Windows allows about 32,000 characters on a command line, and escapes quotes.
    pytest.param(f"x == {EMPTY}", f"x != {EMPTY}", id="long"),
]


@pytest.mark.parametrize(("old", "new"), DIFFERENT)
def test_verify_confirms_every_kind_of_witness(old: str, new: str) -> None:
    verdict = check(old, new, max_witnesses=3)
    assert verdict.kind == "DIFFERENT"
    results = verify(verdict, old, new)
    assert len(results) == len(verdict.witnesses)
    assert [result.detail for result in results if not result.ok] == []


@pytest.mark.parametrize("options", [[], ["--json"]], ids=["text", "json"])
def test_verify_prints_one_result_per_witness(
    capsys: pytest.CaptureFixture[str], options: list[str]
) -> None:
    command = ["check", "x is None", "not x", "--witnesses", "2", *options]
    assert main(command) == 1
    without = capsys.readouterr().out
    assert main([*command, "--verify"]) == 1
    out = capsys.readouterr().out
    assert "verif" not in without
    if not options:
        found = re.findall(r"^  verified: (.*)$", out, re.MULTILINE)
        assert found == ["OK, Python gives False and True"] * 2
        return
    data, plain = json.loads(out), json.loads(without)
    assert list(data) == [*plain, "verified", "verify_detail"]
    for item, before in zip(data["witnesses"], plain["witnesses"], strict=True):
        assert list(item) == [*before, "verified", "verify_detail"]
        assert item["verified"] is True
    assert data["verified"] is True
    assert data["verify_detail"] == data["witnesses"][0]["verify_detail"]


@pytest.mark.parametrize(
    ("old", "new", "verdict", "code"),
    [
        ("a and b", "b and a", "SAME", 0),
        ("callable(a)", "not callable(a)", "MAYBE", 2),
        (
            " and ".join(f"v{i}" for i in range(40)),
            " and ".join(f"v{i}" for i in reversed(range(40))),
            "UNKNOWN",
            3,
        ),
        ("(n := a)", "a", "UNSUPPORTED", 4),
    ],
)
def test_verify_without_a_replay_changes_no_answer(
    capsys: pytest.CaptureFixture[str], old: str, new: str, verdict: str, code: int
) -> None:
    assert main(["check", old, new, "--verify"]) == code
    last = capsys.readouterr().out.splitlines()[-1]
    assert last == f"  verified: nothing to run, {verdict} has no replay"
    assert main(["check", old, new, "--verify", "--json"]) == code
    data = json.loads(capsys.readouterr().out)
    assert data["verified"] is None
    assert data["verify_detail"] is None


TAMPERED: list[tuple[dict[str, str], Outcome, Outcome, str]] = [
    ({"age": "17"}, Ok(False), Ok(True), "Python gives False and False, not"),
    ({"age": "18"}, Ok(True), Ok(False), "Python gives False and True, not"),
    ({"age": "None"}, Ok(False), Ok(True), "ERROR(TypeError) and ERROR(TypeError)"),
    ({"age": "18"}, Err("KeyError"), Ok(True), "not ERROR(KeyError) and True"),
    ({"age": "17"}, Ok(False), Ok(False), "both give False"),
    ({"age": "missing_name"}, Ok(False), Ok(True), "Python failed: NameError"),
    ({"age": "("}, Ok(False), Ok(True), "Python failed: SyntaxError"),
]


@pytest.mark.parametrize(("values", "old", "new", "detail"), TAMPERED)
def test_verify_refuses_a_wrong_witness(
    values: dict[str, str], old: Outcome, new: Outcome, detail: str
) -> None:
    real = check("age > 18", "age >= 18").witness
    assert real is not None
    bogus = {name: Value(None, text, 0) for name, text in values.items()}
    witness = replace(real, values=bogus, old=old, new=new)
    result = verify_witness("age > 18", "age >= 18", witness)
    assert not result.ok
    assert detail in result.detail


def test_verify_gives_up_after_the_timeout() -> None:
    real = check("age > 18", "age >= 18").witness
    assert real is not None
    endless = replace(real, values={"age": Value(18, "any(iter(int, 1))", 0)})
    result = verify_witness("age > 18", "age >= 18", endless, timeout=0.5)
    assert (result.ok, result.returncode) == (False, None)
    assert result.detail == "no answer after 0.5 s"


def _with_a_wrong_witness(verdict: Verdict) -> Verdict:
    wrong = tuple(replace(w, old=w.new, new=w.old) for w in verdict.witnesses)
    return replace(verdict, witness=wrong[0], witnesses=wrong)


def test_a_wrong_witness_exits_70_and_writes_no_test(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wrong = _with_a_wrong_witness(check(*GUARD))
    monkeypatch.setattr(compare, "check", lambda *_, **__: wrong)
    target = tmp_path / "test_guard.py"
    command = ["check", *GUARD, "--verify", "--emit-test", str(target)]
    assert main(command) == 70
    assert "  verified: FAILED, Python gives" in capsys.readouterr().out
    assert not target.exists()
    assert main(["check", *GUARD, "--verify", "--json"]) == 70
    assert json.loads(capsys.readouterr().out)["verified"] is False


def test_verify_loads_nothing_from_the_current_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "ran"
    planted = f"open({str(marker)!r}, 'w').close()\n"
    for name in ("types.py", "flipline.py", "sitecustomize.py", "usercustomize.py"):
        (tmp_path / name).write_text(planted, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    verdict = check(*GUARD)
    assert all(result.ok for result in verify(verdict, *GUARD))
    assert not marker.exists()


def test_verify_never_runs_a_call_of_the_condition(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    marker = tmp_path / "ran"
    touch = f"open({str(marker)!r}, 'w')"
    assert main(["check", f"x > 18 or {touch}", f"x > 19 or {touch}", "--verify"]) == 2
    assert "nothing to run" in capsys.readouterr().out
    assert not marker.exists()


def test_diff_verifies_each_change(
    repo: Repo, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo.commit({"a.py": "if age > 18:\n    pass\nif callable(b):\n    pass\n"})
    repo.commit({"a.py": "if age >= 18:\n    pass\nif not callable(b):\n    pass\n"})
    command = ["diff", "HEAD", "--repo", str(repo.path), "--verify"]
    assert main(command) == 1
    out = capsys.readouterr().out
    assert out.count("    verified: OK, Python gives False and True") == 1
    assert out.count("    verified: nothing to run, MAYBE has no replay") == 1
    assert main([*command, "--json"]) == 1
    items = json.loads(capsys.readouterr().out)
    assert {item["verdict"]: item["verified"] for item in items} == {
        "DIFFERENT": True,
        "MAYBE": None,
    }
    wrong = _with_a_wrong_witness(check("age > 18", "age >= 18"))
    monkeypatch.setattr(compare, "check", lambda *_, **__: wrong)
    assert main(command) == 70


def test_emitted_test_passes_without_flipline(tmp_path: Path) -> None:
    target = tmp_path / "test_guard.py"
    command = ["check", *GUARD, "--verify", "--emit-test", str(target)]
    assert main(command) == 1
    source = target.read_text(encoding="utf-8")
    assert not re.search(r"^\s*(import|from)\s+flipline", source, re.MULTILINE)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", target.name],
        check=False,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stdout
    assert "1 passed" in done.stdout


# --- random pairs, answered by plain Python ----------------------------------------

# Names that the replay doesn't use itself (6.3: `N`, `F` and `r`).
NAMES = ("x", "y", "z")

# (value, replay text): the test makes the inputs, not Flipline.
VALUES = st.sampled_from(
    [
        (0, "0"),
        (1, "1"),
        (-2, "-2"),
        (2.5, "2.5"),
        (float("nan"), 'float("nan")'),
        (float("inf"), 'float("inf")'),
        ("", '""'),
        ("a", '"a"'),
        (None, "None"),
        (True, "True"),
        (False, "False"),
        ([], "[]"),
        ({"a": 1}, '{"a": 1}'),
    ]
)


@st.composite
def inputs(draw: st.DrawFn) -> tuple[object, str]:
    if draw(st.integers(0, 3)) == 0:
        inner, text = draw(VALUES)
        if draw(st.booleans()):
            return SimpleNamespace(a=inner), f"N(a={text})"
        return SimpleNamespace(), "N()"
    return draw(VALUES)


LITERALS = ["0", "1", "2.5", "-2", '"a"', '""', "None", "True", "(1, 2)", '["a"]']


@st.composite
def atoms(draw: st.DrawFn) -> str:
    name = draw(st.sampled_from(NAMES))
    if draw(st.booleans()):
        name += ".a"
    kind = draw(st.integers(0, 4))
    if kind == 0:
        return name
    if kind == 1:
        op = draw(st.sampled_from(["<", "<=", ">", ">=", "==", "!="]))
        return f"{name} {op} {draw(st.sampled_from(LITERALS[:7]))}"
    if kind == 2:
        op = draw(st.sampled_from(["in", "not in"]))
        return f"{name} {op} {draw(st.sampled_from(LITERALS[-2:]))}"
    if kind == 3:
        return f"{name} {draw(st.sampled_from(['is', 'is not']))} None"
    return f"{name} {draw(st.sampled_from(['<', '==']))} {draw(st.sampled_from(NAMES))}"


def random_conditions() -> st.SearchStrategy[str]:
    return st.recursive(
        atoms(),
        lambda inner: st.one_of(
            inner.map(lambda c: f"not ({c})"),
            st.tuples(inner, st.sampled_from([" and ", " or "]), inner).map(
                lambda t: f"({t[0]}){t[1]}({t[2]})"
            ),
        ),
        max_leaves=4,
    )


def plain_outcome(condition: str, scope: dict[str, object]) -> Outcome:
    try:
        return Ok(bool(eval(condition, {}, dict(scope))))
    except Exception as error:  # noqa: BLE001 - any error is a valid outcome
        return Err(type(error).__name__)


def changed(answer: Outcome, how: int) -> Outcome:
    """Another answer: the opposite one, an error for an answer, or the reverse."""
    if isinstance(answer, Ok):
        return Err("KeyError") if how == 0 else Ok(not answer.value)
    return Ok(how == 0)


def verify_random_pairs(examples: int) -> None:
    template = check("age > 18", "age >= 18").witness
    assert template is not None

    @settings(
        max_examples=examples,
        derandomize=True,
        deadline=None,
        database=None,
        suppress_health_check=list(HealthCheck),
    )
    @given(
        random_conditions(),
        random_conditions(),
        st.tuples(inputs(), inputs(), inputs()),
        st.integers(0, 1),
        st.booleans(),
    )
    def run(
        old: str,
        new: str,
        drawn: tuple[tuple[object, str], ...],
        how: int,
        change_old: bool,
    ) -> None:
        scope = {name: value for name, (value, _) in zip(NAMES, drawn, strict=True)}
        used = {node for node in NAMES if node in old + " " + new}
        values = {
            name: Value(None, text, 0)
            for name, (_, text) in zip(NAMES, drawn, strict=True)
            if name in used
        }
        answers = plain_outcome(old, scope), plain_outcome(new, scope)
        true = replace(template, values=values, old=answers[0], new=answers[1])
        result = verify_witness(old, new, true)
        # 5.8: the printed answers must equal the reported ones and must differ.
        assert result.ok == (answers[0] != answers[1]), (old, new, values, result)
        if answers[0] == answers[1]:
            assert "both give" in result.detail, result
        wrong = (
            (changed(answers[0], how), answers[1])
            if change_old
            else (answers[0], changed(answers[1], how))
        )
        assert wrong != answers
        tampered = replace(template, values=values, old=wrong[0], new=wrong[1])
        refused = verify_witness(old, new, tampered)
        assert not refused.ok, (old, new, values, wrong, refused)

    run()


def test_verify_accepts_the_true_answers_of_random_pairs() -> None:
    verify_random_pairs(30)


@pytest.mark.slow
def test_verify_accepts_the_true_answers_of_random_pairs_at_length() -> None:
    verify_random_pairs(600)
