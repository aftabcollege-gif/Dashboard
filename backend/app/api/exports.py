import json
import os
import re
from datetime import datetime, timezone
from typing import Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy.orm import Session
from app.api.dashboards import _execute_single_widget
from app.api.deps import enforce_permission, enforce_scoped_rate_limit, get_client_ip, get_current_user
from app.config import settings
from app.core.audit import record_audit
from app.core.permissions import permission_resolver
from app.core.tenant import (
    get_dashboard_for_org,
    get_scheduled_report_for_org,
    get_widget_for_org,
)
from app.database import get_db
from app.engines.export_engine import (
    export_to_csv_bytes,
    export_to_excel_bytes,
    export_to_pdf_bytes,
)
from app.engines.filter_engine import evaluate_visibility_rules
from app.models.dashboard import Widget, WidgetConfig
from app.models.etl import ScheduledReport
from app.models.identity import User

router = APIRouter(prefix="/exports", tags=["Exports & Scheduled Reports"])


class ScheduledReportCreate(BaseModel):
    dashboard_id: str
    name: str
    format: str = "pdf"
    cron_expression: str = "0 8 * * 1"
    recipients: list[str] = []


class ExportFilterBody(BaseModel):
    page_id: Optional[str] = None
    active_filters: list[dict[str, Any]] = []
    cross_filters: list[dict[str, Any]] = []
    composite_filter: Optional[dict[str, Any]] = None
    drill_states: dict[str, list[dict[str, Any]]] = {}
    drill_stack: list[dict[str, Any]] = []
    analysis_unit: Optional[str] = None
    analysis_unit_override: Optional[str] = None
    widget_analysis_units: dict[str, str] = {}
    table_params: dict[str, Any] = {}
    widget_table_params: dict[str, dict[str, Any]] = {}
    # Top-level view-parity table export fields (sent directly by EnterpriseDataTable.tsx)
    search: Optional[str] = None
    column_filters: Optional[Any] = None
    sort_specs: Optional[list[dict[str, Any]]] = None
    sort_by: Optional[str] = None
    sort_dir: Optional[str] = None
    group_by: Optional[list[str]] = None
    group_path: Optional[list[dict[str, Any]]] = None
    group_sort_by: Optional[str] = None
    group_sort_dir: Optional[str] = None
    hidden_columns: Optional[list[str]] = None
    visible_columns: Optional[list[str]] = None
    export_limit: Optional[int] = None


def _apply_export_label_overrides(
    cfg: Optional[WidgetConfig],
    default_title: str,
    columns: list[str],
    rows: list[dict[str, Any]],
    extra_col_labels: Optional[dict[str, str]] = None,
) -> tuple[str, list[str], list[dict[str, Any]]]:
    lo = (cfg.label_overrides_json if cfg else None) or {}
    ts = (cfg.table_settings_json if cfg else None) or {}
    col_map: dict[str, str] = {}
    if isinstance(extra_col_labels, dict):
        col_map.update({str(k): str(v) for k, v in extra_col_labels.items() if str(v).strip()})
    if isinstance(ts.get("column_labels"), dict):
        col_map.update({str(k): str(v) for k, v in ts["column_labels"].items() if str(v).strip()})
    if isinstance(lo.get("columns"), dict):
        col_map.update({str(k): str(v) for k, v in lo["columns"].items() if str(v).strip()})
    # Flat string keys on label_overrides (excluding reserved metadata keys) also work directly
    reserved = ("title", "subtitle", "x_axis", "y_axis", "series", "columns", "categories", "values")
    for k, v in lo.items():
        if k not in reserved and isinstance(v, str) and v.strip():
            col_map.setdefault(str(k), v.strip())

    val_map: dict[str, str] = {}
    if isinstance(lo.get("values"), dict):
        val_map.update({str(k): str(v) for k, v in lo["values"].items() if str(v).strip()})
    if isinstance(lo.get("categories"), dict):
        val_map.update({str(k): str(v) for k, v in lo["categories"].items() if str(v).strip()})

    eff_title = str(lo.get("title") or "").strip() or default_title
    if not col_map and not val_map:
        return eff_title, columns, rows

    # Build deduplicated display column names while preserving order
    used: set[str] = set()
    rename_pairs: list[tuple[str, str]] = []
    for c in columns:
        base_lbl = col_map.get(c) or c
        lbl = base_lbl
        idx = 2
        while lbl in used:
            lbl = f"{base_lbl} ({idx})"
            idx += 1
        used.add(lbl)
        rename_pairs.append((c, lbl))

    new_cols = [new_c for _, new_c in rename_pairs]
    new_rows = []
    for r in rows:
        out_r: dict[str, Any] = {}
        for old_c, new_c in rename_pairs:
            v = r.get(old_c)
            if isinstance(v, str) and v in val_map:
                v = val_map[v]
            out_r[new_c] = v
        new_rows.append(out_r)
    return eff_title, new_cols, new_rows


