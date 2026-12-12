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


class TestDemoIsolation:
    """The dashboard resets before every run; the demo must be idempotent.

    Two runs in a row must produce identical counters. If they do not, an
    operator recording a walkthrough sees yesterday's verdicts bleeding into
    today's numbers — the exact problem the reset button exists to prevent.
    """

    def counters(self, client):
        s = client.get("/api/state").json()["status"]
        return {
            "submitted": s["savings"]["signals_submitted"],
            "noise": s["savings"]["noise_pct"],
            "stages": s["stages"]["counters"],
        }

    def test_repeated_runs_are_identical(self, client):
        runs = []
        for _ in range(3):
            assert client.post("/api/reset").status_code == 200
            client.get("/api/demo")
            runs.append(self.counters(client))
        assert runs[0] == runs[1] == runs[2]

    def test_without_reset_state_accumulates(self, client):
        client.get("/api/demo")
        first = self.counters(client)["submitted"]
        client.get("/api/demo")
        # not exactly 2x: dedup against the previous run's signals is expected,
        # but the total must visibly grow rather than stay pinned.
        assert self.counters(client)["submitted"] > first

    def test_reset_clears_artifact_bytes(self, client, tmp_path):
        client.get("/api/demo")
        art_dir = tmp_path / "artifacts"
        assert any(art_dir.iterdir())
        assert client.post("/api/reset").status_code == 200
        assert list(art_dir.iterdir()) == []

    def test_reset_clears_conflicts_and_signals(self, client):
        client.get("/api/demo")
        before = client.get("/api/state").json()
        assert before["conflicts"] and before["signals"]
        client.post("/api/reset")
        after = client.get("/api/state").json()
        assert after["conflicts"] == [] and after["signals"] == []

    def test_savings_banner_numbers_are_consistent(self, client):
        client.post("/api/reset")
        client.get("/api/demo")
        st = client.get("/api/state").json()["status"]
        sav = st["savings"]
        counters = st["stages"]["counters"]
        # `delivered` is the outcome tile, not a gate: the nine gate counters
        # must account for every submitted signal, and `delivered` is the
        # subset that got through the last gate unmodified.
        gates = sum(v for k, v in counters.items() if k != "delivered")
        assert gates == sav["signals_submitted"]
        assert counters["delivered"] <= gates
        assert 0 <= sav["noise_pct"] <= 100
        assert sav["chars_saved"] > 0 and sav["minutes_saved"] > 0

    def test_voice_note_stage_attribution(self, client):
        client.post("/api/reset")
        res = client.get("/api/demo/voice_note").json()
        stages = [s["receipt"].get("stage") for s in res["steps"]]
        assert stages[0] == "schema"
        assert stages[1] == "fluff"


class TestDerivedIcons:
    """Icon routes, and the page referencing only assets that exist.

    A page that points at a missing file is still a 200 response, so the markup
    is asserted alongside the route -- a status code alone proves nothing.
    """

    def test_header_icon_is_served(self, client):
        r = client.get("/icon/34.png")
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/png"

    def test_tab_icon_is_served(self, client):
        r = client.get("/icon/128.png")
        assert r.status_code == 200
        assert r.headers["content-type"] == "image/png"

    @pytest.mark.parametrize("size", ["999", "abc", "0"])
    def test_indecent_sizes_are_refused(self, client, size):
        assert client.get(f"/icon/{size}.png").status_code == 404

    def test_page_only_references_assets_that_exist(self, client):
        html = client.get("/").text
        assert "/icon/34.png" in html
        assert "/icon/128.png" in html
        for ref in ("/icon/34.png", "/icon/128.png"):
            assert client.get(ref).status_code == 200


class TestPackaging:
    """The dashboard must be reachable from an installed copy, not just a checkout.

    Regression guard: shipping the HTML in `static/` at the repo root meant the
    wheel contained only Python. Installed, `/` returned 500 and the icon routes
    404'd, and every test in this file still passed because a source checkout
    has `static/` right there.
    """

    def test_dashboard_and_icon_source_live_inside_the_package(self):
        from diakrisis import web

        assert web.STATIC_DIR.name == "webui"
        assert (web.STATIC_DIR / "index.html").exists()
        assert web.ICON_SOURCE.exists(), "icon source must travel with the package"

    def test_icon_source_is_the_declared_extra(self):
        import tomllib
        from pathlib import Path

        root = Path(__file__).resolve().parent.parent
        meta = tomllib.loads((root / "pyproject.toml").read_text())
        web_extra = meta["project"]["optional-dependencies"]["web"]
        joined = " ".join(web_extra).lower()
        # the icon route imports Pillow; declaring it in `web` is what makes a
        # fresh `pip install diakrisis-mcp[web]` serve its own favicon
        assert "pillow" in joined


class TestShowcase:
    """The showcase is optional documentation, served if present."""

    def test_showcase_serves_or_404s_gracefully(self, client):
        r = client.get("/showcase")
        # shipped in the repo, so it is present here; the assertion that matters
        # is that either branch is a clean answer rather than a 500
        assert r.status_code in (200, 404)
        if r.status_code == 200:
            assert "text/html" in r.headers["content-type"]
            assert "Diakrisis" in r.text
