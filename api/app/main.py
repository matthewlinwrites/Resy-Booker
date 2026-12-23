from __future__ import annotations

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import Depends, FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

from app.auth import get_admin
from app.domain.regions import get_regions
from app.infra.db import make_engine, make_sessionmaker
from app.infra.logging import configure_logging
from app.routes import (
    auth,
    bookings,
    credit_reports,
    google,
    jobs,
    link_reports,
    my_places,
    ops,
    stats,
    submissions,
    venues,
    verification,
)
from app.settings import settings

log = structlog.get_logger()

REQUESTS = Counter("http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram("http_request_seconds", "HTTP request latency", ["method", "route"])


SECURITY_HEADERS = {
    "Strict-Transport-Security": "max-age=31536000",  # browsers ignore it over plain http
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    # Other sites learn our address but not the path. Google's Maps key check needs the address.
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    get_regions(settings.region)  # fail fast on a typo in REGION
    engine = getattr(app.state, "engine", None) or make_engine()
    app.state.engine = engine
    app.state.sessionmaker = make_sessionmaker(engine)
    yield
    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Resy Booker: Dining Intelligence",
        version="0.1.0",
        description=(
            "Provenance-tracked booking metadata for restaurants. Release-window data © Pearl, "
            "CC BY 4.0. Not affiliated with Pearl, Resy, Tock, OpenTable, SevenRooms or American "
            "Express."
        ),
        lifespan=lifespan,
        docs_url="/docs" if settings.api_docs else None,
        redoc_url="/redoc" if settings.api_docs else None,
        openapi_url="/openapi.json" if settings.api_docs else None,
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        structlog.contextvars.bind_contextvars(request_id=request_id)
        start = time.perf_counter()
        response: Response = await call_next(request)
        route = request.scope.get("route")
        path = getattr(route, "path", "unmatched")
        elapsed = time.perf_counter() - start
        REQUESTS.labels(request.method, path, response.status_code).inc()
        LATENCY.labels(request.method, path).observe(elapsed)
        response.headers["x-request-id"] = request_id
        response.headers.update(SECURITY_HEADERS)
        if response.status_code == 200 and not request.url.path.startswith("/v1/"):
            # Built files have a content hash in their name; the page itself must be rechecked, or
            # a browser could keep asking for files a redeploy has removed.
            hashed = request.url.path.startswith("/assets/")
            response.headers["Cache-Control"] = (
                "public, max-age=31536000, immutable" if hashed else "no-cache"
            )
        log.info(
            "http",
            method=request.method,
            path=path,
            status=response.status_code,
            ms=round(elapsed * 1000, 1),
        )
        structlog.contextvars.clear_contextvars()
        return response

    app.include_router(ops.router)
    app.include_router(venues.router, prefix="/v1")
    app.include_router(verification.router, prefix="/v1")
    app.include_router(jobs.router, prefix="/v1")
    app.include_router(stats.router, prefix="/v1")
    app.include_router(google.router, prefix="/v1")
    app.include_router(auth.router, prefix="/v1")
    app.include_router(bookings.router, prefix="/v1")
    app.include_router(submissions.router, prefix="/v1")
    app.include_router(link_reports.router, prefix="/v1")
    app.include_router(credit_reports.router, prefix="/v1")
    app.include_router(my_places.router, prefix="/v1")

    @app.get("/metrics", include_in_schema=False, dependencies=[Depends(get_admin)])
    async def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    # Last, so every API route wins: the built web app for everything else ("/", assets).
    if settings.web_dist:
        dist = Path(settings.web_dist)
        if not (dist / "index.html").is_file():
            raise RuntimeError(f"WEB_DIST={dist} has no index.html: run `make web-build` first")
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")

    return app


app = create_app()
