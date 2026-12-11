"""The conflict arbiter.

Two agents editing the same shared resource in contradictory ways is the
classic multi-agent failure: the meeting gets moved twice, the doc gets two
"final" plans, the task gets reassigned back and forth. Nobody wins; the human
just sees a mess and loses trust in both agents.

The arbiter only sees *declared* touches (`ResourceTouch`), which is exactly the
lever the gateway has: an agent that does not declare its mutation does not get
to perform it, because nothing else is allowed to mutate shared state.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from .schemas import ResourceTouch

__all__ = ["touches_conflict", "find_conflicts", "PAIRWISE_MUTEX", "TERMINAL_OPS"]

# Operations that are mutually exclusive on the same resource within the window.
# `update` vs `update` only conflicts when the proposed values differ.
PAIRWISE_MUTEX: dict[frozenset[str], bool] = {
    frozenset({"reschedule"}): True,
    frozenset({"reschedule", "cancel"}): True,
    frozenset({"cancel"}): True,
    frozenset({"delete", "update"}): True,
    frozenset({"delete"}): True,
    frozenset({"approve", "reject"}): True,
    frozenset({"update"}): True,
    frozenset({"reschedule", "update"}): True,
    frozenset({"merge", "delete"}): True,
}

TERMINAL_OPS = frozenset({"cancel", "delete", "approve", "reject"})


def _norm_value(v: str | None) -> str:
    return (v or "").strip().lower()


def touches_conflict(a: ResourceTouch, b: ResourceTouch) -> tuple[bool, str]:
    """Do two declared touches fight over the same thing?"""
    if a.resource.strip().lower() != b.resource.strip().lower():
        return False, ""

    pair = frozenset({a.op, b.op})
    if pair not in PAIRWISE_MUTEX:
        # creates never conflict with each other; reads are not modelled
        return False, ""

    if a.op == b.op == "update":
        va, vb = _norm_value(a.value), _norm_value(b.value)
        if not va or not vb or va == vb:
            # identical or unspecified updates are a merge candidate, not a conflict
            return False, ""
        return True, f"competing values for {a.resource}: {va!r} vs {vb!r}"

    if a.op == b.op == "reschedule":
        va, vb = _norm_value(a.value), _norm_value(b.value)
        if va and vb and va == vb:
            return False, ""
        return True, (
            f"double reschedule of {a.resource} to different slots: "
            f"{va or 'unspecified'!r} vs {vb or 'unspecified'!r}"
        )

    return True, f"mutually exclusive ops on {a.resource}: {a.op} vs {b.op}"


def find_conflicts(
    new_touches: Iterable[ResourceTouch],
    existing: Iterable[dict],
) -> list[dict]:
    """Compare a challenger's touches against accepted in-window signals.

    `existing` items need: id, sender, touches (list of dicts), created_at.
    Returns conflict descriptors, newest-declared resource first.
    """
    found: list[dict] = []
    existing = list(existing)
    for touch in new_touches:
        for sig in existing:
            for raw in sig.get("touches") or []:
                try:
                    other = ResourceTouch(**raw)
                except Exception:
                    continue
                hit, why = touches_conflict(touch, other)
                if hit:
                    found.append(
                        {
                            "resource": touch.resource,
                            "op": touch.op,
                            "proposed_value": touch.value,
                            "existing_op": other.op,
                            "existing_value": other.value,
                            "existing_signal": sig.get("id"),
                            "existing_agent": sig.get("sender"),
                            "reason": why,
                        }
                    )
    return found


def arbitration_order() -> str:
    """Documented tie-break rule, surfaced in the API so agents can reason."""
    return (
        "First accepted write wins for the conflict window. The challenger is "
        "blocked and a human-readable arbitration record is created; a human "
        "(or the resource owner) must resolve it. We never silently apply the "
        "second write, and we never try to guess which agent is 'more right'."
    )


def now_utc() -> datetime:
    return datetime.now(UTC)
