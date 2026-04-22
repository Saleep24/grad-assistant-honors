"""FastAPI application factory."""

from __future__ import annotations

import logging
from pathlib import Path

import structlog
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from grad_assistant.api.middleware import configure_middleware
from grad_assistant.api.routes import router
from grad_assistant.config import get_settings

_LOG_LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}


def create_app() -> FastAPI:
    settings = get_settings()

    log_level = _LOG_LEVELS.get(settings.log_level.upper(), logging.INFO)
    structlog.configure(
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.add_log_level,
            structlog.dev.ConsoleRenderer(),
        ],
    )

    app = FastAPI(
        title="Graduate Admissions Assistant",
        description="AI-powered Q&A for USM prospective graduate students",
        version="0.1.0",
    )

    configure_middleware(app)
    app.include_router(router, prefix="/api")

    # Serve the web UI
    static_dir = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    return app
