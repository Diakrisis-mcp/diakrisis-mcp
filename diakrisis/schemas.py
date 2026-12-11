"""Wire schemas for the Diakrisis gateway.

The Intent Gateway is a *turnstile*: agents must shape their message into this
envelope before it is allowed to travel. Everything is strict, because the
whole point is to make sloppy output fail loudly at the sender instead of
quietly at the receiver.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

__all__ = [
    "Action",
    "ArtifactKind",
    "ArtifactReceipt",
    "ConflictRecord",
    "DeliveryBatch",
    "DigestEntry",
    "IntentEnvelope",
    "IntentPayload",
    "Signal",
    "SignalReceipt",
    "Tier",
    "Urgency",
    "Verdict",
]


class Action(str, Enum):
    """What the recipient is expected to *do*. Not a description of the message."""

    APPROVE = "approve"
    REVIEW = "review"
    DECIDE = "decide"
    SCHEDULE = "schedule"
    DEPLOY = "deploy"
    FIX = "fix"
    REPLY = "reply"
    ESCALATE = "escalate"
    CONFIRM = "confirm"
    READ = "read"
    NONE = "none"


class Urgency(str, Enum):
    BLOCKING = "blocking"  # someone is stuck right now
    HIGH = "high"
    NORMAL = "normal"
    LOW = "low"
    FYI = "fyi"  # explicitly no action wanted


class Tier(str, Enum):
    """Trust tier of the sending agent. External agents are guests in the house."""

    INTERNAL = "internal"
    CONTRACTOR = "contractor"
    EXTERNAL = "external"
    UNTRUSTED = "untrusted"


class ArtifactKind(str, Enum):
    DRAFT = "draft"
    DASHBOARD = "dashboard"
    MOCKUP = "mockup"
    CODE = "code"
    DOC = "doc"
    DATA = "data"
    OTHER = "other"


class IntentPayload(BaseModel):
    """The strict inner object. This is the contract printed on the turnstile."""

    model_config = {"extra": "forbid"}

    goal: str = Field(
        min_length=8,
        max_length=600,
        description="One imperative sentence: what must become true. No preamble. Capped to 200 on egress.",
    )
    summary: str = Field(
        min_length=8,
        max_length=1200,
        description=(
            "At most two lines of hard fact, 240 chars on egress. Overlong "
            "summaries are condensed and flagged, not rejected — the firewall "
            "compresses, it does not argue about length."
        ),
    )
    expected_action: Action = Field(
        description="The single action you want the recipient to take."
    )
    urgency: Urgency = Field(default=Urgency.NORMAL)
    deadline: datetime | None = Field(
        default=None, description="ISO-8601. Omit if it is not real."
    )
    artifacts: list[str] = Field(
        default_factory=list,
        max_length=8,
        description="Artifact ids produced alongside this signal (quarantined on arrival).",
    )
    touches: list[ResourceTouch] = Field(
        default_factory=list,
        max_length=8,
        description="Shared resources this signal would mutate, for conflict arbitration.",
    )
    refs: list[str] = Field(default_factory=list, max_length=12)

    @field_validator("goal", "summary")
    @classmethod
    def _no_newline_walls(cls, v: str) -> str:
        lines = [ln for ln in v.splitlines() if ln.strip()]
        if len(lines) > 2:
            raise ValueError(
                f"summary/goal must be at most 2 lines, got {len(lines)}; "
                "collapse it to facts"
            )
        return v.strip()

    @field_validator("goal")
    @classmethod
    def _goal_is_a_sentence(cls, v: str) -> str:
        if v.strip().endswith("?") and len(v) > 120:
            raise ValueError("goal must be a statement of the desired end state")
        return v

    @model_validator(mode="after")
    def _fyi_means_no_action(self) -> IntentPayload:
        if self.urgency is Urgency.FYI and self.expected_action not in (
            Action.NONE,
            Action.READ,
        ):
            raise ValueError(
                "urgency=fyi but expected_action demands work: pick one. "
                "FYI signals may not summon a human."
            )
        if self.urgency is Urgency.BLOCKING and self.expected_action in (
            Action.NONE,
            Action.READ,
        ):
            raise ValueError(
                "urgency=blocking requires an action (approve/decide/fix/...). "
                "Nothing is blocking if nobody must do anything."
            )
        return self


class ResourceTouch(BaseModel):
    """A declared mutation of a shared resource.

    `resource` is a stable key like `calendar:team-standup` or `doc:plan.md`.
    `op` is a free-ish verb; the arbiter compares (resource, op) pairs.
    """

    model_config = {"extra": "forbid"}

    resource: str = Field(min_length=3, max_length=120, pattern=r"^[a-zA-Z0-9_:./-]+$")
    op: Literal[
        "create", "update", "delete", "reschedule", "cancel", "approve", "reject", "merge"
    ] = "update"
    value: str | None = Field(
        default=None,
        max_length=120,
        description="New value, e.g. the proposed new time. Used to detect contradictions.",
    )


class IntentEnvelope(BaseModel):
    """What an agent actually sends to `diakrisis.submit_signal`."""

    model_config = {"extra": "forbid"}

    sender: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]*$")
    recipient: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9._-]*$")
    intent: IntentPayload
    channel: Literal["slack", "email", "ticket", "mcp", "sms"] = "mcp"
    client_trace: str | None = Field(
        default=None,
        max_length=120,
        description="Optional idempotency key from the sending agent's runtime.",
    )


class Verdict(str, Enum):
    DELIVERED = "delivered"
    QUEUED = "queued"  # quiet hours / digest batching
    MERGED = "merged"  # duplicate of an existing signal
    HELD = "held"  # low importance, below threshold
    BLOCKED = "blocked"  # conflict / permission / version clutter
    REJECTED = "rejected"  # malformed or too fluffy; sender must resubmit


class SignalReceipt(BaseModel):
    """What the gateway hands back to the sending agent."""

    verdict: Verdict
    signal_id: str | None = None
    reason: str = ""
    importance: float = 0.0
    fluff_score: float = 0.0
    chars: int = 0
    suggested: str | None = None
    retry_hint: str | None = None
    merged_into: str | None = None
    conflicts: list[str] = Field(default_factory=list)
    duplicate_of: list[str] = Field(default_factory=list)
    delivery_eta: str | None = None
    # Which of the nine gates produced this verdict. The dashboard needs it to
    # show "where the turnstile stopped things" without re-deriving policy.
    stage: str | None = None
    # True when the char cap had to shorten the payload (that gate compresses
    # rather than halts, so it is counted separately from the others).
    truncated: bool = False


class Signal(BaseModel):
    """A stored, accepted signal."""

    id: str
    created_at: datetime
    sender: str
    recipient: str
    goal: str
    summary: str
    expected_action: Action
    urgency: Urgency
    importance: float
    fluff_score: float
    chars: int
    channel: str
    status: Verdict
    cluster_id: str | None = None
    artifacts: list[str] = Field(default_factory=list)
    touches: list[dict] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class ArtifactReceipt(BaseModel):
    artifact_id: str
    name: str
    kind: ArtifactKind
    quarantined: bool
    sha256: str
    path: str
    stub: str  # the only thing allowed to reach a shared channel
    blocked: bool = False
    reason: str = ""
    version_clutter: bool = False


class ConflictRecord(BaseModel):
    id: str
    resource: str
    op: str
    proposed_value: str | None = None
    existing_signal: str
    challenger_signal: str
    existing_agent: str
    challenger_agent: str
    resolved: bool = False
    resolution: str = "blocked_pending_arbitration"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class DigestEntry(BaseModel):
    signal_id: str
    sender: str
    goal: str
    summary: str
    expected_action: Action
    urgency: Urgency
    importance: float
    duplicate_count: int = 1
    artifacts: list[str] = Field(default_factory=list)
    held_by: str | None = None  # "quiet_hours" | "threshold" | None


class DeliveryBatch(BaseModel):
    batch_id: str
    recipient: str
    queued_at: datetime
    due_at: datetime
    delivered: bool = False
    entries: list[DigestEntry] = Field(default_factory=list)
    suppressed: list[DigestEntry] = Field(default_factory=list)


IntentPayload.model_rebuild()