def _run_dashboard_export(
    db: Session,
    user: User,
    dashboard_id: str,
    fmt: str,
    ip: str,
    *,
    page_id: Optional[str] = None,
    active_filters: Optional[list[dict[str, Any]]] = None,
    cross_filters: Optional[list[dict[str, Any]]] = None,
    composite_filter: Optional[dict[str, Any]] = None,
    drill_states: Optional[dict[str, list[dict[str, Any]]]] = None,
    widget_analysis_units: Optional[dict[str, str]] = None,
    widget_table_params: Optional[dict[str, dict[str, Any]]] = None,
) -> Response:
    dash = get_dashboard_for_org(db, dashboard_id, user.organization_id)
    fmt_low = fmt.lower()
    if not permission_resolver.resolve(db, user, "dashboard", dash.id, "export").allowed:
        enforce_permission(db, user, "export", f"export_{fmt_low}", f"export_{fmt_low}", ip_address=ip)

    wq_query = db.query(Widget).filter(Widget.dashboard_id == dash.id)
    if page_id:
        wq_query = wq_query.filter(Widget.page_id == page_id)
    widgets = wq_query.all()
    w_ids = [w.id for w in widgets]
    cfg_map = (
        {c.widget_id: c for c in db.query(WidgetConfig).filter(WidgetConfig.widget_id.in_(w_ids)).all()}
        if w_ids
        else {}
    )
    from app.models.dashboard import WidgetQuery
    wq_map = (
        {q.widget_id: q for q in db.query(WidgetQuery).filter(WidgetQuery.widget_id.in_(w_ids)).all()}
        if w_ids
        else {}
    )
    eff_perm = permission_resolver.get_effective_permissions_summary(db, user)
    user_roles = [
        str(r.get("name") or r.get("slug") or "") if isinstance(r, dict) else str(r)
        for r in (eff_perm.get("roles") or [])
        if (r.get("name") or r.get("slug") if isinstance(r, dict) else r)
    ]
    primary_role = user_roles[0] if user_roles else None

    eff_active = list(active_filters or [])
    eff_cross = list(cross_filters or [])
    eff_drills = dict(drill_states or {})

    sections = []
    for w in widgets:
        parent_chain = [("dashboard", dash.id), ("dashboard_page", w.page_id)]
        if not permission_resolver.resolve(db, user, "widget", w.id, "view", parent_chain).allowed:
            continue
        wcfg = cfg_map.get(w.id)
        w_drill = eff_drills.get(w.id, [])
        wq_obj = wq_map.get(w.id)
        vspec = (wq_obj.visual_spec_json if wq_obj else None) or {}
        a_unit = str((widget_analysis_units or {}).get(w.id) or vspec.get("analysis_unit") or "row")
        if wcfg and not evaluate_visibility_rules(
            wcfg.visibility_rules_json,
            eff_active + eff_cross,
            drill_depth=len(w_drill),
            user_role=primary_role,
            user_roles=user_roles,
            analysis_unit=a_unit,
            drill_states=eff_drills,
            cross_filters=eff_cross,
            widget_id=w.id,
        ):
            continue
        w_tp = dict((widget_table_params or {}).get(w.id) or {})
        if w.chart_type in ("table", "enterprise_table"):
            w_tp.setdefault("export_limit", settings.MAX_QUERY_ROWS)
        res = _execute_single_widget(
            db,
            user,
            w,
            eff_active,
            eff_cross,
            w_drill,
            use_cache=(not bool(w_tp)),
            ip_address=ip,
            composite_filter=composite_filter,
            analysis_unit_override=(widget_analysis_units or {}).get(w.id),
            table_params=w_tp or None,
        )
        eff_title, exp_cols, exp_rows = _apply_export_label_overrides(
            wcfg, w.title, res.get("columns", []), res.get("rows", []), extra_col_labels=res.get("column_labels")
        )
        sections.append({"name": eff_title, "columns": exp_cols, "rows": exp_rows})

    record_audit(
        db, user.organization_id, f"export_{fmt_low}", "dashboard", resource_id=dash.id,
        user_id=user.id, username=user.username, ip_address=ip
    )

    if fmt_low == "csv":
        all_cols = ["ویجت"]
        combined_rows = []
        for sec in sections:
            for c in sec["columns"]:
                if c not in all_cols:
                    all_cols.append(c)
            for r in sec["rows"]:
                combined_rows.append({"ویجت": sec["name"], **r})
        data = export_to_csv_bytes(all_cols, combined_rows)
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="dashboard_{dash.id[:8]}.csv"'},
        )
    if fmt_low in ("excel", "xlsx"):
        data = export_to_excel_bytes(dash.title, sections)
        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="dashboard_{dash.id[:8]}.xlsx"'},
        )
    if fmt_low == "pdf":
        data = export_to_pdf_bytes(dash.title, dash.description, sections)
        return Response(
            content=data,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="dashboard_{dash.id[:8]}.pdf"'},
        )
    raise HTTPException(status_code=400, detail="Unsupported export format; use pdf, xlsx, or csv")


