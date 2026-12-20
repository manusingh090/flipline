"""The README's chart of real answers shows the numbers measured in docs/TESTS.md."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHART = ROOT / "docs" / "images" / "real-commits.svg"
SVG = "{http://www.w3.org/2000/svg}"
ANSWERS = {"SAME", "DIFFERENT", "MAYBE", "UNKNOWN", "UNSUPPORTED"}
# The changed conditions that `diff` compared in 4,000 real commits.
COMPARED = 908


def counts(text: str) -> dict[str, int]:
    """Each answer and its number, from text such as `MAYBE 636, DIFFERENT 212`."""
    pairs = re.findall(r"\b([A-Z]+) (\d+)\b", text)
    found = {name: int(number) for name, number in pairs}
    assert len(found) == len(pairs), f"an answer appears twice in {text!r}"
    assert set(found) == ANSWERS, text
    return found


def total_row() -> dict[str, int]:
    """The Total row of the table in docs/TESTS.md, by the answer of each column."""
    header: list[str] | None = None
    for line in (ROOT / "docs" / "TESTS.md").read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            header = None
            continue
        cells = [
            cell.strip().strip("`*") for cell in line.strip().strip("|").split("|")
        ]
        if ANSWERS <= set(cells):
            header = cells
        elif header is not None and cells[0] == "Total":
            together = zip(header, cells, strict=True)
            return {name: int(cell) for name, cell in together if name in ANSWERS}
    raise AssertionError("docs/TESTS.md has no Total row under the answers")


def described(root: ET.Element) -> dict[str, int]:
    desc = root.find(f"{SVG}desc")
    assert desc is not None
    assert desc.text is not None
    return counts(desc.text)


def test_the_chart_description_is_the_total_row() -> None:
    shown = described(ET.parse(CHART).getroot())
    assert shown == total_row()
    assert sum(shown.values()) == COMPARED


def test_each_bar_of_the_chart_is_labelled_with_its_number() -> None:
    root = ET.parse(CHART).getroot()
    texts = ["".join(text.itertext()) for text in root.iter(f"{SVG}text")]
    # Each answer's name is followed by the text that starts with its number.
    beside = {
        name: int(texts[index + 1].split()[0])
        for index, name in enumerate(texts)
        if name in ANSWERS
    }
    assert beside == described(root)
    title = root.find(f"{SVG}title")
    assert title is not None
    assert re.search(rf"\b{COMPARED}\b", title.text or "")


def test_the_readme_describes_the_chart_with_the_same_numbers() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    (alt,) = re.findall(r"!\[([^\]]*)\]\(docs/images/real-commits\.svg\)", readme)
    compared, _, answers = alt.partition(":")
    assert re.search(rf"\b{COMPARED}\b", compared)
    assert counts(answers) == total_row()
