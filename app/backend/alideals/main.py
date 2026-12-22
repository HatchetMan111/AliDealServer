"""FastAPI-App: Routen, Middleware, Scheduler-Lebenszyklus."""

from __future__ import annotations

import hmac
import logging
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any, Callable

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .api import (
    routes_auth,
    routes_basket,
    routes_capture,
    routes_jobs,
    routes_products,
    routes_settings,
)
from .api.deps import AppState
from .auth import (
    CSRF_COOKIE,
    SESSION_COOKIE,
    ensure_admin,
    load_or_create_secret,
)
from .config import Settings, load_settings
from .db import Database, now_iso, utcnow
from .scheduler import Scheduler
from .services.deals import refresh_captured_offers, run_deal_scan
from .services.watches import check_watchlist
from .sources.aliexpress_api import AliExpressClient

logger = logging.getLogger("alideals")

CSRF_EXEMPT = {"/api/auth/login", "/api/v1/capture", "/api/health"}
STATIC_DIR = Path(__file__).resolve().parent / "static"


def _maintenance(state: AppState) -> dict[str, Any]:
    now = utcnow()
    now_text = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    cutoff_90 = (now - timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cutoff_180 = (now - timedelta(days=180)).strftime("%Y-%m-%dT%H:%M:%SZ")
    cutoff_365 = (now - timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with state.db.connection() as conn:
        coupons = conn.execute(
            "DELETE FROM coupons WHERE expires_at IS NOT NULL AND expires_at < ?",
            (cutoff_90,),
        ).rowcount
        snapshots = conn.execute(
            "DELETE FROM price_snapshots WHERE observed_at < ?", (cutoff_365,)
        ).rowcount
        runs = conn.execute("DELETE FROM job_runs WHERE started_at < ?", (cutoff_90,)).rowcount
        alerts = conn.execute(
            "DELETE FROM alerts WHERE read=1 AND created_at < ?", (cutoff_180,)
        ).rowcount
    return {
        "deleted_coupons": coupons,
        "deleted_snapshots": snapshots,
        "deleted_job_runs": runs,
        "deleted_alerts": alerts,
        "finished_at": now_text,
    }


def _build_handlers(state: AppState) -> dict[str, Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]]:
    def watchlist(payload: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
        return check_watchlist(
            state.db,
            state.engine(),
            state.api_client(),
            payload,
            state.secret_key,
            job_id=job.get("id"),
        )

    def deal_scan(payload: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
        return run_deal_scan(
            state.db,
            state.engine(),
            state.api_client(),
            payload,
            state.secret_key,
            job_id=job.get("id"),
        )

    def capture_refresh(payload: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
        return refresh_captured_offers(state.db, state.engine(), state.api_client(), payload)

    def maintenance(payload: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
        return _maintenance(state)

    return {
        "watchlist": watchlist,
        "deal_scan": deal_scan,
        "capture_refresh": capture_refresh,
        "maintenance": maintenance,
    }


def create_app(
    settings: Settings | None = None,
    *,
    api_client_factory: Callable[[], AliExpressClient | None] | None = None,
    api_client_override: Any = None,
) -> FastAPI:
    settings = settings or load_settings()
    db = Database(settings.db_path)
    secret_key = load_or_create_secret(settings.secret_key_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db.init()
        with db.connection() as conn:
            generated = ensure_admin(conn, settings)
        if generated and not settings.admin_password:
            logger.warning("Admin-Passwort generiert und unter %s gespeichert.", settings.data_dir / "admin-password.txt")
        state = AppState(
            settings=settings,
            db=db,
            secret_key=secret_key,
            scheduler=None,  # type: ignore[arg-type]
            api_client_factory=api_client_factory,
            api_client_override=api_client_override,
        )
        scheduler = Scheduler(db, _build_handlers(state), enabled=settings.scheduler_enabled)
        state.scheduler = scheduler
        app.state.alideals = state
        await scheduler.start()
        try:
            yield
        finally:
            await scheduler.stop()

    app = FastAPI(
        title="AliDeals",
        version=__version__,
        docs_url="/api/docs" if settings.testing else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.testing else None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.alideals = None

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def csrf_and_headers(request: Request, call_next):
        path = request.url.path
        if (
            request.method in {"POST", "PUT", "PATCH", "DELETE"}
            and path.startswith("/api/")
            and path not in CSRF_EXEMPT
        ):
            session_cookie = request.cookies.get(SESSION_COOKIE)
            if session_cookie:
                csrf_cookie = request.cookies.get(CSRF_COOKIE) or ""
                header = request.headers.get("X-CSRF-Token") or ""
                if not csrf_cookie or not header or not hmac.compare_digest(csrf_cookie, header):
                    return JSONResponse(
                        status_code=403,
                        content={"detail": "CSRF-Token fehlt oder ungültig."},
                    )
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.get("/health")
    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__, "time": now_iso()}

    app.include_router(routes_auth.router)
    app.include_router(routes_capture.router)
    app.include_router(routes_products.router)
    app.include_router(routes_basket.router)
    app.include_router(routes_jobs.router)
    app.include_router(routes_settings.router)

    if (STATIC_DIR / "index.html").exists():
        app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="ui")
    else:

        @app.get("/")
        def root_placeholder() -> dict[str, Any]:
            return {
                "name": "AliDeals",
                "version": __version__,
                "message": "Frontend noch nicht gebaut (npm run build). API unter /api.",
            }

    return app


logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
