"""Diakrisis as an MCP server.

This is the product surface. A personal agent is configured with Diakrisis as
its *only* outbound MCP server; it never talks to Slack/email/tickets directly.
Every tool here is a turnstile operation, and every mutation returns a receipt
the calling agent can reason about.

Transports:
    python -m diakrisis            # stdio (what an agent's MCP client uses)
    python -m diakrisis --http     # streamable HTTP, mounted with the dashboard
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from pydantic import ValidationError

from . import __version__
from .gateway import PIPELINE_ORDER, Gateway
from .schemas import IntentEnvelope
from .store import GatewayStore
from .text import analyze_fluff, condense

__all__ = ["build_server", "get_gateway", "DEFAULT_ROOT"]

DEFAULT_ROOT = os.environ.get("DIAKRISIS_HOME", str(Path.home() / ".diakrisis"))

_shared: dict[str, Gateway] = {}


def get_gateway(root: str | Path | None = None) -> Gateway:
    key = str(root or DEFAULT_ROOT)
    if key not in _shared:
        _shared[key] = Gateway(GatewayStore(key))
    return _shared[key]


INSTRUCTIONS = """\
You are connected to Diakrisis, an agent-to-agent firewall that sits on the
egress path between you and every human channel (Slack, email, tickets).

You cannot post to those channels directly. You must submit signals here.

Every signal you submit MUST:
  * state a single `goal` in one imperative sentence (8-200 chars)
  * carry a `summary` of hard facts, at most 240 characters and at most 2 lines
  * declare the one `expected_action` a human must take
  * declare `urgency` honestly: `fyi` and `blocking` are mutually exclusive worlds
  * declare `touches` for any shared resource you intend to mutate, or the write
    will not be arbitrated and may be rejected later

Signals are rejected when they contain hedging, filler, self-narration or
repetition. Rejection includes a `suggested` rewrite and a `retry_hint`.
Signals are merged when another agent already asked the same thing.
Signals are queued when the recipient is asleep or busy, and folded into the
next scheduled digest. Artifacts are quarantined; only a stub is shown.

