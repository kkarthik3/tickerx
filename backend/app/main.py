"""FastAPI application factory."""
from __future__ import annotations

import asyncio
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.core.config import Settings, get_settings
from app.core.errors import install_error_handlers
from app.core.logging import get_logger, request_id_var, setup_logging
from app.db.base import init_engine, session_scope
from app.db.migrate import upgrade_head
from app.jobs.runner import init_runner
from app.jobs.scheduler import SCHEDULER
from app.modules import SHUTDOWN, STARTUP, register_all
from app.realtime.hub import HUB

log = get_logger("app")
API_PREFIX = "/api/v1"


def check_production_settings(settings: Settings) -> None:
    """Refuse to start in production with settings that would weaken security (Phase 8)."""
    if settings.env != "production":
        return
    if settings.jwt_secret and len(settings.jwt_secret) < 32:
        raise RuntimeError("UTP_JWT_SECRET must be at least 32 characters in production "
                           "(or leave it empty to use a generated secret kept in the keyring)")
    if settings.secrets_backend == "memory":
        raise RuntimeError("UTP_SECRETS_BACKEND=memory is for tests only: stored credentials would be lost")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    check_production_settings(settings)
    setup_logging(settings.log_level, settings.log_json)
    init_engine(settings.resolved_database_url)
    upgrade_head()
    init_runner(settings.job_workers, settings.job_retention_seconds)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        HUB.bind_loop(asyncio.get_running_loop())
        with session_scope() as db:
            SCHEDULER.ensure_rows(db)
        if settings.scheduler_enabled:
            SCHEDULER.start()
        for hook in STARTUP:
            try:
                await hook()
            except Exception as e:  # one module failing to start must not take the platform down
                log.error("startup hook %s failed: %s", getattr(hook, "__qualname__", hook), e)
        log.info("Unified Trading Platform %s started on %s:%s", __version__, settings.host, settings.port)
        yield
        for hook in reversed(SHUTDOWN):
            try:
                await hook()
            except Exception as e:
                log.warning("shutdown hook failed: %s", e)
        await SCHEDULER.stop()
        from app.jobs.runner import runner
        runner().shutdown()

    app = FastAPI(title="Unified Trading Platform", version=__version__, lifespan=lifespan,
                  docs_url=f"{API_PREFIX}/docs", openapi_url=f"{API_PREFIX}/openapi.json", redoc_url=None)
    install_error_handlers(app)
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
                       allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        token = request_id_var.set(rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["x-request-id"] = rid
        response.headers["x-content-type-options"] = "nosniff"
        if request.url.path.startswith("/api/"):
            response.headers["cache-control"] = "no-store"
            ms = (time.perf_counter() - start) * 1000
            if ms > 2000:
                log.warning("slow request %s %s %.0f ms", request.method, request.url.path, ms)
        return response

    api = APIRouter(prefix=API_PREFIX)
    register_all(app, api)
    app.include_router(api)
    from app.flow.view import router as orderflow_view   # tredye-noti's order-block view (Phase 10)
    app.include_router(orderflow_view)
    from app.api.v1.market import openalgo_router
    app.include_router(openalgo_router)  # /zerodha/callback, /fyers/callback (before the SPA catch-all)
    _mount_frontend(app, settings.frontend_dist)
    return app


def _mount_frontend(app: FastAPI, dist: Path) -> None:
    """Serve the built SPA (production). In development the Vite dev server is used instead."""
    index = dist / "index.html"
    if not index.exists():
        return
    if (dist / "assets").exists():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith(("api/", "ws")):
            from app.core.errors import NotFound
            raise NotFound("Not found")
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index)
