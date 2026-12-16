from datetime import datetime, timezone
import json
import re
from typing import Any, Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import enforce_permission, get_client_ip, get_current_user
from app.core.audit import record_audit
from app.core.tenant import get_data_source_for_org, get_dataset_for_org
from app.database import SessionLocal, get_db
from app.engines.connectors import validate_readonly_sql
from app.engines.job_runner import create_job, launch_background_job
from app.engines.security_classifier import THREAT_CATEGORIES
from app.engines.security_intelligence import (
    SECURITY_CONNECTOR_CATALOG,
    STANDARD_SECURITY_14_FIELDS,
    classify_security_dataset,
    enforce_collector_retention,
    evaluate_security_alerts,
    extract_security_items_from_upload,
    get_security_overview,
    ingest_security_batch,
    inspect_security_source,
    list_available_security_sources,
    preview_security_upload_file,
    query_security_events_page,
    suggest_security_field_mapping,
    sync_security_source_connection,
    triage_security_alert,
    update_incident_lifecycle,
)
from app.engines.vulnerability_engine import ensure_default_cve_catalog, scan_asset_exposures
from app.models.identity import User
from app.models.intelligence import (
    SecurityAlert,
    SecurityAssetExposure,
    SecurityClassificationRule,
    SecurityCollector,
    SecurityDataSourceConnection,
    SecurityIncident,
    SecurityUnparsedEvent,
    SecurityVulnerability,
)
from app.models.performance import BackgroundJob

router = APIRouter(prefix="/security-intel", tags=["Security Log Intelligence"])


class CollectorCreate(BaseModel):
    name: str
    source_type: str = "syslog_security_jsonl"
    retention_days: int = Field(90, ge=1, le=3650)
    default_timezone: str = "UTC"
    config_json: dict[str, Any] = Field(default_factory=dict)


class SecurityBatchIngestRequest(BaseModel):
    collector_id: str
    source_name: str = "api_batch"
    items: list[Any] = Field(default_factory=list)


class IncidentCreateRequest(BaseModel):
    title: str
    description: str = ""
    severity: str = "medium"
    alert_ids: list[str] = Field(default_factory=list)
    recommended_action_fa: str = ""
    rollback_plan_fa: str = "بازگردانی دستی تنظیمات قبلی پس از تایید تیم عملیات"


class IncidentApproveRequest(BaseModel):
    human_approved: bool
    approval_note: str = ""
    rollback_plan_fa: Optional[str] = None
    new_status: Optional[str] = None


@router.get("/connectors")
def list_security_connectors(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "security_log", "*", "view")
    return {
        "connectors": SECURITY_CONNECTOR_CATALOG,
        "policy_note_fa": "فقط کانکتورهایی که برچسب پیاده‌سازی‌شده و آزمایش‌شده دارند فعال هستند؛ سایر کانکتورها به‌صورت شفاف در وضعیت طرح‌شده (نیازمند زیرساخت) نمایش داده می‌شوند.",
    }


@router.get("/collectors")
def list_collectors(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "security_log", "*", "view")
    rows = (
        db.query(SecurityCollector)
        .filter(SecurityCollector.organization_id == user.organization_id)
        .order_by(SecurityCollector.created_at.desc())
        .all()
    )
    return [
        {
            "id": c.id,
            "name": c.name,
            "source_type": c.source_type,
            "status": c.status,
            "retention_days": c.retention_days,
            "default_timezone": c.default_timezone,
            "last_run_at": c.last_run_at.isoformat() if c.last_run_at else None,
            "events_ingested": c.events_ingested,
            "events_deduplicated": c.events_deduplicated,
            "events_unparsed": c.events_unparsed,
            "retry_count": c.retry_count,
            "last_error": c.last_error,
        }
        for c in rows
    ]


@router.post("/collectors")
def create_collector(
    body: CollectorCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "ingest", ip_address=get_client_ip(request))
    if body.source_type != "syslog_security_jsonl":
        raise HTTPException(
            status_code=400,
            detail=f"کانکتور '{body.source_type}' در حال حاضر در وضعیت طرح‌شده و آزمایش‌نشده است (نیازمند زیرساخت).",
        )
    col = SecurityCollector(
        organization_id=user.organization_id,
        name=body.name,
        source_type=body.source_type,
        status="active",
        retention_days=body.retention_days,
        default_timezone=body.default_timezone,
        config_json=body.config_json,
        created_by=user.id,
    )
    db.add(col)
    db.commit()
    record_audit(
        db, user.organization_id, "security_collector_created", "security_collector",
        resource_id=col.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
    )
    return {"id": col.id, "name": col.name, "source_type": col.source_type, "status": col.status}


