"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from grad_assistant.api.dependencies import get_semantic_cache
from grad_assistant.api.middleware import configure_middleware
from grad_assistant.api.routes import router
from grad_assistant.config import get_settings

_LOG_LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}

logger = structlog.get_logger()

# Project root — both docs/ source and the built site/ live here.
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DOCS_SITE_DIR = _PROJECT_ROOT / "site"

_DOCS_NOT_BUILT_HTML = """\
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Docs not built — Graduate Admissions Assistant</title>
  <style>
    body { font-family: system-ui, sans-serif; max-width: 720px;
           margin: 4rem auto; padding: 0 1rem; line-height: 1.5; }
    code { background: #f4f4f4; padding: 0.2em 0.4em; border-radius: 4px; }
    pre  { background: #f4f4f4; padding: 1em; border-radius: 6px; overflow: auto; }
  </style>
</head>
<body>
  <h1>Docs site is not built yet</h1>
  <p>The MkDocs output (<code>site/</code>) is missing. Build it once:</p>
  <pre>uv run mkdocs build</pre>
  <p>Or serve with auto-reload while editing the source:</p>
  <pre>uv run mkdocs serve</pre>
  <p>Sources live under <code>docs/</code>. The OpenAPI surface is at
     <a href="/api/swagger">/api/swagger</a>.</p>
</body>
</html>
"""


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Cache collection self-creates on boot — the RAG corpus collection is
    # created by the ingest pipeline, not the API.
    try:
        await get_semantic_cache().ensure_ready()
    except Exception:
        logger.exception("cache_ensure_failed")
    yield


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

    # FastAPI's auto-generated Swagger moves to /api/swagger so /docs is free
    # for the project handbook (built MkDocs site).
    app = FastAPI(
        title="Graduate Admissions Assistant",
        description="AI-powered Q&A for USM prospective graduate students",
        version="0.1.0",
        docs_url="/api/swagger",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        swagger_ui_oauth2_redirect_url="/api/swagger/oauth2-redirect",
        lifespan=lifespan,
    )

    configure_middleware(app, rate_limit_per_minute=settings.chat_rate_limit_per_minute)
    app.include_router(router, prefix="/api")

    static_dir = Path(__file__).parent / "static"
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    if _DOCS_SITE_DIR.is_dir():
        app.mount("/docs", StaticFiles(directory=_DOCS_SITE_DIR, html=True), name="handbook")
    else:
        @app.get("/docs", include_in_schema=False)
        @app.get("/docs/", include_in_schema=False)
        async def docs_not_built() -> HTMLResponse:
            return HTMLResponse(_DOCS_NOT_BUILT_HTML, status_code=503)

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/admin", include_in_schema=False)
    async def admin_page() -> FileResponse:
        return FileResponse(static_dir / "analytics.html")

    return app