@router.get("/dashboards/{dashboard_id}/{fmt}")
def export_dashboard(
    dashboard_id: str,
    fmt: str,
    request: Request,
    filters_json: Optional[str] = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "export_dash",
        ip=ip,
        user_id=user.id,
        org_id=user.organization_id,
        ip_limit=settings.RATE_LIMIT_SQL_PER_MIN,
        user_limit=settings.RATE_LIMIT_SQL_PER_MIN // 2 or 30,
        org_limit=settings.RATE_LIMIT_SQL_PER_MIN * 3,
    )
    parsed_active: list[dict[str, Any]] = []
    if filters_json:
        try:
            loaded = json.loads(filters_json)
            if isinstance(loaded, list):
                parsed_active = loaded
        except Exception:
            pass
    return _run_dashboard_export(db, user, dashboard_id, fmt, ip, active_filters=parsed_active)


@router.post("/dashboards/{dashboard_id}/{fmt}")
def export_dashboard_filtered(
    dashboard_id: str,
    fmt: str,
    body: ExportFilterBody,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "export_dash",
        ip=ip,
        user_id=user.id,
        org_id=user.organization_id,
        ip_limit=settings.RATE_LIMIT_SQL_PER_MIN,
        user_limit=settings.RATE_LIMIT_SQL_PER_MIN // 2 or 30,
        org_limit=settings.RATE_LIMIT_SQL_PER_MIN * 3,
    )
    return _run_dashboard_export(
        db,
        user,
        dashboard_id,
        fmt,
        ip,
        page_id=body.page_id,
        active_filters=body.active_filters,
        cross_filters=body.cross_filters,
        composite_filter=body.composite_filter,
        drill_states=body.drill_states,
        widget_analysis_units=body.widget_analysis_units,
        widget_table_params=body.widget_table_params,
    )