@router.post("/ingest/batch")
def ingest_batch_events(
    body: SecurityBatchIngestRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "ingest", ip_address=get_client_ip(request))
    col = (
        db.query(SecurityCollector)
        .filter(
            SecurityCollector.id == body.collector_id,
            SecurityCollector.organization_id == user.organization_id,
        )
        .first()
    )
    if not col:
        raise HTTPException(status_code=404, detail="Collector not found")
    try:
        res = ingest_security_batch(db, user.organization_id, col, body.items, source_name=body.source_name)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    record_audit(
        db, user.organization_id, "security_batch_ingested", "security_collector",
        resource_id=col.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"ingested": res["ingested"], "dedup": res["deduplicated"], "unparsed": res["unparsed_quarantined"]},
    )
    return res


@router.post("/ingest/file/preview")
async def preview_log_file_upload(
    request: Request,
    file: UploadFile = File(...),
    sheet_name: Optional[str] = Form(None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "ingest", ip_address=get_client_ip(request))
    raw_bytes = await file.read()
    if len(raw_bytes) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="حداکثر حجم فایل ۵۰ مگابایت است")
    try:
        return preview_security_upload_file(raw_bytes, file.filename or "upload.log", sheet_name=sheet_name)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"خطا در خواندن فایل ورودی: {exc}")


@router.post("/ingest/file")
async def ingest_log_file(
    request: Request,
    collector_id: str = Form(...),
    file: UploadFile = File(...),
    mapping_json: Optional[str] = Form(None),
    sheet_name: Optional[str] = Form(None),
    async_mode: bool = Form(False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "ingest", ip_address=get_client_ip(request))
    col = (
        db.query(SecurityCollector)
        .filter(
            SecurityCollector.id == collector_id,
            SecurityCollector.organization_id == user.organization_id,
        )
        .first()
    )
    if not col:
        raise HTTPException(status_code=404, detail="Collector not found")
    raw_bytes = await file.read()
    if len(raw_bytes) > 50 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="حداکثر حجم فایل ۵۰ مگابایت است")

    mapping: Optional[dict[str, str]] = None
    if mapping_json:
        try:
            loaded_m = json.loads(mapping_json)
            if isinstance(loaded_m, dict):
                mapping = {str(k): str(v) for k, v in loaded_m.items() if v}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"ساختار mapping_json معتبر نیست: {exc}")

    try:
        items = extract_security_items_from_upload(
            raw_bytes,
            file.filename or "upload.log",
            mapping=mapping,
            sheet_name=sheet_name,
            max_rows=50000,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    if async_mode or len(items) > 5000:
        job = create_job(
            db,
            organization_id=user.organization_id,
            job_type="security_file_ingest",
            title=f"درون‌ریزی فایل امنیتی ({file.filename or 'upload.log'})",
            total_items=len(items),
            created_by=user.id,
            metadata={"collector_id": col.id, "filename": file.filename or "upload.log"},
        )
        job_id = job.id
        org_id = user.organization_id
        col_id = col.id
        src_name = file.filename or "upload.log"

        def _bg_ingest(_jid: str, progress_cb) -> dict[str, Any]:
            bg_db = SessionLocal()
            try:
                bg_col = (
                    bg_db.query(SecurityCollector)
                    .filter(SecurityCollector.id == col_id, SecurityCollector.organization_id == org_id)
                    .first()
                )
                if not bg_col:
                    raise ValueError("Collector not found during background ingest")
                total = len(items)
                agg = {
                    "collector_id": col_id,
                    "received": total,
                    "ingested": 0,
                    "deduplicated": 0,
                    "unparsed_quarantined": 0,
                    "status": "active",
                }
                for i in range(0, total, 2500):
                    chunk = items[i : i + 2500]
                    part = ingest_security_batch(bg_db, org_id, bg_col, chunk, source_name=src_name, max_items=2500)
                    agg["ingested"] += int(part.get("ingested") or 0)
                    agg["deduplicated"] += int(part.get("deduplicated") or 0)
                    agg["unparsed_quarantined"] += int(part.get("unparsed_quarantined") or 0)
                    agg["status"] = part.get("status", agg["status"])
                    progress_cb(min(i + len(chunk), total), total, "ingesting")
                try:
                    evaluate_security_alerts(bg_db, org_id)
                except Exception:
                    pass
                return agg
            finally:
                bg_db.close()

        launch_background_job(job_id, _bg_ingest)
        record_audit(
            db, user.organization_id, "security_file_ingest_queued", "security_collector",
            resource_id=col.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
            details={"filename": file.filename, "records": len(items), "job_id": job_id},
        )
        return {"queued": True, "job_id": job_id, "received": len(items), "status": "queued"}

    res = ingest_security_batch(db, user.organization_id, col, items, source_name=file.filename or "upload.log")
    record_audit(
        db, user.organization_id, "security_file_ingested", "security_collector",
        resource_id=col.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"filename": file.filename, "ingested": res["ingested"], "unparsed": res["unparsed_quarantined"]},
    )
    return res


