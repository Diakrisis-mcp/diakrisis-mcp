"""HTTP transport: MCP over streamable HTTP + a read-only operator dashboard.

The dashboard exists because a firewall nobody can see is a firewall nobody
trusts. It shows the pipeline, the live queue, every suppression decision, the
conflict ledger, and the digest a human would actually receive.
"""

from __future__ import annotations

import json
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .demo import SCENARIOS, run_all, run_scenario, seed_world
from .gateway import PIPELINE_ORDER
from .server import build_server, get_gateway

__all__ = ["create_app", "run_http"]

WEB_DIR = Path(__file__).parent.parent / "web"


def create_app(root: str | Path | None = None) -> Starlette:
    gw = get_gateway(root)
    server = build_server(root)
    mcp_app = server.streamable_http_app(streamable_http_path="/mcp", stateless_http=True)

    async def index(_: Request) -> HTMLResponse:
        return HTMLResponse((WEB_DIR / "index.html").read_text("utf-8"))

    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "service": "diakrisis", "version": "0.1.0"})

    async def api_state(_: Request) -> JSONResponse:
        snap = gw.store.snapshot()
        return JSONResponse(
            {
                "status": gw.status(),
                "pipeline": PIPELINE_ORDER,
                "config": snap["config"],
                "signals": list(snap["signals"].values())[-200:],
                "conflicts": list(snap["conflicts"].values()),
                "artifacts": list(snap["artifacts"].values()),
                "batches": list(snap["batches"].values()),
                "audit": snap["audit"][-100:],
            }
        )

    async def api_demo_all(_: Request) -> JSONResponse:
        return JSONResponse(run_all(gw))

    async def api_demo_scenario(request: Request) -> JSONResponse:
        name = request.path_params["name"]
        seed_world(gw)
        return JSONResponse(run_scenario(gw, name))

    async def api_scenarios(_: Request) -> JSONResponse:
        return JSONResponse(
            {k: {"title": v["title"], "pain": v["pain"]} for k, v in SCENARIOS.items()}
        )

    async def api_submit(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except json.JSONDecodeError:
            return JSONResponse({"error": "body must be JSON"}, status_code=400)
        receipt = gw.submit(body)
        return JSONResponse(receipt.model_dump(mode="json", exclude_none=True))

    async def api_digest(request: Request) -> JSONResponse:
        recipient = request.path_params["recipient"]
        return JSONResponse(gw.digest(recipient, markdown=False))

    async def api_digest_md(request: Request) -> PlainTextResponse:
        recipient = request.path_params["recipient"]
        res = gw.digest(recipient, markdown=True)
        return PlainTextResponse(res["markdown"])

    async def api_reset(_: Request) -> JSONResponse:
        gw.store._state = gw.store._load_fresh()  # noqa: SLF001 - operator action
        gw.store.save()
        return JSONResponse({"ok": True, "reset": True})

    routes = [
        Route("/", index),
        Route("/health", health),
        Route("/api/state", api_state),
        Route("/api/scenarios", api_scenarios),
        Route("/api/demo", api_demo_all),
        Route("/api/demo/{name}", api_demo_scenario),
        Route("/api/submit", api_submit, methods=["POST"]),
        # the .md route must precede the bare one: Starlette matches in order
        Route("/api/digest/{recipient}.md", api_digest_md),
        Route("/api/digest/{recipient}", api_digest),
        Route("/api/reset", api_reset, methods=["POST"]),
        Mount("/mcp", app=mcp_app),
    ]
    if WEB_DIR.exists():
        routes.insert(0, Mount("/static", app=StaticFiles(directory=str(WEB_DIR)), name="static"))

    return Starlette(routes=routes)


def run_http(root: str | Path | None = None, port: int = 8000, host: str = "0.0.0.0") -> None:
    import uvicorn

    app = create_app(root)
    uvicorn.run(app, host=host, port=port, log_level="info")
