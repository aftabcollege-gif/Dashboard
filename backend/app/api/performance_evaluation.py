from __future__ import annotations

import io
import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import enforce_permission, enforce_scoped_rate_limit, get_client_ip, get_current_user
from app.core.audit import record_audit
from app.core.cache import cache_manager
from app.core.permissions import permission_resolver
from app.engines.process_contract import norm_py_text as norm_persian_text
from app.database import get_db
from app.engines.export_engine import (
    export_to_csv_bytes,
    export_to_excel_bytes,
    export_to_pdf_bytes,
)
from app.engines.performance_evaluation import (
    get_active_perf_config,
    get_bottlenecks_and_overdue,
    get_comparison_analytics,
    get_deputy_dashboard,
    get_drill_records,
    get_executive_report,
    get_individual_dashboard,
    get_office_dashboard,
    get_perf_eval_filter_options,
    list_perf_eval_datasets,
    register_perf_eval_dataset,
    resolve_perf_dataset,
    resolve_perf_field_mapping,
    resolve_user_perf_scope,
)
from app.engines.warehouse import sanitize_identifier
from app.models.identity import User
from app.models.performance_eval import (
    PerfEvalAlertRule,
    PerfEvalAlertState,
    PerfEvalAppeal,
    PerfEvalConfigVersion,
    PerfEvalOrgAssignment,
    PerfEvalSavedPreset,
    PerfEvalScopeBinding,
)

router = APIRouter(prefix="/performance-evaluation", tags=["Performance Evaluation"])


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------
class PerfFiltersPayload(BaseModel):
    dataset_id: Optional[str] = None
    time_basis: str = "entered_at"
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    deputies: list[str] = Field(default_factory=list)
    offices: list[str] = Field(default_factory=list)
    assignees: list[str] = Field(default_factory=list)
    org_posts: list[str] = Field(default_factory=list)
    processes: list[str] = Field(default_factory=list)
    steps: list[str] = Field(default_factory=list)
    activity_types: list[str] = Field(default_factory=list)
    status: str = "all"
    person: Optional[str] = None
    office: Optional[str] = None
    deputy: Optional[str] = None


class CompareRequest(BaseModel):
    dataset_id: Optional[str] = None
    scenario: str = "offices"  # persons | offices | deputies | person_vs_office | office_vs_deputy | two_periods | self_vs_peer
    targets: list[str] = Field(default_factory=list)
    filters: PerfFiltersPayload = Field(default_factory=PerfFiltersPayload)
    period_a: Optional[dict[str, str]] = None
    period_b: Optional[dict[str, str]] = None


class BottlenecksRequest(BaseModel):
    dataset_id: Optional[str] = None
    filters: PerfFiltersPayload = Field(default_factory=PerfFiltersPayload)
    bucket: Optional[str] = None
    page: int = 1
    page_size: int = 25


class DrillRecordsRequest(BaseModel):
    dataset_id: Optional[str] = None
    filters: PerfFiltersPayload = Field(default_factory=PerfFiltersPayload)
    metric_filter: Optional[str] = None
    page: int = 1
    page_size: int = 25


class ExportRequest(BaseModel):
    dataset_id: Optional[str] = None
    section: str = "individual"  # individual | office | deputy | bottlenecks | executive | compare
    format: str = "excel"  # excel | pdf | csv
    filters: PerfFiltersPayload = Field(default_factory=PerfFiltersPayload)
    scenario: str = "offices"
    targets: list[str] = Field(default_factory=list)


class UpdateConfigRequest(BaseModel):
    dataset_id: Optional[str] = None
    changelog: str = ""
    field_mapping: Optional[dict[str, Optional[str]]] = None
    weights: Optional[dict[str, float]] = None
    thresholds: Optional[dict[str, Any]] = None
    working_calendar: Optional[dict[str, Any]] = None
    office_to_deputy_map: Optional[dict[str, str]] = None
    status_mapping: Optional[dict[str, str]] = None
    completion_rule: Optional[dict[str, Any]] = None


class AlertRuleCreateRequest(BaseModel):
    dataset_id: Optional[str] = None
    code: str
    title_fa: str
    metric_key: str
    operator: str = "gt"
    threshold_value: float
    severity: str = "warning"
    is_enabled: bool = True


class AlertStateUpdateRequest(BaseModel):
    signal_fingerprint: str
    status: str = "acknowledged"  # acknowledged | resolved | dismissed
    note: str = ""


class AppealCreateRequest(BaseModel):
    dataset_id: Optional[str] = None
    entity_type: str  # individual | office | deputy | case
    entity_name: str
    object_id: Optional[str] = None
    period_label: Optional[str] = None
    reason_category: str = "other"
    description: str


class AppealReviewRequest(BaseModel):
    status: str  # under_review | approved_adjusted_note | rejected
    review_note: str = ""


class PresetCreateRequest(BaseModel):
    page_key: str
    name: str
    is_default: bool = False
    config_json: dict[str, Any] = Field(default_factory=dict)


class OrgAssignmentCreateRequest(BaseModel):
    assignee_name: str
    org_post: Optional[str] = None
    office_name: str
    deputy_name: Optional[str] = None
    valid_from: str
    valid_to: Optional[str] = None