@router.post("/collectors/{collector_id}/enforce-retention")
def run_collector_retention(
    collector_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "ingest", ip_address=get_client_ip(request))
    col = (
        db.query(SecurityCollector)
        .filter(SecurityCollector.id == collector_id, SecurityCollector.organization_id == user.organization_id)
        .first()
    )
    if not col:
        raise HTTPException(status_code=404, detail="Collector not found")
    purged = enforce_collector_retention(db, user.organization_id, col)
    record_audit(
        db, user.organization_id, "security_retention_purged", "security_collector",
        resource_id=col.id, user_id=user.id, username=user.username, details={"purged": purged},
    )
    return {"collector_id": col.id, "purged_events": purged}


@router.get("/overview")
def security_overview(
    hours: int = Query(168, ge=1, le=8760),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "view")
    return get_security_overview(db, user.organization_id, hours=hours)


@router.get("/events")
def list_security_events(
    action: Optional[str] = Query(None),
    severity: Optional[str] = Query(None),
    username: Optional[str] = Query(None),
    hostname: Optional[str] = Query(None),
    src_ip: Optional[str] = Query(None),
    threat_category: Optional[str] = Query(None),
    threat_status: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "view")
    return query_security_events_page(
        db, user, action=action, severity=severity, username=username, hostname=hostname, src_ip=src_ip,
        threat_category=threat_category, threat_status=threat_status, limit=limit, offset=offset
    )


