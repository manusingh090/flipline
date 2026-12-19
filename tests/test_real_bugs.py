"""Conditions as they appear in ordinary applications, with several variables each.

They are modelled on typical code, not copied from a named project; the real Celery
and Django changes are tested in `tests/git/` and `tests/test_matrix.py`. The expected
answers were worked out from `SPEC.md` and Python's rules, and every shown input is
run again in plain Python.
"""

import pytest

from flipline.compare import check
from flipline.verify import verify
from flipline.witness import assignments, outcome_text

MISTAKES = [
    # `and` binds tighter than `or`: a suspended admin gets in after the change.
    pytest.param(
        "(user.is_admin or user.is_owner) and not user.suspended",
        "user.is_admin or user.is_owner and not user.suspended",
        "boundary",
        "user=N(is_admin=True, is_owner=False, suspended=True)",
        ("False", "True"),
        id="access-guard-loses-its-brackets",
    ),
    # A cart of exactly 100 no longer gets the discount.
    pytest.param(
        'total >= 100 and tier in ("gold", "silver") and not coupon_used',
        'total > 100 and tier in ("gold", "silver") and not coupon_used',
        "boundary",
        'total=100, tier="gold", coupon_used=False',
        ("True", "False"),
        id="discount-limit",
    ),
    # The last of five attempts is lost, for every status that may be retried.
    pytest.param(
        "attempt <= 5 and status in (429, 502, 503) and not cancelled",
        "attempt < 5 and status in (429, 502, 503) and not cancelled",
        "boundary",
        "attempt=5, status=429, cancelled=False",
        ("True", "False"),
        id="retry-off-by-one",
    ),
    # A status that used to be retried no longer is.
    pytest.param(
        "attempt < 5 and status in (429, 502, 503) and not cancelled",
        "attempt < 5 and status in (429, 503) and not cancelled",
        "membership",
        None,
        ("True", "False"),
        id="retry-status-forgotten",
    ),
    # Without brackets, a ping passes even without a signature.
    pytest.param(
        'signed and (event == "push" or event == "ping") and repo_active',
        'signed and event == "push" or event == "ping" and repo_active',
        "boundary",
        'signed=False, event="ping", repo_active=True',
        ("False", "True"),
        id="webhook-loses-its-brackets",
    ),
    # A missing user crashes, because the guard now runs after the use.
    pytest.param(
        "user is not None and user.age >= 18 and not user.banned",
        "user.age >= 18 and not user.banned and user is not None",
        "crash",
        "user=None",
        ("False", "ERROR(AttributeError)"),
        id="guard-after-use",
    ),
    # `data["total"]` is read even when there are no items, so it can be missing.
    pytest.param(
        'data["items"] and data["total"] > 0 and not dry_run',
        'data["total"] > 0 and data["items"] and not dry_run',
        None,
        None,
        None,
        id="payload-keys-swapped",
    ),
    # An explicit limit of 0 now counts as "no limit given".
    pytest.param(
        "limit is None and not unlimited and page > 1",
        "not limit and not unlimited and page > 1",
        None,
        None,
        ("False", "True"),
        id="none-check-becomes-truth-check",
    ),
]


@pytest.mark.parametrize(("old", "new", "label", "shown", "outcomes"), MISTAKES)
def test_a_realistic_mistake_is_found(
    old: str,
    new: str,
    label: str | None,
    shown: str | None,
    outcomes: tuple[str, str] | None,
) -> None:
    """None means that the point of the case is the answer, not that detail."""
    verdict = check(old, new)
    assert verdict.kind == "DIFFERENT"
    assert verdict.witness is not None
    assert all(result.ok for result in verify(verdict, old, new))
    witness = verdict.witness
    if label is not None:
        assert witness.label == label
    if shown is not None:
        assert assignments(witness.values) == shown
    if outcomes is not None:
        assert (outcome_text(witness.old), outcome_text(witness.new)) == outcomes


@pytest.mark.parametrize(
    ("old", "new"),
    [
        pytest.param(
            "not (user.is_admin or user.is_owner) or user.suspended",
            "(not user.is_admin and not user.is_owner) or user.suspended",
            id="guard-rewritten",
        ),
        pytest.param(
            'status == "failed" or status == "expired" or status == "cancelled"',
            'status in ("failed", "expired", "cancelled")',
            id="chain-of-equals-becomes-in",
        ),
        pytest.param(
            "page is not None and 1 <= page <= 100 and not archived",
            "page is not None and page >= 1 and page <= 100 and not archived",
            id="chained-comparison-split",
        ),
    ],
)
def test_a_safe_rewrite_is_the_same(old: str, new: str) -> None:
    verdict = check(old, new)
    assert (verdict.kind, verdict.assumptions) == ("SAME", ())
