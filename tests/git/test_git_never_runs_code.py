"""Flipline reads the code of an analysed project and never runs it."""

import ast
from pathlib import Path

import pytest
from repos import GitRepo

import flipline
from flipline.cli import main


def test_the_analysed_project_is_never_run(
    repo: GitRepo, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    marker = tmp_path / "ran"
    touch = f"open({str(marker)!r}, 'w').close()"
    for number in (18, 19):
        code = f"{touch}\nif x > {number} or {touch}:\n    {touch}\n"
        repo.commit({name: code for name in ("a.py", "ast.py", "conftest.py")})
    assert main(["diff", "HEAD", "--repo", str(repo.path)]) == 2
    call = ast.unparse(ast.parse(touch))
    for case in ("x=1", f"x=1, {call}=False"):
        main(["blame", "a.py:2", "--repo", str(repo.path), "--case", case])
    main(["check", f"x > 18 or {touch}", f"x > 19 or {touch}"])
    assert "MAYBE" in capsys.readouterr().out
    assert not marker.exists()


def test_no_source_file_can_run_text_as_code() -> None:
    running = {"eval", "exec", "compile", "__import__"}
    for path in Path(flipline.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            assert not (isinstance(node, ast.Name) and node.id in running), path
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [alias.name for alias in node.names]
                module = getattr(node, "module", None) or ""
                assert not {"importlib", "runpy"} & {*names, module.split(".")[0]}, path
