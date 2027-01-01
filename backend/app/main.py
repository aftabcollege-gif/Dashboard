import logging
import os
import re
import secrets
import signal
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import inspect as sa_inspect, text
from app.api import (
    actions,
    ai,
    auth,
    correlation,
    dashboards,
    data_sources,
    datasets,
    descriptive_builder,
    etl,
    exports,
    forms,
    jobs,
    monitoring,
    org_chart,
    performance_evaluation,
    preferences,
    process_intelligence,
    processes,
    queries,
    security_intelligence,
    themes,
    users_rbac,
)
from app.api.deps import is_https_request
from app.config import settings
from app.database import Base, db_session_scope, engine
from app.engines.scheduler import start_scheduler, stop_scheduler
from app.engines.warehouse import warehouse
from app.models.performance import SystemErrorLog
from app.seed.bootstrap import seed_database
from app.version import (
    API_VERSION,
    APP_NAME,
    APP_VERSION,
    PREVIOUS_VERSION,
    RELEASE_DATE,
    RELEASE_NOTES,
    SCHEMA_HEAD_TARGET,
)

logger = logging.getLogger(__name__)


def _verify_production_schema_at_head() -> None:
    inspector = sa_inspect(engine)
    if not inspector.has_table("organizations") or not inspector.has_table("alembic_version"):
        raise RuntimeError(
            "Database schema is not initialized for production startup. "
            "Run 'alembic upgrade head' before starting the server."
        )
    backend_root = Path(__file__).resolve().parents[1]
    alembic_cfg = AlembicConfig(str(backend_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(backend_root / "alembic"))
    expected_heads = set(ScriptDirectory.from_config(alembic_cfg).get_heads())
    with engine.connect() as conn:
        current_heads = set(MigrationContext.configure(conn).get_current_heads())
    if not current_heads or current_heads != expected_heads:
        raise RuntimeError(
            f"Database schema revision mismatch (current={sorted(current_heads)}, "
            f"expected={sorted(expected_heads)}). Run 'alembic upgrade head' before starting the server."
        )


def _auto_upgrade_dev_schema_if_needed() -> None:
    """In dev/desktop mode, upgrade pre-existing Alembic DBs cleanly to head before create_all."""
    try:
        inspector = sa_inspect(engine)
        if not inspector.has_table("alembic_version"):
            return
        backend_root = Path(__file__).resolve().parents[1]
        alembic_cfg = AlembicConfig(str(backend_root / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(backend_root / "alembic"))
        alembic_cfg.set_main_option("sqlalchemy.url", str(settings.DATABASE_URL))
        expected_heads = set(ScriptDirectory.from_config(alembic_cfg).get_heads())
        with engine.connect() as conn:
            current_heads = set(MigrationContext.configure(conn).get_current_heads())
        if current_heads != expected_heads:
            logger.info(
                "Auto-upgrading dev metadata schema from %s to head %s",
                sorted(current_heads),
                sorted(expected_heads),
            )
            alembic_command.upgrade(alembic_cfg, "head")
    except Exception as exc:
        logger.warning("Dev schema auto-upgrade check skipped/warned: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Enforce secret & data directory checks before booting
    settings.validate_runtime_security()
    # In non-production (or explicit BI_AUTO_CREATE_SCHEMA=1), ensure Layer 1 tables exist.
    # Production deployments must run `alembic upgrade head` prior to booting workers.
    if settings.AUTO_CREATE_SCHEMA:
        _auto_upgrade_dev_schema_if_needed()
        Base.metadata.create_all(bind=engine)
    else:
        _verify_production_schema_at_head()

    # Verify analytical DuckDB warehouse security lock & readiness before accepting traffic
    warehouse.check_readiness()

    # Seed enterprise roles, themes & (in dev/demo mode) demo accounts + dashboards
    with db_session_scope() as db:
        seed_database(db)
    # Start background ETL scheduler (single-leader guarded)
    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()
        warehouse.close()


app = FastAPI(
    title=settings.APP_NAME,
    version=APP_VERSION,
    description="Enterprise BI & Dynamic Dashboard Builder Platform (Data Engine, RBAC, Active Directory, Automated ETL, Analytical Warehouse & Smart Cache)",
    docs_url=None if settings.ENVIRONMENT == "production" else "/docs",
    redoc_url=None if settings.ENVIRONMENT == "production" else "/redoc",
    openapi_url=None if settings.ENVIRONMENT == "production" else "/openapi.json",
    lifespan=lifespan,
)


_SAFE_REQ_ID_RE = re.compile(r"^[A-Za-z0-9_.\-]{6,64}$")


def _get_or_create_request_id(request: Request) -> str:
    existing = getattr(request.state, "request_id", None)
    if existing:
        return str(existing)
    incoming = (request.headers.get("x-request-id") or "").strip()
    req_id = incoming if _SAFE_REQ_ID_RE.match(incoming) else f"req_{uuid.uuid4().hex[:12]}"
    request.state.request_id = req_id
    return req_id


def _persist_system_error(
    request: Request,
    *,
    error_code: str,
    status_code: int,
    message: str,
    details: dict | None = None,
) -> None:
    try:
        req_id = _get_or_create_request_id(request)
        route = (request.url.path or "")[:240]
        method = (request.method or "")[:16]
        org_id = getattr(request.state, "current_org_id", None)
        user_id = getattr(request.state, "current_user_id", None)
        with db_session_scope() as db:
            db.add(
                SystemErrorLog(
                    organization_id=org_id,
                    user_id=user_id,
                    source="backend",
                    error_code=str(error_code)[:80],
                    status_code=int(status_code),
                    request_id=req_id,
                    route=route,
                    method=method,
                    message=str(message)[:800],
                    details_json=details or {},
                )
            )
    except Exception:
        logger.debug("Failed to persist SystemErrorLog entry", exc_info=False)


@app.exception_handler(HTTPException)
async def unified_http_exception_handler(request: Request, exc: HTTPException):
    req_id = _get_or_create_request_id(request)
    code_map = {
        400: "BAD_REQUEST",
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        409: "CONFLICT",
        422: "VALIDATION_ERROR",
        429: "RATE_LIMITED",
    }
    err_code = code_map.get(exc.status_code, f"HTTP_{exc.status_code}")
    if exc.status_code == 401 and "inactivity" in str(exc.detail or "").lower():
        err_code = "SESSION_IDLE_EXPIRED"
    if exc.status_code >= 500:
        _persist_system_error(
            request,
            error_code=err_code,
            status_code=exc.status_code,
            message=str(exc.detail or "Server error"),
        )
    headers = dict(exc.headers or {})
    headers["X-Request-ID"] = req_id
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "detail": exc.detail,
            "error_code": err_code,
            "request_id": req_id,
        },
        headers=headers,
    )


@app.exception_handler(RequestValidationError)
async def structured_validation_exception_handler(request: Request, exc: RequestValidationError):
    req_id = _get_or_create_request_id(request)
    errs = []
    for err in exc.errors():
        loc = err.get("loc") or ()
        field = str(loc[-1]) if loc else "body"
        errs.append(
            {
                "field": field,
                "code": str(err.get("type") or "validation_error"),
                "message": str(err.get("msg") or "Invalid input"),
            }
        )
    return JSONResponse(
        status_code=422,
        content={
            "detail": exc.errors(),
            "errors": errs,
            "error_code": "VALIDATION_ERROR",
            "request_id": req_id,
        },
        headers={"X-Request-ID": req_id},
    )


@app.exception_handler(Exception)
async def sanitized_unhandled_exception_handler(request: Request, exc: Exception):
    req_id = _get_or_create_request_id(request)
    error_id = uuid.uuid4().hex[:12]
    logger.exception(
        "Unhandled server error [%s | %s] on %s %s",
        error_id,
        req_id,
        request.method,
        request.url.path,
        exc_info=exc,
    )
    _persist_system_error(
        request,
        error_code="INTERNAL_SERVER_ERROR",
        status_code=500,
        message=f"Unhandled {type(exc).__name__}",
        details={"error_id": error_id, "exception_type": type(exc).__name__},
    )
    return JSONResponse(
        status_code=500,
        content={
            "detail": "Internal server error",
            "error_id": error_id,
            "error_code": "INTERNAL_SERVER_ERROR",
            "request_id": req_id,
        },
        headers={"X-Request-ID": req_id},
    )


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.get_cors_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-CSRF-Token",
        "X-Setup-Token",
        "X-Desktop-Control-Token",
        "X-Auth-Mode",
        "X-Request-ID",
        "X-Session-Check",
    ],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    req_id = _get_or_create_request_id(request)
    response = await call_next(request)
    response.headers.setdefault("X-Request-ID", req_id)
    path = request.url.path or ""

    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

    # Allow embedding only for public embed routes; block clickjacking everywhere else
    if f"{settings.API_PREFIX}/dashboards/public/" in path:
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    else:
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        )

    if is_https_request(request):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

    if any(
        path.startswith(f"{settings.API_PREFIX}/{seg}")
        for seg in (
            "auth",
            "rbac",
            "queries",
            "data-sources",
            "monitoring",
            "descriptive-builder",
            "process-intelligence",
            "processes",
            "forms",
            "preferences",
            "security-intel",
            "correlation",
            "jobs",
            "actions",
            "performance-evaluation",
            "org-chart",
        )
    ):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        response.headers["Pragma"] = "no-cache"

    return response


