"""What the playground page asks of Flipline. Runs inside the browser."""

import json

from flipline.compare import check
from flipline.emit import regression_tests
from flipline.errors import InputError
from flipline.report import verdict_json, verdict_lines
from flipline.witness import replay_program


def answer(old: str, new: str, budget: int) -> str:
    """Return everything the page shows for one pair, as JSON."""
    try:
        verdict = check(old, new, budget)
    except InputError as error:
        return json.dumps({"error": str(error)})
    shown = verdict_json(verdict, old, new)
    shown["text"] = "\n".join(verdict_lines(verdict, old, new))
    if verdict.kind == "DIFFERENT" and verdict.witness is not None:
        shown["program"] = replay_program(old, new, verdict.witness.values)
        shown["test"] = regression_tests(old, new, verdict.witnesses)
    return json.dumps(shown)
