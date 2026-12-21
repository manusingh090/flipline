import ast
import importlib.util
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
SOURCE = ROOT / "scripts" / "test.py"


@pytest.fixture
def script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """scripts/test.py, with its `.venv` in a folder of its own."""
    spec = importlib.util.spec_from_file_location("test_script", SOURCE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "VENV", tmp_path / ".venv")
    return module


def fake_python(script: ModuleType) -> Path:
    python = script.VENV / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    return python


def test_pytest_gets_the_arguments_and_gives_the_exit_code(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    python = fake_python(script)
    monkeypatch.setattr(script, "installed", lambda _: True)
    commands = []

    def call(command: list[str], **_: object) -> int:
        commands.append(command)
        return 5

    monkeypatch.setattr(subprocess, "call", call)
    assert script.main(["-x", "tests/test_hostile.py"]) == 5
    assert script.main(["--all", "-q"]) == 5
    assert commands == [
        [str(python), "-m", "pytest", "-x", "tests/test_hostile.py"],
        [str(python), "-m", "pytest", "-m", "slow or not slow", "-q"],
    ]


def test_all_takes_in_every_test(script: ModuleType) -> None:
    # pytest.ini_options leaves out "slow"; a later -m replaces that one.
    assert "-m 'not slow'" in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert script.ALL == ["-m", "slow or not slow"]


def test_an_old_python_gets_a_clear_message(script: ModuleType) -> None:
    message = script.too_old((3, 10, 4), "/usr/bin/python3")
    assert "needs Python 3.11 or newer" in message
    assert "Python 3.10.4 (/usr/bin/python3)" in message
    assert script.too_old((3, 11, 0), "python") is None


def test_an_old_python_can_read_the_script() -> None:
    # Python 3.7 must get as far as the message: no newer syntax, and no
    # annotation such as list[str] or Path | None that it can't evaluate.
    tree = ast.parse(SOURCE.read_text(encoding="utf-8"), feature_version=(3, 7))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            annotations = [node.returns, *(a.annotation for a in node.args.args)]
            for annotation in filter(None, annotations):
                assert isinstance(annotation, (ast.Name, ast.Constant)), node.name


@pytest.mark.parametrize("module", ["venv", "ensurepip"])
def test_a_missing_venv_gets_a_clear_message(
    script: ModuleType,
    module: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setitem(sys.modules, module, None)  # import now fails
    assert script.main([]) == 1
    assert "sudo apt install python3-venv" in capsys.readouterr().err
    assert not script.VENV.exists()


def test_a_half_made_venv_is_removed(
    script: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        script.VENV.mkdir()
        return subprocess.CompletedProcess(command, 1, "", "no space left\n")

    monkeypatch.setattr(subprocess, "run", run)
    assert script.main([]) == 1
    assert not script.VENV.exists()
    err = capsys.readouterr().err
    assert "no space left" in err
    assert "failed" in err


def test_a_venv_without_python_is_not_used(
    script: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    script.VENV.mkdir()
    assert script.main([]) == 1
    assert "has no Python in it" in capsys.readouterr().err
    assert script.VENV.exists()


def test_it_installs_once_until_pyproject_changes(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    python = fake_python(script)
    installs = []

    def call(command: list[str], **_: object) -> int:
        if "pip" in command:
            installs.append(command[-1])
        return 0

    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        found = ROOT / "src" / "flipline" / "__init__.py"
        return subprocess.CompletedProcess(command, 0, f"{found}\n", "")

    monkeypatch.setattr(subprocess, "call", call)
    monkeypatch.setattr(subprocess, "run", run)
    assert script.environment() == python
    assert script.environment() == python
    assert installs == [".[test]"]
    script.stamp().write_text("an older pyproject.toml", encoding="utf-8")
    assert script.environment() == python
    assert installs == [".[test]", ".[test]"]


def test_a_flipline_from_elsewhere_is_installed_over(
    script: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    python = fake_python(script)
    script.stamp().write_text(script.wanted(), encoding="utf-8")

    def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        elsewhere = tmp_path / "site-packages" / "flipline" / "__init__.py"
        return subprocess.CompletedProcess(command, 0, f"{elsewhere}\n", "")

    monkeypatch.setattr(subprocess, "run", run)
    assert not script.installed(python)


def node_ids(command: list[str]) -> list[str]:
    listed = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return [line for line in listed.stdout.splitlines() if "::" in line]


def test_every_test_runs_exactly_once(script: ModuleType) -> None:
    # The files come from the folder, so a new one can't be forgotten; the runs
    # side by side and the run alone together hold what one pytest collects.
    jobs, alone = script.plan(script.test_files())
    python = Path(sys.executable)
    runs = [script.Job("all", []), script.Job("alone", alone), *jobs]
    commands = [script.pytest_command(python, job, ["--collect-only"]) for job in runs]
    with ThreadPoolExecutor(8) as pool:
        lists = list(pool.map(node_ids, commands))
    everything, *parts = lists
    planned = [node for part in parts for node in part]
    assert len(everything) > 2_000
    assert sorted(planned) == sorted(everything)


def test_tests_that_check_time_run_alone(script: ModuleType) -> None:
    jobs, alone = script.plan(script.test_files())
    assert "tests/test_hostile.py" in alone  # its fixture checks the time
    assert "tests/test_matrix.py::test_case_108_speed" in alone
    assert (
        "tests/unit/test_parse.py::test_case_50_a_million_characters_is_rejected_instantly"
        in alone
    )
    # It only prints how long it took.
    assert not [test for test in alone if "test_judge_fuzz" in test]
    labels = [job.label for job in jobs]
    assert labels[:5] == [
        "tests/test_fuzz.py (part)",
        "tests/test_fuzz.py (1/2)",
        "tests/test_fuzz.py (2/2)",
        "tests/test_judge_fuzz.py",
        "tests/test_cli.py (1/6)",
    ]
    assert "tests/unit (1/4)" in labels
    assert not [label for label in labels if label.startswith("tests/unit/")]


def test_a_file_in_parts_runs_every_nth_test(script: ModuleType) -> None:
    jobs = script.in_parts("tests/test_cli.py", ["tests/test_cli.py"])
    assert [job.part for job in jobs] == [(index, 6) for index in range(6)]
    python = Path(sys.executable)
    parts = [
        node_ids(script.pytest_command(python, job, ["--collect-only"])) for job in jobs
    ]
    everything = node_ids(
        script.pytest_command(
            python, script.Job("all", ["tests/test_cli.py"]), ["--collect-only"]
        )
    )
    assert [part for index in range(6) for part in everything[index::6]] == [
        node for part in parts for node in part
    ]
    assert script.in_parts("tests/test_cli_x.py", ["x"])[0].part is None


def test_quick_runs_nothing_alone(script: ModuleType) -> None:
    jobs, alone = script.plan(script.QUICK, quick=True)
    assert alone == []
    timed = [job for job in jobs if job.label.startswith("checks of time")]
    assert jobs[: len(timed)] == timed
    assert [job.label for job in timed] == [
        f"checks of time ({n}/5)" for n in range(1, 6)
    ]
    assert (
        timed[0].arguments == script.plan(script.QUICK)[1] == ["tests/test_hostile.py"]
    )


def test_a_longer_name_goes_with_the_shorter(script: ModuleType) -> None:
    # --deselect leaves out every test whose name starts with the one given.
    tests = ["f.py::test_a", "f.py::test_ab", "f.py::test_b"]
    assert script.with_longer_names(["f.py::test_a"], tests) == tests[:2]


def test_the_counts_and_the_total(script: ModuleType) -> None:
    line = "1 failed, 996 passed, 9 deselected, 3 warnings in 49.81s"
    assert script.counts("....\n" + line + "\n") == {"failed": 1, "passed": 996}
    assert script.counts("no summary") == {}
    assert (
        script.collected("2481/2502 tests collected (21 deselected) in 1.21s") == 2481
    )
    assert script.collected("7 tests collected in 0.1s") == 7
    found = {"passed": 2480, "skipped": 1}
    assert script.total(found, 144.2) == "2,480 passed, 1 skipped in 2 min 24 s"
    assert script.total({"passed": 3}, 9.6) == "3 passed in 10 s"


def test_without_arguments_the_files_run_side_by_side(
    script: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_python(script)
    monkeypatch.setattr(script, "installed", lambda _: True)
    runs = []

    def run_files(python: Path, quick: bool = False, slow: bool = False) -> int:
        runs.append((quick, slow))
        return 0

    monkeypatch.setattr(script, "run_files", run_files)
    assert script.main([]) == 0
    assert script.main(["--all"]) == 0
    assert script.main(["--quick"]) == 0
    assert script.main(["--quick", "-x"]) == 2
    assert runs == [(False, False), (False, True), (True, False)]


def test_quick_files_exist(script: ModuleType) -> None:
    assert all((ROOT / path).is_file() for path in script.QUICK)
