"""HTTP transport: MCP over streamable HTTP + a read-only operator dashboard.

The dashboard exists because a firewall nobody can see is a firewall nobody
trusts. It shows the pipeline, the live queue, every suppression decision, the
conflict ledger, and the digest a human would actually receive.
"""

from __future__ import annotations

import io
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path

from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .demo import SCENARIOS, run_all, run_scenario, seed_world
from .gateway import PIPELINE_ORDER
from .server import build_server, get_gateway

__all__ = ["create_app", "run_http"]

# The dashboard is shipped inside the package, so an installed wheel can serve
# it. The repo-root fallback keeps a source checkout working without a build
# step, which is what the tests use.
_PKG = Path(__file__).parent
_ROOT = _PKG.parent

STATIC_DIR = _PKG / "webui"
# An optional standalone showcase animation, built by assets/build_showcase.py.
# It is not shipped in the wheel: it is documentation, not runtime.
SHOWCASE = _ROOT / "showcase.html"
# The icon source ships inside the package, so an installed wheel can derive
# its own favicon instead of 404ing. The repo-root copy is the source of truth
# for the README; this is the copy that travels.
ICON_SOURCE = STATIC_DIR / "logo-512.png"

# The dashboard needs a 34px header icon and a tab icon, but only two logo files
# are shipped: the full 3D render and a 512px square cut from it. Both small
# sizes are derived from the square at request time rather than committed, so
# there is exactly one source of truth and nothing to keep in sync.
ICON_SIZES = {34: "header", 128: "tab"}


class _McpPathRewrite:
    """Serve POST /mcp directly instead of 307-ing to /mcp/.

    Starlette's Mount redirects a bare mount path to its trailing-slash form.
    MCP clients generally do not replay a POST body across a redirect, so the
    endpoint would appear to exist and then fail. Rewriting the path before
    routing is cheaper and safer than teaching every client about the redirect.
    """

    def __init__(self, app, mcp_path: str = "/mcp/") -> None:
        self.app = app
        self.mcp_path = mcp_path
        self.bare = mcp_path.rstrip("/")

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path") == self.bare:
            scope = dict(scope)
            scope["path"] = self.mcp_path
        await self.app(scope, receive, send)


def _transport_security() -> TransportSecuritySettings:
    """Bound the MCP endpoint to the hosts we are actually served on.

    The MCP SDK enables DNS-rebinding protection when it thinks it is bound to
    loopback, with an allowlist of localhost only. That breaks any real
    deployment (and any preview proxy) with a 421. The protection is worth
    keeping, so instead of disabling it we widen the allowlist explicitly:

    * loopback forms for local development
    * DIAKRISIS_ALLOWED_HOSTS, comma-separated, for real hostnames
    * DIAKRISIS_UNSAFE_PUBLIC_MCP=1 to opt out entirely (e.g. behind an
      authenticating proxy that already pins the Host header)
    """
    if os.environ.get("DIAKRISIS_UNSAFE_PUBLIC_MCP") == "1":
        return TransportSecuritySettings(enable_dns_rebinding_protection=False)

    hosts = [
        "127.0.0.1",
        "127.0.0.1:*",
        "localhost",
        "localhost:*",
        "[::1]",
        "[::1]:*",
    ]
    hosts += [
        h.strip()
        for h in os.environ.get("DIAKRISIS_ALLOWED_HOSTS", "").split(",")
        if h.strip()
    ]
    origins = [
        "http://127.0.0.1:*",
        "http://localhost:*",
        "http://[::1]:*",
        "https://127.0.0.1:*",
        "https://localhost:*",
    ]
    origins += [
        o.strip()
        for o in os.environ.get("DIAKRISIS_ALLOWED_ORIGINS", "").split(",")
        if o.strip()
    ]
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=origins,
    )