Do not retry a rejected signal with more words. Compress it.
"""


def build_server(root: str | Path | None = None) -> MCPServer:
    gw = get_gateway(root)
    server = MCPServer(
        name="diakrisis",
        title="Diakrisis — Agent-to-Agent Firewall",
        version="0.1.0",
        instructions=INSTRUCTIONS,
    )

    # ------------------------------------------------------------ intent
    @server.tool(
        name="submit_signal",
        title="Submit a signal through the firewall",
        description=(
            "Send one structured intent to an agent or human. This is the ONLY way "
            "to reach a shared channel. Returns a verdict: delivered | queued | "
            "merged | held | blocked | rejected, with a reason you must act on. "
            "A rejected signal is not retried verbatim; compress it."
        ),
    )
    def submit_signal(envelope: dict[str, Any]) -> dict[str, Any]:
        receipt = gw.submit(envelope)
        return receipt.model_dump(mode="json", exclude_none=True)

    @server.tool(
        name="preview_signal",
        title="Dry-run the firewall",
        description=(
            "Score an envelope without submitting it. Use this to check fluff, "
            "char-cap and importance before spending a real send. Returns the same "
            "first three pipeline stages the real gate runs."
        ),
    )
    def preview_signal(envelope: dict[str, Any]) -> dict[str, Any]:
        try:
            env = IntentEnvelope.model_validate(envelope)
        except ValidationError as exc:
            return {
                "ok": False,
                "stage": "schema",
                "errors": [
                    {"loc": ".".join(str(p) for p in e["loc"]), "msg": e["msg"]}
                    for e in exc.errors()
                ],
                "hint": gw._schema_hint(),
            }
        cap = int(gw.cfg["char_cap"])
        combined = f"{env.intent.goal}. {env.intent.summary}"
        report = analyze_fluff(combined, cap)
        return {
            "ok": report.score >= float(gw.cfg["fluff_threshold"]),
            "stage": "fluff",
            "fluff": report.as_dict(),
            "threshold": gw.cfg["fluff_threshold"],
            "condensed": {
                "goal": condense(env.intent.goal, 200),
                "summary": condense(env.intent.summary, cap),
            },
            "over_cap": len(env.intent.summary) > cap,
        }

    @server.tool(
        name="check_conflict",
        title="Ask the arbiter before writing",
        description=(
            "Check whether a proposed mutation would collide with an accepted "
            "signal in the conflict window. Call this BEFORE editing a shared "
            "calendar/task/doc. Returns conflicts and the tie-break rule."
        ),
    )
    def check_conflict(
        resource: str,
        op: Literal[
            "create", "update", "delete", "reschedule", "cancel", "approve", "reject", "merge"
        ],
        value: str | None = None,
        sender: str = "anonymous",
    ) -> dict[str, Any]:
        from .arbiter import arbitration_order, find_conflicts
        from .schemas import ResourceTouch

        try:
            touch = ResourceTouch(resource=resource, op=op, value=value)
        except ValidationError as exc:
            return {"error": exc.errors()[0]["msg"]}
        peers = [
            s
            for s in gw.store.recent_signals(
                hours=float(gw.cfg["conflict_window_hours"]), now=gw.now()
            )
            if s.get("status") in ("delivered", "queued")
        ]
        found = find_conflicts([touch], peers)
        return {
            "resource": resource,
            "would_conflict": bool(found),
            "conflicts": found,
            "rule": arbitration_order(),
        }

    # ---------------------------------------------------------- artifacts
    @server.tool(
        name="submit_artifact",
        title="Quarantine an artifact",
        description=(
            "Hand the gateway the bytes of a draft/dashboard/mockup/doc. The bytes "
            "go to a sandbox; you receive a one-line stub tagged "
            "'[AI Draft — Unverified]' which is the only thing a channel will show. "
            "Creating plan-v2.md style copies is refused: submit a diff instead."
        ),
    )
    def submit_artifact(
        sender: str,
        name: str,
        content: str,
        kind: Literal["draft", "dashboard", "mockup", "code", "doc", "data", "other"]
        | None = None,
        summary: str = "",
        base64_encoded: bool = False,
    ) -> dict[str, Any]:
        import base64

        if base64_encoded:
            try:
                raw = base64.b64decode(content, validate=True)
            except Exception:
                return {"error": "content is not valid base64"}
        else:
            raw = content.encode("utf-8")
        if len(raw) > int(gw.cfg["max_artifact_bytes"]):
            return {
                "blocked": True,
                "reason": (
                    f"artifact is {len(raw)} bytes, over the "
                    f"{gw.cfg['max_artifact_bytes']} byte quarantine limit"
                ),
            }
        return gw.submit_artifact(
            sender=sender, name=name, content=raw, kind=kind, summary=summary
        )

    @server.tool(
        name="release_artifact",
        title="Release a quarantined artifact (human action)",
        description=(
            "Mark a quarantined artifact as released for human review. This does "
            "not post it anywhere; it clears the 'unverified' gate so the owning "
            "human can open it. Agents should not call this on their own output."
        ),
    )
    def release_artifact(artifact_id: str, by: str = "human") -> dict[str, Any]:
        return gw.release_artifact(artifact_id, by=by)

    # ------------------------------------------------------------ digests
    @server.tool(
        name="fetch_digest",
        title="Get the condensed digest for a recipient",
        description=(
            "Return the scheduled digest: every cleared signal folded into goal + "
            "summary lines, duplicates collapsed, low-importance items suppressed "
            "but visible. Use `markdown=true` for the human-facing text."
        ),
    )
    def fetch_digest(recipient: str, markdown: bool = True) -> dict[str, Any]:
        return gw.digest(recipient, markdown=markdown)

    @server.tool(
        name="mark_digest_delivered",
        title="Close a digest batch",
        description="Mark a batch as delivered so its signals leave the queue.",
    )
    def mark_digest_delivered(batch_id: str) -> dict[str, Any]:
        return gw.mark_delivered(batch_id)

    @server.tool(
        name="set_recipient_timezone",
        title="Set quiet hours for a recipient",
        description=(
            "Recipient-local quiet hours are the arbitration between 'urgent' and "
            "'awake'. Defaults are 22:00-09:00 in the recipient's timezone. "
            "Anything arriving inside the window is held for the morning digest, "
            "unless it is blocking AND important."
        ),
    )
    def set_recipient_timezone(
        recipient: str,
        timezone_name: str,
        quiet_start: str = "22:00",
        quiet_end: str = "09:00",
    ) -> dict[str, Any]:
        from .scoring import resolve_tz

        tz = resolve_tz(timezone_name)
        if getattr(tz, "key", None) is None and timezone_name.upper() != "UTC":
            return {
                "error": f"unknown timezone {timezone_name!r}",
                "hint": "Use IANA names like Europe/Moscow, America/New_York, UTC.",
            }
        policy = gw.store.set_recipient(
            recipient, timezone_name, quiet_start, quiet_end
        )
        return {"recipient": recipient, **policy}

    # -------------------------------------------------------------- admin
    @server.tool(
        name="register_agent",
        title="Register an agent and its trust tier",
        description=(
            "Trust tiers bound what an agent may ask for. external/untrusted agents "
            "cannot request approve/decide/deploy and cannot claim blocking urgency. "
            "Register every agent that will send through the gateway."
        ),
    )
    def register_agent(
        agent_id: str,
        tier: Literal["internal", "contractor", "external", "untrusted"] = "internal",
        owner: str = "",
    ) -> dict[str, Any]:
        return {
            "agent_id": agent_id,
            **gw.store.register_agent(agent_id, tier, owner),
        }

    @server.tool(
        name="gateway_status",
        title="Firewall status and counters",
        description=(
            "Pipeline order, thresholds, verdict counts, conflicts, quarantined "
            "artifacts, and characters kept away from humans."
        ),
    )
    def gateway_status() -> dict[str, Any]:
        return gw.status()

    @server.tool(
        name="explain_pipeline",
        title="How a signal is judged",
        description=(
            "Return the ordered stages and their thresholds so an agent can predict "
            "whether it will get through instead of retrying blindly."
        ),
    )
    def explain_pipeline() -> dict[str, Any]:
        return {
            "pipeline": PIPELINE_ORDER,
            "thresholds": {
                "fluff_score_min": gw.cfg["fluff_threshold"],
                "importance_min": gw.cfg["importance_threshold"],
                "char_cap": gw.cfg["char_cap"],
                "dedup_similarity": gw.cfg["dedup_similarity"],
                "dedup_window_hours": gw.cfg["dedup_window_hours"],
                "conflict_window_hours": gw.cfg["conflict_window_hours"],
                "quiet_hours": gw.cfg["quiet_hours"],
            },
            "verdicts": {
                "delivered": "cleared to interrupt now",
                "queued": "accepted, held for the next digest",
                "merged": "duplicate; folded into an existing entry",
                "held": "accepted but below importance threshold; digest-only",
                "blocked": "conflict, permission, or version clutter",
                "rejected": "malformed or too fluffy; recompress and resubmit",
            },
            "env_example": json.loads("{}") or {
                "sender": "pm-agent",
                "recipient": "lead-agent",
                "channel": "mcp",
                "intent": {
                    "goal": "Get the Q1 pricing page approved before Friday.",
                    "summary": "Pricing page draft ready. Two open questions on enterprise tier.",
                    "expected_action": "approve",
                    "urgency": "high",
                    "deadline": "2026-01-09T17:00:00Z",
                    "artifacts": [],
                    "touches": [{"resource": "doc:pricing.md", "op": "update"}],
                    "refs": [],
                },
            },
        }

    return server


def main(argv: list[str] | None = None) -> None:
    """Console entry point and `python -m diakrisis`.

    With no arguments this speaks MCP over stdio, which is how an agent's local
    MCP client consumes it. `--http` serves the operator dashboard and the
    streamable-HTTP endpoint instead.
    """
    import argparse

    ap = argparse.ArgumentParser(
        prog="diakrisis",
        description="An agent-to-agent firewall: a neutral MCP gateway between "
        "personal agents and the channels where humans live.",
    )
    ap.add_argument(
        "--http",
        action="store_true",
        help="serve the dashboard and streamable-HTTP MCP endpoint instead of stdio",
    )
    ap.add_argument(
        "--port", type=int, default=8000, help="port for --http (default 8000)"
    )
    ap.add_argument(
        "--home",
        default=None,
        help="state directory (default: $DIAKRISIS_HOME or ~/.diakrisis)",
    )
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = ap.parse_args(argv)

    root = args.home or os.environ.get("DIAKRISIS_HOME", DEFAULT_ROOT)
    if args.http:
        from .web import run_http

        run_http(root=root, port=args.port)
        return

    build_server(root).run("stdio")
