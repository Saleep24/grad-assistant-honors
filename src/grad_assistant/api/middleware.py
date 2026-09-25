"""Middleware — request logging, CORS, rate limiting."""

from __future__ import annotations

import time
from collections import deque

import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

logger = structlog.get_logger()

_RATE_LIMITED_PATHS = {"/api/chat", "/api/chat/stream", "/api/feedback"}
_RATE_LIMITED_PREFIX = "/api/admin/"
_MAX_TRACKED_CLIENTS = 10_000


class SlidingWindowRateLimiter:
    """Per-key sliding window over the last `window` seconds."""

    def __init__(self, limit: int, window: float = 60.0):
        self.limit = limit
        self.window = window
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        hits = self._hits.setdefault(key, deque())
        while hits and now - hits[0] > self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            return False
        hits.append(now)
        if len(self._hits) > _MAX_TRACKED_CLIENTS:
            self._prune(now)
        return True

    def _prune(self, now: float) -> None:
        stale = [k for k, v in self._hits.items() if not v or now - v[-1] > self.window]
        for key in stale:
            del self._hits[key]


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, limit_per_minute: int):
        super().__init__(app)
        self.limiter = SlidingWindowRateLimiter(limit=limit_per_minute)

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path in _RATE_LIMITED_PATHS or path.startswith(_RATE_LIMITED_PREFIX):
            client = request.client.host if request.client else "unknown"
            if not self.limiter.allow(client):
                logger.warning("rate_limited", client=client, path=request.url.path)
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Too many requests, slow down and try again."},
                )
        return await call_next(request)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000

        logger.info(
            "request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=round(duration_ms, 1),
        )
        return response


def configure_middleware(app: FastAPI, *, rate_limit_per_minute: int = 20) -> None:
    app.add_middleware(RateLimitMiddleware, limit_per_minute=rate_limit_per_minute)
    app.add_middleware(RequestLoggingMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],  # tighten in production
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