@app.get("/health")
def health_check():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        warehouse.check_readiness()
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unhealthy", "service": settings.APP_NAME})
    return {"status": "healthy", "service": settings.APP_NAME}


@app.get(f"{settings.API_PREFIX}/health")
def api_health_check():
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        warehouse.check_readiness()
    except Exception:
        return JSONResponse(status_code=503, content={"status": "unhealthy", "api_version": API_VERSION})
    return {"status": "healthy", "api_version": API_VERSION, "app_version": APP_VERSION}


@app.get(f"{settings.API_PREFIX}/about")
def api_about():
    return {
        "app_name": APP_NAME,
        "version": APP_VERSION,
        "previous_version": PREVIOUS_VERSION,
        "api_version": API_VERSION,
        "release_date": RELEASE_DATE,
        "schema_target": SCHEMA_HEAD_TARGET,
        "environment": settings.ENVIRONMENT,
        "release_notes": RELEASE_NOTES,
    }


@app.post("/_internal/shutdown", include_in_schema=False)
def desktop_graceful_shutdown(x_desktop_control_token: str | None = Header(default=None)):
    expected = os.environ.get("BI_DESKTOP_CONTROL_TOKEN")
    if not expected:
        raise HTTPException(status_code=404, detail="Not found")
    if not x_desktop_control_token or not secrets.compare_digest(x_desktop_control_token, expected):
        raise HTTPException(status_code=403, detail="Forbidden")
    threading.Timer(0.15, lambda: signal.raise_signal(signal.SIGINT)).start()
    return {"status": "shutting_down"}


