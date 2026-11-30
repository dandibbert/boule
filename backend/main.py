"""Boule (IdeaBoard V1.2.1) single-process FastAPI + Stateless Streamable HTTP MCP entrypoint."""

from __future__ import annotations

import asyncio
import contextlib
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route

from backend.auth import ensure_owner_from_env
from backend.config import Settings, get_config, set_config
from backend.errors import BouleError
from backend.mcp_server import build_mcp_server
from backend.migrations.runner import run_migrations
from backend.routers import (
    agent_api,
    assets_api,
    enrollment_api,
    oauth_api,
    owner_agents,
    owner_auth,
    owner_cards,
    owner_settings,
)
from backend.services.assets import cleanup_expired_and_orphan_assets


def create_app(config: Settings | None = None) -> FastAPI:
    if config is not None:
        set_config(config)
    cfg = get_config()
    cfg.ensure_dirs()

    mcp_instance, mcp_asgi = build_mcp_server()

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        run_migrations()
        ensure_owner_from_env()

        async def _periodic_cleanup() -> None:
            interval = max(60, cfg.cleanup_interval_seconds)
            while True:
                await asyncio.sleep(interval)
                try:
                    cleanup_expired_and_orphan_assets()
                except Exception:
                    pass

        cleanup_task = asyncio.create_task(_periodic_cleanup())
        try:
            async with mcp_instance.session_manager.run():
                yield
        finally:
            cleanup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cleanup_task

    app = FastAPI(
        title="Boule (IdeaBoard V1.2.1)",
        version="1.2.1",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )

    @app.exception_handler(BouleError)
    async def boule_error_handler(_request: Request, exc: BouleError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=exc.to_dict(),
            headers={"Cache-Control": "private, no-store"},
        )

    @app.middleware("http")
    async def security_and_cache_headers(request: Request, call_next: Any) -> Any:
        response = await call_next(request)
        path = request.url.path
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        # §2.5: Private API, attachments, auth, OAuth, and MCP responses MUST set Cache-Control: private, no-store
        if path.startswith("/api/") or path.startswith("/mcp") or path.startswith("/oauth/"):
            response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "boule", "spec": "v1.2.1"}

    app.include_router(owner_auth.router)
    app.include_router(owner_cards.router)
    app.include_router(owner_agents.router)
    app.include_router(owner_settings.router)
    app.include_router(agent_api.router)
    app.include_router(assets_api.router)
    app.include_router(oauth_api.router)
    app.include_router(enrollment_api.router)

    # Register Stateless Streamable HTTP MCP at /mcp and /mcp/ with zero 307 redirect friction
    app.router.routes.append(
        Route("/mcp", endpoint=mcp_asgi, methods=["GET", "POST", "DELETE"])
    )
    app.router.routes.append(
        Route("/mcp/", endpoint=mcp_asgi, methods=["GET", "POST", "DELETE"])
    )

    # Serve frontend build artifacts from the same process (§2.4)
    static_dir = cfg.static_dir
    if static_dir.exists() and (static_dir / "index.html").exists():
        assets_sub = static_dir / "assets"
        if assets_sub.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_sub)), name="frontend-assets")

        @app.get("/{full_path:path}")
        def spa_fallback(full_path: str) -> FileResponse:
            if full_path.startswith("api/") or full_path == "mcp" or full_path.startswith("mcp/"):
                return JSONResponse(
                    status_code=404,
                    content={"error": {"code": "NOT_FOUND", "message": "Endpoint not found"}},
                )  # type: ignore[return-value]
            candidate = (static_dir / full_path).resolve()
            if (
                full_path
                and candidate.is_file()
                and static_dir.resolve() in candidate.parents
            ):
                return FileResponse(str(candidate))
            return FileResponse(str(static_dir / "index.html"))

    return app


app = create_app()