class ScopeBindingUpdateRequest(BaseModel):
    role_level: str = "regular_user"
    assignee_aliases: list[str] = Field(default_factory=list)
    allowed_offices: list[str] = Field(default_factory=list)
    allowed_deputies: list[str] = Field(default_factory=list)
    mask_individual_names: bool = False


def _handle_engine_call(db: Session, user: User, request: Request, action_name: str, fn):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit("perf_eval_read", ip=ip, user_id=user.id, org_id=user.organization_id, ip_limit=240, user_limit=180)
    try:
        return fn()
    except PermissionError as exc:
        record_audit(
            db,
            user.organization_id,
            f"perf_eval_{action_name}_denied",
            "perf_eval",
            status="denied",
            user_id=user.id,
            username=user.username,
            ip_address=ip,
            details={"reason": str(exc)},
        )
        db.commit()
        raise HTTPException(status_code=403, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _require_perf_eval_access(sc) -> None:
    if not any([
        sc.can_view_self,
        sc.can_view_office,
        sc.can_view_deputy,
        sc.can_view_org,
        sc.can_compare,
        sc.can_view_bottlenecks,
        sc.can_view_executive,
        sc.can_manage_settings,
        sc.can_submit_appeal,
        sc.can_review_appeal,
    ]):
        raise HTTPException(status_code=403, detail="دسترسی به ماژول ارزیابی عملکرد مجاز نیست.")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@router.get("/scope")
def get_my_scope(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    sc = resolve_user_perf_scope(db, user)
    _require_perf_eval_access(sc)
    return {
        "user_id": sc.user_id,
        "username": sc.username,
        "role_level": sc.role_level,
        "allowed_deputies": sc.allowed_deputies,
        "allowed_offices": sc.allowed_offices,
        "allowed_assignees": sc.allowed_assignees,
        "mask_individual_names": sc.mask_individual_names,
        "capabilities": {
            "can_view_self": sc.can_view_self,
            "can_view_office": sc.can_view_office,
            "can_view_deputy": sc.can_view_deputy,
            "can_view_org": sc.can_view_org,
            "can_compare": sc.can_compare,
            "can_view_bottlenecks": sc.can_view_bottlenecks,
            "can_view_executive": sc.can_view_executive,
            "can_view_raw": sc.can_view_raw,
            "can_export": sc.can_export,
            "can_manage_settings": sc.can_manage_settings,
            "can_submit_appeal": sc.can_submit_appeal,
            "can_review_appeal": sc.can_review_appeal,
        },
    }


@router.post("/filter-options")
def filter_options(
    body: PerfFiltersPayload,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_perf_eval_access(resolve_user_perf_scope(db, user))
    return _handle_engine_call(
        db, user, request, "filter_options",
        lambda: get_perf_eval_filter_options(db, user, dataset_id=body.dataset_id, filters=body.model_dump()),
    )


@router.post("/individual")
def individual_dashboard(
    body: PerfFiltersPayload,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    res = _handle_engine_call(
        db, user, request, "individual",
        lambda: get_individual_dashboard(db, user, dataset_id=body.dataset_id, filters=body.model_dump()),
    )
    record_audit(
        db, user.organization_id, "perf_eval_individual_viewed", "perf_eval",
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"person": res.get("entity", {}).get("person"), "time_basis": body.time_basis},
    )
    db.commit()
    return res


@router.post("/office")
def office_dashboard(
    body: PerfFiltersPayload,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    res = _handle_engine_call(
        db, user, request, "office",
        lambda: get_office_dashboard(db, user, dataset_id=body.dataset_id, filters=body.model_dump()),
    )
    record_audit(
        db, user.organization_id, "perf_eval_office_viewed", "perf_eval",
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"office": res.get("entity", {}).get("office_name"), "time_basis": body.time_basis},
    )
    db.commit()
    return res


@router.post("/deputy")
def deputy_dashboard(
    body: PerfFiltersPayload,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    res = _handle_engine_call(
        db, user, request, "deputy",
        lambda: get_deputy_dashboard(db, user, dataset_id=body.dataset_id, filters=body.model_dump()),
    )
    record_audit(
        db, user.organization_id, "perf_eval_deputy_viewed", "perf_eval",
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"deputy": res.get("entity", {}).get("deputy_name"), "time_basis": body.time_basis},
    )
    db.commit()
    return res


@router.post("/compare")
def compare_performance(
    body: CompareRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _handle_engine_call(
        db, user, request, "compare",
        lambda: get_comparison_analytics(
            db,
            user,
            dataset_id=body.dataset_id or body.filters.dataset_id,
            scenario=body.scenario,
            targets=body.targets,
            filters=body.filters.model_dump(),
            period_a=body.period_a,
            period_b=body.period_b,
        ),
    )


@router.post("/bottlenecks")
def bottlenecks_and_overdue(
    body: BottlenecksRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _handle_engine_call(
        db, user, request, "bottlenecks",
        lambda: get_bottlenecks_and_overdue(
            db,
            user,
            dataset_id=body.dataset_id or body.filters.dataset_id,
            filters=body.filters.model_dump(),
            bucket=body.bucket,
            page=body.page,
            page_size=body.page_size,
        ),
    )


@router.post("/executive-report")
def executive_report(
    body: PerfFiltersPayload,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _handle_engine_call(
        db, user, request, "executive_report",
        lambda: get_executive_report(db, user, dataset_id=body.dataset_id, filters=body.model_dump()),
    )


@router.post("/drill-records")
def drill_records(
    body: DrillRecordsRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    res = _handle_engine_call(
        db, user, request, "drill_raw",
        lambda: get_drill_records(
            db,
            user,
            dataset_id=body.dataset_id or body.filters.dataset_id,
            filters=body.filters.model_dump(),
            metric_filter=body.metric_filter,
            page=body.page,
            page_size=body.page_size,
        ),
    )
    record_audit(
        db, user.organization_id, "perf_eval_drill_raw", "perf_eval",
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"metric_filter": body.metric_filter, "total": res.get("total"), "page": body.page},
    )
    db.commit()
    return res


@router.post("/export")
def export_perf_eval(
    body: ExportRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_export:
        raise HTTPException(status_code=403, detail="مجوز خروجی گرفتن از گزارش برای شما فعال نیست.")

    f_dict = body.filters.model_dump()
    ds_id = body.dataset_id or body.filters.dataset_id

    def _run():
        if body.section == "office":
            return get_office_dashboard(db, user, dataset_id=ds_id, filters=f_dict)
        if body.section == "deputy":
            return get_deputy_dashboard(db, user, dataset_id=ds_id, filters=f_dict)
        if body.section == "bottlenecks":
            return get_bottlenecks_and_overdue(db, user, dataset_id=ds_id, filters=f_dict, page=1, page_size=100)
        if body.section == "executive":
            return get_executive_report(db, user, dataset_id=ds_id, filters=f_dict)
        if body.section == "compare":
            return get_comparison_analytics(db, user, dataset_id=ds_id, scenario=body.scenario, targets=body.targets, filters=f_dict)
        return get_individual_dashboard(db, user, dataset_id=ds_id, filters=f_dict)

    data = _handle_engine_call(db, user, request, "export", _run)
    dq = data.get("data_quality") or {}
    meta_lines = [
        f"مبنای زمانی: {f_dict.get('time_basis', 'entered_at')} | بازه: {f_dict.get('date_from') or 'ابتدا'} تا {f_dict.get('date_to') or 'انتها'}",
        f"صادرکننده: {user.username} ({scope.role_level})",
    ]
    if dq.get("historical_attribution_limited"):
        meta_lines.append(f"هشدار شفافیت: {dq.get('historical_attribution_note')}")

    sheets: list[dict[str, Any]] = []
    if body.section == "individual":
        kpis = data.get("kpis") or {}
        sheets.append({
            "name": "شاخص‌های فرد",
            "columns": ["metric", "value"],
            "column_labels": {"metric": "شاخص", "value": "مقدار"},
            "rows": [{"metric": k, "value": v} for k, v in kpis.items()],
        })
        sheets.append({
            "name": "تفکیک گام‌ها",
            "columns": ["process_name", "step_name", "activity_count", "unique_cases", "finished_cases", "in_progress_cases", "avg_wait_hours", "median_wait_hours", "avg_sla_hours", "sla_breach_pct"],
            "column_labels": {
                "process_name": "فرایند", "step_name": "گام", "activity_count": "تعداد فعالیت",
                "unique_cases": "پرونده یکتا", "finished_cases": "خاتمه یافته", "in_progress_cases": "درگردش",
                "avg_wait_hours": "میانگین انتظار", "median_wait_hours": "میانه انتظار",
                "avg_sla_hours": "استاندارد", "sla_breach_pct": "درصد عبور از استاندارد",
            },
            "rows": data.get("detail_table") or [],
            "formula_totals": {"activity_count": "SUM", "avg_wait_hours": "AVERAGE"},
        })
    elif body.section == "office":
        sheets.append({
            "name": "عملکرد کارکنان دفتر",
            "columns": ["assignee_name", "org_post", "activity_count", "unique_cases", "in_progress_cases", "finished_cases", "avg_wait_hours", "sla_compliance_pct", "overdue_active_count", "perf_score"],
            "column_labels": {
                "assignee_name": "نام فرد", "org_post": "سمت", "activity_count": "فعالیت",
                "unique_cases": "پرونده یکتا", "in_progress_cases": "درگردش", "finished_cases": "خاتمه یافته",
                "avg_wait_hours": "میانگین انتظار", "sla_compliance_pct": "رعایت SLA %",
                "overdue_active_count": "معوق جاری", "perf_score": "امتیاز ۰-۱۰۰",
            },
            "rows": data.get("staff_matrix") or [],
            "formula_totals": {"activity_count": "SUM", "perf_score": "AVERAGE"},
        })
    elif body.section == "deputy":
        sheets.append({
            "name": "عملکرد دفاتر معاونت",
            "columns": ["office_name", "active_staff", "activity_count", "unique_cases", "avg_wait_hours", "sla_compliance_pct", "overdue_active_count", "delay_share_pct", "perf_score"],
            "column_labels": {
                "office_name": "دفتر", "active_staff": "کارکنان", "activity_count": "فعالیت",
                "unique_cases": "پرونده یکتا", "avg_wait_hours": "میانگین انتظار",
                "sla_compliance_pct": "رعایت SLA %", "overdue_active_count": "معوق",
                "delay_share_pct": "سهم تاخیر %", "perf_score": "امتیاز ۰-۱۰۰",
            },
            "rows": data.get("offices_table") or [],
            "formula_totals": {"activity_count": "SUM", "perf_score": "AVERAGE"},
        })
    elif body.section == "bottlenecks":
        sheets.append({
            "name": "پرونده‌های معوق",
            "columns": ["object_id", "process_name", "step_name", "assignee_name", "office_name", "entered_at_jalali", "calendar_dwell_hours", "working_dwell_hours", "sla_hours", "bucket_label_fa"],
            "column_labels": {
                "object_id": "کد پرونده", "process_name": "فرایند", "step_name": "گام",
                "assignee_name": "فرد", "office_name": "دفتر", "entered_at_jalali": "ورود شمسی",
                "calendar_dwell_hours": "توقف تقویمی (ساعت)", "working_dwell_hours": "توقف کاری (ساعت)",
                "sla_hours": "استاندارد", "bucket_label_fa": "وضعیت تاخیر",
            },
            "rows": (data.get("overdue_cases") or {}).get("items") or [],
        })
        sheets.append({
            "name": "گلوگاه گام‌ها",
            "columns": ["process_name", "step_name", "activity_count", "median_wait_hours", "avg_sla_hours", "sla_breach_pct", "overdue_active_count"],
            "rows": data.get("step_bottlenecks") or [],
        })
    elif body.section == "compare":
        sheets.append({
            "name": "جدول مقایسه",
            "columns": ["label", "activity_count", "unique_cases", "completion_rate_pct", "avg_wait_hours", "median_wait_hours", "p90_wait_hours", "sla_compliance_pct", "overdue_active_count", "perf_score"],
            "rows": data.get("items") or [],
        })
    else:
        sheets.append({
            "name": "یافته‌های هوشمند مدیریتی",
            "columns": ["category", "severity", "scope_label", "title_fa", "evidence_summary_fa"],
            "column_labels": {"category": "دسته", "severity": "شدت", "scope_label": "محدوده", "title_fa": "عنوان", "evidence_summary_fa": "شواهد عددی"},
            "rows": data.get("signals") or [],
        })

    record_audit(
        db, user.organization_id, "perf_eval_exported", "perf_eval",
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"section": body.section, "format": body.format, "filters": f_dict},
    )
    db.commit()

    title_fa = f"گزارش ارزیابی عملکرد سازمانی — {body.section}"
    if body.format == "pdf":
        pdf_bytes = export_to_pdf_bytes(title_fa, "گزارش پشتیبان تصمیم مدیریتی", sheets, metadata_lines=meta_lines)
        return StreamingResponse(
            io.BytesIO(pdf_bytes),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="perf_eval_{body.section}.pdf"'},
        )
    if body.format == "csv":
        s0 = sheets[0]
        csv_bytes = export_to_csv_bytes(s0["columns"], s0["rows"])
        return StreamingResponse(
            io.BytesIO(csv_bytes),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="perf_eval_{body.section}.csv"'},
        )

    xlsx_bytes = export_to_excel_bytes(title_fa, sheets, metadata_lines=meta_lines, rtl=True)
    return StreamingResponse(
        io.BytesIO(xlsx_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="perf_eval_{body.section}.xlsx"'},
    )


# ---------------------------------------------------------------------------
# Settings, Mappings, Alert Rules, Appeals, Presets, Org History & Scopes
# ---------------------------------------------------------------------------
@router.get("/settings")
def get_settings(
    dataset_id: Optional[str] = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scope = resolve_user_perf_scope(db, user)
    ds = resolve_perf_dataset(db, user.organization_id, dataset_id)
    cfg = get_active_perf_config(db, user.organization_id, ds.id)
    mp = resolve_perf_field_mapping(db, ds, cfg)
    rules = db.query(PerfEvalAlertRule).filter(PerfEvalAlertRule.organization_id == user.organization_id).all()
    history = (
        db.query(PerfEvalConfigVersion)
        .filter(PerfEvalConfigVersion.organization_id == user.organization_id)
        .order_by(PerfEvalConfigVersion.version_number.desc())
        .limit(20)
        .all()
    )
    return {
        "can_manage": scope.can_manage_settings,
        "dataset": {"id": ds.id, "name": ds.name, "warehouse_table": ds.warehouse_table},
        "active_config": cfg,
        "detected_mapping": mp,
        "alert_rules": [
            {
                "id": r.id, "code": r.code, "title_fa": r.title_fa, "metric_key": r.metric_key,
                "operator": r.operator, "threshold_value": r.threshold_value, "severity": r.severity, "is_enabled": r.is_enabled,
            }
            for r in rules
        ],
        "config_history": [
            {"id": h.id, "version_number": h.version_number, "changelog": h.changelog, "is_active": h.is_active, "created_at": h.created_at}
            for h in history
        ],
    }


@router.put("/settings")
def update_settings(
    body: UpdateConfigRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_manage_settings:
        raise HTTPException(status_code=403, detail="فقط مدیر سیستم مجاز به تغییر تنظیمات امتیازدهی و نگاشت است.")

    cur_cfg = get_active_perf_config(db, user.organization_id, body.dataset_id)
    next_ver = int(cur_cfg.get("version_number") or 0) + 1

    # Deactivate old active configs at same scope
    q_old = db.query(PerfEvalConfigVersion).filter(
        PerfEvalConfigVersion.organization_id == user.organization_id,
        PerfEvalConfigVersion.is_active == True,
    )
    if body.dataset_id:
        q_old = q_old.filter(PerfEvalConfigVersion.dataset_id == body.dataset_id)
    else:
        q_old = q_old.filter(PerfEvalConfigVersion.dataset_id == None)  # noqa: E711
    q_old.update({"is_active": False})

    new_weights = body.weights if body.weights is not None else cur_cfg["weights"]
    if sum(max(0.0, float(v)) for v in new_weights.values()) <= 0:
        raise HTTPException(status_code=400, detail="مجموع وزن مؤلفه‌های امتیازدهی باید بزرگ‌تر از صفر باشد.")

    new_cfg = PerfEvalConfigVersion(
        organization_id=user.organization_id,
        dataset_id=body.dataset_id,
        version_number=next_ver,
        is_active=True,
        changelog=body.changelog or f"به‌روزرسانی نسخه {next_ver}",
        created_by=user.id,
        field_mapping_json=body.field_mapping if body.field_mapping is not None else cur_cfg["field_mapping"],
        weights_json=new_weights,
        thresholds_json=body.thresholds if body.thresholds is not None else cur_cfg["thresholds"],
        working_calendar_json=body.working_calendar if body.working_calendar is not None else cur_cfg["working_calendar"],
        office_to_deputy_map_json=body.office_to_deputy_map if body.office_to_deputy_map is not None else cur_cfg["office_to_deputy_map"],
        status_mapping_json=body.status_mapping if body.status_mapping is not None else cur_cfg["status_mapping"],
        completion_rule_json=body.completion_rule if body.completion_rule is not None else cur_cfg["completion_rule"],
    )
    db.add(new_cfg)
    cache_manager.invalidate_org(user.organization_id)
    record_audit(
        db, user.organization_id, "perf_eval_config_updated", "perf_eval",
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        before_state=cur_cfg, after_state={"version": next_ver, "weights": new_weights},
    )
    db.commit()
    return {"status": "updated", "version_number": next_ver, "id": new_cfg.id}


@router.post("/alert-rules")
def create_alert_rule(
    body: AlertRuleCreateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_manage_settings:
        raise HTTPException(status_code=403, detail="فقط مدیر سیستم مجاز به مدیریت قوانین هشدار است.")
    r = PerfEvalAlertRule(
        organization_id=user.organization_id,
        dataset_id=body.dataset_id,
        code=body.code.strip().upper()[:80],
        title_fa=body.title_fa.strip()[:240],
        metric_key=body.metric_key,
        operator=body.operator,
        threshold_value=float(body.threshold_value),
        severity=body.severity,
        is_enabled=body.is_enabled,
        created_by=user.id,
    )
    db.add(r)
    cache_manager.invalidate_org(user.organization_id)
    record_audit(db, user.organization_id, "perf_eval_alert_rule_created", "perf_eval", resource_id=r.id, user_id=user.id, username=user.username, ip_address=get_client_ip(request))
    db.commit()
    return {"id": r.id, "code": r.code}


@router.delete("/alert-rules/{rule_id}")
def delete_alert_rule(
    rule_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_manage_settings:
        raise HTTPException(status_code=403, detail="دسترسی غیرمجاز")
    r = db.query(PerfEvalAlertRule).filter(PerfEvalAlertRule.id == rule_id, PerfEvalAlertRule.organization_id == user.organization_id).first()
    if not r:
        raise HTTPException(status_code=404, detail="قانون یافت نشد")
    db.delete(r)
    cache_manager.invalidate_org(user.organization_id)
    db.commit()
    return {"status": "deleted"}


@router.post("/alerts/state")
def update_alert_state(
    body: AlertStateUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scope = resolve_user_perf_scope(db, user)
    if scope.role_level == "report_viewer":
        raise HTTPException(status_code=403, detail="ناظر مجاز به تغییر وضعیت هشدار نیست.")
    st = (
        db.query(PerfEvalAlertState)
        .filter(PerfEvalAlertState.organization_id == user.organization_id, PerfEvalAlertState.signal_fingerprint == body.signal_fingerprint)
        .first()
    )
    if not st:
        st = PerfEvalAlertState(
            organization_id=user.organization_id,
            signal_fingerprint=body.signal_fingerprint,
            status=body.status,
            note=body.note,
            resolved_by=user.id,
        )
        db.add(st)
    else:
        st.status = body.status
        st.note = body.note
        st.resolved_by = user.id
        st.resolved_at = datetime.now(timezone.utc)
    record_audit(
        db, user.organization_id, "perf_eval_alert_resolved", "perf_eval",
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"fingerprint": body.signal_fingerprint, "status": body.status},
    )
    db.commit()
    return {"status": st.status, "signal_fingerprint": st.signal_fingerprint}


# ---------------------------------------------------------------------------
# Human Review & Appeals Workflow
# ---------------------------------------------------------------------------
@router.get("/appeals")
def list_appeals(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    scope = resolve_user_perf_scope(db, user)
    q = db.query(PerfEvalAppeal).filter(PerfEvalAppeal.organization_id == user.organization_id)
    if scope.role_level == "regular_user":
        q = q.filter(PerfEvalAppeal.submitted_by_user_id == user.id)
    rows = q.order_by(PerfEvalAppeal.created_at.desc()).limit(100).all()
    return [
        {
            "id": a.id,
            "entity_type": a.entity_type,
            "entity_name": a.entity_name,
            "object_id": a.object_id,
            "period_label": a.period_label,
            "reason_category": a.reason_category,
            "description": a.description,
            "submitted_by_username": a.submitted_by_username,
            "status": a.status,
            "reviewer_username": a.reviewer_username,
            "review_note": a.review_note,
            "created_at": a.created_at,
            "reviewed_at": a.reviewed_at,
        }
        for a in rows
    ]


@router.post("/appeals")
def create_appeal(
    body: AppealCreateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_submit_appeal:
        raise HTTPException(status_code=403, detail="مجوز ثبت درخواست بازنگری فعال نیست.")
    a = PerfEvalAppeal(
        organization_id=user.organization_id,
        dataset_id=body.dataset_id,
        entity_type=body.entity_type,
        entity_name=norm_persian_text(body.entity_name),
        object_id=body.object_id,
        period_label=body.period_label,
        reason_category=body.reason_category,
        description=body.description.strip(),
        submitted_by_user_id=user.id,
        submitted_by_username=user.username,
        status="open",
    )
    db.add(a)
    db.flush()
    record_audit(
        db, user.organization_id, "perf_eval_appeal_created", "perf_eval_appeal", resource_id=a.id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"entity_type": a.entity_type, "entity_name": a.entity_name, "reason": a.reason_category},
    )
    db.commit()
    return {"id": a.id, "status": a.status}


@router.patch("/appeals/{appeal_id}")
def review_appeal(
    appeal_id: str,
    body: AppealReviewRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_review_appeal:
        raise HTTPException(status_code=403, detail="فقط مدیران مجاز به داوری و پاسخگویی به درخواست‌های بازنگری هستند.")
    a = db.query(PerfEvalAppeal).filter(PerfEvalAppeal.id == appeal_id, PerfEvalAppeal.organization_id == user.organization_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="درخواست بازنگری یافت نشد.")
    a.status = body.status
    a.review_note = body.review_note
    a.reviewer_user_id = user.id
    a.reviewer_username = user.username
    a.reviewed_at = datetime.now(timezone.utc)
    record_audit(
        db, user.organization_id, "perf_eval_appeal_reviewed", "perf_eval_appeal", resource_id=a.id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"status": a.status},
    )
    db.commit()
    return {"id": a.id, "status": a.status}


# ---------------------------------------------------------------------------
# Saved Personal Filter & Layout Presets (§4.3)
# ---------------------------------------------------------------------------
@router.get("/presets")
def list_presets(page_key: Optional[str] = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(PerfEvalSavedPreset).filter(
        PerfEvalSavedPreset.organization_id == user.organization_id,
        PerfEvalSavedPreset.user_id == user.id,
    )
    if page_key:
        q = q.filter(PerfEvalSavedPreset.page_key == page_key)
    rows = q.order_by(PerfEvalSavedPreset.updated_at.desc()).all()
    return [
        {"id": p.id, "page_key": p.page_key, "name": p.name, "is_default": p.is_default, "config_json": p.config_json}
        for p in rows
    ]


@router.post("/presets")
def save_preset(body: PresetCreateRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.is_default:
        db.query(PerfEvalSavedPreset).filter(
            PerfEvalSavedPreset.organization_id == user.organization_id,
            PerfEvalSavedPreset.user_id == user.id,
            PerfEvalSavedPreset.page_key == body.page_key,
        ).update({"is_default": False})
    p = PerfEvalSavedPreset(
        organization_id=user.organization_id,
        user_id=user.id,
        page_key=body.page_key,
        name=body.name.strip()[:160],
        is_default=body.is_default,
        config_json=body.config_json,
    )
    db.add(p)
    db.commit()
    return {"id": p.id, "name": p.name, "is_default": p.is_default}


@router.delete("/presets/{preset_id}")
def delete_preset(preset_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    p = db.query(PerfEvalSavedPreset).filter(
        PerfEvalSavedPreset.id == preset_id,
        PerfEvalSavedPreset.organization_id == user.organization_id,
        PerfEvalSavedPreset.user_id == user.id,
    ).first()
    if not p:
        raise HTTPException(status_code=404, detail="پیش‌تنظیم یافت نشد.")
    db.delete(p)
    db.commit()
    return {"status": "deleted"}


# ---------------------------------------------------------------------------
# Historical Org Attribution & User Scope Bindings (Admin)
# ---------------------------------------------------------------------------
@router.get("/org-assignments")
def list_org_assignments(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_manage_settings:
        raise HTTPException(status_code=403, detail="فقط مدیر سیستم مجاز است.")
    rows = db.query(PerfEvalOrgAssignment).filter(PerfEvalOrgAssignment.organization_id == user.organization_id).order_by(PerfEvalOrgAssignment.valid_from.desc()).all()
    return [
        {
            "id": a.id, "assignee_name": a.assignee_name, "org_post": a.org_post,
            "office_name": a.office_name, "deputy_name": a.deputy_name,
            "valid_from": a.valid_from, "valid_to": a.valid_to, "source": a.source,
        }
        for a in rows
    ]


@router.post("/org-assignments")
def create_org_assignment(body: OrgAssignmentCreateRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_manage_settings:
        raise HTTPException(status_code=403, detail="فقط مدیر سیستم مجاز است.")
    from app.core.validation import parse_flexible_date
    vf = parse_flexible_date(body.valid_from)
    if not vf:
        raise HTTPException(status_code=400, detail="تاریخ شروع نامعتبر است.")
    vt = parse_flexible_date(body.valid_to) if body.valid_to else None
    a = PerfEvalOrgAssignment(
        organization_id=user.organization_id,
        assignee_name=norm_persian_text(body.assignee_name),
        org_post=norm_persian_text(body.org_post) if body.org_post else None,
        office_name=norm_persian_text(body.office_name),
        deputy_name=norm_persian_text(body.deputy_name) if body.deputy_name else None,
        valid_from=datetime(vf.year, vf.month, vf.day, 0, 0, 0, tzinfo=timezone.utc),
        valid_to=datetime(vt.year, vt.month, vt.day, 23, 59, 59, tzinfo=timezone.utc) if vt else None,
        source="manual",
        created_by=user.id,
    )
    db.add(a)
    cache_manager.invalidate_org(user.organization_id)
    db.commit()
    return {"id": a.id}


@router.delete("/org-assignments/{assign_id}")
def delete_org_assignment(assign_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_manage_settings:
        raise HTTPException(status_code=403, detail="فقط مدیر سیستم مجاز است.")
    a = db.query(PerfEvalOrgAssignment).filter(PerfEvalOrgAssignment.id == assign_id, PerfEvalOrgAssignment.organization_id == user.organization_id).first()
    if not a:
        raise HTTPException(status_code=404, detail="یافت نشد")
    db.delete(a)
    cache_manager.invalidate_org(user.organization_id)
    db.commit()
    return {"status": "deleted"}


@router.get("/scope-bindings")
def list_scope_bindings(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_manage_settings:
        raise HTTPException(status_code=403, detail="فقط مدیر سیستم مجاز است.")
    users = db.query(User).filter(User.organization_id == user.organization_id).all()
    bindings = {
        b.user_id: b
        for b in db.query(PerfEvalScopeBinding).filter(PerfEvalScopeBinding.organization_id == user.organization_id).all()
    }
    out = []
    for u in users:
        b = bindings.get(u.id)
        out.append({
            "user_id": u.id,
            "username": u.username,
            "full_name": u.profile.full_name if u.profile else u.username,
            "role_level": b.role_level if b else "regular_user",
            "assignee_aliases": b.assignee_aliases_json if b else [],
            "allowed_offices": b.allowed_offices_json if b else [],
            "allowed_deputies": b.allowed_deputies_json if b else [],
            "mask_individual_names": b.mask_individual_names if b else False,
        })
    return out


@router.put("/scope-bindings/{target_user_id}")
def update_scope_binding(
    target_user_id: str,
    body: ScopeBindingUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scope = resolve_user_perf_scope(db, user)
    if not scope.can_manage_settings:
        raise HTTPException(status_code=403, detail="فقط مدیر سیستم مجاز است.")
    target_u = db.query(User).filter(User.id == target_user_id, User.organization_id == user.organization_id).first()
    if not target_u:
        raise HTTPException(status_code=404, detail="کاربر یافت نشد.")
    b = db.query(PerfEvalScopeBinding).filter(
        PerfEvalScopeBinding.organization_id == user.organization_id,
        PerfEvalScopeBinding.user_id == target_user_id,
    ).first()
    if not b:
        b = PerfEvalScopeBinding(organization_id=user.organization_id, user_id=target_user_id)
        db.add(b)
    b.role_level = body.role_level
    b.assignee_aliases_json = [norm_persian_text(x) for x in body.assignee_aliases if norm_persian_text(x)]
    b.allowed_offices_json = [norm_persian_text(x) for x in body.allowed_offices if norm_persian_text(x)]
    b.allowed_deputies_json = [norm_persian_text(x) for x in body.allowed_deputies if norm_persian_text(x)]
    b.mask_individual_names = body.mask_individual_names
    b.updated_by = user.id
    cache_manager.invalidate_org(user.organization_id)
    record_audit(
        db, user.organization_id, "perf_eval_scope_updated", "perf_eval_scope", resource_id=target_user_id,
        user_id=user.id, username=user.username, ip_address=get_client_ip(request),
        details={"role_level": b.role_level, "offices": b.allowed_offices_json, "deputies": b.allowed_deputies_json},
    )
    db.commit()
    return {"status": "updated", "user_id": target_user_id}


# ---------------------------------------------------------------------------
# Dataset Management inside Performance Evaluation (Attach / Direct Upload)
# ---------------------------------------------------------------------------
class PerfAttachDatasetRequest(BaseModel):
    dataset_id: str
    field_mapping: Optional[dict[str, Optional[str]]] = None


@router.get("/datasets")
def list_perf_datasets_endpoint(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _require_perf_eval_access(resolve_user_perf_scope(db, user))
    available, all_org = list_perf_eval_datasets(db, user.organization_id)
    return {
        "available_datasets": available,
        "all_datasets": all_org,
    }


@router.post("/datasets/attach")
def attach_perf_dataset_endpoint(
    body: PerfAttachDatasetRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    scope = resolve_user_perf_scope(db, user)
    can_attach = (
        scope.can_manage_settings
        or permission_resolver.resolve(db, user, "dataset", "*", "add").allowed
        or permission_resolver.resolve(db, user, "dataset", "*", "edit").allowed
    )
    if not can_attach:
        raise HTTPException(
            status_code=403,
            detail="برای افزودن دیتاست به بخش ارزیابی عملکرد مجوز تنظیمات یا مدیریت دیتاست لازم است.",
        )
    try:
        res = register_perf_eval_dataset(
            db,
            user,
            body.dataset_id,
            field_mapping=body.field_mapping,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    record_audit(
        db,
        user.organization_id,
        "perf_eval_dataset_attached",
        "dataset",
        resource_id=body.dataset_id,
        user_id=user.id,
        username=user.username,
        ip_address=get_client_ip(request),
        details={"dataset_id": body.dataset_id},
    )
    db.commit()
    return res


@router.post("/datasets/import")
async def import_perf_dataset_endpoint(
    request: Request,
    file: UploadFile = File(...),
    dataset_name: str = Form(...),
    sheet_name: Optional[str] = Form(None),
    has_header: bool = Form(True),
    null_strategy: str = Form("keep"),
    deduplicate: bool = Form(False),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    from app.api.data_sources import (
        ALLOWED_UPLOAD_EXTS,
        _check_org_storage_quota,
        _execute_file_import_job,
        _org_upload_dir,
        _stream_upload_to_path,
    )

    scope = resolve_user_perf_scope(db, user)
    ip = get_client_ip(request)
    if not (
        scope.can_manage_settings
        or permission_resolver.resolve(db, user, "dataset", "*", "add").allowed
    ):
        enforce_permission(db, user, "dataset", "*", "add", ip_address=ip)

    fname = file.filename or "perf_upload.csv"
    ext_with_dot = os.path.splitext(fname.lower())[1]
    if ext_with_dot not in ALLOWED_UPLOAD_EXTS:
        raise HTTPException(status_code=400, detail=f"فرمت فایل «{ext_with_dot}» پشتیبانی نمی‌شود.")
    ext = ext_with_dot.lstrip(".")

    org_dir = _org_upload_dir(user.organization_id)
    safe_stem = re.sub(r"_+", "_", sanitize_identifier(os.path.splitext(fname)[0])).strip("_") or "perf_upload"
    safe_fname = f"{int(datetime.now().timestamp())}_{uuid.uuid4().hex[:8]}_{safe_stem}.{ext}"
    saved_path = os.path.join(org_dir, safe_fname)

    await _stream_upload_to_path(file, saved_path)
    try:
        _check_org_storage_quota(org_dir, 0)
        imported = _execute_file_import_job(
            db,
            organization_id=user.organization_id,
            user_id=user.id,
            username=user.username,
            ip_address=ip,
            saved_path=saved_path,
            fname=fname,
            ext=ext,
            dataset_name=dataset_name.strip() or safe_stem,
            sheet_name=sheet_name,
            sheet_names=[],
            merge_sheets=False,
            has_header=has_header,
            null_strategy=null_strategy,
            deduplicate=deduplicate,
            column_renames={},
            type_overrides={},
            selected_columns=None,
        )
    except HTTPException:
        if os.path.exists(saved_path):
            try:
                os.remove(saved_path)
            except OSError:
                pass
        raise
    except Exception as exc:
        if os.path.exists(saved_path):
            try:
                os.remove(saved_path)
            except OSError:
                pass
        raise HTTPException(status_code=400, detail=f"خطا در ورود فایل دیتاست: {exc}")

    ds_id = imported.get("dataset_id")
    if not ds_id:
        raise HTTPException(status_code=500, detail="ایجاد دیتاست با خطا مواجه شد.")

    reg = register_perf_eval_dataset(db, user, ds_id)
    return {
        **reg,
        "imported": imported,
        "dataset_id": ds_id,
    }
