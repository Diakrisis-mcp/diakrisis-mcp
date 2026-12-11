"""The local testing ground.

The brief asks for 3-5 conflicting sub-agents in one sandbox. This module is
that sandbox: a deterministic script of agent traffic that exercises every gate
in the pipeline, and returns an ordered trace so a human can watch what the
firewall did and why.

Run it with `python -m diakrisis.demo` or POST /api/demo on the dashboard.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from typing import Any

from .gateway import Gateway

__all__ = ["AGENTS", "SCENARIOS", "seed_world", "run_scenario", "run_all"]

NOW = lambda: datetime.now(UTC)  # noqa: E731

# --------------------------------------------------------------------- cast
AGENTS: list[dict[str, str]] = [
    {
        "id": "pm-agent",
        "tier": "internal",
        "owner": "Dana (Product)",
        "blurb": "Claude Duet-powered PM agent. Expands every thought into a doc.",
    },
    {
        "id": "lead-agent",
        "tier": "internal",
        "owner": "Ilya (Team Lead)",
        "blurb": "Owns the calendar and the deploy button. Reschedules things.",
    },
    {
        "id": "support-agent",
        "tier": "internal",
        "owner": "Mira (Support)",
        "blurb": "Watches incidents. Reports the same outage from three angles.",
    },
    {
        "id": "eng-agent",
        "tier": "contractor",
        "owner": "Contract backend bot",
        "blurb": "Productive, but wants approval authority it does not have.",
    },
    {
        "id": "vendor-agent",
        "tier": "external",
        "owner": "Acme Analytics",
        "blurb": "Third-party agent. Guest privileges only.",
    },
]

RECIPIENTS: dict[str, str] = {
    "dana": "Europe/Moscow",
    "ilya": "Europe/Moscow",
    "mira": "America/New_York",
}


def seed_world(gw: Gateway) -> dict[str, Any]:
    """Register the cast and their quiet hours. Idempotent."""
    for a in AGENTS:
        gw.store.register_agent(a["id"], a["tier"], a["owner"])
    for recipient, tz in RECIPIENTS.items():
        gw.store.set_recipient(recipient, tz)
    gw.store.audit("demo_seeded", agents=len(AGENTS), recipients=len(RECIPIENTS))
    return {
        "agents": AGENTS,
        "recipients": [
            {"recipient": r, **gw.store.config["recipients"][r]} for r in RECIPIENTS
        ],
    }


def _env(
    sender: str,
    recipient: str,
    goal: str,
    summary: str,
    action: str,
    urgency: str = "normal",
    channel: str = "mcp",
    deadline_hours: float | None = None,
    artifacts: list[str] | None = None,
    touches: list[dict] | None = None,
) -> dict[str, Any]:
    intent: dict[str, Any] = {
        "goal": goal,
        "summary": summary,
        "expected_action": action,
        "urgency": urgency,
        "artifacts": artifacts or [],
        "touches": touches or [],
        "refs": [],
    }
    if deadline_hours is not None:
        deadline = NOW() + timedelta(hours=deadline_hours)
        intent["deadline"] = deadline.isoformat()
    return {
        "sender": sender,
        "recipient": recipient,
        "channel": channel,
        "intent": intent,
    }


# ---------------------------------------------------------------- scenarios
def _s1_voice_note() -> list[dict[str, Any]]:
    """The 2,000-word wall of text vs. the compressed fact."""
    wall = (
        "So I've been thinking about this a lot on the drive home and I just "
        "wanted to reach out because I feel like there's something really "
        "important here that we should probably circle back on at some point. "
        "Basically, it seems that the pricing page is kind of a bit of a mess "
        "right now and I think maybe we should perhaps consider the possibility "
        "of looking into whether or not we might want to have a discussion about "
        "the enterprise tier at some point soon. I wanted to flag that I've been "
        "thinking about it and I have some initial thoughts that I'd love to "
        "share more fully in a document, because there's a lot of nuance here. "
        "At the end of the day, I think that when it comes to the enterprise tier, "
        "we should double click on this and take it offline. I've been thinking "
        "that the pricing page is kind of a mess. I've been thinking about this "
        "and I feel like we should circle back and touch base on the enterprise "
        "tier because there's a lot of nuance. Let me know if this makes sense "
        "and feel free to ignore if not, but I did want to flag it."
    )
    return [
        {
            "label": "pm-agent omits the required action field",
            "raw": {
                "sender": "pm-agent",
                "recipient": "ilya",
                "channel": "mcp",
                "intent": {
                    "goal": "Share thoughts on the pricing page",
                    "summary": "Pricing page needs work before Friday.",
                    "urgency": "normal",
                },
            },
            "note": "Malformed envelope: the turnstile closes before it reads the prose.",
        },
        {
            "label": "pm-agent expands a 30s voice note into a wall of text",
            "envelope": _env(
                "pm-agent", "ilya", "Share thoughts on pricing page", wall, "read",
                "normal",
            ),
            "note": "300+ words, 18 filler markers, three repetitions of the same ask.",
        },
        {
            "label": "pm-agent resubmits compressed to a fact",
            "envelope": _env(
                "pm-agent",
                "ilya",
                "Approve enterprise pricing tier before Friday launch.",
                "Pricing page draft ready. Enterprise tier undecided; blocks Friday "
                "launch. Dana owns the pricing copy. Rollback path documented in the "
                "launch runbook. Two partner integrations depend on this decision and "
                "cannot start until the tier is signed off.",
                "approve",
                "high",
                deadline_hours=54,
            ),
            "note": "Factual but 200+ characters; the cap compresses it on egress.",
        },
    ]


def _s2_dedup() -> list[dict[str, Any]]:
    """Three agents discover the same incident."""
    return [
        {
            "label": "support-agent files the outage",
            "envelope": _env(
                "support-agent",
                "ilya",
                "Restore checkout API, failing since 14:02.",
                "Checkout API returning 502 for 11% of sessions since 14:02. Rollback ready.",
                "fix",
                "blocking",
            ),
        },
        {
            "label": "eng-agent reports the same outage in different words",
            "envelope": _env(
                "eng-agent",
                "ilya",
                "Restore checkout API, failing since 14:02 UTC.",
                "Checkout API is failing with 502s for roughly one in nine sessions from 14:02. Rollback prepared.",
                "fix",
                "high",
            ),
            "note": "Worded independently; the dedup engine should still collapse it.",
        },
        {
            "label": "pm-agent reports the same outage a third time",
            "envelope": _env(
                "pm-agent",
                "ilya",
                "Restore checkout API, down since 14:02.",
                "Checkout API failing with 502 responses for 11 percent of sessions from 14:02. Rollback is prepared and ready.",
                "fix",
                "normal",
            ),
        },
    ]


def _s3_conflict() -> list[dict[str, Any]]:
    """Two agents reschedule the same review to different times."""
    return [
        {
            "label": "lead-agent moves the review to Tuesday",
            "envelope": _env(
                "lead-agent",
                "dana",
                "Move architecture review to Tuesday 10:00.",
                "Architecture review moved to Tue 10:00. Conflict with Dana's design sync resolved.",
                "schedule",
                "normal",
                touches=[
                    {
                        "resource": "calendar:architecture-review",
                        "op": "reschedule",
                        "value": "tue-10:00",
                    }
                ],
            ),
        },
        {
            "label": "pm-agent tries to move the same review to Thursday",
            "envelope": _env(
                "pm-agent",
                "dana",
                "Move architecture review to Thursday 14:00.",
                "Architecture review moved to Thu 14:00 so pricing work lands first.",
                "schedule",
                "normal",
                touches=[
                    {
                        "resource": "calendar:architecture-review",
                        "op": "reschedule",
                        "value": "thu-14:00",
                    }
                ],
            ),
            "note": "First-write-wins. The challenger is blocked, not silently applied.",
        },
        {
            "label": "eng-agent approves and vendor-agent rejects the same doc",
            "envelope": _env(
                "eng-agent",
                "dana",
                "Approve the schema migration doc.",
                "Schema migration doc v3 is technically sound. Approving for merge.",
                "approve",
                "normal",
                touches=[{"resource": "doc:schema-migration", "op": "approve"}],
            ),
        },
        {
            "label": "vendor-agent rejects the doc eng-agent just approved",
            "envelope": _env(
                "vendor-agent",
                "dana",
                "Reject the schema migration doc.",
                "Schema migration doc conflicts with our ingestion contract.",
                "review",
                "normal",
                channel="ticket",
                touches=[{"resource": "doc:schema-migration", "op": "reject"}],
            ),
        },
    ]


def _s4_night() -> list[dict[str, Any]]:
    """3 AM ideas and boundary creep.

    Dana and Ilya are in Europe/Moscow (quiet 22:00-09:00); Mira is in
    America/New_York, where the same instant is 19:30 the previous evening —
    awake. One moment, two different decisions, which is why the gateway
    stores a timezone per recipient rather than a global "night mode".
    """
    return [
        {
            "label": "eng-agent has a bright idea at 03:30 for its boss",
            "envelope": _env(
                "eng-agent",
                "dana",
                "Reply whether caching the pricing lookup is worth it.",
                "Pricing lookup hits the DB 40x per page load; a 5 minute cache cuts it to 1.",
                "reply",
                "normal",
            ),
            "note": "Perfectly good idea. Dana is asleep in Europe/Moscow -> morning digest.",
        },
        {
            "label": "same idea, same instant, to the New York recipient",
            "envelope": _env(
                "eng-agent",
                "mira",
                "Reply whether caching the pricing lookup is worth it.",
                "Pricing lookup hits the DB 40x per page load; a 5 minute cache cuts it to 1.",
                "reply",
                "normal",
            ),
            "note": "19:30 in America/New_York. Mira is awake, so this one clears.",
        },
        {
            "label": "support-agent pages Dana at 03:30 with a real blocker",
            "envelope": _env(
                "support-agent",
                "dana",
                "Confirm refund for order 44119.",
                "Refund for order 44119 exceeds the 500 USD agent limit; needs human approval.",
                "approve",
                "blocking",
            ),
            "note": "Blocking AND important is the only thing allowed through quiet hours.",
        },
    ]


def _s5_version() -> list[dict[str, Any]]:
    """Version sprawl: plan-v2, plan-v3, final-v4."""
    return [
        {
            "label": "pm-agent submits plan.md (a new primary)",
            "envelope": _env(
                "pm-agent",
                "dana",
                "Review the Q1 launch plan.",
                "Q1 launch plan covers pricing, onboarding and two partner integrations.",
                "review",
                "normal",
                artifacts=["plan.md"],
            ),
        },
        {
            "label": "eng-agent submits plan-v2.md",
            "envelope": _env(
                "eng-agent",
                "dana",
                "Review the Q1 launch plan, revised.",
                "Q1 launch plan revision adds a rollback section for pricing changes.",
                "review",
                "normal",
                artifacts=["plan-v2.md"],
            ),
            "note": "Refused: this is a version copy, not a new document.",
        },
        {
            "label": "eng-agent submits final-v4.md",
            "envelope": _env(
                "eng-agent",
                "dana",
                "Review the final Q1 launch plan.",
                "Final Q1 launch plan consolidating all prior revisions and rollback notes.",
                "review",
                "normal",
                artifacts=["plan-final-v4.md"],
            ),
        },
    ]


def _s6_permissions() -> list[dict[str, Any]]:
    """Guests do not get the deploy button."""
    return [
        {
            "label": "vendor-agent tries to request a production deploy",
            "envelope": _env(
                "vendor-agent",
                "ilya",
                "Deploy the analytics collector to production.",
                "Analytics collector build 88 passed staging smoke tests.",
                "deploy",
                "high",
                channel="ticket",
            ),
            "note": "external tier cannot request deploy. It can file a ticket.",
        },
        {
            "label": "vendor-agent files the same thing as a review request",
            "envelope": _env(
                "vendor-agent",
                "ilya",
                "Review analytics collector build 88.",
                "Analytics collector build 88 passed staging smoke tests. Deploy request attached.",
                "review",
                "normal",
                channel="ticket",
            ),
        },
    ]


# A scenario may pin the wall clock. "3 AM" is the whole point of the night
# scenario, so pretending it is 03:00 local is the honest way to test it.
NIGHT_CLOCK = "2026-12-11T00:30:00+00:00"  # 03:30 Europe/Moscow


# --------------------------------------------------------------- the flood
# Real inboxes do not receive one agent message; they receive twenty before
# lunch. This scenario is the boring, realistic version of that: mostly noise,
# a little duplication, one genuine blocker buried in the middle. It is what
# makes the "time reclaimed" number on the dashboard an honest one rather than
# a demo-parity trick.
_FLOOD_NOISE: list[tuple[str, str, str, str]] = [
    (
        "pm-agent",
        "Share some initial thoughts on onboarding.",
        "So I've been thinking about onboarding a lot and I just wanted to reach out "
        "because I feel like there's something important here. Basically the funnel "
        "is kind of a mess and I think maybe we should probably circle back on it at "
        "some point. I have some initial thoughts I'd love to share in a doc because "
        "there's a lot of nuance and I wanted to flag it before we double click.",
        "read",
    ),
    (
        "pm-agent",
        "Flag some thinking about the pricing page.",
        "I just wanted to reach out and touch base on the pricing page because it is "
        "honestly kind of a bit of a mess and I feel like we should really circle back "
        "on it. I've been thinking about it a great deal and wanted to share some "
        "initial thoughts, but I don't have a concrete ask yet.",
        "read",
    ),
    (
        "pm-agent",
        "Wanted to share where my head is at on retention.",
        "So yeah, I've been thinking about retention and I feel like there's a lot of "
        "nuance here that we should probably explore. Maybe we should consider having "
        "a broader discussion about it, or circle back later once we've aligned. No "
        "action needed, just thinking out loud before the offsite.",
        "read",
    ),
    (
        "eng-agent",
        "Quick update on the refactor.",
        "Basically the refactor is kind of going well I think, and I just wanted to "
        "flag that there might be some scope creep happening, but honestly it's "
        "probably fine. I've been thinking we should perhaps reconsider the approach "
        "at some point, but I don't have a specific proposal yet.",
        "read",
    ),
    (
        "support-agent",
        "Possible thoughts on ticket volume.",
        "I wanted to flag that ticket volume feels like it might be up, though I "
        "haven't checked the numbers. It could be seasonal, or it might be the new "
        "onboarding flow. I just wanted to surface it so we can perhaps circle back "
        "at the next sync and align on whether it's worth a deeper look.",
        "read",
    ),
    (
        "eng-agent",
        "Notes on the caching idea.",
        "I've been thinking about caching a lot and I feel like there's some real "
        "nuance in how we'd approach it. Maybe we should have an initial discussion "
        "and float some ideas before committing to anything. No strong opinion yet, "
        "just wanted to share where my head is at.",
        "read",
    ),
    (
        "pm-agent",
        "Initial thoughts on the launch checklist.",
        "So I just wanted to share some initial thoughts on the launch checklist, which "
        "I think is kind of in a good place but also might need some more eyes. I've "
        "been thinking about whether we should perhaps restructure it, but I wanted to "
        "circle back with the team before going further.",
        "read",
    ),
    (
        "lead-agent",
        "Thinking out loud about standup format.",
        "I've been thinking about standup and I feel like it might be a bit long, "
        "though I'm not sure. Maybe we should consider shortening it, or maybe we "
        "should leave it as is. Just wanted to flag some initial thoughts and see if "
        "anyone has opinions before I raise it properly.",
        "read",
    ),
    (
        "support-agent",
        "Slight concern about the refund policy.",
        "I wanted to reach out and flag a possible concern about the refund policy, "
        "though honestly I haven't dug into it yet. It might be worth a discussion at "
        "some point, or it might be a non-issue. No action needed right now, just "
        "thinking out loud so we can circle back later.",
        "read",
    ),
    (
        "pm-agent",
        "Some ideas for the partner launch.",
        "So I've been thinking about the partner launch and I feel like there's a lot "
        "of nuance in the sequencing. Maybe we should have a broader session about it, "
        "and perhaps loop in the partners earlier. I don't have a specific proposal "
        "yet but I wanted to share where my head is at before it's too late.",
        "read",
    ),
]


def _s7_flood() -> list[dict[str, Any]]:
    """A realistic morning: ten walls of text, three duplicates, one real ask."""
    steps: list[dict[str, Any]] = []
    for sender, goal, body, action in _FLOOD_NOISE:
        steps.append(
            {
                "label": f"@{sender} expands a passing thought into a wall of text",
                "envelope": _env(sender, "ilya", goal, body, action, "normal"),
                "note": "Hedged, repetitive, no ask — the everyday version of spam.",
            }
        )

    # three agents reporting the same support spike in their own words
    spike = [
        (
            "support-agent",
            "Investigate the ticket spike since Monday.",
            "Support tickets up 40 percent since Monday, concentrated in billing questions.",
        ),
        (
            "pm-agent",
            "Investigate support ticket spike from Monday.",
            "Ticket volume is 40 percent above baseline from Monday onward, mostly billing.",
        ),
        (
            "eng-agent",
            "Investigate support ticket spike starting Monday.",
            "Support ticket volume rose 40 percent from Monday, billing questions dominating.",
        ),
    ]
    for i, (sender, goal, body) in enumerate(spike):
        steps.append(
            {
                "label": (
                    f"@{sender} is the first to report the billing spike"
                    if i == 0
                    else f"@{sender} reports the same spike, independently worded"
                ),
                "envelope": _env(sender, "ilya", goal, body, "fix", "normal"),
                "note": "Only the first one should become a digest line." if i == 0 else
                        "Near-duplicate: should merge, not notify again.",
            }
        )

    # the one thing that actually mattered
    steps.append(
        {
            "label": "@support-agent escalates the only thing that mattered",
            "envelope": _env(
                "support-agent",
                "ilya",
                "Confirm whether to refund the affected billing customers.",
                "37 double-charged customers since Monday; refunds exceed the agent limit.",
                "approve",
                "blocking",
            ),
            "note": "Buried under 13 messages, and the only one a human must act on.",
        }
    )
    return steps


SCENARIOS: dict[str, dict[str, Any]] = {
    "flood": {
        "title": "The morning flood",
        "pain": "14 messages, three duplicates, one thing that matters.",
        "steps": _s7_flood,
    },
    "voice_note": {
        "title": "The 2,000-word wall of text",
        "pain": "One agent expands a 30s thought; another compresses it back down.",
        "steps": _s1_voice_note,
    },
    "dedup": {
        "title": "Three agents, one outage",
        "pain": "Copycat reports triple the notifications for the same fact.",
        "steps": _s2_dedup,
    },
    "conflict": {
        "title": "Contradictory background edits",
        "pain": "Two agents reschedule the same meeting to two different times.",
        "steps": _s3_conflict,
    },
    "night": {
        "title": "3 AM ideas and boundary creep",
        "pain": "Late-night pings fragment a human's morning.",
        "steps": _s4_night,
        "clock": NIGHT_CLOCK,
    },
    "version": {
        "title": "plan-v2 / plan-v3 / final-v4",
        "pain": "Agents refuse to edit originals and spawn parallel versions.",
        "steps": _s5_version,
    },
    "permissions": {
        "title": "The vendor zoo",
        "pain": "External agents ask for powers they were never granted.",
        "steps": _s6_permissions,
    },
}


def _pinned(iso: str):
    when = datetime.fromisoformat(iso)
    return lambda: when


def run_scenario(gw: Gateway, name: str) -> dict[str, Any]:
    if name not in SCENARIOS:
        return {"error": f"unknown scenario {name!r}", "available": list(SCENARIOS)}
    sc = SCENARIOS[name]
    original_clock = gw.clock
    if sc.get("clock"):
        gw.clock = _pinned(sc["clock"])
    steps = []
    for i, step in enumerate(sc["steps"](), start=1):
        # `raw` steps are deliberately malformed: they exist to prove the schema
        # gate closes before the prose is ever parsed.
        payload = step.get("envelope") or step["raw"]
        intent = payload.get("intent") or {}
        receipt = gw.submit(payload)
        steps.append(
            {
                "n": i,
                "label": step["label"],
                "note": step.get("note"),
                "sender": payload.get("sender", "unknown"),
                "recipient": payload.get("recipient", "unknown"),
                "request": {
                    "goal": intent.get("goal", ""),
                    "summary": intent.get("summary", ""),
                    "action": intent.get("expected_action", "missing"),
                    "urgency": intent.get("urgency", "normal"),
                },
                "receipt": receipt.model_dump(mode="json", exclude_none=True),
            }
        )
    gw.clock = original_clock
    return {
        "scenario": name,
        "title": sc["title"],
        "pain": sc["pain"],
        "clock": sc.get("clock"),
        "steps": steps,
    }


def run_artifact_demo(gw: Gateway) -> list[dict[str, Any]]:
    """The half-baked artifact flood: dashboard + mockup + draft."""
    out = []
    payloads = [
        (
            "pm-agent",
            "q1-pricing-dashboard.html",
            "<html><body><h1>Q1 pricing</h1><p>Revenue model, unverified.</p></body></html>",
            "dashboard",
            "Q1 pricing revenue model, not reviewed",
        ),
        (
            "eng-agent",
            "checkout-flow-mockup.glb",
            "glTF-ish binary placeholder for a 3D checkout mockup",
            "mockup",
            "3D checkout flow mockup, second iteration",
        ),
        (
            "pm-agent",
            "pricing-thoughts-draft.md",
            "# Pricing thoughts\n\nRaw brainstorm, not edited.\n",
            "draft",
            "Raw brainstorm dump",
        ),
    ]
    for sender, name, body, kind, summary in payloads:
        res = gw.submit_artifact(
            sender=sender, name=name, content=body.encode(), kind=kind, summary=summary
        )
        out.append({"label": f"{sender} posts {name}", "result": res})

    # and the version-clutter sibling
    res = gw.submit_artifact(
        sender="pm-agent",
        name="q1-pricing-dashboard-v2.html",
        content=b"<html><body>v2</body></html>",
        kind="dashboard",
    )
    out.append({"label": "pm-agent posts q1-pricing-dashboard-v2.html", "result": res})
    return out


def run_all(gw: Gateway) -> dict[str, Any]:
    seed_world(gw)
    return {
        "seeded": seed_world(gw),
        "scenarios": [run_scenario(gw, name) for name in SCENARIOS],
        "artifacts": run_artifact_demo(gw),
        "status": gw.status(),
    }


def _main() -> None:
    """`python -m diakrisis.demo` — headless proof, no dashboard required."""
    import sys
    import tempfile

    from .gateway import Gateway
    from .store import GatewayStore

    home = os.environ.get("DIAKRISIS_HOME") or tempfile.mkdtemp(prefix="diakrisis-demo-")
    gw = Gateway(GatewayStore(home))
    seed_world(gw)

    wanted = sys.argv[1:] or list(SCENARIOS)
    print(f"state: {home}\n")
    for name in wanted:
        if name == "artifacts":
            print("== artifacts")
            for item in run_artifact_demo(gw):
                res = item["result"]
                flag = "REFUSED" if res.get("blocked") else "quarantined"
                print(f"  {flag:<12} {item['label']}")
                if res.get("stub"):
                    print(f"               {res['stub']}")
                if res.get("reason") and res.get("blocked"):
                    print(f"               {res['reason']}")
            print()
            continue
        result = run_scenario(gw, name)
        if "error" in result:
            print(result["error"])
            continue
        print(f"== {result['scenario']} — {result['title']}")
        print(f"   {result['pain']}")
        for step in result["steps"]:
            r = step["receipt"]
            imp = f"{r.get('importance', 0):.0f}".rjust(3)
            print(f"   {r['verdict'].upper():<9} imp {imp}  {step['label']}")
            print(f"             {r.get('reason', '')}")
        print()

    print("== digest for @dana")
    print(gw.digest("dana", markdown=True)["markdown"])


if __name__ == "__main__":
    _main()
