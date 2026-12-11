"""Importance scoring and the quiet-hours clock.

Importance decides whether a signal is allowed to cause a notification at all.
The quiet-hours clock decides whether "now" is a legitimate time to spend a
human's attention. Both are deliberately boring, inspectable arithmetic: an
agent must be able to predict whether it will get through, or it will just
retry with more words.
"""

from __future__ import annotations

import zoneinfo
from datetime import UTC, datetime, time, timedelta, timezone

from .schemas import Action, Tier, Urgency

__all__ = [
    "ACTION_WEIGHT",
    "CHARS_PER_WORD",
    "PER_MESSAGE_SECONDS",
    "READING_WPM",
    "IMPORTANT_FLOOR",
    "TIER_PENALTY",
    "URGENCY_WEIGHT",
    "importance_score",
    "in_quiet_hours",
    "next_allowed_time",
    "parse_hhmm",
    "resolve_tz",
]

URGENCY_WEIGHT: dict[Urgency, float] = {
    Urgency.BLOCKING: 100.0,
    Urgency.HIGH: 78.0,
    Urgency.NORMAL: 50.0,
    Urgency.LOW: 28.0,
    Urgency.FYI: 12.0,
}

# How much *someone else's work* an action implies. An FYI costs nothing.
ACTION_WEIGHT: dict[Action, float] = {
    Action.APPROVE: 90.0,
    Action.DECIDE: 88.0,
    Action.DEPLOY: 86.0,
    Action.FIX: 80.0,
    Action.SCHEDULE: 72.0,
    Action.ESCALATE: 85.0,
    Action.REVIEW: 68.0,
    Action.CONFIRM: 62.0,
    Action.REPLY: 55.0,
    Action.READ: 26.0,
    Action.NONE: 8.0,
}

# Third-party agents do not get to shout as loudly as your own teammates.
# --- The economics of attention -------------------------------------------
# One suppressed message costs a human roughly this long to open, orient and
# dismiss. It is a coarse constant, but it is the only defensible anchor for
# "time reclaimed" and naming it keeps the dashboard honest.
PER_MESSAGE_SECONDS = 45
# Average adult reading speed for business prose, and the chars-per-word
# constant that turns our character counts into reading time.
READING_WPM = 200
CHARS_PER_WORD = 5.5

# A signal that legitimately crossed the interrupt bar is at least this
# important by construction; the floor keeps stored scores self-consistent.
IMPORTANT_FLOOR = 70.0

TIER_PENALTY: dict[Tier, float] = {
    Tier.INTERNAL: 0.0,
    Tier.CONTRACTOR: -6.0,
    Tier.EXTERNAL: -18.0,
    Tier.UNTRUSTED: -35.0,
}


def importance_score(
    *,
    urgency: Urgency,
    action: Action,
    tier: Tier,
    fluff_score: float,
    artifacts: int = 0,
    dedup_cluster_size: int = 1,
    has_deadline_hours: float | None = None,
    interrupt: bool = False,
) -> float:
    """Blend the dimensions into a single 0-100 "should a human see this" number.

    Design notes:
    * urgency and action dominate (0.55 / 0.30); fluff only modulates.
    * a deadline inside 24h adds a real boost — time pressure is importance.
    * duplicate weight *decreases* with cluster size: the tenth agent reporting
      the same outage is not ten times as urgent.
    * fluff multiplies rather than subtracts, so a perfectly-formed 12% fluff
      message is not punished for being terse.
    * `interrupt` is a floor for the current clock state: if the recipient is
      awake and this is above the interrupt threshold, the *reason we are
      notifying now* is relevance, not pressure. Without this floor, every
      daytime message would be mislabelled as "batched", which makes the
      dashboard lie about why the gateway did what it did.
    """
    base = 0.55 * URGENCY_WEIGHT[urgency] + 0.30 * ACTION_WEIGHT[action]
    base += TIER_PENALTY[tier]

    if has_deadline_hours is not None:
        if has_deadline_hours <= 0:
            base += 12.0  # already late
        elif has_deadline_hours <= 8:
            base += 11.0
        elif has_deadline_hours <= 24:
            base += 7.0
        elif has_deadline_hours <= 72:
            base += 2.0

    # Artifacts are *evidence*, worth a nudge, never worth a notification.
    base += min(4.0, artifacts * 1.0)

    if dedup_cluster_size > 1:
        # log damping: 2 dupes -> ~+3, 10 dupes -> ~+6
        import math

        base += 4.0 + 2.0 * math.log(dedup_cluster_size)

    # fluff is a multiplier on credibility, 0.55x .. 1.05x
    credibility = 0.55 + 0.5 * max(0.0, min(1.0, fluff_score / 100.0))
    score = base * credibility
    if interrupt:
        score = max(score, IMPORTANT_FLOOR)
    return round(max(0.0, min(100.0, score)), 2)


# --------------------------------------------------------------- clockwork

def parse_hhmm(value: str) -> time:
    hh, mm = value.split(":")
    h, m = int(hh), int(mm)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError(f"bad time of day: {value!r}")
    return time(hour=h, minute=m)


def resolve_tz(name: str | None) -> zoneinfo.ZoneInfo | timezone:
    if not name:
        return UTC
    try:
        return zoneinfo.ZoneInfo(name)
    except Exception:
        return UTC


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def in_quiet_hours(
    now: datetime,
    tz_name: str | None,
    start: str = "22:00",
    end: str = "09:00",
) -> bool:
    """True if `now` (any tz) falls inside the recipient-local quiet window.

    Handles the wrap-around case (22:00 -> 09:00 crosses midnight) and
    start == end (treated as "no quiet hours").
    """
    tz = resolve_tz(tz_name)
    local = now.astimezone(tz)
    s, e = _minutes(parse_hhmm(start)), _minutes(parse_hhmm(end))
    cur = _minutes(local.time())
    if s == e:
        return False
    if s < e:
        return s <= cur < e
    return cur >= s or cur < e


def next_allowed_time(
    now: datetime,
    tz_name: str | None,
    start: str = "22:00",
    end: str = "09:00",
) -> datetime:
    """When may this recipient next be pinged? Returns an aware UTC datetime."""
    tz = resolve_tz(tz_name)
    if not in_quiet_hours(now, tz_name, start, end):
        return now.astimezone(UTC)
    local = now.astimezone(tz)
    e = parse_hhmm(end)
    candidate = local.replace(hour=e.hour, minute=e.minute, second=0, microsecond=0)
    if candidate <= local:
        candidate += timedelta(days=1)
    return candidate.astimezone(UTC)