@router.get("/unparsed")
def list_unparsed_events(
    limit: int = Query(50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "view")
    # Strict independent permission required for raw quarantined lines!
    enforce_permission(db, user, "security_log", "*", "view_raw")
    rows = (
        db.query(SecurityUnparsedEvent)
        .filter(SecurityUnparsedEvent.organization_id == user.organization_id)
        .order_by(SecurityUnparsedEvent.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": r.id,
            "collector_id": r.collector_id,
            "source_name": r.source_name,
            "line_number": r.line_number,
            "raw_line": r.raw_line,
            "parse_error": r.parse_error,
            "status": r.status,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/alerts/evaluate")
def run_alert_evaluation(
    request: Request,
    zscore_threshold: float = Query(2.0, ge=1.0, le=10.0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "manage_alerts", ip_address=get_client_ip(request))
    alerts = evaluate_security_alerts(db, user.organization_id, zscore_threshold=zscore_threshold)
    record_audit(
        db, user.organization_id, "security_alerts_evaluated", "security_alert",
        user_id=user.id, username=user.username, details={"created_alerts": len(alerts)},
    )
    return {"created": alerts, "count": len(alerts)}


@router.get("/alerts")
def list_security_alerts(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "view")
    rows = (
        db.query(SecurityAlert)
        .filter(SecurityAlert.organization_id == user.organization_id)
        .order_by(SecurityAlert.created_at.desc())
        .limit(100)
        .all()
    )
    return [
        {
            "id": a.id,
            "title": a.title,
            "severity": a.severity,
            "observed_value": a.observed_value,
            "baseline_value": a.baseline_value,
            "baseline_stddev": a.baseline_stddev,
            "delta_value": a.delta_value,
            "sample_count": a.sample_count,
            "window_start": a.window_start.isoformat() if a.window_start else None,
            "window_end": a.window_end.isoformat() if a.window_end else None,
            "evidence": a.evidence_json,
            "limitations_fa": a.limitations_fa,
            "status": a.status,
            "tier": a.tier,
            "duplicate_count": a.duplicate_count,
            "false_positive": a.false_positive,
            "false_positive_reason": a.false_positive_reason,
            "notes": a.notes_json,
            "escalated_at": a.escalated_at.isoformat() if a.escalated_at else None,
        }
        for a in rows
    ]


class AlertTriageRequest(BaseModel):
    action: str  # acknowledge | false_positive | escalate_tier2 | resolve | add_note
    note: str = ""
    false_positive_reason: str = ""
    create_incident_on_escalate: bool = True


@router.post("/alerts/{alert_id}/triage")
def triage_alert_endpoint(
    alert_id: str,
    body: AlertTriageRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "manage_alerts", ip_address=get_client_ip(request))
    al = (
        db.query(SecurityAlert)
        .filter(SecurityAlert.id == alert_id, SecurityAlert.organization_id == user.organization_id)
        .first()
    )
    if not al:
        raise HTTPException(status_code=404, detail="Alert not found")
    try:
        res = triage_security_alert(
            db, al, user,
            action=body.action,
            note=body.note,
            false_positive_reason=body.false_positive_reason,
            create_incident_on_escalate=body.create_incident_on_escalate,
        )
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    record_audit(
        db, user.organization_id, f"security_alert_{body.action}", "security_alert",
        resource_id=al.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"tier": res["tier"], "status": res["status"], "false_positive": res["false_positive"]},
    )
    return res


@router.get("/incidents")
def list_incidents(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "security_log", "*", "view")
    rows = (
        db.query(SecurityIncident)
        .filter(SecurityIncident.organization_id == user.organization_id)
        .order_by(SecurityIncident.created_at.desc())
        .limit(100)
        .all()
    )
    return [
        {
            "id": i.id,
            "title": i.title,
            "description": i.description,
            "severity": i.severity,
            "status": i.status,
            "alert_ids": i.alert_ids_json,
            "recommended_action_fa": i.recommended_action_fa,
            "human_approved": i.human_approved,
            "approved_by": i.approved_by,
            "approved_at": i.approved_at.isoformat() if i.approved_at else None,
            "approval_note": i.approval_note,
            "rollback_plan_fa": i.rollback_plan_fa,
            "resolution_note": i.resolution_note,
            "mtta_minutes": i.mtta_minutes,
            "mttr_minutes": i.mttr_minutes,
            "blast_radius": i.blast_radius_json,
            "hypothesis_notes_fa": i.hypothesis_notes_fa,
            "final_report_fa": i.final_report_fa,
            "evidence": i.evidence_json,
            "timeline": i.timeline_json,
            "created_at": i.created_at.isoformat() if i.created_at else None,
        }
        for i in rows
    ]


@router.post("/incidents")
def create_incident(
    body: IncidentCreateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "manage_incidents", ip_address=get_client_ip(request))
    inc = SecurityIncident(
        organization_id=user.organization_id,
        title=body.title,
        description=body.description,
        severity=body.severity,
        status="open",
        alert_ids_json=body.alert_ids,
        recommended_action_fa=body.recommended_action_fa or "بررسی دستی توسط تحلیلگر امنیتی (بدون اقدام مسدودسازی خودکار)",
        human_approved=False,
        rollback_plan_fa=body.rollback_plan_fa,
        created_by=user.id,
    )
    db.add(inc)
    db.commit()
    record_audit(
        db, user.organization_id, "security_incident_created", "security_incident",
        resource_id=inc.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
    )
    return {"id": inc.id, "status": inc.status, "human_approved": inc.human_approved}


@router.post("/incidents/{incident_id}/approve")
def approve_incident_recommendation(
    incident_id: str,
    body: IncidentApproveRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "manage_incidents", ip_address=get_client_ip(request))
    inc = (
        db.query(SecurityIncident)
        .filter(SecurityIncident.id == incident_id, SecurityIncident.organization_id == user.organization_id)
        .first()
    )
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    inc.human_approved = bool(body.human_approved)
    inc.approved_by = user.id if body.human_approved else None
    inc.approved_at = datetime.now(timezone.utc) if body.human_approved else None
    inc.approval_note = body.approval_note or ""
    if body.rollback_plan_fa:
        inc.rollback_plan_fa = body.rollback_plan_fa
    if body.new_status and body.new_status in ("open", "triaging", "contained_proposal", "resolved", "closed"):
        inc.status = body.new_status
    elif body.human_approved and inc.status == "open":
        inc.status = "triaging"
    db.commit()
    record_audit(
        db, user.organization_id, "security_incident_human_approval", "security_incident",
        resource_id=inc.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"human_approved": inc.human_approved, "status": inc.status, "note": inc.approval_note},
    )
    return {
        "id": inc.id,
        "status": inc.status,
        "human_approved": inc.human_approved,
        "approved_by": inc.approved_by,
        "rollback_plan_fa": inc.rollback_plan_fa,
        "execution_mode_note_fa": "پلتفرم تنها توصیه و ثبت تایید انسانی انجام می‌دهد؛ هیچ دستور مسدودسازی خودکار در شبکه/فایروال اجرا نمی‌شود.",
    }


class IncidentLifecycleUpdate(BaseModel):
    status: Optional[str] = None
    hypothesis_notes_fa: Optional[str] = None
    final_report_fa: Optional[str] = None
    resolution_note: Optional[str] = None
    evidence_item: Optional[dict[str, Any]] = None


@router.post("/incidents/{incident_id}/lifecycle")
def update_incident_lifecycle_endpoint(
    incident_id: str,
    body: IncidentLifecycleUpdate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "manage_incidents", ip_address=get_client_ip(request))
    inc = (
        db.query(SecurityIncident)
        .filter(SecurityIncident.id == incident_id, SecurityIncident.organization_id == user.organization_id)
        .first()
    )
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    res = update_incident_lifecycle(
        db, inc, user,
        status=body.status,
        hypothesis_notes_fa=body.hypothesis_notes_fa,
        final_report_fa=body.final_report_fa,
        evidence_item=body.evidence_item,
        resolution_note=body.resolution_note,
    )
    record_audit(
        db, user.organization_id, "security_incident_lifecycle_updated", "security_incident",
        resource_id=inc.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"status": res["status"], "mtta_minutes": res["mtta_minutes"], "mttr_minutes": res["mttr_minutes"]},
    )
    return res


class ClassificationRuleCreate(BaseModel):
    rule_kind: str = "status_map"  # status_map | category_map
    name: str
    pattern: str
    target_value: str
    severity_override: Optional[str] = None
    priority: int = 100
    is_active: bool = True


@router.get("/classification-rules")
def list_classification_rules(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "view")
    rows = (
        db.query(SecurityClassificationRule)
        .filter(SecurityClassificationRule.organization_id == user.organization_id)
        .order_by(SecurityClassificationRule.priority.asc(), SecurityClassificationRule.created_at.desc())
        .all()
    )
    return {
        "categories": THREAT_CATEGORIES,
        "rules": [
            {
                "id": r.id,
                "rule_kind": r.rule_kind,
                "name": r.name,
                "pattern": r.pattern,
                "target_value": r.target_value,
                "severity_override": r.severity_override,
                "priority": r.priority,
                "is_active": r.is_active,
            }
            for r in rows
        ],
    }


@router.post("/classification-rules")
def create_classification_rule(
    body: ClassificationRuleCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "manage_alerts", ip_address=get_client_ip(request))
    try:
        re.compile(body.pattern)
    except re.error as exc:
        raise HTTPException(status_code=400, detail=f"Invalid regex pattern: {exc}")
    rule = SecurityClassificationRule(
        organization_id=user.organization_id,
        rule_kind=body.rule_kind if body.rule_kind in ("status_map", "category_map") else "status_map",
        name=body.name.strip() or "قانون سفارشی",
        pattern=body.pattern,
        target_value=body.target_value.strip(),
        severity_override=body.severity_override,
        priority=max(1, min(1000, int(body.priority))),
        is_active=body.is_active,
        created_by=user.id,
    )
    db.add(rule)
    db.commit()
    db.refresh(rule)
    record_audit(
        db, user.organization_id, "security_classification_rule_created", "security_classification_rule",
        resource_id=rule.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
    )
    return {
        "id": rule.id,
        "rule_kind": rule.rule_kind,
        "name": rule.name,
        "pattern": rule.pattern,
        "target_value": rule.target_value,
        "severity_override": rule.severity_override,
        "priority": rule.priority,
        "is_active": rule.is_active,
    }


@router.delete("/classification-rules/{rule_id}")
def delete_classification_rule(
    rule_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "manage_alerts", ip_address=get_client_ip(request))
    r = (
        db.query(SecurityClassificationRule)
        .filter(
            SecurityClassificationRule.id == rule_id,
            SecurityClassificationRule.organization_id == user.organization_id,
        )
        .first()
    )
    if not r:
        raise HTTPException(status_code=404, detail="Classification rule not found")
    db.delete(r)
    db.commit()
    return {"status": "deleted"}


class DatasetClassifyBody(BaseModel):
    text_column: Optional[str] = None
    limit: int = 500


@router.post("/classify-dataset/{dataset_id}")
def classify_uploaded_security_dataset(
    dataset_id: str,
    body: DatasetClassifyBody = DatasetClassifyBody(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ds = get_dataset_for_org(db, dataset_id, user.organization_id)
    enforce_permission(db, user, "dataset", ds.id, "view")
    enforce_permission(db, user, "security_log", "*", "view")
    return classify_security_dataset(db, ds, user, text_column=body.text_column, limit=body.limit)


class VulnerabilityCreate(BaseModel):
    cve_id: str
    software_product: str
    affected_version_pattern: str = ".*"
    cvss_score: float = Field(7.5, ge=0.0, le=10.0)
    severity: str = "high"
    summary: str = ""


@router.get("/vulnerabilities")
def list_vulnerabilities(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "view")
    ensure_default_cve_catalog(db)
    rows = db.query(SecurityVulnerability).order_by(SecurityVulnerability.cvss_score.desc()).limit(200).all()
    return [
        {
            "id": v.id,
            "cve_id": v.cve_id,
            "software_product": v.software_product,
            "affected_version_pattern": v.affected_version_pattern,
            "cvss_score": v.cvss_score,
            "severity": v.severity,
            "summary": v.summary,
            "source": v.source,
        }
        for v in rows
    ]


@router.post("/vulnerabilities")
def upsert_vulnerability(
    body: VulnerabilityCreate,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "manage_alerts", ip_address=get_client_ip(request))
    try:
        re.compile(body.affected_version_pattern)
    except re.error as exc:
        raise HTTPException(status_code=400, detail=f"Invalid version regex: {exc}")
    cve = body.cve_id.strip().upper()
    row = db.query(SecurityVulnerability).filter(SecurityVulnerability.cve_id == cve).first()
    if not row:
        row = SecurityVulnerability(cve_id=cve, source="org_custom_catalog")
        db.add(row)
    row.software_product = body.software_product.strip().lower()
    row.affected_version_pattern = body.affected_version_pattern
    row.cvss_score = float(body.cvss_score)
    row.severity = body.severity
    row.summary = body.summary
    db.commit()
    db.refresh(row)
    return {"id": row.id, "cve_id": row.cve_id, "cvss_score": row.cvss_score}


@router.post("/exposures/scan")
def scan_exposures_endpoint(
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "manage_alerts", ip_address=get_client_ip(request))
    res = scan_asset_exposures(db, user.organization_id)
    record_audit(
        db, user.organization_id, "security_asset_exposures_scanned", "security_asset_exposure",
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details=res,
    )
    return res


@router.get("/exposures")
def list_exposures_endpoint(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "view")
    rows = (
        db.query(SecurityAssetExposure)
        .filter(SecurityAssetExposure.organization_id == user.organization_id)
        .order_by(SecurityAssetExposure.cvss_score.desc(), SecurityAssetExposure.related_event_count.desc())
        .limit(250)
        .all()
    )
    return [
        {
            "id": e.id,
            "asset_name": e.asset_name,
            "software_name": e.software_name,
            "software_version": e.software_version,
            "cve_id": e.cve_id,
            "cvss_score": e.cvss_score,
            "risk_level": e.risk_level,
            "remediation_status": e.remediation_status,
            "notes": e.notes,
            "related_event_count": e.related_event_count,
            "detected_at": e.detected_at.isoformat() if e.detected_at else None,
        }
        for e in rows
    ]


class ExposureStatusBody(BaseModel):
    remediation_status: str  # open | mitigated | patched | accepted_risk


@router.post("/exposures/{exposure_id}/status")
def update_exposure_status(
    exposure_id: str,
    body: ExposureStatusBody,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "manage_alerts", ip_address=get_client_ip(request))
    row = (
        db.query(SecurityAssetExposure)
        .filter(
            SecurityAssetExposure.id == exposure_id,
            SecurityAssetExposure.organization_id == user.organization_id,
        )
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Exposure not found")
    if body.remediation_status not in ("open", "mitigated", "patched", "accepted_risk"):
        raise HTTPException(status_code=400, detail="Invalid remediation_status")
    row.remediation_status = body.remediation_status
    db.commit()
    return {"id": row.id, "remediation_status": row.remediation_status}


class SourceInspectBody(BaseModel):
    source_mode: str = Field(..., pattern="^(online_db|offline_dataset)$")
    data_source_id: Optional[str] = None
    dataset_id: Optional[str] = None
    table_or_view: str = ""
    sql_query: str = ""
    preview_limit: int = Field(25, ge=1, le=100)


class SourceConnectionCreateBody(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    source_mode: str = Field(..., pattern="^(online_db|offline_dataset)$")
    source_category: str = Field(default="database", pattern="^(database|excel_csv|siem|firewall|antivirus|api|other)$")
    data_source_id: Optional[str] = None
    dataset_id: Optional[str] = None
    table_or_view: str = ""
    sql_query: str = ""
    sheet_name: str = ""
    field_mapping: dict[str, str] = Field(default_factory=dict)
    mapping_confidence: dict[str, float] = Field(default_factory=dict)
    is_active: bool = True


class SourceConnectionUpdateBody(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=200)
    source_category: Optional[str] = Field(default=None, pattern="^(database|excel_csv|siem|firewall|antivirus|api|other)$")
    table_or_view: Optional[str] = None
    sql_query: Optional[str] = None
    sheet_name: Optional[str] = None
    field_mapping: Optional[dict[str, str]] = None
    mapping_confidence: Optional[dict[str, float]] = None
    is_active: Optional[bool] = None


def _serialize_source_connection(c: SecurityDataSourceConnection) -> dict[str, Any]:
    return {
        "id": c.id,
        "name": c.name,
        "source_mode": c.source_mode,
        "source_category": c.source_category,
        "data_source_id": c.data_source_id,
        "dataset_id": c.dataset_id,
        "table_or_view": c.table_or_view,
        "sql_query": c.sql_query,
        "sheet_name": c.sheet_name,
        "field_mapping": c.field_mapping_json or {},
        "mapping_confidence": c.mapping_confidence_json or {},
        "provenance": c.provenance_json or {},
        "status": c.status,
        "is_active": c.is_active,
        "is_deleted": c.is_deleted,
        "deleted_at": c.deleted_at.isoformat() if c.deleted_at else None,
        "last_synced_at": c.last_synced_at.isoformat() if c.last_synced_at else None,
        "last_synced_count": c.last_synced_count,
        "last_error": c.last_error,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


@router.get("/field-schema")
def get_security_field_schema(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "security_log", "*", "view")
    return {
        "standard_fields": STANDARD_SECURITY_14_FIELDS,
        "total_fields": len(STANDARD_SECURITY_14_FIELDS),
    }


@router.get("/available-sources")
def get_available_security_sources(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "security_log", "*", "view")
    return list_available_security_sources(db, user)


@router.post("/source-connections/inspect")
def inspect_security_data_source(
    body: SourceInspectBody,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "ingest")
    try:
        return inspect_security_source(
            db,
            user,
            source_mode=body.source_mode,
            data_source_id=body.data_source_id,
            dataset_id=body.dataset_id,
            table_or_view=body.table_or_view,
            sql_query=body.sql_query,
            preview_limit=body.preview_limit,
        )
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe))
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"خطا در بازرسی منبع داده: {exc}")


@router.get("/source-connections")
def list_security_source_connections(
    include_deleted: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "view")
    q = db.query(SecurityDataSourceConnection).filter(
        SecurityDataSourceConnection.organization_id == user.organization_id
    )
    if not include_deleted:
        q = q.filter(SecurityDataSourceConnection.is_deleted == False)
    rows = q.order_by(SecurityDataSourceConnection.updated_at.desc()).all()
    return [_serialize_source_connection(c) for c in rows]


@router.post("/source-connections")
def create_security_source_connection(
    body: SourceConnectionCreateBody,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "ingest", ip_address=get_client_ip(request))
    if body.source_mode == "online_db":
        if not body.data_source_id:
            raise HTTPException(status_code=422, detail="برای حالت آنلاین انتخاب DataSource الزامی است.")
        src = get_data_source_for_org(db, body.data_source_id, user.organization_id)
        enforce_permission(db, user, "data_source", src.id, "view")
        if (body.sql_query or "").strip():
            st = (src.source_type or "").lower()
            dialect = (
                "sqlite" if st == "sqlite"
                else "postgres" if st == "postgresql"
                else "mysql" if st in ("mysql", "mariadb")
                else "duckdb"
            )
            try:
                validate_readonly_sql(body.sql_query.strip(), dialect=dialect)
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"کوئری فقط باید خواندنی (SELECT) باشد: {exc}")
    else:
        if not body.dataset_id:
            raise HTTPException(status_code=422, detail="برای حالت آفلاین انتخاب دیتاست الزامی است.")
        ds = get_dataset_for_org(db, body.dataset_id, user.organization_id)
        enforce_permission(db, user, "dataset", ds.id, "view")

    if not body.field_mapping.get("timestamp"):
        raise HTTPException(status_code=422, detail="نگاشت فیلد اجباری «زمان رویداد (timestamp)» الزامی است.")

    valid_keys = {f["key"] for f in STANDARD_SECURITY_14_FIELDS}
    clean_map = {k: str(v).strip() for k, v in body.field_mapping.items() if k in valid_keys and str(v).strip()}
    clean_conf = {k: float(v) for k, v in body.mapping_confidence.items() if k in valid_keys}

    conn = SecurityDataSourceConnection(
        organization_id=user.organization_id,
        name=body.name.strip(),
        source_mode=body.source_mode,
        source_category=body.source_category,
        data_source_id=body.data_source_id if body.source_mode == "online_db" else None,
        dataset_id=body.dataset_id if body.source_mode == "offline_dataset" else None,
        table_or_view=body.table_or_view.strip(),
        sql_query=body.sql_query.strip(),
        sheet_name=body.sheet_name.strip(),
        field_mapping_json=clean_map,
        mapping_confidence_json=clean_conf,
        provenance_json={"source_mode": body.source_mode, "source_category": body.source_category},
        status="configured",
        is_active=body.is_active,
        created_by=user.id,
    )
    db.add(conn)
    db.commit()
    db.refresh(conn)
    record_audit(
        db, user.organization_id, "security_source_connection_created", "security_data_source_connection",
        resource_id=conn.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"source_mode": conn.source_mode, "mapped_fields": len(clean_map)},
    )
    return _serialize_source_connection(conn)


@router.put("/source-connections/{conn_id}")
def update_security_source_connection(
    conn_id: str,
    body: SourceConnectionUpdateBody,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "ingest", ip_address=get_client_ip(request))
    conn = (
        db.query(SecurityDataSourceConnection)
        .filter(
            SecurityDataSourceConnection.id == conn_id,
            SecurityDataSourceConnection.organization_id == user.organization_id,
        )
        .first()
    )
    if not conn or conn.is_deleted:
        raise HTTPException(status_code=404, detail="اتصال منبع داده امنیتی یافت نشد.")

    before_state = {"name": conn.name, "field_mapping": conn.field_mapping_json, "is_active": conn.is_active}
    if body.name is not None:
        conn.name = body.name.strip()
    if body.source_category is not None:
        conn.source_category = body.source_category
    if body.table_or_view is not None:
        conn.table_or_view = body.table_or_view.strip()
    if body.sql_query is not None:
        if body.sql_query.strip() and conn.source_mode == "online_db" and conn.data_source_id:
            src = get_data_source_for_org(db, conn.data_source_id, user.organization_id)
            st = (src.source_type or "").lower()
            dialect = (
                "sqlite" if st == "sqlite"
                else "postgres" if st == "postgresql"
                else "mysql" if st in ("mysql", "mariadb")
                else "duckdb"
            )
            try:
                validate_readonly_sql(body.sql_query.strip(), dialect=dialect)
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"کوئری فقط باید خواندنی باشد: {exc}")
        conn.sql_query = body.sql_query.strip()
    if body.sheet_name is not None:
        conn.sheet_name = body.sheet_name.strip()
    if body.field_mapping is not None:
        if not body.field_mapping.get("timestamp"):
            raise HTTPException(status_code=422, detail="فیلد اجباری timestamp قابل حذف نیست.")
        valid_keys = {f["key"] for f in STANDARD_SECURITY_14_FIELDS}
        conn.field_mapping_json = {
            k: str(v).strip() for k, v in body.field_mapping.items() if k in valid_keys and str(v).strip()
        }
    if body.mapping_confidence is not None:
        valid_keys = {f["key"] for f in STANDARD_SECURITY_14_FIELDS}
        conn.mapping_confidence_json = {
            k: float(v) for k, v in body.mapping_confidence.items() if k in valid_keys
        }
    if body.is_active is not None:
        conn.is_active = body.is_active

    db.commit()
    db.refresh(conn)
    after_state = {"name": conn.name, "field_mapping": conn.field_mapping_json, "is_active": conn.is_active}
    record_audit(
        db, user.organization_id, "security_source_connection_updated", "security_data_source_connection",
        resource_id=conn.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        before_state=before_state, after_state=after_state,
    )
    return _serialize_source_connection(conn)


