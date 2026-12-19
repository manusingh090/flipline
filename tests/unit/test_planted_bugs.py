import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent


def test_every_planted_bug_still_fits_the_source() -> None:
    # The script runs in its own CI job; this catches a stale bug in the normal run.
    spec = importlib.util.spec_from_file_location(
        "planted_bugs", ROOT / "scripts" / "planted_bugs.py"
    )
    assert spec is not None and spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    for bug in script.BUGS:
        text = (ROOT / "src" / "flipline" / bug.file).read_text(encoding="utf-8")
        assert text.count(bug.before) == 1, bug.name
