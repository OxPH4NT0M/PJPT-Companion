"""The FastAPI app: API routes, the WebSocket and the static browser UI.

The app runs commands, so every API call needs the token from the launch URL,
and requests must name this machine in their Host header. Other web pages
open in the same browser (such as a target's web app) can't reach the API.
"""
from __future__ import annotations

import asyncio
import secrets
from contextlib import asynccontextmanager
from importlib import resources
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from pjpt.routes import engagements, evidence, insight, inventory, methodology, notes, runs
from pjpt.state import AppState

STATIC_DIR = Path(str(resources.files("pjpt").joinpath("static")))


def _same(a: str, b: str) -> bool:
    return secrets.compare_digest(a.encode("utf-8", "replace"), b.encode("utf-8", "replace"))


def create_app(state: AppState) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        state.hub.loop = asyncio.get_running_loop()
        yield
        await state.runner.shutdown()
        if state.engagement is not None:
            state.engagement.close()
            state.engagement = None

    app = FastAPI(title="PJPT Companion", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.pjpt = state

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.headers.get("host", "") not in state.allowed_hosts:
            return PlainTextResponse("Unexpected Host header", status_code=400)
        if request.url.path.startswith("/api/"):
            if not _same(request.headers.get("x-pjpt-token", ""), state.token):
                return JSONResponse({"detail": "Missing or wrong access token"}, status_code=401)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    for module in (engagements, methodology, inventory, runs, evidence, notes, insight):
        app.include_router(module.router)

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        origin = ws.headers.get("origin")
        if (
            ws.headers.get("host", "") not in state.allowed_hosts
            or (origin is not None and origin not in state.allowed_origins)
            or not _same(ws.query_params.get("token", ""), state.token)
        ):
            await ws.close(code=4401)
            return
        await ws.accept()
        await state.hub.serve(ws)

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app