@router.delete("/source-connections/{conn_id}")
def soft_delete_security_source_connection(
    conn_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "ingest", ip_address=get_client_ip(request))
    conn = (
        db.query(SecurityDataSourceConnection)
        .filter(
            SecurityDataSourceConnection.id == conn_id,
            SecurityDataSourceConnection.organization_id == user.organization_id,
        )
        .first()
    )
    if not conn or conn.is_deleted:
        raise HTTPException(status_code=404, detail="اتصال منبع داده امنیتی یافت نشد.")
    conn.is_deleted = True
    conn.is_active = False
    conn.deleted_at = datetime.now(timezone.utc)
    conn.status = "disabled"
    db.commit()
    record_audit(
        db, user.organization_id, "security_source_connection_deleted", "security_data_source_connection",
        resource_id=conn.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"name": conn.name, "soft_delete": True},
    )
    return {"id": conn.id, "is_deleted": True, "status": "deleted"}


@router.post("/source-connections/{conn_id}/restore")
def restore_security_source_connection(
    conn_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "ingest", ip_address=get_client_ip(request))
    conn = (
        db.query(SecurityDataSourceConnection)
        .filter(
            SecurityDataSourceConnection.id == conn_id,
            SecurityDataSourceConnection.organization_id == user.organization_id,
        )
        .first()
    )
    if not conn:
        raise HTTPException(status_code=404, detail="اتصال منبع داده امنیتی یافت نشد.")
    conn.is_deleted = False
    conn.is_active = True
    conn.deleted_at = None
    conn.status = "configured"
    db.commit()
    db.refresh(conn)
    record_audit(
        db, user.organization_id, "security_source_connection_restored", "security_data_source_connection",
        resource_id=conn.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
    )
    return _serialize_source_connection(conn)


@router.post("/source-connections/{conn_id}/sync")
def sync_security_source_connection_endpoint(
    conn_id: str,
    request: Request,
    max_rows: int = Query(5000, ge=1, le=25000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    enforce_permission(db, user, "security_log", "*", "ingest", ip_address=get_client_ip(request))
    conn = (
        db.query(SecurityDataSourceConnection)
        .filter(
            SecurityDataSourceConnection.id == conn_id,
            SecurityDataSourceConnection.organization_id == user.organization_id,
            SecurityDataSourceConnection.is_deleted == False,
        )
        .first()
    )
    if not conn:
        raise HTTPException(status_code=404, detail="اتصال منبع داده امنیتی یافت نشد.")
    try:
        res = sync_security_source_connection(db, user, conn, max_rows=max_rows)
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe))
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve))
    record_audit(
        db, user.organization_id, "security_source_connection_synced", "security_data_source_connection",
        resource_id=conn.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={
            "source_mode": res["source_mode"],
            "ingested": res["ingested"],
            "deduplicated": res["deduplicated"],
            "unparsed_quarantined": res["unparsed_quarantined"],
        },
    )
    return res

