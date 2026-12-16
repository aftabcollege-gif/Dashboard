from datetime import datetime, timezone
from typing import Any, Optional
import psutil
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.api.deps import enforce_permission, enforce_scoped_rate_limit, get_client_ip, get_current_user
from app.core.cache import cache_manager
from app.core.validation import record_form_validation_telemetry
from app.database import get_db
from app.engines.export_engine import export_to_csv_bytes
from app.engines.warehouse import warehouse
from app.models.dashboard import Dashboard, Workspace
from app.models.forms import FormValidationTelemetry
from app.models.identity import AuditLog, User
from app.models.performance import (
    DashboardPerformanceLog,
    QueryExecutionLog,
    SystemErrorLog,
    WidgetPerformanceLog,
)

router = APIRouter(prefix="/monitoring", tags=["Audit & Performance Monitoring"])


class FormValidationTelemetryRequest(BaseModel):
    form_name: str = Field(..., min_length=1, max_length=120)
    route: str = Field(default="", max_length=180)
    field_key: str = Field(default="", max_length=120)
    error_code: str = Field(..., min_length=1, max_length=80)
    source: str = Field(default="client", pattern="^(client|server)$")
    locale: str = Field(default="fa", pattern="^(fa|en)$")


class ClientErrorReportRequest(BaseModel):
    route: str = Field(default="", max_length=240)
    component: str = Field(default="ui", max_length=120)
    error_code: str = Field(default="CLIENT_ERROR", min_length=1, max_length=80)
    status_code: int = Field(default=500, ge=0, le=599)
    request_id: Optional[str] = Field(default=None, max_length=80)
    message: str = Field(default="Unexpected client error", max_length=600)
    details: dict[str, Any] = Field(default_factory=dict)


@router.get("/audit-logs")
def get_audit_logs(
    action: Optional[str] = None,
    status: Optional[str] = None,
    username: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 100,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "admin", "*", "view")
    q = db.query(AuditLog).filter(AuditLog.organization_id == user.organization_id)
    if action:
        q = q.filter(AuditLog.action.ilike(f"%{action}%"))
    if status:
        q = q.filter(AuditLog.status == status)
    if username:
        q = q.filter(AuditLog.username.ilike(f"%{username}%"))
    if search:
        pat = f"%{search}%"
        q = q.filter(
            AuditLog.action.ilike(pat)
            | AuditLog.username.ilike(pat)
            | AuditLog.resource_type.ilike(pat)
        )
    rows = q.order_by(AuditLog.created_at.desc()).limit(min(limit, 500)).all()
    return [
        {
            "id": r.id, "user_id": r.user_id, "username": r.username, "action": r.action,
            "resource_type": r.resource_type, "resource_id": r.resource_id, "status": r.status,
            "ip_address": r.ip_address, "before": r.before_json, "after": r.after_json,
            "details": r.details_json, "created_at": r.created_at,
        }
        for r in rows
    ]


@router.get("/audit-logs/export")
def export_audit_logs_csv(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "view")
    rows = (
        db.query(AuditLog)
        .filter(AuditLog.organization_id == user.organization_id)
        .order_by(AuditLog.created_at.desc())
        .limit(1000)
        .all()
    )
    cols = ["created_at", "username", "action", "resource_type", "resource_id", "status", "ip_address"]
    dicts = [
        {
            "created_at": r.created_at.isoformat(),
            "username": r.username or "",
            "action": r.action,
            "resource_type": r.resource_type,
            "resource_id": r.resource_id or "",
            "status": r.status,
            "ip_address": r.ip_address or "",
        }
        for r in rows
    ]
    return Response(
        content=export_to_csv_bytes(cols, dicts),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="security_audit_logs.csv"'},
    )