app.include_router(auth.router, prefix=settings.API_PREFIX)
app.include_router(users_rbac.router, prefix=settings.API_PREFIX)
app.include_router(data_sources.router, prefix=settings.API_PREFIX)
app.include_router(datasets.router, prefix=settings.API_PREFIX)
app.include_router(queries.router, prefix=settings.API_PREFIX)
app.include_router(dashboards.router, prefix=settings.API_PREFIX)
app.include_router(descriptive_builder.router, prefix=settings.API_PREFIX)
app.include_router(themes.router, prefix=settings.API_PREFIX)
app.include_router(etl.router, prefix=settings.API_PREFIX)
app.include_router(ai.router, prefix=settings.API_PREFIX)
app.include_router(exports.router, prefix=settings.API_PREFIX)
app.include_router(monitoring.router, prefix=settings.API_PREFIX)
app.include_router(org_chart.router, prefix=settings.API_PREFIX)
app.include_router(process_intelligence.router, prefix=settings.API_PREFIX)
app.include_router(security_intelligence.router, prefix=settings.API_PREFIX)
app.include_router(correlation.router, prefix=settings.API_PREFIX)
app.include_router(jobs.router, prefix=settings.API_PREFIX)
app.include_router(actions.router, prefix=settings.API_PREFIX)
app.include_router(processes.router, prefix=settings.API_PREFIX)
app.include_router(forms.router, prefix=settings.API_PREFIX)
app.include_router(preferences.router, prefix=settings.API_PREFIX)
app.include_router(performance_evaluation.router, prefix=settings.API_PREFIX)
