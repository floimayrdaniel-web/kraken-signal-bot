"""FastAPI application: health endpoints (Phase 1). Dashboard API follows in Phase 7."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncEngine

from signalbot import __version__
from signalbot.core.config import Settings, get_settings
from signalbot.core.db import create_engine, ping
from signalbot.core.logging import configure_logging, get_logger

log = get_logger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level, settings.log_format.value)
        engine: AsyncEngine | None = (
            create_engine(settings) if settings.database_url is not None else None
        )
        app.state.engine = engine
        log.info("api.startup", version=__version__, **settings.safe_summary())
        try:
            yield
        finally:
            if engine is not None:
                await engine.dispose()
            log.info("api.shutdown")

    app = FastAPI(
        title="signalbot",
        version=__version__,
        lifespan=lifespan,
        docs_url=None if settings.app_env.value == "production" else "/docs",
        redoc_url=None,
        openapi_url=None if settings.app_env.value == "production" else "/openapi.json",
    )
    app.state.settings = settings

    @app.get("/health", tags=["health"])
    async def liveness() -> dict[str, Any]:
        """Liveness: the process is up. Never touches external systems."""
        return {
            "status": "ok",
            "version": __version__,
            "time_utc": datetime.now(UTC).isoformat(),
        }

    @app.get("/health/ready", tags=["health"])
    async def readiness(request: Request, response: Response) -> dict[str, Any]:
        """Readiness: database reachable. Reports the safe (non-secret) configuration."""
        s: Settings = request.app.state.settings
        engine: AsyncEngine | None = request.app.state.engine
        checks: dict[str, str] = {}
        if engine is None:
            checks["database"] = "not_configured"
        else:
            try:
                checks["database"] = "ok" if await ping(engine) else "error"
            except Exception as exc:  # report, never hide
                log.warning("health.database_unreachable", error_type=type(exc).__name__)
                checks["database"] = "error"
        ready = checks["database"] == "ok"
        if not ready:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {
            "status": "ready" if ready else "not_ready",
            "checks": checks,
            "config": s.safe_summary(),
        }

    return app
