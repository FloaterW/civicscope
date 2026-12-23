from asyncio import Semaphore
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.gzip import GZipMiddleware
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address
from sqlalchemy import text
from sqlalchemy.orm import Session

import logging
import json
from time import perf_counter

from app.api.history import router as history_router
from app.api.routes import router as api_router
from app.api.trreb_preview import router as trreb_preview_router
from app.api.trreb_public import router as trreb_public_router
from app.core.config import settings, validate_environment
from app.core.release import release_commit
from app.db.init_db import init_db
from app.db.session import SessionLocal, get_db
from app.services.seed import seed_cmhc_data, seed_cmhc_tract_data, seed_demo_data, seed_transit_scores

limiter = Limiter(key_func=get_remote_address, default_limits=[settings.rate_limit])


def create_app(auto_initialize: bool = True) -> FastAPI:
    logger = logging.getLogger("civicscope")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        for warning in validate_environment():
            logger.warning(warning)
        if auto_initialize:
            init_db()
            if settings.seed_on_startup:
                db = SessionLocal()
                try:
                    seed_demo_data(db, force=settings.force_reseed)
                    seed_cmhc_data(db, force=settings.force_reseed)
                    seed_cmhc_tract_data(db, force=settings.force_reseed)
                    seed_transit_scores(db, force=settings.force_reseed)
                except Exception:
                    db.rollback()
                    raise
                finally:
                    db.close()
        yield

    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Geospatial civic analytics API for Greater Toronto housing affordability metrics.",
        lifespan=lifespan,
    )

    # Limit peak GeoJSON memory before the worker thread borrows a database
    # connection. Full downloads cannot occupy the dashboard's display slots.
    app.state.full_map_slots = Semaphore(1)
    app.state.display_map_slots = Semaphore(2)
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
    app.add_middleware(SlowAPIMiddleware)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "HEAD", "OPTIONS"],
        allow_headers=["Accept", "Accept-Language", "Content-Type"],
        # The dashboard and API use different origins in production. Without
        # this header, browser fetch cannot see a server-requested backoff.
        expose_headers=["Retry-After"],
    )
    app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=5)

    CACHEABLE_PREFIXES = (
        "/api/map-data",
        "/api/summary",
        "/api/compare",
        "/api/history",
        "/api/metrics",
        "/api/transit-routes",
    )

    @app.middleware("http")
    async def security_and_cache_headers(request: Request, call_next):
        started = perf_counter()
        try:
            response: Response = await call_next(request)
        except Exception:
            logger.error(json.dumps({"event": "api_error", "method": request.method, "route": getattr(request.scope.get("route"), "path", "unmatched"), "duration_ms": round((perf_counter() - started) * 1000)}))
            raise
        elapsed = round((perf_counter() - started) * 1000)
        response.headers["Server-Timing"] = f"app;dur={elapsed}"
        if response.status_code >= 500 or elapsed >= 2000:
            logger.warning(json.dumps({"event": "api_response", "status": response.status_code, "route": getattr(request.scope.get("route"), "path", "unmatched"), "duration_ms": elapsed}))
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        if (
            request.method == "GET"
            and response.status_code < 400
            and request.url.path.startswith(CACHEABLE_PREFIXES)
        ):
            response.headers.setdefault("Cache-Control", "public, max-age=3600, stale-while-revalidate=86400")
        return response

    @app.get("/health", tags=["system"], operation_id="health_check")
    @app.head("/health", tags=["system"], include_in_schema=False)
    def health(db: Session = Depends(get_db)):
        try:
            db.execute(text("SELECT 1"))
            db_status = "ok"
        except Exception:
            db_status = "unavailable"
        status = "ok" if db_status == "ok" else "degraded"
        payload = {"status": status, "service": "civicscope-api", "database": db_status, "commit": release_commit()}
        if db_status != "ok":
            return JSONResponse(status_code=503, content=payload, headers={"Cache-Control": "no-store"})
        return JSONResponse(content=payload, headers={"Cache-Control": "no-store"})

    app.include_router(api_router)
    app.include_router(history_router)
    app.include_router(trreb_preview_router)
    app.include_router(trreb_public_router)
    return app


app = create_app()
