"""The HTTP transport must actually serve MCP.

Mounting an ASGI app hides two failure modes that the stdio tests cannot see:
the mounted app's lifespan never runs (session manager never starts → 500), and
Starlette's mount redirects `POST /mcp` to `/mcp/` (→ clients that do not replay
a POST body fail). Both are tested here against the real app object.
"""

from __future__ import annotations

import json

import pytest
from starlette.testclient import TestClient

from diakrisis.web import create_app

HEADERS = {"accept": "application/json, text/event-stream"}

INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "0"},
    },
}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DIAKRISIS_ALLOWED_HOSTS", "testserver,testserver:*")
    monkeypatch.setenv("DIAKRISIS_ALLOWED_ORIGINS", "http://testserver,http://testserver:*")
    with TestClient(create_app(tmp_path)) as c:
        yield c


def rpc_body(payload: dict) -> str:
    """TestClient streams SSE; pull the JSON out of the data frame."""
    for line in payload.splitlines():
        if line.startswith("data: "):
            return line[len("data: "):]
    return payload


def rpc(client, message: dict) -> dict:
    r = client.post("/mcp", json=message, headers=HEADERS)
    assert r.status_code == 200, r.text
    return json.loads(rpc_body(r.text))


class TestHttpTransport:
    def test_initialize_does_not_redirect(self, client):
        r = client.post("/mcp", json=INIT, headers=HEADERS, follow_redirects=False)
        assert r.status_code == 200, "POST /mcp must not 307 to /mcp/"
        assert r.headers.get("location") is None

    def test_initialize_returns_server_info(self, client):
        res = rpc(client, INIT)["result"]
        assert res["serverInfo"]["name"] == "diakrisis"
        assert "instructions" in res

    def test_tools_are_listed_over_http(self, client):
        rpc(client, INIT)
        res = rpc(client, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        names = {t["name"] for t in res["result"]["tools"]}
        assert "submit_signal" in names
        assert "fetch_digest" in names

    def test_tool_call_over_http(self, client):
        rpc(client, INIT)
        res = rpc(client, {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "submit_signal",
                "arguments": {
                    "envelope": {
                        "sender": "pm-agent",
                        "recipient": "dana",
                        "channel": "mcp",
                        "intent": {
                            "goal": "Approve the enterprise pricing tier.",
                            "summary": "Enterprise tier undecided; blocks Friday launch.",
                            "expected_action": "approve",
                            "urgency": "high",
                        },
                    }
                },
            },
        })
        assert "result" in res, res
        assert res["result"]["isError"] is False

    def test_foreign_host_is_rejected(self, client):
        r = client.post(
            "/mcp",
            json=INIT,
            headers={**HEADERS, "host": "evil.example.com"},
            follow_redirects=False,
        )
        assert r.status_code in (400, 421), "DNS-rebinding protection must stay on"


class TestDashboardRoutes:
    def test_index_renders(self, client):
        r = client.get("/")
        assert r.status_code == 200
        assert "Diakrisis" in r.text

    def test_health(self, client):
        assert client.get("/health").json()["ok"] is True

    def test_demo_then_state(self, client):
        assert client.get("/api/demo").status_code == 200
        state = client.get("/api/state").json()
        assert state["status"]["counts"]["signals"] > 0

    def test_digest_markdown_route(self, client):
        client.get("/api/demo")
        r = client.get("/api/digest/dana.md")
        assert r.status_code == 200
        assert r.text.startswith("# Diakrisis digest")

    def test_submit_endpoint(self, client):
        r = client.post("/api/submit", json={
            "sender": "pm-agent",
            "recipient": "dana",
            "channel": "mcp",
            "intent": {
                "goal": "Approve the pricing page.",
                "summary": "Pricing page ready; needs sign-off before Friday.",
                "expected_action": "approve",
                "urgency": "high",
            },
        })
        assert r.status_code == 200
        assert r.json()["verdict"] in ("delivered", "queued", "held")
