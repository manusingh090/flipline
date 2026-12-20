import ast
import importlib.util
import subprocess
import sys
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
