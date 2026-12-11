"""Protocol tests: does the thing actually speak MCP?

The unit tests prove the policy is right. These prove an agent can reach it.
We spin up the real server over stdio and drive it with the real client, which
catches the failure mode that would otherwise only appear in a user's
`mcp.json` at 2 AM.
"""

from __future__ import annotations

import json
import os
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


@pytest.fixture()
def home(tmp_path):
    return str(tmp_path)


def stdio_params(home: str) -> StdioServerParameters:
    env = {**os.environ, "DIAKRISIS_HOME": home}
    return StdioServerParameters(
        command=sys.executable,
        args=["-m", "diakrisis"],
        env=env,
    )


async def call(session: ClientSession, name: str, args: dict | None = None):
    res = await session.call_tool(name, args or {})
    # MCP returns content blocks; our tools all produce one JSON blob.
    if getattr(res, "structuredContent", None):
        return res.structuredContent
    for block in res.content:
        if getattr(block, "type", None) == "text":
            try:
                return json.loads(block.text)
            except json.JSONDecodeError:
                return block.text
    return None


@pytest.mark.anyio
async def test_tools_are_exposed(home):
    async with stdio_client(stdio_params(home)) as (r, w):
        async with ClientSession(r, w) as session:
            await session.initialize()
            tools = await session.list_tools()
            names = {t.name for t in tools.tools}
            assert {
                "submit_signal",
                "preview_signal",
                "check_conflict",
                "submit_artifact",
                "fetch_digest",
                "gateway_status",
                "register_agent",
                "explain_pipeline",
                "set_recipient_timezone",
            } <= names


@pytest.mark.anyio
async def test_submit_signal_roundtrip(home):
    async with stdio_client(stdio_params(home)) as (r, w):
        async with ClientSession(r, w) as session:
            await session.initialize()
            await call(session, "register_agent", {"agent_id": "pm-agent", "tier": "internal"})
            await call(session, "set_recipient_timezone",
                       {"recipient": "dana", "timezone_name": "UTC"})
            receipt = await call(session, "submit_signal", {"envelope": {
                "sender": "pm-agent",
                "recipient": "dana",
                "channel": "mcp",
                "intent": {
                    "goal": "Approve the enterprise pricing tier before Friday.",
                    "summary": "Pricing draft ready; enterprise tier undecided and blocks launch.",
                    "expected_action": "approve",
                    "urgency": "high",
                },
            }})
            assert receipt["verdict"] in ("delivered", "queued", "held")
            assert receipt["signal_id"]


@pytest.mark.anyio
async def test_fluffy_signal_is_rejected_over_the_wire(home):
    async with stdio_client(stdio_params(home)) as (r, w):
        async with ClientSession(r, w) as session:
            await session.initialize()
            receipt = await call(session, "submit_signal", {"envelope": {
                "sender": "pm-agent",
                "recipient": "dana",
                "intent": {
                    "goal": "Share some thoughts on pricing",
                    "summary": (
                        "So I've been thinking about this and I just wanted to reach "
                        "out because I feel like there's something important here. "
                        "Basically the pricing page is kind of a mess and maybe we "
                        "should probably circle back on it at some point."
                    ),
                    "expected_action": "read",
                    "urgency": "normal",
                },
            }})
            assert receipt["verdict"] == "rejected"
            assert receipt["retry_hint"]


@pytest.mark.anyio
async def test_preview_is_a_dry_run(home):
    async with stdio_client(stdio_params(home)) as (r, w):
        async with ClientSession(r, w) as session:
            await session.initialize()
            res = await call(session, "preview_signal", {"envelope": {
                "sender": "pm-agent",
                "recipient": "dana",
                "intent": {
                    "goal": "Approve the pricing tier.",
                    "summary": "Enterprise tier undecided; blocks Friday launch.",
                    "expected_action": "approve",
                    "urgency": "high",
                },
            }})
            assert res["ok"] is True
            assert "fluff" in res
            status = await call(session, "gateway_status")
            assert status["counts"]["signals"] == 0  # nothing was submitted


@pytest.mark.anyio
async def test_version_clutter_over_the_wire(home):
    async with stdio_client(stdio_params(home)) as (r, w):
        async with ClientSession(r, w) as session:
            await session.initialize()
            first = await call(session, "submit_artifact", {
                "sender": "pm-agent", "name": "plan.md", "content": "# plan v1",
            })
            assert first["blocked"] is False
            second = await call(session, "submit_artifact", {
                "sender": "eng-agent", "name": "plan-v2.md", "content": "# plan v2",
            })
            assert second["blocked"] is True
            assert second["version_clutter"] is True


@pytest.fixture
def anyio_backend():
    return "asyncio"
