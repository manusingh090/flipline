"""A verdict as text (SPEC.md 6.2) or as JSON keys (SPEC.md 6.4)."""

from flipline.types import Verdict, Witness
from flipline.witness import assignments, outcome_text, replay_command


def verdict_lines(verdict: Verdict, old: str, new: str) -> list[str]:
    """Return the lines that show a verdict for the pair `old`, `new`."""
    if verdict.reason is not None:
        return [f"{verdict.kind}: {verdict.reason}"]
    head: str = verdict.kind
    if verdict.witness is not None:
        head += f" ({verdict.witness.label})"
    for note in verdict.notes:
        if note.startswith("only "):
            head += f", {note}"
    lines = [head]
    if verdict.kind == "SAME":
        lines.append(f"  checked {verdict.cases_checked} cases")
    for number, witness in enumerate(verdict.witnesses, start=1):
        if number > 1:
            lines.append(f"  witness {number} ({witness.label})")
        lines += [
            f"  {assignments(witness.values) or '(no variables)'}",
            f"  old: {outcome_text(witness.old)}",
            f"  new: {outcome_text(witness.new)}",
        ]
        if verdict.kind == "DIFFERENT":
            lines.append(f"  replay: {replay_command(old, new, witness.values)}")
    lines += [f"  note: {n}" for n in verdict.notes if not n.startswith("only ")]
    lines += [f"  {assumption}" for assumption in verdict.assumptions]
    return lines


def verdict_json(verdict: Verdict, old: str, new: str) -> dict[str, object]:
    """Return the keys of SPEC.md 6.4, in their fixed order."""
    shown = [_witness_json(verdict, witness, old, new) for witness in verdict.witnesses]
    first: dict[str, object] = shown[0] if shown else {}
    return {
        "verdict": verdict.kind,
        "label": first.get("label"),
        "witness": first.get("witness"),
        "old": first.get("old"),
        "new": first.get("new"),
        "assumptions": list(verdict.assumptions),
        "reason": verdict.reason,
        "replay": first.get("replay"),
        "cases_checked": verdict.cases_checked,
        "notes": list(verdict.notes),
        "witnesses": shown,
    }


def _witness_json(
    verdict: Verdict, witness: Witness, old: str, new: str
) -> dict[str, object]:
    replay = None
    if verdict.kind == "DIFFERENT":
        replay = replay_command(old, new, witness.values)
    return {
        "label": witness.label,
        "witness": {name: value.replay for name, value in witness.values.items()},
        "old": outcome_text(witness.old),
        "new": outcome_text(witness.new),
        "replay": replay,
    }
