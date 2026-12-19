"""A verdict as text (SPEC.md 6.2) or as JSON keys (SPEC.md 6.4)."""

from collections.abc import Sequence

from flipline.verdicts import Verdict, Witness
from flipline.verify import Verification
from flipline.witness import outcome_text, replay_command, shown_assignments


def verdict_lines(
    verdict: Verdict,
    old: str,
    new: str,
    checks: Sequence[Verification] | None = None,
) -> list[str]:
    """Return the lines that show a verdict for the pair `old`, `new`.

    `checks` holds one result of `--verify` per witness, or is `None` without it.
    """
    no_replay = f"  verified: nothing to run, {verdict.kind} has no replay"
    if verdict.reason is not None:
        head = f"{verdict.kind}: {verdict.reason}"
        return [head] if checks is None else [head, no_replay]
    lines = [_head(verdict)]
    if verdict.kind == "SAME":
        if verdict.cases_checked is None:
            lines.append("  same condition on both sides")
        else:
            cases = "case" if verdict.cases_checked == 1 else "cases"
            lines.append(f"  checked {verdict.cases_checked} {cases}")
    for number, witness in enumerate(verdict.witnesses, start=1):
        check = checks[number - 1] if checks else None
        lines += _witness_lines(verdict, number, witness, old, new, check)
    lines += [f"  note: {n}" for n in verdict.notes if not n.startswith("only ")]
    lines += [f"  {assumption}" for assumption in verdict.assumptions]
    if checks is not None and not checks:
        lines.append(no_replay)
    return lines


def _head(verdict: Verdict) -> str:
    head: str = verdict.kind
    if verdict.witness is not None:
        head += f" ({verdict.witness.label})"
    # An `only if` note speaks about every disagreeing case, so it belongs to the
    # verdict, not to one witness (SPEC.md 5.5).
    only = [note for note in verdict.notes if note.startswith("only ")]
    return ", ".join([head, *only])


def _witness_lines(
    verdict: Verdict,
    number: int,
    witness: Witness,
    old: str,
    new: str,
    check: Verification | None,
) -> list[str]:
    lines = [] if number == 1 else [f"  witness {number} ({witness.label})"]
    lines += [
        f"  {shown_assignments(witness.values) or '(no variables)'}",
        f"  old: {outcome_text(witness.old)}",
        f"  new: {outcome_text(witness.new)}",
    ]
    # A MAYBE depends on answers of calls that a replay can't run (SPEC.md 5.4).
    if verdict.kind == "DIFFERENT":
        lines.append(f"  replay: {replay_command(old, new, witness.values)}")
    if check is not None:
        lines.append(_verified_line(check))
    return lines


def _verified_line(check: Verification) -> str:
    if check.ok:
        return f"  verified: OK, {check.detail}"
    return f"  verified: FAILED, {check.detail}"


def verdict_json(
    verdict: Verdict,
    old: str,
    new: str,
    checks: Sequence[Verification] | None = None,
) -> dict[str, object]:
    """Return the keys of SPEC.md 6.4, in their fixed order.

    With `--verify`, `verified` and `verify_detail` follow the others.
    """
    shown = [_witness_json(verdict, witness, old, new) for witness in verdict.witnesses]
    if checks is not None:
        for number, keys in enumerate(shown):
            keys |= verified_json(checks[number] if checks else None)
    first: dict[str, object] = shown[0] if shown else {}
    top: dict[str, object] = {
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
    if checks is not None:
        top |= verified_json(checks[0] if checks else None)
    return top


def verified_json(check: Verification | None) -> dict[str, object]:
    """Return the keys `--verify` adds; null where there was no replay to run."""
    if check is None:
        return {"verified": None, "verify_detail": None}
    return {"verified": check.ok, "verify_detail": check.detail}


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