def _run_widget_export(
    db: Session,
    user: User,
    widget_id: str,
    fmt: str,
    ip: str,
    *,
    active_filters: Optional[list[dict[str, Any]]] = None,
    cross_filters: Optional[list[dict[str, Any]]] = None,
    composite_filter: Optional[dict[str, Any]] = None,
    drill_stack: Optional[list[dict[str, Any]]] = None,
    analysis_unit: Optional[str] = None,
    table_params: Optional[dict[str, Any]] = None,
) -> Response:
    w, dash = get_widget_for_org(db, widget_id, user.organization_id)
    parent_chain = [("dashboard", dash.id), ("dashboard_page", w.page_id)]
    if not permission_resolver.resolve(db, user, "widget", w.id, "export", parent_chain).allowed:
        enforce_permission(db, user, "dashboard", dash.id, "export", ip_address=ip)

    wcfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
    eff_tp = dict(table_params or {})
    if w.chart_type in ("table", "enterprise_table"):
        eff_tp.setdefault("export_limit", settings.MAX_QUERY_ROWS)
    res = _execute_single_widget(
        db,
        user,
        w,
        list(active_filters or []),
        list(cross_filters or []),
        list(drill_stack or []),
        use_cache=(not bool(eff_tp)),
        ip_address=ip,
        composite_filter=composite_filter,
        analysis_unit_override=analysis_unit,
        table_params=eff_tp or None,
    )
    eff_title, exp_cols, exp_rows = _apply_export_label_overrides(
        wcfg, w.title, res.get("columns", []), res.get("rows", []), extra_col_labels=res.get("column_labels")
    )
    fmt_low = fmt.lower()
    record_audit(
        db, user.organization_id, f"export_widget_{fmt_low}", "widget", resource_id=w.id,
        user_id=user.id, username=user.username, ip_address=ip
    )

    if fmt_low == "csv":
        data = export_to_csv_bytes(exp_cols, exp_rows)
        return Response(content=data, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="widget_{w.id[:8]}.csv"'})
    if fmt_low in ("excel", "xlsx"):
        data = export_to_excel_bytes(eff_title, [{"name": eff_title, "columns": exp_cols, "rows": exp_rows}])
        return Response(content=data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f'attachment; filename="widget_{w.id[:8]}.xlsx"'})
    if fmt_low == "pdf":
        data = export_to_pdf_bytes(eff_title, w.description, [{"name": eff_title, "columns": exp_cols, "rows": exp_rows}])
        return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="widget_{w.id[:8]}.pdf"'})
    raise HTTPException(status_code=400, detail="Unsupported format")


@router.get("/widgets/{widget_id}/{fmt}")
def export_widget(
    widget_id: str,
    fmt: str,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "export_widget",
        ip=ip,
        user_id=user.id,
        org_id=user.organization_id,
        ip_limit=settings.RATE_LIMIT_SQL_PER_MIN,
        user_limit=settings.RATE_LIMIT_SQL_PER_MIN // 2 or 30,
        org_limit=settings.RATE_LIMIT_SQL_PER_MIN * 3,
    )
    return _run_widget_export(db, user, widget_id, fmt, ip)


@router.post("/widgets/{widget_id}/{fmt}")
def export_widget_filtered(
    widget_id: str,
    fmt: str,
    body: ExportFilterBody,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "export_widget",
        ip=ip,
        user_id=user.id,
        org_id=user.organization_id,
        ip_limit=settings.RATE_LIMIT_SQL_PER_MIN,
        user_limit=settings.RATE_LIMIT_SQL_PER_MIN // 2 or 30,
        org_limit=settings.RATE_LIMIT_SQL_PER_MIN * 3,
    )
    merged_tp = dict(body.table_params or {})
    for k in (
        "search",
        "column_filters",
        "sort_specs",
        "sort_by",
        "sort_dir",
        "group_by",
        "group_path",
        "group_sort_by",
        "group_sort_dir",
        "hidden_columns",
        "visible_columns",
        "export_limit",
    ):
        v = getattr(body, k, None)
        if v is not None:
            merged_tp[k] = v
    return _run_widget_export(
        db,
        user,
        widget_id,
        fmt,
        ip,
        active_filters=body.active_filters,
        cross_filters=body.cross_filters,
        composite_filter=body.composite_filter,
        drill_stack=body.drill_stack,
        analysis_unit=body.analysis_unit_override or body.analysis_unit,
        table_params=merged_tp,
    )