def create_app(root: str | Path | None = None) -> Starlette:
    gw = get_gateway(root)
    server = build_server(root)
    # `streamable_http_path="/"` so the app can be mounted at /mcp without
    # Starlette's mount redirect turning POST /mcp into a 307 to /mcp/.
    mcp_app = server.streamable_http_app(
        streamable_http_path="/",
        stateless_http=True,
        transport_security=_transport_security(),
    )
    mcp_lifespan = mcp_app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app):  # noqa: ARG001
        # Mounting an ASGI app does not run its lifespan, so the MCP session
        # manager would never start and every request would 500. We forward it.
        async with mcp_lifespan(app):
            yield

    async def index(_: Request) -> HTMLResponse:
        return HTMLResponse((STATIC_DIR / "index.html").read_text("utf-8"))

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

    async def icon(request: Request) -> Response:
        """A 34px header mark or a 128px tab icon, derived from the one source."""
        try:
            px = int(request.path_params["size"])
        except ValueError:
            return Response(status_code=404)
        if px not in ICON_SIZES or px > 512:
            return Response(status_code=404)
        data = _derived_icon(px)
        if data is None:
            return Response(status_code=404)
        return Response(data, media_type="image/png", headers={"Cache-Control": "max-age=86400"})

    async def showcase(_: Request) -> Response:
        if not SHOWCASE.exists():
            return Response(status_code=404)
        return Response(SHOWCASE.read_text("utf-8"), media_type="text/html")

    async def api_reset(_: Request) -> JSONResponse:
        gw.store.reset()
        return JSONResponse({"ok": True, "reset": True})

    routes = [
        Route("/", index),
        Route("/health", health),
        Route("/icon/{size}.png", icon),
        Route("/showcase", showcase),
        Route("/api/state", api_state),
        Route("/api/scenarios", api_scenarios),
        Route("/api/demo", api_demo_all),
        Route("/api/demo/{name}", api_demo_scenario),
        Route("/api/submit", api_submit, methods=["POST"]),
        # the .md route must precede the bare one: Starlette matches in order
        Route("/api/digest/{recipient}.md", api_digest_md),
        Route("/api/digest/{recipient}", api_digest),
        Route("/api/reset", api_reset, methods=["POST"]),
        Mount("/mcp/", app=mcp_app),
    ]
    if STATIC_DIR.exists():
        routes.insert(
            0,
            Mount("/static", app=StaticFiles(directory=str(STATIC_DIR)), name="static"),
        )

    return Starlette(routes=routes, lifespan=lifespan, middleware=[Middleware(_McpPathRewrite, mcp_path="/mcp/")])


_ICON_CACHE: dict[int, bytes] = {}


def _derived_icon(size: int) -> bytes | None:
    """Downscale the packaged logo to `size` square, cached in memory.

    Pillow lives in the `web` extra, which is what the dashboard needs anyway;
    without it the route 404s and the page still renders, because a missing tab
    icon must not take the gateway down.
    """
    if size in _ICON_CACHE:
        return _ICON_CACHE[size]
    source = ICON_SOURCE
    if not source.exists():
        return None
    try:
        from PIL import Image
    except ImportError:
        return None
    with Image.open(source) as im:
        out = im.convert("RGBA").resize((size, size), Image.LANCZOS)
        buf = io.BytesIO()
        out.save(buf, format="PNG")
    _ICON_CACHE[size] = buf.getvalue()
    return _ICON_CACHE[size]


def _fallback_hosts(port: int) -> None:
    """Add the sandbox preview host to the allowlist, if we look hosted.

    Preview environments proxy the app under a hostname we only learn at
    runtime (``{port}-{sandbox_id}.e2b.app``). Adding it explicitly keeps
    DNS-rebinding protection on instead of disabling it to make a preview work.
    """
    sandbox_id = os.environ.get("E2B_SANDBOX_ID")
    if not sandbox_id or os.environ.get("DIAKRISIS_ALLOWED_HOSTS"):
        return
    host = f"{port}-{sandbox_id}.e2b.app"
    existing = os.environ.get("DIAKRISIS_ALLOWED_HOSTS", "")
    os.environ["DIAKRISIS_ALLOWED_HOSTS"] = ",".join(filter(None, [existing, host]))
    origin = f"https://{host}"
    os.environ["DIAKRISIS_ALLOWED_ORIGINS"] = ",".join(
        filter(None, [os.environ.get("DIAKRISIS_ALLOWED_ORIGINS", ""), origin])
    )


def run_http(root: str | Path | None = None, port: int = 8000, host: str = "0.0.0.0") -> None:
    import uvicorn

    _fallback_hosts(port)
    app = create_app(root)
    uvicorn.run(app, host=host, port=port, log_level="info")