@router.get("/performance")
def performance_dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "view")
    proc = psutil.Process()

    org_dash_ids = [
        d.id
        for d in db.query(Dashboard.id)
        .join(Workspace, Workspace.id == Dashboard.workspace_id)
        .filter(Workspace.organization_id == user.organization_id)
        .all()
    ]

    if org_dash_ids:
        avg_dash_ms = (
            db.query(func.avg(DashboardPerformanceLog.load_ms))
            .filter(DashboardPerformanceLog.dashboard_id.in_(org_dash_ids))
            .scalar()
            or 0.0
        )
        avg_widget_ms = (
            db.query(func.avg(WidgetPerformanceLog.load_ms))
            .filter(WidgetPerformanceLog.dashboard_id.in_(org_dash_ids))
            .scalar()
            or 0.0
        )
        slowest_widgets = (
            db.query(WidgetPerformanceLog)
            .filter(WidgetPerformanceLog.dashboard_id.in_(org_dash_ids))
            .order_by(WidgetPerformanceLog.load_ms.desc())
            .limit(10)
            .all()
        )
    else:
        avg_dash_ms = 0.0
        avg_widget_ms = 0.0
        slowest_widgets = []

    avg_query_ms = (
        db.query(func.avg(QueryExecutionLog.execution_ms))
        .filter(QueryExecutionLog.organization_id == user.organization_id)
        .scalar()
        or 0.0
    )
    slowest_queries = (
        db.query(QueryExecutionLog)
        .filter(QueryExecutionLog.organization_id == user.organization_id)
        .order_by(QueryExecutionLog.execution_ms.desc())
        .limit(10)
        .all()
    )

    return {
        "system": {
            "cpu_percent": psutil.cpu_percent(interval=None),
            "memory_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
            "warehouse_size_bytes": warehouse.storage_size_bytes(),
        },
        "cache": cache_manager.stats(organization_id=user.organization_id),
        "averages": {
            "dashboard_load_ms": round(float(avg_dash_ms), 2),
            "widget_load_ms": round(float(avg_widget_ms), 2),
            "query_execution_ms": round(float(avg_query_ms), 2),
        },
        "slowest_widgets": [
            {
                "widget_id": w.widget_id, "dashboard_id": w.dashboard_id,
                "load_ms": w.load_ms, "cache_hit": w.cache_hit, "rows_returned": w.rows_returned,
                "created_at": w.created_at,
            }
            for w in slowest_widgets
        ],
        "slowest_queries": [
            {
                "query_hash": q.query_hash, "dataset_id": q.dataset_id,
                "execution_ms": q.execution_ms, "cache_hit": q.cache_hit,
                "rows_returned": q.rows_returned, "status": q.status, "created_at": q.created_at,
            }
            for q in slowest_queries
        ],
    }


@router.post("/cache/invalidate")
def invalidate_system_cache(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "admin", "*", "edit")
    cleared = cache_manager.invalidate_org(user.organization_id)
    return {"cleared_entries": cleared}