@router.get("/scheduled-reports")
def list_scheduled_reports(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    enforce_permission(db, user, "export", "*", "view")
    rows = db.query(ScheduledReport).filter(ScheduledReport.organization_id == user.organization_id).all()
    return [
        {
            "id": r.id, "dashboard_id": r.dashboard_id, "name": r.name, "format": r.format,
            "cron_expression": r.cron_expression, "recipients": r.recipients_json,
            "is_enabled": r.is_enabled, "last_sent_at": r.last_sent_at,
        }
        for r in rows
    ]


@router.post("/scheduled-reports")
def create_scheduled_report(
    body: ScheduledReportCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    dash = get_dashboard_for_org(db, body.dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "export")
    sr = ScheduledReport(
        organization_id=user.organization_id, dashboard_id=dash.id, name=body.name,
        format=body.format, cron_expression=body.cron_expression, recipients_json=body.recipients,
    )
    db.add(sr)
    db.commit()
    return {"id": sr.id, "name": sr.name}


@router.post("/scheduled-reports/{report_id}/run")
def run_scheduled_report_now(
    report_id: str, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    ip = get_client_ip(request)
    enforce_scoped_rate_limit(
        "run_report",
        ip=ip,
        user_id=user.id,
        org_id=user.organization_id,
        ip_limit=settings.RATE_LIMIT_SQL_PER_MIN,
        user_limit=settings.RATE_LIMIT_SQL_PER_MIN // 2 or 30,
        org_limit=settings.RATE_LIMIT_SQL_PER_MIN * 3,
    )
    sr = get_scheduled_report_for_org(db, report_id, user.organization_id)
    dash = get_dashboard_for_org(db, sr.dashboard_id, user.organization_id)
    enforce_permission(db, user, "dashboard", dash.id, "export", ip_address=get_client_ip(request))

    widgets = db.query(Widget).filter(Widget.dashboard_id == dash.id).all()
    sections = []
    for w in widgets:
        parent_chain = [("dashboard", dash.id), ("dashboard_page", w.page_id)]
        if not permission_resolver.resolve(db, user, "widget", w.id, "view", parent_chain).allowed:
            continue
        wcfg = db.query(WidgetConfig).filter(WidgetConfig.widget_id == w.id).first()
        res = _execute_single_widget(db, user, w, [], [], [], use_cache=True, ip_address=get_client_ip(request))
        eff_title, exp_cols, exp_rows = _apply_export_label_overrides(
            wcfg, w.title, res.get("columns", []), res.get("rows", [])
        )
        sections.append({"name": eff_title, "columns": exp_cols, "rows": exp_rows})

    ext = "xlsx" if sr.format in ("excel", "xlsx") else ("csv" if sr.format == "csv" else "pdf")
    safe_org = re.sub(r"[^A-Za-z0-9_-]", "", user.organization_id) or "default"
    org_export_dir = os.path.join(settings.EXPORTS_DIR, safe_org)
    os.makedirs(org_export_dir, exist_ok=True)
    out_path = os.path.join(org_export_dir, f"report_{sr.id[:8]}.{ext}")

    if ext == "pdf":
        b = export_to_pdf_bytes(dash.title, dash.description, sections)
    elif ext == "xlsx":
        b = export_to_excel_bytes(dash.title, sections)
    else:
        first = sections[0] if sections else {"columns": [], "rows": []}
        b = export_to_csv_bytes(first["columns"], first["rows"])
    with open(out_path, "wb") as f:
        f.write(b)
    sr.last_sent_at = datetime.now(timezone.utc)
    sr.last_file_path = out_path
    db.commit()
    return {"status": "generated", "file_path": out_path, "bytes": len(b), "format": ext}
