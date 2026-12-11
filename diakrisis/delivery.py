"""Batching, quiet hours and digest assembly.

The gateway does not deliver messages; it delivers *batches*. Anything that is
not urgent enough to interrupt a human is parked and folded into the next
scheduled digest. Quiet hours are the hard floor: even a high-importance ping
becomes part of the 09:00 digest if the recipient is asleep.

A digest entry is not the original prose. It is `goal` + `summary`, both of
which are already char-capped and fluff-scored by the time they get here.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from .scoring import in_quiet_hours, next_allowed_time, resolve_tz

__all__ = [
    "BREAK_GLASS",
    "recipient_policy",
    "should_interrupt",
    "queue_delay",
    "build_digest",
    "format_digest_markdown",
    "format_digest_json",
    "IMPORTANT",
]

# Anything at or above this importance may interrupt, unless in quiet hours.
IMPORTANT = 70.0
# The bar to break through quiet hours entirely: blocking + this important.
BREAK_GLASS = 80.0


def recipient_policy(config: dict, recipient: str) -> dict:
    """Resolve per-recipient delivery settings with global fallbacks."""
    rec = (config.get("recipients") or {}).get(recipient, {})
    return {
        "timezone": rec.get("timezone", config.get("default_timezone", "UTC")),
        "quiet_start": rec.get("quiet_start", config["quiet_hours"]["start"]),
        "quiet_end": rec.get("quiet_end", config["quiet_hours"]["end"]),
        "digest_interval_hours": rec.get(
            "digest_interval_hours", config.get("digest_interval_hours", 4)
        ),
    }


def should_interrupt(
    *,
    importance: float,
    urgency: str,
    now: datetime,
    policy: dict,
) -> tuple[bool, str]:
    """May this signal leave *right now*?

    Ordering matters. Quiet hours are a *default silence*, not an absolute one:
    a genuinely blocking, genuinely important signal still breaks through,
    because a firewall that swallows a production outage at 3 AM is worse than
    no firewall. The bar for breaking through is deliberately high — blocking
    urgency *and* real importance — so "we're blocked!!" cannot be a cheat code.
    """
    if urgency == "blocking" and importance >= BREAK_GLASS:
        return True, "blocking_break_glass"
    if in_quiet_hours(
        now, policy["timezone"], policy["quiet_start"], policy["quiet_end"]
    ):
        return False, "quiet_hours"
    if urgency == "blocking" and importance >= 55.0:
        return True, "blocking"
    if importance >= IMPORTANT:
        return True, "above_interrupt_threshold"
    return False, "batched"


def queue_delay(now: datetime, policy: dict) -> datetime:
    """When the next digest for this recipient is due."""
    allowed = next_allowed_time(
        now, policy["timezone"], policy["quiet_start"], policy["quiet_end"]
    )
    if allowed > now:
        return allowed.replace(second=0, microsecond=0)
    interval = max(1, int(policy.get("digest_interval_hours") or 4))
    # Align to the interval grid in local time so digests land predictably.
    tz = resolve_tz(policy["timezone"])
    local = now.astimezone(tz)
    next_slot = (local.hour // interval + 1) * interval
    due = local.replace(minute=0, second=0, microsecond=0) + timedelta(
        hours=next_slot - local.hour
    )
    return due.astimezone(UTC)


def build_digest(
    *,
    recipient: str,
    signals: list[dict],
    policy: dict,
    now: datetime,
    importance_threshold: float,
) -> dict:
    """Fold a pile of accepted signals into one batch.

    Dedup already merged copycat signals upstream, but the digest re-collapses
    by (goal-signature, action) because cluster representatives can still drift.
    """
    entries: list[dict] = []
    suppressed: list[dict] = []
    buckets: dict[str, dict] = {}

    for sig in signals:
        if sig.get("status") not in ("queued", "held", "delivered", "merged"):
            continue
        key = f"{sig.get('cluster_id') or sig['id']}|{sig.get('expected_action')}"
        if key in buckets:
            buckets[key]["duplicate_count"] += 1
            buckets[key]["importance"] = max(
                buckets[key]["importance"], sig.get("importance", 0.0)
            )
            if sig.get("artifacts"):
                buckets[key]["artifacts"].extend(sig["artifacts"][:2])
            continue
        entry = {
            "signal_id": sig["id"],
            "sender": sig["sender"],
            "goal": sig.get("goal", ""),
            "summary": sig.get("summary", ""),
            "expected_action": sig.get("expected_action", "read"),
            "urgency": sig.get("urgency", "normal"),
            "importance": sig.get("importance", 0.0),
            "duplicate_count": 1,
            "artifacts": list(sig.get("artifacts") or []),
            "held_by": None,
        }
        if sig.get("status") == "held" or entry["importance"] < importance_threshold:
            entry["held_by"] = "threshold"
        buckets[key] = entry

    # sort by importance, blocking first
    ranked = sorted(
        buckets.values(),
        key=lambda e: (e["urgency"] != "blocking", -e["importance"]),
    )
    for e in ranked:
        (suppressed if e["held_by"] else entries).append(e)

    queued_at = now
    due = queue_delay(now, policy)
    return {
        "recipient": recipient,
        "queued_at": queued_at.isoformat(),
        "due_at": due.isoformat(),
        "delivered": False,
        "entries": entries,
        "suppressed": suppressed,
    }


def _line(e: dict) -> str:
    dup = f" (+{e['duplicate_count'] - 1} dup)" if e["duplicate_count"] > 1 else ""
    art = f" [{len(e['artifacts'])} artifact(s) quarantined]" if e["artifacts"] else ""
    flag = "" if e["urgency"] != "blocking" else " **BLOCKING**"
    return (
        f"- **{e['goal']}**{flag}\n"
        f"  {e['summary']}{dup}{art}\n"
        f"  _action: {e['expected_action']} \u00b7 from @{e['sender']} "
        f"\u00b7 importance {e['importance']:.0f}_"
    )


def format_digest_markdown(batch: dict) -> str:
    n = len(batch["entries"])
    suppressed = batch.get("suppressed") or []
    sup = len(suppressed)
    head = (
        f"# Diakrisis digest \u2014 @{batch['recipient']}\n"
        f"{n} signal(s) cleared the threshold"
        + (f", {sup} suppressed as low-importance" if sup else "")
        + f". Window closed {batch['due_at']}.\n"
    )
    body = "\n".join(_line(e) for e in batch["entries"]) or "_Nothing needed you._"
    tail = ""
    if sup:
        tail = (
            "\n\n---\n**Suppressed (importance below threshold):** "
            + ", ".join(f"@{e['sender']}: {e['goal'][:60]}" for e in suppressed)
        )
    return f"{head}\n{body}{tail}\n"


def format_digest_json(batch: dict) -> dict:
    return {
        "recipient": batch["recipient"],
        "signal_count": len(batch["entries"]),
        "suppressed_count": len(batch.get("suppressed") or []),
        "entries": [
            {
                "signal_id": e["signal_id"],
                "goal": e["goal"],
                "summary": e["summary"],
                "action": e["expected_action"],
                "urgency": e["urgency"],
                "importance": e["importance"],
                "duplicates": e["duplicate_count"],
                "artifacts": e["artifacts"],
            }
            for e in batch["entries"]
        ],
    }
