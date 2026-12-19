"""Pack Flipline's source for the browser playground in docs/.

Usage: python3 scripts/build_playground.py [--check]

Writes docs/flipline_bundle.json, a map from each file under src/ to its text, which
docs/worker.js unpacks in the browser. Run it after every change in src/. With
`--check` nothing is written; the exit code is 1 if the bundle is out of date.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "src"
BUNDLE = ROOT / "docs" / "flipline_bundle.json"


def bundle() -> str:
    """Return the bundle as JSON, the same on every machine."""
    files = {
        path.relative_to(SOURCE).as_posix(): path.read_text(encoding="utf-8")
        for path in (SOURCE / "flipline").rglob("*.py")
    }
    return json.dumps(files, indent=1, sort_keys=True) + "\n"


def main(arguments: list[str]) -> int:
    if arguments not in ([], ["--check"]):
        print("usage: python3 scripts/build_playground.py [--check]", file=sys.stderr)
        return 2
    wanted = bundle()
    if arguments:
        current = BUNDLE.exists() and BUNDLE.read_text(encoding="utf-8") == wanted
        print(f"{BUNDLE.name} is {'up to date' if current else 'out of date'}")
        return 0 if current else 1
    BUNDLE.write_text(wanted, encoding="utf-8", newline="\n")
    print(f"wrote {len(json.loads(wanted))} files to {BUNDLE.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
