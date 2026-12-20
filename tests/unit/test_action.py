"""The composite action in action.yml, run with bash as GitHub runs it."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")


def script() -> str:
    """The `run: |` block of the action's one step, without its indent."""
    lines = (ROOT / "action.yml").read_text(encoding="utf-8").splitlines()
    start = lines.index("      run: |") + 1
    body = []
    for line in lines[start:]:
        if line and not line.startswith(" " * 8):
            break
        body.append(line[8:])
    return "\n".join(body) + "\n"


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repository whose last commit turns `x < 1` into `x <= 1`."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "test")
    git(repo, "config", "user.email", "test@example.com")
    (repo / "app.py").write_text("def f(x):\n    if x < 1:\n        return 1\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "first")
    (repo / "app.py").write_text("def f(x):\n    if x <= 1:\n        return 1\n")
    git(repo, "commit", "-q", "-am", "second")
    # Imported instead of Flipline if the checked folder were on the import path.
    planted = repo / "flipline"
    planted.mkdir()
    (planted / "__init__.py").write_text("open('imported', 'w').close()\n")
    (planted / "__main__.py").write_text("open('imported', 'w').close()\n")
    return repo


def run(repo: Path, **inputs: str) -> tuple[int, str, str]:
    output = repo.parent / "output"
    output.write_text("")
    env = {
        **os.environ,
        "GITHUB_ACTION_PATH": str(ROOT),
        "GITHUB_OUTPUT": str(output),
        "FLIPLINE_REVISIONS": inputs.get("revisions", ""),
        "FLIPLINE_FAIL_ON": inputs.get("fail_on", "different"),
        "FLIPLINE_VERIFY": inputs.get("verify", "false"),
        "FLIPLINE_BASE": inputs.get("base", ""),
    }
    env.pop("PYTHONPATH", None)
    done = subprocess.run(
        [str(BASH), "-eo", "pipefail", "-c", script()],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert not (repo / "imported").exists()
    return done.returncode, done.stdout, output.read_text()


def test_a_changed_answer_fails_with_an_annotation(repo: Path) -> None:
    code, out, output = run(repo)
    assert code == 1
    assert output == "exit-code=1\n"
    assert out.startswith("::warning file=app.py,line=2")
    assert "DIFFERENT" in out


@pytest.mark.parametrize(("fail_on", "expected"), [("never", 0), ("maybe", 1)])
def test_fail_on(repo: Path, fail_on: str, expected: int) -> None:
    code, _, output = run(repo, fail_on=fail_on)
    assert (code, output) == (expected, "exit-code=1\n")


def test_no_change_passes(repo: Path) -> None:
    git(repo, "commit", "-q", "--allow-empty", "-m", "nothing")
    for fail_on in ("different", "maybe"):
        assert run(repo, fail_on=fail_on)[::2] == (0, "exit-code=0\n")


def test_revisions_and_verify(repo: Path) -> None:
    git(repo, "commit", "-q", "--allow-empty", "-m", "nothing")
    # --format github prints only the annotations; a failed check would exit 70.
    code, out, output = run(repo, revisions="HEAD~2..HEAD", verify="true")
    assert (code, output) == (1, "exit-code=1\n")
    assert "x=1 (False -> True)" in out


def test_a_pull_request_compares_with_its_base(repo: Path) -> None:
    git(repo, "branch", "base", "HEAD~1")
    git(repo, "update-ref", "refs/remotes/origin/base", "base")
    git(repo, "commit", "-q", "--allow-empty", "-m", "nothing")
    assert run(repo, base="base")[::2] == (1, "exit-code=1\n")


def test_an_error_always_fails(repo: Path) -> None:
    code, _, output = run(repo, revisions="no-such-commit", fail_on="never")
    assert code >= 64
    assert output == f"exit-code={code}\n"


def test_a_revision_is_never_an_option(repo: Path) -> None:
    code, _, _ = run(repo, revisions="--help", fail_on="never")
    assert code >= 64


@pytest.mark.parametrize("inputs", [{"fail_on": "sometimes"}, {"verify": "yes"}])
def test_bad_inputs_are_refused(repo: Path, inputs: dict[str, str]) -> None:
    code, out, output = run(repo, **inputs)
    assert code == 2
    assert out.startswith("::error::")
    assert output == ""
