"""FastAPI application: REST API for upload, status, results, corrections, search and reprocessing."""
from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

import redis
import structlog
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy import text

from .. import storage
from ..config import get_settings
from ..db import engine
from . import routes_documents, routes_invoices, routes_search
from .deps import limiter

structlog.configure(processors=[structlog.processors.add_log_level, structlog.processors.TimeStamper(fmt="iso"),
                                structlog.processors.JSONRenderer()])
logging.basicConfig(level=logging.INFO, format="%(message)s")
log = structlog.get_logger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    storage.ensure_bucket()
    yield


class RequestSizeLimit:
    """Reject upload requests larger than MAX_REQUEST_MB before they are spooled to disk."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            return await self.app(scope, receive, send)
        limit = get_settings().max_request_mb * 1024 * 1024
        length = dict(scope["headers"]).get(b"content-length")
        if length is not None and length.isdigit() and int(length) > limit:
            return await self._reject(send, limit)
        seen = 0

        async def counted():
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > limit:
                raise _TooLarge
            return message
        try:
            await self.app(scope, counted, send)
        except _TooLarge:
            await self._reject(send, limit)

    @staticmethod
    async def _reject(send, limit):
        body = f'{{"detail":"request larger than {limit // (1024 * 1024)} MB"}}'.encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


class _TooLarge(Exception):
    pass


app = FastAPI(title="Invoice Document Intelligence API", version="0.1.0", lifespan=lifespan)
app.add_middleware(RequestSizeLimit)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in get_settings().cors_origins.split(",")],
                   allow_methods=["GET", "POST", "PATCH"], allow_headers=["X-API-Key", "Content-Type"])


@app.middleware("http")
async def request_context(request: Request, call_next):
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
    start = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    if request.url.path != "/metrics":
        log.info("request", request_id=request_id, method=request.method, path=request.url.path,
                 status=response.status_code, duration_ms=round((time.perf_counter() - start) * 1000, 1))
    return response


app.include_router(routes_documents.router)
app.include_router(routes_invoices.router)
app.include_router(routes_search.router)
Instrumentator().instrument(app).expose(app, endpoint="/metrics", include_in_schema=False)


@app.get("/health", tags=["ops"])
@limiter.exempt
def health():
    problems = {}
    try:
        with engine.connect() as c:
            c.execute(text("select 1"))
    except Exception as e:  # noqa: BLE001
        problems["database"] = type(e).__name__
    try:
        redis.Redis.from_url(get_settings().redis_url, socket_timeout=2).ping()
    except Exception as e:  # noqa: BLE001
        problems["redis"] = type(e).__name__
    try:
        storage.check()
    except Exception as e:  # noqa: BLE001
        problems["storage"] = type(e).__name__
    if problems:
        return JSONResponse({"status": "degraded", "problems": problems}, status_code=503)
    return {"status": "ok"}