@router.post("/form-telemetry")
def log_form_validation_telemetry(
    body: FormValidationTelemetryRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Logs non-sensitive form validation metadata (never accepts or stores field values or PII)."""
    record_form_validation_telemetry(
        db,
        organization_id=user.organization_id,
        user_id=user.id,
        form_name=body.form_name,
        route=body.route,
        field_key=body.field_key,
        error_code=body.error_code,
        source=body.source,
        locale=body.locale,
    )
    return {"recorded": True}


@router.get("/form-telemetry")
def get_form_validation_telemetry(
    limit: int = 100,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "admin", "*", "view")
    rows = (
        db.query(FormValidationTelemetry)
        .filter(FormValidationTelemetry.organization_id == user.organization_id)
        .order_by(FormValidationTelemetry.created_at.desc())
        .limit(max(1, min(int(limit), 300)))
        .all()
    )
    top_counts = (
        db.query(
            FormValidationTelemetry.form_name,
            FormValidationTelemetry.field_key,
            FormValidationTelemetry.error_code,
            func.count(FormValidationTelemetry.id).label("cnt"),
        )
        .filter(FormValidationTelemetry.organization_id == user.organization_id)
        .group_by(
            FormValidationTelemetry.form_name,
            FormValidationTelemetry.field_key,
            FormValidationTelemetry.error_code,
        )
        .order_by(func.count(FormValidationTelemetry.id).desc())
        .limit(20)
        .all()
    )
    return {
        "events": [
            {
                "id": r.id,
                "form_name": r.form_name,
                "route": r.route,
                "field_key": r.field_key,
                "error_code": r.error_code,
                "source": r.source,
                "locale": r.locale,
                "created_at": r.created_at,
            }
            for r in rows
        ],
        "top_errors": [
            {"form_name": f, "field_key": k, "error_code": e, "count": int(c)}
            for f, k, e, c in top_counts
        ],
        "summary": [
            {"form_name": f, "field_key": k, "error_code": e, "total": int(c)}
            for f, k, e, c in top_counts
        ],
    }


@router.post("/client-errors")
def report_client_error(
    body: ClientErrorReportRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit("client_errors", ip=ip, user_id=user.id, ip_limit=60, user_limit=40, window_seconds=60)
    safe_route = (body.route or "").split("?", 1)[0][:240]
    safe_details = {
        str(k)[:48]: str(v)[:200]
        for k, v in (body.details or {}).items()
        if str(k).lower() not in ("token", "password", "cookie", "authorization", "secret")
    }
    safe_details["component"] = (body.component or "ui")[:120]
    row = SystemErrorLog(
        organization_id=user.organization_id,
        user_id=user.id,
        source="frontend",
        error_code=(body.error_code or "CLIENT_ERROR")[:80],
        status_code=int(body.status_code or 500),
        request_id=(body.request_id or getattr(request.state, "request_id", None)),
        route=safe_route,
        method="UI",
        message=(body.message or "Unexpected client error")[:600],
        details_json=safe_details,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {"recorded": True, "id": row.id, "request_id": row.request_id}


@router.get("/errors")
def list_system_errors(
    source: Optional[str] = None,
    resolved: Optional[bool] = None,
    limit: int = 100,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "admin", "*", "view")
    q = db.query(SystemErrorLog).filter(
        (SystemErrorLog.organization_id == user.organization_id) | (SystemErrorLog.organization_id.is_(None))
    )
    if source in ("backend", "frontend"):
        q = q.filter(SystemErrorLog.source == source)
    if resolved is not None:
        q = q.filter(SystemErrorLog.resolved == bool(resolved))
    rows = q.order_by(SystemErrorLog.created_at.desc()).limit(max(1, min(int(limit), 300))).all()
    open_count = (
        db.query(SystemErrorLog)
        .filter(
            (SystemErrorLog.organization_id == user.organization_id) | (SystemErrorLog.organization_id.is_(None)),
            SystemErrorLog.resolved == False,
        )
        .count()
    )
    return {
        "open_count": open_count,
        "items": [
            {
                "id": r.id,
                "source": r.source,
                "error_code": r.error_code,
                "status_code": r.status_code,
                "request_id": r.request_id,
                "route": r.route,
                "method": r.method,
                "message": r.message,
                "details": r.details_json,
                "resolved": r.resolved,
                "resolved_at": r.resolved_at,
                "created_at": r.created_at,
            }
            for r in rows
        ],
    }


@router.post("/errors/{error_id}/resolve")
def resolve_system_error(
    error_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "admin", "*", "edit")
    row = (
        db.query(SystemErrorLog)
        .filter(
            SystemErrorLog.id == error_id,
            (SystemErrorLog.organization_id == user.organization_id) | (SystemErrorLog.organization_id.is_(None)),
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Error log record not found")
    row.resolved = True
    row.resolved_by = user.id
    row.resolved_at = datetime.now(timezone.utc)
    db.commit()
    return {"id": row.id, "resolved": True}
