"""The browser playground in docs/ runs the same source as the command line."""

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
SCRIPT = ROOT / "scripts" / "build_playground.py"


def load(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_bundle_holds_every_source_file_as_it_is_now() -> None:
    bundle = json.loads((DOCS / "flipline_bundle.json").read_text(encoding="utf-8"))
    source = ROOT / "src"
    assert bundle == {
        path.relative_to(source).as_posix(): path.read_text(encoding="utf-8")
        for path in source.rglob("*.py")
    }, "run python3 scripts/build_playground.py"


def test_the_script_notices_an_outdated_bundle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    done = subprocess.run([sys.executable, SCRIPT, "--check"], check=False, timeout=60)
    assert done.returncode == 0
    script = load(SCRIPT)
    (tmp_path / "docs").mkdir()
    target = tmp_path / "docs" / "flipline_bundle.json"
    monkeypatch.setattr(script, "ROOT", tmp_path)
    monkeypatch.setattr(script, "BUNDLE", target)
    assert script.main(["--check"]) == 1
    assert not target.exists()
    assert script.main([]) == 0
    first = target.read_bytes()
    assert script.main([]) == 0
    assert target.read_bytes() == first
    assert script.main(["--check"]) == 0
    assert script.main(["--typo"]) == 2
    capsys.readouterr()


def test_every_file_the_page_loads_exists() -> None:
    page = (DOCS / "index.html").read_text(encoding="utf-8")
    script = (DOCS / "playground.js").read_text(encoding="utf-8")
    worker = (DOCS / "worker.js").read_text(encoding="utf-8")
    loaded = [
        *re.findall(r'<script src="([^"]+)"', page),
        *re.findall(r'new Worker\("([^"]+)"', script),
        *re.findall(r'load\("([^"]+)"', worker),
    ]
    assert sorted(loaded) == [
        "flipline_bundle.json",
        "playground.js",
        "playground.py",
        "timeline_examples.json",
        "worker.js",
    ]
    assert [name for name in loaded if not (DOCS / name).is_file()] == []
    ids = set(re.findall(r'\bid="([^"]+)"', page))
    assert set(re.findall(r'\bel\("([^"]+)"\)', script)) <= ids


def test_what_the_page_gets_for_each_kind_of_answer() -> None:
    answer = load(DOCS / "playground.py").answer
    found = json.loads(answer("x is not None and x.flag", "x.flag and x", 200_000))
    assert found["verdict"] == "DIFFERENT"
    assert found["program"].startswith("import types")
    assert "def test_witness_1() -> None:" in found["test"]
    for old, new, verdict in (
        ("a and b", "b and a", "SAME"),
        ("f(a)", "g(a)", "MAYBE"),
        ("[y for y in x]", "x", "UNSUPPORTED"),
    ):
        found = json.loads(answer(old, new, 200_000))
        assert found["verdict"] == verdict
        assert "program" not in found
    assert json.loads(answer("a and b", "b", 1))["verdict"] == "UNKNOWN"
    assert json.loads(answer("a and", "b", 1)) == {
        "error": "invalid syntax at line 1, column 6"
    }
